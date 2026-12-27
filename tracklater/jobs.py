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
from .store import Draft, Store
from .times import Clock

SOURCES = {'chats': chats.read, 'mac': mac.read, 'git': git.read}
log = logging.getLogger(__name__)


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
        start = self.clock.bounds(job.days[0])[0]
        end = self.clock.bounds(job.days[-1])[1]
        for name, read in SOURCES.items():
            if job.cancelled:
                return
            job.doing = f'Reading {name}'
            traces, problems = read(self.config, start, end)
            error = '; '.join(problems)[:500] or None
            self.store.save_traces(name, job.days, start, end, traces, error)
            if error:
                job.notes.append(f'{name}: {error}')

    def fill(self, job: Job, replace: bool) -> None:
        today = self.clock.day(time.time())
        wanted = [day for day in job.days if day < today]
        if len(wanted) < len(job.days):
            job.notes.append('Today and later days are not filled.')
        if not wanted:
            return
        job.days = wanted
        self.fetch(job)
        job.doing = 'Reading Kimai'
        self.sender.refresh(self.clock.bounds(wanted[0])[0], self.clock.bounds(wanted[-1])[0])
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
                    self.fill_day(day, replace)
                except ai.AiError as error:
                    job.notes.append(f'{day}: {error}')
            job.done += 1

    def fill_day(self, day: str, replace: bool) -> None:
        start, end = self.clock.bounds(day)
        billed = self.store.billed(start, end)
        drafts = self.store.drafts(start, end)
        if not replace and (billed or drafts):
            return
        traces = self.store.traces(start, end)
        text = ai.signal(self.clock, day, traces)
        if not text:
            return
        week = 7 * 86400
        titles = [row.title for row in self.store.billed(start - week, start)]
        titles += [draft.title for draft in self.store.drafts(start - week, start)]
        answer = ai.ask(self.config, ai.prompt(self.config, day, text,
                                               list(dict.fromkeys(filter(None, titles)))[-20:]))
        fresh = self.checked(day, ai.entries(self.config, self.clock, day, answer))
        self.store.replace_fill(start, end, fresh)

    def checked(self, day: str, proposed: list[Draft]) -> list[Draft]:
        """The AI's entries after the checks, cut around hours already in Kimai or kept."""
        start, end = self.clock.bounds(day)
        kept = [d for d in self.store.drafts(start, end)
                if d.op != 'create' or d.state == 'sending']
        rules = checks.Day(self.config, self.clock, day, self.store.traces(start, end))
        rows = checks.after_sending(self.store.billed(start, end), kept, self.config)
        taken = [(row.start, row.end) for row in rows]
        return [piece for draft in proposed for part in checks.cut_around(draft, taken)
                for piece in rules.split(part)]
