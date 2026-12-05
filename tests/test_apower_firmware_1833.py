"""Each aPower's Home Assistant device shows the aPower's own firmware (#1051 follow-up).

The firmware is 1833 ``device_firmware(id)`` ``bms_ver``, the value the Battery tab shows
as Firmware for each aPower. Read at start and then every APOWER_FW_EVERY_S, never every
poll. Unknown leaves ``sw_version`` out; never the bridge's version. Ownership of the
aPower device still follows its via_device. Also: the Battery tab's cell spread (Δ) is
rounded, not float noise. Serials and versions are made up.
"""
import json
import pathlib

import pytest

from franklinwh_direct_connect_bridge import client, config, ha_instances, poller, state
from franklinwh_direct_connect_bridge.publish import entities, identity, mqtt_scan

NODE = "testagate0003"
SN = "TESTAGATE0003"
AP1, AP2 = "TESTAPOWER00000D44", "TESTAPOWER00000E55"
FW = "V11R50B03D00"
SRC = pathlib.Path(client.__file__).parent


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _cfgs(apowers):
    dev = entities.device_info(NODE, SN, "V1")
    return dict(entities.discovery_configs(NODE, dev, "fwh_dc", "homeassistant",
                                           list(entities.GROUPS), apowers=apowers)[0])


def _dev(c, n=1):
    return c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_{n}_soh_pct/config"]["device"]


# ── discovery ──────────────────────────────────────────────────────────────────────────
def test_apower_device_carries_its_own_firmware():
    c = _cfgs({1: {"serial": AP1, "model": None, "firmware": FW},
               2: {"serial": AP2, "model": None, "firmware": "V11R51B00D00"}})
    assert _dev(c, 1)["sw_version"] == FW
    assert _dev(c, 2)["sw_version"] == "V11R51B00D00"
    # the aGate device is unchanged
    assert c[f"homeassistant/sensor/fwh_dc_{NODE}/soc/config"]["device"]["sw_version"] \
        .startswith("Direct Connect Bridge v")


@pytest.mark.parametrize("fw", [None, "", "   "])
def test_unknown_firmware_leaves_sw_version_out(fw):
    d = _dev(_cfgs({1: {"serial": AP1, "model": None, "firmware": fw}}))
    assert "sw_version" not in d


def test_never_the_bridge_version():
    for aps in ({1: {"serial": AP1, "model": None}}, None,
                {1: {"serial": AP1, "model": None, "firmware": FW}}):
        for t, c in _cfgs(aps).items():
            if "_apower_" in t:
                assert "Direct Connect Bridge" not in (c["device"].get("sw_version") or ""), t


# ── the poller ─────────────────────────────────────────────────────────────────────────
def test_ha_apowers_hands_the_firmware(monkeypatch):
    gw = state.GatewayState(id="gfw", serial=SN, serial_locked=True)
    gw.apower_ids = [1, 2]
    gw.apower_serials = {1: AP1}
    gw.apower_firmware = {1: FW}
    monkeypatch.setattr(poller, "_apower_model", lambda st, g: None)
    assert poller.ha_apowers(config.Settings(), gw) == {
        1: {"serial": AP1, "model": None, "firmware": FW},
        2: {"serial": None, "model": None, "firmware": None}}


def test_1833_is_read_at_start_then_on_its_slow_cadence(monkeypatch):
    calls = []

    def fake(s, host, ids):
        calls.append(list(ids))
        return {1: FW}
    monkeypatch.setattr(client, "apower_firmware", fake)
    gw = state.GatewayState(id="gfw2", serial=SN, serial_locked=True)
    gw.configured_host = "10.0.0.9"
    s = config.Settings()
    poller.refresh_apower_firmware(s, gw, now=1000.0)         # no aPower listed yet: no read
    assert calls == []
    gw.apower_ids = [1, 2]
    poller.refresh_apower_firmware(s, gw, now=1000.0)         # at start
    assert calls == [[1, 2]] and gw.apower_firmware == {1: FW}
    for k in range(1, 60):                                    # every poll for ~an hour
        poller.refresh_apower_firmware(s, gw, now=1000.0 + k * 10)
    assert len(calls) == 1
    poller.refresh_apower_firmware(s, gw, now=1000.0 + poller.APOWER_FW_EVERY_S)
    assert len(calls) == 2
    assert poller.APOWER_FW_EVERY_S >= 3600


def test_a_failed_1833_keeps_the_firmware_already_read(monkeypatch):
    gw = state.GatewayState(id="gfw3", serial=SN, serial_locked=True)
    gw.configured_host = "10.0.0.9"
    gw.apower_ids = [1]
    gw.apower_firmware = {1: FW}

    def boom(*a, **k):
        raise OSError("timeout")
    monkeypatch.setattr(client, "apower_firmware", boom)
    poller.refresh_apower_firmware(config.Settings(), gw, now=5.0)
    assert gw.apower_firmware == {1: FW}


# ── the read ───────────────────────────────────────────────────────────────────────────
class _C:
    def __init__(self, fw):
        self.fw, self.asked = fw, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self):
        return {}

    def device_firmware(self, i):
        self.asked.append(i)
        v = self.fw.get(i)
        if isinstance(v, Exception):
            raise v
        return {"id": i, "fhp_sn": "X", "bms_ver": v, "pe_ver": "", "ibg_ver": "V12R02B65D00"}


def test_the_read_takes_bms_ver_per_aPower(monkeypatch):
    c = _C({1: FW, 2: "", 3: OSError("x")})
    monkeypatch.setattr(client, "_client", lambda s, h=None: c)
    assert client.apower_firmware(config.Settings(), "10.0.0.9", [1, 2, 3]) == {1: FW}
    assert c.asked == [1, 2, 3]


def test_mock_gateway_firmware_comes_from_the_mock():
    """The in-process mock (the library emulator) answers 1833 with its own bms_ver."""
    from franklinwh_direct_connect_bridge import mockgw
    host = mockgw.start_mock("gw-fw-mock", seed=7, units=2)
    try:
        got = client.apower_firmware(config.Settings(), host, [1, 2])
    finally:
        mockgw.stop_mock("gw-fw-mock")
    assert set(got) == {1, 2} and all(v and isinstance(v, str) for v in got.values())


# ── ownership still follows the via_device ─────────────────────────────────────────────
def test_apower_devices_with_firmware_stay_ours_for_the_scans():
    msgs = {t: json.dumps(c).encode()
            for t, c in _cfgs({1: {"serial": AP1, "model": None, "firmware": FW}}).items()}
    out = mqtt_scan.find_orphans(msgs, [NODE], "homeassistant")
    assert out["foreign"] == [] and out["orphan_topics"] == []
    gone = mqtt_scan.find_orphans(msgs, [], "homeassistant")
    assert gone["foreign"] == [] and len(gone["orphan_topics"]) == len(msgs)
    r = mqtt_scan.analyze(msgs, identity.device_ident(NODE), "homeassistant", NODE)
    assert r["foreign_count"] == 0 and not r["collision"]


def test_ha_registry_templates_fall_back_to_the_via_device_for_a_firmware_sw_version():
    for tpl in (ha_instances.BRIDGE_ENTITIES_TEMPLATE, ha_instances.BRIDGE_ENTITY_COUNTS_TEMPLATE,
                ha_instances.FRANKLIN_DEVICES_TEMPLATE):
        assert "{% if not sw and via %}" not in tpl
        assert "device_attr(via, 'sw_version')" in tpl


# ── Battery tab: cell spread ───────────────────────────────────────────────────────────
def test_cell_spread_is_rounded():
    html = (SRC / "templates/tabs/battery.html").read_text()
    js = (SRC / "static/js/battery_tab.js").read_text()
    assert "x-text=\"stats.spread + 'mV'\"" not in html
    assert "fmtMv(stats.spread)" in html
    assert "fmtMv(" in js and "toFixed(1)" in js.split("fmtMv(", 1)[1][:200]
