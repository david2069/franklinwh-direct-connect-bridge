"""#1189: what identifies each aGate, in the Bridge log and Support info.

- Adding a gateway records how it was found (scan / address / Home Assistant's discovery
  with the mDNS hostname and service type); anything else is ignored.
- The poller logs one line per aGate at start: model, firmware, the serial's last 4, how
  it was found. Never the whole serial; never for a mock.
- Support info carries how it was found and what Home Assistant saw, never the serial.
"""
import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import agate_identity as ai
from franklinwh_direct_connect_bridge import app as app_module, config, db, poller, state
from franklinwh_direct_connect_bridge.db import MetricsStore
from franklinwh_direct_connect_bridge.state import GatewayState

PKG = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
SERIAL = "EXAMPLE0000001234"


@pytest.fixture
def st(tmp_path, monkeypatch):
    s = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda _s: s)
    return s


# -- the record ----------------------------------------------------------------------------
def test_record_and_read_back(st):
    ai.note_found(st, "g1", "ha_discovery",
                  {"hostname": "imx6ull14x14evk", "type": "_franklinwh._tcp.local.",
                   "addresses": ["192.0.2.5"]})
    rec = ai.found(st, "g1")
    assert rec["found_by"] == "ha_discovery"
    assert rec["discovery"] == {"hostname": "imx6ull14x14evk", "type": "_franklinwh._tcp.local."}


def test_unknown_or_missing_found_by_is_not_recorded(st):
    assert ai.note_found(st, "g1", "guess") is None and ai.found(st, "g1") is None
    assert ai.note_found(st, "g1", None) is None
    assert ai.found_text(None) == ai.NOT_RECORDED


def test_discovery_kept_only_for_home_assistant(st):
    ai.note_found(st, "g1", "scan", {"hostname": "x"})
    assert "discovery" not in ai.found(st, "g1")


def test_log_line_shows_the_serial_tail_only():
    line = ai.log_line(model="aGate X-20-US", firmware="V10R01B04D00", serial=SERIAL,
                       rec={"found_by": "scan"})
    assert line == "aGate identity: aGate X-20-US, firmware V10R01B04D00, serial …1234, found by a scan"
    assert SERIAL not in line
    assert "serial unknown" in ai.log_line(model=None, firmware=None, serial="", rec=None)


def test_support_view_has_no_serial():
    v = ai.support_view({"found_by": "ha_discovery", "discovery": {"hostname": "h"}, "ts": 1})
    assert v == {"found_by": "ha_discovery", "found": "discovered by Home Assistant",
                 "discovery": {"hostname": "h"}}


# -- the API -------------------------------------------------------------------------------
def test_adding_a_gateway_records_how_it_was_found(st, monkeypatch):
    from franklinwh_direct_connect_bridge import client, supervisor

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(supervisor, "start_poller", _noop)     # no poller reaching the address
    monkeypatch.setattr(supervisor, "stop_poller", _noop)
    monkeypatch.setattr(client, "writes_enabled", lambda s: True)
    c = TestClient(app_module.create_app())
    r = c.post("/api/gateways", json={"label": "A", "host": "192.0.2.10", "found_by": "scan"})
    assert r.status_code == 201, r.text
    assert ai.found(st, r.json()["id"])["found_by"] == "scan"
    r2 = c.post("/api/gateways", json={"label": "B", "host": "192.0.2.11"})   # older callers
    assert r2.status_code == 201 and ai.found(st, r2.json()["id"]) is None
    state.reset_gateways()


def test_ui_callers_say_how():
    s = (PKG / "static/js/settings_tab.js").read_text()
    w = (PKG / "static/js/setup_wizard.js").read_text()
    assert "found_by: 'scan'" in s and "found_by: 'address'" in s
    assert "found_by: 'scan'" in w and "found_by: 'address'" in w


# -- the poller's line ---------------------------------------------------------------------
class _Pub:
    def __init__(self, *a, **k): pass
    def start(self): pass
    def stop(self): pass
    def is_connected(self): return False
    def publish_state(self, st): pass
    def publish_availability(self, online): pass
    def set_skip(self, *a, **k): pass
    def publish_alerts(self, payload): pass


def _poll(monkeypatch, st, *, is_mock=False):
    s = config.get_settings()
    monkeypatch.setattr(s, "mqtt_enabled", False)
    monkeypatch.setattr(s, "poll_interval", 0.1)
    monkeypatch.setattr(poller, "MqttPublisher", _Pub)
    monkeypatch.setattr(poller, "get_store", lambda _s: st)
    monkeypatch.setattr(poller.client, "firmware", lambda *a, **k: {
        "IBG_SN": SERIAL, "IBG_VER": "V10R01B04D00", "SyHdVersion": None})
    monkeypatch.setattr(poller.client, "summary", lambda *a, **k: {"ok": False, "error": "x"})
    for name in ("network_light", "device_alarms", "der_comms"):
        if hasattr(poller.client, name):
            monkeypatch.setattr(poller.client, name, lambda *a, **k: {})
    import franklinwh_direct_connect_bridge.ha_supervisor as hs
    monkeypatch.setattr(hs, "apply_supervisor_mqtt", lambda *a, **k: None)
    gw = GatewayState(id="g1189", label="t", is_mock=is_mock, configured_host="127.0.0.1:1",
                      active_host="127.0.0.1:1")

    async def go():
        stop = asyncio.Event()
        t = asyncio.create_task(poller.run_gateway(s, gw, stop))
        await asyncio.sleep(0.4)
        stop.set()
        await asyncio.wait_for(t, timeout=10)
    asyncio.run(go())


def test_the_poller_logs_one_identity_line(st, monkeypatch, caplog):
    ai.note_found(st, "g1189", "address")
    caplog.set_level("INFO", logger="franklinwh_direct_connect_bridge.poller")
    _poll(monkeypatch, st)
    lines = [r.getMessage() for r in caplog.records if "aGate identity:" in r.getMessage()]
    assert lines == ["[g1189] aGate identity: model unknown, firmware V10R01B04D00, "
                     "serial …1234, added by its address"]
    assert not any(SERIAL in r.getMessage() and "identity" in r.getMessage()
                   for r in caplog.records)


def test_no_identity_line_for_a_mock(st, monkeypatch, caplog):
    caplog.set_level("INFO", logger="franklinwh_direct_connect_bridge.poller")
    _poll(monkeypatch, st, is_mock=True)
    assert not [r for r in caplog.records if "aGate identity:" in r.getMessage()]


# ── Item 4: SunSpec Model 1 nameplate, only on a connection made anyway ────────────
from franklinwh_direct_connect_bridge import battery_control as bc  # noqa: E402

NP = {"manufacturer": "FranklinWH", "model": "aGate", "serial": "SN-EXAMPLE-0001",
      "version": "V12R02B65D00", "options": ""}


class _NpCtl:
    def __init__(self, np=None, fail_status=False, fail_np=False):
        self.np, self.fail_status, self.fail_np, self.np_reads = np, fail_status, fail_np, 0

    def read_control_status(self):
        if self.fail_status:
            raise ConnectionError("no SunSpec")
        return {"wset_enabled": 0}

    def read_nameplate(self):
        self.np_reads += 1
        if self.fail_np:
            raise ConnectionError("Model 1 refused")
        return dict(self.np if self.np is not None else NP)


@pytest.fixture
def clean_np(monkeypatch):
    monkeypatch.setattr(bc, "_NAMEPLATE", {})
    monkeypatch.setattr(bc, "_override_for", lambda h: None)
    return bc._NAMEPLATE


def test_the_check_records_the_nameplate_once_and_never_the_serial(clean_np, caplog):
    import logging
    caplog.set_level(logging.INFO)
    c = _NpCtl()
    assert bc._confirm(c, "192.0.2.10")["state"] == "ready"
    assert bc._confirm(c, "192.0.2.10")["state"] == "ready"
    assert c.np_reads == 1                                   # once per aGate
    got = bc.nameplate("192.0.2.10")
    assert {k: got[k] for k in bc._NAMEPLATE_FIELDS} == {
        "manufacturer": "FranklinWH", "model": "aGate", "version": "V12R02B65D00", "options": ""}
    assert "serial" not in got
    assert not any("SN-EXAMPLE-0001" in r.getMessage() for r in caplog.records)
    assert any("aGate nameplate (SunSpec Model 1) on 192.0.2.10: manufacturer FranklinWH, "
               "model aGate, version V12R02B65D00" == r.getMessage() for r in caplog.records)


def test_no_sunspec_means_no_nameplate_read(clean_np):
    c = _NpCtl(fail_status=True)
    assert bc._confirm(c, "192.0.2.11")["state"] == "no_sunspec"
    assert c.np_reads == 0 and bc.nameplate("192.0.2.11") is None


@pytest.mark.parametrize("ctl", [_NpCtl(fail_np=True), _NpCtl(np={})])
def test_a_refused_or_empty_nameplate_is_not_kept_and_the_check_still_passes(clean_np, ctl):
    assert bc._confirm(ctl, "192.0.2.12")["state"] == "ready"
    assert bc.nameplate("192.0.2.12") is None


def test_reading_the_nameplate_back_opens_nothing(clean_np, monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("nameplate() must not connect")
    monkeypatch.setattr(bc, "_connect", _boom)
    assert bc.nameplate("192.0.2.13") is None


def test_support_info_carries_the_nameplate_without_the_serial():
    src = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
           / "app.py").read_text()
    block = src[src.index("# SunSpec Model 1 nameplate (#1189 item 4)"):]
    block = block[:block.index("except Exception")]
    assert "_bc.nameplate(_host)" in block and "_bc._NAMEPLATE_FIELDS" in block
    assert "serial" not in block.lower().replace("no serial", "")


def test_the_regular_status_check_records_the_nameplate_too(clean_np, monkeypatch):
    """The availability check the Battery tab and the API use is status(), not
    capability(); found on the reference aGate 2026-12-14, Support info said 'not read'."""
    c = _NpCtl()
    monkeypatch.setattr(bc, "_gate", lambda h: (True, ""))
    monkeypatch.setattr(bc, "is_mock_target", lambda h: False)
    monkeypatch.setattr(bc, "_connect", lambda h: (c, None))
    monkeypatch.setattr(bc, "_close", lambda c_: None)
    monkeypatch.setattr(bc, "_ratings", lambda c_: (5000, 5000))
    assert bc.status("192.0.2.14")["state"] == "ready"
    assert c.np_reads == 1 and bc.nameplate("192.0.2.14")["model"] == "aGate"
