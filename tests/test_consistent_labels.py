"""Consistent labels and values (owner 2026-12-01: "It needs to be consistent in labelling is
the key"; the casing mess of #770). The rule is in CLAUDE.md → "Labels and values: one
spelling". These tests hold it:

- each glossary term has one spelling; the variants found on 2026-12-01 are counted in
  BASELINE and may only go down (fixed when a change touches them), never up;
- Home Assistant entity names are Title Case; the text states the bridge publishes are
  Sentence case;
- the UI re-cases words only through ``$store.app.sentence()``: no new one-off
  ``charAt(0).toUpperCase()`` or CSS ``capitalize``.
"""
import re
from pathlib import Path

from franklinwh_direct_connect_bridge.publish import entities
from franklinwh_direct_connect_bridge.publish.network import network_state

PKG = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"


def _ui_and_ha_files():
    files = [p for p in (PKG / "static/js").glob("*.js") if ".min." not in p.name]
    files += list((PKG / "templates").rglob("*.html"))
    files += list((PKG / "publish").glob("*.py")) + list(PKG.glob("*.py"))
    return files


#: canonical spelling → the variants that must not be added. Whole words, case-sensitive.
GLOSSARY = {
    "Wi-Fi": ["WiFi", "Wifi"],
    "VPP Mode": ["VPP mode"],                       # as the FranklinWH app (#797)
    "SoC": ["SOC"],
    "Reserve SoC": ["Reserve SOC"],
    "Force Charge": ["Force charge"],
    "Force Discharge": ["Force discharge"],
    "Standby": ["Idle"],                            # a resting battery (#797)
    "Off-grid": ["Off-Grid"],                       # "off-grid" mid-sentence
    "Operating mode": ["Operating Mode"],           # "operating mode" mid-sentence
    "Audit trail": ["Audit Trail"],
    "Battery Control": ["Battery control"],
    "Energy Flow": ["Energy flow"],
    "System Setup": ["System setup"],
    "Home Energy Management System": ["Home energy management system"],   # HEMS (#1039)
    "Next 48 h": ["Next 48h"],                      # Smart Dispatch's sub-tab (#1039)
    "Starting up": ["Starting Up"],                 # the top bar's connection pill
    "Gateway to cloud": ["Gateway To Cloud", "Gateway to Cloud"],   # Network sub-tab (#1078)
    "Cloud info": ["Cloud Info"],                   # Network sub-tab (#1078)
    "Gateway IoT service": ["Gateway IOT Service", "Gateway IoT Service"],   # Cloud info card (#1078)
    "Rebooting": ["Re-booting", "Rebooting…"],      # the connection pill during a reboot (#1077)
    "Modbus SunSpec": ["Modbus Sunspec", "Modbus SUNSPEC"],   # Control sub-tab (#1167)
    "Modbus extensions": ["Modbus Extensions"],               # Control sub-tab (#1167)
}

#: Variants in the code on 2026-12-01. No sweep: a change that touches one fixes it and lowers
#: its count here.
BASELINE = {"WiFi": 8, "Wifi": 1, "VPP mode": 7, "SOC": 1, "Reserve SOC": 1,
            "Force charge": 12, "Force discharge": 1, "Idle": 8, "Off-Grid": 9,
            "Operating Mode": 9, "Audit Trail": 6, "Battery control": 1, "Energy flow": 3,
            "System setup": 5}


def _count(word: str) -> int:
    pat = re.compile(r"(?<![A-Za-z_-])" + re.escape(word) + r"(?![A-Za-z_-])")
    return sum(len(pat.findall(p.read_text())) for p in _ui_and_ha_files())


def test_no_new_variant_spellings():
    grew = {v: (_count(v), BASELINE.get(v, 0)) for vs in GLOSSARY.values() for v in vs
            if _count(v) > BASELINE.get(v, 0)}
    assert grew == {}, f"use the glossary spelling (CLAUDE.md): {grew}"


def test_ha_entity_names_are_title_case():
    small = {"of", "to", "in", "on", "and", "or", "for", "the", "a", "at", "by", "via", "per"}
    proper = {"aPower", "aGate"}        # FranklinWH's own names keep their spelling (#1030)
    bad = [e["name"] for e in entities.ENTITIES
           if any(w[:1].islower() and not (i and w in small) and w not in proper
                  for i, w in enumerate(e["name"].split()))]
    assert bad == []


def test_published_text_states_are_sentence_case():
    st = dict(entities.build_state({"p_fhp": -5, "run_status_desc": "Normal"}, {}))
    st.update(network_state({}, {"awsStatus": 1}, {}, None))
    st.update(network_state({}, {"awsStatus": 0}, {"wifiNetSwitch": 1}, None))
    lower = {k: v for k, v in st.items() if isinstance(v, str) and v[:1].islower()}
    assert lower == {}


def test_the_ui_recases_only_through_the_helper():
    js = [p for p in (PKG / "static/js").glob("*.js") if ".min." not in p.name]
    tpl = list((PKG / "templates").rglob("*.html"))
    one_off = sum(p.read_text().count("charAt(0).toUpperCase()") for p in js + tpl)
    css_cap = sum(len(re.findall(r"\bcapitalize\b", p.read_text())) for p in js + tpl)
    assert one_off <= 2, "use $store.app.sentence(v)"      # the helper itself + dashboard periods
    assert css_cap <= 9, "use $store.app.sentence(v), not CSS capitalize"
