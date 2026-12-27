"""The rules an entry must pass before it is offered for sending.

They only look at times, so they give the same answer from the page and from a chat.
"""
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from datetime import date

from .config import Config
from .store import Billed, Draft, Trace
from .times import HALF_HOUR, Clock, overlap

QUIET = 'Mostly quiet: over 20 minutes without your messages'
WEEKEND = 'Weekend: needs your yes'
EVENING = 'Outside working hours: needs your yes'


def quiet_spans(times: Iterable[int], start: int, end: int, gap: int) -> list[tuple[int, int]]:
    """Where a day has no messages for ``gap`` minutes, and all of it before the first
    message and after the last."""
    points = sorted(t for t in times if start <= t < end)
    if not points:
        return [(start, end)]
    inner = [(a, b) for a, b in zip(points, points[1:]) if b - a >= gap * 60]
    return [(start, points[0]), *inner, (points[-1], end)]


class Day:
    """One day's half-hours and why each may not be billed as it is."""

    def __init__(self, config: Config, clock: Clock, day: str, traces: list[Trace]) -> None:
        limits = config.limits
        self.start, self.end = clock.bounds(day)
        self.weekend = date.fromisoformat(day).weekday() >= 5
        self.opens = clock.at(day, limits.day_start)
        self.closes = clock.at(day, limits.day_end)
        self.messages = [t.start for t in traces if t.source == 'chats']
        self.mac = [t for t in traces if t.source == 'mac']
        self.quiet = quiet_spans(self.messages, self.start, self.end, limits.quiet_gap)
        self.limits = limits

    def is_quiet(self, start: int) -> bool:
        end = start + HALF_HOUR
        quiet = sum(overlap(start, end, a, b) for a, b in self.quiet)
        used = sum(t.seconds * overlap(start, end, t.start, t.end) / (t.end - t.start)
                   for t in self.mac)
        return quiet >= self.limits.quiet_minutes * 60 and used < self.limits.mac_minutes * 60

    def why_not(self, start: int) -> str:
        """The reason to leave a half-hour out, or ''. Quiet comes first: hours nobody
        worked are not worth a question."""
        if self.is_quiet(start):
            return QUIET
        if self.weekend:
            return WEEKEND
        return '' if self.opens <= start < self.closes else EVENING

    def split(self, draft: Draft) -> list[Draft]:
        """The draft cut into what stays and what is left out, with the reason."""
        pieces: list[Draft] = []
        for half in range(draft.start - draft.start % HALF_HOUR, draft.end, HALF_HOUR):
            start, end = max(half, draft.start), min(half + HALF_HOUR, draft.end)
            reason = self.why_not(half)
            if pieces and pieces[-1].reason == reason:
                pieces[-1] = replace(pieces[-1], end=end)
            else:
                pieces.append(replace(draft, start=start, end=end, reason=reason,
                                      state='left_out' if reason else 'draft'))
        return pieces

    def uncovered(self, taken: list[tuple[int, int]]) -> list[int]:
        """Half-hours with the person's messages that nothing on the calendar covers."""
        busy = sorted({t - (t - self.start) % HALF_HOUR for t in self.messages
                       if self.start <= t < self.end})
        return [start for start in busy if not self.is_quiet(start) and not any(
            overlap(start, start + HALF_HOUR, a, b) for a, b in taken)]


def cut_around(draft: Draft, taken: list[tuple[int, int]]) -> list[Draft]:
    """What is left of a draft outside hours that are already in Kimai."""
    pieces = [(draft.start, draft.end)]
    for a, b in taken:
        pieces = [piece for start, end in pieces
                  for piece in ((start, min(end, a)), (max(start, b), end))
                  if piece[1] - piece[0] >= HALF_HOUR]
    return [replace(draft, start=start, end=end) for start, end in pieces]


def after_sending(billed: list[Billed], drafts: list[Draft], config: Config) -> list[Billed]:
    """Kimai's entries as they would be once ``drafts`` are in. New ones get id 0."""
    rows = {entry.id: entry for entry in billed}
    new = []
    for draft in drafts:
        if draft.state == 'left_out':
            continue
        if draft.op == 'delete':
            rows.pop(draft.kimai_id or 0, None)
            continue
        project = config.project(draft.project)
        base = draft.base
        entry = Billed(draft.kimai_id or 0, draft.start, draft.end, draft.project,
                       project.name if project else base.name if base else '',
                       project.customer if project else base.customer if base else '',
                       draft.title)
        if draft.op == 'change':
            rows[entry.id] = entry
        else:
            new.append(entry)
    return sorted([*rows.values(), *new], key=lambda entry: entry.start)


def hours(rows: Iterable[Billed]) -> float:
    return sum(row.end - row.start for row in rows) / 3600


def customer_hours(rows: Iterable[Billed], start: int, end: int) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for row in rows:
        if start <= row.start < end:
            totals[row.customer] += (row.end - row.start) / 3600
    return dict(totals)


def day_warnings(config: Config, rows: list[Billed]) -> list[str]:
    """What is wrong with one day's hours as they would be after sending."""
    warnings = []
    over = hours(rows) - config.limits.day_hours
    if over > 0:
        warnings.append(f'{over:g} h over {config.limits.day_hours:g} h')
    ordered = sorted(rows, key=lambda row: row.start)
    if any(a.end > b.start for a, b in zip(ordered, ordered[1:])):
        warnings.append('Entries overlap')
    return warnings


def over_limit(config: Config, before: dict[str, float],
               after: dict[str, float]) -> dict[str, str]:
    """Customers whose month may not grow like this, and why. Lowering it is always fine."""
    return {customer: f'{customer}: {after[customer]:g} h this month would pass the limit '
                      f'of {limit:g} h.'
            for customer, (_, limit) in config.limits.month.items()
            if round(after.get(customer, 0), 4) > limit
            and round(after[customer] - before.get(customer, 0), 4) > 0}


def month_warnings(config: Config, totals: dict[str, float]) -> list[str]:
    warnings = []
    for customer, (target, limit) in config.limits.month.items():
        total = totals.get(customer, 0)
        if total > target:
            line = (f'over the limit of {limit:g} h' if total > limit
                    else f'past the target of {target:g} h')
            warnings.append(f'{customer}: {total:g} h this month, {line}')
    return warnings
