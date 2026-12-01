"""#895: before any Force Discharge the bridge runs franklinwh-modbus's own reserve and
mode check (0.15.0, S1 #90). Emergency Backup (reserve 100 %) or an unread mode refuses it
and nothing is sent; without a target SoC the discharge stops at the library's floor.
Charge, Standby and Release are never checked."""
import pytest
from franklinwh_modbus.controller import FranklinWHController

from franklinwh_direct_connect_bridge import battery_control as bc


class _Ctl:
    """A controller with the library's real validation and a chosen reserve."""
    validate_target_soc = FranklinWHController.validate_target_soc
    validate_soc_safety = FranklinWHController.validate_soc_safety
    ABSOLUTE_MIN_SOC = FranklinWHController.ABSOLUTE_MIN_SOC
    ABSOLUTE_MAX_SOC = FranklinWHController.ABSOLUTE_MAX_SOC
    SAFETY_MARGIN_PCT = FranklinWHController.SAFETY_MARGIN_PCT

    def __init__(self, reserve, soc=60):
        self.reserve, self.soc, self.sent = reserve, soc, []

    def get_effective_reserve_level(self):
        return self.reserve, "test"

    def read_battery_status(self):
        return {"soc": self.soc}

    def send_command(self, cmd, dry_run=False):
        self.sent.append(cmd)
        return True, "sent"

    def reset_control_state(self):
        pass

    def read_control_status(self):
        return {"wset_enabled": 0}

    def disconnect(self):
        pass


@pytest.fixture
def run(monkeypatch):
    bc._clear_active()
    monkeypatch.setattr(bc, "_watchdog_loop", lambda *a, **k: None)
    monkeypatch.setattr(bc, "capability", lambda h: {"ready": True, "state": "ready", "reason": "", "hint": ""})
    monkeypatch.setattr(bc, "_ratings", lambda c: (5000, 5000))
    monkeypatch.setattr(bc, "available", lambda: (True, ""))          # Release's own gate
    monkeypatch.setattr(bc, "is_mock_target", lambda h: False)
    armed = {}
    real_arm = bc._arm_watchdog

    def arm(host, cmd, watts, duration_s, target_soc, **k):
        armed["target_soc"] = target_soc
        return real_arm(host, cmd, watts, duration_s, target_soc, **k)
    monkeypatch.setattr(bc, "_arm_watchdog", arm)

    def go(ctl, cmd="Force Discharge", **kw):
        monkeypatch.setattr(bc, "_connect", lambda h: (ctl, lambda power_watts: power_watts))
        kw.setdefault("soc_getter", lambda: ctl.soc)
        return bc.execute(cmd, host="10.0.0.9", power_w=1000, power_mode="w", **kw)
    yield go, armed
    bc._clear_active()


def test_emergency_backup_refuses_a_discharge_and_sends_nothing(run):
    go, _ = run
    ctl = _Ctl(reserve=100)
    out = go(ctl, target_soc=30)
    assert out["ok"] is False and out["confirmed"] is False and "E002" in out["result"]
    assert ctl.sent == []


def test_an_unread_mode_refuses_a_discharge(run):
    go, _ = run
    ctl = _Ctl(reserve=None)
    out = go(ctl, target_soc=30)
    assert out["ok"] is False and "E007" in out["result"] and ctl.sent == []


def test_a_target_below_the_reserve_is_refused(run):
    go, _ = run
    ctl = _Ctl(reserve=20, soc=60)
    assert "E002" in go(ctl, target_soc=22)["result"] and ctl.sent == []


def test_a_target_above_the_reserve_goes_through(run):
    go, armed = run
    ctl = _Ctl(reserve=20, soc=60)
    assert go(ctl, target_soc=30)["ok"] is True and len(ctl.sent) == 1
    assert armed["target_soc"] == 30


def test_without_a_target_the_discharge_stops_at_the_librarys_floor(run):
    go, armed = run
    ctl = _Ctl(reserve=20, soc=60)
    out = go(ctl)
    assert out["ok"] is True and armed["target_soc"] == 25          # reserve + 5 % margin
    assert "25%" in out["result"]


def test_unknown_soc_falls_back_to_a_live_read(run):
    go, _ = run
    ctl = _Ctl(reserve=20, soc=60)
    assert go(ctl, target_soc=30, soc_getter=lambda: None)["ok"] is True


def test_charge_standby_and_release_are_not_checked(run):
    go, _ = run
    for cmd in ("Force Charge", "Force Standby", "Release"):
        assert go(_Ctl(reserve=None), cmd=cmd)["ok"] is True, cmd


def test_the_controller_leaves_the_agate_free_between_calls(monkeypatch):
    """0.14.0 made persistent=True the default; the bridge keeps per-call sessions so the
    aGate's Modbus TCP Server stays free for other clients."""
    seen = {}

    class _C:
        def __init__(self, host, **kw):
            seen.update(kw)

        def connect(self):
            return True
    monkeypatch.setattr(bc, "_lib", lambda: (_C, object))
    monkeypatch.setattr(bc, "_no_connect_writes", lambda c: None)
    bc._connect("10.0.0.9")
    assert seen.get("persistent") is False
