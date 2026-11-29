"""Gateway hardware registry keyed on ``SyHdVersion`` — pure data, no I/O.

``SyHdVersion`` arrives in the 1101 login manifest, so **every** aGate session
already carries it at no extra cost. It is FWHAI's ``sysHdVersionInt``, and it
identifies the gateway model — which means the region question that smart-circuit
detection was answering by inference has an authoritative answer after all.

Provenance: ``SyHdVersion`` → SKU comes from FWHAI's FranklinWH Device DB (Admin →
Gateways / Accessories, v0.6.0). SKU → vendor model name and accessory compatibility
come from **FranklinWH's "Backwards Compatibility Statement", revision US V1.0
(21 July 2026)** — a US/Canada document that contains **no AU models at all**, so it
cannot settle anything about the AU gateway.

Note the naming mismatch: FWHAI displays "aGate X-10 / X-20"; the vendor document calls
the same SKUs "aGate X 1.1 / 1.3". ``model`` keeps FWHAI's label (so the two UIs agree)
and ``vendor_model`` carries FranklinWH's. Accessory identifiers 200–302 are **FWHAI-internal**,
not FranklinWH values — the vendor API returns only ``accessoryType`` (3 = generator,
4 = smart circuits), and flag-detected accessories have no type at all. They are kept
here purely so the two projects can be cross-referenced.

``circuits`` is the *model's* channel count, from
``franklinwh-cloud/docs/CAPABILITY_RESOLUTION_SPEC.md`` Rule 2 plus the AU hardware in
hand — FWHAI's own table leaves the column empty. It is a strong prior, **not** proof
for a given site: a gateway that supports three circuits may have no enclosure fitted
at all. Detection still runs; this narrows it.
"""

from __future__ import annotations

from typing import Any

#: ``amps`` is the MODEL's rated service capacity, not the site's main breaker.
#: Worth stating because the two have been confused before: FWHAI reports 100 A for
#: this AU model while the site's own install profile reads 63 — different facts.
GATEWAYS: dict[int, dict[str, Any]] = {
    100: {"model": "aGate X-10",    "sku": "AGT-R1V1-US", "country": "US",
          "amps": 200, "circuits": 3, "vendor_model": "aGate X 1.1"},
    101: {"model": "aGate X-20",    "sku": "AGT-R1V2-US", "country": "US",
          "amps": 200, "circuits": 3, "vendor_model": "aGate X 1.3"},
    # Not in the vendor document (US/CAN only) — vendor_model unknown, not guessed.
    102: {"model": "aGate X-01-AU", "sku": "AGT-R1V1-AU", "country": "AU",
          "amps": 100, "circuits": 2, "vendor_model": None},
    103: {"model": "aGate X 20 (US)", "sku": "AGT-R1V3-US", "country": "US",
          "amps": 200, "circuits": 3, "vendor_model": "aGate X 1.3/1.3.1"},
    104: {"model": "aGate X 20 (US)", "sku": "AGT-R1V3-US", "country": "US",
          "amps": 200, "circuits": 3, "vendor_model": "aGate X 1.3/1.3.1"},
}

#: Accessories, keyed by FWHAI-internal id. ``api_type`` is the vendor's
#: ``accessoryType``; ``None`` means FWHAI detects it from a feature flag instead.
ACCESSORIES: dict[int, dict[str, Any]] = {
    201: {"name": "Generator Module", "sku": "ACCY-GENV1-US", "kind": "generator",
          "api_type": 3, "gateways": [100, 101], "vendor_fit": "aGate X 1.0/1.1"},
    203: {"name": "Generator Module", "sku": "ACCY-GENV2-US", "kind": "generator",
          "api_type": 3, "gateways": [103, 104], "vendor_fit": "aGate X 1.3/1.3.1"},
    301: {"name": "Generator Module", "sku": "ACCY-GENV1-AU", "kind": "generator",
          "api_type": 3, "gateways": [102]},
    202: {"name": "Smart Circuits", "sku": "ACCY-SCV1-US", "kind": "smart_circuits",
          "api_type": 4, "gateways": [100, 101], "vendor_fit": "aGate X 1.0/1.1",
          "note": "pre-assembled smart circuit; does not support aPower S"},
    # DISCREPANCY: FWHAI lists this as compatible with 102 (AU), but the vendor
    # document scopes SCV2 to "aGate X 1.3/1.3.1". Recorded, not silently corrected —
    # the vendor document covers no AU hardware, so neither source settles it.
    204: {"name": "Smart Circuits", "sku": "ACCY-SCV2-US", "kind": "smart_circuits",
          "api_type": 4, "gateways": [102, 103, 104], "vendor_fit": "aGate X 1.3/1.3.1",
          "note": "FWHAI lists AU gateway 102; vendor doc scopes SCV2 to 1.3/1.3.1"},
    # DISCOVER_IMPLEMENTATION_PLAN.md:102 ("AU SC (302) has no V2L port") refers to
    # this row — 302 is the FWHAI id, not a FranklinWH one.
    # DISCREPANCY (#849): FWHAI says no V2L, but on 2026-11-26 the official app offered V2L
    # on the AU reference gateway and installing it set v2LModeEnable 1. One site, and the
    # V2L may come from the generator module (below), so neither source settles it.
    302: {"name": "Smart Circuits", "sku": "ACCY-SCV1-AU", "kind": "smart_circuits",
          "api_type": 4, "gateways": [102], "v2l": False,
          "v2l_conflict": "FWHAI: no V2L. The FranklinWH app offered V2L on the AU reference "
                          "gateway (SyHdVersion 102) on 2026-11-26, and installing it set "
                          "v2LModeEnable 1 (one site)."},
    251: {"name": "aPbox", "sku": "ACCY-RCV1-US", "kind": "apbox",
          "api_type": None, "gateways": "all"},
    252: {"name": "Split-CT", "sku": "ACCY-CT200V1-US", "kind": "split_ct",
          "api_type": None, "gateways": "all", "vendor_fit": "aGate X 1.0/1.1"},
    253: {"name": "aHub", "sku": "ACCY-AHUBV1-US", "kind": "ahub",
          "api_type": None, "gateways": "all",
          "note": "no data on what an aHub reports (owner 2026-11-27); left as listed"},
    254: {"name": "Meter Adapter Controller", "sku": "MAC-R1V1-US", "kind": "mac1",
          "api_type": None, "gateways": "all"},
}

#: Accessories known only from the owner's statement, with no FWHAI id or SKU (#849). Not
#: given an id: one is not invented. One site is a candidate, not a fact.
OWNER_STATED_ACCESSORIES: tuple[dict[str, Any], ...] = (
    {"name": "Generator Module (V2, V2L-capable)", "sku": None, "kind": "generator",
     "api_type": 3, "gateways": [102], "v2l": True,
     "source": "owner 2026-11-27; one site (the AU reference aGate, SyHdVersion 102)",
     "note": "With V2L installed the generator is unavailable (v2LModeEnable 1, genEn 0). "
             "The exclusion belongs to this module version, not to the original aGate X V2L "
             "support."},
)

#: Accessories in the vendor document that FWHAI's table does not carry. Listed for
#: completeness of the parts catalogue; none are software-visible.
VENDOR_ONLY_ACCESSORIES: tuple[dict[str, Any], ...] = (
    {"name": "Split CT Kit", "sku": "ACCY-CT200V2-US", "vendor_fit": "aGate X 1.3/1.3.1"},
    {"name": "Backup Expansion Lug Kit", "sku": "ACCY-BLV2-US",
     "vendor_fit": "aGate X 1.3/1.3.1"},
    {"name": "Main Load Relay", "sku": "ACCY-MRV2-US", "vendor_fit": "aGate X 1.3/1.3.1"},
    {"name": "Inner Panel", "sku": "ACCY-IPV1-US", "vendor_fit": "aGate X 1.3/1.3.1"},
    {"name": "Floor Mounting Bracket", "sku": "ACCY-FMBV2-US",
     "vendor_fit": "aPower 2, aPower S"},
)

#: Fleet limits from the vendor document — relevant to multi-aPower sites.
FLEET_LIMITS: dict[str, dict[str, Any]] = {
    "aGate X 1.0/1.1": {"max_apowers": 15,
                        "note": "max 8 when mixing aPower X with aPower 2"},
    "aGate X 1.3/1.3.1": {"max_apowers": 15, "max_apower_s": 8},
    "MAC 1": {"max_apowers": 4},
}


def _cloud_agate(gid: int) -> dict[str, Any] | None:
    """The aGate row from franklinwh-cloud's device catalogue (0.6.5+ ships it), or
    ``None`` when the optional library or the id is missing."""
    try:
        from franklinwh_cloud.discovery import get_catalog
        cat = get_catalog()
    except Exception:  # noqa: BLE001 - optional extra; fall back to GATEWAYS
        return None
    row = (cat.get("agate_models") or {}).get(str(gid))
    if not row:
        return None
    country = ((cat.get("countries") or {}).get(str(row.get("country_id"))) or {}).get("code")
    return {"model": row.get("model"), "sku": row.get("sku"), "country": country}


def gateway(sy_hd_version: Any) -> dict[str, Any] | None:
    """Look up a gateway model. Unknown ids return ``None`` — never a guess.

    Model, SKU and country come from franklinwh-cloud's catalogue when it is installed,
    so a new aGate model is named as soon as the library knows it. ``amps``,
    ``circuits`` and ``vendor_model`` are not in the catalogue and stay in GATEWAYS."""
    try:
        gid = int(sy_hd_version)
    except (TypeError, ValueError):
        return None
    local = GATEWAYS.get(gid)
    cloud = _cloud_agate(gid)
    if cloud is None:
        return local
    return {**{"amps": None, "circuits": None, "vendor_model": None}, **(local or {}),
            **{k: v for k, v in cloud.items() if v is not None}}


def compatible(sy_hd_version: Any, kind: str | None = None) -> list[dict[str, Any]]:
    """Accessories this gateway model can take, optionally filtered by kind."""
    try:
        gid = int(sy_hd_version)
    except (TypeError, ValueError):
        return []
    out = []
    rows = [(aid, a, False) for aid, a in ACCESSORIES.items()]
    rows += [(None, a, True) for a in OWNER_STATED_ACCESSORIES]
    for aid, a, owner in rows:
        gws = a["gateways"]
        if gws != "all" and gid not in gws:
            continue
        if kind and a["kind"] != kind:
            continue
        out.append({"id": aid, **a, "owner_stated": owner})
    # FWHAI rows by id, then the owner-stated ones (no id)
    return sorted(out, key=lambda a: (a["id"] is None, a["id"] or 0))


def describe(manifest: dict | None) -> dict[str, Any]:
    """Identify the gateway from a 1101 login manifest."""
    m = manifest or {}
    ver = m.get("SyHdVersion")
    info = gateway(ver)
    return {
        "sy_hd_version": ver,
        "known": info is not None,
        "model": (info or {}).get("model"),
        "vendor_model": (info or {}).get("vendor_model"),
        "sku": (info or {}).get("sku"),
        "country": (info or {}).get("country"),
        "rated_amps": (info or {}).get("amps"),
        "expected_circuits": (info or {}).get("circuits"),
        "compatible_accessories": compatible(ver),
        "firmware": {k: m[k] for k in ("IBG_VER", "APP_VER", "AWS_VER", "protocolVer")
                     if k in m},
        "serial": m.get("IBG_SN"),
    }


#: aPower model specs (usable/rated kWh + continuous kW), from datasheets, keyed by family
#: (the catalogue's ``name``). The model itself is read: see :func:`apower` (#496).
#: See FEAT-DEVICE-CAPABILITIES. Values are per UNIT. Owner-provided where noted.
APOWER_SPECS: dict[str, dict[str, Any]] = {
    "aPower X":  {"usable_kwh": 13.6, "rated_kwh": 15.0, "charge_kw": 5.0,  "discharge_kw": 5.0,  "has_mppt": False},
    "aPower 2":  {"usable_kwh": 16.0, "rated_kwh": 16.0, "charge_kw": 10.0, "discharge_kw": 10.0, "has_mppt": False},
    "aPower S":  {"usable_kwh": 15.0, "rated_kwh": 15.0, "charge_kw": 8.0,  "discharge_kw": 10.0, "has_mppt": True},
}


def apower(code: Any) -> dict[str, Any] | None:
    """One aPower's model from its Direct Connect ``PE_HW_VER`` code, via franklinwh-cloud's
    ``apower_models`` catalogue (code 2 = aPower X-01-AU, measured on the reference site).
    ``None`` when the code or the optional library is missing — never a guess."""
    try:
        key = str(int(code))
        from franklinwh_cloud.discovery import get_catalog
        cat = get_catalog()
    except Exception:  # noqa: BLE001 - no code, or the optional extra isn't installed
        return None
    row = (cat.get("apower_models") or {}).get(key)
    if not row:
        return None
    country = ((cat.get("countries") or {}).get(str(row.get("country_id"))) or {}).get("code")
    return {"code": int(key), "model": row.get("model"), "family": row.get("name"),
            "sku": row.get("sku"), "country": country, "has_mppt": bool(row.get("has_mppt"))}


def apowers(manifest: dict | None) -> list[dict[str, Any] | None]:
    """Every aPower in a 1101 login manifest, in unit order (``PE_HW_VER``, one code each)."""
    codes = (manifest or {}).get("PE_HW_VER")
    return [apower(c) for c in codes] if isinstance(codes, list) else []


def apower_specs() -> list[dict[str, Any]]:
    """The aPower model spec table as a list (for the Settings picker)."""
    return [{"model": k, **v} for k, v in APOWER_SPECS.items()]
