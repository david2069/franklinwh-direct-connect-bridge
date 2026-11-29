"""#849: the device DB's accessory gaps, each with its source (evidence standard: one site
is a candidate; a conflict is recorded, not silently corrected)."""
from franklinwh_direct_connect_bridge import devicedb


def test_302_v2l_is_recorded_as_a_conflict_not_corrected():
    row = devicedb.ACCESSORIES[302]
    assert row["v2l"] is False                       # FWHAI's value, kept
    c = row["v2l_conflict"]
    assert "2026-11-26" in c and "102" in c and "v2LModeEnable" in c


def test_the_au_generator_v2_is_an_owner_stated_row_that_gives_v2l():
    rows = [a for a in devicedb.OWNER_STATED_ACCESSORIES if a["kind"] == "generator"]
    assert len(rows) == 1
    g = rows[0]
    assert g["gateways"] == [102] and g["v2l"] is True and g["sku"] is None
    assert "owner" in g["source"] and "one site" in g["source"]
    assert "generator is unavailable" in g["note"]


def test_compatible_lists_it_marked_owner_stated_without_an_invented_id():
    au = devicedb.compatible(102)
    v2l = [a for a in au if a.get("v2l") is True]
    assert len(v2l) == 1 and v2l[0]["id"] is None and v2l[0]["owner_stated"] is True
    assert [a["id"] for a in au if a["id"] is not None] == sorted(a["id"] for a in au if a["id"] is not None)
    assert all(a.get("v2l") is not True for a in devicedb.compatible(103))


def test_ahub_says_there_is_no_data():
    assert "no data" in devicedb.ACCESSORIES[253]["note"]
