"""The slow work, one at a time in the background: fetching traces and filling days."""
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import ai, checks
from .config import Config
from .kimai import KimaiError
from .sending import Sender
from .sources import chats, git, mac
from .store import Draft, Store, Trace
from .times import Clock

# How long after a day its chats can be read well, and at all. AgentDeck's log, which tells the
# person's messages best, lasts 30 days. Claude Code deletes a chat 30 days after its last use.
LOGGED, KEPT = 21 * 86400, 29 * 86400
GONE = 'Claude Code may already have deleted chats of days this old'
SOURCES = {'chats': chats.read, 'mac': mac.read, 'git': git.read}
log = logging.getLogger(__name__)


def _error(problems: list[str]) -> str | None:
    return '; '.join(problems)[:500] or None


@dataclass
class Job:
    kind: str
    days: list[str]
    doing: str = ''
    done: int = 0
    running: bool = True
    cancelled: bool = False
    notes: list[str] = field(default_factory=list)


class Busy(Exception):
    """Another fetch or fill is running."""


class Jobs:
    def __init__(self, config: Config, clock: Clock, store: Store, sender: Sender) -> None:
        self.config = config
        self.clock = clock
        self.store = store
        self.sender = sender
        self.job: Job | None = None
        self._lock = threading.Lock()

    def start(self, kind: str, days: list[str], replace: bool = False) -> Job:
        """``replace``: fill the days even if they already have drafts, in their place."""
        with self._lock:
            if self.job and self.job.running:
                raise Busy('A fetch or a fill is already running.')
            job = self.job = Job(kind, days)
        work = (lambda: self.fill(job, replace)) if kind == 'fill' else (lambda: self.fetch(job))
        threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        return job

    def cancel(self) -> None:
        if self.job:
            self.job.cancelled = True

    @staticmethod
    def _run(job: Job, work: Callable[[], None]) -> None:
        try:
            work()
        except Exception as error:   # the page must hear about it whatever it was
            log.exception('%s failed', job.kind)
            job.notes.append(str(error) if isinstance(error, KimaiError)
                             else f'Stopped by a fault ({type(error).__name__}).')
        finally:
            job.running = False

    def fetch(self, job: Job) -> None:
        """Read every source and Kimai. A day still ahead has no traces to read."""
        today = self.clock.day(time.time())
        past = [day for day in job.days if day <= today]
        start = self.clock.bounds(job.days[0])[0]
        end = self.clock.bounds(past[-1] if past else job.days[0])[1]
        for name, read in SOURCES.items():
            wanted = [d for d in past if name != 'chats' or not self._best_kept(d)]
            if job.cancelled:
                return
            if not wanted:
                continue
            job.doing = f'Reading {name}'
            first = self.clock.bounds(wanted[0])[0]
            traces, problems = read(self.config, first, end)
            if name == 'chats':
                problems = self._save_chats(wanted, traces, problems)
            else:
                self.store.save_traces(name, wanted, first, end, traces, _error(problems))
            if problems:
                job.notes.append(f'{name}: {_error(problems)}')
        job.doing = 'Reading Kimai'
        try:
            self.sender.refresh(start, self.clock.bounds(job.days[-1])[0])
        except KimaiError as error:
            self.store.fetch_failed('kimai', job.days, str(error))
            raise

    def _best_kept(self, day: str) -> bool:
        """Were the day's chats read well at a time when more of them was left than now?"""
        end = self.clock.bounds(day)[1]
        seen = self.store.fetches([day]).get('chats', {}).get(day)
        return bool(seen and seen['at'] and not seen['error'] and any(
            end <= seen['at'] < end + limit <= time.time() for limit in (LOGGED, KEPT)))

    def _save_chats(self, days: list[str], traces: list[Trace],
                    problems: list[str]) -> list[str]:
        """Save day by day, as some between may be kept as they are. Days too old get what is
        left, but as an error: a fill would take the missing messages for quiet time."""
        old = []
        for day in days:
            start, end = self.clock.bounds(day)
            gone = [GONE] if time.time() >= end + KEPT else []
            old += [day] if gone else []
            self.store.save_traces('chats', [day], start, end,
                                   [t for t in traces if start <= t.start < end],
                                   _error(problems + gone))
        return problems + ([f'{GONE} ({old[0]} to {old[-1]})'] if old else [])

    def fill(self, job: Job, replace: bool) -> None:
        today = self.clock.day(time.time())
        wanted = [day for day in job.days if day < today]
        if len(wanted) < len(job.days):
            job.notes.append('Today and later days are not filled.')
        if not wanted:
            return
        job.days = wanted
        self.fetch(job)
        fetched = self.store.fetches(wanted)
        for day in wanted:
            if job.cancelled:
                return
            job.doing = f'Filling {day}'
            chat = fetched.get('chats', {}).get(day)
            if not chat or chat['error']:
                job.notes.append(f'{day}: not filled, as your chat messages could not be read '
                                 'and quiet hours cannot be told apart.')
            else:
                try:
                    if self.fill_day(job, day, replace) == 0:
                        job.notes.append(f'{day}: the AI found no work, so nothing was changed.')
                except ai.AiError as error:
                    job.notes.append(f'{day}: {error}')
            job.done += 1

    def fill_day(self, job: Job, day: str, replace: bool) -> int | None:
        """How many drafts the day got, or None when there was no need to ask."""
        start, end = self.clock.bounds(day)
        billed = self.store.billed(start, end)
        drafts = self.store.drafts(start, end)
        if not replace and (billed or drafts):
            return None
        traces = self.traces(day)
        text = ai.signal(self.clock, day, traces)
        if not text:
            job.notes.append(f'{day}: no messages, commits or known computer use, so nothing '
                             'was drafted.')
            return None
        week = 7 * 86400
        titles = [row.title for row in self.store.billed(start - week, start)]
        titles += [draft.title for draft in self.store.drafts(start - week, start)]
        answer = ai.ask(self.config, ai.prompt(self.config, day, text,
                                               list(dict.fromkeys(filter(None, titles)))[-20:]))
        if job.cancelled:
            return None
        proposed = ai.entries(self.config, self.clock, day, answer)
        pieces = self.checked(day, proposed)
        if proposed and not pieces:
            job.notes.append(f'{day}: the AI proposed only hours that are already taken, so '
                             'nothing was changed.')
            return None
        if pieces:
            self.store.replace_fill(start, end, pieces)
        return len(pieces)

    def traces(self, day: str) -> list[Trace]:
        """What a fill may go by. Mac use left from an earlier read proves nothing now."""
        mac = self.store.fetches([day]).get('mac', {}).get(day)
        return [trace for trace in self.store.traces(*self.clock.bounds(day))
                if trace.source != 'mac' or (mac and not mac['error'])]

    def checked(self, day: str, proposed: list[Draft]) -> list[Draft]:
        """The AI's entries after the checks, cut around hours already in Kimai, kept
        or left out by the person."""
        start, end = self.clock.bounds(day)
        kept = [d for d in self.store.drafts(start, end)
                if d.own or d.op != 'create' or d.state == 'sending']
        rules = checks.Day(self.config, self.clock, day, self.traces(day))
        rows = checks.after_sending(self.store.billed(start, end), kept, self.config)
        taken = [(row.start, row.end) for row in rows]
        taken += [(d.start, d.end) for d in kept if d.state == 'left_out']
        return [piece for draft in proposed for part in checks.cut_around(draft, taken)
                for piece in rules.split(part)]
