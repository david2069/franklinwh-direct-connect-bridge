"""Talk to one or more Home Assistant instances.

One bridge, many Home Assistants — the single ``HA_URL``/``HA_TOKEN`` pair could
only ever describe one, and a second instance (a test box, a shed, a second house)
had nowhere to live.

Everything here is read-only against HA: list entities, list ``notify.*`` services,
probe a connection. Tokens are passed to HA and never returned to a caller.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

#: HA is on the LAN; a slow instance should not stall a page load.
TIMEOUT_S = 8.0


def _get(base_url: str, token: str | None, path: str,
         timeout: float = TIMEOUT_S) -> Any:
    url = base_url.rstrip("/") + path
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}" if token else "",
        "Content-Type": "application/json",
    })
    if not token:
        # An unauthenticated call returns 401 and looks like a wrong URL; say which.
        raise PermissionError("no token configured for this instance")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def probe(base_url: str, token: str | None) -> dict[str, Any]:
    """Test a connection. Never raises — the result IS the answer."""
    try:
        body = _get(base_url, token, "/api/")
        return {"ok": True, "message": (body or {}).get("message", "connected")}
    except PermissionError as e:
        return {"ok": False, "error": str(e)}
    except urllib.error.HTTPError as e:
        hint = "token rejected" if e.code in (401, 403) else f"HTTP {e.code}"
        return {"ok": False, "error": hint}
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def components(base_url: str, token: str | None) -> list[str]:
    """Home Assistant's loaded components (``/api/config``). ``[]`` when it cannot be read.

    Used to answer "is HA's own MQTT integration set up?" — which is a different question
    from "is our broker connection working", and has a different remedy.
    """
    try:
        body = _get(base_url, token, "/api/config") or {}
    except Exception:                                            # noqa: BLE001 — a check, not a failure
        return []
    comps = body.get("components")
    return [str(c) for c in comps] if isinstance(comps, list) else []


def states(base_url: str, token: str | None) -> list[dict[str, Any]]:
    """Every entity state in one instance."""
    body = _get(base_url, token, "/api/states")
    return body if isinstance(body, list) else []


def notify_targets(base_url: str, token: str | None) -> list[str]:
    """Available ``notify.*`` services.

    Notify targets are SERVICES, not entities, so they never appear in an entity
    list — which is why a notification setting that only says "on" cannot tell you
    where anything was sent.
    """
    body = _get(base_url, token, "/api/services")
    out: list[str] = []
    for domain in body if isinstance(body, list) else []:
        if domain.get("domain") != "notify":
            continue
        for name in (domain.get("services") or {}):
            out.append(f"notify.{name}")
    return sorted(out)


#: A topic is one concept installations name a dozen ways, so each is an OR of
#: substrings — a single word misses most of it ("pv" alone skips "enphase").
TOPICS: dict[str, list[str]] = {
    "Solar / PV": ["solar", "pv", "enphase", "envoy", "fronius", "inverter"],
    "Battery": ["battery", "soc", "charge", "discharge", "powerwall", "apower"],
    "Grid / Export": ["grid", "export", "import", "feed", "site_power"],
    "Price / Tariff": ["price", "tariff", "amber", "cost", "rate", "peak"],
    "Automations": ["automation."],
}


def entities(store, *, instance_id: str | None = None, domain: str | None = None,
             search: str | None = None, topic: str | None = None,
             exposed: bool | None = None, exposed_ids: set | None = None,
             limit: int = 200) -> dict[str, Any]:
    """Entities across the configured instances, filtered.

    A Home Assistant can hold thousands of entities, so this filters and caps
    rather than returning everything. Per-instance errors are reported alongside
    the results instead of failing the whole call — one unreachable instance must
    not hide the others.
    """
    rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    total = 0
    domains: dict[str, int] = {}
    exposed_count = 0
    exposed_ids = exposed_ids or set()
    terms = [t.strip().lower() for t in (search or "").split(",") if t.strip()]
    topic_terms = [t.lower() for t in TOPICS.get(topic or "", [])]
    for inst in store.ha_instances():
        if not inst.get("enabled"):
            continue
        if instance_id and inst["id"] != instance_id:
            continue
        try:
            found = states(inst["base_url"], inst.get("token"))
        except Exception as e:                                   # noqa: BLE001
            errors[inst["id"]] = f"{type(e).__name__}: {e}"
            continue
        for st in found:
            eid = st.get("entity_id", "")
            dom = eid.split(".", 1)[0] if "." in eid else ""
            fname = str((st.get("attributes") or {}).get("friendly_name") or "")
            is_exposed = f"{inst['id']}:{eid}" in exposed_ids
            # Census (domain counts, exposed total) reflects the WHOLE instance,
            # not the filtered page — otherwise the dropdown would shrink as you filter.
            domains[dom] = domains.get(dom, 0) + 1
            if is_exposed:
                exposed_count += 1

            hay = (eid + " " + fname).lower()
            if domain and dom != domain:
                continue
            if terms and not any(t in hay for t in terms):
                continue
            if topic_terms and not any(t in hay for t in topic_terms):
                continue
            if exposed is not None and is_exposed is not exposed:
                continue
            total += 1
            if len(rows) < limit:
                attrs = st.get("attributes") or {}
                row = {
                    "instance_id": inst["id"], "instance": inst["name"],
                    "entity_id": eid, "name": fname or eid, "state": st.get("state"),
                    "domain": dom, "exposed": is_exposed,
                }
                # Extra attributes the guided HA-action widgets need (select options,
                # number bounds). Only for the controllable domains, to keep rows small.
                if dom in ("select", "input_select") and isinstance(attrs.get("options"), list):
                    row["options"] = attrs["options"]
                if dom in ("number", "input_number"):
                    for k in ("min", "max", "step"):
                        if attrs.get(k) is not None:
                            row[k] = attrs[k]
                rows.append(row)
    return {"entities": rows, "total": total, "returned": len(rows),
            "total_all": sum(domains.values()),
            "domains": sorted(domains), "domain_counts": domains,
            "exposed_count": exposed_count, "topics": list(TOPICS),
            "errors": errors}


def redact(row: dict) -> dict:
    """An instance row safe to return: reports whether a token is set, never what."""
    out = {k: v for k, v in row.items() if k != "token"}
    out["has_token"] = bool(row.get("token"))
    out["is_default"] = bool(row.get("is_default"))
    out["enabled"] = bool(row.get("enabled"))
    return out


#: Every MQTT entity whose DEVICE was published by this bridge, with that device's
#: identifiers. Ownership comes from the device's ``sw_version`` (publish/entities.py
#: device_info; "Local Bridge" is the legacy spelling), or for an aPower device, whose
#: sw_version is its own firmware or none, from the device it is connected via; not from the entity_id: HA derives
#: entity_ids from the device NAME, which changed in 0.4.0, and existing entities keep
#: whatever id they were first given (#83).
BRIDGE_ENTITIES_TEMPLATE = (
    "{% set ns = namespace(o=[]) %}"
    "{% for e in integration_entities('mqtt') %}{% set d = device_id(e) %}{% if d %}"
    "{% set sw = device_attr(d, 'sw_version') or '' %}"
    "{% set via = device_attr(d, 'via_device_id') %}"
    "{% if via and not (sw.startswith('Direct Connect Bridge') or sw.startswith('Local Bridge')) %}{% set sw = device_attr(via, 'sw_version') or '' %}{% endif %}"
    "{% if sw.startswith('Direct Connect Bridge') or sw.startswith('Local Bridge') %}"
    "{% set ns.o = ns.o + [[e, (device_attr(d, 'identifiers') | list | map('list') | list)]] %}"
    "{% endif %}{% endif %}{% endfor %}{{ ns.o | tojson }}"
)


def bridge_entities(base_url: str, token: str | None) -> list[tuple[str, list[str]]]:
    """``[(entity_id, [device identifier, ...]), ...]`` for this bridge's entities in HA.

    Rendered by HA's own template engine (``POST /api/template``) because the entity and
    device registries are not on the REST API. Raises on any failure — the caller decides
    that "could not be checked" is the answer, never a guess."""
    if not token:
        raise PermissionError("no token configured for this instance")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/template",
        data=json.dumps({"template": BRIDGE_ENTITIES_TEMPLATE}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        rows = json.loads(resp.read().decode() or "[]")
    return [(str(e), [str(i[1]) for i in ids if isinstance(i, list) and len(i) == 2])
            for e, ids in rows]


#: The same devices, one row per DEVICE: its identifiers and how many entities it has
#: (#445). HA refuses template output over 256 KiB, and one row per entity crossed that at
#: about 2,600 leftover entities, so the setup check could not count exactly where the
#: leftovers count matters most.
BRIDGE_ENTITY_COUNTS_TEMPLATE = (
    "{% set ns = namespace(o=[]) %}"
    "{% for d in integration_entities('mqtt') | map('device_id') | reject('none') | unique %}"
    "{% set sw = device_attr(d, 'sw_version') or '' %}"
    "{% set via = device_attr(d, 'via_device_id') %}"
    "{% if via and not (sw.startswith('Direct Connect Bridge') or sw.startswith('Local Bridge')) %}{% set sw = device_attr(via, 'sw_version') or '' %}{% endif %}"
    "{% if sw.startswith('Direct Connect Bridge') or sw.startswith('Local Bridge') %}"
    "{% set ns.o = ns.o + [[(device_attr(d, 'identifiers') | list | map('list') | list),"
    " device_entities(d) | length]] %}"
    "{% endif %}{% endfor %}{{ ns.o | tojson }}"
)


def bridge_entity_counts(base_url: str, token: str | None) -> list[tuple[list[str], int]]:
    """``[([device identifier, ...], entity count), ...]`` for this bridge's devices in HA.

    Like :func:`bridge_entities`, rendered by HA's template engine, and it raises on any
    failure; the answer stays small however many entities HA holds (#445)."""
    if not token:
        raise PermissionError("no token configured for this instance")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/template",
        data=json.dumps({"template": BRIDGE_ENTITY_COUNTS_TEMPLATE}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        rows = json.loads(resp.read().decode() or "[]")
    return [([str(i[1]) for i in ids if isinstance(i, list) and len(i) == 2], int(n))
            for ids, n in rows]


#: Every FranklinWH MQTT device in HA, whoever made it (#741): its identifiers, name,
#: producer (sw_version), entity count, and how many of its entity ids are true ``_2``
#: duplicates (``x_2`` while ``x`` exists too — ``circuit_2`` alone is not one).
FRANKLIN_DEVICES_TEMPLATE = (
    "{% set ns = namespace(o=[]) %}"
    "{% for d in integration_entities('mqtt') | map('device_id') | reject('none') | unique %}"
    "{% set ids = device_attr(d, 'identifiers') | list | map('list') | list %}"
    "{% set man = (device_attr(d, 'manufacturer') or '') | lower %}"
    "{% if 'franklin' in (ids | string | lower) or 'franklin' in man %}"
    "{% set ents = device_entities(d) %}"
    "{% set dups = ents | select('match', '.*_2$') | map('regex_replace', '_2$', '')"
    " | select('in', ents) | list %}"
    "{% set sw = device_attr(d, 'sw_version') or '' %}{% set via = device_attr(d, 'via_device_id') %}"
    "{% if via and not (sw.startswith('Direct Connect Bridge') or sw.startswith('Local Bridge')) %}{% set sw = device_attr(via, 'sw_version') or '' %}{% endif %}"
    "{% set ns.o = ns.o + [[ids, device_attr(d, 'name') or '', sw,"
    " ents | length, dups | length]] %}"
    "{% endif %}{% endfor %}{{ ns.o | tojson }}"
)


def franklin_devices(base_url: str, token: str | None) -> list[dict[str, Any]]:
    """FranklinWH MQTT devices in HA's registry, by any producer. Raises on any failure;
    the caller says "could not be checked"."""
    if not token:
        raise PermissionError("no token configured for this instance")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/template",
        data=json.dumps({"template": FRANKLIN_DEVICES_TEMPLATE}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        rows = json.loads(resp.read().decode() or "[]")
    return [{"identifiers": [str(i[1]) for i in ids if isinstance(i, list) and len(i) == 2],
             "name": str(name), "sw_version": str(sw), "entities": int(n), "dup2": int(dup)}
            for ids, name, sw, n, dup in rows]


#: Richo's FranklinWH integration: how many of its entities HA has and the newest report.
#: ``last_reported`` (HA 2024.3+) moves on every poll even when the value is unchanged;
#: older HA has only ``last_updated``.
RICHO_ACTIVITY_TEMPLATE = (
    "{% set ns = namespace(n=0, t=none) %}"
    "{% for s in expand(integration_entities('franklin_wh')) %}"
    "{% set t = s.last_reported if s.last_reported is defined else s.last_updated %}"
    "{% set ns.n = ns.n + 1 %}{% if ns.t is none or t > ns.t %}{% set ns.t = t %}{% endif %}"
    "{% endfor %}{{ {'entities': ns.n, 'last': ns.t.isoformat() if ns.t else none} | tojson }}"
)


def richo_activity(base_url: str, token: str | None) -> dict[str, Any] | None:
    """Richo's integration's entity count and newest update (ISO), or None if unread."""
    if not token:
        return None
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/template",
        data=json.dumps({"template": RICHO_ACTIVITY_TEMPLATE}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            body = json.loads(resp.read().decode() or "{}")
    except Exception:  # noqa: BLE001 — a note, never a failure
        return None
    return {"entities": int(body.get("entities") or 0), "last": body.get("last") or None}


def call_service(base_url: str, token: str | None, domain: str, service: str,
                 data: dict | None = None) -> dict[str, Any]:
    """Call any Home Assistant service (``domain.service``) with a data payload.

    The scheduler's HA actions use this for non-notify automations (switch.turn_on,
    climate.set_temperature, scene.turn_on, …). Never raises — the result IS the answer.
    """
    if not token:
        return {"ok": False, "error": "no token configured for this instance"}
    domain = (domain or "").strip().strip("/")
    service = (service or "").strip().strip("/")
    if not domain or not service:
        return {"ok": False, "error": "domain and service are required"}
    payload = json.dumps(data or {}).encode()
    url = base_url.rstrip("/") + f"/api/services/{domain}/{service}"
    req = urllib.request.Request(url, data=payload, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return {"ok": 200 <= resp.status < 300, "status": resp.status}
    except urllib.error.HTTPError as e:
        hint = ("bad data or unknown service on this instance" if e.code == 400
                else "token rejected" if e.code in (401, 403)
                else "service/domain not found" if e.code == 404 else f"HTTP {e.code}")
        return {"ok": False, "error": hint}
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def send_notification(base_url: str, token: str | None, service: str,
                      title: str, message: str) -> dict[str, Any]:
    """Fire one HA ``notify.*`` service. Never raises — the result IS the answer.

    ``service`` may be given with or without the ``notify.`` prefix; both forms turn
    up in the wild and rejecting one would be a pointless trap.
    """
    name = service.split(".", 1)[1] if service.startswith("notify.") else service
    payload = json.dumps({"title": title, "message": message}).encode()
    url = base_url.rstrip("/") + f"/api/services/notify/{name}"
    req = urllib.request.Request(url, data=payload, headers={
        "Authorization": f"Bearer {token}" if token else "",
        "Content-Type": "application/json",
    }, method="POST")
    if not token:
        return {"ok": False, "error": "no token configured for this instance"}
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return {"ok": 200 <= resp.status < 300, "status": resp.status}
    except urllib.error.HTTPError as e:
        # 400 here usually means the service does not exist on that instance.
        hint = ("no such notify service on this instance" if e.code == 400
                else "token rejected" if e.code in (401, 403) else f"HTTP {e.code}")
        return {"ok": False, "error": hint}
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


#: The entity ids of the MQTT device with this discovery identifier (#689): the ids HA
#: actually gave, whatever it named them. ``@ID@`` is the identifier.
DEVICE_ENTITIES_TEMPLATE = (
    "{% set ns = namespace(o=[]) %}"
    "{% for d in integration_entities('mqtt') | map('device_id') | reject('none') | unique %}"
    "{% if ['mqtt', '@ID@'] in (device_attr(d, 'identifiers') | list | map('list') | list) %}"
    "{% set ns.o = ns.o + device_entities(d) %}"
    "{% endif %}{% endfor %}{{ ns.o | tojson }}"
)


def device_entity_ids(base_url: str, token: str | None, identifier: str) -> list[str]:
    """Entity ids of this bridge's device ``identifier`` (``franklinwh_<node>``) in HA.

    Rendered by HA's template engine, as :func:`bridge_entities`. Raises on any failure."""
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", identifier or ""):
        raise ValueError(f"not a device identifier: {identifier!r}")
    if not token:
        raise PermissionError("no token configured for this instance")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/template",
        data=json.dumps(
            {"template": DEVICE_ENTITIES_TEMPLATE.replace("@ID@", identifier)}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        rows = json.loads(resp.read().decode() or "[]")
    return [str(e) for e in rows if isinstance(e, str)]


def entity_registry_ids(base_url: str, token: str | None) -> dict[str, str]:
    """HA's entity registry for MQTT entities, as ``{unique_id: entity_id}`` (#1028).

    The unique_id is the one id we publish that HA never changes, whatever the entity was
    renamed or re-id'd to. Only the websocket API has the registry
    (``config/entity_registry/list``); the Supervisor's own instance goes through its proxy.
    Raises on any failure."""
    from . import ha_supervisor
    if base_url.rstrip("/") == ha_supervisor.SUPERVISOR_CORE_API:
        session = ha_supervisor.WsSession(timeout=TIMEOUT_S)
    else:
        if not token:
            raise PermissionError("no token configured for this instance")
        session = ha_supervisor.WsSession(url=base_url, token=token, timeout=TIMEOUT_S)
    with session as ws:
        rows = ws.call({"type": "config/entity_registry/list"}) or []
    return {str(e["unique_id"]): str(e["entity_id"]) for e in rows
            if isinstance(e, dict) and e.get("platform") == "mqtt"
            and e.get("unique_id") and e.get("entity_id")}
