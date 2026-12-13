"""MQTT publishing + Home Assistant discovery."""
import logging

log = logging.getLogger("franklinwh_direct_connect_bridge.publish")


def handle_command(key: str, payload: str, *, settings, client, store=None,
                   host: str | None = None, gateway=None) -> str:
    """Route one HA control message to a write that takes effect.

    Smart-circuit schedules are NOT exposed: the gateway accepts and discards them. A
    reserve SoC goes through the cloud (C2), never the local API, which discards it; it
    is written to ``gateway``'s own serial, with the same checks as the REST route.
    """
    from .entities import MODE_ALIAS, mode_options

    if key == "operating_mode":
        from .. import sed_switch
        alias = MODE_ALIAS.get(payload)
        listed = mode_options(getattr(gateway, "last_summary", None))
        sed = sed_switch.is_sed(payload)
        why = short = None
        if listed is not None and payload not in listed:
            why = short = "not in this aGate's mode list"
        elif sed:
            # #1145: through the FranklinWH cloud when it is signed in for this gateway;
            # Direct Connect has no way to switch to it (#1015).
            why = sed_switch.refusal(settings, gateway)
            short = sed_switch.short_refusal(why) if why else None
        elif not alias and listed is not None:
            # Listed by the aGate, but the library switches only TOU / Self / Backup.
            why = (f"the bridge can't switch to {payload}; switch to it in the "
                   "FranklinWH app")
            short = "switch to it in the FranklinWH app"
        elif not alias:
            return f"unknown mode '{payload}'"
        st = store if store is not None else _store(settings)
        if why:
            # Refused, not silently ignored: nothing is written, the select keeps the mode
            # the aGate reports, and the refusal is in the log and the Audit trail.
            res = f"mode -> {payload}: refused: {why}"
            log.warning("[%s] Home Assistant %s", getattr(gateway, "id", "?"), res)
            if st is not None:
                # Last Command Result says why in its state (#1154), not only "Refused".
                st.log_control_event("set_mode", gateway_id=getattr(gateway, "id", None),
                                     source="ha", detail=f"mode={payload}",
                                     result=res[:200], ok=False,
                                     outcome={"result": "refused",
                                              "message": f"Refused: {short}",
                                              "detail": res})
            return res
        if sed:
            try:
                out = sed_switch.switch(settings, gateway, host)
            except Exception as e:  # noqa: BLE001 — sign-in/transport: reported, never raised
                out = {"ok": False, "detail": str(e) or type(e).__name__}
            ok = bool(out.get("ok"))
            res = (f"mode -> {payload} (cloud): "
                   + ("ok, confirmed" if out.get("confirmed") else
                      f"ok: {out.get('detail')}" if ok else f"failed: {out.get('detail')}"))
            if st is not None:
                st.log_control_event("set_mode", gateway_id=getattr(gateway, "id", None),
                                     source="ha", detail=f"mode={payload}",
                                     result=res[:200], ok=ok)
            return res
        out = client.set_mode(settings, alias, host=host)
        ok = bool(out.get("ok", True))
        # A changed current_id proves it (as the Control tab's); unchanged can't be told
        # apart from asking for the mode it was already in.
        b, a = out.get("current_id_before"), out.get("current_id_after")
        proven = ok and None not in (a, b) and a != b
        res = f"mode -> {payload}: {('ok, confirmed' if proven else 'ok') if ok else out}"
        # The Audit trail records it like the Control tab's mode change (#130).
        if st is not None:
            st.log_control_event("set_mode", gateway_id=getattr(gateway, "id", None),
                                 source="ha", detail=f"mode={payload}",
                                 result=res[:200], ok=ok)
        return res

    if key.startswith("smart_circuit_"):
        try:
            circuit = int(key.rsplit("_", 1)[1])
        except (IndexError, ValueError):
            return f"bad control key '{key}'"
        on = payload.upper() == "ON"
        out = client.set_smart_circuit(settings, circuit, on, host=host)
        # result:0 only means the frame parsed; the read-back is what proves it.
        res = (f"circuit {circuit} -> {'on' if on else 'off'}: "
               f"{'confirmed' if out.get('confirmed') else 'NOT confirmed'}")
        _record(store, settings, gateway, "smart_circuit",
                f"circuit={circuit} {'on' if on else 'off'}", res, bool(out.get("ok", True)))
        return res

    if key == "off_grid":
        # 1723, the same write as POST /api/offgrid. The off-grid floor is that route's
        # default; HA has no field for it.
        on = payload.upper() == "ON"
        out = client.set_offgrid(settings, on, host=host)
        res = (f"off-grid -> {'go off-grid' if on else 'reconnect'}: "
               f"{'accepted' if out.get('ok') else out}")
        _record(store, settings, gateway, "go_off_grid" if on else "reconnect_grid",
                "go off-grid" if on else "reconnect to grid", res, bool(out.get("ok")))
        return res

    if key.startswith("reserve_soc_"):
        from .. import providers
        mode = key.removeprefix("reserve_soc_")
        if mode not in ("tou", "self"):
            # Emergency Backup's reserve is fixed at 100 %; nothing else is a mode.
            return f"unknown control '{key}'"
        if gateway is None:
            return "reserve: no gateway"
        refused = providers.cloud_target_refusal(
            settings, serial=gateway.serial,
            serial_locked=bool(getattr(gateway, "serial_locked", False)),
            is_mock=bool(getattr(gateway, "is_mock", False)))
        if refused:
            return f"reserve {mode}: {refused}"
        try:
            soc = int(round(float(payload)))
        except ValueError:
            return f"reserve {mode}: not a number: {payload!r}"
        detail = f"mode={mode} soc={soc}%"
        try:
            out = providers.set_reserve(settings, mode, soc, serial=gateway.serial.upper())
        except Exception as e:  # noqa: BLE001 — the result IS the answer, logged by the caller
            res = f"reserve {mode} -> {soc}%: failed: {type(e).__name__}: {e}"
            _record(store, settings, gateway, "set_reserve", detail, res, False)
            return res
        if not out.get("ok"):                     # #846: the cloud's reply code
            res = f"reserve {mode} -> {soc}%: failed: {out.get('detail') or out}"
            _record(store, settings, gateway, "set_reserve", detail, res, False)
            return res
        res = f"reserve {mode} -> {soc}%: accepted by the cloud, not yet confirmed by the aGate"
        _record(store, settings, gateway, "set_reserve", detail, res, True)
        return res

    if key.startswith("battery_command"):
        # The Battery tab's Battery Command (#705): a number stages a value, the select
        # runs it on this gateway. allow_writes is checked by the caller, as for every
        # control; battery_control checks the Modbus path itself.
        from .. import battery_control
        staged = battery_control.stage(key, payload)
        if staged is not None:
            return f"{key} -> {payload}: {staged['result']}"
        if key != "battery_command":
            return f"unknown control '{key}'"
        if payload not in battery_control.COMMANDS:
            return f"unknown battery command '{payload}'"
        if not host:
            return "battery command: no gateway host to reach over Modbus"

        def _soc():
            return ((getattr(gateway, "last_state", None) or {}).get("soc")
                    if gateway is not None else None)
        st = store if store is not None else _store(settings)
        out = battery_control.run_command(
            payload, host=host, gateway_id=getattr(gateway, "id", None), soc_getter=_soc,
            store=st, source="ha", ended_by="released from Home Assistant")
        res = f"battery command -> {payload}: {out.get('result', '')}"
        _record(st, settings, gateway, "battery_command", payload, res, bool(out.get("ok")))
        return res

    return f"unknown control '{key}'"


def _record(store, settings, gateway, action: str, detail: str, result: str,
            ok: bool | None, outcome: dict | None = None) -> None:
    """One Home Assistant command in the Audit trail, which also makes it HA's Last Command
    and Last Command Result (command_feedback)."""
    st = store if store is not None else _store(settings)
    if st is None:
        return
    kw = {"outcome": outcome} if outcome else {}
    st.log_control_event(action, gateway_id=getattr(gateway, "id", None), source="ha",
                         detail=detail, result=str(result)[:200], ok=ok, **kw)


def _store(settings):
    """The metrics store, for the dispatch record; None when it is off."""
    try:
        from ..db import get_store
        return get_store(settings)
    except Exception:  # noqa: BLE001
        return None
