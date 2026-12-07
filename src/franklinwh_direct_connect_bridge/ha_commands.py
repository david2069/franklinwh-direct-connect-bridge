"""Home Assistant commands: off the MQTT thread, one at a time per gateway, once per tap.

Until 2026-12-05 every HA command ran on the paho network thread. A write takes seconds,
so a second tap queued behind the first and then ran as a second write; and the control
showed its old value until the next poll (30 s), which prompted that second tap.

Now (owner 2026-12-05):

* :class:`CommandWorker` runs each gateway's commands in a worker thread, in the order they
  came. An identical command (same key and payload) that arrives while the same one is
  pending or running is ignored, and Last Command Result says so.
* :func:`run` checks the Control Locks (control_lock), writes, and republishes the control
  state at once: with the value the write's read-back proved, else the value the aGate last
  reported, never an assumed one. It then asks the poller for an early poll.
"""
from __future__ import annotations

import logging
import queue
import threading

from . import command_feedback, control_lock

log = logging.getLogger("franklinwh_direct_connect_bridge.ha_commands")

#: Number keys that only stage a Battery Command value: not commands to the aGate.
STAGE_KEYS = frozenset({"battery_command_power", "battery_command_power_pct",
                        "battery_command_duration", "battery_command_target_soc"})


def audit_action(key: str, payload: str) -> tuple[str, str]:
    """The Audit trail action and detail an HA control key and payload are recorded as."""
    on = str(payload).strip().upper() == "ON"
    if key == "operating_mode":
        return "set_mode", f"mode={payload}"
    if key == "off_grid":
        return ("go_off_grid", "go off-grid") if on else ("reconnect_grid", "reconnect to grid")
    if key.startswith("smart_circuit_"):
        return "smart_circuit", f"circuit={key.rsplit('_', 1)[-1]} {'on' if on else 'off'}"
    if key.startswith("reserve_soc_"):
        return "set_reserve", f"mode={key.removeprefix('reserve_soc_')} soc={payload}%"
    if key == "battery_command":
        return "battery_command", str(payload)
    return key, str(payload)


def is_command(key: str) -> bool:
    """Whether an HA control message is a command to the aGate (Sent / result)."""
    return key not in STAGE_KEYS and key not in control_lock.KEYS


def reported_state(gw) -> dict:
    """The state to republish: what the aGate last reported, with the Battery Command
    entities as they are now (#705, #1030)."""
    from . import battery_control as _bc
    host = gw.active_host or gw.configured_host
    st = dict(gw.last_state or {})
    st.update(_bc.ha_state(host))
    for k in _bc.FEEDBACK_KEYS:
        st.pop(k, None)
    st.update(_bc.force_feedback(host))
    return st


def _unreachable(e: Exception) -> bool:
    try:
        from franklinwh_direct_connect_api.transport import TransportError
    except Exception:  # noqa: BLE001
        TransportError = OSError                     # noqa: N806
    return isinstance(e, (OSError, TimeoutError, TransportError))


def run(key: str, payload: str, *, settings, gw, client, store, publish_state=None,
        request_poll=None) -> str:
    """Run one HA command on ``gw`` and answer it. Never raises."""
    from .publish import handle_command
    gid = gw.id
    host = gw.active_host or gw.configured_host

    def _publish(st):
        if publish_state is not None:
            try:
                publish_state(st)
            except Exception as e:  # noqa: BLE001
                log.debug("[%s] State not republished: %s", gid, e)

    def _poll():
        if request_poll is not None:
            try:
                request_poll()
            except Exception as e:  # noqa: BLE001
                log.debug("[%s] Early poll not requested: %s", gid, e)

    locked = control_lock.check(store, gid, key, payload)
    if locked:
        action, detail = audit_action(key, payload)
        res = f"refused: locked: {locked['detail']}"
        log.warning("[%s] Home Assistant control %s=%s %s", gid, key, payload, res)
        if store is not None:
            store.log_control_event(action, gateway_id=gid, source="ha", detail=detail,
                                    result=res[:200], ok=False,
                                    outcome={"result": "refused", "message": locked["message"],
                                             "detail": locked["detail"]})
        _publish(reported_state(gw))      # the control shows the reported value again
        return res

    try:
        result = handle_command(key, payload, settings=settings, client=client, store=store,
                                host=host, gateway=gw)
    except Exception as e:  # noqa: BLE001 — every outcome is answered
        action, detail = audit_action(key, payload)
        short = "aGate not reachable" if _unreachable(e) else type(e).__name__
        res = f"failed: {type(e).__name__}: {e}"
        log.warning("[%s] Control %s failed: %s", gid, key, e)
        if store is not None and is_command(key):
            store.log_control_event(action, gateway_id=gid, source="ha", detail=detail,
                                    result=res[:200], ok=False,
                                    outcome={"result": "failed", "message": f"Failed: {short}",
                                             "detail": res})
        _publish(reported_state(gw))
        _poll()
        return res
    log.info("[%s] Control %s=%s -> %s", gid, key, payload, result)

    if key in ("operating_mode", "off_grid") or key.startswith("smart_circuit_"):
        st = reported_state(gw)
        proven: dict = {}
        if key == "operating_mode" and result.endswith(": ok, confirmed"):
            proven["mode"] = payload
        elif key.startswith("smart_circuit_") and result.endswith(": confirmed"):
            proven[f"circuit_{key.rsplit('_', 1)[-1]}_on"] = payload.strip().upper() == "ON"
        # Off-grid: an accepted 1723 write proves nothing yet; the early poll reads it.
        if proven:
            st.update(proven)
            gw.last_state = {**(gw.last_state or {}), **proven}
        _publish(st)
        _poll()
    elif key.startswith("battery_command"):
        # Show the new value or force now, not at the next poll (#705).
        _publish(reported_state(gw))
    return result


class CommandWorker:
    """One gateway's HA commands, run in order in their own thread."""

    def __init__(self, name: str, runner, on_duplicate=None):
        self.name = name
        self._runner = runner               # runner(key, payload)
        self._on_duplicate = on_duplicate   # on_duplicate(key, payload)
        self._q: queue.Queue = queue.Queue()
        self._pending: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stopped = False

    def submit(self, key: str, payload: str) -> bool:
        """Queue a command; False (and nothing queued) when the same one is pending or
        running."""
        item = (key, payload)
        with self._lock:
            if self._stopped:
                return False
            if item in self._pending:
                dup = True
            else:
                dup = False
                self._pending.append(item)
                if self._thread is None or not self._thread.is_alive():
                    self._thread = threading.Thread(target=self._loop, daemon=True,
                                                    name=f"ha-commands:{self.name}")
                    self._thread.start()
        if dup:
            log.warning("[%s] Control %s=%s ignored: the same command is already pending "
                        "or running", self.name, key, payload)
            if self._on_duplicate is not None:
                try:
                    self._on_duplicate(key, payload)
                except Exception:  # noqa: BLE001
                    pass
            return False
        self._q.put(item)
        return True

    def _loop(self) -> None:
        while True:
            item = self._q.get()
            try:
                if item is None:
                    return
                try:
                    self._runner(*item)
                except Exception as e:  # noqa: BLE001 — a bad command never kills the worker
                    log.warning("[%s] Control %s failed: %s", self.name, item[0], e)
                finally:
                    with self._lock:
                        if item in self._pending:
                            self._pending.remove(item)
            finally:
                self._q.task_done()

    def join(self) -> None:
        """Wait until every queued command has run (tests)."""
        self._q.join()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            running = self._thread is not None and self._thread.is_alive()
        if running:
            self._q.put(None)


def on_message(key: str, payload: str, *, settings, gw, store, worker: CommandWorker,
               writes_enabled: bool) -> None:
    """An inbound HA control message, on the MQTT thread: lock switches change at once;
    commands get "Sent" and go to the worker. Kept short: no device I/O here."""
    gid = gw.id
    if key in control_lock.KEYS:
        on = str(payload).strip().upper() == "ON"
        control_lock.set_lock(store, gid, key, on)
        return
    if not writes_enabled:
        log.warning("[%s] Control '%s' ignored — writes are disabled", gid, key)
        if is_command(key):
            command_feedback.refused(gid, "Refused: writes are off in the bridge",
                                     "writes are disabled (set allow_writes to enable)")
        return
    if is_command(key):
        with worker._lock:
            dup = (key, payload) in worker._pending
        if not dup:
            action, detail = audit_action(key, payload)
            command_feedback.sent(gid, action, detail, source="ha")
    worker.submit(key, payload)
