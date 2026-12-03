"""Importing the Modbus Bridge's ``franklinwh-automations`` export (owner 2026-12-03).

Its schedules came in with the wrong time and blocked: a window entry became a daily 18:00
run for 90 minutes, a one-off on a date became daily, ``every_seconds`` was ignored, and its
HA actions (``kind`` entity / notify) were read as notify rows with no device."""
from franklinwh_direct_connect_bridge import scheduler as s

T = s.IMPORT_TYPE_AUTOMATIONS
DEVICES = [{"id": "dev1", "service": "mobile_app_dsh_iphone", "alias": "Phone"}]


def _one(e, devices=DEVICES):
    base = {"name": "x", "action": "force_discharge", "params": {"power_w": 5000},
            "target_type": "gateway", "target_id": "default", "enabled": False,
            "trigger_kind": None, "trigger_spec": {}, "when_spec": {"days": [], "windows": []},
            "entry_conditions": None, "exit_conditions": None, "duration_s": None, "ha_actions": []}
    return s.import_entries(T, [{**base, **e}], devices=devices)[0]


def test_a_window_entry_keeps_its_window():
    m = _one({"when_spec": {"days": [], "windows": [{"start": "20:00", "end": "22:03"}]}})
    assert m["trigger_type"] == "window"
    assert s._windows_for(m) == [(20 * 60, 123)]


def test_a_dated_entry_is_a_one_off_at_its_window():
    m = _one({"when_spec": {"windows": [{"start": "15:50", "end": "15:51"}], "date": "2026-10-21"}})
    assert (m["trigger_type"], m["start_date"], m["fire_at"], m["duration_min"]) == \
        ("once", "2026-10-21", "15:50", 1)


def test_interval_in_seconds():
    m = _one({"trigger_kind": "interval", "trigger_spec": {"every_seconds": 600}})
    assert (m["trigger_type"], m["interval_min"]) == ("interval", 10)


def test_an_entity_action_is_a_service_call():
    m = _one({"ha_actions": [{"kind": "entity", "instance_id": "local",
                              "entity_id": "select.mg_mgs6_ev_scheduled_charging_mode",
                              "service": "select_option", "data": {"option": "Until Target SOC"},
                              "when": "fire"}]})
    h = m["ha_actions"][0]
    assert (h["ha_kind"], h["instance_id"], h["domain"], h["service"], h["entity_id"]) == \
        ("service", "local", "select", "select_option", "select.mg_mgs6_ev_scheduled_charging_mode")
    assert h["data"] == {"option": "Until Target SOC"}
    assert s._ha_action_errors(h) == []


def test_a_notify_action_finds_the_device_by_its_service():
    m = _one({"ha_actions": [{"kind": "notify", "instance_id": "local", "entity_id": "",
                              "service": "mobile_app_dsh_iphone", "when": "fire",
                              "title": "Alert: discharging", "message": "At %battery.soc_pct%"}]})
    h = m["ha_actions"][0]
    assert (h["ha_kind"], h["device_id"], h["title"], h["message"]) == \
        ("notify", "dev1", "Alert: discharging", "At %battery.soc_pct%")


def test_a_notify_service_with_no_device_is_flagged_not_blocking():
    m = _one({"ha_actions": [{"kind": "notify", "service": "mobile_app_other", "when": "fire"}]},
             devices=[])
    rep = s.validate_import(s.normalize_spec(m), gateway_ids=set(), device_ids=set(), exposed_ha=set())
    assert not any("notify" in e for e in rep["errors"])
    assert any("mobile_app_other" in w for w in rep["warnings"])


def test_dates_carry_over():
    m = _one({"start_date": "2026-12-01", "end_date": "2026-12-31",
              "when_spec": {"windows": [{"start": "18:00", "end": "19:00"}]}})
    assert (m["start_date"], m["end_date"]) == ("2026-12-01", "2026-12-31")
