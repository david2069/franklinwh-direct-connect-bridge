"""#1192: on the add-on, Mosquitto installed after the bridge started was never used until
a restart. The broker was read from the Supervisor only at start-up, so a gateway's MQTT
started with the placeholder (core-mosquitto, no login), was refused, and the retry (which
ran only when no publisher existed) never asked again.

Now the poller asks the Supervisor before a gateway's first MQTT start, and again (at most
once per MQTT_RETRY_S) while its publisher is not connected; when the Supervisor names a
broker the publisher is started again with it.
"""
import asyncio

import pytest

from franklinwh_direct_connect_bridge import config, poller
from franklinwh_direct_connect_bridge.state import GatewayState


class _Pub:
    """A publisher that records which broker it was started with."""
    made: list = []

    def __init__(self, settings, *a, **k):
        self.host, self.user = settings.mqtt_host, settings.mqtt_username
        self.configs = []
        _Pub.made.append(self)

    def start(self): pass
    def stop(self): self.stopped = True
    def is_connected(self): return bool(self.user)      # the placeholder login is refused
    def publish_state(self, st): pass
    def publish_availability(self, online): pass
    def publish_bridge_availability(self, online): pass
    def set_skip(self, *a, **k): pass
    def publish_alerts(self, payload): pass


@pytest.fixture
def run(monkeypatch):
    _Pub.made = []
    s = config.get_settings()
    monkeypatch.setattr(s, "mqtt_enabled", True)
    monkeypatch.setattr(s, "mqtt_host", "core-mosquitto")
    monkeypatch.setattr(s, "mqtt_username", "")
    monkeypatch.setattr(s, "mqtt_password", "")
    monkeypatch.setattr(s, "poll_interval", 0.1)
    monkeypatch.setattr(poller, "MQTT_RETRY_S", 0.2, raising=False)
    monkeypatch.setattr(poller, "MqttPublisher", _Pub)
    monkeypatch.setattr(poller.client, "firmware", lambda *a, **k: {"IBG_SN": "SN1192"})
    monkeypatch.setattr(poller.client, "summary", lambda *a, **k: {"ok": True, "power": {"soc": 50}})
    for name in ("network_light", "device_alarms", "der_comms"):     # no device reads
        if hasattr(poller.client, name):
            monkeypatch.setattr(poller.client, name, lambda *a, **k: {})

    def go(supervisor, seconds=1.5):
        import franklinwh_direct_connect_bridge.ha_supervisor as hs
        monkeypatch.setattr(hs, "apply_supervisor_mqtt", supervisor)
        gw = GatewayState(id="g1192", label="t", is_mock=False, publish_ha=True, configured_host="127.0.0.1:1",
                          active_host="127.0.0.1:1")

        async def main():
            stop = asyncio.Event()
            t = asyncio.create_task(poller.run_gateway(s, gw, stop))
            await asyncio.sleep(seconds)
            stop.set()
            await asyncio.wait_for(t, timeout=10)
        asyncio.run(main())
        return s
    return go


def _supervisor_after(n_calls):
    """The Supervisor names a broker from its ``n_calls``-th question on (Mosquitto
    installed meanwhile), filling in the settings as apply_supervisor_mqtt does."""
    calls = []

    def apply(settings):
        calls.append(1)
        if len(calls) < n_calls or settings.mqtt_username:
            return False
        settings.mqtt_host, settings.mqtt_username = "core-mosquitto", "addons"
        return True
    apply.calls = calls
    return apply


def test_the_first_start_uses_a_broker_installed_before_the_gateway(run):
    sup = _supervisor_after(1)
    run(sup)
    assert _Pub.made and _Pub.made[0].user == "addons"     # no placeholder start at all
    assert len(_Pub.made) == 1


def test_a_refused_start_reconnects_once_the_supervisor_names_a_broker(run):
    sup = _supervisor_after(2)                             # Mosquitto arrives later
    run(sup)
    assert _Pub.made[0].user == "" and getattr(_Pub.made[0], "stopped", False)
    assert _Pub.made[-1].user == "addons" and _Pub.made[-1].is_connected()
    assert len(_Pub.made) == 2


def test_no_restart_while_the_supervisor_has_nothing_new(run):
    sup = _supervisor_after(10_000)                       # never
    run(sup)
    assert len(_Pub.made) == 1                            # retries ask, but don't churn
    assert len(sup.calls) >= 2


def test_a_connected_publisher_is_left_alone(run, monkeypatch):
    s = config.get_settings()
    monkeypatch.setattr(s, "mqtt_username", "me")          # the user's own login
    sup = _supervisor_after(1)
    run(sup)
    assert len(_Pub.made) == 1 and _Pub.made[0].user == "me"
