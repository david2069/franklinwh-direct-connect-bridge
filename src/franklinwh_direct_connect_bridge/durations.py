"""One way to write a length of time (owner 2026-12-07): "1h 39m 1s", never "5941 s".

Used by notifications, the Bridge log and the UI's server-side text, so a drop-out, a
dispatch and a restart all read the same way.
"""
from __future__ import annotations


def fmt_duration(seconds: float | int | None, *, with_seconds: bool = True) -> str:
    """``1h 39m 1s``, ``3m 37s``, ``45s``; ``with_seconds=False`` rounds to the minute
    (``1h 5m``, ``45m``, and ``0m`` for under half a minute). None is "an unknown time"."""
    if seconds is None:
        return "an unknown time"
    s = max(0, int(round(float(seconds))))
    if not with_seconds:
        m = int(round(s / 60))
        h, m = divmod(m, 60)
        return f"{h}h {m}m" if h and m else f"{h}h" if h else f"{m}m"
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    if h:
        return f"{h}h {m}m {sec}s"
    if m:
        return f"{m}m {sec}s"
    return f"{sec}s"
