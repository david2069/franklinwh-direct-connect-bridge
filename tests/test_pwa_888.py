"""#888: the bridge installs as a PWA on pip, container and standalone installs, and never
on the Home Assistant add-on (owner 2026-12-01): there HA and its Companion app are the
phone app, and a service worker would sit on HA's own origin under the ingress token."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, environment

PKG = Path(app_module.__file__).parent
INGRESS = {"X-Ingress-Path": "/api/hassio_ingress/abc123"}


@pytest.fixture
def standalone(monkeypatch):
    monkeypatch.setattr(environment, "IS_HA_ADDON", False)
    return TestClient(app_module.create_app())


@pytest.fixture
def addon(monkeypatch):
    monkeypatch.setattr(environment, "IS_HA_ADDON", True)
    return TestClient(app_module.create_app())


def test_standalone_page_links_the_manifest_and_registers_the_worker(standalone):
    html = standalone.get("/").text
    assert '<link rel="manifest" href="manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon"' in html
    assert "serviceWorker.register('sw.js')" in html


def test_the_manifest_is_installable(standalone):
    r = standalone.get("/manifest.webmanifest")
    assert r.status_code == 200 and "manifest+json" in r.headers["content-type"]
    m = r.json()
    assert m["display"] == "standalone" and m["start_url"] == "./" and m["scope"] == "./"
    sizes = {i["sizes"]: i for i in m["icons"]}
    assert {"192x192", "512x512"} <= set(sizes)
    assert any(i.get("purpose") == "maskable" for i in m["icons"])
    for i in m["icons"]:
        assert (PKG / i["src"]).is_file(), i["src"]


def test_the_worker_never_touches_the_api(standalone):
    r = standalone.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["cache-control"].startswith("no-cache")
    js = r.text
    assert "api/" in js and "caches.put" not in js     # API calls always go to the network
    assert "static/offline.html" in js


def test_manifest_and_worker_need_no_sign_in():
    from franklinwh_direct_connect_bridge import security
    assert {"/manifest.webmanifest", "/sw.js"} <= set(security.OPEN_PATHS)


def test_addon_has_no_pwa_on_any_port(addon):
    html = addon.get("/").text
    assert 'rel="manifest"' not in html and "serviceWorker" not in html
    # 404 also makes a browser drop a worker registered there before.
    assert addon.get("/sw.js").status_code == 404
    assert addon.get("/manifest.webmanifest").status_code == 404


def test_ingress_has_no_pwa_even_off_the_addon(standalone):
    html = standalone.get("/", headers=INGRESS).text
    assert 'rel="manifest"' not in html and "serviceWorker" not in html
    assert standalone.get("/sw.js", headers=INGRESS).status_code == 404


def test_signin_page_is_installable_too(standalone):
    html = standalone.get("/signin").text
    assert '<link rel="manifest" href="/manifest.webmanifest"' in html
