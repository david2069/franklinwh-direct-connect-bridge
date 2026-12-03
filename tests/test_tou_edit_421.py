"""#421 phase 1 (owner 2026-12-02): edit the FranklinWH TOU schedule from the bridge, through
franklinwh-cloud. One season's day type at a time; with no schedule yet, the first one is
created. A save replaces the whole schedule in the cloud, so the schedule as it was is backed
up first, the result is read back and compared, every save and restore is in the Audit Trail,
and a backup can be put back. Saving doesn't change the operating mode."""
import copy
import json
import pathlib
from types import SimpleNamespace

import pytest

from franklinwh_direct_connect_bridge import cloud_tou
from franklinwh_direct_connect_bridge.db import MetricsStore

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
S = SimpleNamespace(fwh_cloud_email="e", fwh_cloud_password="p")


def _blk(a, b, d, w=0):
    return {"startHourTime": a, "endHourTime": b, "dispatchId": d, "waveType": w,
            "name": cloud_tou.WAVE[w], "gridChargeMax": None}


def _raw(split=True):
    weekday = [_blk("00:00", "07:00", 8), _blk("07:00", "17:00", 6, 1), _blk("17:00", "24:00", 7, 2)]
    weekend = [_blk("00:00", "24:00", 6)]
    days = ([{"dayType": 1, "dayName": "weekday", "detailVoList": weekday},
             {"dayType": 2, "dayName": "weekend", "detailVoList": weekend}] if split
            else [{"dayType": 3, "dayName": "everyday", "detailVoList": weekday}])
    return {"template": {"name": "Plan"}, "strategyList": [
        {"seasonName": "Summer", "month": "10,11,12,1,2,3", "dayTypeVoList": days},
        {"seasonName": "Winter", "month": "4,5,6,7,8,9",
         "dayTypeVoList": [{"dayType": 3, "dayName": "everyday", "detailVoList": weekend}]}]}


class FakeCloud:
    """The cloud as franklinwh-cloud sees it: reads return the stored schedule; a save
    applies what the library would send (one season's day types replaced)."""

    def __init__(self, raw):
        self.raw, self.calls = raw, []

    def read(self, settings, serial):
        return copy.deepcopy(self.raw)

    def call(self, settings, serial, fn):
        return fn(self)

    def set_tou_schedule_sync(self, mode, entries, month=None, day_type=3, day_schedules=None):
        self.calls.append(("set_tou_schedule", mode, entries, month, day_type, day_schedules))
        to = lambda e: {**e}                                           # noqa: E731
        if not self.raw["strategyList"]:
            self.raw["strategyList"] = [{"seasonName": "All year", "month": ",".join(map(str, range(1, 13))),
                                         "dayTypeVoList": [{"dayType": 3, "detailVoList": entries}]}]
            return
        s = next(x for x in self.raw["strategyList"] if month in cloud_tou._months(x["month"]))
        if day_schedules:
            s["dayTypeVoList"] = [{"dayType": {"weekday": 1, "weekend": 2}[k],
                                   "detailVoList": [to(e) for e in v]} for k, v in day_schedules.items()]
        else:
            s["dayTypeVoList"] = [{"dayType": day_type, "detailVoList": entries}]

    async def set_tou_schedule(self, *a, **k):
        return self.set_tou_schedule_sync(*a, **k)

    async def set_tou_schedule_multi(self, strategy):
        self.calls.append(("multi", strategy))
        self.raw["strategyList"] = copy.deepcopy(strategy)


def _fake(monkeypatch, raw):
    f = FakeCloud(raw)
    monkeypatch.setattr(cloud_tou, "read", f.read)

    def call(settings, serial, fn):
        import asyncio
        return asyncio.run(fn(f))
    monkeypatch.setattr(cloud_tou, "_call", call)
    return f


NEW = [{"start": "00:00", "end": "05:00", "dispatch_id": 8, "wave": "Off-peak"},
       {"start": "05:00", "end": "24:00", "dispatch_id": 6, "wave": "Mid-peak"}]


def test_blocks_must_cover_the_day():
    assert cloud_tou.block_problems(NEW) == []
    gap = [NEW[0], {**NEW[1], "start": "06:00"}]
    assert "not where the one before ends" in " ".join(cloud_tou.block_problems(gap))
    short = [NEW[0], {**NEW[1], "end": "23:00"}]
    assert "must end at 24:00" in " ".join(cloud_tou.block_problems(short))
    assert "choose a dispatch" in " ".join(cloud_tou.block_problems([{**NEW[0], "end": "24:00", "dispatch_id": 4}]))
    assert cloud_tou.block_problems([]) == ["Add at least one block."]


def test_weekdays_of_a_split_season_keep_the_weekend(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    f = _fake(monkeypatch, _raw(split=True))
    out = cloud_tou.save_day(st, S, "gwA", "SN", month=11, day_type=1, blocks=NEW)
    call = f.calls[0]
    assert call[5]["weekday"][0] == {"startHourTime": "00:00", "endHourTime": "05:00",
                                     "waveType": 0, "name": "Off-peak", "dispatchId": 8}
    assert call[5]["weekend"] == _raw()["strategyList"][0]["dayTypeVoList"][1]["detailVoList"]
    assert out["verified"] is True and out["mismatch"] == []
    winter = next(s for s in f.raw["strategyList"] if s["seasonName"] == "Winter")
    assert winter == _raw()["strategyList"][1]                    # other seasons untouched


def test_the_schedule_is_backed_up_first_and_can_be_put_back(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    f = _fake(monkeypatch, _raw(split=False))
    out = cloud_tou.save_day(st, S, "gwA", "SN", month=11, day_type=3, blocks=NEW)
    b = st.cloud_tou_backup("gwA", out["backup_id"])
    assert b["reason"] == "before edit" and json.loads(b["body"]) == _raw(split=False)
    assert st.latest_cloud_tou("gwA")["reason"] == "edit"
    back = cloud_tou.restore(st, S, "gwA", "SN", out["backup_id"])
    assert f.calls[-1][0] == "multi" and back["verified"] is True
    assert f.raw["strategyList"] == _raw(split=False)["strategyList"]
    assert st.cloud_tou_backup("gwA", back["backup_id"])["reason"] == "before restore"


def test_a_read_back_that_differs_is_reported(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    f = _fake(monkeypatch, _raw(split=False))
    f.set_tou_schedule_sync = lambda *a, **k: None                 # the cloud ignored it
    out = cloud_tou.save_day(st, S, "gwA", "SN", month=11, day_type=3, blocks=NEW)
    assert out["verified"] is False and out["mismatch"]


def test_the_first_schedule_is_created(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    f = _fake(monkeypatch, {"template": {}, "strategyList": []})
    out = cloud_tou.save_day(st, S, "gwA", "SN", month=11, day_type=3, blocks=NEW)
    assert out["created"] is True and out["verified"] is True
    assert f.calls[0][4] == 3                                      # every day, all year


def test_invalid_blocks_write_nothing(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    f = _fake(monkeypatch, _raw())
    with pytest.raises(ValueError):
        cloud_tou.save_day(st, S, "gwA", "SN", month=11, day_type=3, blocks=NEW[:1])
    assert f.calls == [] and st.cloud_tou_backups("gwA") == []


def test_the_api_is_admin_only_confirmed_and_audited():
    from franklinwh_direct_connect_bridge import security
    assert security.required("POST", "/api/cloud/tou/schedule/day") == ("admin",)
    assert security.required("POST", "/api/cloud/tou/backups/1/restore") == ("admin",)
    src = (PKG / "app.py").read_text()
    body = src[src.index("def api_cloud_tou_save_day"):src.index("def api_cloud_tou_restore")]
    assert "_guard_writes()" in body and "_guard_consequential(req.confirm" in body
    assert '"tou_schedule_save"' in body and "_audit(action" in src


def test_the_editor_in_the_tou_view():
    html = (PKG / "templates/tabs/scheduler.html").read_text()
    js = (PKG / "static/js/scheduler_tab.js").read_text()
    for tid in ("tou-edit-open", "tou-edit-dialog", "tou-edit-block", "tou-edit-save",
                "tou-create-open", "tou-backups", "tou-restore", "tou-cloud-icon"):
        assert f'data-testid="{tid}"' in html, tid
    assert "api/cloud/tou/schedule/day" in js and "/restore" in js
    assert "doesn't change the operating mode" in html


def test_the_sidebar_opens_the_tou_editor_in_one_click():
    """Owner 2026-12-02: the TOU editor needs its own sidebar entry, not Scheduler → sub-tab."""
    side = (PKG / "templates/partials/sidebar.html").read_text()
    js = (PKG / "static/js/scheduler_tab.js").read_text()
    app = (PKG / "static/js/app.js").read_text()
    # #926 made it one child of the Scheduler group in the sidebar.
    assert "fwh-open-scheduler" in app and "{ id: 'tou', label: 'FranklinWH TOU' }" in app
    assert "openNavChild(" in side
    assert "openTou()" in app and "fwh-open-tou" in app
    assert "fwh-open-tou" in js and "schedulerView" in js


def test_the_tou_view_uses_the_smart_dispatch_palette():
    """Owner 2026-12-02: the TOU view's colours match Smart Dispatch's (one palette)."""
    pal = (PKG / "static/js/palette.js").read_text()
    sd = (PKG / "static/js/smart_dispatch_tab.js").read_text()
    js = (PKG / "static/js/scheduler_tab.js").read_text()
    html = (PKG / "templates/tabs/scheduler.html").read_text()
    idx = (PKG / "templates/index.html").read_text()
    assert "window.FWHPalette" in pal and "rgba(74,222,128,.55)" in pal
    assert idx.index("static/js/palette.js") < idx.index("static/js/scheduler_tab.js")
    assert "FWHPalette.band(" in sd and "FWHPalette.action(" in sd
    assert "rgba(74,222,128,.55)" not in sd                 # defined once, in palette.js
    assert "FWHPalette" in js
    for tid in ("tou-bar-dispatch", "tou-bar-tariff"):
        assert f'data-testid="{tid}"' in html, tid
