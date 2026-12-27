# TrackLater

Forgot to track your time? TrackLater gathers what your work week left behind and turns it into
billed hours:

- the messages you typed to Claude Code and Codex,
- your git commits,
- your computer use from [ActivityWatch](https://activitywatch.net).

An AI (the [Codex CLI](https://github.com/openai/codex)) drafts each day's entries from them.
TrackLater leaves out the half-hours you were not there, asks about weekends and evenings, and
points out long days and full months. You correct the drafts and press Send, and only then do they
go to [Kimai](https://www.kimai.org).

Version 2 is a rewrite and not released yet: the server is ready, the page is being built. For
Toggl, Clockify, Jira, Taiga, GitHub, Slack or Thyme, use version 1.6.1.

## Running

Needs Python 3.12 and, for drafting, a signed-in `codex`.

    pip install .
    tracklater

It listens on http://127.0.0.1:5000 only. To use it from elsewhere, put a private proxy such as
`tailscale serve` in front: TrackLater has no sign-in of its own.

| Variable | Meaning |
|---|---|
| `TRACKLATER_PORT` | another port |
| `TRACKLATER_CONFIG` | another settings file |
| `TRACKLATER_DB` | another database file (default `~/.local/share/tracklater/tracklater.db`) |
| `TRACKLATER_TRIAL=1` | a trial copy: never writes to Kimai, and has its own database |

## Settings

`~/.config/tracklater.json`. A settings file of version 1 works as it is. A *group* is one client:
the same name in each block ties its Kimai projects, repositories, folders and words together.

```json
{
    "TIMEZONE": "Europe/Helsinki",
    "KIMAI": {
        "global": {"URL": "https://kimai.example.com", "API_KEY": "your-api-token"},
        "acme": {
            "NAME": "Acme Ltd",
            "PROJECTS": {"Development": "default", "Support": "default"},
            "ACTIVITY": 1
        }
    },
    "GIT": {
        "global": {"EMAILS": ["you@example.com"], "FETCH": false},
        "acme": {"REPOS": ["/home/you/acme-shop"]}
    },
    "CLAUDE": {
        "global": {"NOT_WORK": ["/home/you/hobby"]},
        "acme": {"DIRS": ["/home/you/acme-shop", "/home/you/acme-docs"]}
    },
    "ACTIVITYWATCH": {
        "global": {"BASE_URL": "http://127.0.0.1:5600/api/0"},
        "acme": {"KEYWORDS": ["acme-shop", "Acme"]}
    },
    "LIMITS": {
        "DAY_HOURS": 8, "DAY_START": "06:00", "DAY_END": "18:00",
        "QUIET_GAP": 20, "QUIET_MINUTES": 20, "MAC_MINUTES": 10,
        "MONTH": {"Acme Ltd": {"TARGET": 100, "MAX": 120}}
    },
    "CODEX": {"global": {"MODEL": "gpt-5.6-sol", "EFFORT": "none", "TIMEOUT": 420}},
    "WEB": {"HOSTS": ["time.example.com"]}
}
```

- **KIMAI**: `NAME` is the customer and `PROJECTS` its projects, as written in Kimai. Without
  `ACTIVITY` the project's first one is used.
- **CLAUDE**: `DIRS` are the folders whose chats belong to the client; without it, its `REPOS`.
  Chats in `NOT_WORK` are ignored, and any other folder counts as work. `DIR` and `CODEX_DIR` say
  where the transcripts are, when not in `~/.claude*/projects` and `~/.codex*/sessions`.
- **LIMITS**: a half-hour is left out when `QUIET_MINUTES` of it fall in pauses of `QUIET_GAP`
  minutes or more between your messages, unless the computer was used for `MAC_MINUTES`. Past
  `TARGET` hours a month Send asks first; past `MAX` it refuses. Without `MONTH` there is no
  limit.
- **WEB**: more host names the page may be opened by, beside this computer's and `*.ts.net`.
- Your own rules for the AI go in `~/.config/tracklater-guidebook.md`. They are added to
  [the general ones](tracklater/guidebook.md).

What leaves your computer: the AI gets times, commit subjects, folder names and earlier titles, never
chat texts or window titles. Kimai gets what you send.

## Web addresses

JSON in and out. Every write needs `Content-Type: application/json`; an error is
`{"error": "why"}`. Times go in as a day and clocks (`"day": "2026-03-06", "start": "08:00"`;
`"25:30"` is half past one the next night), and come out as clocks and as UTC seconds (`from`, `to`).

| Address | Does |
|---|---|
| `GET /` | the page, `tracklater/static/index.html` |
| `GET /api/week?day=` | the week around a day: entries, drafts, hours, warnings, what was read and when |
| `GET /api/traces?day=` | the raw traces of a day |
| `GET /api/job` | how the running fetch or fill is doing |
| `POST /api/fetch` `{first, last}` | read the sources and Kimai |
| `POST /api/fill` `{first, last, replace}` | draft the days; `replace` also those that have hours or drafts |
| `POST /api/cancel` `{}` | stop it; finished days stay |
| `POST /api/drafts` `{day, start, end, project, title}` | a new draft; without project or title they come from the traces |
| `POST /api/drafts/<id>` `{rev, ...}` | change it; `left_out: false` adds it back |
| `DELETE /api/drafts/<id>` `{rev}` | remove it, or undo a waiting change |
| `POST /api/kimai/<id>` `{...}` or `{delete: true}` | a change to an entry in Kimai, waiting for Send |
| `POST /api/send` `{drafts: [{id, rev}], accepted}` | send; if it answers with `warnings`, nothing was sent: show them and send again with them as `accepted` |

## Contributing

See [AGENTS.md](AGENTS.md) for the parts and the tests, and [docs/features](docs/features) for
what the program does.
