"""Send drafts to Kimai, each at most once.

A draft is saved as "sending" before its request leaves. If no clear answer comes it stays
so, and the next reading of Kimai decides: found there, it was sent; not found after a while,
it is a draft again. Nothing is sent a second time on a guess.
"""
import threading
import time
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

from . import checks
from .config import Config
from .kimai import Kimai, KimaiError, Unclear
from .store import Billed, Draft, Store
from .times import Clock, days, overlap

SETTLE_AFTER = 300   # seconds until a request that left no trace is taken as lost
ORDER = ('delete', 'change', 'create')


@dataclass
class Result:
    sent: int = 0
    unclear: int = 0
    refused: dict[int, str] = field(default_factory=dict)   # draft id -> why
    warnings: list[str] = field(default_factory=list)       # not empty: nothing sent, ask first


def _same(entry: Billed | None, draft: Draft) -> bool:
    return entry is not None and (entry.start, entry.end, entry.project, entry.title) == (
        draft.start, draft.end, draft.project, draft.title)


class Sender:
    def __init__(self, config: Config, clock: Clock, store: Store, kimai: Kimai) -> None:
        self.config = config
        self.clock = clock
        self.store = store
        self.kimai = kimai
        self._lock = threading.Lock()

    def refresh(self, first: int, last: int) -> None:
        """Read Kimai for the whole months around a range, then settle unclear sends."""
        with self._lock:
            self._refresh(self.clock.at(day, '12:00') for day in days(
                self.clock.day(first), self.clock.day(last)))

    def _waiting(self) -> list[Draft]:
        return [d for d in self.store.drafts() if d.state == 'sending']

    def _refresh(self, wanted: Iterable[int]) -> None:
        waiting = self._waiting()
        moments = [*wanted, *(d.start for d in waiting)]
        asked = int(time.time())
        done = set()
        for moment in moments:
            start, end = self.clock.month_bounds(self.clock.day(moment))
            if start in done:
                continue
            done.add(start)
            self.store.save_billed(
                days(self.clock.day(start), self.clock.day(end - 1)), start, end,
                self.kimai.read(start, end))
        for draft in waiting:
            self._settle(draft, asked)

    def _settle(self, draft: Draft, asked: int) -> None:
        if draft.op == 'create':
            found = next((entry for entry in self.store.billed(draft.start, draft.end)
                          if _same(entry, draft)), None)
            arrived = found is not None
        else:
            found = self.kimai.one(draft.kimai_id or 0)
            arrived = found is None if draft.op == 'delete' else _same(found, draft)
        if arrived:
            self.store.sent(draft.id, found.id if found else draft.kimai_id or 0, found)
        elif asked - (draft.sent_at or 0) >= SETTLE_AFTER:
            self.store.release(draft.id, 'Kimai did not get this. Send it again.')

    def send(self, wanted: list[tuple[int, int]], accepted: Collection[str] = ()) -> Result:
        """Send the drafts ``(id, rev)``. All are checked first; one refusal stops them all.
        One that fails on the way stops the rest: they may need the room it was to make.
        ``accepted`` are the warnings the person has said yes to."""
        with self._lock:
            return self._send(wanted, accepted)

    def _send(self, wanted: list[tuple[int, int]], accepted: Collection[str]) -> Result:
        result = Result()
        if self.config.trial:
            raise KimaiError('This is a trial copy: it never writes to Kimai.')
        drafts = []
        for draft_id, rev in wanted:
            draft = self.store.draft(draft_id)
            if not draft or draft.rev != rev or draft.state != 'draft':
                result.refused[draft_id] = 'Changed or sent meanwhile. Look at it again.'
            else:
                drafts.append(draft)
        if result.refused or not drafts:
            return result
        moments = [d.start for d in drafts] + [d.base.start for d in drafts if d.base]
        moments += [moment - 86400 for moment in moments]   # a night from the month before
        self._refresh(moments)
        waiting = self._waiting()
        for draft in drafts:
            if draft.op != 'create':
                now = self.kimai.one(draft.kimai_id or 0)
                if now != draft.base and not (now is None and draft.op == 'delete'):
                    result.refused[draft.id] = 'This entry was changed in Kimai meanwhile.'
            if draft.op != 'delete' and not (draft.project or draft.op == 'change'):
                result.refused[draft.id] = 'Choose a project first.'
        first, last = min(moments), max(moments)
        start = self.clock.month_bounds(self.clock.day(first))[0]
        end = self.clock.month_bounds(self.clock.day(last))[1]
        before = checks.after_sending(self.store.billed(start, end), waiting, self.config)
        after = checks.after_sending(before, drafts, self.config)
        for draft in drafts:
            if draft.op == 'delete':
                continue
            if any(overlap(draft.start, draft.end, held.start, held.end) > 0
                   for d in waiting for held in (d, d.base) if held):
                result.refused.setdefault(
                    draft.id, 'Kimai has not confirmed an earlier send for this time.')
            if sum(overlap(draft.start, draft.end, row.start, row.end) > 0
                   for row in after) > 1:
                result.refused.setdefault(draft.id, 'Overlaps another entry.')
        self._refuse_over_limit(result, before, after, drafts)
        if result.refused:
            return result
        warnings = self.warnings(before, after, drafts)
        if set(warnings) - set(accepted):
            result.warnings = warnings
            return result
        for draft in sorted(drafts, key=lambda d: (ORDER.index(d.op), d.start)):
            if not self.store.claim(draft.id, draft.rev):
                result.refused[draft.id] = 'Changed or sent meanwhile. Look at it again.'
                break
            try:
                entry_id, row = self.kimai.write(draft)
            except KimaiError as error:
                self.store.release(draft.id, str(error))
                result.refused[draft.id] = str(error)
                break
            except Unclear:
                result.unclear += 1
                break
            else:
                self.store.sent(draft.id, entry_id, row)
                result.sent += 1
        return result

    def _months(self, drafts: list[Draft]) -> list[tuple[int, int]]:
        return sorted({self.clock.month_bounds(self.clock.day(d.start))
                       for d in drafts if d.op != 'delete'})

    def _refuse_over_limit(self, result: Result, before: list[Billed], after: list[Billed],
                           drafts: list[Draft]) -> None:
        for start, end in self._months(drafts):
            over = checks.over_limit(self.config, checks.customer_hours(before, start, end),
                                     checks.customer_hours(after, start, end))
            for draft in drafts:
                for row in checks.after_sending([], [draft], self.config):
                    if row.customer in over and start <= row.start < end:
                        result.refused.setdefault(draft.id, over[row.customer])

    def warnings(self, before: list[Billed], after: list[Billed],
                 drafts: list[Draft]) -> list[str]:
        """What the person should know about the days and months the drafts touch."""
        found = []
        adding = [d for d in drafts if d.op != 'delete']
        for day in sorted({self.clock.day(d.start) for d in adding}):
            start, end = self.clock.bounds(day)
            rows = [row for row in after if start <= row.start < end]
            found += [f'{day}: {text}' for text in checks.day_warnings(self.config, rows)]
        for month in self._months(drafts):
            old = checks.customer_hours(before, *month)
            grown = {name: total for name, total in checks.customer_hours(after, *month).items()
                     if total > old.get(name, 0)}
            found += checks.month_warnings(self.config, grown)
        return found
