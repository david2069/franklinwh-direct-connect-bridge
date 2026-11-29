"""#851 (owner 2026-11-28): each dashboard row carries our own short name, so Home Assistant
doesn't show "<device name> <entity name>" on every row; the card title names the device once."""
import yaml

from franklinwh_direct_connect_bridge import ha_dashboard

FOUND = [{"domain": "sensor", "object_id": "soc", "name": "State of charge", "group": "core",
          "entity_id": "sensor.franklinwh_direct_1234abcd_state_of_charge"},
         {"domain": "sensor", "object_id": "x", "name": "Grid: import (today)", "group": "energy",
          "entity_id": "sensor.franklinwh_direct_1234abcd_grid_import_today"}]


def _rows(doc):
    if doc.get("type") == "entities":
        return doc["entities"]
    return [e for c in doc["cards"] for e in c["entities"]]


def test_grouped_rows_have_our_names():
    y = ha_dashboard.build_yaml(FOUND, layout="grouped")
    assert "name: State of charge" in y
    rows = _rows(yaml.safe_load(y))
    assert {r["name"] for r in rows} == {"State of charge", "Grid: import (today)"}   # quoted safely
    assert all("FranklinWH" not in r["name"] for r in rows)
    assert all(r["entity"].startswith("sensor.") for r in rows)


def test_single_layout_too():
    rows = _rows(yaml.safe_load(ha_dashboard.build_yaml(FOUND, layout="single")))
    assert [r["name"] for r in rows] == ["State of charge", "Grid: import (today)"]


def test_the_title_still_names_the_device_once():
    doc = yaml.safe_load(ha_dashboard.build_yaml(FOUND, layout="grouped"))
    assert all(c["title"].startswith("FranklinWH Direct Connect — ") for c in doc["cards"])
