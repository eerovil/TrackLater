"""Computer use from ActivityWatch: when the person was at the keyboard, and in what window.

Kept as five-minute slots. ``seconds`` is how long the computer was in use inside the slot.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import requests

from ..config import Config
from ..store import Trace
from ..times import overlap

SLOT = 300
TIMEOUT = 30
TOP_WINDOWS = 6
Span = tuple[float, float]


def _get(config: Config, path: str, **params: str) -> Any:
    # ActivityWatch refuses requests whose Host is not its own address.
    reply = requests.get(config.mac_url + path, params=params, timeout=TIMEOUT,
                         headers={'Host': '127.0.0.1'})
    reply.raise_for_status()
    return reply.json()


def _span(event: dict) -> Span:
    start = datetime.fromisoformat(event['timestamp']).timestamp()
    return start, start + (event.get('duration') or 0)


def merge(spans: list[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        elif end > start:
            merged.append((start, end))
    return merged


def _kind(bucket: dict) -> str | None:
    return {'currentwindow': 'window', 'afkstatus': 'afk'}.get(bucket.get('type', ''))


def _title(event: dict) -> str:
    data = event.get('data') or {}
    return ' - '.join(str(data[key]) for key in ('app', 'title', 'url') if data.get(key))[:100]


def slots(windows: list[dict], active: list[Span],
          keywords: tuple[tuple[str, str], ...]) -> list[Trace]:
    """One trace per five minutes with any use in it."""
    used: Counter[int] = Counter()
    titles: dict[int, Counter[str]] = defaultdict(Counter)
    edges: dict[int, Span] = {}

    def pieces(start: float, end: float) -> list[tuple[int, float, float]]:
        first = int(start // SLOT)
        return [(n, max(start, n * SLOT), min(end, (n + 1) * SLOT))
                for n in range(first, int(end // SLOT) + 1) if overlap(
                    start, end, n * SLOT, (n + 1) * SLOT)]

    for start, end in active:
        for slot, a, b in pieces(start, end):
            used[slot] += round(b - a)
            low, high = edges.get(slot, (a, b))
            edges[slot] = min(low, a), max(high, b)
    for event in windows:
        start, end = _span(event)
        title = _title(event)
        for a, b in active:
            if title and overlap(start, end, a, b):
                for slot, low, high in pieces(max(start, a), min(end, b)):
                    titles[slot][title] += round(high - low)
    traces = []
    for slot, (low, high) in sorted(edges.items()):
        groups: Counter[str] = Counter()
        for title, seconds in titles[slot].items():
            for group in {group for word, group in keywords if word in title}:
                groups[group] += seconds
        top = groups.most_common(1)
        text = '\n'.join(f'{seconds}s - {title}'
                         for title, seconds in titles[slot].most_common(TOP_WINDOWS))
        if used[slot]:
            traces.append(Trace('mac', str(slot), int(low), max(int(high), int(low) + 1),
                                top[0][0] if top and top[0][1] else None,
                                text or 'In use', min(used[slot], SLOT)))
    return traces


def read(config: Config, start: int, end: int) -> tuple[list[Trace], list[str]]:
    when = {'start': datetime.fromtimestamp(start, timezone.utc).isoformat(),
            'end': datetime.fromtimestamp(end, timezone.utc).isoformat()}
    windows: list[dict] = []
    active: list[Span] = []
    hosts: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    try:
        for name, bucket in _get(config, '/buckets/').items():
            kind = _kind(bucket)
            if kind:
                hosts[bucket.get('hostname', '')][kind] += _get(
                    config, f'/buckets/{quote(name, safe="")}/events', limit='-1', **when)
        for kinds in hosts.values():
            windows += kinds['window']
            # Without its presence watcher a computer's open windows are all there is.
            active += ([_span(event) for event in kinds['afk']
                        if (event.get('data') or {}).get('status') == 'not-afk']
                       if 'afk' in kinds else [_span(event) for event in kinds['window']])
    except (requests.RequestException, ValueError, KeyError) as error:
        return [], [f'ActivityWatch did not answer ({type(error).__name__})']
    if not hosts:
        return [], ['ActivityWatch has no window or presence data']
    inside = [(max(a, start), min(b, end)) for a, b in active if overlap(a, b, start, end)]
    return slots(windows, merge(inside), config.keywords), []
