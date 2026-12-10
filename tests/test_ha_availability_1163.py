"""#1163 (owner, 2026-12-10): "Every entity ha unavailable frequently- why ?"

One failed poll marked the gateway offline, so every entity went Unavailable at each aGate
drop-out, and the retained value coming back was logged in Home Assistant as a new state:
one Force Discharge read as four. Now the gateway goes offline only after
HA_OFFLINE_AFTER_FAILS failed polls in a row, and the bridge's own entities (``source:
bridge``) follow the bridge's availability, not the aGate's.
"""
import pytest

from franklinwh_direct_connect_bridge import config, poller
from franklinwh_direct_connect_bridge.publish import entities, identity, purge
from franklinwh_direct_connect_bridge.publish.mqtt_publisher import MqttPublisher

NODE = "testagate0003"
BRIDGE_TOPIC = f"fwh_dc/{NODE}/bridge_availability"
AGATE_TOPIC = f"fwh_dc/{NODE}/availability"
BRIDGE_KEYS = ({e["key"] for e in entities.ENTITIES if e.get("source") == "bridge"}
               | {c["key"] for c in entities.CONTROLS if c.get("source") == "bridge"})


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _cfgs():
    dev = entities.device_info(NODE, "TESTAGATE0003", "V1")
    out = {}
    for topic, cfg in entities.discovery_configs(NODE, dev, "fwh_dc", "homeassistant",
                                                 list(entities.GROUPS))[0]:
        out[topic.rsplit("/", 2)[-2]] = cfg
    return out


def _avail_topics(cfg):
    if "availability_topic" in cfg:
        return [cfg["availability_topic"]]
    return [a["topic"] for a in cfg.get("availability", []) if "value_template" not in a]


# ── 1. A short drop-out keeps the last good values ──────────────────────────────────────
def test_the_gateway_goes_offline_only_after_three_failed_polls_in_a_row():
    assert poller.HA_OFFLINE_AFTER_FAILS == 3
    assert poller.ha_online(True, 0, True)
    assert poller.ha_online(False, 1, True) and poller.ha_online(False, 2, True)
    assert not poller.ha_online(False, 3, True)
    assert not poller.ha_online(False, 10, True)


def test_without_a_good_poll_since_the_start_it_is_offline_at_once():
    # nothing good to keep showing: a bridge started against an unreachable aGate
    assert not poller.ha_online(False, 1, False)
    assert poller.ha_online(True, 0, False)


def test_the_poller_publishes_through_the_grace():
    src = open(poller.__file__).read()
    assert "pub.publish_availability(ha_online(bool(summ.get(\"ok\")), fail_streak," in src
    assert "pub.publish_availability(bool(summ.get(\"ok\")))" not in src
    assert "had_good = True" in src


# ── 2. The bridge's own entities don't follow the aGate ─────────────────────────────────
def test_the_bridges_own_entities_follow_the_bridge():
    assert {"last_command", "last_command_result", "import_price_now"} <= BRIDGE_KEYS
    cfgs = _cfgs()
    seen = 0
    for key in BRIDGE_KEYS:
        if key in cfgs:
            seen += 1
            assert _avail_topics(cfgs[key]) == [BRIDGE_TOPIC], key
    assert seen >= 6


def test_agate_readings_still_follow_the_agate():
    cfgs = _cfgs()
    for key in ("battery_soc", "grid_power", "operating_mode"):
        if key in cfgs:
            assert _avail_topics(cfgs[key]) == [AGATE_TOPIC], key
    assert sum(_avail_topics(c) == [AGATE_TOPIC] for c in cfgs.values()) > 50


def test_the_publisher_marks_the_bridges_own_online_and_offline():
    class _C:
        def __init__(self): self.sent = []
        def publish(self, t, p, qos=0, retain=False): self.sent.append((t, p, retain))
        def loop_stop(self): pass
        def disconnect(self): pass
    p = MqttPublisher(config.Settings(), NODE, {}, groups=list(entities.GROUPS))
    p.client = _C()
    p.publish_bridge_availability(True)
    assert p.client.sent == [(BRIDGE_TOPIC, "online", True)]
    p.client.sent.clear()
    p.stop()
    assert (BRIDGE_TOPIC, "offline", True) in p.client.sent
    assert (AGATE_TOPIC, "offline", True) in p.client.sent


def test_start_publishes_the_bridges_own_online():
    src = open(MqttPublisher.start.__code__.co_filename).read()
    i = src.index("    def start(self) -> None:")
    assert "self.publish_bridge_availability(True)" in src[i:i + 400]


def test_purge_removes_the_new_topic():
    assert BRIDGE_TOPIC in purge.topics_for(NODE, config.Settings())
