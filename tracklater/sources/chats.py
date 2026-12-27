"""The messages the person typed to Claude Code and Codex: the best sign of being at work.

Only the person's own words count, but agents write into the same chats. AgentDeck keeps a
log of what a person sent from its pages, for 30 days: where it covers a chat, its times are
used and the transcript gives only the folder and the text. Elsewhere, and in side chats, which
the log leaves out, automatic texts are recognised by how they begin. The texts stay in the
local database; the AI never gets them.
"""
import glob
import json
import os
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from hashlib import sha256
from multiprocessing import get_context
from typing import Any, NamedTuple

from ..config import Config, real
from ..store import Trace

TEXT_CHARS = 1000
MANY_FILES = 200    # from here on it pays to start helper processes
# What AgentDeck, Claude Code and Codex write into a chat on their own.
AUTOMATIC = (
    'Context:', 'AgentDeck', 'Your queued job', 'You are AgentDeck', 'Routine notice:',
    'You are the Work agent for', 'This session is being continued', 'Your Mac command',
    'I approve the spec. Remove possible', 'The previous account', 'Your previous turn failed',
    'The AgentDeck runtime', 'You are a side chat', '[Request interrupted',
    'Continue the work from this AgentDeck chat',
    'Continue the work from the earlier part of this AgentDeck chat',
    'Write a concise self-contained handoff', 'The boss lifted the pause',
    'The boss tapped Run it now', 'Deck notes that came while', '(From the deck:',
    'Start new work from here: file it', 'Without calling any tool',
    'Base directory for this skill', 'Sub-issue ', 'Keeper step ',
    'The person answered sub-issue', 'The Work passed review', 'The Work needs changes',
    'The Work cannot merge yet', 'This chat moved from', 'Note from the AgentDeck agent',
    'A temporary secret named', 'The design reviewer posted', 'Review of ',
    'The live check reads', '# AGENTS.md instructions',
)
# AgentDeck's wrappers around the person's own words, which are group 1.
WRAPPERS = (
    re.compile(r'Deck notes that came .*--- The message itself follows\. ---\s*(.*)'),
    re.compile(r'\(From the deck: .*?`\.\)\s*(.*)'),
    re.compile(r'Start new work from here: .*?The work, in my words: (.*?)'
               r'(?: - Write the issue from this .*)?$'),
    re.compile(r'The person answered from the question box:\s*(.*)'),
    re.compile(r'My answer to your question:\s*(.*)'),
)
# Answers the deck or another chat gave in the person's place.
STAND_IN = re.compile(r'Automatic stand-in reply|\(Answered for the owner by')
ANSWER = 'Answer: '
CHOICE = re.compile(r'"(.*?)"="(.*?)"')
ANSWERED = ('Your questions have been answered:', 'The user answered:')


# A side chat's own part begins with this; what comes before is a copy of its main chat. Only a
# text that starts so counts, not one that quotes it.
SIDE_CHAT = re.compile(rb'(?<!\\)"\(From the deck: you are the side chat of chat ')
DELIVERY = 3600    # how long a sent message may wait before the agent reads it
SESSION = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


class Message(NamedTuple):
    time: float
    text: str


class Transcript(NamedTuple):
    folder: str | None
    messages: list[Message]             # the person's own
    side: int | None = None             # from which message on it is a side chat


class DeckLog(NamedTuple):
    since: float                        # it knows nothing before this
    chats: dict[str, str]               # a transcript's session id -> the chat it belongs to
    sends: dict[str, list[float]]       # chat -> when the person sent something to it


def deck_log(path: str) -> DeckLog:
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        return DeckLog(float('inf'), {}, {})
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=10)
    try:
        sends = defaultdict(list)
        for chat, at in db.execute('SELECT chat_id, at FROM chat_person_sends ORDER BY at'):
            sends[chat].append(datetime.fromisoformat(at).timestamp())
        chats = {key.rsplit(':', 1)[-1]: chat for chat, key in
                 db.execute('SELECT chat_id, session_key FROM chat_legs')}
    finally:
        db.close()
    return DeckLog(min((t[0] for t in sends.values()), default=float('inf')), chats, sends)


def own_words(text: str) -> str | None:
    """What the person wrote in a message, or None when it is all automatic."""
    text = ' '.join(text.split())
    if STAND_IN.search(text):
        return None
    for wrapper in WRAPPERS:
        match = wrapper.match(text)
        if match:
            text = match.group(1)
    if not text or text.startswith(AUTOMATIC):
        return None
    return text


def _answer(content: Any) -> str:
    """What the person chose in a question box, or '' when this is something else."""
    if isinstance(content, list):
        content = ' '.join(str(b.get('text') or '') for b in content if isinstance(b, dict))
    text = ' '.join(str(content or '').split())
    if STAND_IN.search(text):
        return ''
    text = next((text.split(mark, 1)[1].strip() for mark in ANSWERED if mark in text), '')
    pairs = CHOICE.findall(text)
    if pairs:   # the answer first: the question can be long
        text = '; '.join(f'{answer} (to: {question})' for question, answer in pairs)
    return ANSWER + text if text else ''


def _typed(content: Any) -> str | None:
    """The typed part of a message's content. Blocks that open with a tag are added by the
    programs, except what the person pasted."""
    if isinstance(content, str):
        content = [{'type': 'text', 'text': content}]
    if not isinstance(content, list):
        return None
    parts, image, answer = [], False, ''
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get('type')
        if kind in ('text', 'input_text'):
            text = (block.get('text') or '').strip()
            if not text.startswith('<') or text.startswith('<pasted_content'):
                parts.append(text)
        elif kind == 'tool_result':
            answer = answer or _answer(block.get('content'))
        elif kind in ('image', 'input_image'):
            image = True
    text = own_words(' '.join(parts)) if any(parts) else None
    return text or answer or (
        '(image)' if image and not any(parts) else None)


def _claude_line(data: dict) -> str | None:
    if data.get('isSidechain') or data.get('isMeta') or data.get('isCompactSummary'):
        return None
    if data.get('type') == 'user':
        return _typed((data.get('message') or {}).get('content'))
    # A message sent while Claude was working is stored as an attachment.
    sent = data.get('attachment')
    if (isinstance(sent, dict) and sent.get('type') == 'queued_command'
            and sent.get('commandMode') == 'prompt' and not sent.get('isMeta')):
        return _typed(sent.get('prompt'))
    return None


def _wanted(line: bytes) -> bool:
    """A cheap look before parsing: most of a transcript is tool output."""
    if b'"queued_command"' in line or b'"session_meta"' in line:
        return True
    if b'"type":"user"' in line:
        return b'"tool_result"' not in line or b'answered:' in line
    return b'"role":"user"' in line


def read_file(path: str) -> Transcript:
    folder = side = None
    messages: list[Message] = []
    with open(path, 'rb') as f:
        for line in f:
            if not _wanted(line):
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue   # a line still being written
            if not isinstance(data, dict):
                continue
            if side is None and SIDE_CHAT.search(line):
                side = len(messages)
            payload = data.get('payload')
            if isinstance(payload, dict):   # Codex
                if data.get('type') == 'session_meta':
                    if isinstance(payload.get('source'), dict):
                        return Transcript(None, [])     # a helper's chat, started by an agent
                    folder = folder or payload.get('cwd')
                    continue
                text = _typed(payload.get('content')) if (
                    data.get('type') == 'response_item' and payload.get('role') == 'user'
                ) else None
            else:
                folder = folder or data.get('cwd')
                text = _claude_line(data)
            if text and data.get('timestamp'):
                when = datetime.fromisoformat(data['timestamp']).timestamp()
                messages.append(Message(when, text))
    return Transcript(folder, messages, side)


def _try_file(path: str) -> Transcript | str:
    """What ``read_file`` gives, or the name of the error."""
    try:
        return read_file(path)
    except (OSError, ValueError) as error:
        return type(error).__name__


def _read_all(paths: list[str]) -> Iterable[Transcript | str]:
    """Every file, in order. Weeks of transcripts are gigabytes, so half the cores share
    them. "spawn", as copying a process that runs threads can hang it."""
    if len(paths) < MANY_FILES:
        return map(_try_file, paths)
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2), get_context('spawn')) as pool:
        return list(pool.map(_try_file, paths, chunksize=20))


def _files(config: Config, since: int) -> Iterator[str]:
    patterns = [os.path.join(d, '*', '*.jsonl') for d in config.claude_dirs]
    patterns += [os.path.join(d, '*', '*', '*', '*.jsonl') for d in config.codex_dirs]
    for pattern in patterns:
        for path in glob.iglob(os.path.expanduser(pattern)):
            # A transcript last written before the range holds nothing in it.
            if os.path.getmtime(path) >= since:
                yield path


def _id(message: Message) -> str:
    return f'{message.time}-{sha256(message.text.encode()).hexdigest()[:10]}'


def _inside(folder: str, parent: str) -> bool:
    return folder == parent or folder.startswith(parent + '/')


def _dated(times: list[float], messages: list[Message]) -> Iterator[Message]:
    """Each send with the text the agent got next, when there is one."""
    waiting = sorted(messages)
    for time in times:
        while waiting and waiting[0].time < time - 5:
            waiting.pop(0)
        found = waiting and waiting[0].time < time + DELIVERY
        yield Message(time, waiting.pop(0).text if found else '(message)')


def read(config: Config, start: int, end: int) -> tuple[list[Trace], list[str]]:
    seen: dict[Message, str] = {}           # message -> folder
    problems = []
    try:
        deck = deck_log(config.agentdeck_db)
    except (sqlite3.Error, ValueError) as error:
        deck = DeckLog(float('inf'), {}, {})
        problems.append(f"AgentDeck's log could not be read ({type(error).__name__})")
    folders: dict[str, str] = {}
    sent: dict[str, set[Message]] = defaultdict(set)
    paths = list(_files(config, start))
    for path, found in zip(paths, _read_all(paths)):
        if isinstance(found, str):
            problems.append(f'A chat could not be read ({found})')
            continue
        folder = real(found.folder) if found.folder else ''
        ids = SESSION.findall(os.path.basename(path))
        chat = deck.chats.get(ids[-1]) if ids else None
        if chat and folder:
            folders[chat] = folder
        for index, message in enumerate(found.messages):
            own_side = found.side is not None and index >= found.side
            if (chat and not own_side and message.time >= deck.since
                    and not message.text.startswith(ANSWER)):
                sent[chat].add(message)
            else:
                # A branched or resumed chat repeats the earlier messages in a new file.
                seen.setdefault(message, folder)
    if not paths:
        problems.append('No chat transcripts were found')
    for chat, times in deck.sends.items():
        for message in _dated(times, list(sent[chat])):
            seen.setdefault(message, folders.get(chat, ''))
    helpers = real('~/.local/share/agentdeck-helpers')
    traces = []
    for message, folder in seen.items():
        if not start <= message.time < end or any(
                _inside(folder, parent) for parent in (helpers, *config.not_work)):
            continue
        at = int(message.time)
        text = message.text if len(message.text) <= TEXT_CHARS else (
            message.text[:TEXT_CHARS - 1] + '…')
        group = next((g for parent, g in config.chat_groups if _inside(folder, parent)), None)
        label = os.path.basename(folder) or 'chat'
        traces.append(Trace('chats', _id(message), at, at, group, f'{label}: {text}'))
    return traces, problems
