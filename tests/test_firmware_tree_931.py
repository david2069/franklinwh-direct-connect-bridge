from pathlib import Path
"""#931 (owner 2026-12-02): firmware gets its own sub-tab on Health, shown as a tree:
aGate ▸ aPower 1…n, with CSV and JSON export of the whole tree.

What belongs to which aPower (the DC API library session, 2026-12-02): the 1101 login
manifest's scalars are the aGate's; 13 of its fields are lists, but nothing establishes
that entry i is aPower i (only one-aPower sites have been measured), so they are shown
as the aGate's "reported lists", not attributed. Per-aPower data comes only from 1833,
keyed by device id."""
import json
import pathlib
import shutil
import subprocess

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (PKG / "static/js/health_tab.js").read_text()
HTML = (PKG / "templates/tabs/health.html").read_text()

FW = {"gateway": {"protocolVer": "V1.12.02", "IBG_VER": "V12R02B65D00_261113", "SyHdVersion": 102,
                  "IBG_SN": "GW-1", "FPGA_VER": ["V12R01B00D00", "V12R01B00D01"],
                  "FHP_SN": ["AP-1", "AP-2"]},
      "devices": [{"id": 1, "opt": 0, "result": 0, "reason": 0, "bms_ver": "V11R50B07D00", "fhp_sn": "AP-1"},
                  {"id": 2, "opt": 0, "result": 0, "reason": 0, "bms_ver": "V11R50B07D01", "fhp_sn": "AP-2"}]}


def _node(expr):
    script = ("globalThis.window = globalThis; globalThis.document = { addEventListener() {} };\n"
              + JS + f"\nconsole.log(JSON.stringify({expr}));")
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                     check=True).stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@needs_node
def test_the_tree_keeps_lists_unattributed_and_apowers_from_1833():
    t = _node(f"FWHFirmware.treeOf({json.dumps(FW)})")
    assert [r["key"] for r in t["agate"]] == ["protocolVer", "IBG_VER", "SyHdVersion"]
    assert [r["key"] for r in t["serials"]] == ["IBG_SN"]
    assert [r["key"] for r in t["lists"]] == ["FPGA_VER", "FHP_SN"]
    assert t["lists"][0]["value"] == ["V12R01B00D00", "V12R01B00D01"]
    assert [u["id"] for u in t["units"]] == [1, 2]
    assert [r["key"] for r in t["units"][0]["rows"]] == ["bms_ver", "fhp_sn"]   # no opt/result/reason


@needs_node
def test_export_has_every_value_with_its_device_and_api_name():
    rows = _node(f"FWHFirmware.exportRows({json.dumps(FW)})")
    assert {"device": "aGate", "field": "Gateway firmware", "value": "V12R02B65D00_261113",
            "api_name": "IBG_VER"} in rows
    assert {"device": "aGate (reported list)", "field": "FPGA", "value": "V12R01B00D01",
            "api_name": "FPGA_VER[2]"} in rows
    assert {"device": "aPower 2", "field": "BMS", "value": "V11R50B07D01", "api_name": "bms_ver"} in rows
    csv = _node(f"FWHFirmware.toCsv(FWHFirmware.exportRows({json.dumps(FW)}))")
    assert csv.splitlines()[0] == "device,field,value,api_name"
    assert '"aGate (reported list)",FPGA,V12R01B00D01,FPGA_VER[2]' in csv or \
        "aGate (reported list),FPGA,V12R01B00D01,FPGA_VER[2]" in csv
    assert _node('FWHFirmware.toCsv([{device: "a,b", field: \'say "hi"\', value: 1, api_name: "x"}])') \
        .splitlines()[1] == '"a,b","say ""hi""",1,x'


def test_health_has_overview_and_firmware_sub_tabs():
    for tid in ("health-subtabs", "fw-tree", "fw-agate", "fw-lists", "fw-apower",
                "fw-export-csv", "fw-export-json"):
        assert f'data-testid="{tid}"' in HTML, tid
    assert "view === 'firmware'" in HTML and "view === 'overview'" in HTML
    assert "isn't confirmed to match the aPowers" in HTML
    assert "exportFw('csv')" in HTML and "exportFw('json')" in HTML


def test_one_apower_opens_on_its_own_several_start_closed():
    assert "units.length === 1" in JS


def test_firmware_only_with_advanced_tools():
    """Owner 2026-12-02: Firmware is hidden unless Advanced tools (Settings → Display) is on.
    With it off, nothing links to Firmware and a remembered Firmware sub-tab shows Overview.
    #1112 (owner 2026-12-06) added Reports and Connection, always shown."""
    assert 'data-testid="health-subtabs"' in HTML
    i = HTML.index('data-testid="health-subtabs"')
    bar = HTML[i:i + 600]
    assert "$store.app.advancedTools ? [['firmware','Firmware']] : []" in bar
    assert "v === 'firmware' && !this.$store.app.advancedTools ? 'overview' : v" in JS
    assert "sub === 'firmware'" not in HTML and "view === 'firmware'" in HTML
    app = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
           / "static" / "js" / "app.js").read_text()
    assert "key === 'health' && c.id === 'firmware' && !this.advancedTools" in app
    # The aGate session for firmware is opened only when Firmware is shown.
    assert "if (v === 'firmware' && !this.fw && shown()) this.load();" in JS
