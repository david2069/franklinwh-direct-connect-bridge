#!/usr/bin/env python3
"""Take the user-guide screenshots from a running bridge, with personal data masked (#980).

One Playwright run over a shot list (``docs/images/_shots.json``). For each shot it signs
in, dismisses the disclaimer, critical-alert and setup dialogs, opens the tab (and Settings
sub-tab), scrolls or clips to an element, and saves a PNG at 1280 and/or 390 px.

Masking happens in the data, before the page renders: every ``/api/**`` JSON response and
the page HTML are rewritten. Serials and gateway ids get a stable fake of the same shape;
latitude, longitude, address and postcode, IPv4 addresses (except 127.x), email addresses,
Tailscale hostnames (``*.ts.net``), MAC addresses and Wi-Fi SSIDs are replaced. The
utility / retailer name is left alone. Requests the page sends back carry the fakes, so
they are mapped back to the real values before they reach the bridge.

After the page renders, its text (``document.body.innerText``, input values, title and
URL) is checked against the same patterns plus the real values in the secrets file. A shot
that still shows any of them is not saved and the run fails.

The secrets file (``--pii-file``) lives outside the repo, one real value per line. It is
never printed. ``--collect-pii`` fills it from the bridge's own API (gateways, settings,
sites, certificate) without opening anything that reads the aGate's network or the cloud.

``--target real`` (the default) is for a bridge polling a real aGate: only shots marked
``"bridge": "real"`` run, every non-GET ``/api`` request except sign-in is aborted, and
GETs that read the aGate's network, Wi-Fi or the cloud are aborted too. ``--target mock``
runs the ``"bridge": "mock"`` shots (writes, dialog results, Network) against a mock-only
bridge with nothing blocked.

Run with a Python that has Playwright and Chrome::

    python tools/docs_capture.py --base https://127.0.0.1:8443 --user admin \
        --pii-file ~/docs_pii.txt [--target real|mock] [--only dashboard,settings-general]

The password comes from ``DOCS_CAPTURE_PASSWORD`` (or ``--password``). See
docs/dev/docs-capture.md.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parent.parent
DEFAULT_SHOTS = REPO / "docs" / "images" / "_shots.json"
VIEWPORT_HEIGHT = {1280: 900, 390: 844}

# ── Patterns ────────────────────────────────────────────────────────────────
HEX12 = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{12}(?![0-9A-Za-z])")
SERIAL = re.compile(r"(?<![0-9A-Za-z])\d{8}[A-Z]\d{2}[A-Z]\d{8}(?![0-9A-Za-z])")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
TSNET = re.compile(r"\b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.ts\.net\b", re.I)
MAC = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])")

FAKE_EMAIL = "user@example.com"
FAKE_TSNET = "bridge.example.ts.net"
FAKE_SSID = "Home-WiFi"
FAKE_ADDRESS = "1 Example Street"
FAKE_POSTCODE = "9999"
# Fake coordinates: the first pair more than 1 degree from every number in the secrets file,
# so a fake can never round to the real location.
FAKE_COORDS = ((-31.95, 115.86), (-35.28, 149.13), (51.48, -0.0), (40.71, -74.01))
FAKE_MAC_PREFIX = "00:00:5e:00:53"

LAT_KEYS = {"latitude", "laitude", "lat", "pv_latitude"}  # 'laitude': FranklinWH's spelling
LON_KEYS = {"longitude", "lon", "lng", "pv_longitude"}
POSTCODE_KEYS = {"postcode", "post_code", "postal_code", "zip", "zip_code", "zipcode"}
ADDRESS_KEYS = {"address", "street", "street_address", "address_line", "suburb"}


def is_serial_key(key: str) -> bool:
    """sn, devSN, apower_sn, serial, serial_number … (aGate and aPower serials)."""
    k = key.lower()
    return "serial" in k or k == "sn" or (k.endswith("sn") and len(k) <= 12 and not k.endswith("ssn"))

# Allowed through on --target real: sign-in only.
REAL_ALLOWED_WRITES = ("/api/auth/login",)
# GETs that reach past the bridge's normal read-only poll: the aGate's network interfaces
# and Wi-Fi, the FranklinWH cloud, LAN scans, the Modbus test and the support bundle.
REAL_BLOCKED_GETS = ("/api/network", "/api/cloud/", "/api/troubleshoot", "/api/gateways/scan",
                     "/api/modbus/test", "/api/support-info")


def _redact(value: str) -> str:
    return f"{value[:2]}…({len(value)} chars)"


# ── Masker ──────────────────────────────────────────────────────────────────
class Masker:
    """Real → fake mapping, stable for a given secrets file (HMAC keyed on its contents)."""

    def __init__(self, secrets: list[str]):
        self.secrets = [s for s in secrets if s]
        self._key = hashlib.sha256("\n".join(sorted(self.secrets)).encode()).digest()
        self.fake_of: dict[str, str] = {}
        self.real_of: dict[str, str] = {}
        self.replaced: dict[str, int] = {}
        # Known literal values, longest first so a serial isn't half-replaced by a shorter one.
        self._literals = sorted({s for s in self.secrets if len(s) >= 4}, key=len, reverse=True)
        nums = [float(s) for s in self.secrets if re.fullmatch(r"-?\d+\.\d+", s)]
        self.fake_lat, self.fake_lon = next(
            (la, lo) for la, lo in FAKE_COORDS if all(abs(n - la) > 1 and abs(n - lo) > 1 for n in nums))

    def _h(self, value: str) -> int:
        return int.from_bytes(hmac.new(self._key, value.encode(), "sha256").digest()[:8], "big")

    def _remember(self, real: str, fake: str, kind: str) -> str:
        self.fake_of[real] = fake
        self.real_of[fake] = real
        self.replaced[kind] = self.replaced.get(kind, 0) + 1
        return fake

    def fake_hex12(self, real: str) -> str:
        if real in self.fake_of:
            return self.fake_of[real]
        return self._remember(real, f"{self._h(real):012x}"[-12:], "gateway id")

    def fake_serial(self, real: str) -> str:
        """Same shape: digits and hex letters replaced, other letters kept."""
        if real in self.fake_of:
            return self.fake_of[real]
        pool = f"{self._h(real):020d}" * (len(real) // 20 + 1)
        fake = "".join(d if c.isdigit() else c for c, d in zip(real, pool))
        return self._remember(real, fake, "serial")

    def fake_ip(self, real: str) -> str:
        if real in self.fake_of:
            return self.fake_of[real]
        return self._remember(real, f"192.0.2.{self._h(real) % 254 + 1}", "IP address")

    def fake_mac(self, real: str) -> str:
        if real in self.fake_of:
            return self.fake_of[real]
        return self._remember(real, f"{FAKE_MAC_PREFIX}:{self._h(real) % 256:02x}", "MAC address")

    @staticmethod
    def ip_is_allowed(text: str) -> bool:
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            return True  # not an address (e.g. a version string out of range)
        return ip.is_loopback or ip.is_unspecified or ip in ipaddress.ip_network("192.0.2.0/24")

    def mask_text(self, s: str) -> str:
        for real in self._literals:
            if real in s:
                s = s.replace(real, self._literal_fake(real))
        s = SERIAL.sub(lambda m: m.group(0) if m.group(0) in self.real_of else self.fake_serial(m.group(0)), s)
        s = EMAIL.sub(lambda m: m.group(0) if m.group(0).lower().endswith("@example.com")
                      else self._count(FAKE_EMAIL, "email"), s)
        s = TSNET.sub(lambda m: m.group(0) if m.group(0).lower() == FAKE_TSNET
                      else self._count(FAKE_TSNET, "Tailscale host"), s)
        s = IPV4.sub(lambda m: m.group(0) if self.ip_is_allowed(m.group(0)) else self.fake_ip(m.group(0)), s)
        s = MAC.sub(lambda m: m.group(0) if m.group(0).lower().startswith(FAKE_MAC_PREFIX)
                    else self.fake_mac(m.group(0)), s)
        return s

    def _count(self, fake: str, kind: str) -> str:
        self.replaced[kind] = self.replaced.get(kind, 0) + 1
        return fake

    def _literal_fake(self, real: str) -> str:
        if HEX12.fullmatch(real):
            return self.fake_hex12(real)
        if SERIAL.fullmatch(real):
            return self.fake_serial(real)
        if IPV4.fullmatch(real):
            return self.fake_ip(real)
        if EMAIL.fullmatch(real):
            return self._count(FAKE_EMAIL, "email")
        if TSNET.fullmatch(real):
            return self._count(FAKE_TSNET, "Tailscale host")
        if MAC.fullmatch(real):
            return self.fake_mac(real)
        return self._count("masked", "other known value")

    def mask_json(self, obj, key: str = ""):
        k = key.lower()
        if isinstance(obj, dict):
            return {self.mask_text(kk) if isinstance(kk, str) else kk: self.mask_json(v, kk)
                    for kk, v in obj.items()}
        if isinstance(obj, list):
            return [self.mask_json(v, key) for v in obj]
        if obj is None or isinstance(obj, bool):
            return obj
        if k in LAT_KEYS or k in LON_KEYS:
            if isinstance(obj, (int, float)) or (isinstance(obj, str) and obj.strip()):
                self.replaced["lat/long"] = self.replaced.get("lat/long", 0) + 1
                val = self.fake_lat if k in LAT_KEYS else self.fake_lon
                return str(val) if isinstance(obj, str) else val
        if is_serial_key(k) and (isinstance(obj, int) or (isinstance(obj, str) and len(obj) >= 4)):
            fake = self.fake_serial(str(obj))
            if isinstance(obj, str):
                self._literals = sorted(set(self._literals) | {obj}, key=len, reverse=True)
            return int(fake) if isinstance(obj, int) else fake
        if isinstance(obj, str) and obj:
            if k in POSTCODE_KEYS:
                return self._count(FAKE_POSTCODE, "postcode")
            if (k in ADDRESS_KEYS or k.endswith("_address")) and not (
                    IPV4.search(obj) or MAC.search(obj) or EMAIL.search(obj) or obj in ("127.0.0.1", "localhost")):
                return self._count(FAKE_ADDRESS, "address")
            if "ssid" in k:
                return self._count(FAKE_SSID, "SSID")
            if HEX12.fullmatch(obj) and ("id" in k or "gateway" in k or "serial" in k or k == ""):
                return self.fake_hex12(obj)
            return self.mask_text(obj)
        if isinstance(obj, (int, float)) and k in POSTCODE_KEYS:
            return self._count(FAKE_POSTCODE, "postcode")
        return obj

    def unmask(self, s: str) -> str:
        """Fakes the page sends back (ids in URLs and bodies) → the real values."""
        for fake, real in self.real_of.items():
            if fake in s:
                s = s.replace(fake, real)
        return s

    # ── PII refusal ─────────────────────────────────────────────────────────
    def leaks(self, text: str) -> list[str]:
        found: list[str] = []
        low = text.lower()
        for real in self.secrets:
            variants = {real}
            try:
                f = float(real)
                if "." in real:
                    variants |= {f"{f:.2f}", f"{f:.3f}", f"{f:.4f}"}
            except ValueError:
                pass
            for v in variants:
                if len(v) >= 4 and v.lower() in low:
                    found.append(f"known value {_redact(v)}")
            # The UI shows only the tail of a serial (dashboard: last 6, battery: last 4).
            if len(real) >= 10 and re.fullmatch(r"[0-9A-Za-z]+", real):
                for n in (6, 4):
                    if re.search(rf"(?<![0-9A-Za-z]){re.escape(real[-n:])}(?![0-9A-Za-z])", text):
                        found.append(f"serial tail {_redact(real[-n:])}")
        for m in SERIAL.finditer(text):
            if m.group(0) not in self.real_of:
                found.append(f"serial {_redact(m.group(0))}")
        for m in HEX12.finditer(text):
            if m.group(0) not in self.real_of:
                found.append(f"12-hex id {_redact(m.group(0))}")
        for m in IPV4.finditer(text):
            if not self.ip_is_allowed(m.group(0)):
                found.append(f"IP {_redact(m.group(0))}")
        for m in EMAIL.finditer(text):
            if not m.group(0).lower().endswith("@example.com"):
                found.append(f"email {_redact(m.group(0))}")
        for m in TSNET.finditer(text):
            if m.group(0).lower() != FAKE_TSNET:
                found.append(f"Tailscale host {_redact(m.group(0))}")
        for m in MAC.finditer(text):
            if not m.group(0).lower().startswith(FAKE_MAC_PREFIX):
                found.append(f"MAC {_redact(m.group(0))}")
        return sorted(set(found))


# ── Secrets file ────────────────────────────────────────────────────────────
def _check_outside_repo(path: Path) -> None:
    try:
        path.resolve().relative_to(REPO)
    except ValueError:
        return
    raise SystemExit(f"--pii-file must be outside the repo ({REPO}); it holds real values")


def read_secrets(path: Path) -> list[str]:
    _check_outside_repo(path)
    if not path.exists():
        raise SystemExit(f"no secrets file at {path}; create it or run --collect-pii first")
    return [ln.strip() for ln in path.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def _harvest(obj, key: str, out: set[str]) -> None:
    k = key.lower()
    if isinstance(obj, dict):
        for kk, v in obj.items():
            if isinstance(kk, str) and (HEX12.fullmatch(kk) or SERIAL.fullmatch(kk)):
                out.add(kk)
            _harvest(v, kk, out)
    elif isinstance(obj, list):
        for v in obj:
            _harvest(v, key, out)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if is_serial_key(k) and isinstance(obj, int):
            out.add(str(obj))
        elif k in LAT_KEYS or k in LON_KEYS:
            out.add(str(obj))
        elif k in POSTCODE_KEYS:
            out.add(str(obj))
    elif isinstance(obj, str) and obj:
        if k in LAT_KEYS | LON_KEYS | POSTCODE_KEYS | ADDRESS_KEYS or "ssid" in k or (
                is_serial_key(k) and len(obj) >= 4):
            out.add(obj)
        if HEX12.fullmatch(obj) and ("id" in k or "gateway" in k or "serial" in k):
            out.add(obj)
        for rx in (SERIAL, EMAIL, TSNET, MAC):
            out.update(m.group(0) for m in rx.finditer(obj))
        out.update(m.group(0) for m in IPV4.finditer(obj) if not Masker.ip_is_allowed(m.group(0)))


COLLECT_ENDPOINTS = ("/api/gateways", "/api/settings", "/api/sites", "/api/site/status",
                     "/api/security/certificate", "/api/version")


def collect_pii(page, base: str, path: Path) -> None:
    _check_outside_repo(path)
    found: set[str] = set()
    endpoints = list(COLLECT_ENDPOINTS)
    r = page.request.get(base + "/api/gateways")
    if r.ok:
        endpoints += [f"/api/status?gateway={g['id']}" for g in r.json() if g.get("id")]
    r = page.request.get(base + "/api/sites")
    if r.ok:
        endpoints += [f"/api/sites/{s['id']}/location" for s in r.json().get("sites", []) if s.get("id")]
    for ep in endpoints:
        r = page.request.get(base + ep)
        if r.ok:
            try:
                _harvest(r.json(), "", found)
            except ValueError:
                _harvest(r.text(), "", found)  # e.g. the certificate PEM: names and IPs in it
    old = set(read_secrets(path)) if path.exists() else set()
    found -= {FAKE_EMAIL, FAKE_TSNET}
    new = found - old
    path.write_text("\n".join(sorted(old | found)) + "\n")
    os.chmod(path, 0o600)
    print(f"secrets file: {len(old)} values kept, {len(new)} added (values not shown)")


# ── Browser ─────────────────────────────────────────────────────────────────
def install_routes(page, base: str, masker: Masker, target: str, log: list[str]) -> None:
    origin = urlsplit(base).netloc

    def handler(route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc != origin:
            return route.continue_()
        real_url = masker.unmask(req.url)
        path = urlsplit(real_url).path
        is_api = path.startswith("/api/")
        if target == "real" and is_api:
            if req.method != "GET" and path not in REAL_ALLOWED_WRITES:
                log.append(f"aborted {req.method} {path}")
                return route.abort()
            if req.method == "GET" and path.startswith(REAL_BLOCKED_GETS):
                log.append(f"aborted GET {path}")
                return route.abort()
        body = req.post_data
        kwargs = {"url": real_url}
        if body is not None:
            kwargs["post_data"] = masker.unmask(body)
        if not is_api and req.resource_type != "document":
            return route.continue_(**kwargs)
        try:
            resp = route.fetch(**kwargs)
        except Exception as e:  # noqa: BLE001 - a failed fetch just fails that request
            log.append(f"fetch failed {path}: {type(e).__name__}")
            return route.abort()
        ctype = resp.headers.get("content-type", "")
        if "json" in ctype:
            try:
                data = masker.mask_json(resp.json())
            except ValueError:
                return route.fulfill(response=resp)
            return route.fulfill(response=resp, body=json.dumps(data),
                                 headers={**resp.headers, "content-type": "application/json"})
        if "text/html" in ctype or "text/plain" in ctype:
            return route.fulfill(response=resp, body=masker.mask_text(resp.text()))
        return route.fulfill(response=resp)

    def safe(route):
        try:
            handler(route)
        except Exception as e:  # noqa: BLE001 - e.g. the context closed mid-request
            if "disposed" not in str(e) and "closed" not in str(e):
                log.append(f"route error {urlsplit(route.request.url).path}: {type(e).__name__}")

    page.route("**/*", safe)


def sign_in(page, base: str, user: str, password: str) -> None:
    page.goto(base + "/signin")
    page.fill("#u", user)
    page.fill("#p", password)
    page.click("#b")
    page.wait_for_function(
        "window.Alpine && Alpine.store('app') && Alpine.store('app').gateways.length", timeout=30000)
    time.sleep(2)


def dismiss_dialogs(page) -> None:
    agree = page.get_by_text("I have read and agree")
    if agree.count() and agree.first.is_visible():
        agree.first.click()
        page.get_by_role("button", name="Continue").first.click()
        time.sleep(1)
    for _ in range(5):
        cb = page.get_by_label("I understand")
        if not (cb.count() and cb.first.is_visible()):
            break
        for i in range(cb.count()):
            if cb.nth(i).is_visible():
                cb.nth(i).check()
        page.get_by_role("button", name="OK").first.click()
        time.sleep(1)
    not_now = page.get_by_role("button", name="Not now")
    if not_now.count() and not_now.first.is_visible():
        not_now.first.click()
        time.sleep(1)


def open_view(page, shot: dict) -> None:
    page.evaluate("t => Alpine.store('app').setActiveTab(t)", shot["tab"])
    time.sleep(1)
    if shot.get("sub"):
        detail = {"sub": shot["sub"]}
        if shot.get("int_tab"):
            detail["tab"] = shot["int_tab"]
        if shot.get("card"):
            detail["card"] = shot["card"]
        page.evaluate("d => window.dispatchEvent(new CustomEvent('fwh-open-settings', {detail: d}))", detail)
    if shot.get("wait_for"):
        page.wait_for_selector(shot["wait_for"], state="visible", timeout=30000)
    time.sleep(float(shot.get("wait", 3)))
    if shot.get("scroll"):
        page.locator(shot["scroll"]).first.scroll_into_view_if_needed()
        time.sleep(1)


def page_text(page) -> str:
    return page.evaluate("""() => [document.title, location.href, document.body.innerText,
        ...Array.from(document.querySelectorAll('input, textarea, select'))
              .map(e => e.value || '')].join('\\n')""")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="bridge URL, e.g. https://127.0.0.1:8443")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default=os.environ.get("DOCS_CAPTURE_PASSWORD"))
    ap.add_argument("--pii-file", required=True, type=Path, help="real values to mask/refuse, outside the repo")
    ap.add_argument("--shots", type=Path, default=DEFAULT_SHOTS)
    ap.add_argument("--only", default="", help="comma-separated shot names")
    ap.add_argument("--target", choices=("real", "mock"), default="real")
    ap.add_argument("--out-dir", type=Path, help="write PNGs here instead of the paths in the shot list")
    ap.add_argument("--collect-pii", action="store_true", help="add values from the bridge API to --pii-file and exit")
    args = ap.parse_args(argv)
    if not args.password:
        ap.error("set DOCS_CAPTURE_PASSWORD or pass --password")
    base = args.base.rstrip("/")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        if args.collect_pii:
            ctx = browser.new_context(ignore_https_errors=True)
            page = ctx.new_page()
            sign_in(page, base, args.user, args.password)
            collect_pii(page, base, args.pii_file)
            browser.close()
            return 0

        shots = json.loads(args.shots.read_text())["shots"]
        only = {s for s in args.only.split(",") if s}
        shots = [s for s in shots if (not only or s["name"] in only) and s.get("bridge", "real") == args.target]
        if not shots:
            print("no shots match")
            return 1
        masker = Masker(read_secrets(args.pii_file))
        summary, failed = [], 0
        for shot in shots:
            for width in shot.get("viewports", [1280]):
                out = Path(shot["path"].replace("{w}", str(width)))
                if args.out_dir:
                    out = args.out_dir / out.name
                elif not out.is_absolute():
                    out = REPO / out
                log: list[str] = []
                ctx = browser.new_context(viewport={"width": width, "height": VIEWPORT_HEIGHT.get(width, 900)},
                                          ignore_https_errors=True)
                page = ctx.new_page()
                install_routes(page, base, masker, args.target, log)
                label = f"{shot['name']}@{width}"
                try:
                    sign_in(page, base, args.user, args.password)
                    dismiss_dialogs(page)
                    open_view(page, shot)
                    leaks = masker.leaks(page_text(page))
                    if leaks:
                        failed += 1
                        summary.append((label, "-", "REFUSED: " + "; ".join(leaks)))
                        continue
                    if shot.get("clip"):
                        png = page.locator(shot["clip"]).first.screenshot()
                    else:
                        png = page.screenshot(full_page=bool(shot.get("full_page")))
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(png)
                    summary.append((label, f"{len(png) // 1024} KB", f"clean -> {out}"))
                except Exception as e:  # noqa: BLE001 - one bad shot shouldn't hide the rest
                    failed += 1
                    summary.append((label, "-", f"ERROR {type(e).__name__}: {str(e).splitlines()[0][:120]}"))
                finally:
                    for line in log:
                        print(f"  [{label}] {line}")
                    ctx.close()
        browser.close()

    print("\nshot                              size     PII check")
    for label, size, status in summary:
        print(f"{label:<33} {size:<8} {status}")
    print("masked:", ", ".join(f"{k} x{v}" for k, v in sorted(masker.replaced.items())) or "nothing")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
