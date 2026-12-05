"""A copy-paste Home Assistant dashboard card for the entities this bridge publishes.

Shape agreed across the FranklinWH integrations (``fwhai`` shipped first, commit 92991e3):
plain core cards only, no custom cards, no theme line, and **never a guessed entity id**.

The id rule matters. We publish by MQTT discovery with an ``object_id``, but Home Assistant
names the entity after the DEVICE and the entity name (``sensor.franklinwh_direct_<last 8
of serial>_state_of_charge``), appends ``_2`` on a collision, and lets the user re-id any
entity. Composing ids from ``object_id`` found none of them (#689), and matching by the
entity name missed every entity whose id was changed, and mixed up two names with one slug
("Command Power" and "Command Power %", #1028). So each row is matched by its
**unique_id**, which we publish and HA never changes, in HA's entity registry
(``config/entity_registry/list`` over the websocket, as ``fwhai`` does).

When the registry can't be read, the earlier match is the fallback: the entity ids of this
gateway's own device (HA's template engine, REST API) by entity name, then the
``object_id``. Anything we cannot find is reported as missing rather than guessed into the
YAML.
"""
from __future__ import annotations

import json
import re
from typing import Any

#: Our publish groups -> the card titles, in display order. Diagnostics last and opt-in.
GROUP_TITLES: list[tuple[str, str]] = [
    ("core", "Core"),
    ("power", "Power"),
    ("energy", "Energy"),
    ("controls", "Controls"),
    ("diagnostic", "Diagnostics"),
]

#: Only emitted when the caller asks for them.
DIAGNOSTIC_GROUPS = {"diagnostic"}

_SUFFIXED = re.compile(r"^(?P<base>.+?)(?:_(?P<n>\d+))?$")


def rows_for_node(node: str, groups=None, *, apowers: dict | None = None,
                  skip=frozenset()) -> list[dict[str, Any]]:
    """What this bridge publishes for ``node``, as {domain, key, object_id, unique_ids, name,
    group} rows. ``unique_ids`` is this identity's spelling first, then the other one (#252).

    ``apowers`` (poller.ha_apowers: id -> {"serial", …}): only those aPowers' rows, the same
    rule as publishing, so a one-aPower site has no aPower 2–15 rows "not found". Each
    aPower row carries ``device_entity_id``, the id HA gives it on the aPower's own device
    (its device name + the published entity name), to look for. None: every aPower's rows.

    ``skip``: the keys the publisher leaves out for this gateway (``poller.ha_skip``:
    no source, no such aPower, Smart Dispatch not set up, no MPPT / remote solar, mock),
    so they are neither expected nor reported "not found" (#1055).

    Built from the ENTITY DEFINITIONS rather than from the rendered discovery configs: the
    configs do not carry the group, and re-deriving it from the topic would mean a second
    source of truth for which entity belongs where.
    """
    from .publish import entities as ents, identity

    def row(domain: str, key: str, name: str, group: str) -> dict[str, Any]:
        uids = [identity.unique_id(node, key)]
        uids += [f"{i}_{key}" for i in sorted(identity.own_idents(node))
                 if f"{i}_{key}" not in uids]
        return {"domain": domain, "key": key, "object_id": f"franklinwh_{node}_{key}",
                "unique_ids": uids, "name": name, "group": group}

    enabled = ents._enabled(groups)
    rows: list[dict[str, Any]] = []
    for e in ents.ENTITIES:
        g = e.get("group", "core")
        if g not in enabled:
            continue
        n = e.get("apower")
        if n and apowers is not None and n not in apowers:
            continue
        r = row(e.get("ha_type", "sensor"), e["key"], e["name"], g)
        if n:
            dev = ents.apower_device_info(node, n, {}, ((apowers or {}).get(n) or {}).get("serial"))
            r["apower"] = n
            r["device_entity_id"] = (f"{r['domain']}.{slug(dev['name'])}_"
                                     f"{slug(e['name'].removeprefix(f'aPower {n} '))}")
        rows.append(r)
    if "controls" in enabled:
        for c in ents.CONTROLS:
            rows.append(row(c["ha_type"], c["key"], c["name"], "controls"))
    # "Bridge problem" is published on every gateway device whatever the groups (#271);
    # HA files it as diagnostic, so it goes with the Diagnostics card (#1028).
    for b in ents.BRIDGE_ENTITIES:
        rows.append(row(b["ha_type"], b["key"], b["name"], "diagnostic"))
    # The bridge's Cloud API and Modbus Client (owner 2026-12-05), on the bridge's own
    # device, with the Diagnostics card like the other link states.
    if "diagnostic" in enabled:
        bdev = slug(ents.bridge_device_info()["name"])
        for b in ents.BRIDGE_STATUS_ENTITIES:
            oid = f"franklinwh_{ents.BRIDGE_NODE}_{b['key']}"
            rows.append({"domain": "sensor", "key": b["key"], "object_id": oid,
                         "unique_ids": [oid], "name": b["name"], "group": "diagnostic",
                         "device_entity_id": f"sensor.{bdev}_{slug(b['name'])}"})
    return [r for r in rows if r["key"] not in skip] if skip else rows


def slug(text: str) -> str:
    """Home Assistant's slugify for an entity id: lower case, anything else becomes ``_``."""
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")


def _with_suffix(want: str, ids: set[str], taken: set[str] = frozenset()) -> str | None:
    """``want`` itself, or that with HA's numeric collision suffix; nothing else. An id
    another row already has is skipped: two names with one slug ("Command Power" and
    "Command Power %") are two entities, ``…`` and ``…_2`` (#1028)."""
    if want in ids and want not in taken:
        return want
    suffixed = sorted((e for e in ids if e not in taken and e.startswith(want + "_")
                       and e[len(want) + 1:].isdigit()), key=lambda e: int(e.rsplit("_", 1)[1]))
    return suffixed[0] if suffixed else None


def _device_prefix(rows: list[dict], device_ids: set[str]) -> str | None:
    """The part HA put before the entity name in this device's ids (the device name when
    the entity was created): the prefix most of the device's ids share with a row name."""
    tails = [(r["domain"], "_" + slug(r["name"])) for r in rows]
    votes: dict[str, int] = {}
    for eid in device_ids:
        domain, _, obj = eid.partition(".")
        if not any(obj.endswith(t) for _d, t in tails):
            obj = re.sub(r"_\d+$", "", obj)          # HA's collision suffix, e.g. _2
        for d, tail in tails:
            if d == domain and obj.endswith(tail) and len(obj) > len(tail):
                p = obj[:-len(tail)]
                votes[p] = votes.get(p, 0) + 1
    return max(votes, key=lambda p: (votes[p], -len(p))) if votes else None


def resolve_ids(rows: list[dict], ha_entity_ids: set[str],
                device_ids: set[str] | None = None,
                registry: dict[str, str] | None = None) -> tuple[list[dict], list[dict]]:
    """Split rows into (found, missing), attaching the REAL entity id to each found row.

    With ``registry`` (HA's entity registry, unique_id -> entity_id), a row matches the
    entity with one of its ``unique_ids`` (#1028), whatever HA or the user named it.
    Otherwise, and for a row the registry hasn't got: with ``device_ids`` (this gateway's
    device's entity ids, from HA), ``<domain>.<device prefix>_<slug of its name>`` among
    them (#689); then ``<domain>.<object_id>``. Either may carry HA's numeric collision
    suffix, and an id one row has is not given to another. Only ids HA reports a state
    for are used — a near miss is a miss.
    """
    reg = registry or {}
    by_uid: dict[int, str] = {}
    for i, r in enumerate(rows):
        for u in r.get("unique_ids") or ():
            eid = reg.get(u)
            if eid and eid in ha_entity_ids and eid.partition(".")[0] == r["domain"]:
                by_uid[i] = eid
                break
    # A registry id is this row's; the name match can't hand it to another (#1028).
    taken = set(by_uid.values()) | {v for v in reg.values()}
    own = (set(device_ids) & ha_entity_ids) if device_ids else set()
    prefix = _device_prefix(rows, own) if own else None
    found, missing = [], []
    for i, r in enumerate(rows):
        eid = by_uid.get(i)
        if not eid and r.get("device_entity_id"):     # on the aPower's own device
            eid = _with_suffix(r["device_entity_id"], ha_entity_ids, taken)
        if not eid and prefix and not r.get("apower"):
            eid = _with_suffix(f"{r['domain']}.{prefix}_{slug(r['name'])}", own, taken)
        if not eid:
            eid = _with_suffix(f"{r['domain']}.{r['object_id']}", ha_entity_ids, taken)
        if eid:
            taken.add(eid)
            found.append({**r, "entity_id": eid})
        else:
            missing.append(r)
    return found, missing


def _yaml_str(text: str) -> str:
    """A YAML scalar for ``text``: plain when that reads back the same, else double-quoted."""
    if text and text == text.strip() and not re.search(r"[:#{}\[\],&*?|<>=!%@`\"'\\]", text) \
            and not text[0] in "-?":
        return text
    return json.dumps(text, ensure_ascii=False)


def _row(r: dict, indent: str) -> list[str]:
    """One entities row with our own short name (#851): without it Home Assistant shows the
    device name before every entity name, and a phone truncates it."""
    out = [f"{indent}- entity: {r['entity_id']}"]
    if r.get("name"):
        out.append(f"{indent}  name: {_yaml_str(r['name'])}")
    return out


def _entities_card(title: str, rows: list[dict]) -> list[str]:
    out = [
        "  - type: entities",
        f"    title: {title}",
        "    show_header_toggle: false",
        "    state_color: true",
        "    entities:",
    ]
    for r in rows:
        out += _row(r, "      ")
    return out


def build_yaml(found: list[dict], *, layout: str = "grouped",
               diagnostics: bool = False, integration: str = "FranklinWH Direct Connect",
               ) -> str:
    """The YAML, as plain core cards. Empty groups are omitted, not emitted blank."""
    rows = [r for r in found if diagnostics or r["group"] not in DIAGNOSTIC_GROUPS]
    if not rows:
        return ""

    if layout == "single":
        lines = ["type: entities", f"title: {integration}",
                 "show_header_toggle: false", "state_color: true", "entities:"]
        for r in rows:
            lines += _row(r, "  ")
        return "\n".join(lines) + "\n"

    lines = ["type: vertical-stack", "cards:"]
    for group, title in GROUP_TITLES:
        mine = [r for r in rows if r["group"] == group]
        if mine:
            lines += _entities_card(f"{integration} — {title}", mine)
    return "\n".join(lines) + "\n"
