"""#1095: this bridge's connections to the aGate, over time and by the part that opened them.

Owner, 2026-12-06: *"I think we need the TCP Connection Monitor - I suspect we are having
too many connections to the aGate"*. Recorded where the bridge opens them (Direct Connect
clients from client._client, the Modbus client, the Health check probe), in-process.
"""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from franklinwh_direct_connect_bridge import conn_monitor as cm

T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    cm.reset()
    monkeypatch.setattr(cm, "_ensure_sampler", lambda: None)   # tests sample by hand
    clock = {"now": T0}
    monkeypatch.setattr(cm, "clock", lambda: clock["now"])
    yield clock
    cm.reset()


class FakeTransport:
    """Emits on_event as franklinwh-direct-connect-api 0.10.1's transport does."""
    def __init__(self):
        self._sock = None
        self.on_event = None

    def _emit(self, name):
        if self.on_event:
            self.on_event(name, self)

    def connect(self):
        if self._sock is None:
            self._sock = object()
            self._emit("connect")

    def close(self):
        if self._sock is not None:
            self._sock = None
            self._emit("close")


class FakeClient:
    def __init__(self):
        self.transport = FakeTransport()


def _dc():
    return FakeClient()


class OldTransport:
    """franklinwh-direct-connect-api 0.10.0: no on_event; sockets open in connect()."""
    def __init__(self):
        self._sock = None

    def connect(self):
        if self._sock is None:
            self._sock = object()

    def close(self):
        self._sock = None


def _old_dc():
    c = FakeClient()
    c.transport = OldTransport()
    return c


def _has_fault_modes():
    import inspect
    from franklinwh_direct_connect_api import Emulator
    return "fault" in inspect.signature(Emulator.__init__).parameters


needs_fault_modes = pytest.mark.skipif(not _has_fault_modes(),
                                       reason="library without Emulator fault modes (< 0.10.1)")


# ── recording ────────────────────────────────────────────────────────────────
def test_open_close_and_part():
    cid = cm.opened("192.0.2.10", 9000, "Direct Connect", part="Poller")
    s = cm.snapshot(["192.0.2.10"])
    assert s["open_now"] == 1 and s["by_part"] == {"Poller": 1}
    cm.closed(cid)
    assert cm.snapshot(["192.0.2.10"])["open_now"] == 0


def test_the_part_is_the_bridge_module_that_asked():
    # called from this test module (not the bridge): "Other"
    assert cm.part_of_caller() == "Other"
    import franklinwh_direct_connect_bridge.bms_record as bms
    code = compile("def ask():\n    return part_of_caller()\n", bms.__file__, "exec")
    ns = {"__name__": "franklinwh_direct_connect_bridge.bms_record", "part_of_caller": cm.part_of_caller}
    exec(code, ns)
    assert ns["ask"]() == "BMS recording"


def test_a_tracked_client_records_its_socket_once_and_closes_it():
    c = cm.track_dc(_dc(), "192.0.2.10", 9000)
    c.transport.connect(); c.transport.connect()               # idempotent: one socket
    assert cm.snapshot(["192.0.2.10"])["open_now"] == 1
    c.transport.close()
    assert cm.snapshot(["192.0.2.10"])["open_now"] == 0
    c.transport.connect()                                        # a reconnect is a new one
    assert cm.snapshot(["192.0.2.10"])["opened_1h_total"] == 2
    c.transport.close()


def test_on_0_10_0_the_transport_is_wrapped_instead():
    c = cm.track_dc(_old_dc(), "192.0.2.10", 9000)
    c.transport.connect(); c.transport.connect()
    assert cm.snapshot(["192.0.2.10"])["open_now"] == 1
    c.transport.close()
    s = cm.snapshot(["192.0.2.10"])
    assert s["open_now"] == 0 and s["opened_1h_total"] == 1


def test_a_client_dropped_without_close_is_counted_closed():
    import gc
    c = cm.track_dc(_dc(), "192.0.2.10", 9000)
    c.transport.connect()
    del c
    gc.collect()
    assert cm.snapshot(["192.0.2.10"])["open_now"] == 0


def test_peaks_series_and_the_last_hour(_clean):
    ids = [cm.opened("192.0.2.10", 9000, "Direct Connect", part=p) for p in ("Poller", "BMS recording", "Scheduler")]
    cm.sample()
    for i in ids[1:]:
        cm.closed(i)
    _clean["now"] = T0 + 600
    cm.sample()
    s = cm.snapshot(["192.0.2.10"])
    assert s["open_now"] == 1 and s["peak_1h"] == 3 and s["peak_24h"] == 3
    assert s["opened_1h"] == {"BMS recording": 1, "Poller": 1, "Scheduler": 1}
    assert [n for _, n in s["series"]] == [3, 1]
    _clean["now"] = T0 + 2 * 3600
    cm.sample()
    s = cm.snapshot(["192.0.2.10"])
    assert s["peak_1h"] == 1 and s["peak_24h"] == 3 and s["opened_1h_total"] == 0


def test_other_addresses_are_not_counted():
    cm.opened("192.0.2.99", 9000, "Direct Connect", part="Poller")
    assert cm.snapshot(["192.0.2.10"])["open_now"] == 0


# ── where the bridge opens them ──────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


def test_every_direct_connect_client_is_tracked():
    from franklinwh_direct_connect_bridge import client, config
    c = client._client(config.get_settings(), "192.0.2.10")
    assert getattr(c.transport, "_fwh_tracked", False) is True
    assert getattr(c.transport, "on_event", None) is not None or c.transport.connect.__name__ == "connect" and c.transport.connect.__qualname__.startswith("track_dc")


def test_a_library_event_is_counted_against_the_part():
    c = cm.track_dc(_dc(), "192.0.2.10", 9000)
    c.transport.on_event("timeout", c.transport)
    c.transport.on_event("stale_frame", c.transport)
    c.transport.on_event("connect_failed", c.transport)
    e = cm.snapshot(["192.0.2.10"])["events_1h"]
    assert e == {"Failed attempts": 1, "Timeouts": 1, "Late replies discarded": 1, "Re-logins": 0}


def test_a_raising_monitor_never_breaks_the_request(monkeypatch):
    c = cm.track_dc(_dc(), "192.0.2.10", 9000)
    monkeypatch.setattr(cm, "opened", lambda *a, **k: 1 / 0)
    c.transport.connect()                                       # no exception


# ── against the library's own Emulator (franklinwh-direct-connect-api 0.10.1) ──────
EMU_PORT = 19347


def _real_client(port, timeout=0.5, retries=1):
    from franklinwh_direct_connect_api import DirectConnectClient
    return cm.track_dc(DirectConnectClient("127.0.0.1", port, timeout=timeout, retries=retries),
                       "127.0.0.1", port)


def test_emulator_a_healthy_session_is_one_open_then_none():
    from franklinwh_direct_connect_api import Emulator
    with Emulator(port=EMU_PORT):
        c = _real_client(EMU_PORT)
        with c:
            c.login(); c.power_flow()
            assert cm.snapshot(["127.0.0.1"])["open_now"] == 1
        s = cm.snapshot(["127.0.0.1"])
    assert s["open_now"] == 0 and s["opened_1h_total"] == 1


@needs_fault_modes
def test_emulator_a_silent_aGate_leaves_nothing_counted_open():
    """0.10.1 drops the socket inside the failed request (not through close()); the
    monitor must see that drop, or open_now stays inflated after every failure."""
    from franklinwh_direct_connect_api import Emulator
    with Emulator(port=EMU_PORT + 1, fault="silent"):
        c = _real_client(EMU_PORT + 1, timeout=0.3, retries=1)
        with pytest.raises(Exception):
            with c:
                c.login(); c.power_flow()
        s = cm.snapshot(["127.0.0.1"])
    assert s["open_now"] == 0
    assert s["opened_1h_total"] >= 1 and s["events_1h"]["Timeouts"] >= 1


@needs_fault_modes
def test_emulator_a_refused_aGate_counts_attempts_not_connections():
    import socket
    with socket.socket() as hold:                              # a port nobody listens on
        hold.bind(("127.0.0.1", 0)); port = hold.getsockname()[1]
    c = _real_client(port, retries=1)
    with pytest.raises(Exception):
        with c:
            pass
    s = cm.snapshot(["127.0.0.1"])
    assert s["opened_1h_total"] == 0 and s["events_1h"]["Failed attempts"] == 2


def test_the_modbus_client_and_the_probe_are_recorded():
    bc = (ROOT / "battery_control.py").read_text()
    assert 'conn_monitor.opened(eff_host, eff_port, "Modbus")' in bc
    assert 'conn_monitor.closed(getattr(c, "_fwh_conn_id", None))' in bc
    assert "conn_monitor.opened(h, dc_port" in (ROOT / "diagnostics.py").read_text()


def test_the_monitor_never_breaks_a_modbus_close():
    from franklinwh_direct_connect_bridge import battery_control

    class C:
        def disconnect(self):
            raise OSError("already closed")
    battery_control._close(C())                                 # no _fwh_conn_id, raises inside


# ── the endpoint and the card ────────────────────────────────────────────────
def test_endpoint_reports_the_gateways_addresses(monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, state
    state.register_gateway("gw-cm", "192.0.2.10", "Test aGate")
    try:
        cm.opened("192.0.2.10", 9000, "Direct Connect", part="Poller")
        cm.opened("192.0.2.10", 502, "Modbus", part="Scheduler")
        d = TestClient(app_module.create_app()).get("/api/diagnostics/connections?gateway=gw-cm").json()
        assert d["open_now"] == 2 and d["by_kind"] == {"Direct Connect": 1, "Modbus": 1}
        assert "other clients are not visible" in d["scope"]
    finally:
        state.unregister_gateway("gw-cm")


def test_health_card_shows_it():
    html = (ROOT / "templates" / "tabs" / "health.html").read_text()
    assert 'data-testid="conn-monitor"' in html and "api/diagnostics/connections" in html
    assert "This bridge's Direct Connect connections" in html          # the old row stays


def test_a_tasks_part_follows_its_reads_into_to_thread():
    """Live check 2026-12-06: the poller's reads (asyncio.to_thread -> client.*) were
    counted as 'Other'; the stack has no poller frame there. set_part() carries over."""
    import asyncio

    async def task():
        cm.set_part("Poller")
        return await asyncio.to_thread(lambda: cm.opened("192.0.2.10", 9000, "Direct Connect"))
    asyncio.run(task())
    assert cm.snapshot(["192.0.2.10"])["by_part"] == {"Poller": 1}
    assert cm.part_of_caller() == "Other"                      # not leaked outside the task


def test_poller_and_scheduler_set_their_part():
    assert 'conn_monitor.set_part("Poller")' in (ROOT / "poller.py").read_text()
    assert 'conn_monitor.set_part("Scheduler")' in (ROOT / "scheduler_worker.py").read_text()
    assert 'conn_monitor.set_part("BMS recording")' in (ROOT / "bms_record.py").read_text()


def test_peaks_count_connections_too_short_for_a_sample():
    """Live check: 'Most at once' read 0 while 28 had opened, each closed within a
    second, between 10 s samples. The count at each open is kept."""
    a = cm.opened("192.0.2.10", 9000, "Direct Connect", part="Poller")
    b = cm.opened("192.0.2.10", 9000, "Direct Connect", part="Web UI / API")
    cm.closed(a); cm.closed(b)
    cm.opened("192.0.2.10", 502, "Modbus", part="Scheduler")
    s = cm.snapshot(["192.0.2.10"])
    assert s["peak_1h"] == 2 and s["peak_24h"] == 2 and s["open_now"] == 1


def test_the_problems_row_shows_only_when_the_library_reports_them():
    from franklinwh_direct_connect_api import transport
    assert cm.snapshot(["192.0.2.10"])["events_supported"] is hasattr(transport, "EVENTS")
    html = (ROOT / "templates" / "tabs" / "health.html").read_text()
    assert 'x-show="c.events_supported">Problems in the last hour' in html


def test_the_card_waits_for_a_gateway():
    """G1 on 0.5.80's release branch: the card fetched before the active gateway was known
    and the endpoint answered 400 (console errors, failed HTTP calls)."""
    html = (ROOT / "templates" / "tabs" / "health.html").read_text()
    card = html[html.index('data-testid="conn-monitor"'):]
    card = card[:card.index("</template>")]
    assert "if (!$store.app.selectedGateway) return;" in card
    assert re.search(r"\$watch\('\$store\.app\.selectedGateway', \(\) => \{?\s*load\(\)", card)
