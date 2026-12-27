"""The settings file, ~/.config/tracklater.json. Nothing here is ever sent to the page."""
import json
import os
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Project:
    id: str          # "group:Project name", also what the AI is given
    group: str
    name: str
    customer: str    # the customer's name in Kimai
    activity: int | None = None


@dataclass(frozen=True)
class Limits:
    day_hours: float = 8
    day_start: str = '06:00'      # before this and after day_end needs the person's yes
    day_end: str = '18:00'
    quiet_gap: int = 20           # minutes without a message that count as quiet
    quiet_minutes: int = 20       # quiet minutes that drop a half-hour
    mac_minutes: int = 10         # Mac use that keeps it anyway
    # customer name -> (target hours, hard limit)
    month: dict[str, tuple[float, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    timezone: str = 'Europe/Helsinki'
    kimai_url: str = ''
    kimai_key: str = field(default='', repr=False)
    projects: tuple[Project, ...] = ()
    emails: frozenset[str] = frozenset()
    repos: tuple[tuple[str, str], ...] = ()         # (path, group)
    git_fetch: bool = False
    mac_url: str = 'http://127.0.0.1:5600/api/0'
    keywords: tuple[tuple[str, str], ...] = ()      # (text in a window title, group)
    claude_dirs: tuple[str, ...] = ('~/.claude*/projects',)
    codex_dirs: tuple[str, ...] = ('~/.codex*/sessions',)
    chat_groups: tuple[tuple[str, str], ...] = ()   # (folder, group), deepest first
    not_work: tuple[str, ...] = ()
    agentdeck_db: str = '~/.local/share/agentdeck/agentdeck.db'
    codex_bin: str = 'codex'
    codex_model: str = 'gpt-5.6-sol'
    codex_effort: str = 'none'
    codex_timeout: int = 420
    guidebook: str = '~/.config/tracklater-guidebook.md'
    limits: Limits = Limits()
    hosts: tuple[str, ...] = ()                     # more names the page may be opened by
    trial: bool = False                             # true: nothing is ever written to Kimai

    def project(self, project_id: str | None) -> Project | None:
        return next((p for p in self.projects if p.id == project_id), None)


def real(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path)).rstrip('/')


def _groups(block: dict) -> list[tuple[str, dict]]:
    return [(name, data) for name, data in block.items()
            if name != 'global' and isinstance(data, dict)]


def _tuple(value: Any) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else tuple(value)


def parse(raw: dict, trial: bool = False) -> Config:
    kimai, git, mac, chats, codex, limits, web = (
        raw.get(name) or {} for name in
        ('KIMAI', 'GIT', 'ACTIVITYWATCH', 'CLAUDE', 'CODEX', 'LIMITS',
         'WEB'))
    kimai_all, git_all, mac_all, chats_all, codex_all = (
        block.get('global') or {} for block in (kimai, git, mac, chats, codex))
    projects = tuple(
        Project(f'{group}:{name}', group, name, data.get('NAME', group),
                int(data['ACTIVITY']) if data.get('ACTIVITY') else None)
        for group, data in _groups(kimai) for name in data.get('PROJECTS') or {})
    repos = tuple((real(path), group)
                  for group, data in _groups(git) for path in data.get('REPOS') or [])
    # A group's chats are those run in its DIRS, or in its repositories when it has none.
    own = {group: data['DIRS'] for group, data in _groups(chats) if data.get('DIRS')}
    folders = [(real(path), group) for group, paths in own.items() for path in paths]
    folders += [(path, group) for path, group in repos if group not in own]
    default = Config()
    plain = Limits()
    return Config(
        timezone=raw.get('TIMEZONE') or default.timezone,
        kimai_url=(kimai_all.get('URL') or '').rstrip('/'),
        kimai_key=kimai_all.get('API_KEY') or '',
        projects=projects,
        emails=frozenset(email.lower() for email in git_all.get('EMAILS') or []),
        repos=repos,
        git_fetch=bool(git_all.get('FETCH')),
        mac_url=(mac_all.get('BASE_URL') or default.mac_url).rstrip('/'),
        keywords=tuple((word, group) for group, data in _groups(mac)
                       for word in data.get('KEYWORDS') or []),
        claude_dirs=_tuple(chats_all.get('DIR') or default.claude_dirs),
        codex_dirs=_tuple(chats_all.get('CODEX_DIR') or default.codex_dirs),
        chat_groups=tuple(sorted(folders, key=lambda pair: len(pair[0]), reverse=True)),
        not_work=tuple(real(path) for path in chats_all.get('NOT_WORK') or []),
        agentdeck_db=chats_all.get('AGENTDECK_DB') or default.agentdeck_db,
        codex_bin=codex_all.get('BIN') or default.codex_bin,
        codex_model=codex_all.get('MODEL') or default.codex_model,
        codex_effort=codex_all.get('EFFORT') or default.codex_effort,
        codex_timeout=int(codex_all.get('TIMEOUT') or default.codex_timeout),
        guidebook=codex_all.get('GUIDEBOOK') or default.guidebook,
        limits=Limits(
            day_hours=float(limits.get('DAY_HOURS', plain.day_hours)),
            day_start=limits.get('DAY_START', plain.day_start),
            day_end=limits.get('DAY_END', plain.day_end),
            quiet_gap=int(limits.get('QUIET_GAP', plain.quiet_gap)),
            quiet_minutes=int(limits.get('QUIET_MINUTES', plain.quiet_minutes)),
            mac_minutes=int(limits.get('MAC_MINUTES', plain.mac_minutes)),
            month={name: (float(pair['TARGET']), float(pair['MAX']))
                   for name, pair in (limits.get('MONTH') or {}).items()},
        ),
        hosts=_tuple(web.get('HOSTS') or ()),
        trial=trial,
    )


def load() -> Config:
    path = os.environ.get('TRACKLATER_CONFIG') or os.path.expanduser('~/.config/tracklater.json')
    with open(path, encoding='utf-8') as f:
        return parse(json.load(f), trial=os.environ.get('TRACKLATER_TRIAL') == '1')
