"""Sentence case in log, notification and API text; one way to write a duration.

Owner, 2026-12-06/07: "SO ANNOYING THIS MIXED CASE DEBACLE" (the Bridge log), "It should
have 1h 2m 5s or 01:02:05 and not have excessive capitalisation" (a dispatch notification
that read "Battery dispatch ENDED after 5941 s"), and "the Open API docs have crazy
capitals as well". The one-spelling rule (CLAUDE.md, tests/test_consistent_labels.py)
covered labels and values; this covers the text around them. Approved as a one-time sweep.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"

#: Upper-case words that are names, not shouting: acronyms, protocol/enum names, ids.
ALLOWED = {
    "MQTT", "HA", "API", "TOU", "SOC", "UTC", "HTTP", "HTTPS", "URL", "JSON", "CSV", "DC", "IP",
    "LAN", "TLS", "PV", "EV", "V2L", "SED", "OK", "BMS", "ID", "VPP", "RSSI", "SSID", "AWS",
    "IOT", "DNS", "DHCP", "TCP", "UDP", "DER", "PCS", "MPPT", "CT", "AC", "UI", "CLI", "PWA",
    "NTP", "OTA", "EB", "GET", "POST", "PUT", "DELETE", "PATCH", "FWH", "FWHAI", "SN", "MAC",
    "OS", "HAOS", "QR", "TOTP", "LTE", "WSET", "PE", "LED", "JWT", "SSE", "PIN", "EMS", "DST",
    "ISO", "PDF", "PNG", "SVG", "YAML", "SQL", "HEMS", "NEM", "IEEE", "PEM", "URI", "REST",
    "YYYY", "RMW", "OUTUS", "HEALTHCHECK", "NORMAL", "DOWN", "OFF", "AEMO", "IANA", "FIFO",
    "GHSA", "HYBRID", "CAPABILITIES", "FEAT", "BILLING", "WHOLESALE", "CPU", "SKU", "TIMEZONES",
    "DDTHH", "WRITES", "AGATE", "SECURITY", "EOF", "UTF", "RFC", "TTL", "LWT", "EPOCH", "PID",
    "FAILED", "SUSPENDED", "UNKNOWN",  # outcome/state codes quoted as values
}
_WORD = re.compile(r"\b[A-Z]{3,}\b")
_LOG = re.compile(r'\b(?:log|logger|_log|LOG)\.(?:debug|info|warning|error|critical|exception)'
                  r'\(\s*(?:f|rf|fr)?(["\'])(.*?)(?<!\\)\1', re.S)


def _shouted(text: str) -> list[str]:
    # identifiers in backticks, %-format and {fields} are code, not prose
    text = re.sub(r"``.*?``|`[^`]*`|%\([^)]*\)[sdr]|\{[^}]*\}", "", text)
    text = re.sub(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", "", text)     # ALERT_CODES / ENV_VARS
    text = re.sub(r"\b[A-Z]+=\w+", "", text)                          # SECURITY=off
    return [w for w in _WORD.findall(text) if w not in ALLOWED]


def _log_messages():
    for f in sorted(ROOT.rglob("*.py")):
        for m in _LOG.finditer(f.read_text()):
            yield f.name, m.group(2)


def test_no_log_message_shouts():
    bad = [(f, msg[:70]) for f, msg in _log_messages() if _shouted(msg)]
    assert not bad, bad


def test_log_messages_start_with_a_capital():
    keep = ("aGate", "aPower", "aHub", "iOS", "iPhone", "iPad", "mDNS")
    bad = []
    for f, msg in _log_messages():
        body = re.sub(r"^\[(?:%s|%r|\{[^}]*\})\]\s*", "", msg)
        if body[:1].islower() and not body.startswith(keep):
            bad.append((f, msg[:60]))
    assert not bad, bad


def test_no_notification_text_shouts_and_wifi_is_spelled_one_way():
    src = (ROOT / "notify_engine.py").read_text()
    texts = re.findall(r'Event\(\s*"[a-z_0-9]+",\s*"([^"]*)",\s*((?:"[^"]*"\s*)+)', src)
    assert texts
    for title, body in texts:
        body = "".join(re.findall(r'"([^"]*)"', body))
        assert not _shouted(title + " " + body), (title, body[:80])
        assert "WiFi" not in body and "Wifi" not in body, body[:80]


def test_the_api_docs_do_not_shout():
    from franklinwh_direct_connect_bridge import app as app_module
    spec = app_module.create_app().openapi()
    bad = []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            w = _shouted((op.get("summary") or "") + " " + (op.get("description") or ""))
            if w:
                bad.append((method.upper(), path, w))
    assert not bad, bad


@pytest.mark.parametrize("secs,text", [(5941, "1h 39m 1s"), (3725, "1h 2m 5s"),
                                        (217, "3m 37s"), (45, "45s"), (0, "0s")])
def test_one_way_to_write_a_duration(secs, text):
    from franklinwh_direct_connect_bridge.durations import fmt_duration
    assert fmt_duration(secs) == text


def test_minutes_only_and_unknown():
    from franklinwh_direct_connect_bridge.durations import fmt_duration
    assert fmt_duration(3900, with_seconds=False) == "1h 5m"
    assert fmt_duration(2700, with_seconds=False) == "45m"
    assert fmt_duration(None) == "an unknown time"


def test_the_dispatch_end_uses_it():
    src = (ROOT / "vpp_monitor.py").read_text()
    assert 'took = f" after {fmt_duration(now - since)}"' in src
    assert "ENDED" not in src and "STARTED" not in src
