"""#930 (owner 2026-12-02): "retailer" is the AU/NZ word; elsewhere it's "utility". And when
Home Assistant can't be reached, the price pickers say why they show bare entity ids."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP = (PKG / "static/js/app.js").read_text()
SET = (PKG / "static/js/settings_tab.js").read_text()
PRICES = (PKG / "templates/partials/prices.html").read_text()
PLANS = (PKG / "templates/partials/plans_meters.html").read_text()
COSTS = (PKG / "templates/tabs/energy_costs.html").read_text()


def _visible(html):
    """Rendered labels: no comments, and not the fee editor's "Levied by" choices, where
    Retailer and Utility / network are two different parties (AU)."""
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    return re.sub(r'<option value="retailer">Retailer</option>', "", html)


def test_the_word_follows_the_site():
    body = APP[APP.index("get retailerWord()"):APP.index("get retailerWord()") + 600]
    assert "'AU'" in body and "'NZ'" in body and "Australia/" in body and "Auckland" in body
    assert "'retailer'" in body and "'utility'" in body


def test_no_label_hard_codes_retailer():
    for name, html in (("prices", PRICES), ("plans", PLANS), ("costs", COSTS)):
        text = re.sub(r"<[^>]+>", " ", _visible(html))           # rendered text only
        assert not re.search(r"\bRetailer\b|\bretailer's name\b|\bretailer with no tariff\b|\bany retailer\b", text), name


def test_the_ha_unreachable_note():
    assert 'data-testid="ha-price-unreachable"' in PRICES and "haPriceErr" in PRICES
    body = SET[SET.index("async loadHaPriceOpts()"):SET.index("async loadHaPriceOpts()") + 1200]
    assert "d.errors" in body and "this.haPriceErr" in body
