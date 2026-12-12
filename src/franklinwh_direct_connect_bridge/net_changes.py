"""When an aGate's network last changed, and why (#1183).

The Network tab's probes are a snapshot. Without this it kept showing a snapshot from
before a Wi-Fi change or a drop-out, and said "probed just now" (owner, 2026-12-12): the
tab showed the internet as unreachable minutes after the aGate was back on it. Each
change the bridge sees is noted here; the open Network tab compares it with the time of
its own probe, marks older results stale and probes again.

What notes a change:
* the poller's link to the aGate going down or coming back (``poller``);
* a network read, by the poller or by any probe, finding a different link in use, a
  different interface state, or the aGate's cloud link changed (:func:`observe`);
* a Wi-Fi change sent by this bridge: a join, a reconnect, an automatic try (``app``).

In memory only: after a restart there is no earlier probe to be stale.
"""
from __future__ import annotations

import threading
import time

#: The ``net_*`` facts whose change makes a probe out of date.
WATCHED = ("net_cloud_via", "net_in_use", "net_cloud", "net_if_wifi", "net_if_eth",
           "net_if_4g")

_lock = threading.Lock()
_last: dict[str, dict] = {}          # gateway id -> {"ts", "reason"}
_seen: dict[str, dict] = {}          # gateway id -> the watched facts last read


def note(gateway_id: str, reason: str, now: float | None = None) -> None:
    """Record that ``gateway_id``'s network changed now, for ``reason``."""
    if not gateway_id:
        return
    with _lock:
        _last[gateway_id] = {"ts": float(now if now is not None else time.time()),
                             "reason": reason}


def last(gateway_id: str) -> dict | None:
    """The last change for ``gateway_id`` ({"ts", "reason"}), or None."""
    with _lock:
        got = _last.get(gateway_id)
        return dict(got) if got else None


def _word(v) -> str:
    """A machine value as people read it: the Wi-Fi link value is spelled Wi-Fi (glossary)."""
    return "none" if v in (None, "", "None") else {"wifi": "Wi-Fi"}.get(str(v).lower(), str(v))


def observe(gateway_id: str, net_state: dict | None, now: float | None = None) -> bool:
    """A network read of ``gateway_id``: note a change when a watched fact differs from the
    last read. The first read is not a change. True when a change was noted."""
    if not gateway_id or not net_state:
        return False
    cur = {k: net_state.get(k) for k in WATCHED if k in net_state}
    if not cur:
        return False
    with _lock:
        prev = _seen.get(gateway_id)
        _seen[gateway_id] = {**(prev or {}), **cur}
    if prev is None:
        return False
    if cur.get("net_cloud_via") is not None and prev.get("net_cloud_via") is not None \
            and cur["net_cloud_via"] != prev["net_cloud_via"]:
        note(gateway_id, f"the link changed from {_word(prev['net_cloud_via'])} to "
                         f"{_word(cur['net_cloud_via'])}", now)
        return True
    if "net_cloud" in cur and "net_cloud" in prev and cur["net_cloud"] != prev["net_cloud"] \
            and None not in (cur["net_cloud"], prev["net_cloud"]):
        note(gateway_id, f"the aGate's cloud link changed to {_word(cur['net_cloud']).lower()}", now)
        return True
    changed = [k for k in cur if k in prev and cur[k] != prev[k]]
    if changed:
        note(gateway_id, "the aGate's network changed", now)
        return True
    return False


def reset() -> None:
    """Forget everything (tests)."""
    with _lock:
        _last.clear()
        _seen.clear()
