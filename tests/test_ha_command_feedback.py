"""HA command feedback, the duplicate-tap guard and the Control Locks (owner 2026-12-05).

Touch screens make accidental taps easy. A control reverted until the next poll, so it was
tapped again and the second tap ran as a second write; the result reached only the log;
and Go Off-Grid fired on one tap.
"""
import json
import threading
import time

import pytest

from franklinwh_direct_connect_bridge import (command_feedback, config, control_lock, db,
                                              ha_commands, scheduler, state)
from franklinwh_direct_connect_bridge.publish import entities
from franklinwh_direct_connect_bridge.publish import mqtt_publisher as mp

GW = "gw-fb"


@pytest.fixture(autouse=True)
def _clean():
    command_feedback.reset()
    control_lock.reset()
    state.register_gateway(GW, "192.0.2.10", "House")
    yield
    command_feedback.reset()
    control_lock.reset()
    state.unregister_gateway(GW)


@pytest.fixture
def store():
    return db.get_store(config.get_settings())


def _gw():
    gw = state.get_gateway(GW)
    gw.last_state = {"mode": "Time-of-Use", "circuit_1_on": False,
                     "off_grid_requested_on": False}
    return gw


class _Client:
    def __init__(self, *, mode_after=2, circuit_confirmed=True, delay=0.0, ok=True):
        self.calls, self.mode_after, self.cc = [], mode_after, circuit_confirmed
        self.delay, self.ok, self.threads = delay, ok, []

    def _hit(self, what):
        self.threads.append(threading.current_thread().name)
        self.calls.append(what)
        if self.delay:
            time.sleep(self.delay)

    def set_mode(self, s, alias, host=None):
        self._hit(("mode", alias))
        return {"ok": self.ok, "result": 0, "current_id_before": 1,
                "current_id_after": self.mode_after}

    def set_smart_circuit(self, s, n, on, host=None):
        self._hit(("circuit", n, on))
        return {"ok": True, "confirmed": self.cc}

    def set_offgrid(self, s, on, soc=5, host=None):
        self._hit(("offgrid", on))
        return {"ok": self.ok, "result": 0}


def _feed():
    got = []
    command_feedback.subscribe(GW, got.append)
    return got


def _run(key, payload, client, store, published=None, polls=None):
    return ha_commands.run(key, payload, settings=config.get_settings(), gw=_gw(),
                           client=client, store=store,
                           publish_state=(published.append if published is not None else None),
                           request_poll=(lambda: polls.append(1)) if polls is not None else None)


def _worker(client, store, published=None, polls=None):
    return ha_commands.CommandWorker(
        GW, lambda k, v: _run(k, v, client, store, published, polls),
        on_duplicate=lambda k, v: command_feedback.refused_duplicate(GW))


def _send(worker, key, payload, store, writes=True):
    ha_commands.on_message(key, payload, settings=config.get_settings(), gw=_gw(),
                           store=store, worker=worker, writes_enabled=writes)


# ── 1. Last Command and Last Command Result ──────────────────────────────────────────────
def test_sent_then_the_final_result(store):
    got = _feed()
    c = _Client()
    w = _worker(c, store)
    control_lock.set_lock(store, GW, "lock_operating_mode", False)
    _send(w, "operating_mode", "Self-Consumption", store)
    w.join()
    w.stop()
    assert got[0]["result"] == "sent" and got[0]["message"] == "Sent: Self-Consumption…"
    assert got[0]["command"] == "Operating mode → Self-Consumption" and got[0]["source"] == "ha"
    assert got[-1]["result"] == "confirmed" and got[-1]["message"] == "Confirmed: Self-Consumption"
    assert got[-1]["time"] and got[-1]["detail"]
    row = store.control_log(gateway_id=GW)[0]
    assert row["action"] == "set_mode" and row["source"] == "ha" and row["ok"] == 1


def test_an_unchanged_mode_is_accepted_not_confirmed(store):
    got = _feed()
    _run("operating_mode", "Self-Consumption", _Client(mode_after=1), store)
    assert got[-1]["result"] == "accepted" and got[-1]["message"] == "Accepted: Self-Consumption"


def test_every_ha_command_is_answered(store):
    got = _feed()
    _run("smart_circuit_1", "ON", _Client(), store)
    assert got[-1]["command"] == "Smart circuit → Circuit 1 on"
    assert got[-1]["result"] == "confirmed"
    _run("smart_circuit_2", "OFF", _Client(circuit_confirmed=False), store)
    assert got[-1]["result"] == "accepted"
    control_lock.set_lock(store, GW, "lock_grid", False)
    _run("off_grid", "ON", _Client(), store)
    assert got[-1]["command"] == "Off-grid → Go off-grid" and got[-1]["result"] == "accepted"


def test_an_unreachable_agate_is_failed_in_plain_words(store):
    got = _feed()

    class _Down(_Client):
        def set_mode(self, *a, **k):
            raise OSError("timed out")
    _run("operating_mode", "Self-Consumption", _Down(), store)
    assert got[-1]["result"] == "failed" and got[-1]["message"] == "Failed: aGate not reachable"
    assert store.control_log(gateway_id=GW)[0]["ok"] == 0


def test_messages_are_short_sentences():
    p = command_feedback._payload("set_mode", "mode=" + "X" * 200, "ha", "confirmed", "", 0)
    assert len(p["message"]) <= command_feedback.MESSAGE_MAX and p["message"].endswith("…")


def test_the_web_ui_is_answered_too(store, monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module
    from franklinwh_direct_connect_bridge import client as client_module
    got = _feed()
    monkeypatch.setattr(client_module, "set_mode", lambda *a, **k: {
        "ok": True, "result": 0, "current_id_before": 1, "current_id_after": 2})
    r = TestClient(app_module.create_app()).post(f"/api/mode?gateway={GW}",
                                                  json={"mode": "self", "confirm": True})
    assert r.status_code == 200
    assert got[-1]["source"] == "ui" and got[-1]["command"] == "Operating mode → Self-Consumption"
    assert got[-1]["result"] == "confirmed"


def test_the_scheduler_is_answered_too(store):
    got = _feed()
    out = scheduler.run_action({"kind": "set_mode", "mode": "self"},
                               settings=config.get_settings(), client=_Client(), store=store,
                               snapshot={}, host="192.0.2.10", gateway_id=GW,
                               schedule_name="Evening")
    assert out.endswith(": ok")
    assert got[-1]["source"] == "scheduler" and got[-1]["result"] == "accepted"
    assert got[-1]["command"].startswith("Operating mode → Self-Consumption")
    row = store.control_log(gateway_id=GW)[0]
    assert row["source"] == "scheduler" and "Evening" in row["detail"]


def test_a_scheduler_dry_run_is_not_a_command(store):
    got = _feed()
    scheduler.run_action({"kind": "offgrid", "on": True}, settings=config.get_settings(),
                         client=_Client(), store=store, snapshot={}, gateway_id=GW,
                         dry_run=True)
    assert got == [] and store.control_log(gateway_id=GW) == []


def test_setup_changes_are_not_commands(store):
    got = _feed()
    store.log_control_event("site_edit", gateway_id=GW, source="ui", result="saved", ok=True)
    assert got == []


def test_a_restart_shows_the_latest_command_from_the_audit_trail(store):
    store.log_control_event("go_off_grid", gateway_id=GW, source="ui", detail="x",
                            result="accepted", ok=True)
    command_feedback.reset()
    got = []
    command_feedback.subscribe(GW, got.append, store)
    assert got and got[0]["command"] == "Off-grid → Go off-grid"


def test_last_command_entities_on_their_own_topic():
    cfgs = dict(entities.discovery_configs("abc", {}, "p", "homeassistant")[0])
    lc = cfgs["homeassistant/sensor/fwh_dc_abc/last_command/config"]
    lr = cfgs["homeassistant/sensor/fwh_dc_abc/last_command_result/config"]
    assert lc["name"] == "Last Command" and lr["name"] == "Last Command Result"
    assert lc["state_topic"] == lr["state_topic"] == "p/abc/last_command"
    assert lc["unique_id"] == "fwh_dc_abc_last_command"
    assert "source" in lc["json_attributes_template"] and "time" in lc["json_attributes_template"]
    assert "'result'" in lr["json_attributes_template"]
    assert "'detail'" in lr["json_attributes_template"]


def test_existing_unique_ids_are_unchanged():
    ids = {c["unique_id"] for _t, c in entities.discovery_configs("abc", {}, "p", "h")[0]}
    for k in ("operating_mode", "off_grid", "smart_circuit_1", "battery_command", "soc", "mode"):
        assert f"fwh_dc_abc_{k}" in ids


# ── 2. state republished at once ─────────────────────────────────────────────────────────
def test_a_proven_write_is_republished_at_once_with_an_early_poll(store):
    pub, polls = [], []
    _run("operating_mode", "Self-Consumption", _Client(), store, pub, polls)
    assert pub[-1]["mode"] == "Self-Consumption" and polls
    _run("smart_circuit_1", "ON", _Client(), store, pub, polls)
    assert pub[-1]["circuit_1_on"] is True


def test_an_unconfirmed_write_keeps_the_reported_value(store):
    pub, polls = [], []
    _run("operating_mode", "Self-Consumption", _Client(mode_after=1), store, pub, polls)
    assert pub[-1]["mode"] == "Time-of-Use" and polls
    _run("smart_circuit_1", "ON", _Client(circuit_confirmed=False), store, pub, polls)
    assert pub[-1]["circuit_1_on"] is False
    control_lock.set_lock(store, GW, "lock_grid", False)
    _run("off_grid", "ON", _Client(), store, pub, polls)
    assert pub[-1]["off_grid_requested_on"] is False and len(polls) == 3


# ── 3. off the MQTT thread, once per tap ─────────────────────────────────────────────────
def test_commands_run_off_the_mqtt_thread(store):
    c = _Client()
    w = _worker(c, store)
    _send(w, "smart_circuit_1", "ON", store)
    w.join()
    w.stop()
    assert c.threads == [f"ha-commands:{GW}"]
    assert c.threads[0] != threading.current_thread().name


def test_a_second_identical_tap_is_ignored_once(store):
    got = _feed()
    c = _Client(delay=0.3)
    w = _worker(c, store)
    _send(w, "smart_circuit_1", "ON", store)
    _send(w, "smart_circuit_1", "ON", store)
    assert got[-1]["message"] == "Already running: second tap ignored"
    assert got[-1]["result"] == "refused" and "duplicate" in got[-1]["detail"]
    w.join()
    _send(w, "smart_circuit_1", "ON", store)     # once it has run, a new tap runs again
    w.join()
    w.stop()
    assert c.calls == [("circuit", 1, True), ("circuit", 1, True)]


def test_different_commands_run_in_order(store):
    c = _Client(delay=0.05)
    w = _worker(c, store)
    for k, v in (("smart_circuit_1", "ON"), ("smart_circuit_2", "ON"),
                 ("smart_circuit_1", "OFF")):
        _send(w, k, v, store)
    w.join()
    w.stop()
    assert c.calls == [("circuit", 1, True), ("circuit", 2, True), ("circuit", 1, False)]


def test_staging_a_number_is_not_a_command(store):
    got = _feed()
    w = _worker(_Client(), store)
    _send(w, "battery_command_power", "3000", store)
    w.join()
    w.stop()
    assert got == [] and store.control_log(gateway_id=GW) == []


def test_writes_off_is_answered(store):
    got = _feed()
    c = _Client()
    w = _worker(c, store)
    _send(w, "smart_circuit_1", "ON", store, writes=False)
    w.join()
    w.stop()
    assert c.calls == [] and got[-1]["result"] == "refused"


# ── 4. Control Locks ─────────────────────────────────────────────────────────────────────
def test_defaults_are_fwhai_s():
    p = control_lock.payload(GW)
    assert p["control_lock"] == "ON" and p["lock_grid"] == "ON"
    assert p["lock_operating_mode"] == "OFF" and p["lock_battery_dispatch"] == "OFF"
    assert control_lock.UNLOCK_TTL_SECONDS == 300


@pytest.mark.parametrize("lock,key,payload,message", [
    ("lock_grid", "off_grid", "ON",
     "Grid disconnect locked: turn off Lock Grid Disconnect"),
    ("lock_operating_mode", "operating_mode", "Self-Consumption",
     "Operating mode locked: turn off Lock Operating Mode to switch"),
    ("lock_battery_dispatch", "battery_command", "Force Charge",
     "Battery dispatch locked: turn off Lock Battery Dispatch"),
])
def test_each_lock_refuses_with_the_switch_to_turn_off(store, lock, key, payload, message):
    got, pub = _feed(), []
    control_lock.set_lock(store, GW, lock, True)
    c = _Client()
    res = _run(key, payload, c, store, pub)
    assert c.calls == [] and res.startswith("refused: locked")
    assert got[-1]["message"] == message and got[-1]["result"] == "refused"
    assert "Control Lock" in got[-1]["detail"] and "5 minutes" in got[-1]["detail"]
    assert len(got[-1]["message"]) <= command_feedback.MESSAGE_MAX
    row = store.control_log(gateway_id=GW)[0]
    assert row["ok"] == 0 and row["source"] == "ha"
    assert pub and pub[-1]["off_grid_requested_on"] is False     # reported value again


def test_reconnect_is_never_locked(store):
    c = _Client()
    _run("off_grid", "OFF", c, store)
    assert c.calls == [("offgrid", False)]


def test_staging_is_not_a_dispatch(store):
    control_lock.set_lock(store, GW, "lock_battery_dispatch", True)
    assert control_lock.check(store, GW, "battery_command_power", "3000") is None


def test_master_off_suspends_then_re_arms(store):
    got = []
    control_lock.subscribe(GW, got.append, store)
    t0 = 1_000_000.0
    control_lock.set_lock(store, GW, "control_lock", False, now=t0)
    assert got[-1]["control_lock"] == "OFF"
    assert control_lock.check(store, GW, "off_grid", "ON", now=t0 + 10) is None
    assert control_lock.rearm_due(store, GW, now=t0 + 299) is False
    assert control_lock.check(store, GW, "off_grid", "ON", now=t0 + 300) is not None
    assert control_lock.rearm_due(store, GW, now=t0 + 300) is True
    assert got[-1]["control_lock"] == "ON"            # published back on


def test_locks_persist_per_gateway_with_timestamps(store):
    control_lock.set_lock(store, GW, "lock_operating_mode", True, now=100.0)
    control_lock.set_lock(store, GW, "lock_grid", False, now=200.0)
    control_lock.reset()                                  # a restart
    p = control_lock.payload(GW, store)
    assert p["lock_operating_mode"] == "ON" and p["lock_grid"] == "OFF"
    assert p["lock_grid_updated"] == "1970-01-01T00:03:20+00:00"
    assert p["control_lock_updated"] is None              # never changed: defaults
    other = control_lock.payload("gw-other", store)
    assert other["lock_grid"] == "ON" and other["lock_operating_mode"] == "OFF"
    control_lock.set_lock(store, GW, "lock_grid", True, now=300.0)
    assert control_lock.payload(GW, store)["lock_grid_updated"].endswith("00:05:00+00:00")


def test_the_re_arm_deadline_survives_a_restart(store):
    t0 = time.time()
    control_lock.set_lock(store, GW, "control_lock", False, now=t0)
    control_lock.reset()
    control_lock.load(store, GW, now=t0 + 100)            # restart inside the window
    assert control_lock.payload(GW, store)["control_lock"] == "OFF"
    assert control_lock.check(store, GW, "off_grid", "ON", now=t0 + 100) is None
    assert control_lock.check(store, GW, "off_grid", "ON", now=t0 + 300) is not None
    control_lock.reset()
    got = []
    control_lock.subscribe(GW, got.append, store, now=t0 + 400)   # down past the deadline
    assert got[-1]["control_lock"] == "ON"
    assert store.control_locks(GW)["control_lock"]["on"] is True


def test_lock_switches_are_config_toggles_never_assumed():
    cfgs = dict(entities.discovery_configs("abc", {}, "p", "homeassistant")[0])
    for key, name in (("control_lock", "Control Lock"), ("lock_grid", "Lock Grid Disconnect"),
                      ("lock_operating_mode", "Lock Operating Mode"),
                      ("lock_battery_dispatch", "Lock Battery Dispatch")):
        c = cfgs[f"homeassistant/switch/fwh_dc_abc/{key}/config"]
        assert c["name"] == name and c["entity_category"] == "config"
        assert c["state_topic"] == "p/abc/control_lock"
        assert c["command_topic"] == f"p/abc/control/{key}/set"
        assert "assumed_state" not in c and "optimistic" not in c
        assert "last_updated" in c["json_attributes_template"]


def test_locks_are_hidden_with_the_controls_group_off():
    cfgs = entities.discovery_configs("abc", {}, "p", "h", ["core", "power"])[0]
    assert not any(t.split("/")[-2] in entities.LOCK_KEYS for t, _ in cfgs)


def test_lock_switches_change_at_once_even_with_writes_off(store):
    got = []
    control_lock.subscribe(GW, got.append, store)
    w = _worker(_Client(), store)
    _send(w, "lock_operating_mode", "ON", store, writes=False)
    w.stop()
    assert got[-1]["lock_operating_mode"] == "ON"


def test_lock_state_is_published_at_startup(store, monkeypatch):
    """The poller subscribes after pub.start(): the state goes out at once (retained)."""
    sent = []

    class _Paho:
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, n):
            return lambda *a, **k: None

        def publish(self, topic, payload, qos=0, retain=False):
            sent.append((topic, payload, retain))
    monkeypatch.setattr(mp.mqtt, "Client", _Paho)
    pub = mp.MqttPublisher(config.get_settings(), "abc", {})
    control_lock.subscribe(GW, lambda p: pub.publish_own("control_lock", p), store)
    (topic, payload, retain), = [s for s in sent if s[0].endswith("/control_lock")]
    assert retain and json.loads(payload)["lock_grid"] == "ON"
    src = open(__import__("franklinwh_direct_connect_bridge.poller",
                          fromlist=["x"]).__file__).read()
    start = src.index("        pub.start()\n")
    assert start < src.index('pub.publish_own("control_lock", control_lock.payload(', start)
    assert "_clk.subscribe(gw.id, _publish_locks" in src


def test_the_dashboard_card_lists_the_new_entities():
    from franklinwh_direct_connect_bridge import ha_dashboard
    keys = {r["key"] for r in ha_dashboard.rows_for_node("abc")}
    assert {"last_command", "last_command_result", *entities.LOCK_KEYS} <= keys


# ── #1154: a refusal says why in Last Command Result's state ────────────────────────────
def _refused_sed(store, monkeypatch, why):
    from franklinwh_direct_connect_bridge import sed_switch
    monkeypatch.setattr(sed_switch, "refusal", lambda s, gw: why)
    got = _feed()
    control_lock.set_lock(store, GW, "lock_operating_mode", False)
    res = _run("operating_mode", "Smart Energy Dispatch", _Client(), store)
    return res, got


def test_a_sed_refusal_says_it_needs_the_cloud_api(store, monkeypatch):
    from franklinwh_direct_connect_bridge import sed_switch
    res, got = _refused_sed(store, monkeypatch, sed_switch.NO_CLOUD)
    assert res.startswith("mode -> Smart Energy Dispatch: refused:")
    assert got[-1]["result"] == "refused"
    assert got[-1]["message"] == "Refused: needs the FranklinWH Cloud API"
    assert got[-1]["command"] == "Operating mode → Smart Energy Dispatch"
    assert "can only be switched through the FranklinWH Cloud API" in got[-1]["detail"]
    assert store.control_log(gateway_id=GW)[0]["ok"] == 0


@pytest.mark.parametrize("why, short", [
    ("A mock gateway has no FranklinWH cloud account.", "a mock gateway has no cloud account"),
    ("This gateway's serial hasn't been read yet. Try again once it's connected.",
     "the aGate's serial isn't read yet"),
    ("The cloud credentials are for a different gateway.", "the Cloud API is for another aGate"),
    ("Something new.", "the Cloud API can't switch this aGate"),
])
def test_every_cloud_refusal_has_a_short_reason(store, monkeypatch, why, short):
    _res, got = _refused_sed(store, monkeypatch, why)
    assert got[-1]["message"] == f"Refused: {short}"
    assert len(got[-1]["message"]) <= command_feedback.MESSAGE_MAX
    assert why in got[-1]["detail"]


def test_a_mode_the_agate_doesnt_list_says_so(store):
    got = _feed()
    control_lock.set_lock(store, GW, "lock_operating_mode", False)
    gw = _gw()
    gw.last_summary = {"mode": {"current_id": 1, "modes": [
        {"name": "Self-Consumption", "workmode": 2, "active": True}]}}
    ha_commands.run("operating_mode", "Time-of-Use", settings=config.get_settings(), gw=gw,
                    client=_Client(), store=store)
    assert got[-1]["result"] == "refused"
    assert got[-1]["message"] == "Refused: not in this aGate's mode list"
