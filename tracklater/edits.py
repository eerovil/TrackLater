"""What the person does to entries by hand. Each change is saved as a draft."""
from collections import Counter
from dataclasses import replace
from typing import Any

from .config import Config
from .store import Conflict, Draft, Store
from .times import Clock

AROUND = 1800           # how far from a new entry to look for what it was about
WEIGHT = {'chats': 120, 'git': 300}   # seconds one message or commit is worth beside Mac use
LEFT_OUT = 'Left out by you'
NEW = 'New entry'


class Edits:
    def __init__(self, config: Config, clock: Clock, store: Store) -> None:
        self.config = config
        self.clock = clock
        self.store = store

    def add(self, data: dict[str, Any]) -> Draft:
        """A new entry. Without a project or title they come from the traces around it."""
        draft = self._with(Draft(0, 0, None, '', own=True), data)
        projects, titles = self.hints(draft.start, draft.end)
        return self.store.add_draft(replace(
            draft, project=draft.project or (projects[0] if projects else None),
            title=draft.title or (titles[0] if titles else NEW),
            options={'projects': projects, 'titles': titles}))

    def edit(self, draft_id: int, data: dict[str, Any]) -> Draft:
        draft = self.store.draft(draft_id)
        if not draft or draft.rev != data.get('rev'):
            raise Conflict('The entry was changed or sent meanwhile.')
        if draft.op == 'delete':
            raise ValueError('This entry is to be deleted. Undo that first.')
        return self.store.edit_draft(self._with(draft, data))

    def drop(self, draft_id: int, data: dict[str, Any]) -> None:
        """Remove a new entry, or undo a waiting change to one in Kimai."""
        self.store.drop_draft(draft_id, data.get('rev') or 0)

    def change_billed(self, entry_id: int, data: dict[str, Any]) -> Draft:
        """A change to an entry in Kimai, or with ``delete`` its removal, waiting for Send."""
        base = self.store.billed_one(entry_id)
        if not base:
            raise Conflict('This entry is no longer in Kimai.')
        draft = Draft(base.start, base.end, base.project, base.title, kimai_id=base.id,
                      op='delete' if data.get('delete') else 'change', base=base, own=True)
        return self.store.add_draft(draft if data.get('delete') else self._with(draft, data))

    def _with(self, draft: Draft, data: dict[str, Any]) -> Draft:
        """``draft`` with the fields given in ``data``. Times come as a day and two clocks."""
        if 'start' in data or 'end' in data or not draft.end:
            day, first, last = (str(data.get(name) or '') for name in ('day', 'start', 'end'))
            start, end = self.clock.at(day, first), self.clock.at(day, last)
            if not start < end <= start + 86400:
                raise ValueError('The end must be after the start, within a day.')
            draft = replace(draft, start=start, end=end)
        if data.get('project') and data['project'] != draft.project:
            if not self.config.project(data['project']):
                raise ValueError('This project is not in the settings.')
            draft = replace(draft, project=data['project'])
        if str(data.get('title') or '').strip():
            draft = replace(draft, title=str(data['title']).strip()[:255])
        if 'left_out' in data and draft.op == 'create':   # added back, it keeps its reason
            draft = replace(draft, state='left_out' if data['left_out'] else 'draft',
                            reason=draft.reason or (LEFT_OUT if data['left_out'] else ''))
        return draft

    def hints(self, start: int, end: int) -> tuple[list[str], list[str]]:
        """Likely projects and titles for a span, the best first."""
        weights: Counter[str] = Counter()
        subjects: dict[str, list[str]] = {}
        for trace in self.store.traces(start - AROUND, end + AROUND):
            if trace.group:
                weights[trace.group] += WEIGHT.get(trace.source, trace.seconds)
                if trace.source == 'git':
                    subject = trace.text.split('\n', 1)[0].split('] - ', 1)[-1]
                    subjects.setdefault(trace.group, []).append(subject[:255])
        groups = [group for group, _ in weights.most_common()]
        projects = [p.id for group in groups for p in self.config.projects if p.group == group]
        titles = [title for group in groups for title in subjects.get(group, [])]
        if not projects:   # nothing to go by: go on with what came before it
            week = start - 7 * 86400
            before = [(e.end, e.project) for e in self.store.billed(week, start) if e.project]
            before += [(d.end, d.project) for d in self.store.drafts(week, start) if d.project]
            projects = [project for _, project in sorted(before, reverse=True)]
        return list(dict.fromkeys(projects))[:4], list(dict.fromkeys(titles))[:4]
