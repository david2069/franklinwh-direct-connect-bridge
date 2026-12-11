"""Home Assistant entity definitions + discovery-payload builders (pure functions).

One JSON state topic per device; each sensor's discovery config uses a value_template to
pull its field. Availability is a separate topic driven by the health round-trip / LWT.
"""

from __future__ import annotations

from typing import Any

from . import identity

# The manufacturer as the Modbus Bridge publishes it, so the two bridges' HA devices
# read the same (#140). Display only — not part of any identifier.
MANUFACTURER = "FranklinWH Technologies Co., Ltd"

# key -> HA sensor descriptor. `key` is both the state-JSON field and the discovery id.
ENTITIES: list[dict[str, Any]] = [
    {"key": "soc", "name": "State of Charge", "unit": "%", "device_class": "battery", "state_class": "measurement", "group": "core"},
    {"key": "grid_w", "name": "Grid Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
    {"key": "solar_w", "name": "Solar Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
    {"key": "battery_w", "name": "Battery Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
    {"key": "load_w", "name": "Load Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
    # The home-load forecast (#713, hems): this hour's kW, with HAEO's 30-minute ``forecast``
    # series as an attribute, on its own topic, published every half hour (not each poll).
    # No state_class: a forecast is not a measurement for HA's statistics.
    {"key": "load_forecast", "name": "Load Forecast", "unit": "kW", "device_class": "power",
     "state_class": None, "group": "power", "topic": "load_forecast",
     "attributes": "{{ {'forecast': value_json.forecast, 'method': value_json.method} | tojson }}",
     "value_key": "kw"},
    # The FranklinWH TOU schedule (#421, #656): worked out each minute from the bridge's
    # latest copy of it (cloud_tou), so no cloud read; published while the cloud is set up
    # for this gateway. Rates in the local currency per kWh (assumed, please confirm).
    {"key": "tou_schedule", "tou_only": True, "name": "TOU Schedule", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "tou", "source": "cloud",
     "value_key": "schedule",
     "attributes": "{{ {'utility': value_json.utility, 'cloud_updated': value_json.cloud_updated,"
                   " 'checked': value_json.checked, 'rate_unit': value_json.rate_unit,"
                   " 'today': value_json.today} | tojson }}"},
    {"key": "tou_dispatch_now", "tou_only": True, "name": "TOU Dispatch Now", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "tou", "source": "cloud",
     "value_key": "dispatch_now",
     "attributes": "{{ {'start': value_json.dispatch_now_start,"
                   " 'end': value_json.dispatch_now_end} | tojson }}"},
    {"key": "tou_dispatch_next", "tou_only": True, "name": "TOU Dispatch Next", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "tou", "source": "cloud",
     "value_key": "dispatch_next",
     "attributes": "{{ {'start': value_json.dispatch_next_start,"
                   " 'end': value_json.dispatch_next_end} | tojson }}"},
    # Round 3 (owner 2026-12-05): from the same copy as TOU Dispatch Now and Next. Minutes
    # until the dispatch changes, and when the next one starts and ends. Unavailable while
    # unknown (no block now, or no change ahead in the copy).
    {"key": "tou_dispatch_remaining", "tou_only": True, "name": "TOU Dispatch Remaining", "unit": "min",
     "device_class": "duration", "state_class": None, "group": "core", "topic": "tou",
     "source": "cloud", "value_key": "dispatch_remaining_min",
     "available_key": "dispatch_remaining_min"},
    {"key": "tou_dispatch_next_start", "tou_only": True, "name": "TOU Dispatch Next Start", "unit": None,
     "device_class": "timestamp", "state_class": None, "group": "core", "topic": "tou",
     "source": "cloud", "value_key": "dispatch_next_start",
     "available_key": "dispatch_next_start"},
    {"key": "tou_dispatch_next_end", "tou_only": True, "name": "TOU Dispatch Next End", "unit": None,
     "device_class": "timestamp", "state_class": None, "group": "core", "topic": "tou",
     "source": "cloud", "value_key": "dispatch_next_end",
     "available_key": "dispatch_next_end"},
    {"key": "tou_tariff_now", "name": "TOU Tariff Now", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "tou", "source": "cloud",
     "value_key": "tariff_now",
     "attributes": "{{ {'buy': value_json.tariff_now_buy, 'sell': value_json.tariff_now_sell,"
                   " 'start': value_json.tariff_now_start, 'end': value_json.tariff_now_end,"
                   " 'rate_unit': value_json.rate_unit} | tojson }}"},
    {"key": "tou_tariff_next", "name": "TOU Tariff Next", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "tou", "source": "cloud",
     "value_key": "tariff_next",
     "attributes": "{{ {'buy': value_json.tariff_next_buy, 'sell': value_json.tariff_next_sell,"
                   " 'start': value_json.tariff_next_start,"
                   " 'rate_unit': value_json.rate_unit} | tojson }}"},
    # The price now (owner 2026-12-05): the Prices tab's prices (dynamic_price.ha_payload),
    # in the configured currency per kWh, on their own topic, every minute. Import is what
    # you pay per kWh imported, export what you are paid per kWh exported; either can be
    # negative (the reverse), and neither is ever flipped. Unavailable while unknown, never 0.
    {"key": "import_price_now", "name": "Import Price Now", "unit": None, "device_class": None,
     "state_class": "measurement", "group": "core", "topic": "prices", "source": "bridge",
     "value_key": "import_price", "available_key": "import_price", "unit_from": "price_unit",
     "attributes": "{{ {'source': value_json.source, 'tariff_type': value_json.tariff_type,"
                   " 'currency': value_json.currency} | tojson }}"},
    {"key": "export_price_now", "name": "Export Price Now", "unit": None, "device_class": None,
     "state_class": "measurement", "group": "core", "topic": "prices", "source": "bridge",
     "value_key": "export_price", "available_key": "export_price", "unit_from": "price_unit",
     "attributes": "{{ {'source': value_json.source, 'tariff_type': value_json.tariff_type,"
                   " 'currency': value_json.currency} | tojson }}"},
    {"key": "tariff_type", "name": "Tariff Type", "unit": None, "device_class": "enum",
     "state_class": None, "group": "core", "topic": "prices", "source": "bridge",
     "value_key": "tariff_type", "available_key": "tariff_type",
     "options": ["TOU", "Dynamic", "Flat", "Tiered"]},
    # Smart Dispatch (owner 2026-12-05), published only once it is set up for the gateway
    # (its answers saved, smart_dispatch.set_up): Auto, the plan's next action and when, and
    # today's import cost and export credit so far from billing. Every 5 minutes.
    {"key": "smart_dispatch_auto", "name": "Smart Dispatch Auto", "ha_type": "binary_sensor",
     "unit": None, "device_class": None, "state_class": None, "group": "core",
     "topic": "smart_dispatch", "source": "bridge", "feature": "smart_dispatch",
     "value_key": "auto", "attributes": "{{ {'mode': value_json.auto_mode} | tojson }}"},
    {"key": "next_dispatch_action", "name": "Next Dispatch Action", "unit": None,
     "device_class": None, "state_class": None, "group": "core", "topic": "smart_dispatch",
     "source": "bridge", "feature": "smart_dispatch", "value_key": "next_action",
     "available_key": "next_action",
     "attributes": "{{ {'now': value_json.now_action, 'until': value_json.now_until,"
                   " 'target_soc_pct': value_json.next_target_soc_pct,"
                   " 'reason': value_json.next_reason} | tojson }}"},
    {"key": "next_dispatch_time", "name": "Next Dispatch Time", "unit": None,
     "device_class": "timestamp", "state_class": None, "group": "core",
     "topic": "smart_dispatch", "source": "bridge", "feature": "smart_dispatch",
     "value_key": "next_time", "available_key": "next_time"},
    {"key": "cost_today", "name": "Cost Today", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "smart_dispatch", "source": "bridge",
     "feature": "smart_dispatch", "value_key": "cost_today", "available_key": "cost_today",
     "unit_from": "currency"},
    {"key": "credit_today", "name": "Credit Today", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "smart_dispatch", "source": "bridge",
     "feature": "smart_dispatch", "value_key": "credit_today", "available_key": "credit_today",
     "unit_from": "currency"},
    # The FranklinWH app's messages and Storm Hedge (#1047), from the cloud watcher
    # (cloud_messages): on their own topic, while the cloud is set up for this gateway.
    {"key": "storm_hedge_active", "name": "Storm Hedge Active", "ha_type": "binary_sensor",
     "unit": None, "device_class": None, "state_class": None, "group": "core",
     "topic": "franklinwh_app", "source": "cloud", "value_key": "storm_active"},
    {"key": "last_franklinwh_message", "name": "Last FranklinWH Message", "unit": None,
     "device_class": None, "state_class": None, "group": "core", "topic": "franklinwh_app",
     "source": "cloud", "value_key": "last_message",
     "attributes": "{{ {'time': value_json.time, 'type': value_json.type,"
                   " 'category': value_json.category,"
                   " 'content': value_json.content} | tojson }}"},
    # How many app messages the bridge holds for this aGate (#1047, owner 2026-12-05): a
    # plain count, not total_increasing, since old ones are dropped past the cap.
    {"key": "franklinwh_app_messages", "name": "FranklinWH App Messages", "unit": None,
     "device_class": None, "state_class": None, "group": "core", "topic": "franklinwh_app",
     "source": "cloud", "value_key": "message_count",
     "attributes": "{{ {'new_since_start': value_json.new_since_start} | tojson }}"},
    # Last Command and its result (owner 2026-12-05): what was last sent to this aGate, by
    # Home Assistant, the web UI or the scheduler, and what came of it (command_feedback).
    # The result is a short sentence; ``result`` is sent/accepted/confirmed/refused/failed.
    {"key": "last_command", "name": "Last Command", "unit": None, "device_class": None,
     "state_class": None, "group": "core", "topic": "last_command", "source": "bridge",
     "value_key": "command",
     "attributes": "{{ {'time': value_json.time, 'source': value_json.source} | tojson }}"},
    {"key": "last_command_result", "name": "Last Command Result", "unit": None,
     "device_class": None, "state_class": None, "group": "core", "topic": "last_command",
     "source": "bridge", "value_key": "message",
     "attributes": "{{ {'result': value_json.result, 'detail': value_json.detail,"
                   " 'time': value_json.result_time} | tojson }}"},
    {"key": "generator_w", "name": "Generator Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
    {"key": "mode", "name": "Operating Mode", "unit": None, "device_class": None, "state_class": None, "group": "core"},
    {"key": "latency_ms", "name": "Round-trip Latency", "unit": "ms", "device_class": None, "state_class": "measurement", "group": "diagnostic"},
    # Daily energy counters — all five come from the same 1301 payload the poll
    # already fetches, so these cost nothing extra and feed the HA energy dashboard.
    {"key": "solar_today_kwh", "name": "Solar Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "grid_import_today_kwh", "name": "Grid Import Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "grid_export_today_kwh", "name": "Grid Export Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "battery_charge_today_kwh", "name": "Battery Charged Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "battery_discharge_today_kwh", "name": "Battery Discharged Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "load_today_kwh", "name": "Home Load Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "ambient_temp_c", "name": "Ambient Temperature", "unit": "°C", "device_class": "temperature", "state_class": "measurement", "group": "diagnostic"},
    {"key": "run_status", "name": "Run Status", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    # The run status in words, as the FranklinWH cloud names it, except that VPP comes from the
    # 1707 programme id (9), never from run_status (docs/RUN_STATUS_AND_MODE.md).
    {"key": "run_status_desc", "name": "Run Status Description", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "battery_status", "name": "Battery State", "unit": None, "device_class": None, "state_class": None, "group": "power"},
    # aGate network (#134) — read every few minutes, not every poll. Diagnostic card.
    {"key": "net_in_use", "name": "Network In Use", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_available", "name": "Networks Available", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_write_safety", "name": "Network Write Safety", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_fallback", "name": "Network Fallback", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_wifi_signal", "name": "WiFi Signal", "unit": "%", "device_class": None, "state_class": "measurement", "group": "diagnostic"},
    {"key": "net_4g_signal", "name": "4G Signal", "unit": None, "device_class": None, "state_class": "measurement", "group": "diagnostic"},
    {"key": "net_if_eth0", "name": "Ethernet 0", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_if_eth1", "name": "Ethernet 1", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_if_wifi", "name": "WiFi Link", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_if_4g", "name": "4G Link", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_cloud", "name": "Cloud Connection", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_cloud_endpoint", "name": "Cloud Endpoint", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "net_cloud_via", "name": "Cloud Connection Via", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    # From reads every poll already makes (#386 batch 1). Slugs follow the Modbus Bridge
    # where it has the entity, else FWHAI.
    {"key": "status_grid_status", "name": "Grid Status", "unit": None, "device_class": "enum", "state_class": None, "group": "core",
     "options": ["Connected", "SimulatedOffGrid", "Outage", "OffGrid"]},
    {"key": "active_reserve_pct", "name": "Active Reserve SoC", "unit": "%", "device_class": None, "state_class": "measurement", "group": "core"},
    {"key": "device_firmware", "name": "Firmware Version", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    # 1707 gridLineVol / gridFreq, read every poll (#386). The Modbus Bridge's slugs.
    {"key": "grid_voltage_v", "name": "Grid Voltage", "unit": "V", "device_class": "voltage", "state_class": "measurement", "group": "power"},
    {"key": "grid_frequency_hz", "name": "Grid Frequency", "unit": "Hz", "device_class": "frequency", "state_class": "measurement", "group": "power"},
    # 1707 relays. Named as the Solar tab names them: which physical relay FWHAI's cloud
    # "Grid Relay 1" is has not been checked, so its slugs are not borrowed.
    {"key": "relay_main1", "name": "Main Relay 1", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic"},
    {"key": "relay_main2", "name": "Main Relay 2", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic"},
    {"key": "relay_grid2", "name": "Grid Relay 2", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic"},
    {"key": "relay_black_start", "name": "Black Start Relay", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic"},
    # #704: readings the bridge already has. VPP and off-grid from every poll; the reason
    # and minutes only while off-grid (the scheduler's grid.offgrid_reason / _min).
    {"key": "status_vpp", "name": "VPP Active", "ha_type": "binary_sensor", "unit": None, "device_class": None, "state_class": None, "group": "core"},
    {"key": "offgrid_reason", "name": "Off-Grid Reason", "unit": None, "device_class": None, "state_class": None, "group": "core"},
    {"key": "offgrid_min", "name": "Off-Grid Duration", "unit": "min", "device_class": "duration", "state_class": "measurement", "group": "core"},
    {"key": "generator_today_kwh", "name": "Generator Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    # Smart circuits, V2L and the generator from the 60 s device read (#700). All three
    # circuits, as the Smart Circuit 1-3 switches are; a circuit not read is unknown.
    *[e for n in (1, 2, 3) for e in (
        {"key": f"circuit_{n}_power_w", "name": f"Smart Circuit {n} Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
        {"key": f"circuit_{n}_today_kwh", "name": f"Smart Circuit {n} Energy Today", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    )],
    {"key": "v2l_power_w", "name": "V2L Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "power"},
    {"key": "v2l_export_kwh", "name": "V2L Export Energy", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "v2l_import_kwh", "name": "V2L Import Energy", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "group": "energy"},
    {"key": "generator_state", "name": "Generator State", "unit": None, "device_class": None, "state_class": None, "group": "power"},
    {"key": "generator_enabled", "name": "Generator Enabled", "ha_type": "binary_sensor", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    # The gateway's alarms as System view lists them: the devices' own and the bridge's
    # open alerts for it.
    {"key": "active_alarms", "name": "Active Alarms", "unit": None, "device_class": None, "state_class": "measurement", "group": "diagnostic"},
    # #1030: read-only readings Direct Connect can add (owner 2026-12-04). The Emergency
    # Backup reserve from the 1726 mode list every poll already reads (scheduling_type 3).
    {"key": "reserve_backup_pct", "name": "Emergency Backup Reserve SoC", "unit": "%", "device_class": None, "state_class": "measurement", "group": "core"},
    # 1723 offgridSoc, read every poll: what Control → Off-grid calls Reconnect SoC. The
    # off_grid switch shows only offgridSet.
    {"key": "offgrid_reconnect_soc", "name": "Off-grid Reconnect SoC", "unit": "%", "device_class": None, "state_class": "measurement", "group": "core"},
    # 1701 grid power-plane limits, read every SLOW_READS_EVERY_S: W, or "Unlimited" for
    # -1, as the Grid tab shows them. gridImportLimit only on firmware that reports it.
    {"key": "grid_soft_limit", "name": "Grid Soft Limit", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "grid_hard_limit", "name": "Grid Hard Limit", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "grid_import_limit", "name": "Grid Import Limit", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "grid_export_enabled", "name": "Grid Export Enabled", "ha_type": "binary_sensor", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "pcs_discharge_enabled", "name": "PCS Discharge Enabled", "ha_type": "binary_sensor", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    # 1709 genRelayOpen, read with the 1701 limits. Raw 1 is ON, as for the 1707 relays.
    {"key": "relay_generator", "name": "Generator Relay", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic"},
    # The login manifest (1101) every poll already reads.
    {"key": "serial_number", "name": "Serial Number", "unit": None, "device_class": None, "state_class": None, "group": "diagnostic"},
    {"key": "apower_count", "name": "aPower Count", "unit": None, "device_class": None, "state_class": "measurement", "group": "diagnostic"},
    # Each aPower from the 60 s device read's 1705 battery_cells, by its 1105 id, as the
    # Battery tab names it (aPower 1, aPower 2 …). Published only for the ids the gateway
    # lists (apower_skip). Current is its size, as System view shows it: which way it
    # flows is not established from currGrp's sign.
    *[e for n in range(1, 16) for e in (
        # 1705 batSoc, the same read (owner 2026-12-05).
        {"key": f"apower_{n}_soc_pct", "name": f"aPower {n} SoC", "unit": "%", "device_class": "battery", "state_class": "measurement", "group": "core", "apower": n},
        {"key": f"apower_{n}_soh_pct", "name": f"aPower {n} SoH", "unit": "%", "device_class": None, "state_class": "measurement", "group": "diagnostic", "apower": n},
        {"key": f"apower_{n}_temp_max_c", "name": f"aPower {n} Max Cell Temperature", "unit": "°C", "device_class": "temperature", "state_class": "measurement", "group": "diagnostic", "apower": n},
        {"key": f"apower_{n}_temp_min_c", "name": f"aPower {n} Min Cell Temperature", "unit": "°C", "device_class": "temperature", "state_class": "measurement", "group": "diagnostic", "apower": n},
        {"key": f"apower_{n}_voltage_v", "name": f"aPower {n} Voltage", "unit": "V", "device_class": "voltage", "state_class": "measurement", "group": "diagnostic", "apower": n},
        {"key": f"apower_{n}_current_a", "name": f"aPower {n} Current", "unit": "A", "device_class": "current", "state_class": "measurement", "group": "diagnostic", "apower": n},
    )],
    # This bridge's Modbus client: the ratings it reads (SunSpec 702, cached an hour) and
    # the force it holds. Published only while the client is on.
    {"key": "max_charge_w", "name": "Max Charge Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "diagnostic", "source": "modbus"},
    {"key": "max_discharge_w", "name": "Max Discharge Power", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "diagnostic", "source": "modbus"},
    {"key": "force_result", "name": "Battery Command Result", "unit": None, "device_class": None, "state_class": None, "group": "core", "source": "modbus"},
    {"key": "force_elapsed_s", "name": "Battery Command Elapsed", "unit": "s", "device_class": "duration", "state_class": "measurement", "group": "core", "source": "modbus"},
    {"key": "force_setpoint_w", "name": "Battery Command Setpoint", "unit": "W", "device_class": "power", "state_class": "measurement", "group": "core", "source": "modbus"},
    # ── Round 3 (owner 2026-12-05, from the FWHAI comparison) ──────────────────────────
    # Which way the power goes, from each poll's four readings, split as the Energy Flow
    # view splits them (energy_flow.split_sample). Unavailable while one is unknown.
    *[{"key": k, "name": n, "unit": "W", "device_class": "power", "state_class": "measurement",
       "group": "power", "available_key": k}
      for k, n in (("grid_to_battery_w", "Grid Charging Battery"),
                   ("solar_to_battery_w", "Solar Charging Battery"),
                   ("solar_to_grid_w", "Solar Export to Grid"),
                   ("battery_to_grid_w", "Battery Export to Grid"))],
    # The usable capacity System Setup has (aPower count × the model's usable kWh,
    # system_setup.cached_capacity_kwh) and how much of it the SoC holds. Unavailable
    # while the model or the aPowers are unknown.
    {"key": "available_capacity_kwh", "name": "Available Capacity", "unit": "kWh",
     "device_class": "energy_storage", "state_class": "measurement", "group": "core",
     "available_key": "available_capacity_kwh"},
    {"key": "total_capacity_kwh", "name": "Total Capacity", "unit": "kWh",
     "device_class": "energy_storage", "state_class": "measurement", "group": "diagnostic",
     "available_key": "total_capacity_kwh"},
    # The aGate's timezone (site_time): the site's zone name when it agrees with the
    # aGate's clock, else the aGate's offset ("UTC+11:00").
    {"key": "site_timezone", "name": "Site Timezone", "unit": None, "device_class": None,
     "state_class": None, "group": "diagnostic", "available_key": "site_timezone",
     "attributes": "{{ {'utc_offset': value_json.site_utc_offset} | tojson }}"},
    # 1707 solarRelayStatus and pvRelay2, the aGate's two AC solar inputs' relays (the
    # Solar tab's), from the read every poll makes. Raw 1 is ON, as for the other relays.
    # The aPowerBox relay (cloud 211 BFPVApboxRelay) is not in any local reply: not here.
    {"key": "relay_solar_pv1", "name": "Solar PV Relay 1", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic", "available_key": "relay_solar_pv1"},
    {"key": "relay_solar_pv2", "name": "Solar PV Relay 2", "ha_type": "binary_sensor", "unit": None, "device_class": "power", "state_class": None, "group": "diagnostic", "available_key": "relay_solar_pv2"},
    # aPower S MPPT and remote solar: the cloud only (franklinwh-cloud get_stats runtimeData,
    # read by the cloud status pass), so on their own topic. MPPT only for an aPower S
    # (System Setup's model, devicedb has_mppt); remote solar only where System Setup's solar
    # type is remote. The library gives kW; published in W like the other power sensors.
    {"key": "mppt_active_power_w", "name": "MPPT Active Power", "unit": "W", "device_class": "power",
     "state_class": "measurement", "group": "power", "topic": "cloud_solar", "source": "cloud",
     "requires": "mppt", "value_key": "mppt_active_power_w", "available_key": "mppt_active_power_w"},
    {"key": "mppt_total_power_w", "name": "MPPT Total Power", "unit": "W", "device_class": "power",
     "state_class": "measurement", "group": "power", "topic": "cloud_solar", "source": "cloud",
     "requires": "mppt", "value_key": "mppt_total_power_w", "available_key": "mppt_total_power_w"},
    {"key": "mppt_status", "name": "MPPT Status", "unit": None, "device_class": None,
     "state_class": None, "group": "diagnostic", "topic": "cloud_solar", "source": "cloud",
     "requires": "mppt", "value_key": "mppt_status", "available_key": "mppt_status"},
    # No "DC Solar Enabled" / "MPPT Export Enabled" yet: franklinwh-cloud get_stats reads
    # mpptEnFlag / mpptExportEn from runtimeData instead of solarHaveVo and coerces null to
    # False / 0, so a real aPower S would show OFF (reported to fwh-cloud-mba, 2026-12-05).
    {"key": "remote_solar_pv1_w", "name": "Remote Solar PV1", "unit": "W", "device_class": "power",
     "state_class": "measurement", "group": "power", "topic": "cloud_solar", "source": "cloud",
     "requires": "remote_solar", "value_key": "remote_solar_pv1_w",
     "available_key": "remote_solar_pv1_w"},
    {"key": "remote_solar_pv2_w", "name": "Remote Solar PV2", "unit": "W", "device_class": "power",
     "state_class": "measurement", "group": "power", "topic": "cloud_solar", "source": "cloud",
     "requires": "remote_solar", "value_key": "remote_solar_pv2_w",
     "available_key": "remote_solar_pv2_w"},
]

#: Scheduler device sensor (scheduler.device_snapshot, #698) -> its HA state key (#704).
DEVICE_KEYS = {
    **{f"circuit.{n}.power_w": f"circuit_{n}_power_w" for n in (1, 2, 3)},
    **{f"circuit.{n}.today_kwh": f"circuit_{n}_today_kwh" for n in (1, 2, 3)},
    "v2l.power_w": "v2l_power_w",
    "v2l.export_kwh": "v2l_export_kwh",
    "v2l.import_kwh": "v2l_import_kwh",
    "generator.state_desc": "generator_state",
}

#: 1707 field -> relay entity key. raw 1 is FranklinWH's "OPEN", which is conducting
#: (solar.py _relay; mainRelay1Status read 0 through a real island, docs/OFFGRID_DESIGN.md).
RELAY_KEYS = {"mainRelay1Status": "relay_main1", "mainRelay2Status": "relay_main2",
              "gridRelay2": "relay_grid2", "blackStartRelay": "relay_black_start"}
#: ...and the aGate's AC solar inputs' relays (round 3): in the state as null while not read,
#: so Home Assistant shows them unavailable.
SOLAR_RELAY_KEYS = {"solarRelayStatus": "relay_solar_pv1", "pvRelay2": "relay_solar_pv2"}

#: The power-flow sensors (round 3) -> their energy_flow.split_sample arc.
FLOW_KEYS = {"grid_to_battery_w": "grid_to_battery", "solar_to_battery_w": "solar_to_battery",
             "solar_to_grid_w": "solar_to_grid", "battery_to_grid_w": "battery_to_grid"}

#: off_grid_kind (client._off_grid_kind) -> Grid Status. FWHAI's values. "Outage" means
#: islanded with no request we know about; a real outage has not been measured yet
#: (docs/OFFGRID_DESIGN.md §3). "OffGrid" is islanded when 1723 could not be read.
GRID_STATUS = {"simulated": "SimulatedOffGrid", "outage": "Outage", None: "OffGrid"}

#: The three operating work modes the bridge can switch to. HA shows these names; the
#: bridge maps the chosen one to the stable `scheduling_type` alias, never to the
#: site-specific programme id or the tariff name. The select offers the modes the aGate's
#: mode list (1726) names, in the app's order (mode_options); these three only until the
#: list has been read. A listed mode without an alias (Smart Energy Dispatch) is offered
#: and refused when chosen (publish.handle_command).
MODE_OPTIONS = ["Time-of-Use", "Self-Consumption", "Emergency Backup"]
MODE_ALIAS = {"Time-of-Use": "tou", "Self-Consumption": "self",
              "Emergency Backup": "backup"}

#: WRITABLE entities. Only hardware-verified writes appear here — an HA control
#: that silently does nothing is worse than no control. Smart-circuit schedules are
#: deliberately absent: the gateway discards them. Reserve SoC is here only because it
#: is written through the cloud (C2), where it sticks.
CONTROLS: list[dict[str, Any]] = [
    {"key": "operating_mode", "name": "Operating Mode", "ha_type": "select",
     "options": MODE_OPTIONS, "state_key": "mode"},
    {"key": "smart_circuit_1", "name": "Smart Circuit 1", "ha_type": "switch",
     "state_key": "circuit_1_on", "circuit": 1},
    {"key": "smart_circuit_2", "name": "Smart Circuit 2", "ha_type": "switch",
     "state_key": "circuit_2_on", "circuit": 2},
    {"key": "smart_circuit_3", "name": "Smart Circuit 3", "ha_type": "switch",
     "state_key": "circuit_3_on", "circuit": 3},
    # Reserve SoC per mode (C2, docs/MQTT_CONTROLS_PLAN.md). The aGate discards a local
    # reserve write, so these write through the cloud provider and are published only
    # when it is set up for this gateway. Their state is the local 1726 read every poll
    # already makes. Names follow the Modbus Bridge's. No Emergency Backup number: that
    # mode's reserve is fixed at 100 % and can't be changed, so a control would do nothing.
    {"key": "reserve_soc_tou", "name": "TOU Reserve SoC", "ha_type": "number",
     "state_key": "reserve_tou_pct", "reserve_mode": "tou", "source": "cloud"},
    {"key": "reserve_soc_self", "name": "Self-Consumption Reserve SoC", "ha_type": "number",
     "state_key": "reserve_self_pct", "reserve_mode": "self", "source": "cloud"},
    # Go off-grid / reconnect (1723), as Control → Off-grid does, without its confirm step
    # (owner, 2026-11-03). State is 1723 offgridSet, what was REQUESTED: an outage islands
    # the house with the switch off, and Grid Status says which it is.
    {"key": "off_grid", "name": "Go Off-Grid", "ha_type": "switch",
     "state_key": "off_grid_requested_on"},
    # Battery Command (#705): the Modbus Bridge's entities, names, options and ranges. They
    # run the Battery tab's Battery Command (battery_control: the Modbus TCP Server's
    # power setpoint, with the bridge's watchdog) and stage into its values.
    {"key": "battery_command", "name": "Battery Command", "ha_type": "select",
     "options": ["Not Active", "Force Charge", "Force Discharge", "Force Standby", "Release"],
     "state_key": "battery_command_state", "battery": True, "source": "modbus"},
    {"key": "battery_command_power", "name": "Command Power", "ha_type": "number",
     "state_key": "battery_command_power_w", "unit": "W", "device_class": "power",
     "min": 0, "max": 5000, "step": 100, "battery": True, "source": "modbus"},
    {"key": "battery_command_power_pct", "name": "Command Power %", "ha_type": "number",
     "state_key": "battery_command_power_pct", "unit": "%", "min": 0, "max": 100, "step": 5,
     "battery": True, "source": "modbus"},
    {"key": "battery_command_duration", "name": "Command Duration", "ha_type": "number",
     "state_key": "battery_command_duration_s", "unit": "s", "device_class": "duration",
     "min": 0, "max": 7200, "step": 60, "battery": True, "source": "modbus"},
    {"key": "battery_command_target_soc", "name": "Target SoC", "ha_type": "number",
     "state_key": "battery_command_target_soc", "unit": "%", "min": 0, "max": 100, "step": 5,
     "battery": True, "source": "modbus"},
    # Control Locks (owner 2026-12-05, copied from FWHAI; control_lock): config switches
    # that keep a tap from going off-grid, switching mode or dispatching the battery. Their
    # own topic, always echoing the real state (never assumed or optimistic).
    {"key": "control_lock", "name": "Control Lock", "ha_type": "switch",
     "state_key": "control_lock", "topic": "control_lock", "lock": True, "source": "bridge"},
    {"key": "lock_grid", "name": "Lock Grid Disconnect", "ha_type": "switch",
     "state_key": "lock_grid", "topic": "control_lock", "lock": True, "source": "bridge"},
    {"key": "lock_operating_mode", "name": "Lock Operating Mode", "ha_type": "switch",
     "state_key": "lock_operating_mode", "topic": "control_lock", "lock": True,
     "source": "bridge"},
    {"key": "lock_battery_dispatch", "name": "Lock Battery Dispatch", "ha_type": "switch",
     "state_key": "lock_battery_dispatch", "topic": "control_lock", "lock": True,
     "source": "bridge"},
]

#: Where each entity's value comes from, or where a control writes (#711): ``local`` the
#: aGate's Direct Connect API, ``cloud`` the FranklinWH cloud, ``modbus`` this bridge's
#: Modbus client. An entity is published only while its source is set up and active; the
#: guide's entity tables give it as the Source column. Unmarked entries are local.
SOURCES = ("local", "cloud", "modbus", "bridge")
for _e in ENTITIES + CONTROLS:
    _e.setdefault("source", "local")


#: Each entity's and control's Home Assistant icon (owner 2026-12-06): FWHAI's where the
#: entity is the same, else one picked to read at a glance, in families (prices cash-*,
#: network lan / wifi / cloud, each aPower battery-* / thermometer-*, command results
#: clipboard-check). Display only. The battery SoCs keep HA's level icon (no entry here).
#: The Smart Circuit switches' socket follows the aGate model (discovery_configs).
ICONS: dict[str, str] = {
    # Sensors
    "grid_w": "mdi:transmission-tower",
    "solar_w": "mdi:solar-power",
    "battery_w": "mdi:home-battery",
    "load_w": "mdi:home-lightning-bolt",
    "load_forecast": "mdi:chart-timeline-variant",
    "tou_schedule": "mdi:calendar-text",
    "tou_dispatch_now": "mdi:calendar-clock",
    "tou_dispatch_next": "mdi:calendar-arrow-right",
    "tou_dispatch_remaining": "mdi:timer-sand",
    "tou_dispatch_next_start": "mdi:calendar-arrow-right",
    "tou_dispatch_next_end": "mdi:calendar-arrow-left",
    "tou_tariff_now": "mdi:tag-text-outline",
    "tou_tariff_next": "mdi:tag-text-outline",
    "import_price_now": "mdi:cash-minus",
    "export_price_now": "mdi:cash-plus",
    "tariff_type": "mdi:cash-clock",
    "smart_dispatch_auto": "mdi:robot",
    "next_dispatch_action": "mdi:robot-outline",
    "next_dispatch_time": "mdi:clock-start",
    "cost_today": "mdi:cash-register",
    "credit_today": "mdi:cash-refund",
    "storm_hedge_active": "mdi:weather-lightning",
    "last_franklinwh_message": "mdi:message-text-outline",
    "franklinwh_app_messages": "mdi:message-badge-outline",
    "last_command": "mdi:console-line",
    "last_command_result": "mdi:clipboard-check-outline",
    "generator_w": "mdi:engine",
    "mode": "mdi:state-machine",
    "latency_ms": "mdi:timer-sync-outline",
    "solar_today_kwh": "mdi:solar-power-variant",
    "grid_import_today_kwh": "mdi:transmission-tower-import",
    "grid_export_today_kwh": "mdi:transmission-tower-export",
    "battery_charge_today_kwh": "mdi:battery-arrow-up",
    "battery_discharge_today_kwh": "mdi:battery-arrow-down",
    "load_today_kwh": "mdi:home-lightning-bolt-outline",
    "ambient_temp_c": "mdi:thermometer",
    "run_status": "mdi:list-status",
    "run_status_desc": "mdi:text-short",
    "battery_status": "mdi:battery-sync",
    "status_grid_status": "mdi:transmission-tower",
    "active_reserve_pct": "mdi:battery-heart-outline",
    "grid_voltage_v": "mdi:current-ac",
    "grid_frequency_hz": "mdi:sine-wave",
    "status_vpp": "mdi:home-group",
    "offgrid_reason": "mdi:transmission-tower-off",
    "offgrid_min": "mdi:timer-off-outline",
    "generator_today_kwh": "mdi:engine",
    **{f"circuit_{n}_power_w": "mdi:electric-switch" for n in (1, 2, 3)},
    **{f"circuit_{n}_today_kwh": "mdi:lightning-bolt" for n in (1, 2, 3)},
    "v2l_power_w": "mdi:car-electric",
    "v2l_export_kwh": "mdi:car-arrow-right",
    "v2l_import_kwh": "mdi:car-arrow-left",
    "generator_state": "mdi:engine",
    "reserve_backup_pct": "mdi:battery-lock",
    "offgrid_reconnect_soc": "mdi:power-plug-battery-outline",
    "force_result": "mdi:clipboard-check-outline",
    "force_elapsed_s": "mdi:timer-play-outline",
    "force_setpoint_w": "mdi:flash-outline",
    "grid_to_battery_w": "mdi:transmission-tower",
    "solar_to_battery_w": "mdi:solar-panel",
    "solar_to_grid_w": "mdi:solar-power",
    "battery_to_grid_w": "mdi:battery-arrow-up",
    "available_capacity_kwh": "mdi:battery-medium",
    "mppt_active_power_w": "mdi:solar-power",
    "mppt_total_power_w": "mdi:solar-power",
    "remote_solar_pv1_w": "mdi:solar-panel",
    "remote_solar_pv2_w": "mdi:solar-panel",
    # Diagnostic
    "net_in_use": "mdi:network",
    "net_available": "mdi:lan",
    "net_write_safety": "mdi:shield-check-outline",
    "net_fallback": "mdi:swap-horizontal-bold",
    "net_wifi_signal": "mdi:wifi",
    "net_4g_signal": "mdi:signal-cellular-3",
    "net_if_eth0": "mdi:ethernet",
    "net_if_eth1": "mdi:ethernet",
    "net_if_wifi": "mdi:access-point-network",
    "net_if_4g": "mdi:signal-4g",
    "net_cloud": "mdi:cloud-check-outline",
    "net_cloud_endpoint": "mdi:cloud-cog-outline",
    "net_cloud_via": "mdi:cloud-arrow-right-outline",
    "device_firmware": "mdi:chip",
    "relay_main1": "mdi:electric-switch",
    "relay_main2": "mdi:electric-switch",
    "relay_grid2": "mdi:electric-switch",
    "relay_black_start": "mdi:power-plug",
    "generator_enabled": "mdi:engine",
    "active_alarms": "mdi:alarm-light-outline",
    "grid_soft_limit": "mdi:speedometer-medium",
    "grid_hard_limit": "mdi:speedometer",
    "grid_import_limit": "mdi:transmission-tower-import",
    "grid_export_enabled": "mdi:transmission-tower-export",
    "pcs_discharge_enabled": "mdi:battery-arrow-down-outline",
    "relay_generator": "mdi:engine",
    "serial_number": "mdi:identifier",
    "apower_count": "mdi:battery-plus-variant",
    **{k: v for n in range(1, 16) for k, v in (
        (f"apower_{n}_soh_pct", "mdi:battery-heart-variant"),
        (f"apower_{n}_temp_max_c", "mdi:thermometer-chevron-up"),
        (f"apower_{n}_temp_min_c", "mdi:thermometer-chevron-down"),
        (f"apower_{n}_voltage_v", "mdi:alpha-v-circle-outline"),
        (f"apower_{n}_current_a", "mdi:current-dc"),
    )},
    "max_charge_w": "mdi:arrow-down-bold",
    "max_discharge_w": "mdi:arrow-up-bold",
    "total_capacity_kwh": "mdi:battery",
    "site_timezone": "mdi:map-clock",
    "relay_solar_pv1": "mdi:solar-panel",
    "relay_solar_pv2": "mdi:solar-panel-large",
    "mppt_status": "mdi:solar-power",
    # Controls
    "operating_mode": "mdi:state-machine",
    **{f"smart_circuit_{n}": "mdi:power-socket-us" for n in (1, 2, 3)},
    "reserve_soc_tou": "mdi:battery-clock",
    "reserve_soc_self": "mdi:battery-charging-50",
    "off_grid": "mdi:transmission-tower-off",
    "battery_command": "mdi:lightning-bolt",
    "battery_command_power": "mdi:flash",
    "battery_command_power_pct": "mdi:percent-circle-outline",
    "battery_command_duration": "mdi:timer-outline",
    "battery_command_target_soc": "mdi:battery-arrow-up",
    "control_lock": "mdi:shield-lock-outline",
    "lock_grid": "mdi:transmission-tower-off",
    "lock_operating_mode": "mdi:cog-off-outline",
    "lock_battery_dispatch": "mdi:battery-lock",
}
#: The Smart Circuit switches' icon on an AU aGate (model ending "-AU", devicedb).
SOCKET_ICON_AU = "mdi:power-socket-au"
for _e in ENTITIES + CONTROLS:
    if _e["key"] in ICONS:
        _e.setdefault("icon", ICONS[_e["key"]])


def source_keys(source: str) -> frozenset:
    """The keys of every entity and control that come from ``source``."""
    return frozenset(e["key"] for e in ENTITIES + CONTROLS if e["source"] == source)


def source_skip(*, cloud: bool, modbus: bool) -> frozenset:
    """The keys to leave out of discovery while the cloud or the Modbus client isn't
    active for a gateway (#711). The local API is the gateway itself: always active."""
    return ((frozenset() if cloud else source_keys("cloud"))
            | (frozenset() if modbus else source_keys("modbus")))


#: Smart Dispatch's entities: published only once it is set up for the gateway.
SMART_DISPATCH_KEYS = frozenset(e["key"] for e in ENTITIES if e.get("feature") == "smart_dispatch")


def feature_skip(*, smart_dispatch: bool) -> frozenset:
    """The keys of the bridge's own features that aren't set up for a gateway."""
    return frozenset() if smart_dispatch else SMART_DISPATCH_KEYS


#: aPower S MPPT (cloud) and remote solar (cloud): published only where the install has them.
MPPT_KEYS = frozenset(e["key"] for e in ENTITIES if e.get("requires") == "mppt")
REMOTE_SOLAR_KEYS = frozenset(e["key"] for e in ENTITIES if e.get("requires") == "remote_solar")
#: The cloud solar entities' topic and state keys.
CLOUD_SOLAR_KEYS = MPPT_KEYS | REMOTE_SOLAR_KEYS


def install_skip(*, apower_model: str | None, solar_type: str | None) -> frozenset:
    """The install-dependent keys this gateway has no hardware for, from System Setup: the
    MPPT ones unless the aPower model has an MPPT (aPower S; an unknown model has none
    until it is set), the remote solar ones unless the solar type is remote."""
    from ..devicedb import APOWER_SPECS
    mppt = bool((APOWER_SPECS.get(apower_model or "") or {}).get("has_mppt"))
    return ((frozenset() if mppt else MPPT_KEYS)
            | (frozenset() if solar_type == "remote" else REMOTE_SOLAR_KEYS))


def mode_options(summary: dict | None) -> list[str] | None:
    """The operating mode select's options: the modes the aGate's mode list (1726) names,
    in the app's order (client.modes_from_list), or None before it has been read."""
    names = [m.get("name") for m in ((summary or {}).get("mode") or {}).get("modes") or []]
    names = [n for n in names if isinstance(n, str) and n and n != "?"]
    return list(dict.fromkeys(names)) or None


def active_mode_name(summary: dict | None) -> str | None:
    """The name of the mode the aGate's mode list (1726) marks active, or None."""
    for m in ((summary or {}).get("mode") or {}).get("modes") or []:
        if m.get("active") and isinstance(m.get("name"), str):
            return m["name"]
    return None


def tou_mode_active(summary: dict | None) -> bool | None:
    """Whether the mode the aGate's mode list (1726) marks active is Time-of-Use
    (scheduling type 1), or None while no mode is marked active (#1165)."""
    for m in ((summary or {}).get("mode") or {}).get("modes") or []:
        if m.get("active"):
            return m.get("workmode") == 1
    return None


#: The Battery Command entities (#705). A mock has no Modbus TCP Server, so none for it.
BATTERY_KEYS = frozenset(c["key"] for c in CONTROLS if c.get("battery"))

#: The reserve controls, left out of discovery unless the cloud can write this gateway.
RESERVE_KEYS = frozenset(c["key"] for c in CONTROLS if c.get("reserve_mode"))

#: 1726 scheduling_type (== cloud workMode) -> the reserve control's mode.
RESERVE_WORKMODE = {1: "tou", 2: "self"}
#: ...and Emergency Backup's, published as a sensor only (#1030): it has no control.
BACKUP_WORKMODE = 3

#: This bridge's Modbus client readings (#1030): the ratings and the force feedback.
MODBUS_SENSOR_KEYS = frozenset(e["key"] for e in ENTITIES if e["source"] == "modbus")

#: Each aPower's entities (#1030): aPower id -> its keys.
APOWER_KEYS: dict[int, frozenset] = {}
for _e in ENTITIES:
    if _e.get("apower"):
        APOWER_KEYS[_e["apower"]] = APOWER_KEYS.get(_e["apower"], frozenset()) | {_e["key"]}


def apower_skip(ids) -> frozenset:
    """The aPower entities to leave out: those of every id the gateway does not list
    (1105, from the 60 s device read). Before the first read, all of them."""
    have = {int(i) for i in (ids or []) if isinstance(i, int) and not isinstance(i, bool)}
    return frozenset(k for n, keys in APOWER_KEYS.items() if n not in have for k in keys)


#: 1701 key -> its Home Assistant sensor, a limit in W where -1 is unlimited (#1030).
GRID_LIMIT_KEYS = {"gridSoftLimit": "grid_soft_limit", "gridHardLimit": "grid_hard_limit",
                   "gridImportLimit": "grid_import_limit"}
#: 1701 key -> its binary sensor (0/1).
GRID_ENABLE_KEYS = {"gridExportEnable": "grid_export_enabled",
                    "isPcsDischgEn": "pcs_discharge_enabled"}
#: The 1701 key that only some firmware reports (catalogue 1701: absent on V12R02B30D06,
#: present on V12R02B60D00). Left out, not invented, where the aGate has none.
FIRMWARE_DEPENDENT_KEYS = frozenset({"grid_import_limit"})


def grid_limit_text(w) -> str | None:
    """A 1701 limit as the Grid tab shows it: "Unlimited" for -1, else kW."""
    if not isinstance(w, (int, float)) or isinstance(w, bool):
        return None
    return "Unlimited" if w < 0 else f"{round(w / 1000, 2):g} kW"

#: The bridge's own health (#271, shared alert spec §6). Published for every gateway
#: device whatever the groups, on its own topic, and WITHOUT the gateway's availability
#: topic: "Bridge problem" has to stay readable exactly when the aGate is unreachable.
BRIDGE_ENTITIES: list[dict[str, Any]] = [
    {"key": "bridge_problem", "name": "Bridge problem", "ha_type": "binary_sensor",
     "device_class": "problem"},
]

#: Seconds between heartbeats; also how often a gateway re-publishes its problem state.
HEARTBEAT_EVERY_S = 60

#: The BRIDGE's own Home Assistant node, apart from any gateway: one "Bridge heartbeat"
#: per bridge (spec §11 — it proves the process and its alert monitor are alive, so it
#: must not depend on a gateway or a poller). `fwh_dc` per the identity plan (#92).
BRIDGE_NODE = "fwh_dc_bridge"


def load_forecast_topic(node: str, prefix: str) -> str:
    return f"{prefix}/{node}/load_forecast"


def tou_topic(node: str, prefix: str) -> str:
    return f"{prefix}/{node}/tou"


def bridge_avail_topic(node: str, prefix: str) -> str:
    """The availability of the bridge's own entities on a gateway (``source: bridge``: Last
    Command, prices, Smart Dispatch, the Control Locks), #1163. Online while the gateway's
    publisher runs, offline when it stops: an aGate drop-out doesn't make them unavailable,
    since they are the bridge's record, not readings from the aGate."""
    return f"{prefix}/{node}/bridge_availability"


def own_topic(node: str, prefix: str, name: str) -> str:
    """An entity's own topic (``topic`` in its definition): prices, smart_dispatch …"""
    return f"{prefix}/{node}/{name}"


def franklinwh_app_topic(node: str, prefix: str) -> str:
    return f"{prefix}/{node}/franklinwh_app"


def alerts_topic(node: str, prefix: str) -> str:
    return f"{prefix}/{node}/alerts"


def heartbeat_topic(prefix: str) -> str:
    return f"{prefix}/{BRIDGE_NODE}/heartbeat"


#: The bridge's own device identifier: each aGate device is "via" it in Home Assistant.
BRIDGE_IDENT = f"franklinwh_{BRIDGE_NODE}"


def bridge_device_info() -> dict[str, Any]:
    from .. import __version__
    # sw_version keeps the "Direct Connect Bridge" prefix: mqtt_scan decides ownership by it.
    return {"identifiers": [BRIDGE_IDENT],
            "name": "FranklinWH Direct Connect Bridge", "manufacturer": MANUFACTURER,
            "model": "Direct Connect Bridge",
            "sw_version": f"Direct Connect Bridge v{__version__}"}


def heartbeat_config(prefix: str, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
    """(config_topic, payload) for the single bridge-level "Bridge heartbeat" sensor."""
    return (f"{discovery_prefix}/sensor/{BRIDGE_NODE}/heartbeat/config", {
        "name": "Bridge heartbeat",
        "unique_id": f"franklinwh_{BRIDGE_NODE}_heartbeat",
        "object_id": f"franklinwh_{BRIDGE_NODE}_heartbeat",
        "state_topic": heartbeat_topic(prefix),
        "device_class": "timestamp",
        "entity_category": "diagnostic",
        "icon": "mdi:heart-pulse",
        "device": bridge_device_info(),
    })


def bridge_problem_config(prefix: str, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
    """(config_topic, payload) for the bridge-level "Bridge problem" (#286, spec v1.2): ALL
    open alerts, every gateway's included, on the bridge's own device. A gateway that
    never answered has no device of its own, so its alerts showed on no sensor."""
    topic = alerts_topic(BRIDGE_NODE, prefix)
    return (f"{discovery_prefix}/binary_sensor/{BRIDGE_NODE}/bridge_problem/config", {
        "name": "Bridge problem",
        "unique_id": f"franklinwh_{BRIDGE_NODE}_bridge_problem",
        "object_id": f"franklinwh_{BRIDGE_NODE}_bridge_problem",
        "state_topic": topic,
        "device_class": "problem",
        "entity_category": "diagnostic",
        "device": bridge_device_info(),
        "value_template": "{{ 'ON' if value_json.problem else 'OFF' }}",
        "json_attributes_topic": topic,
        "json_attributes_template": ("{{ {'level': value_json.level, 'open': value_json.open,"
                                     " 'alerts': value_json.alerts} | tojson }}"),
    })


def version_topic(prefix: str) -> str:
    return f"{prefix}/{BRIDGE_NODE}/version"


def bridge_version_config(prefix: str, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
    """(config_topic, payload) for the bridge-level "Bridge Version" (#706): the version as
    the state; platform, install type, integrations and libraries as its attributes."""
    topic = version_topic(prefix)
    return (f"{discovery_prefix}/sensor/{BRIDGE_NODE}/bridge_version/config", {
        "name": "Bridge Version",
        "unique_id": f"franklinwh_{BRIDGE_NODE}_bridge_version",
        "object_id": f"franklinwh_{BRIDGE_NODE}_bridge_version",
        "state_topic": topic,
        "entity_category": "diagnostic",
        "icon": "mdi:information-outline",
        "device": bridge_device_info(),
        "value_template": "{{ value_json.version }}",
        "json_attributes_topic": topic,
        "json_attributes_template": ("{{ {'platform': value_json.platform,"
                                     " 'install_type': value_json.install_type,"
                                     " 'home_assistant': value_json.home_assistant,"
                                     " 'integrations': value_json.integrations,"
                                     " 'libraries': value_json.libraries} | tojson }}"),
    })


def status_topic(prefix: str) -> str:
    return f"{prefix}/{BRIDGE_NODE}/status"


#: The bridge's own links (owner 2026-12-05), on its own device, always published so "off"
#: shows: its FranklinWH cloud sign-in (the cloud status loop, not the aGate's own cloud
#: link, which is Cloud Connection) and the Modbus client (this bridge, #1024), each with
#: when it last read successfully.
CLOUD_API_STATES = ["Connected", "Not connected", "Not set up"]
MODBUS_CLIENT_STATES = ["Connected", "Paused", "Off", "Error"]
BRIDGE_STATUS_ENTITIES: list[dict[str, Any]] = [
    {"key": "cloud_api", "name": "Cloud API", "device_class": "enum",
     "options": CLOUD_API_STATES, "icon": "mdi:cloud-outline"},
    {"key": "cloud_api_last_update", "name": "Cloud API Last Update",
     "device_class": "timestamp", "icon": "mdi:cloud-clock-outline"},
    {"key": "modbus_client", "name": "Modbus Client", "device_class": "enum",
     "options": MODBUS_CLIENT_STATES, "icon": "mdi:lan-connect"},
    {"key": "modbus_client_last_update", "name": "Modbus Client Last Update",
     "device_class": "timestamp", "icon": "mdi:lan-pending"},
    # Round 3 (owner 2026-12-05): the bridge's own log, as the Logs tab reads it, over the
    # last 24 h, and when the bridge process started. On their own topic, every heartbeat.
    {"key": "bridge_warnings_24h", "name": "Bridge Warnings (24h)", "device_class": None,
     "state_class": "measurement", "topic": "diagnostics", "icon": "mdi:alert-outline"},
    {"key": "bridge_errors_24h", "name": "Bridge Errors (24h)", "device_class": None,
     "state_class": "measurement", "topic": "diagnostics", "icon": "mdi:alert-circle-outline"},
    {"key": "most_frequent_problem", "name": "Most Frequent Problem", "device_class": None,
     "topic": "diagnostics", "icon": "mdi:format-list-numbered",
     "attributes": "{{ {'count': value_json.most_frequent_problem_count} | tojson }}"},
    {"key": "last_restart", "name": "Last Restart", "device_class": "timestamp",
     "topic": "diagnostics", "icon": "mdi:restart"},
]


def diagnostics_topic(prefix: str) -> str:
    return f"{prefix}/{BRIDGE_NODE}/diagnostics"


def bridge_diagnostics_payload(stats: dict, started_ts: float) -> dict[str, Any]:
    """The JSON on diagnostics_topic: logbuffer.problem_stats over 24 h, and the process
    start (state.STARTED_AT). No problem in 24 h is "None" with a count of 0."""
    return {"bridge_warnings_24h": int(stats.get("warnings") or 0),
            "bridge_errors_24h": int(stats.get("errors") or 0),
            "most_frequent_problem": stats.get("top") or "None",
            "most_frequent_problem_count": int(stats.get("top_count") or 0),
            "last_restart": _iso(started_ts)}


def bridge_status_configs(prefix: str, discovery_prefix: str) -> list[tuple[str, dict[str, Any]]]:
    """(config_topic, payload) for each of the bridge's link entities, on its own device."""
    out = []
    for e in BRIDGE_STATUS_ENTITIES:
        topic = diagnostics_topic(prefix) if e.get("topic") == "diagnostics" else status_topic(prefix)
        cfg = {"name": e["name"],
               "unique_id": f"franklinwh_{BRIDGE_NODE}_{e['key']}",
               "object_id": f"franklinwh_{BRIDGE_NODE}_{e['key']}",
               "state_topic": topic,
               "value_template": "{{ value_json.%s }}" % e["key"],
               "entity_category": "diagnostic",
               "device": bridge_device_info()}
        if e.get("device_class"):
            cfg["device_class"] = e["device_class"]
        if e.get("state_class"):
            cfg["state_class"] = e["state_class"]
        if e.get("attributes"):
            cfg["json_attributes_topic"] = topic
            cfg["json_attributes_template"] = e["attributes"]
        if e.get("options"):
            cfg["options"] = list(e["options"])
        if e.get("icon"):
            cfg["icon"] = e["icon"]
        out.append((f"{discovery_prefix}/sensor/{BRIDGE_NODE}/{e['key']}/config", cfg))
    return out


def _iso(ts) -> str | None:
    import datetime as _dt
    if ts is None:
        return None
    return _dt.datetime.fromtimestamp(float(ts), _dt.timezone.utc).isoformat(timespec="seconds")


def bridge_status_payload(*, cloud: str, cloud_ok_ts, modbus: str | None,
                          modbus_ok_ts) -> dict[str, Any]:
    """The JSON on status_topic. A state not known yet (the Modbus client on but no
    connection made) is null: Home Assistant shows unknown."""
    return {"cloud_api": cloud, "cloud_api_last_update": _iso(cloud_ok_ts),
            "modbus_client": modbus, "modbus_client_last_update": _iso(modbus_ok_ts)}


def heartbeat_payload(now: float) -> str:
    import datetime as _dt
    return _dt.datetime.fromtimestamp(now, _dt.timezone.utc).isoformat(timespec="seconds")


def alerts_payload(summary: dict, open_alerts: list[dict],
                   gateway_id: str | None = "") -> dict[str, Any]:
    """The JSON on alerts_topic: the problem flag and the open alerts (this gateway's
    and the bridge-wide ones) as the binary_sensor's attributes. ``gateway_id=None`` is
    the bridge-level sensor: every open alert (#286)."""
    mine = (list(open_alerts) if gateway_id is None
            else [a for a in open_alerts if a.get("gateway_id") in ("", gateway_id)])
    return {
        "problem": bool(mine),
        "level": summary.get("level", "ok"),
        "open": len(mine),
        "alerts": [{k: a.get(k) for k in ("id", "code", "severity", "kind", "title",
                                          "opened_ts", "resolved_ts", "acked_ts", "count")}
                   for a in mine],
    }


#: Publishable groups. Users can opt groups in/out (heavy ones default off) — the
#: differentiator vs a plain filtered viewer. Controls are the writable entities.
GROUPS: dict[str, dict] = {
    "core":       {"label": "Core (SoC / mode)",     "default": True},
    "power":      {"label": "Power flows",           "default": True},
    "energy":     {"label": "Energy (today, kWh)",   "default": True},
    "diagnostic": {"label": "Diagnostic",            "default": True},
    "controls":   {"label": "Controls (writable)",   "default": True},
}


# ── QoS (#880) ───────────────────────────────────────────────────────────────────────────
#: The MQTT QoS levels offered. One level for everything this bridge publishes (state,
#: discovery, availability, alerts, heartbeat) and the HA commands it subscribes to, on
#: every gateway. 0 until the user picks another (Settings: app_config ``mqtt_qos``).
QOS_LEVELS = (0, 1, 2)
_qos = 0


def qos() -> int:
    return _qos


def set_qos(level: int) -> None:
    global _qos
    if level not in QOS_LEVELS:
        raise ValueError(f"QoS must be 0, 1 or 2, not {level!r}")
    _qos = int(level)


def load_qos(store) -> int:
    """The saved QoS (0 when unset or unreadable), now in force."""
    try:
        raw = store.get_config("mqtt_qos") if store is not None else None
        set_qos(int(raw) if raw not in (None, "") else 0)
    except (ValueError, TypeError):
        set_qos(0)
    except Exception:  # noqa: BLE001 — a store problem never stops publishing
        set_qos(0)
    return _qos


def default_groups() -> list[str]:
    return [g for g, v in GROUPS.items() if v["default"]]


def _enabled(groups) -> set:
    return set(groups) if groups is not None else set(default_groups())


def enabled_from_store(store) -> list:
    """Enabled groups from the metrics store's app_config (global preference), or the
    defaults when unset/unavailable."""
    if store is None:
        return default_groups()
    try:
        import json as _json
        raw = store.get_config("mqtt_groups")
        g = _json.loads(raw) if raw else None
        return [x for x in g if x in GROUPS] if isinstance(g, list) else default_groups()
    except Exception:  # noqa: BLE001
        return default_groups()


def build_state(power: dict, health: dict) -> dict[str, Any]:
    """Flatten a power_flow (1301) + health read into the published state JSON."""
    return {
        "soc": power.get("soc"),
        "grid_w": power.get("p_uti"),
        "solar_w": power.get("p_sun"),
        "battery_w": power.get("p_fhp"),
        "load_w": power.get("p_load"),
        "generator_w": power.get("p_gen"),
        "mode": power.get("name") or power.get("mode"),
        "latency_ms": health.get("latency_ms"),
        "solar_today_kwh": power.get("kwh_sun"),
        "grid_import_today_kwh": power.get("kwh_uti_in"),
        "grid_export_today_kwh": power.get("kwh_uti_out"),
        "battery_charge_today_kwh": power.get("kwh_fhp_chg"),
        "battery_discharge_today_kwh": power.get("kwh_fhp_di"),
        "load_today_kwh": power.get("kwh_load"),
        "ambient_temp_c": power.get("t_amb"),
        "run_status": power.get("run_status"),
        "run_status_desc": "VPP Mode" if power.get("vpp") else power.get("run_status_desc"),
        # Sentence case, like the states beside it (#770 step 5; breaking for automations).
        "battery_status": ("Charging" if (power.get("p_fhp") or 0) < 0
                           else "Discharging" if (power.get("p_fhp") or 0) > 0 else "Standby"),
    }


#: Raw poll key -> the key the Home Assistant entity's value_template reads.
_HA_KEYS = {
    "kwh_sun": "solar_today_kwh",
    "kwh_uti_in": "grid_import_today_kwh",
    "kwh_uti_out": "grid_export_today_kwh",
    "kwh_fhp_chg": "battery_charge_today_kwh",
    "kwh_fhp_di": "battery_discharge_today_kwh",
    "kwh_load": "load_today_kwh",
    "grid_freq_hz": "grid_frequency_hz",
    "kwh_gen": "generator_today_kwh",
}

#: off_grid_kind -> Off-Grid Reason, the words the scheduler and notifications use.
OFFGRID_REASON = {"simulated": "user requested", "outage": "grid outage"}


def state_payload(summary: dict) -> dict[str, Any]:
    """The MQTT state JSON the poller publishes, from one poll ``summary``.

    Every key an ENTITIES value_template reads must be in here. Before #96 the poller
    published the raw ``summary["power"]`` dict, while the templates read the names
    ``build_state`` produces, a function only the tests called. 8 of the 21 entities
    therefore never had a value. The raw keys stay: the bridge's own UI reads them back
    from ``gw.last_state``.
    """
    st = dict(summary.get("power") or {})
    st["latency_ms"] = summary.get("latency_ms")
    for raw, ha in _HA_KEYS.items():
        if raw in st:
            st[ha] = st[raw]
    t_amb = (summary.get("battery") or {}).get("t_amb")
    if t_amb is not None:
        st["ambient_temp_c"] = t_amb
    for n, on in (summary.get("circuits_on") or {}).items():
        st[f"circuit_{n}_on"] = bool(on)        # the switches' state_key (C1)
    req = st.get("offgrid_requested")
    if req is not None:
        st["off_grid_requested_on"] = bool(int(req))    # the Go Off-Grid switch's state_key
    og = st.get("off_grid")
    if og is not None:
        st["status_grid_status"] = (GRID_STATUS.get(st.get("off_grid_kind"), "OffGrid")
                                    if og else "Connected")
    if og:
        st["offgrid_reason"] = OFFGRID_REASON.get(st.get("off_grid_kind"), "unknown")
    vpp = st.get("vpp")
    if vpp is not None:
        st["status_vpp"] = "ON" if vpp else "OFF"
    active = next((m for m in (summary.get("mode") or {}).get("modes") or []
                   if m.get("active")), None)
    if active and active.get("reserved_soc") is not None:
        st["active_reserve_pct"] = active["reserved_soc"]
    for m in (summary.get("mode") or {}).get("modes") or []:
        mode = RESERVE_WORKMODE.get(m.get("workmode"))
        if mode and m.get("reserved_soc") is not None:
            st[f"reserve_{mode}_pct"] = m["reserved_soc"]
    fw = (summary.get("firmware") or {}).get("IBG_VER")
    if fw:
        st["device_firmware"] = fw
    # #1030: Emergency Backup's reserve, the serial and the aPower count (1101 FHP_NUM).
    for m in (summary.get("mode") or {}).get("modes") or []:
        if m.get("workmode") == BACKUP_WORKMODE and m.get("reserved_soc") is not None:
            st["reserve_backup_pct"] = m["reserved_soc"]
    sn = (summary.get("firmware") or {}).get("IBG_SN")
    if sn:
        st["serial_number"] = str(sn)
    num = (summary.get("firmware") or {}).get("FHP_NUM")
    if isinstance(num, int) and not isinstance(num, bool):
        st["apower_count"] = num
    # 1701 limits and 1709 generator relay, from the slow read (client.SLOW_READS_EVERY_S).
    limits = summary.get("grid_limits") or {}
    for raw, key in GRID_LIMIT_KEYS.items():
        text = grid_limit_text(limits.get(raw))
        if text is not None:
            st[key] = text
    for raw, key in GRID_ENABLE_KEYS.items():
        v = limits.get(raw)
        if v is not None:
            st[key] = "ON" if int(v) == 1 else "OFF"
    gen = (summary.get("relay_status") or {}).get("genRelayOpen")
    if gen is not None:
        st["relay_generator"] = "ON" if int(gen) == 1 else "OFF"
    for raw, key in RELAY_KEYS.items():
        v = (summary.get("relays") or {}).get(raw)
        if v is not None:
            st[key] = "ON" if int(v) == 1 else "OFF"
    for raw, key in SOLAR_RELAY_KEYS.items():
        v = (summary.get("relays") or {}).get(raw)
        st[key] = None if v is None else ("ON" if int(v) == 1 else "OFF")
    st.update(flow_payload(st))
    bw = st.get("battery_w")
    if bw is not None:
        # Same convention as build_state: negative battery power is charging.
        st["battery_status"] = ("Charging" if bw < 0 else "Discharging" if bw > 0
                                else "Standby")
    return st


def flow_payload(st: dict) -> dict[str, Any]:
    """Grid Charging Battery, Solar Charging Battery, Solar Export to Grid and Battery
    Export to Grid in W, split from the four readings as the Energy Flow view splits them
    (energy_flow.split_sample, with ``home_w`` the load, as the app's flow endpoints pass
    it). All null while any of the four is unknown: never a flow made of a missing 0."""
    from ..energy_flow import split_sample
    vals = {k: st.get(k) for k in ("solar_w", "grid_w", "battery_w", "load_w")}
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in vals.values()):
        return dict.fromkeys(FLOW_KEYS)
    arcs = split_sample({"solar_w": vals["solar_w"], "grid_w": vals["grid_w"],
                         "battery_w": vals["battery_w"], "home_w": vals["load_w"]})
    return {k: round(arcs[arc]) for k, arc in FLOW_KEYS.items()}


def _offset_text(minutes: int) -> str:
    sign = "+" if minutes >= 0 else "-"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def site_payload(st: dict, *, capacity_kwh: float | None, offset_min: int | None,
                 zone: str | None = None, zone_offset_min: int | None = None) -> dict[str, Any]:
    """What the poller adds from System Setup and the site clock (round 3): Total and
    Available Capacity (usable kWh, and that × SoC), and Site Timezone with its
    ``utc_offset``. ``offset_min`` is the aGate's offset (site_time), ``zone`` the site's
    IANA zone with ``zone_offset_min`` its offset now: the zone names the state only while
    it agrees with the aGate's clock. Every key is there, null when unknown, so Home
    Assistant shows unavailable, never 0."""
    cap = capacity_kwh if isinstance(capacity_kwh, (int, float)) and capacity_kwh > 0 else None
    soc = st.get("soc")
    avail = (round(cap * float(soc) / 100, 2)
             if cap is not None and isinstance(soc, (int, float)) and not isinstance(soc, bool)
             else None)
    off = offset_min if offset_min is not None else (zone_offset_min if zone else None)
    if off is None:
        tz = None
    elif zone and zone_offset_min == off:
        tz = zone
    else:
        tz = _offset_text(off)
    return {"total_capacity_kwh": round(cap, 2) if cap is not None else None,
            "available_capacity_kwh": avail, "site_timezone": tz,
            "site_utc_offset": _offset_text(off)[3:] if off is not None else None}


def cloud_solar_payload(hw: dict | None, ts: float | None, now: float,
                        stale_after_s: float) -> dict[str, Any]:
    """The MPPT and remote solar entities from the cloud status pass's last read
    (cloud_status.solar_hw): every key, null when not read or older than ``stale_after_s``."""
    out: dict[str, Any] = dict.fromkeys(CLOUD_SOLAR_KEYS)
    if not hw or ts is None or now - ts > stale_after_s:
        return out
    out.update({k: hw.get(k) for k in CLOUD_SOLAR_KEYS if k in hw})
    return out


def device_payload(snap: dict) -> dict[str, Any]:
    """Smart circuits, V2L and the generator for HA (#704), from the scheduler's device
    snapshot (#698). A value not read is left out, so HA shows unknown, never 0."""
    out = {ha: snap[k] for k, ha in DEVICE_KEYS.items() if snap.get(k) is not None}
    en = snap.get("generator.enabled")
    if en is not None:
        out["generator_enabled"] = "ON" if en else "OFF"
    return out


def apower_payload(units) -> dict[str, Any]:
    """Each aPower's SoH, cell temperatures, voltage and current for HA (#1030), from the
    60 s device read (client._apower_reads). A value not read is left out."""
    out: dict[str, Any] = {}
    for u in units or []:
        n = u.get("id")
        if n not in APOWER_KEYS:
            continue
        for src, key in (("soc_pct", "soc_pct"), ("soh_pct", "soh_pct"), ("temp_max_c", "temp_max_c"),
                         ("temp_min_c", "temp_min_c"), ("voltage_v", "voltage_v"),
                         ("current_a", "current_a")):
            if u.get(src) is not None:
                out[f"apower_{n}_{key}"] = u[src]
    return out


def late_state(st: dict, *, now: float, alarms: int | None) -> dict[str, Any]:
    """What the poller knows only after the state is built (#704): minutes off-grid, from
    the period's start it keeps in ``st`` (#463), and the active alarms count."""
    from ..scheduler import offgrid_min
    out: dict[str, Any] = {}
    mins = offgrid_min(st, now)
    if mins is not None:
        out["offgrid_min"] = mins
    if alarms is not None:
        out["active_alarms"] = alarms
    return out


def display_precision(e: dict) -> int | None:
    """Decimals HA should SHOW for a numeric sensor. A real aGate reports SoC as
    99.789474; HA displayed every digit (#114). None for text sensors."""
    unit = e.get("unit")
    if e["key"] == "soc" or unit == "°C":
        return 1
    if unit == "%" and e.get("apower") and e["key"].endswith("_soc_pct"):
        return 1
    if e.get("unit_from") == "currency":
        return 2                    # money: cents
    if e.get("unit_from") == "price_unit":
        return 4                    # a price per kWh in currency units, e.g. 0.2534
    if unit == "%" and e["key"].startswith("apower_") and e["key"].endswith("_soh_pct"):
        return 1                    # a real aGate reports SoH as 94.699997
    if unit == "W" or unit == "ms":
        return 0
    if unit == "kWh" or unit == "Hz":
        return 2
    if unit == "V" or unit == "A":
        return 1
    return None


def device_name(serial: str) -> str:
    """The Home Assistant DEVICE name: ``FranklinWH Direct <last 8 of serial>``.

    The name used to be the fixed string "FranklinWH aGate (Local Bridge)", so on a
    multi-gateway site every gateway produced a device with the SAME name and the only
    way to tell them apart in Home Assistant was to open each one.

    Changing ``name`` is safe; changing ``identifiers`` is not. Home Assistant keys a
    device on its identifiers, so a renamed device is the same device with a new label —
    entities, their ids and their history all survive. (The identifiers are deliberately
    untouched below.)
    """
    tail = (serial or "")[-8:]
    return f"FranklinWH Direct {tail}" if tail else "FranklinWH Direct Connect"


def device_info(node: str, serial: str, firmware: str | None = None, *,
                model: str | None = None, is_mock: bool = False,
                moving: bool = False) -> dict[str, Any]:
    from .. import __version__
    # DO NOT change `identifiers` outside publish/identity.py. They are Home Assistant's
    # device IDENTITY: a new value creates a SECOND device and orphans every entity already
    # discovered. While a gateway moves to the fwh_dc ids (#252) the device carries the old
    # identifier too, so Home Assistant keeps the same device. The `name` beside it is only
    # a label and is safe to change — see device_name().
    #
    # The other fields are labels too, laid out as the Modbus Bridge does (#140): the
    # BRIDGE's version as "Firmware" (sw_version) and the aGate's firmware as "Hardware"
    # (hw_version). sw_version still identifies THIS integration on a broker shared with
    # the Modbus bridge and FWHAI — mqtt_scan and the setup checks decide ownership from
    # its "Direct Connect Bridge" prefix — so the prefix must stay.
    d = {
        "identifiers": ([identity.device_ident(node)]
                        + ([f"{identity.LEGACY}_{node}"] if moving and identity.ns() != identity.LEGACY
                           else [])),
        "name": device_name(serial),
        "manufacturer": MANUFACTURER,
        "model": "aGate (mock)" if is_mock else (model or "aGate"),
        "sw_version": f"Direct Connect Bridge v{__version__}",
        # Bridge → aGate → aPower in Home Assistant: the aGate sits under the bridge's own
        # device. A link only, not identity.
        "via_device": BRIDGE_IDENT,
    }
    if firmware:
        d["hw_version"] = f"aGate {firmware}"
    if serial:
        d["serial_number"] = serial
    return d


def apower_device_info(node: str, n: int, agate: dict, serial: str | None = None,
                       model: str | None = None, firmware: str | None = None) -> dict[str, Any]:
    """Each aPower's own Home Assistant device, under its aGate's (``via_device``).

    Identified by the aPower's serial (1105 ``devMap[].devSN``), so it follows the battery;
    while the serial is unknown, by its 1105 id (see identity.apower_ident). It takes the
    aGate device's identity spelling, both while that moves (#252). Named as the Battery
    tab shows it: "aPower <last 4 of serial>", or "aPower <n>"."""
    agate_ids = list(agate.get("identifiers") or [])
    spellings = [i[:-len(node) - 1] for i in agate_ids if i.endswith(f"_{node}")] or [None]
    d: dict[str, Any] = {
        "identifiers": [identity.apower_ident(node, n, serial, ns) for ns in spellings],
        "name": f"aPower {str(serial)[-4:]}" if serial else f"aPower {n}",
        "manufacturer": MANUFACTURER,
    }
    if model:
        d["model"] = model
    # sw_version is what Home Assistant shows as the device's firmware: the aPower's own
    # (1833 bms_ver, as the Battery tab shows it), left out while unknown. Never the
    # bridge's version, which it used to carry. Ownership follows via_device (mqtt_scan,
    # ha_instances), since this is not the bridge's "Direct Connect Bridge" prefix.
    if isinstance(firmware, str) and firmware.strip():
        d["sw_version"] = firmware.strip()
    if serial:
        d["serial_number"] = str(serial)
    if agate_ids:
        d["via_device"] = agate_ids[0]
    return d


#: Keys that only a REAL gateway has a source for (the emulator models no network, #134).
NETWORK_KEYS = frozenset(e["key"] for e in ENTITIES if e["key"].startswith("net_"))
#: ...nor the smart-circuit and V2L meter (1411, #704): the emulator reports no meter
#: fields, so a mock has no watts or kWh for them.
METER_KEYS = frozenset(v for k, v in DEVICE_KEYS.items() if not k.startswith("generator."))
#: ...nor the 1707 relays (#386). A mock gateway publishes none of these.
#: ...nor the 1709 generator relay, nor the Modbus client's readings (#1030).
MOCK_ABSENT_KEYS = (NETWORK_KEYS | frozenset(RELAY_KEYS.values()) | RESERVE_KEYS | METER_KEYS
                    | BATTERY_KEYS | {"relay_generator"} | MODBUS_SENSOR_KEYS
                    | frozenset(SOLAR_RELAY_KEYS.values()))
#: The TOU schedule's entities (#421), from the cloud's schedule.
TOU_KEYS = frozenset(e["key"] for e in ENTITIES if e.get("topic") == "tou")
#: Storm Hedge Active and Last FranklinWH Message (#1047), from the cloud watcher.
FRANKLINWH_APP_KEYS = frozenset(e["key"] for e in ENTITIES if e.get("topic") == "franklinwh_app")
#: Entities on their own topic, not in the gateway's state JSON (#713).
OWN_TOPIC_KEYS = frozenset(e["key"] for e in ENTITIES if e.get("topic"))
#: The Control Lock switches (control_lock), published with the Controls group.
LOCK_KEYS = frozenset(c["key"] for c in CONTROLS if c.get("lock"))
#: Published only while the gateway is off-grid (#704); absent (unknown) on the grid.
OFF_GRID_ONLY_KEYS = frozenset({"offgrid_reason", "offgrid_min"})


def discovery_configs(node: str, device: dict, prefix: str, discovery_prefix: str, groups=None,
                      *, skip: frozenset | set = frozenset(), apowers: dict | None = None,
                      facts: dict | None = None):
    """Return (list[(config_topic, config_payload)], state_topic, availability_topic).

    ``apowers``: aPower id -> {"serial", "model"}, what is known of each aPower the
    gateway lists; its entities go on its own device (apower_device_info).
    ``facts`` (poller.ha_facts): what discovery takes from the gateway's readings and setup:
    ``mode_options`` (the aGate's mode list, mode_options), ``price_unit`` and ``currency``
    (the configured currency, for the price and money entities' units)."""
    facts = facts or {}
    tnode = identity.topic_node(node)
    state_topic = f"{prefix}/{node}/state"
    avail_topic = f"{prefix}/{node}/availability"
    configs = []
    enabled = _enabled(groups)
    for e in ENTITIES:
        if e.get("group", "core") not in enabled or e["key"] in skip:
            continue
        cfg = {
            "name": e["name"],
            "unique_id": identity.unique_id(node, e["key"]),
            "object_id": f"franklinwh_{node}_{e['key']}",
            "state_topic": state_topic,
            "value_template": "{{ value_json.%s }}" % e["key"],
            "availability_topic": (bridge_avail_topic(node, prefix)
                                   if e.get("source") == "bridge" else avail_topic),
            "device": device,
        }
        n = e.get("apower")
        if n:
            # On the aPower's own device, which HA puts before the entity name, so the
            # "aPower N " the definition carries (for the Entities tab and the card) goes.
            a = (apowers or {}).get(n) or {}
            cfg["device"] = apower_device_info(node, n, device, a.get("serial"), a.get("model"),
                                               a.get("firmware"))
            cfg["name"] = e["name"].removeprefix(f"aPower {n} ")
        if e.get("topic"):              # its own topic, with attributes (#713)
            cfg["state_topic"] = f"{prefix}/{node}/{e['topic']}"
            cfg["value_template"] = "{{ value_json.%s }}" % e["value_key"]
        if e.get("attributes"):         # from its topic, or the state JSON (Site Timezone)
            cfg["json_attributes_topic"] = cfg["state_topic"]
            cfg["json_attributes_template"] = e["attributes"]
        if e.get("available_key") or e.get("tou_only"):
            # Unavailable, not 0 or unknown, while the value is not known: available only
            # while the gateway (the bridge, for its own) is and the value is there. The
            # TOU schedule and dispatch entities also only while the aGate is in
            # Time-of-Use (#1165): ``tou_active`` false. Unknown (a drop-out, an older
            # retained payload without it) keeps them available.
            ok = []
            if e.get("tou_only"):
                ok.append("value_json.tou_active is not sameas false")
            if e.get("available_key"):
                ok.append("value_json.%s is not none" % e["available_key"])
            cfg["availability"] = [
                {"topic": cfg.pop("availability_topic")},
                {"topic": cfg["state_topic"],
                 "value_template": ("{{ 'online' if %s else 'offline' }}" % " and ".join(ok))}]
            cfg["availability_mode"] = "all"
        unit = facts.get(e["unit_from"]) if e.get("unit_from") else e["unit"]
        if unit:
            cfg["unit_of_measurement"] = unit
        if e["device_class"]:
            cfg["device_class"] = e["device_class"]
        if e["state_class"]:
            cfg["state_class"] = e["state_class"]
        if e.get("options"):
            cfg["options"] = e["options"]
        if e.get("group") == "diagnostic":
            # HA files these under the device page's "Diagnostic" card, as the Modbus
            # Bridge does (#121). A display category, not identity: ids are unchanged.
            cfg["entity_category"] = "diagnostic"
        prec = display_precision(e)
        if prec is not None:
            # Display only: HA keeps the full value in history and statistics (#114).
            cfg["suggested_display_precision"] = prec
        if e.get("icon"):
            cfg["icon"] = e["icon"]
        ha_type = e.get("ha_type", "sensor")
        configs.append((f"{discovery_prefix}/{ha_type}/{tnode}/{e['key']}/config", cfg))

    # Controls. Each gets its own command topic; the publisher subscribes to
    # `<prefix>/<node>/control/+/set` and routes by the key in the topic.
    for c in CONTROLS if "controls" in enabled else []:
        if c["key"] in skip:
            continue
        cmd_topic = f"{prefix}/{node}/control/{c['key']}/set"
        cfg = {
            "name": c["name"],
            "unique_id": identity.unique_id(node, c["key"]),
            "object_id": f"franklinwh_{node}_{c['key']}",
            "state_topic": state_topic,
            "value_template": "{{ value_json.%s }}" % c["state_key"],
            "command_topic": cmd_topic,
            "availability_topic": (bridge_avail_topic(node, prefix)
                                   if c.get("source") == "bridge" else avail_topic),
            "device": device,
        }
        if c["ha_type"] == "select":
            cfg["options"] = list(c["options"])
            if c["key"] == "operating_mode" and facts.get("mode_options"):
                cfg["options"] = list(facts["mode_options"])
        if c["ha_type"] == "number":
            # 0-100 % in steps of 1 (the reserves) unless the control says otherwise.
            cfg.update({"min": c.get("min", 0), "max": c.get("max", 100),
                        "step": c.get("step", 1), "unit_of_measurement": c.get("unit", "%"),
                        "mode": "box"})
            if c.get("device_class"):
                cfg["device_class"] = c["device_class"]
        if c["ha_type"] == "switch":
            # The state JSON carries a bool; HA needs the payloads spelled out.
            cfg["payload_on"] = "ON"
            cfg["payload_off"] = "OFF"
            cfg["state_on"] = "True"
            cfg["state_off"] = "False"
        if c.get("icon"):
            cfg["icon"] = c["icon"]
            if c.get("circuit") and str(device.get("model") or "").endswith("-AU"):
                cfg["icon"] = SOCKET_ICON_AU
        if c.get("lock"):
            # A Control Lock (control_lock): its own topic carries ON/OFF and when it last
            # changed; a config entity. State always published, so HA shows a toggle.
            cfg["state_topic"] = own_topic(node, prefix, c["topic"])
            cfg["state_on"], cfg["state_off"] = "ON", "OFF"
            cfg["entity_category"] = "config"
            cfg["json_attributes_topic"] = cfg["state_topic"]
            cfg["json_attributes_template"] = (
                "{{ {'last_updated': value_json.%s_updated} | tojson }}" % c["key"])
        configs.append(
            (f"{discovery_prefix}/{c['ha_type']}/{tnode}/{c['key']}/config", cfg))

    a_topic = alerts_topic(node, prefix)
    for b in BRIDGE_ENTITIES:
        if b["key"] in skip:
            continue
        cfg = {
            "name": b["name"],
            "unique_id": identity.unique_id(node, b["key"]),
            "object_id": f"franklinwh_{node}_{b['key']}",
            "state_topic": a_topic,
            "device_class": b["device_class"],
            "entity_category": "diagnostic",
            "device": device,
        }
        if b.get("icon"):
            cfg["icon"] = b["icon"]
        cfg["value_template"] = "{{ 'ON' if value_json.problem else 'OFF' }}"
        cfg["json_attributes_topic"] = a_topic
        cfg["json_attributes_template"] = (
            "{{ {'level': value_json.level, 'open': value_json.open,"
            " 'alerts': value_json.alerts} | tojson }}")
        configs.append(
            (f"{discovery_prefix}/{b['ha_type']}/{tnode}/{b['key']}/config", cfg))

    if _qos:                         # HA subscribes at this level too (#880); 0 is HA's default
        for _t, cfg in configs:
            cfg["qos"] = _qos
    return configs, state_topic, avail_topic


def command_topic_filter(node: str, prefix: str) -> str:
    """Wildcard the publisher subscribes to for inbound commands."""
    return f"{prefix}/{node}/control/+/set"


def key_from_command_topic(topic: str) -> str | None:
    """`…/control/<key>/set` -> `<key>`."""
    parts = topic.split("/")
    return parts[-2] if len(parts) >= 2 and parts[-1] == "set" else None
