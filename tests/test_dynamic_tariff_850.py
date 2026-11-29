"""#850 (owner 2026-11-28): Prices are their own Billing & Utilities sub-tab, "Dynamic
tariff"; Settings → Location & Prices links to it instead of repeating the card (approved);
every price picker shows the HA friendly name, exposed or not, with the entity id under it."""
import pathlib

from franklinwh_direct_connect_bridge import dynamic_price

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
T = PKG / "templates"
EC_HTML = (T / "tabs" / "energy_costs.html").read_text()
EC_JS = (PKG / "static" / "js" / "energy_costs_tab.js").read_text()
SET_HTML = (T / "tabs" / "settings.html").read_text()
SET_JS = (PKG / "static" / "js" / "settings_tab.js").read_text()
PRICES = (T / "partials" / "prices.html").read_text()


def test_dynamic_tariff_is_a_billing_sub_tab_holding_the_prices_card():
    assert "{ key: 'dynamic', label: 'Dynamic tariff' }" in EC_JS
    i = EC_HTML.index('data-testid="billing-dynamic"')
    assert "billingSub === 'dynamic'" in EC_HTML[i - 200:i]
    assert '{% include "partials/prices.html" %}' in EC_HTML[i:i + 400]
    plans = EC_HTML[EC_HTML.index('data-testid="billing-plans"'):i]
    assert "prices.html" not in plans                         # not below Plans & meters any more
    assert EC_HTML.count('x-data="settingsTab({ embedded: true })"') == 1   # one instance, one poll


def test_settings_links_to_it_instead_of_repeating_it():
    assert "prices.html" not in SET_HTML
    i = SET_HTML.index('data-testid="prices-moved"')
    link = SET_HTML[i:i + 800]
    assert "fwh-open-billing" in link and "sub: 'dynamic'" in link and "Dynamic tariff" in link


def test_a_picker_set_to_an_unexposed_entity_shows_its_friendly_name():
    assert "async resolveHaPriceNames(" in SET_JS
    label = SET_JS[SET_JS.index("    haPriceLabel(id) {"):]
    assert "this.haPriceNames[id]" in label[:400]
    assert "haPriceEid(form." in PRICES                       # the id, small, under the name


def test_found_in_the_same_integration_has_names():
    states = [{"entity_id": "sensor.roseville_general_forecast", "state": "0.2",
               "attributes": {"friendly_name": "Roseville General Forecast"}},
              {"entity_id": "sensor.no_name", "state": "1", "attributes": {}}]
    names = dynamic_price.friendly_names(states, "i1")
    assert names == {"ha:i1:sensor.roseville_general_forecast": "Roseville General Forecast"}
    assert 'x-text="r.name || r.label"' in PRICES or "r.name" in PRICES
