"""Owner 2026-12-02: the AGATE_ON_4G alert in plain words, the same from either source:
the aGate by name, reachable locally, on 4G for now, give it time, see Network."""
from franklinwh_direct_connect_bridge import alerts, troubleshoot


def _detail(monkeypatch, call):
    seen = {}
    monkeypatch.setattr(alerts, "set_condition",           # AGATE_ON_4G's call (#944 adds others)
                        lambda gid, code, on, **k: code == "AGATE_ON_4G" and seen.update(k, code=code, on=on))
    monkeypatch.setattr(troubleshoot, "gateway_name", lambda gid: "House", raising=False)
    call()
    return seen


def test_the_local_read_says_it_simply(monkeypatch):
    s = _detail(monkeypatch, lambda: troubleshoot.note_local_network("gw", True, {"net_cloud_via": "4G"}))
    d = s["detail"]
    assert s["on"] is True and "The aGate House" in d and "4G" in d
    assert "Network" in d and "1118" not in d and "standby" not in d


def test_the_cloud_read_says_the_same(monkeypatch):
    a = _detail(monkeypatch, lambda: troubleshoot.note_local_network("gw", True, {"net_cloud_via": "4G"}))
    b = _detail(monkeypatch, lambda: troubleshoot.note_cloud_verdict("gw", {"code": "on_4g"}, {"reachable": True}))
    assert a["detail"] == b["detail"]
