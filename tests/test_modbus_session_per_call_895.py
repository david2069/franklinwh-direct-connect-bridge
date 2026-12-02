"""#895: franklinwh-modbus 0.14.0 made persistent=True the default; the bridge keeps
per-call sessions so the aGate's Modbus TCP Server stays free for other clients."""
from franklinwh_direct_connect_bridge import battery_control as bc


def test_the_controller_leaves_the_agate_free_between_calls(monkeypatch):
    seen = {}

    class _C:
        def __init__(self, host, **kw):
            seen.update(kw)

        def connect(self):
            return True
    monkeypatch.setattr(bc, "_lib", lambda: (_C, object))
    monkeypatch.setattr(bc, "_no_connect_writes", lambda c: None)
    bc._connect("10.0.0.9")
    assert seen.get("persistent") is False
