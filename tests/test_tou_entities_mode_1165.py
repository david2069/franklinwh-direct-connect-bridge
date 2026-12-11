"""#1165 (owner, 2026-12-10): "Is it possible not show TOU HA entities if we are not in TOU
mode ?" Agreed: Unavailable, not removed (removing breaks dashboard cards and automations).

TOU Schedule and the five TOU Dispatch entities are unavailable while the aGate's active
mode (1726 mode list, scheduling type 1) is not Time-of-Use. The TOU Tariff entities and
Tariff Type stay: the utility's rates apply in any mode. Unknown (a drop-out, an older
retained payload) keeps them available."""
import datetime as dt
from pathlib import Path

import jinja2
import pytest

from franklinwh_direct_connect_bridge import client, cloud_tou, poller
from franklinwh_direct_connect_bridge.publish import entities, identity

NODE = "testagate0005"
TOU_ONLY = {"tou_schedule", "tou_dispatch_now", "tou_dispatch_next", "tou_dispatch_remaining",
            "tou_dispatch_next_start", "tou_dispatch_next_end"}
KEPT = {"tou_tariff_now", "tou_tariff_next", "tariff_type"}


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _cfgs():
    dev = entities.device_info(NODE, "TESTAGATE0005", "V1")
    return {t.rsplit("/", 2)[-2]: c for t, c in entities.discovery_configs(
        NODE, dev, "fwh_dc", "homeassistant", list(entities.GROUPS))[0]}


def _available(cfg, payload: dict) -> bool:
    """Render the state-topic availability templates as HA does (value_json)."""
    env = jinja2.Environment()
    for a in cfg.get("availability", []):
        if "value_template" in a:
            if env.from_string(a["value_template"]).render(value_json=payload) != "online":
                return False
    return True


def _summary(current_workmode: int | None):
    ml = {"current_id": None, "list": [
        {"id": 1, "name": "Time-of-Use", "scheduling_type": 1, "reserved_soc": 20},
        {"id": 2, "name": "Self-Consumption", "scheduling_type": 2, "reserved_soc": 20},
        {"id": 3, "name": "Emergency Backup", "scheduling_type": 3, "reserved_soc": 100}]}
    ml["current_id"] = {1: 1, 2: 2, 3: 3}.get(current_workmode)
    return {"ok": True, "mode": {"current_id": ml["current_id"],
                                 "modes": client.modes_from_list(ml)}}


FULL = {"schedule": "Plan", "dispatch_now": "Self", "dispatch_next": "Charge",
        "dispatch_remaining_min": 12, "dispatch_next_start": "2026-12-11T10:00:00+11:00",
        "dispatch_next_end": "2026-12-11T11:00:00+11:00", "tariff_now": "Peak",
        "tariff_next": "Off-peak"}


def test_the_mode_comes_from_the_mode_list():
    assert entities.tou_mode_active(_summary(1)) is True
    assert entities.tou_mode_active(_summary(2)) is False
    assert entities.tou_mode_active(_summary(3)) is False
    assert entities.tou_mode_active(_summary(None)) is None     # none marked active
    assert entities.tou_mode_active({"ok": False}) is None      # a failed poll
    assert entities.tou_mode_active(None) is None


@pytest.mark.parametrize("key", sorted(TOU_ONLY))
def test_schedule_and_dispatch_are_unavailable_outside_time_of_use(key):
    cfg = _cfgs()[key]
    assert _available(cfg, {**FULL, "tou_active": True})
    assert not _available(cfg, {**FULL, "tou_active": False})
    assert _available(cfg, {**FULL, "tou_active": None})        # unknown: keep
    assert _available(cfg, FULL)                                # older retained payload


@pytest.mark.parametrize("key", sorted(KEPT))
def test_the_tariff_entities_stay_in_any_mode(key):
    cfg = _cfgs().get(key)
    if cfg is None:
        pytest.skip(f"{key} not in this discovery set")
    assert _available(cfg, {**FULL, "tou_active": False, "tariff_type": "TOU",
                            "import_price": 0.3})


def test_a_missing_value_still_makes_it_unavailable_in_time_of_use():
    cfg = _cfgs()["tou_dispatch_remaining"]
    assert not _available(cfg, {**FULL, "tou_active": True, "dispatch_remaining_min": None})


def test_the_payload_carries_the_flag():
    copy = {"schedule": {"name": "Plan", "list": []}, "checked_ts": 0}
    now = dt.datetime(2026, 12, 11, 9, 0, tzinfo=dt.timezone.utc)
    assert cloud_tou.ha_payload(copy, now, False)["tou_active"] is False
    assert cloud_tou.ha_payload(copy, now, True)["tou_active"] is True
    assert cloud_tou.ha_payload(copy, now)["tou_active"] is None


def test_the_poller_publishes_at_once_when_the_mode_changes():
    src = Path(poller.__file__).read_text()
    assert "tou_on = entities.tou_mode_active(gw.last_summary)" in src
    assert "or (tou_on is not None and tou_on != tou_was))" in src
    assert "site_time.now_known(gw.active_host or gw.configured_host),\n" \
           "                                tou_on)" in src
