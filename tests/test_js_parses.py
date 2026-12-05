"""Every static/js file compiles (2026-12-06).

Text tests read the JS as a string, so a syntax error passed them: an edit for #1078 put
`// #1078` before a line's trailing comma, the comma became part of the comment, app.js
no longer parsed and the whole UI was dead — caught only by a browser check. This compiles
each file in a real browser engine (`new Function(source)`), without running it.

Needs Playwright with Chrome or Chromium; skipped where it isn't installed (as the
system-view page tests are).
"""
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

JS = sorted((Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
             / "static" / "js").glob("*.js"))


@pytest.fixture(scope="module")
def page():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:  # noqa: BLE001
            try:
                b = p.chromium.launch(headless=True)
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"no browser: {e}")
        pg = b.new_page()
        yield pg
        b.close()


@pytest.mark.parametrize("path", JS, ids=lambda p: p.name)
def test_compiles(page, path):
    err = page.evaluate("src => { try { new Function(src); return null } catch (e) { return String(e) } }",
                        path.read_text())
    assert err is None, f"{path.name}: {err}"
