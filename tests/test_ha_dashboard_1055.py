"""#1055: the Dashboard card listed entities the bridge deliberately doesn't publish as
"published but not found in Home Assistant".

Owner, 2026-12-06 (0.5.76): the card said "5 published but not found … MPPT Active Power,
MPPT Total Power, MPPT Status, Remote Solar PV1, Remote Solar PV2" on a site with a non-MPPT
aPower and AC-coupled solar, where `install_skip()` keeps them unpublished. The card built
its expected list from every entity definition; it now drops the same keys the publisher
skips (`poller.ha_skip`: source, aPower, Smart Dispatch, install, mock).
"""
from franklinwh_direct_connect_bridge import ha_dashboard as hd, ha_instances, poller
from franklinwh_direct_connect_bridge.publish import entities as ents

from test_ha_dashboard_1028 import NODE, _card, _identity, _registry, ctx  # noqa: F401

SKIPPED_NAMES = {"MPPT Active Power", "MPPT Total Power", "MPPT Status",
                 "Remote Solar PV1", "Remote Solar PV2"}


def test_rows_for_node_drops_skipped_keys():
    every = {r["key"] for r in hd.rows_for_node(NODE)}
    assert ents.CLOUD_SOLAR_KEYS <= every                       # defined …
    kept = {r["key"] for r in hd.rows_for_node(NODE, skip=ents.CLOUD_SOLAR_KEYS)}
    assert not (kept & ents.CLOUD_SOLAR_KEYS)                   # … but not expected
    assert kept == every - ents.CLOUD_SOLAR_KEYS                # nothing else dropped


def test_card_does_not_report_skipped_entities_as_missing(ctx, monkeypatch):
    monkeypatch.setattr(ha_instances, "entity_registry_ids", lambda u, t: _registry())
    monkeypatch.setattr(poller, "ha_skip", lambda s, gw: ents.CLOUD_SOLAR_KEYS)
    missing = {m["name"] for m in _card()["missing"]}
    assert not (missing & SKIPPED_NAMES)


def test_card_still_reports_an_expected_entity_that_is_missing(ctx, monkeypatch):
    """Failure path: an entity the bridge does publish, absent from HA, is still listed."""
    monkeypatch.setattr(ha_instances, "entity_registry_ids", lambda u, t: _registry())
    monkeypatch.setattr(poller, "ha_skip", lambda s, gw: frozenset())
    missing = {m["name"] for m in _card()["missing"]}
    assert SKIPPED_NAMES <= missing          # not skipped here, not in HA: reported


def test_skip_that_cannot_be_computed_does_not_break_the_card(ctx, monkeypatch):
    monkeypatch.setattr(ha_instances, "entity_registry_ids", lambda u, t: _registry())

    def boom(s, gw):
        raise RuntimeError("system setup unreadable")
    monkeypatch.setattr(poller, "ha_skip", boom)
    d = _card()
    assert "yaml" in d and isinstance(d["missing"], list)
