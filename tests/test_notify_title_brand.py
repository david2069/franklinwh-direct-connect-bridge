"""Every notification title names this bridge, "FWH Direct Bridge" (owner 2026-12-01): the
Modbus Bridge's titles also started "FranklinWH", so you couldn't tell which one sent it.
Pushes (through franklinwh-ha-notify) and HA persistent notifications alike, and a
title you write yourself (a schedule's Notify, Broadcast) gets the prefix too."""
import pytest

from franklinwh_direct_connect_bridge import actionable, notify, notify_engine


@pytest.mark.parametrize("raw,want", [
    ("FranklinWH aGate", "FWH Direct Bridge · aGate"),
    ("FranklinWH battery", "FWH Direct Bridge · Battery"),
    ("FranklinWH — battery dispatch started (VPP)", "FWH Direct Bridge · Battery dispatch started (VPP)"),
    ("FranklinWH schedule: no reply", "FWH Direct Bridge · Schedule: no reply"),
    ("FranklinWH bridge", "FWH Direct Bridge"),
    ("FranklinWH", "FWH Direct Bridge"),
    ("FranklinWH Direct Connect Bridge", "FWH Direct Bridge"),
    ("Pool pump on", "FWH Direct Bridge · Pool pump on"),
    ("FWH Direct Bridge · aGate", "FWH Direct Bridge · aGate"),
    ("", "FWH Direct Bridge"),
])
def test_brand(raw, want):
    assert notify.brand(raw) == want


def test_every_push_template_renders_branded():
    t = actionable.templates()
    for e in notify_engine.EVENTS:
        title, _ = t.render(e.key, title="Pool pump on", message="m", gateway="Home")
        assert title.startswith("FWH Direct Bridge"), (e.key, title)
        assert "FranklinWH" not in title, (e.key, title)


def test_a_users_own_title_and_override_are_branded():
    t = actionable.templates()
    assert t.render("broadcast", title="Dinner", message="m")[0] == "FWH Direct Bridge · Dinner"
    t.set("soc_low", title="Low battery")
    try:
        assert t.render("soc_low", threshold=20, soc=19)[0] == "FWH Direct Bridge · Low battery"
    finally:
        t.reset("soc_low")


def test_ha_persistent_notifications_are_branded(monkeypatch):
    sent = []

    class Resp:
        pass
    monkeypatch.setattr(notify.urllib.request, "urlopen",
                        lambda req, timeout=0: sent.append(req.data) or Resp())
    n = notify.Notifier.__new__(notify.Notifier)
    monkeypatch.setattr(n, "_target", lambda: (True, "tok", "http://ha/api"), raising=False)
    n.notify("FranklinWH aGate", "m")
    n.call_service("persistent_notification", "create", {"title": "FranklinWH alert", "message": "m"})
    n.call_service("persistent_notification", "dismiss", {"notification_id": "x"})
    assert b'"title": "FWH Direct Bridge \\u00b7 aGate"' in sent[0]
    assert b'"title": "FWH Direct Bridge \\u00b7 Alert"' in sent[1]
    assert b"title" not in sent[2]
