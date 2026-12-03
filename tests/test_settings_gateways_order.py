"""Owner 2026-12-02: Settings → Gateways opens on the Gateways card, above System Setup."""
import pathlib

HTML = (pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
        / "templates" / "tabs" / "settings.html").read_text()


def test_the_gateways_card_comes_first():
    first = HTML.index("x-show=\"sub==='gateways'\"")
    assert HTML.index("<!-- ══ Gateways ══ -->") < HTML.index("<!-- ══ System Setup ══ -->")
    assert HTML.index("<!-- ══ Gateways ══ -->") - first < 80
