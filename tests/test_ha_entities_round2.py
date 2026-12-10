"""Home Assistant entities, round 2 (owner 2026-12-05, "yes one pr").

1. The bridge's own device: Cloud API and Modbus Client, each with its Last Update, always
   published so "off" shows.
2. Each aPower: SoC (1705 batSoc), and no bridge version as its firmware.
3. Operating Mode offers the modes the aGate's mode list names; a listed mode the bridge
   can't switch to (Smart Energy Dispatch without the Cloud API, #1015, #1145) is refused,
   never silently ignored.
4. Import / Export Price Now and Tariff Type: negative prices pass through, unknown is
   unavailable, not 0.
5. Smart Dispatch: Auto, the next action and its time, today's cost and credit; published
   only once Smart Dispatch is set up.
Serials are made up; no real aGate, cloud or Home Assistant.
"""
import datetime as dt
import json

import pytest

from franklinwh_direct_connect_bridge import (alerts, battery_control, client, cloud_status,
                                              config, dynamic_price, ha_dashboard as hd,
                                              poller, smart_dispatch, state)
from franklinwh_direct_connect_bridge.publish import (entities, handle_command, identity,
                                                      mqtt_scan)
from franklinwh_direct_connect_bridge.publish.mqtt_publisher import MqttPublisher

NODE = "testagate0002"
SN = "TESTAGATE0002"
AP1 = "TESTAPOWER00000C33"
SED = "Smart Energy Dispatch"
BY_KEY = {e["key"]: e for e in entities.ENTITIES}


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _cfgs(**k):
    dev = entities.device_info(NODE, SN, "V1")
    return dict(entities.discovery_configs(NODE, dev, "fwh_dc", "homeassistant",
                                           list(entities.GROUPS),
                                           apowers={1: {"serial": AP1, "model": None}}, **k)[0])


def _ml(*types):
    """A 1726 mode_list with these scheduling types; 7 is Smart Energy Dispatch."""
    names = {1: "Ausgrid EA11 TOU", 2: "Self-Consumption", 3: "Emergency Backup", 7: SED}
    return {"current_id": "m1",
            "list": [{"id": f"m{t}", "name": names[t], "reserved_soc": 20,
                      "scheduling_type": t} for t in types]}


# ── 1. the bridge's own device ──────────────────────────────────────────────────────────
def test_bridge_status_entities_are_on_the_bridge_device():
    cfgs = dict(entities.bridge_status_configs("fwh_dc", "homeassistant"))
    want = {"cloud_api": ("Cloud API", "enum"),
            "cloud_api_last_update": ("Cloud API Last Update", "timestamp"),
            "modbus_client": ("Modbus Client", "enum"),
            "modbus_client_last_update": ("Modbus Client Last Update", "timestamp")}
    for key, (name, dc) in want.items():
        c = cfgs[f"homeassistant/sensor/fwh_dc_bridge/{key}/config"]
        assert (c["name"], c["device_class"]) == (name, dc)
        assert c["unique_id"] == f"franklinwh_fwh_dc_bridge_{key}"
        assert c["state_topic"] == "fwh_dc/fwh_dc_bridge/status"
        assert c["device"]["identifiers"] == [entities.BRIDGE_IDENT]
        assert "availability_topic" not in c            # always published: "off" shows
    assert cfgs["homeassistant/sensor/fwh_dc_bridge/cloud_api/config"]["options"] == \
        ["Connected", "Not connected", "Not set up"]
    assert cfgs["homeassistant/sensor/fwh_dc_bridge/modbus_client/config"]["options"] == \
        ["Connected", "Paused", "Off", "Error"]


def test_cloud_api_state_is_the_bridges_own_sign_in(monkeypatch):
    s = config.Settings()
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", None)
    monkeypatch.setattr(cloud_status, "LAST_PASS_OK", None)
    assert cloud_status.api_state(s, now=1000.0) == ("Not set up", None)
    monkeypatch.setattr(s, "fwh_cloud_email", "e")
    monkeypatch.setattr(s, "fwh_cloud_password", "p")
    assert cloud_status.api_state(s, now=1000.0)[0] == "Not connected"
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", 900.0)
    monkeypatch.setattr(cloud_status, "LAST_PASS_OK", True)
    assert cloud_status.api_state(s, now=1000.0) == ("Connected", 900.0)
    monkeypatch.setattr(cloud_status, "LAST_PASS_OK", False)      # the last pass failed
    assert cloud_status.api_state(s, now=1000.0) == ("Not connected", 900.0)
    monkeypatch.setattr(cloud_status, "LAST_PASS_OK", True)       # ok, but long ago
    assert cloud_status.api_state(s, now=900.0 + cloud_status.STALE_AFTER_S + 1)[0] == \
        "Not connected"


def test_modbus_client_state_from_last_results_only(monkeypatch):
    battery_control.reset_pauses()
    monkeypatch.setattr(battery_control, "_LAST", {})
    monkeypatch.setattr(battery_control, "_ENABLED", False)
    assert battery_control.ha_client_status() == ("Off", None)
    monkeypatch.setattr(battery_control, "_ENABLED", True)
    assert battery_control.ha_client_status() == (None, None)    # on, nothing tried yet
    monkeypatch.setattr(battery_control, "_LAST", {"10.0.0.9": {"state": "ready", "ts": 50.0}})
    assert battery_control.ha_client_status() == ("Connected", 50.0)
    battery_control._LAST["10.0.0.8"] = {"state": "unreachable", "ts": 60.0}
    assert battery_control.ha_client_status() == ("Error", 50.0)
    battery_control.pause(until=__import__("time").time() + 3600, reason="test")
    try:
        assert battery_control.ha_client_status()[0] == "Paused"
    finally:
        battery_control.reset_pauses()


class _HB:
    def __init__(self):
        self.status = []

    def start(self): pass
    def is_connected(self): return True
    def beat(self, now): pass
    def publish_status(self, p): self.status.append(p)
    def publish_version(self, p): pass
    def stop(self): pass


def test_the_monitor_publishes_the_status_on_change_and_with_each_heartbeat(monkeypatch):
    class S:
        mqtt_enabled = True
        fwh_cloud_email = fwh_cloud_password = ""
    hb = _HB()
    mon = alerts.AlertMonitor(S(), store_fn=lambda: None, notifier=None,
                              heartbeat_factory=lambda: hb)
    monkeypatch.setattr(battery_control, "_ENABLED", False)
    monkeypatch.setattr(battery_control, "_LAST", {})            # other tests' results
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", None)
    for t in (0.0, 15.0, 30.0):
        mon.run_once(now=t)
    assert len(hb.status) == 1
    assert hb.status[0] == {"cloud_api": "Not set up", "cloud_api_last_update": None,
                            "modbus_client": "Off", "modbus_client_last_update": None}
    monkeypatch.setattr(battery_control, "_ENABLED", True)        # a change: sent at once
    battery_control.reset_pauses()
    monkeypatch.setattr(battery_control, "_LAST", {"h": {"state": "ready", "ts": 0.0}})
    mon.run_once(now=40.0)
    assert hb.status[-1]["modbus_client"] == "Connected"
    assert hb.status[-1]["modbus_client_last_update"] == "1970-01-01T00:00:00+00:00"
    mon.run_once(now=60.0)                                        # the heartbeat
    assert len(hb.status) == 3


# ── 2. each aPower ──────────────────────────────────────────────────────────────────────
def test_apower_soc_is_published_on_its_device():
    e = BY_KEY["apower_1_soc_pct"]
    assert (e["name"], e["unit"], e["device_class"], e["source"]) == \
        ("aPower 1 SoC", "%", "battery", "local")
    c = _cfgs()["homeassistant/sensor/fwh_dc_testagate0002/apower_1_soc_pct/config"]
    assert c["name"] == "SoC" and c["suggested_display_precision"] == 1
    assert c["device"]["identifiers"] == [f"fwh_dc_{NODE}_apower_{AP1.lower()}"]
    assert entities.apower_payload([{"id": 1, "soc_pct": 87.5, "soh_pct": None}]) == \
        {"apower_1_soc_pct": 87.5}
    assert "apower_2_soc_pct" in entities.apower_skip([1])        # only the listed aPowers


def test_the_device_read_carries_each_apowers_soc():
    class C:
        def device_check(self): return {"devMap": [{"id": 1, "devSN": AP1}]}
        def device_ids(self): return [1]
        def battery_cells(self, i): return {"batSoc": 64.0, "batSoh": 99.0}
        def device_states(self, i): return {}
    assert client._apower_reads(C())[0]["soc_pct"] == 64.0


def test_the_apower_device_never_shows_the_bridge_version():
    for t, c in _cfgs().items():
        if "_apower_" in t:
            assert "sw_version" not in c["device"], t
    # ...and is still ours for the broker scans, through the device it is connected via
    msgs = {t: json.dumps(c).encode() for t, c in _cfgs().items()}
    assert mqtt_scan.find_orphans(msgs, [NODE], "homeassistant")["foreign"] == []
    gone = mqtt_scan.find_orphans(msgs, [], "homeassistant")      # the gateway removed
    assert gone["foreign"] == [] and len(gone["orphan_topics"]) == len(msgs)
    r = mqtt_scan.analyze(msgs, identity.device_ident(NODE), "homeassistant", NODE)
    assert r["foreign_count"] == 0


def test_ha_registry_templates_follow_the_via_device_for_ownership():
    from franklinwh_direct_connect_bridge import ha_instances
    for tpl in (ha_instances.BRIDGE_ENTITIES_TEMPLATE, ha_instances.BRIDGE_ENTITY_COUNTS_TEMPLATE,
                ha_instances.FRANKLIN_DEVICES_TEMPLATE):
        assert "device_attr(d, 'via_device_id')" in tpl
        assert "device_attr(via, 'sw_version')" in tpl


# ── 3. Operating Mode from the mode list ─────────────────────────────────────────────────
def _summary(*types):
    return {"mode": {"current_id": "m1", "modes": client.modes_from_list(_ml(*types))}}


def test_mode_options_come_from_the_mode_list():
    assert entities.mode_options(_summary(1, 2, 3, 7)) == \
        ["Time-of-Use", "Self-Consumption", "Emergency Backup", SED]
    assert entities.mode_options(_summary(3)) == ["Emergency Backup"]     # out of the box
    assert entities.mode_options({}) is None


def test_the_select_offers_the_listed_modes_and_keeps_its_ids():
    sel = "homeassistant/select/fwh_dc_testagate0002/operating_mode/config"
    plain = _cfgs()[sel]
    assert plain["options"] == entities.MODE_OPTIONS                   # before the first read
    listed = _cfgs(facts={"mode_options": entities.mode_options(_summary(3, 7))})[sel]
    assert listed["options"] == ["Emergency Backup", SED]
    assert listed["unique_id"] == plain["unique_id"] == f"fwh_dc_{NODE}_operating_mode"
    assert listed["object_id"] == plain["object_id"]
    assert entities.MODE_OPTIONS == ["Time-of-Use", "Self-Consumption", "Emergency Backup"]
    assert entities.MODE_ALIAS == {"Time-of-Use": "tou", "Self-Consumption": "self",
                                   "Emergency Backup": "backup"}


def test_a_new_mode_list_re_sends_the_select():
    class _C:
        def __init__(self): self.sent = []
        def publish(self, t, p, qos=0, retain=False): self.sent.append((t, p))
    p = MqttPublisher(config.Settings(), "n1", {}, groups=list(entities.GROUPS))
    p.client = _C()
    p.set_skip(p.skip, facts={"mode_options": ["Emergency Backup", SED]})
    sent = [t for t, body in p.client.sent if body]
    assert sent == [f"homeassistant/select/fwh_dc_n1/operating_mode/config"]
    p.client.sent.clear()
    p.set_skip(p.skip, facts={"mode_options": ["Emergency Backup", SED]})
    assert p.client.sent == []
    assert "ha_facts(settings, gw)" in (poller.__file__ and open(poller.__file__).read())


class _Client:
    def __init__(self):
        self.calls = []

    def set_mode(self, s, alias, host=None):
        self.calls.append(alias)
        return {"ok": True}


class _Store:
    def __init__(self):
        self.rows = []

    def log_control_event(self, action, **kw):
        self.rows.append((action, kw))


def test_sed_is_refused_not_silently_ignored(caplog):
    gw = state.GatewayState(id="g2", serial=SN, serial_locked=True)
    gw.last_summary = _summary(1, 2, 3, 7)
    c, st = _Client(), _Store()
    with caplog.at_level("WARNING"):
        res = handle_command("operating_mode", SED, settings=config.Settings(), client=c,
                             store=st, gateway=gw)
    assert c.calls == []                                       # nothing written
    assert ": refused: " in res and "Cloud API" in res          # #1145: no cloud, no switch
    assert st.rows and st.rows[0][1]["ok"] is False            # the Audit trail
    assert any("refused" in r.message for r in caplog.records)
    # a mode the aGate doesn't list is refused too
    gw.last_summary = _summary(3)
    assert ": refused: " in handle_command("operating_mode", "Time-of-Use",
                                           settings=config.Settings(), client=c, store=st,
                                           gateway=gw)
    assert c.calls == []
    # a listed mode the bridge can switch to still switches
    assert handle_command("operating_mode", "Emergency Backup", settings=config.Settings(),
                          client=c, store=st, gateway=gw).endswith(": ok")
    assert c.calls == ["backup"]


def test_the_poller_republishes_the_state_after_a_refusal():
    # Moved to ha_commands.run (2026-12-05): a refused mode republishes the reported state;
    # test_ha_command_feedback checks it by behaviour.
    from franklinwh_direct_connect_bridge import ha_commands
    src = open(ha_commands.__file__).read()
    assert 'if key in ("operating_mode", "off_grid")' in src


# ── 4. prices ───────────────────────────────────────────────────────────────────────────
def _prices(monkeypatch, kind, buy=None, sell=None, src=None, plan_kind=None):
    monkeypatch.setattr(dynamic_price, "currency", lambda *a, **k: "AUD")
    monkeypatch.setattr(dynamic_price, "basis", lambda *a, **k: (
        kind, (lambda t: (buy, sell)) if kind in ("billing", "fwh_tou") else None))
    monkeypatch.setattr(dynamic_price, "summary", lambda *a, **k: {
        "source": src, "now": {"buy_c_kwh": buy, "sell_c_kwh": sell}})
    from franklinwh_direct_connect_bridge import billing_page, scheduler
    monkeypatch.setattr(scheduler, "_meter_for_gateway", lambda st, g: {"id": "m1"})
    monkeypatch.setattr(billing_page, "_zone", lambda *a: None)
    monkeypatch.setattr(billing_page, "plan_summary", lambda *a: {"kind": plan_kind})
    return dynamic_price.ha_payload(config.Settings(), object(), "g", 1_700_000_000.0)


def test_negative_prices_pass_through_for_every_source(monkeypatch):
    # HA entity: both negative; never flipped or made absolute
    p = _prices(monkeypatch, "dynamic", buy=-5.0, sell=-12.5, src="ha")
    assert p == {"import_price": -0.05, "export_price": -0.125, "source": "HA",
                 "tariff_type": "Dynamic", "currency": "AUD"}
    # NEM: the spot price only, negative; no export price (as the Prices tab)
    p = _prices(monkeypatch, "dynamic", buy=-3.2, sell=None, src="nem")
    assert (p["import_price"], p["export_price"], p["source"]) == (-0.032, None, "NEM")
    # FranklinWH TOU rates and a billing plan
    p = _prices(monkeypatch, "fwh_tou", buy=30.0, sell=-1.0)
    assert (p["import_price"], p["export_price"], p["source"], p["tariff_type"]) == \
        (0.3, -0.01, "TOU", "TOU")
    p = _prices(monkeypatch, "billing", buy=-2.0, sell=4.0, plan_kind="flat")
    assert (p["import_price"], p["export_price"], p["source"], p["tariff_type"]) == \
        (-0.02, 0.04, "Plan", "Flat")


def test_unknown_prices_are_none_not_zero(monkeypatch):
    p = _prices(monkeypatch, None)
    assert p["import_price"] is None and p["export_price"] is None and p["tariff_type"] is None
    p = _prices(monkeypatch, "dynamic", buy=None, sell=None, src=None)
    assert p["import_price"] is None and p["tariff_type"] == "Dynamic"


def test_price_entities_are_unavailable_while_unknown_and_take_the_currency():
    cfgs = _cfgs(facts={"price_unit": "AUD/kWh", "currency": "AUD"})
    imp = cfgs["homeassistant/sensor/fwh_dc_testagate0002/import_price_now/config"]
    assert imp["name"] == "Import Price Now" and imp["unit_of_measurement"] == "AUD/kWh"
    assert imp["state_topic"] == f"fwh_dc/{NODE}/prices"
    assert "availability_topic" not in imp and imp["availability_mode"] == "all"
    # the bridge's own: its availability, not the aGate's (#1163)
    assert imp["availability"][0] == {"topic": f"fwh_dc/{NODE}/bridge_availability"}
    assert "value_json.import_price is not none" in imp["availability"][1]["value_template"]
    exp = cfgs["homeassistant/sensor/fwh_dc_testagate0002/export_price_now/config"]
    assert exp["unit_of_measurement"] == "AUD/kWh"
    tt = cfgs["homeassistant/sensor/fwh_dc_testagate0002/tariff_type/config"]
    assert tt["device_class"] == "enum" and tt["options"] == ["TOU", "Dynamic", "Flat", "Tiered"]
    # no currency set: no unit, never a made-up one
    assert "unit_of_measurement" not in \
        _cfgs()["homeassistant/sensor/fwh_dc_testagate0002/import_price_now/config"]


def test_prices_are_always_published():
    keys = {"import_price_now", "export_price_now", "tariff_type"}
    assert not keys & entities.source_skip(cloud=False, modbus=False)
    assert not keys & entities.feature_skip(smart_dispatch=False)
    assert all(BY_KEY[k]["source"] == "bridge" for k in keys)


# ── 5. Smart Dispatch ───────────────────────────────────────────────────────────────────
class _Cfg:
    def __init__(self, d=None):
        self.d = dict(d or {})

    def get_config(self, k, default=None):
        return self.d.get(k, default)

    def set_config(self, k, v):
        self.d[k] = v


def test_smart_dispatch_entities_only_once_it_is_set_up(monkeypatch):
    assert entities.SMART_DISPATCH_KEYS == {"smart_dispatch_auto", "next_dispatch_action",
                                            "next_dispatch_time", "cost_today", "credit_today"}
    assert entities.feature_skip(smart_dispatch=False) == entities.SMART_DISPATCH_KEYS
    assert entities.feature_skip(smart_dispatch=True) == frozenset()
    st = _Cfg()
    monkeypatch.setattr(poller, "get_store", lambda s: st)
    gw = state.GatewayState(id="g5", serial=SN, serial_locked=True)
    assert entities.SMART_DISPATCH_KEYS <= poller.ha_skip(config.Settings(), gw)
    assert smart_dispatch.ha_payload(st, config.Settings(), "g5") is None
    smart_dispatch.save(st, "g5", {"objective": "lowest_cost"})
    assert not entities.SMART_DISPATCH_KEYS & poller.ha_skip(config.Settings(), gw)


def test_smart_dispatch_payload(monkeypatch):
    st = _Cfg()
    smart_dispatch.save(st, "g6", {"objective": "lowest_cost"})
    now = 1_700_000_000.0
    t0 = int(now) // 1800 * 1800

    def step(i, action, soc):
        return {"start": t0 + i * 1800, "duration_s": 1800, "action": action, "soc_pct": soc,
                "battery_kw": 0.0, "reason": f"r{i}"}
    res = {"steps": [step(0, "self", 50), step(1, "self", 50), step(2, "charge", 70),
                     step(3, "charge", 90), step(4, "discharge", 40)]}
    monkeypatch.setattr(smart_dispatch, "view", lambda *a, **k: {"result": res})
    monkeypatch.setattr(smart_dispatch, "today_costs",
                        lambda *a, **k: {"cost": 3.21, "credit": -0.4, "currency": "AUD"})
    p = smart_dispatch.ha_payload(st, config.Settings(), "g6", now)
    iso = lambda ts: dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(timespec="seconds")  # noqa: E731
    assert p["auto"] == "OFF" and p["auto_mode"] == "off"
    assert p["now_action"] == "Self-consumption" and p["now_until"] == iso(t0 + 3600)
    assert (p["next_action"], p["next_time"]) == ("Charge from grid", iso(t0 + 3600))
    assert p["next_target_soc_pct"] == 90 and p["next_reason"] == "r2"
    assert (p["cost_today"], p["credit_today"]) == (3.21, -0.4)     # a negative credit stays
    st.set_config(smart_dispatch.AUTO_KEY.format(gw="g6"),
                  json.dumps({"mode": "shadow", "shadow_since": now}))
    assert smart_dispatch.ha_payload(st, config.Settings(), "g6", now)["auto"] == "OFF"
    st.set_config(smart_dispatch.AUTO_KEY.format(gw="g6"),
                  json.dumps({"mode": "on", "shadow_since": now - 8 * 86400}))
    assert smart_dispatch.ha_payload(st, config.Settings(), "g6", now)["auto"] == "ON"
    # no plan: the action entities are unknown (unavailable), not invented
    monkeypatch.setattr(smart_dispatch, "view", lambda *a, **k: {"result": None})
    monkeypatch.setattr(smart_dispatch, "today_costs", lambda *a, **k: None)
    p = smart_dispatch.ha_payload(st, config.Settings(), "g6", now)
    assert p["next_action"] is p["next_time"] is p["cost_today"] is None


def test_today_costs_keep_billing_signs(monkeypatch):
    from hems import billing as hbilling

    from franklinwh_direct_connect_bridge import billing_page, scheduler
    plan = {"id": "p", "currency": "AUD", "tariffs": [
        {"id": "gen", "applies_to": "general", "charges": [
            {"id": "imp", "class": "interval", "basis": "per_unit"},
            {"id": "supply", "class": "period", "basis": "per_day"}]},
        {"id": "fit", "applies_to": "export", "charges": [
            {"id": "fit", "class": "interval", "basis": "per_unit", "effect": "credit"}]}]}

    class St:
        def meter(self, mid): return {"id": mid}
    monkeypatch.setattr(scheduler, "_meter_for_gateway", lambda st, g: {"id": "m1"})
    monkeypatch.setattr(billing_page, "_plans", lambda st, m: [plan])
    monkeypatch.setattr(billing_page, "_zone", lambda *a: None)
    monkeypatch.setattr(billing_page, "_meters", lambda st: [{"id": "m1", "gateway_ids": ["g"]}])
    monkeypatch.setattr(billing_page, "_readings_ledger", lambda *a: [])
    monkeypatch.setattr(billing_page, "_prices", lambda *a: None)
    monkeypatch.setattr(hbilling, "bill", lambda *a, **k: {"line_items": [
        {"tariff_id": "gen", "charge_id": "imp", "amount": -1.5},     # a negative import price
        {"tariff_id": "gen", "charge_id": "supply", "amount": 1.1},   # not an energy charge
        {"tariff_id": "fit", "charge_id": "fit", "amount": -0.75}]})  # an export credit
    assert smart_dispatch.today_costs(St(), "g", 1_700_000_000.0) == \
        {"cost": -1.5, "credit": 0.75, "currency": "AUD"}


# ── the dashboard card and the docs ─────────────────────────────────────────────────────
def test_the_dashboard_card_has_the_new_entities():
    rows = {r["key"]: r for r in hd.rows_for_node(NODE, list(entities.GROUPS),
                                                  apowers={1: {"serial": AP1}})}
    for k in ("import_price_now", "export_price_now", "tariff_type", "smart_dispatch_auto",
              "next_dispatch_action", "next_dispatch_time", "cost_today", "credit_today",
              "apower_1_soc_pct", "cloud_api", "cloud_api_last_update", "modbus_client",
              "modbus_client_last_update"):
        assert k in rows, k
    assert rows["apower_1_soc_pct"]["device_entity_id"] == "sensor.apower_0c33_soc"
    assert rows["cloud_api"]["unique_ids"] == ["franklinwh_fwh_dc_bridge_cloud_api"]
    assert rows["cloud_api"]["device_entity_id"] == \
        "sensor.franklinwh_direct_connect_bridge_cloud_api"


def test_the_guide_lists_every_new_entity():
    import pathlib
    doc = (pathlib.Path(__file__).resolve().parents[1] / "docs/guide/ha-entities.md").read_text()
    for k in ("import_price_now", "export_price_now", "tariff_type", "smart_dispatch_auto",
              "next_dispatch_action", "next_dispatch_time", "cost_today", "credit_today",
              "apower_1_soc_pct", "cloud_api", "cloud_api_last_update", "modbus_client",
              "modbus_client_last_update"):
        assert f"`{k}`" in doc, k
