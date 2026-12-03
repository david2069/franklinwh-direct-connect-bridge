"""The aGate's firmware version, remembered per gateway so an update is seen even when it
happened while the bridge was stopped or restarting (owner 2026-12-03: V12R02B60D00 →
V12R02B65D00 went unnoticed because the last version lived only in the poller's memory)."""
from __future__ import annotations

KEY = "firmware_last:{}"

#: Without a store (no metrics database) the poller's own run is all there is.
_memory: dict[str, str] = {}


def observe(store, gateway_id: str, version: str | None) -> str | None:
    """Record ``version`` for the gateway. Returns the previous version when it changed,
    else None (also for the first version seen, and when nothing was read)."""
    if not version:
        return None
    key = KEY.format(gateway_id)
    try:
        before = store.get_config(key) if store is not None else _memory.get(key)
    except Exception:                                           # noqa: BLE001
        before = _memory.get(key)
    if before == version:
        return None
    try:
        if store is not None:
            store.set_config(key, version)
    except Exception:                                           # noqa: BLE001
        pass
    _memory[key] = version
    return before or None


def message(label: str, before: str, after: str) -> str:
    return (f"{label}: aGate firmware {before} → {after}. Behaviours can differ — "
            "re-verify writes and re-scan cmdTypes.")
