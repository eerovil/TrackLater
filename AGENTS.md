# Agent guide — TrackLater

TrackLater turns the traces of a work week (chat messages, commits, computer use) into draft
entries and sends the ones the owner approves to Kimai. Version 2 is a rewrite; what it does is
described in `docs/features/`, each scenario with its test.

**This repository is public.** No real hours, customers, projects, chat texts or keys in code,
tests, issues or pull requests. Settings live in `~/.config/tracklater.json`, the owner's own
guidebook in `~/.config/tracklater-guidebook.md`; redact every credential in logs and output.

## The parts

`config` `times` `store` ← `sources/*` `kimai` `checks` `ai` `edits` ← `sending` ← `jobs` ← `web`

A part uses only the ones before it (`tests/test_parts.py` holds the exact list).

- `kimai.py` has the one function that can change real records, and `sending.py` is the only
  caller of `write`. A draft is saved as `sending` before its request leaves.
- `checks.py` holds the billing rules. Do not repeat them in the page, a prompt or a guide.
- A failed read is an error to show, never an empty day.
- The page (`tracklater/static/`, plain JavaScript modules, no build step) shows what the server
  says and works out no rule or total itself. Put every text in it through `esc`.
- Times are stored as UTC seconds. Only `times.py` turns them into days and clocks.

## Running the tests

    uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e '.[test]'
    .venv/bin/playwright install chromium
    .venv/bin/pytest -q && .venv/bin/mypy && .venv/bin/flake8

They take under a minute and use a fake Kimai; `tests/test_page.py` drives the page in a browser. `Python application` on GitHub runs the same three.
Prove a pull request's head with them as an `agentdeck job --verification`.

## Trying it

    TRACKLATER_TRIAL=1 TRACKLATER_PORT=5099 .venv/bin/tracklater

A trial copy reads the real sources and Kimai but refuses every write, and keeps its drafts in
its own `trial.db`. Never try anything against the real Kimai without it.

## The running copy

bazzite runs version 2 as the user service `tracklater2.service` from its own checkout
`~/.local/share/tracklater/v2` (https://bazzite.taile8d16e.ts.net:5012, port 5011). It writes to the
real Kimai when Send is pressed, so never send from it without the owner's word. A merge does not
reach it by itself. To update it, in that folder:

    git fetch origin && git checkout --detach origin/master
    uv pip install --python .venv/bin/python --reinstall-package tracklater .
    systemctl --user restart tracklater2.service

Without `--reinstall-package` the old files stay in use. `tracklater2-read.timer` reads the sources
daily. Version 1 (`tracklater.service`, `src/`, `database.db`) is stopped and kept as the way back.
