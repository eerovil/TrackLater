"""Ask the AI for one day's entries. It gets times, commits and file names, never chat texts
or window titles, and it only ever proposes: what it returns becomes drafts."""
import json
import os
import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from importlib.resources import files

from .config import Config
from .store import Draft, Trace
from .times import HALF_HOUR, Clock

SESSION_GAP = 1800     # a shorter pause does not end a work session
GROUP_GAP = 900
MESSAGE_SPAN = 120
COMMIT_SPAN = 300
Span = tuple[int, int]

_TEXT = {'type': 'string'}
_OPTIONS = {'type': 'array', 'items': _TEXT, 'minItems': 1, 'maxItems': 4}
_FIELDS = {'start': _TEXT, 'end': _TEXT, 'project': _TEXT, 'title': _TEXT,
           'project_options': _OPTIONS, 'title_options': _OPTIONS}
SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['entries'],
    'properties': {'entries': {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False,
        'properties': _FIELDS, 'required': list(_FIELDS)}}}}

TASK = '''You reconstruct one day's billing entries from commits, computer use and the times the
person typed chat messages. Follow the guidebook below exactly.

================ GUIDEBOOK ================
{guidebook}
================ END GUIDEBOOK ================

Allowed projects (use these exact strings, nothing else):
{projects}
{titles}
The day, in local time:
{signal}

TASK: write the entries for {day}.
- Start from the WORK SESSIONS line: it is the day's real shape. Round each session outward to
  :00 or :30 and tile it end to end: inside a session one entry ends where the next begins.
  Unbilled time is only between sessions.
- When the sessions are built from chat messages, commits outside them are agents working alone.
  Never bill them or stretch a session to them; they only tell the client and the title.
- A client with two or more components (commit prefix, branch or folder) of two or more commits
  each gets one entry per component, over that component's own hours, with its own title.
- A title needs commits or activity inside its own entry.
- project_options and title_options: up to four good alternatives, the best first, starting
  with the one you chose.
- Times are HH:MM on the 24 hour clock. Entries never overlap. No work: an empty list.
'''


class AiError(Exception):
    """The AI gave no usable answer."""


def bridge(spans: Iterable[Span], gap: int) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start - merged[-1][1] <= gap:
            merged[-1] = merged[-1][0], max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged


def signal(clock: Clock, day: str, traces: list[Trace]) -> str:
    """A day's traces as text, or '' when there are none."""
    def shown(spans: list[Span]) -> str:
        return ', '.join(f'{clock.shown(day, a)}-{clock.shown(day, b)}' for a, b in spans)

    chats: dict[str, list[Span]] = defaultdict(list)
    mac: dict[str, list[Span]] = defaultdict(list)
    commits = []
    for trace in traces:
        if trace.source == 'chats':
            chats[trace.group or 'other work'].append((trace.start, trace.start + MESSAGE_SPAN))
        elif trace.source == 'mac' and trace.group:   # without a group it may be leisure
            mac[trace.group].append((trace.start, trace.end))
        elif trace.source == 'git':
            commits.append(trace)
    present = [span for spans in (*chats.values(), *mac.values()) for span in spans]
    basis = 'typed chat messages and computer use'
    if not chats:
        present += [(c.start - COMMIT_SPAN, c.start + COMMIT_SPAN) for c in commits]
        basis = 'computer use and commits; no chat messages this day'
    if not present:
        return ''
    lines = [f'WORK SESSIONS ({basis}): {shown(bridge(present, SESSION_GAP))}']
    for name, groups in (('Chat messages', chats), ('Computer use', mac)):
        if groups:
            lines.append(f'{name} per group (which client, not whether at work):')
            lines += [f'  {group}: {shown(bridge(spans, GROUP_GAP))}'
                      for group, spans in sorted(groups.items())]
    if commits:
        lines.append('Commits:')
        for commit in commits:
            subject, *names = commit.text.split('\n')
            folders = list(dict.fromkeys(os.path.dirname(n) or n for n in names))[:3]
            lines.append(f'  {clock.shown(day, commit.start)} {commit.group} {subject[:140]}'
                         + (f' ({", ".join(folders)})' if folders else ''))
    return '\n'.join(lines)


def prompt(config: Config, day: str, text: str, titles: list[str]) -> str:
    guidebook = files('tracklater').joinpath('guidebook.md').read_text(encoding='utf-8')
    own = os.path.expanduser(config.guidebook)
    if os.path.exists(own):
        with open(own, encoding='utf-8') as f:
            guidebook += '\n\n' + f.read()
    earlier = ('\nTitles used lately; use one again only if this day\'s work continues it:\n'
               + '\n'.join(f'- {title}' for title in titles) + '\n') if titles else ''
    return TASK.format(guidebook=guidebook, day=day, signal=text, titles=earlier,
                       projects='\n'.join(f'- {p.id}' for p in config.projects))


def ask(config: Config, text: str) -> str:
    """Run Codex once, in an empty folder and without the person's own Codex settings."""
    with tempfile.TemporaryDirectory() as folder:
        schema, answer = os.path.join(folder, 'schema.json'), os.path.join(folder, 'answer.json')
        with open(schema, 'w', encoding='utf-8') as f:
            json.dump(SCHEMA, f)
        command = [config.codex_bin, 'exec', '--model', config.codex_model,
                   '--config', f'model_reasoning_effort="{config.codex_effort}"',
                   '--sandbox', 'read-only', '--ephemeral', '--ignore-user-config',
                   '--ignore-rules', '--skip-git-repo-check', '--color', 'never',
                   '--output-schema', schema, '--output-last-message', answer, '-']
        try:
            done = subprocess.run(command, input=text, capture_output=True, text=True,
                                  timeout=config.codex_timeout, cwd=folder)
        except FileNotFoundError:
            raise AiError('Codex is not installed here') from None
        except subprocess.TimeoutExpired:
            raise AiError('Codex took too long') from None
        if done.returncode or not os.path.exists(answer):
            raise AiError('Codex failed: ' + (done.stderr or done.stdout).strip()[-300:])
        with open(answer, encoding='utf-8') as f:
            return f.read()


def entries(config: Config, clock: Clock, day: str, answer: str) -> list[Draft]:
    """The answer as drafts on whole half-hours that do not overlap."""
    known = {project.id for project in config.projects}
    drafts: list[Draft] = []
    try:
        for item in json.loads(answer)['entries']:
            if item['project'] not in known:
                raise ValueError(f'unknown project {item["project"]!r}')
            until = '24:00' if item['end'] == '00:00' else item['end']
            start, end = clock.at(day, item['start']), clock.at(day, until)
            if end <= start:
                raise ValueError(f'{item["start"]}-{item["end"]} ends before it starts')
            start -= start % HALF_HOUR
            end += -end % HALF_HOUR
            title = item['title'].strip()[:255] or 'Work'
            projects = [p for p in item['project_options'] if p in known]
            drafts.append(Draft(start, end, item['project'], title, options={
                'projects': list(dict.fromkeys([item['project'], *projects]))[:4],
                'titles': list(dict.fromkeys([title, *item['title_options']]))[:4]}))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise AiError(f'The AI\'s answer could not be used: {error}') from error
    kept: list[Draft] = []
    for draft in sorted(drafts, key=lambda d: d.start):
        start = max(draft.start, kept[-1].end) if kept else draft.start
        if draft.end - start >= HALF_HOUR:
            kept.append(Draft(start, draft.end, draft.project, draft.title,
                              options=draft.options))
    return kept
