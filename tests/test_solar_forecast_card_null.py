"""The Solar Forecast card (Dashboard and Solar tab) threw "Cannot read properties of null
(reading 'peak_kw')" while there was no forecast for today or tomorrow: x-show hides the
Peak line, but Alpine still evaluates its x-text. Every read of today / tomorrow is guarded."""
import re
from pathlib import Path

CARD = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
        / "templates" / "partials" / "solar_forecast_card.html").read_text()


def test_every_read_of_today_and_tomorrow_is_guarded():
    for day in ("today", "tomorrow"):
        for expr in re.findall(r'x-text="([^"]*\b' + day + r'\.[^"]*)"', CARD):
            assert expr.lstrip().startswith((f"{day} ?", f"{day} &&")), expr
