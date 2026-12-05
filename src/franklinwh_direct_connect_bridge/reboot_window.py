"""A requested aGate reboot, while it is in progress (#1077, owner 2026-12-06).

*"need to be smart - reboot was requested and notifications a topnavbar / pills need to be
aware of this fact awaiting reboot"*

A window opens when the aGate accepts a reboot (or the link drops as it starts), and ends
when the poller reads real values again after the aGate was seen down, or after LIMIT_S.
While it is open:

* the generic "aGate is UNREACHABLE" / "reachable again" notifications are not sent; the
  reboot's own ones are (rebooting, back after N, not back after 10 min);
* the top bar's connection pill says **Rebooting** instead of Reconnecting / Offline /
  Starting up.

Memory only: a bridge restart mid-reboot simply forgets the window (nothing then holds
the generic notifications back), which errs on telling the user too much.
"""
from __future__ import annotations

import threading
import time

#: The longest a reboot is waited for; then "not back" and the window closes.
LIMIT_S = 10 * 60

_lock = threading.Lock()
_open: dict[str, dict] = {}     # gateway id -> {"since", "by", "source", "down"}

#: The clock; a test replaces it.
clock = time.time


def start(gateway_id: str, *, by: str = "", source: str = "ui", now: float | None = None) -> dict:
    """The aGate accepted a reboot: open the window (a second request restarts it)."""
    w = {"since": float(now if now is not None else clock()), "by": by or "", "source": source,
         "down": False}
    with _lock:
        _open[gateway_id] = w
    return dict(w)


def active(gateway_id: str | None, now: float | None = None) -> dict | None:
    """The open window for this gateway, or None."""
    if not gateway_id:
        return None
    with _lock:
        w = _open.get(gateway_id)
        return dict(w) if w else None


def observe(gateway_id: str, *, ok: bool, starting: bool = False,
            now: float | None = None) -> tuple[str, float] | None:
    """One poll's result while a window is open. Returns ``("back", seconds)`` when the
    aGate reads real values again after it was seen down, ``("not_back", seconds)`` at the
    limit, else None. Either closes the window."""
    ts = float(now if now is not None else clock())
    with _lock:
        w = _open.get(gateway_id)
        if not w:
            return None
        took = ts - w["since"]
        if not ok or starting:
            w["down"] = True
        elif w["down"]:
            del _open[gateway_id]
            return ("back", took)
        if took >= LIMIT_S:
            del _open[gateway_id]
            return ("not_back", took)
    return None


def took_text(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def reset() -> None:
    """Test hook."""
    with _lock:
        _open.clear()
