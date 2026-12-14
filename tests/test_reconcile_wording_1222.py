"""#1222: after a bridge restart, the reconcile of an ended Modbus extensions force says what
17022 read, not "battery was still forced" when the aGate's own timeout had ended it.

Measured on the reference aGate (V12R02B65D00, 2026-12-14, one site): after the device
timeout only 17022 returns to 0; 17023-17027 hold the last command. The read here is a
fake; the Release is sent either way."""
import time

import pytest

from franklinwh_direct_connect_bridge import battery_control as bc


class _Store:
    def __init__(self, rows):
        self._rows, self.ended = rows, []

    def active_dispatches(self, *, host=None):
        return list(self._rows)

    def end_dispatch(self, did, *, status="ended", now=None):
        self.ended.append((did, status))

    def record_dispatch(self, **kw):
        pass


def _row(name=bc.EXT_SOURCE_NAME):
    return dict(id=7, schedule_id="_widget", name=name, gateway_id="", host="192.0.2.1",
                direction="charge", watts=3000, power_mode="w", target_soc=90,
                window_start_ts=time.time() - 900, window_end_ts=time.time() - 60)


@pytest.fixture
def run(monkeypatch):
    box = {"sent": [], "reads": 0, "src": {"kind": None}, "vpp": False}

    def _src(h, **k):
        box["reads"] += 1
        return box["src"]
    monkeypatch.setattr(bc, "_SOURCE", {})
    monkeypatch.setattr(bc, "status", lambda h: {"available": True, "vpp_active": box["vpp"]})
    monkeypatch.setattr(bc, "execute", lambda cmd, **kw: box["sent"].append(cmd)
                        or {"ok": True, "result": "ok"})
    monkeypatch.setattr(bc, "dispatch_source", _src)

    def go(row=None, policy="release"):
        st = _Store([row or _row()])
        return bc.reconcile_interrupted(st, "192.0.2.1", policy)[0], st
    box["go"] = go
    return box


@pytest.mark.parametrize("policy", ["release", "resume"])
def test_the_aGates_timeout_had_ended_it(run, policy):
    out, st = run["go"](policy=policy)
    assert out["action"] == "released" and run["sent"] == ["Release"]
    assert st.ended == [(7, "released")]
    assert "the aGate's own timeout had already ended the force" in out["detail"]
    assert "Modbus extensions put back at rest" in out["detail"]
    assert "still forced" not in out["detail"]


@pytest.mark.parametrize("kind", ["17000", "both", "sunspec"])
def test_still_on_keeps_the_old_words(run, kind):
    run["src"] = {"kind": kind}
    out, _ = run["go"]()
    assert run["sent"] == ["Release"] and "battery was still forced — RELEASED" in out["detail"]


@pytest.mark.parametrize("src", [None, {"kind": "unknown"}])
def test_not_read_says_so_and_still_releases(run, src):
    run["src"] = src
    out, _ = run["go"]()
    assert run["sent"] == ["Release"]
    assert "could not be read" in out["detail"] and "still forced" not in out["detail"]


def test_a_force_that_reads_on_through_wset_is_not_read_again(run):
    run["vpp"] = True
    out, _ = run["go"]()
    assert run["reads"] == 0 and "battery was still forced" in out["detail"]


def test_a_sunspec_row_is_not_read(run):
    run["vpp"] = True
    out, _ = run["go"](_row(name="Battery Control (widget)"))
    assert run["reads"] == 0 and "battery was still forced" in out["detail"]


def test_the_read_is_fresh(monkeypatch):
    """A cached answer from before the timeout must not decide the words."""
    monkeypatch.setattr(bc, "_SOURCE", {"192.0.2.1": (time.time(), {"kind": "17000"})})
    monkeypatch.setattr(bc, "effective_target", lambda h: (h, 502))
    monkeypatch.setattr(bc, "_not_configured", lambda h: "")
    seen = []

    class _C:
        def dispatch_source(self):
            seen.append(1)
            return {"kind": None}
    monkeypatch.setattr(bc, "_connect", lambda h: (_C(), None))
    monkeypatch.setattr(bc, "_close", lambda c: None)
    assert bc._ext_force_state("192.0.2.1") == "off" and seen == [1]
