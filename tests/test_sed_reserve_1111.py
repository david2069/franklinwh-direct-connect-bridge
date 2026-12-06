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
    st = SimpleNamespace(modes=[TOU, SED], updates=[], fail_read=False)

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
