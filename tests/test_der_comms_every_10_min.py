"""Owner 2026-12-04: der_comms (1205) is the installer's SunSpec Modbus / IEEE 2030.5 switch
and rarely changes, yet summary() read it on every poll. On V12R02B65D00 a 1205 read once
went unanswered just before the aGate dropped (franklinwh-direct-connect-api#73). Read it at
start-up, after a reconnect, after the bridge changes it, and otherwise every 10 minutes."""
import pytest

from franklinwh_direct_connect_bridge import client as client_mod, config

HOST = "192.0.2.10"
LOGIN = {"result": 0, "IBG_SN": "SNTEST0001", "IBG_VER": "V12R02B65D00"}
PF = {"result": 0, "soc": 50, "p_sun": 0, "p_fhp": 0, "p_uti": 0, "p_load": 0}


class _Fake:
    def __init__(self):
        self.der_reads = 0

    # the 1701 / 1709 slow reads (#1030): nothing to report here
    def install_profile(self): return {}
    def relay_status(self): return {}
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self): return dict(LOGIN)
    def power_flow(self): return dict(PF)
    def mode_list(self): return {"current_id": 1, "list": []}
    def der_comms(self):
        self.der_reads += 1
        return {"sunsMdEn": 1, "enable": 0}
    def smart_circuits(self): return {}
    def ibg_run_status(self): return {}
    def offgrid(self): return {}
    def set_der_comms(self, **kw): return {"result": 0}


@pytest.fixture
def fake(monkeypatch):
    f = _Fake()
    clock = {"t": 1000.0}
    monkeypatch.setattr(client_mod, "_client", lambda s, host=None: f)
    monkeypatch.setattr(client_mod.discover, "ping", lambda h, timeout=1.0: True)
    monkeypatch.setattr(client_mod, "_der_now", lambda: clock["t"])
    client_mod.forget_der_comms()
    f.clock = clock
    return f


def _summ():
    return client_mod.summary(config.get_settings(), HOST)


def test_read_once_then_reused_for_ten_minutes(fake):
    assert _summ()["der_comms"] == {"sunsMdEn": 1, "sep2": 0}
    fake.clock["t"] += 599
    assert _summ()["der_comms"] == {"sunsMdEn": 1, "sep2": 0}
    assert fake.der_reads == 1
    fake.clock["t"] += 2                      # past 10 minutes
    _summ()
    assert fake.der_reads == 2


def test_a_reconnect_reads_it_again(fake):
    _summ()
    client_mod.forget_der_comms(HOST)         # the poller, when the link comes back
    _summ()
    assert fake.der_reads == 2


def test_the_bridges_own_change_reads_it_again(fake):
    _summ()
    client_mod.set_der_comms(config.get_settings(), sunspec_modbus=True, host=HOST)
    _summ()
    assert fake.der_reads == 2
