"""#838: System Setup read a generator and V2L as installed against the aGate's own
switches. The owner's reads (2026-11-26): 1901 genEn 0 with a leftover model "Test" and
rating 33, and v2LModeEnable 0. Now: generator from genEn (or generator power), V2L from
v2LModeEnable (or real energy through the car switch); a leftover model, rating or
rounding noise no longer counts. System Setup gains a V2L switch to override it."""
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import client as client_mod
from franklinwh_direct_connect_bridge import generator
from franklinwh_direct_connect_bridge import system_setup as ss

ROOT = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"

OWNER_1901 = {"genEn": 0, "genStat": 0, "power": 0, "genModel": "Test", "genRatedPower": 33,
              "genpowerGen": 0, "v2LModeEnable": 0, "v2LRunState": 0}


class _C:
    def __init__(self, gen=None, sc=None, meter=None):
        self._gen, self._sc, self._meter = gen or {}, sc or {}, meter or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self):
        return {}

    def solar_pv(self):
        return {}

    def generator(self):
        return self._gen

    def smart_circuits(self):
        return self._sc

    def smart_circuit_meter(self):
        return self._meter


@pytest.fixture
def derive(monkeypatch):
    ss._derive_cache.clear()

    def go(**kw):
        ss._derive_cache.clear()
        monkeypatch.setattr(client_mod, "_client", lambda s, host=None: _C(**kw))
        return ss._derive(object(), "h")
    yield go
    ss._derive_cache.clear()


def test_a_leftover_model_and_rating_is_not_a_generator(derive):
    d = derive(gen=OWNER_1901)
    assert d["generator_input"] is False
    assert "genEn" in d["_sources"]["generator_input"]
    assert generator.installed(OWNER_1901) is False


def test_the_generator_switch_or_its_power_is(derive):
    assert derive(gen={**OWNER_1901, "genEn": 1})["generator_input"] is True
    assert generator.installed({**OWNER_1901, "genpowerGen": 2500}) is True


def test_firmware_without_genen_still_counts_a_model():
    assert generator.installed({"genModel": "G-7"}) is True


def test_v2l_follows_v2lmodeenable_not_the_car_switch(derive):
    d = derive(gen=OWNER_1901, sc={"CarSwConsSupEnable": 1})
    assert d["v2l"] is False and "v2LModeEnable" in d["_sources"]["v2l"]
    d = derive(gen={**OWNER_1901, "v2LModeEnable": 1})
    assert d["v2l"] is True and "v2LModeEnable" in d["_sources"]["v2l"]


def test_rounding_noise_on_the_car_switch_meter_is_not_v2l(derive):
    d = derive(gen=OWNER_1901, meter={"CarSWExpEnergy": 3, "CarSWImpEnergy": 0})   # 0.03 kWh
    assert d["v2l"] is False
    d = derive(gen=OWNER_1901, meter={"CarSWExpEnergy": 1250, "CarSWImpEnergy": 0})  # 12.5 kWh
    assert d["v2l"] is True and "12.5 kWh" in d["_sources"]["v2l"]


def test_older_firmware_without_v2l_keys_uses_the_car_switch(derive):
    assert derive(gen={"genEn": 0}, sc={"CarSwConsSupEnable": 1})["v2l"] is True
    assert derive(gen={"genEn": 0})["v2l"] is False


def test_system_setup_has_a_v2l_switch():
    js = (ROOT / "static/js/settings_tab.js").read_text()
    html = (ROOT / "templates/tabs/settings.html").read_text()
    fields = js[js.index("sysFields() {"):js.index("sysChanged()")]
    assert "v2l: !!s.v2l" in fields
    assert "systemSetup.v2l = !systemSetup.v2l" in html
