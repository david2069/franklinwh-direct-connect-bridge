"""#1095 phase 0: the connection monitor by kind, part and page, with failures and a black box.

Owner, 2026-12-06: "We cannot prove the TCP changes in the library or bridges are working
or not. All that effort and no proof it is doing anything." Direct Connect (:9000) and
Modbus TCP (aGate :502) side by side; failed attempts, timeouts, late replies, re-logins;
which web UI request opened each connection; the 15 minutes before each drop-out, kept.
"""
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import conn_monitor as cm

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
H = "192.0.2.10"
T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    from franklinwh_direct_connect_bridge import environment
    cm.reset()
    monkeypatch.setattr(cm, "_ensure_sampler", lambda: None)
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    clock = {"now": T0}
    monkeypatch.setattr(cm, "clock", lambda: clock["now"])
    yield clock
    cm.reset()


def test_direct_connect_and_modbus_tcp_are_counted_apart(clean):
    a = cm.opened(H, 9000, "Direct Connect", part="Poller")
    b = cm.opened(H, 9000, "Direct Connect", part="Poller")
    m = cm.opened(H, 502, "Modbus", part="Scheduler")
    k = cm.snapshot([H])["kinds"]
    assert k["direct_connect"]["open_now"] == 2 and k["direct_connect"]["peak_1h"] == 2
    assert k["modbus_tcp"]["open_now"] == 1 and k["modbus_tcp"]["peak_1h"] == 1
    assert k["direct_connect"]["opened_1h"] == 2 and k["modbus_tcp"]["opened_1h"] == 1
    assert (k["direct_connect"]["port"], k["modbus_tcp"]["port"]) == (9000, 502)
    for c in (a, b, m):
        cm.closed(c)
    assert cm.snapshot([H])["kinds"]["direct_connect"]["open_now"] == 0


def test_how_long_connections_stay_open(clean):
    for secs in (0.4, 1.2, 9.0):
        c = cm.opened(H, 9000, "Direct Connect", part="Poller")
        clean["now"] += secs
        cm.closed(c)
    assert cm.snapshot([H])["kinds"]["direct_connect"]["median_open_s_1h"] == 1.2


def test_failures_per_kind_and_not_measured_is_none(clean, monkeypatch):
    monkeypatch.setattr(cm, "events_supported", lambda: True)
    cm.event(H, "Poller", "timeout")
    cm.event(H, "Poller", "stale_frame")
    cm.event(H, "Scheduler", "connect_failed", kind="Modbus")
    k = cm.snapshot([H])["kinds"]
    assert (k["direct_connect"]["timeouts_1h"], k["direct_connect"]["late_replies_1h"]) == (1, 1)
    assert k["modbus_tcp"]["failed_attempts_1h"] == 1
    assert k["modbus_tcp"]["timeouts_1h"] is None and k["modbus_tcp"]["relogins_1h"] is None
    monkeypatch.setattr(cm, "events_supported", lambda: False)
    assert cm.snapshot([H])["kinds"]["direct_connect"]["timeouts_1h"] is None


def test_parts_carry_their_failures(clean):
    cm.opened(H, 9000, "Direct Connect", part="BMS recording")
    cm.event(H, "BMS recording", "timeout")
    row = next(p for p in cm.snapshot([H])["parts"] if p["part"] == "BMS recording")
    assert row == {"part": "BMS recording", "kind": "direct_connect", "opened_1h": 1,
                   "failed_attempts_1h": 0, "timeouts_1h": 1}


def test_the_web_ui_request_is_named(monkeypatch):
    """Through the real middleware: a page request that opens a connection is counted
    under its method and path."""
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, client, state

    def power(s, host=None):
        cm.closed(cm.opened(H, 9000, "Direct Connect"))
        return {}
    monkeypatch.setattr(client, "power", power)
    state.register_gateway("gw-p0", H, "Test aGate")
    try:
        TestClient(app_module.create_app()).get("/api/power?gateway=gw-p0")
    finally:
        state.unregister_gateway("gw-p0")
    eps = cm.snapshot([H])["endpoints"]
    assert {"endpoint": "GET /api/power", "kind": "direct_connect", "opened_1h": 1} in eps


def test_a_failed_modbus_connect_is_counted(monkeypatch):
    from franklinwh_direct_connect_bridge import battery_control as bc

    class Ctl:
        def __init__(self, *a, **k):
            pass

        def connect(self):
            return False
    monkeypatch.setattr(bc, "_lib", lambda: (Ctl, object))
    monkeypatch.setattr(bc, "pause_for", lambda h: None)
    monkeypatch.setattr(bc, "effective_target", lambda h: (H, 502))
    monkeypatch.setattr(bc, "_no_connect_writes", lambda c: None)
    monkeypatch.setattr(bc, "_record", lambda *a, **k: None)
    with pytest.raises(ConnectionError):
        bc._connect(H)
    assert cm.snapshot([H])["kinds"]["modbus_tcp"]["failed_attempts_1h"] == 1


# ── the black box ─────────────────────────────────────────────────────────────
def test_a_drop_out_keeps_the_15_minutes_before_it_and_the_outage(clean):
    old = cm.opened(H, 9000, "Direct Connect", part="Web UI / API")   # 20 min before: out
    cm.closed(old)
    clean["now"] += 300
    clean["now"] += 900 - 60
    c = cm.opened(H, 9000, "Direct Connect", part="BMS recording")    # 1 min before: in
    cm.closed(c)
    clean["now"] += 60
    bid = cm.box_open("gw-bb", [H], reason="could not connect: refused",
                      network={"net_in_use": "4G", "read_ts": clean["now"] - 30})
    cm.event(H, "Poller", "connect_failed")                            # during: in
    clean["now"] += 217
    cm.box_close("gw-bb", outage_s=217)
    b = cm.box("gw-bb", bid)
    parts = [e["part"] for e in b["events"]]
    assert "Web UI / API" not in parts and "BMS recording" in parts and "Poller" in parts
    assert b["outage_s"] == 217 and b["network"]["net_in_use"] == "4G"
    assert b["counts"]["direct_connect"]["connect_failed"] == 1
    listing = cm.boxes("gw-bb")
    assert listing[0]["id"] == bid and listing[0]["events"] == len(b["events"])


def test_boxes_survive_a_restart_and_only_the_last_20_are_kept(clean):
    for i in range(23):
        clean["now"] += 100
        cm.box_open("gw-k", [H], reason=f"drop {i}")
        cm.box_close("gw-k", outage_s=5)
    cm.reset()                                          # memory gone; files remain
    assert len(cm.boxes("gw-k")) == cm.BOX_KEEP


def test_a_box_id_cannot_reach_outside_its_folder(clean):
    assert cm.box("gw-x", "../etc/passwd") is None
    assert cm.box("gw-x", "gw-y-123") is None


def test_endpoints_and_the_poller_hooks():
    app = (ROOT / "app.py").read_text()
    assert '@app.get("/api/diagnostics/connections/blackbox")' in app
    assert '@app.get("/api/diagnostics/connections/blackbox/{box_id}")' in app
    poller = (ROOT / "poller.py").read_text()
    assert "_cm.box_open(gw.id" in poller and "_cm.box_close(gw.id" in poller


def test_the_card_shows_each_section():
    html = (ROOT / "templates" / "tabs" / "health.html").read_text()
    for tid in ("conn-kinds", "conn-parts", "conn-endpoints", "conn-blackbox"):
        assert f'data-testid="{tid}"' in html


def test_ids_are_taken_out_of_page_names():
    assert cm.endpoint_name("/api/gateways/2a23132ac681/summary") == "/api/gateways/{id}/summary"
    assert cm.endpoint_name("/api/support-info") == "/api/support-info"
    assert cm.endpoint_name("/api/battery") == "/api/battery"
