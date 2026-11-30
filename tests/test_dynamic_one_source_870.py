"""#870 (owner 2026-11-30): the Dynamic tariff sub-tab is the one place to choose the live
price source, AusNEM (AEMO spot, a demo) or Home Assistant entities; a plan with the
Dynamic (live) rate type is billed from it instead of its own provider. The buy and sell
prices carry the retailer's own names (Amber: General / Feed-in)."""
import pathlib
from types import SimpleNamespace

import pytest

from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import aemo_nem, app as app_module, config, db
from franklinwh_direct_connect_bridge import client as client_module
from franklinwh_direct_connect_bridge import dynamic_price, environment, scheduler
from franklinwh_direct_connect_bridge.db import MetricsStore

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
T = PKG / "templates"
PLANS = (T / "partials" / "plans_meters.html").read_text()
PRICES = (T / "partials" / "prices.html").read_text()
SET_JS = (PKG / "static" / "js" / "settings_tab.js").read_text()

HA = dict(nem_region="", tariff_price_entity="ha:i1:sensor.roseville_general_price",
          tariff_feedin_entity="ha:i1:sensor.roseville_feed_in_price")


def test_the_shared_source_is_ha_nem_or_none():
    assert scheduler.shared_dynamic_provider(SimpleNamespace(**HA)) == {
        "source": "ha", "buy_entity": HA["tariff_price_entity"],
        "feedin_entity": HA["tariff_feedin_entity"]}
    nem = SimpleNamespace(nem_region="NSW1", tariff_price_entity="", tariff_feedin_entity="")
    assert scheduler.shared_dynamic_provider(nem) == {"source": "nem", "region": "NSW1"}
    off = SimpleNamespace(nem_region="", tariff_price_entity="", tariff_feedin_entity="")
    assert scheduler.shared_dynamic_provider(off) is None
    assert scheduler.shared_dynamic_provider(None) is None


def test_a_dynamic_plan_is_billed_from_the_shared_source(monkeypatch):
    """The owner's case: the plan still says AusNEM, the Dynamic tariff tab says Amber."""
    monkeypatch.setattr(scheduler, "tariff_dynamic_provider",
                        lambda store, gw: {"source": "nem", "region": "NSW1"})
    used = []
    monkeypatch.setattr(scheduler, "resolve_dynamic_price",
                        lambda dyn, store: used.append(dyn) or (21.17, 13.47))
    snap = {}
    out = scheduler.apply_dynamic_pricing(snap, SimpleNamespace(**HA), None, "g")
    assert used[0]["source"] == "ha" and used[0]["buy_entity"] == HA["tariff_price_entity"]
    assert out == pytest.approx({"buy": 0.2117, "sell": 0.1347})


def test_without_a_shared_source_the_plans_own_still_bills(monkeypatch):
    """Nothing is lost for a plan set up before #870."""
    monkeypatch.setattr(scheduler, "tariff_dynamic_provider",
                        lambda store, gw: {"source": "ha", "buy_entity": "ha:i1:sensor.b"})
    used = []
    monkeypatch.setattr(scheduler, "resolve_dynamic_price",
                        lambda dyn, store: used.append(dyn) or (10.0, 10.0))
    off = SimpleNamespace(nem_region="", tariff_price_entity="", tariff_feedin_entity="")
    scheduler.apply_dynamic_pricing({}, off, None, "g")
    assert used[0]["buy_entity"] == "ha:i1:sensor.b"


def test_a_static_plan_ignores_the_shared_source(monkeypatch):
    monkeypatch.setattr(scheduler, "tariff_dynamic_provider", lambda store, gw: None)
    snap = {"tariff.spot_price": 6.0}
    assert scheduler.apply_dynamic_pricing(snap, SimpleNamespace(**HA), None, "g") is None
    assert snap["tariff.spot_price"] == 6.0


def _client(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    st.create_site(sid="s1", name="Home", region="AU-WA", is_default=True)
    st.create_meter(mid="m1", site_id="s1", name="Meter 1", is_default=True)
    return TestClient(app_module.create_app()), st


def test_a_dynamic_plan_validates_on_the_shared_source(tmp_path, monkeypatch):
    c, _ = _client(tmp_path, monkeypatch)
    pricing = {"kind": "dynamic", "dynamic": {}, "seasons": [],
               "default_rate": {"buy": None, "sell": None}}
    r = c.post("/api/tariffs/validate", json={"pricing": pricing}).json()
    assert not r["ok"] and "Dynamic tariff" in r["problems"][0]
    assert c.put("/api/settings", json={"tariff_price_entity": HA["tariff_price_entity"]}).status_code == 200
    assert c.post("/api/tariffs/validate", json={"pricing": pricing}).json()["ok"]


def test_your_names_for_buy_and_sell_save(tmp_path, monkeypatch):
    c, _ = _client(tmp_path, monkeypatch)
    r = c.put("/api/settings", json={"price_buy_name": " General ", "price_sell_name": "Feed-in"})
    assert r.status_code == 200, r.text
    d = c.get("/api/settings").json()["prices"]
    assert d["price_buy_name"] == "General" and d["price_sell_name"] == "Feed-in"


def test_amber_names_are_proposed_from_the_integration():
    assert dynamic_price.family_names("ha:i1:sensor.roseville_general_price") == {
        "price_buy_name": "General", "price_sell_name": "Feed-in"}
    assert dynamic_price.family_names("ha:i1:sensor.something_else") == {}
    assert "names" in SET_JS[SET_JS.index("async findRelated("):][:2500]


def test_the_plan_editor_shows_the_shared_source_instead_of_its_own_picker():
    i = PLANS.index('data-testid="tariff-dynamic-source"')
    block = PLANS[i - 300:i + 2500]
    assert "fwh-open-billing" in block and "sub: 'dynamic'" in block
    assert "tariffEdit.pricing.dynamic.buy_entity=it.id" not in PLANS     # no second picker
    assert "tariffEdit.pricing.dynamic.source='ha'" not in PLANS


def test_the_dynamic_tariff_card_offers_ausnem_demo_or_ha_and_the_names():
    sel = PRICES[PRICES.index('data-testid="price-signal-source"'):][:1200]
    assert "AusNEM (AEMO spot)" in sel and "demo" in sel
    assert "Home Assistant price entities" in sel
    assert 'data-testid="price-buy-name"' in PRICES and 'data-testid="price-sell-name"' in PRICES
    assert "scheduler only" not in PRICES                      # it bills dynamic plans too now
    assert "price_buy_name" in SET_JS and "price_sell_name" in SET_JS
