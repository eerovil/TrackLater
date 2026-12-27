"""Commits: they say which client and what was done, not when the person worked."""
import os
import subprocess

from ..config import Config
from ..store import Trace

TIMEOUT = 120
MAX_FILES = 12
MAINLINES = ('refs/remotes/origin/HEAD', 'refs/heads/main', 'refs/heads/master',
             'refs/remotes/origin/main', 'refs/remotes/origin/master')


def _git(repo: str, *args: str) -> str:
    # Never ask for a password: a missing one must fail, not hang.
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    done = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True,
                          errors='replace', timeout=TIMEOUT, env=env)
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[:200] or f'git {args[0]} failed')
    return done.stdout


def _mainline(repo: str, since: str) -> set[str]:
    refs = _git(repo, 'for-each-ref', '--format=%(refname)', *MAINLINES).split()
    return set(_git(repo, 'rev-list', since, *refs, '--').split()) if refs else set()


def _branch(ref: str) -> str:
    for prefix in ('refs/heads/', 'refs/remotes/origin/', 'refs/remotes/'):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def read_repo(repo: str, group: str, emails: frozenset[str], start: int, end: int) -> list[Trace]:
    since = f'--since=@{start}'
    main = _mainline(repo, since)
    log = _git(repo, 'log', '--branches', '--remotes', '--source', since, '--name-only',
               '--diff-merges=first-parent', '--format=%x00%H%x1f%at%x1f%ae%x1f%S%x1f%s')
    name = os.path.basename(repo)
    traces = []
    for block in log.split('\0')[1:]:
        head, *files = [line for line in block.splitlines() if line.strip()]
        sha, at, email, ref, subject = head.split('\x1f', 4)
        when = int(at)
        if email.lower() not in emails or not start <= when < end:
            continue
        branch = 'main' if sha in main else _branch(ref)
        lines = [f'{name} [{branch}] - {subject}', *files[:MAX_FILES]]
        if len(files) > MAX_FILES:
            lines.append(f'... and {len(files) - MAX_FILES} more')
        traces.append(Trace('git', sha, when, when, group, '\n'.join(lines)))
    return traces


def read(config: Config, start: int, end: int) -> tuple[list[Trace], list[str]]:
    """The traces, and what could not be read."""
    found: dict[tuple[int, str], Trace] = {}
    problems = []
    for repo, group in config.repos:
        try:
            if config.git_fetch:
                _git(repo, 'fetch', '--all', '--quiet')
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            problems.append(f'{os.path.basename(repo)} could not be updated: {error}')
        try:
            for trace in read_repo(repo, group, config.emails, start, end):
                # A rebased or copied commit keeps its author time and subject.
                subject = trace.text.split('\n', 1)[0].split('] - ', 1)[-1]
                found.setdefault((trace.start, subject), trace)
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            problems.append(f'{os.path.basename(repo)}: {error}')
    return list(found.values()), problems
