"""#1129 (owner 2026-12-07, hotfix): one Send to for a Home Assistant notify row.

"Selecting Actionable removes device selection", "what if there are 10 or 40?", "should
just be a single filter multi-select drop-down list with a button for All". The row's top
line has one multi-select (search, All, None, a scrolling list) for plain and actionable
notifications; a plain notification can go to several phones; one saved phone still works.
"""
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import scheduler, state
from franklinwh_direct_connect_bridge.db import MetricsStore

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (ROOT / "templates" / "tabs" / "scheduler.html").read_text()
JS = (ROOT / "static" / "js" / "scheduler_tab.js").read_text()


@pytest.fixture
def st(tmp_path, monkeypatch):
    from franklinwh_direct_connect_bridge import db
    s = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda _s: s)
    s.create_ha_instance(ha_id="ha1", name="Home", base_url="http://ha.test", token="t")
    s.create_notify_device(dev_id="d1", alias="Phone", instance_id="ha1",
                           service="notify.mobile_app_phone")
    s.create_notify_device(dev_id="d2", alias="iPad", instance_id="ha1",
                           service="notify.mobile_app_ipad")
    s.create_notify_device(dev_id="d3", alias="Old", instance_id="ha1",
                           service="notify.mobile_app_old")
    s.update_notify_device("d3", enabled=False)
    gw = state.GatewayState(id="gw-s", label="Shed", configured_host="h1", active_host="h1")
    monkeypatch.setitem(state._gateways, "gw-s", gw)
    yield s


def _run(st, action):
    return scheduler.run_action({"kind": "notify", "title": "T", "message": "M", **action},
                                settings=None, client=None, store=st, snapshot={},
                                gateway_id="gw-s")


def test_a_plain_notify_goes_to_every_chosen_phone(st, fake_notifier):
    sends = fake_notifier(st)
    _run(st, {"device_ids": ["d1", "d2"], "device_id": "d1"})
    assert len(sends) == 1 and len(sends[0]["targets"]) == 2


def test_a_switched_off_phone_is_skipped_and_the_rest_still_get_it(st, fake_notifier):
    sends = fake_notifier(st)
    _run(st, {"device_ids": ["d1", "d3"]})
    assert len(sends) == 1 and len(sends[0]["targets"]) == 1


def test_a_schedule_saved_with_one_phone_still_works(st, fake_notifier):
    sends = fake_notifier(st)
    _run(st, {"device_id": "d2"})
    assert len(sends) == 1 and len(sends[0]["targets"]) == 1


def test_one_old_switched_off_phone_keeps_its_message(st, fake_notifier):
    fake_notifier(st)
    assert _run(st, {"device_id": "d3"}) == "notify skipped: 'Old' is switched off"


def test_validation_accepts_a_list_and_still_needs_someone():
    assert "notify needs a device" not in scheduler._ha_action_errors(
        {"ha_kind": "notify", "device_ids": ["d1"]})
    assert "notify needs a device" in scheduler._ha_action_errors(
        {"ha_kind": "notify", "device_ids": []})
    assert "notify needs a device" not in scheduler._ha_action_errors(
        {"ha_kind": "notify", "device_id": "d1"})


def test_one_send_to_in_the_top_line_for_both_kinds():
    top = HTML[HTML.index('data-testid="ha-send-to"') - 400:HTML.index('data-testid="ha-send-to"') + 2200]
    assert 'x-if="ha.ha_kind!==\'service\'"><div class="flex-1"' in top   # not hidden by Actionable
    for tid in ("ha-send-to-search", "ha-send-to-all", "ha-send-to-none", "ha-send-to-list"):
        assert f'data-testid="{tid}"' in top
    assert "max-h-44 overflow-y-auto" in top                          # 40 phones scroll
    # the old single drop-down hidden by Actionable is gone; the lower radios too
    assert "!ha.actionable\" class=\"form-control form-control-sm flex-1\"" not in HTML
    assert 'name="\'send-to-\' + i"' not in HTML


def test_the_editor_saves_and_loads_a_list():
    assert "device_ids: (Array.isArray(h.device_ids) && h.device_ids.length) ? [...h.device_ids]" in JS
    assert "out = { ha_kind: 'notify', device_id: ids[0] || '', device_ids: ids" in JS
    for fn in ("toChoices(ha)", "toToggle(ha, id)", "toAll(ha)", "toNone(ha)", "toSummary(ha)"):
        assert fn in JS
