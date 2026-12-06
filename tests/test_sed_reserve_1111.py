"""#1111: set the Smart Energy Dispatch reserve through the FranklinWH cloud (workMode 7).

Owner, 2026-12-06: the bridge should set the SED reserve; franklinwh-cli already does it
(``mode --set SED --soc 30`` accepted, confirmed, read back 30 on the owner's site). The
bridge makes the CLI's checks first (enrolled, editSocFlag, minSoc-maxSoc) and writes
nothing when one fails.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest

from franklinwh_direct_connect_bridge import client, providers

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"

SED = {"workMode": 7, "name": "Smart Energy Dispatch", "soc": 30.0, "minSoc": 0.0,
       "maxSoc": 100.0, "editSocFlag": True, "active": True}
TOU = {"workMode": 1, "name": "Time-of-Use", "soc": 20.0, "minSoc": 0.0, "maxSoc": 100.0,
       "editSocFlag": True, "active": False}


@pytest.fixture
def cloud(monkeypatch):
    """A stand-in FranklinWHCloud: get_all_mode_soc returns ``modes``; update_soc is recorded."""
    import franklinwh_cloud.wrapper as wrapper
    st = SimpleNamespace(modes=[TOU, SED], updates=[], fail_read=False, stuck=False)

    class FakeCloud:
        def __init__(self, **kw):
            pass

        async def login(self):
            return None

        async def select_gateway(self, gw):
            return None

        async def get_all_mode_soc(self):
            if st.fail_read:
                raise RuntimeError("cloud read failed")
            return [dict(m) for m in st.modes]

        async def update_soc(self, requestedSOC=0, workMode=0, electricityType=1):
            st.updates.append((requestedSOC, workMode, electricityType))
            st.modes = [({**m, "soc": float(requestedSOC)} if m["workMode"] == workMode
                         and not st.stuck else m) for m in st.modes]
            return {"code": 200}

    monkeypatch.setattr(wrapper, "FranklinWHCloud", FakeCloud)
    return st


def test_sed_is_a_reserve_mode():
    for name in ("sed", "smart energy dispatch", "smart-energy-dispatch"):
        assert providers._RESERVE_WORKMODE[name] == 7


def test_sed_reserve_is_written_as_workmode_7(cloud):
    out = providers._cloud_set_reserve("a@b.c", "x", "SN1", 7, 35)
    assert cloud.updates == [(35, 7, 1)] and out["cloud"] == {"code": 200}
    assert out["prior"]["soc"] == 30.0


@pytest.mark.parametrize("modes,soc,why", [
    ([TOU], 30, "isn't enrolled in Smart Energy Dispatch"),
    ([TOU, {**SED, "editSocFlag": False}], 30, "doesn't allow changing"),
    ([TOU, {**SED, "minSoc": 10.0, "maxSoc": 80.0}], 85, "between 10 and 80"),
    ([TOU, {**SED, "minSoc": 10.0, "maxSoc": 80.0}], 5, "between 10 and 80"),
])
def test_a_failed_check_writes_nothing(cloud, modes, soc, why):
    cloud.modes = modes
    out = providers._cloud_set_reserve("a@b.c", "x", "SN1", 7, soc)
    assert cloud.updates == [] and why in out["refused"]


def test_without_the_cloud_entry_nothing_is_written(cloud):
    cloud.fail_read = True
    with pytest.raises(RuntimeError):
        providers._cloud_set_reserve("a@b.c", "x", "SN1", 7, 30)
    assert cloud.updates == []


def test_other_modes_keep_writing_without_the_sed_checks(cloud):
    cloud.fail_read = True                       # best-effort prior, as before
    providers._cloud_set_reserve("a@b.c", "x", "SN1", 2, 12)
    assert cloud.updates == [(12, 2, 1)]


def test_a_refusal_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(providers, "_lib_available", lambda m: True)
    monkeypatch.setattr(providers, "_cloud_set_reserve",
                        lambda *a: {"cloud": None, "prior": None,
                                    "refused": "this gateway isn't enrolled in Smart Energy Dispatch"})
    from franklinwh_direct_connect_bridge import config
    s = config.Settings(fwh_cloud_email="a@b.c", fwh_cloud_password="x")
    out = providers.set_reserve(s, "sed", 30, serial="SN1")
    assert out["ok"] is False and out["workMode"] == 7 and "enrolled" in out["detail"]


def test_the_read_back_finds_sed_by_name(monkeypatch):
    ml = {"current_id": 1088, "list": [
        {"id": 1, "name": "Ausgrid EA11 TOU", "scheduling_type": 1, "reserved_soc": 20},
        {"id": 1088, "name": "Smart Energy Dispatch", "scheduling_type": 5, "reserved_soc": 30}]}

    class C:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self):
            pass

        def mode_list(self):
            return ml
    monkeypatch.setattr(client, "_client", lambda s, h=None: C())
    assert client.reserve_for_workmode(None, 7, host="192.0.2.10") == 30
    assert client.reserve_for_workmode(None, 1, host="192.0.2.10") == 20


def test_endpoint_and_control_page_offer_it():
    app = (ROOT / "app.py").read_text()
    assert '_WORKMODE_NAME = {1: "tou", 2: "self", 3: "backup", 7: "sed"}' in app
    html = (ROOT / "templates" / "tabs" / "control.html").read_text()
    assert "[{alias:'sed', name:'Smart Energy Dispatch'" in html
    assert "set it in the FranklinWH app" not in html


def test_sed_is_confirmed_from_the_cloud(cloud):
    """Measured 2026-12-06 (owner-approved, reference aGate on Self-Consumption): after a
    SED reserve write the cloud read 31 while the aGate's 1726 stayed 10 for 80 s."""
    out = providers._cloud_set_reserve("a@b.c", "x", "SN1", 7, 31)
    assert out["cloud_reads"] == 31.0


def test_a_cloud_that_did_not_change_is_not_confirmed(cloud):
    cloud.stuck = True
    out = providers._cloud_set_reserve("a@b.c", "x", "SN1", 7, 31)
    assert out["cloud_reads"] == 30.0


def test_other_modes_get_no_cloud_read_back(cloud):
    out = providers._cloud_set_reserve("a@b.c", "x", "SN1", 2, 12)
    assert "cloud_reads" not in out


def test_endpoint_confirms_sed_from_the_cloud_not_the_agate(monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, state
    state.register_gateway("gw-sed", "192.0.2.10", "Test aGate")
    gw = state.get_gateway("gw-sed")
    gw.serial, gw.serial_locked = "SN1", True
    monkeypatch.setattr(providers, "reserve_provider",
                        lambda s: {"candidates": [{"kind": "cloud-lib", "available": True}]})
    monkeypatch.setattr(providers, "set_reserve", lambda *a, **k: {
        "ok": True, "mode": "sed", "workMode": 7, "requested_soc": 31, "prior": {"soc": 10},
        "cloud_reads": 31.0})
    seen = []
    monkeypatch.setattr(client, "reserve_for_workmode", lambda *a, **k: seen.append(1) or 10)
    monkeypatch.setattr(providers, "cloud_auth_status", lambda: {"state": "valid"})
    try:
        c = TestClient(app_module.create_app())
        r = c.post("/api/cloud/reserve?gateway=gw-sed", json={"mode": "sed", "soc": 31})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["confirmed"] is True and d["confirmed_by"] == "cloud" and d["reads"] == 31
        assert seen == []                        # the aGate isn't asked for SED
    finally:
        state.unregister_gateway("gw-sed")


def test_the_card_names_who_confirmed_it():
    html = (ROOT / "templates" / "tabs" / "control.html").read_text()
    assert "res.confirmed_by === 'cloud' ? 'the FranklinWH cloud confirms it'" in html
    js = (ROOT / "static" / "js" / "app.js").read_text()
    assert "confirmed_by: d.confirmed_by" in js
