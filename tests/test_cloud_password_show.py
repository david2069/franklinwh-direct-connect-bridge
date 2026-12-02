"""Owner 2026-12-02: the setup wizard's FranklinWH password box had no Show button, so a
typo couldn't be seen, and as a type=password field Safari could autofill or generate a
password into it. Each wrong one counts toward FranklinWH's account lockout. Every
FranklinWH cloud password box is a masked text input with Show/Hide, as in Settings."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


def _inputs(path, model):
    html = (PKG / path).read_text()
    return [m.group(0) for m in re.finditer(r"<input[^>]*>", html, re.S) if model in m.group(0)]


def test_every_cloud_password_box_can_be_shown():
    for path, model, flag in (("templates/tabs/settings.html", 'x-model="form.fwh_cloud_password"', "cloudShowPw"),
                              ("templates/partials/setup_wizard.html", 'x-model="cloud.password"', "cloud.show")):
        boxes = _inputs(path, model)
        assert boxes, path
        for box in boxes:
            assert 'type="password"' not in box, path
            assert "text-security:disc" in box and flag in box, path
        html = (PKG / path).read_text()
        assert f"{flag} = !{flag}" in html, path
