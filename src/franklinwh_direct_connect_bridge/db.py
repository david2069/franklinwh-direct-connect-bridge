"""Local time-series metrics store (stdlib sqlite3, WAL). No new dependency.

The poller writes one row per successful aGate poll; the REST layer reads it back
(raw or time-bucketed averages) for the Dashboard "Power History" chart. A single
process-global instance is shared by the poller thread and the REST threadpool, so
all access is serialised behind one lock. A DB failure must never corrupt the file
nor kill the poll loop — writes commit atomically and errors propagate to the
caller's guard.
"""

from __future__ import annotations

import json
import re
import logging
import sqlite3
import threading
import time
from pathlib import Path

from .config import Settings

log = logging.getLogger(__name__)

#: Days each poll is kept in full; after that it is rolled up into hourly
#: mean/min/max. Home Assistant's recorder default (purge_keep_days) is 10.
POLL_RAW_DAYS = 10

#: Chart samples older than POLL_RAW_DAYS become one row per gateway per this many
#: seconds: the mean, with min, max and count in ``span`` (#540, like Home Assistant's
#: statistics). About a tenth of the rows at a 30 s poll.
ROLLUP_BUCKET_S = 300

# Numeric columns written per sample (mode is stored separately as TEXT).
#: `grid_voltage_v` is the SERVICE voltage — one reading of the thing itself, not
#: the sum of gridVol1 + gridVol2. On a single-phase service those two are halves of
#: nothing, and summing them is how the "legs" confusion started
#: (DEF-GRID-VOLTAGE-LEGS-AU). Nullable: a gateway with no Modbus records NULL rather
#: than a guess.
_NUM_COLS = ("soc", "grid_w", "solar_w", "battery_w", "load_w", "generator_w",
             "grid_voltage_v", "grid_freq_hz")

#: Tariff-tier accumulator arrays carried by cmdType 1301, stored as one JSON
#: column. These are RUNNING daily totals that reset at midnight, so which one
#: grew between two samples reveals the tier the device considered active — the
#: only way to observe when the tariff boundary moves. The gateway itself keeps
#: only end-of-day totals, so a day not recorded here is lost permanently.
#: See franklinwh_direct_connect_api.energy.tier_transitions() and BACKLOG DEF-1303-TIER-BASIS.
_TIER_KEYS = ("sharp", "peak", "flat", "valley")


class MetricsStore:
    """SQLite-backed rolling history of power samples."""

    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS metrics(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts INTEGER NOT NULL,
                   soc REAL, grid_w REAL, solar_w REAL, battery_w REAL,
                   load_w REAL, generator_w REAL, mode TEXT)"""
        )
        self._conn.execute("CREATE INDEX IF NOT EXISTS ix_metrics_ts ON metrics(ts)")
        self._migrate_gateway_id()
        self._migrate_tiers()
        self._migrate_poll()
        self._migrate_grid_voltage()
        self._migrate_span()
        self._migrate_bms()
        self._migrate_ha_instances()
        self._migrate_notify_devices()
        self._migrate_schedules()
        self._migrate_ha_exposed()
        self._migrate_schedule_log()
        self._migrate_occurrences()
        self._migrate_notify_ledger()
        self._migrate_link_history()
        self._migrate_link_hourly()
        self._migrate_control_log()
        self._migrate_app_logs()
        self._migrate_disclaimer_acks()
        self._migrate_version_history()
        self._migrate_notify_log()
        self._migrate_billing_periods()
        self._migrate_outus_bills()
        self._migrate_cloud_pop()
        self._migrate_gateways()
        self._migrate_sites()
        self._migrate_meters()
        self._migrate_gateway_meter()
        self._migrate_utilities()
        self._migrate_tariffs()
        self._migrate_dispatches()
        self._migrate_app_config()
        self._migrate_tariff_dates()
        self._migrate_service_details()
        self._migrate_tariff_meter()
        self._migrate_alerts()
        self._migrate_health()
        self._migrate_cloud_tou()
        self._migrate_cloud_tou_backups()
        self._migrate_wear()
        self._migrate_price_series()
        self._migrate_cloud_messages()
        self._migrate_control_locks()
        self._conn.commit()

    def _migrate_gateway_id(self) -> None:
        """Add the ``gateway_id`` column + index if this is a pre-multi-gateway DB.

        Existing rows keep NULL gateway_id (queried as the implicit single gateway).
        Idempotent — a no-op once the column exists.
        """
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(metrics)")]
        if "gateway_id" not in cols:
            self._conn.execute("ALTER TABLE metrics ADD COLUMN gateway_id TEXT")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_metrics_gw ON metrics(gateway_id, ts)")

    def _migrate_tiers(self) -> None:
        """Add the ``tiers`` column if this is a pre-tier DB. Idempotent."""
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(metrics)")]
        if "tiers" not in cols:
            self._conn.execute("ALTER TABLE metrics ADD COLUMN tiers TEXT")

    def _migrate_poll(self) -> None:
        """Add the ``poll`` column (every number the poll read, as JSON). Idempotent."""
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(metrics)")]
        if "poll" not in cols:
            self._conn.execute("ALTER TABLE metrics ADD COLUMN poll TEXT")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS metrics_poll_hourly(
                   ts INTEGER NOT NULL, gateway_id TEXT NOT NULL DEFAULT '',
                   n INTEGER NOT NULL, stats TEXT NOT NULL,
                   PRIMARY KEY (gateway_id, ts))""")

    def insert(self, state: dict, ts: int, gateway_id: str | None = None,
               tiers: dict | None = None, poll: dict | None = None) -> None:
        """Insert one sample. Missing keys → NULL. Under lock; commits atomically.

        ``tiers`` is the 1301 tariff-tier accumulator block; stored as JSON when
        present, NULL otherwise. Malformed input is stored as NULL rather than
        raising — a poll must never die over a telemetry extra.

        ``poll`` is the whole poll summary: every number in it is kept (see
        :func:`_poll_json`), so values beyond the chart columns can be looked at later.
        """
        vals = [ts]
        vals += [_num(state.get(k)) for k in _NUM_COLS]
        vals.append(state.get("mode"))
        vals.append(gateway_id)
        vals.append(_tiers_json(tiers))
        vals.append(_poll_json(poll))
        with self._lock:
            self._conn.execute(
                "INSERT INTO metrics(ts, soc, grid_w, solar_w, battery_w, load_w, "
                "generator_w, grid_voltage_v, grid_freq_hz, mode, gateway_id, tiers, poll) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                vals,
            )
            self._conn.commit()

    #: Below this a path is treated as idle: meters read a few watts of noise (#496).
    HISTORY_THRESHOLD_W = 50

    def power_history(self, gateway_id: str, since: int) -> dict:
        """Evidence from stored samples (#496): for solar, generator, grid and battery, the
        peak power and when it last passed the noise threshold, or ``None`` if it never did.
        Power that has flowed through a path proves the path exists."""
        t = self.HISTORY_THRESHOLD_W
        cols = {"solar": "solar_w", "generator": "generator_w", "grid": "grid_w",
                "battery": "battery_w"}
        sel = ", ".join(f"MAX(ABS({c})), MAX(CASE WHEN ABS({c}) > {t} THEN ts END)"
                        for c in cols.values())
        with self._lock:
            row = self._conn.execute(
                f"SELECT MIN(ts), {sel} FROM metrics WHERE gateway_id = ? AND ts >= ?",
                (gateway_id, since)).fetchone()
        out: dict = {"first_ts": row[0]}
        for i, name in enumerate(cols):
            peak, last = row[1 + 2 * i], row[2 + 2 * i]
            out[name] = {"peak_w": float(peak), "last_ts": int(last)} if last else None
        return out

    def tier_samples(self, start: int, end: int,
                     gateway: str | None = None) -> list[dict]:
        """Samples that carry tier accumulators, oldest first.

        Returns ``[{"ts": int, **tier_arrays}]`` — the shape
        ``franklinwh_direct_connect_api.energy.tier_transitions()`` expects, so the active-tier
        boundary can be extracted directly from stored history.
        """
        sql = ("SELECT ts, tiers FROM metrics WHERE ts BETWEEN ? AND ? "
               "AND tiers IS NOT NULL")
        args: list = [start, end]
        if gateway is not None:
            sql += " AND gateway_id = ?"
            args.append(gateway)
        with self._lock:
            rows = self._conn.execute(sql + " ORDER BY ts", args).fetchall()
        out = []
        for ts, blob in rows:
            try:
                parsed = json.loads(blob)
            except (TypeError, ValueError):
                continue
            if isinstance(parsed, dict):
                out.append({"ts": int(ts), **parsed})
        return out

    def raw(self, start: int, end: int, gateway: str | None = None) -> list[dict]:
        """Stored rows between ``start`` and ``end`` exactly as kept: every column, and
        ``poll`` (every number the poll read) as a dict. No averaging, no rounding."""
        gw_sql = " AND gateway_id = :gw" if gateway is not None else ""
        cols = ("ts",) + _NUM_COLS + ("mode",)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {', '.join(cols)}, span, poll FROM metrics "
                "WHERE ts BETWEEN :s AND :e" + gw_sql + " ORDER BY ts",
                {"s": start, "e": end, "gw": gateway},
            ).fetchall()
        out = []
        for r in rows:
            row = dict(zip(cols, r[:-2]))
            try:
                row["poll"] = json.loads(r[-1]) if r[-1] else {}
            except ValueError:
                row["poll"] = {}
            # a 5-minute row (#540): {n, min, max}; None on a sample as recorded
            try:
                row["span"] = json.loads(r[-2]) if r[-2] else None
            except ValueError:
                row["span"] = None
            out.append(row)
        return out

    def grid_readings(self, start: int, end: int, gateway_ids: list[str]) -> list[tuple]:
        """(ts, gateway_id, grid_w) for these gateways between ``start`` and ``end``, oldest
        first: what the billing ledger is built from (#613)."""
        if not gateway_ids:
            return []
        marks = ",".join("?" * len(gateway_ids))
        with self._lock:
            return self._conn.execute(
                "SELECT ts, gateway_id, grid_w FROM metrics WHERE ts BETWEEN ? AND ?"
                f" AND gateway_id IN ({marks}) AND grid_w IS NOT NULL ORDER BY ts",
                (int(start), int(end), *gateway_ids)).fetchall()

    def query(self, start: int, end: int, bucket_s: int | None,
              gateway: str | None = None, with_gateway: bool = False) -> list[dict]:
        """Return samples between ``start`` and ``end`` (inclusive).

        With a positive ``bucket_s`` the rows are grouped into fixed time buckets and
        the numeric columns averaged (mode is dropped — it doesn't average). Otherwise
        raw rows are returned (mode included). When ``gateway`` is given, only that
        gateway's rows are returned. ``with_gateway`` adds each raw row's ``gateway_id``,
        so an export of every gateway can tell them apart (#9). All numerics are
        None-safe and rounded (soc → 1dp, watts → 0dp).
        """
        gw_sql = " AND gateway_id = :gw" if gateway is not None else ""
        if bucket_s and bucket_s > 0:
            params = {"b": bucket_s, "s": start, "e": end}
            if gateway is not None:
                params["gw"] = gateway
            with self._lock:
                rows = self._conn.execute(
                    "SELECT (ts/:b)*:b AS bts, AVG(soc), AVG(grid_w), AVG(solar_w), "
                    "AVG(battery_w), AVG(load_w), AVG(generator_w) "
                    "FROM metrics WHERE ts BETWEEN :s AND :e" + gw_sql +
                    " GROUP BY bts ORDER BY bts",
                    params,
                ).fetchall()
            return [
                {
                    "ts": int(r[0]),
                    "soc": _round(r[1], 1),
                    "grid_w": _round(r[2], 0),
                    "solar_w": _round(r[3], 0),
                    "battery_w": _round(r[4], 0),
                    "load_w": _round(r[5], 0),
                    "generator_w": _round(r[6], 0),
                }
                for r in rows
            ]
        params = {"s": start, "e": end}
        if gateway is not None:
            params["gw"] = gateway
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, soc, grid_w, solar_w, battery_w, load_w, generator_w, mode, "
                "gateway_id FROM metrics WHERE ts BETWEEN :s AND :e" + gw_sql + " ORDER BY ts",
                params,
            ).fetchall()
        return [
            {
                "ts": int(r[0]),
                "soc": _round(r[1], 1),
                "grid_w": _round(r[2], 0),
                "solar_w": _round(r[3], 0),
                "battery_w": _round(r[4], 0),
                "load_w": _round(r[5], 0),
                "generator_w": _round(r[6], 0),
                "mode": r[7],
                **({"gateway_id": r[8]} if with_gateway else {}),
            }
            for r in rows
        ]

    def mode_segments(self, start: int, end: int, gateway: str | None = None,
                      bucket_s: int = 600) -> list[dict]:
        """Coalesced work-mode runs over [start, end] for the timeline's mode band.

        The gateway's reported mode flaps between reads (Self/TOU can alternate every
        poll), so raw runs would be thousands of slivers. Instead, tally the mode per
        ``bucket_s`` window, take the dominant one, then coalesce consecutive buckets —
        a clean band that reflects the prevailing mode, not the jitter."""
        from collections import Counter
        q = "SELECT ts, mode FROM metrics WHERE ts>=? AND ts<=?"
        args: list = [start, end]
        if gateway:
            q += " AND gateway_id=?"; args.append(gateway)
        q += " ORDER BY ts"
        buckets: dict[int, Counter] = {}
        for ts, mode in self._conn.execute(q, args).fetchall():
            if mode is None:
                continue
            buckets.setdefault((int(ts) - start) // bucket_s, Counter())[mode] += 1
        segs: list[dict] = []
        for bi in sorted(buckets):
            mode = buckets[bi].most_common(1)[0][0]
            b_start = start + bi * bucket_s
            b_end = min(end, b_start + bucket_s)
            if segs and segs[-1]["mode"] == mode and b_start - segs[-1]["end"] <= bucket_s:
                segs[-1]["end"] = b_end
            else:
                segs.append({"start": b_start, "end": b_end, "mode": mode})
        return segs

    # ── BMS recording sessions ──────────────────────────────────────────
    # A session is a bounded burst of full 1705 snapshots (all 16 cell voltages +
    # temperatures), recorded on demand for trend analysis. Deliberately separate
    # from `metrics`: that table is one wide row per 30s forever, whereas these are
    # dense per-cell arrays kept only for the sessions the user chose to record.

    def _migrate_grid_voltage(self) -> None:
        """Add the grid voltage/frequency columns. Idempotent.

        Grid voltage was read on every poll and written nowhere, so when an actual
        investigation needed it — was a curtailment caused by Volt-Watt? — the answer
        was unrecoverable. Volt-Watt and Volt-VAr respond to VOLTAGE, so without a
        voltage series no curtailment event can be attributed.

        Nullable by design: a gateway with no Modbus (a mock, or :502 closed) records
        NULL. NULL means "not measured", which is not the same as zero and must never
        be averaged as one.
        """
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(metrics)")]
        for c in ("grid_voltage_v", "grid_freq_hz"):
            if c not in cols:
                self._conn.execute(f"ALTER TABLE metrics ADD COLUMN {c} REAL")

    def _migrate_span(self) -> None:
        """Add ``span``: on a 5-minute row (#540), the bucket's count and each value's
        min and max as JSON; NULL on a sample as recorded. Idempotent."""
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(metrics)")]
        if "span" not in cols:
            self._conn.execute("ALTER TABLE metrics ADD COLUMN span TEXT")

    def roll_up(self, now: int) -> dict:
        """Samples older than POLL_RAW_DAYS become one row per gateway per 5 minutes:
        each value's mean over the samples that have it (NULL is not zero), its min and
        max and the count in ``span``, the bucket's last mode and last tier counters.
        Energy over a bucket is unchanged (mean x time). Rows already rolled up are left
        alone, so running it again changes nothing. Works a day at a time."""
        cutoff = now - POLL_RAW_DAYS * 86400
        cutoff -= cutoff % ROLLUP_BUCKET_S
        with self._lock:
            first = self._conn.execute(
                "SELECT MIN(ts) FROM metrics WHERE span IS NULL AND ts < ?", (cutoff,)).fetchone()[0]
        samples = made = 0
        day = first
        while day is not None and day < cutoff:
            hi = min(cutoff, day - day % 86400 + 86400)
            n, m = self._roll_up_range(day, hi)
            samples += n; made += m
            day = hi
        return {"samples": samples, "rows": made}

    def growth(self, now: int) -> dict:
        """How fast Local history grows per gateway, from this database (#540): MB a day
        at full resolution (the last day's rows x this table's bytes per row) and for older
        days (288 five-minute rows plus 24 hourly poll summaries, sized from what is
        stored). ``measured`` is False when there is too little recent data to tell."""
        with self._lock:
            n, lo, gws = self._conn.execute(
                "SELECT COUNT(*), MIN(ts), COUNT(DISTINCT gateway_id) FROM metrics "
                "WHERE span IS NULL AND ts >= ?", (now - 86400,)).fetchone()
            raw_len, tiers_len, poll_len = self._conn.execute(
                "SELECT AVG(LENGTH(COALESCE(poll, '')) + LENGTH(COALESCE(tiers, ''))), "
                "AVG(LENGTH(tiers)), AVG(LENGTH(poll)) FROM metrics "
                "WHERE span IS NULL AND ts >= ?", (now - 86400,)).fetchone()
            span_len = self._conn.execute(
                "SELECT AVG(LENGTH(span)) FROM metrics WHERE span IS NOT NULL").fetchone()[0]
            hour_len = self._conn.execute(
                "SELECT AVG(LENGTH(stats)) FROM metrics_poll_hourly").fetchone()[0]
        hours = (now - lo) / 3600 if n and lo else 0
        gws = max(1, gws or 1)
        if hours < 0.25:
            return {"measured": False, "gateways": gws, "rows_per_day": None,
                    "recent_mb_day": None, "older_mb_day": None}
        rows_day = n / hours * 24 / gws
        row_bytes = 120 + (raw_len or 0)            # 10 numbers, ts, mode, ids, page overhead
        older = (86400 // ROLLUP_BUCKET_S) * (120 + (tiers_len or 0) + (span_len or 300)) \
            + 24 * (hour_len or 3 * (poll_len or 0))
        return {"measured": True, "gateways": gws, "rows_per_day": round(rows_day),
                "recent_mb_day": round(rows_day * row_bytes / 1e6, 2),
                "older_mb_day": round(older / 1e6, 2)}

    def _roll_up_range(self, lo: int, hi: int) -> tuple[int, int]:
        cols = ("id", "ts", "gateway_id") + _NUM_COLS + ("mode", "tiers")
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {', '.join(cols)} FROM metrics WHERE span IS NULL AND ts >= ? AND ts < ? "
                "ORDER BY ts", (lo, hi)).fetchall()
            groups: dict = {}
            for r in rows:
                d = dict(zip(cols, r))
                groups.setdefault((d["gateway_id"], d["ts"] - d["ts"] % ROLLUP_BUCKET_S), []).append(d)
            for (gw, bts), g in groups.items():
                mean, lo_, hi_ = {}, {}, {}
                for c in _NUM_COLS:
                    vals = [x[c] for x in g if x[c] is not None]
                    mean[c] = sum(vals) / len(vals) if vals else None
                    if vals:
                        lo_[c], hi_[c] = min(vals), max(vals)
                mode = next((x["mode"] for x in reversed(g) if x["mode"] is not None), None)
                tiers = next((x["tiers"] for x in reversed(g) if x["tiers"] is not None), None)
                span = json.dumps({"n": len(g), "min": lo_, "max": hi_}, separators=(",", ":"))
                self._conn.execute(
                    f"INSERT INTO metrics(ts, {', '.join(_NUM_COLS)}, mode, gateway_id, tiers, span) "
                    f"VALUES ({','.join('?' * (len(_NUM_COLS) + 5))})",
                    [bts] + [mean[c] for c in _NUM_COLS] + [mode, gw, tiers, span])
            self._conn.executemany("DELETE FROM metrics WHERE id = ?", [(r[0],) for r in rows])
            self._conn.commit()
        return len(rows), len(groups)

    def _migrate_bms(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS bms_sessions(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   started_ts INTEGER NOT NULL,
                   ended_ts INTEGER,
                   gateway_id TEXT, apower_sn TEXT, dev_id INTEGER,
                   interval_s REAL, planned INTEGER, label TEXT)"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS bms_samples(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   session_id INTEGER NOT NULL,
                   ts INTEGER NOT NULL,
                   soc REAL, soh REAL, pack_v REAL, current_a REAL,
                   volts TEXT, temps TEXT)"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_bms_samples ON bms_samples(session_id, ts)")
        # Why it ended (owner, 2026-11-14): completed, stopped by whom, or the aGate gone.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(bms_sessions)")]
        if "end_reason" not in cols:
            self._conn.execute("ALTER TABLE bms_sessions ADD COLUMN end_reason TEXT")
        # Scheduled recordings (owner, 2026-11-11): a start time on the site's clock, how
        # long, how often, which weekdays (Monday = 0), and the day it last ran.
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS bms_schedules(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   gateway_id TEXT, at TEXT NOT NULL, minutes INTEGER NOT NULL,
                   interval_s REAL NOT NULL, days TEXT NOT NULL, dev_id INTEGER DEFAULT 1,
                   enabled INTEGER DEFAULT 1, last_run TEXT DEFAULT '')"""
        )

    # ── Home Assistant instances ─────────────────────────────────────────────
    # One bridge, many Home Assistants. Replaces the single HA_URL/HA_TOKEN pair,
    # which could only ever describe one. Tokens are stored here and NEVER echoed
    # back to a client — the API reports only whether one is set.
    def _migrate_ha_instances(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS ha_instances(
                   id TEXT PRIMARY KEY,
                   name TEXT NOT NULL,
                   base_url TEXT NOT NULL,
                   token TEXT,
                   is_default INTEGER NOT NULL DEFAULT 0,
                   enabled INTEGER NOT NULL DEFAULT 1,
                   created_at REAL NOT NULL DEFAULT 0,
                   updated_at REAL NOT NULL DEFAULT 0)"""
        )
        self._conn.commit()

    def _ha_rows(self, cur) -> list[dict]:
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def ha_instances(self) -> list[dict]:
        with self._lock:
            return self._ha_rows(self._conn.execute(
                "SELECT * FROM ha_instances ORDER BY is_default DESC, name"))

    def ha_instance(self, ha_id: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute(
                "SELECT * FROM ha_instances WHERE id=?", (ha_id,)))
        return rows[0] if rows else None

    def create_ha_instance(self, *, ha_id: str, name: str, base_url: str,
                           token: str | None = None, is_default: bool = False,
                           enabled: bool = True, now: float | None = None) -> dict:
        ts = float(now if now is not None else time.time())
        with self._lock:
            if is_default:
                self._conn.execute("UPDATE ha_instances SET is_default=0")
            self._conn.execute(
                "INSERT INTO ha_instances(id,name,base_url,token,is_default,enabled,"
                "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (ha_id, name, base_url, token, int(is_default), int(enabled), ts, ts))
            self._conn.commit()
        return self.ha_instance(ha_id)

    def update_ha_instance(self, ha_id: str, **fields) -> dict | None:
        allowed = {"name", "base_url", "token", "is_default", "enabled"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.ha_instance(ha_id)
        with self._lock:
            if sets.get("is_default"):
                self._conn.execute("UPDATE ha_instances SET is_default=0")
            for k in ("is_default", "enabled"):
                if k in sets:
                    sets[k] = int(bool(sets[k]))
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(
                f"UPDATE ha_instances SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), time.time(), ha_id))
            self._conn.commit()
        return self.ha_instance(ha_id)

    def delete_ha_instance(self, ha_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM ha_instances WHERE id=?", (ha_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ── gateways (DB-backed roster) ──────────────────────────────────────────
    def _migrate_gateways(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS gateways(
                   id TEXT PRIMARY KEY,
                   label TEXT NOT NULL,
                   host TEXT NOT NULL DEFAULT '',
                   port INTEGER NOT NULL DEFAULT 9000,
                   is_default INTEGER NOT NULL DEFAULT 0,
                   enabled INTEGER NOT NULL DEFAULT 1,
                   is_mock INTEGER NOT NULL DEFAULT 0,
                   mock_seed INTEGER,
                   mock_units INTEGER NOT NULL DEFAULT 1,
                   publish_ha INTEGER NOT NULL DEFAULT 1,
                   description TEXT NOT NULL DEFAULT '',
                   created_at REAL NOT NULL DEFAULT 0,
                   updated_at REAL NOT NULL DEFAULT 0)""")
        self._conn.commit()

    def gateways(self) -> list[dict]:
        with self._lock:
            return self._ha_rows(self._conn.execute(
                # Real gateways before mocks (#924), the default first.
                "SELECT * FROM gateways ORDER BY is_default DESC, is_mock, label"))

    def gateway(self, gw_id: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute(
                "SELECT * FROM gateways WHERE id=?", (gw_id,)))
        return rows[0] if rows else None

    def create_gateway(self, *, gw_id: str, label: str, host: str = "", port: int = 9000,
                       is_default: bool = False, enabled: bool = True, is_mock: bool = False,
                       mock_seed: int | None = None, mock_units: int = 1,
                       publish_ha: bool = True, description: str = "",
                       now: float | None = None) -> dict:
        ts = float(now if now is not None else time.time())
        with self._lock:
            if is_default:
                self._conn.execute("UPDATE gateways SET is_default=0")
            self._conn.execute(
                "INSERT INTO gateways(id,label,host,port,is_default,enabled,is_mock,"
                "mock_seed,mock_units,publish_ha,description,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (gw_id, label, host, int(port), int(is_default), int(enabled), int(is_mock),
                 mock_seed, int(mock_units), int(publish_ha), description, ts, ts))
            self._conn.commit()
        return self.gateway(gw_id)

    def update_gateway(self, gw_id: str, **fields) -> dict | None:
        allowed = {"label", "host", "port", "is_default", "enabled", "is_mock",
                   "mock_seed", "mock_units", "publish_ha", "description", "meter_id"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.gateway(gw_id)
        with self._lock:
            if sets.get("is_default"):
                self._conn.execute("UPDATE gateways SET is_default=0")
            for k in ("is_default", "enabled", "is_mock", "publish_ha"):
                if k in sets:
                    sets[k] = int(bool(sets[k]))
            for k in ("port", "mock_units"):
                if k in sets:
                    sets[k] = int(sets[k])
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(
                f"UPDATE gateways SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), time.time(), gw_id))
            self._conn.commit()
        return self.gateway(gw_id)

    def ensure_one_default(self) -> str | None:
        """Exactly one default gateway whenever any exist (#182); returns its id.

        Keeps a single flagged, enabled row. Otherwise marks the gateway that boot made
        the default until now — the first enabled row in roster order (flagged first,
        then label) — so an update never changes which aGate unscoped calls reach."""
        rows = self.gateways()
        if not rows:
            return None
        flagged = [r for r in rows if r.get("is_default")]
        if len(flagged) == 1 and flagged[0].get("enabled"):
            return flagged[0]["id"]
        target = next((r for r in rows if r.get("enabled")), flagged[0] if flagged else rows[0])
        with self._lock:
            self._conn.execute("UPDATE gateways SET is_default=0")
            self._conn.execute("UPDATE gateways SET is_default=1 WHERE id=?", (target["id"],))
            self._conn.commit()
        return target["id"]

    #: app_config keys that held a gateway's data under "default" before #379.
    DEFAULT_KEYED = ("billing_state:", "system_setup:")

    def adopt_default_data(self, gw_id: str) -> dict:
        """Give data saved for no gateway to ``gw_id``, the default gateway (#379).

        Before #379 a schedule could be left on no gateway (it ran on the default), and
        billing and System Setup saved under the key "default". Every schedule and every
        key now names its gateway. Runs at start-up and when the first gateway is added;
        a second run finds nothing. A gateway's own key is never overwritten: the
        "default" key is then left as it was. Returns what moved."""
        out = {"schedules": 0, "keys": [], "billing_periods": 0}
        if not gw_id:
            return out
        with self._lock:
            for sid, spec in self._conn.execute("SELECT id, spec FROM schedules").fetchall():
                try:
                    d = json.loads(spec or "{}")
                except (ValueError, TypeError):
                    continue
                if not d.get("gateway_id"):
                    d["gateway_id"] = gw_id
                    self._conn.execute("UPDATE schedules SET spec=?, updated_at=? WHERE id=?",
                                       (json.dumps(d), time.time(), sid))
                    out["schedules"] += 1
            for prefix in self.DEFAULT_KEYED:
                old, new = prefix + "default", prefix + gw_id
                have = self._conn.execute("SELECT 1 FROM app_config WHERE key=?", (new,)).fetchone()
                if not have and self._conn.execute(
                        "UPDATE app_config SET key=? WHERE key=?", (new, old)).rowcount:
                    out["keys"].append(prefix.rstrip(":"))
            out["billing_periods"] = self._conn.execute(
                "UPDATE billing_periods SET gateway_id=? WHERE gateway_id IS NULL OR gateway_id=''",
                (gw_id,)).rowcount
            self._conn.commit()
        return out

    def delete_gateway(self, gw_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM gateways WHERE id=?", (gw_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def seed_gateways(self, entries: list[tuple[str, str]]) -> int:
        """First-boot migration: if the roster table is empty, insert one row per
        ``(host, label)`` from the env config so existing installs get exactly their
        current gateways (first = default). No-op once any row exists. Returns rows added."""
        import uuid as _uuid
        with self._lock:
            n = self._conn.execute("SELECT COUNT(*) FROM gateways").fetchone()[0]
        if n or not entries:
            return 0
        added = 0
        for i, (host, label) in enumerate(entries):
            self.create_gateway(gw_id=_uuid.uuid4().hex[:12], label=label or host,
                                host=host, is_default=(i == 0), enabled=True)
            added += 1
        return added

    # ── sites + meters (multi-site / multi-meter model) ───────────────────────
    def _migrate_sites(self) -> None:
        """A physical installation grouping meters + gateways. Multi-row (a step beyond
        the Modbus bridge's singleton) so a fleet can run several; single-site installs
        get one default 'Home' site."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS sites(
                   id TEXT PRIMARY KEY,
                   name TEXT NOT NULL DEFAULT 'Home',
                   timezone TEXT NOT NULL DEFAULT '',
                   latitude REAL, longitude REAL, postcode TEXT NOT NULL DEFAULT '',
                   currency TEXT NOT NULL DEFAULT '', region TEXT NOT NULL DEFAULT '',
                   is_default INTEGER NOT NULL DEFAULT 0,
                   created_at REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL DEFAULT 0)""")
        # Each site's PV array (#675), beside its latitude/longitude. The default site's
        # stay in Location & Solar's settings (pv_*); these are the other sites'.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(sites)").fetchall()]
        for c in ("pv_kwp", "pv_tilt", "pv_azimuth"):
            if c not in cols:
                self._conn.execute(f"ALTER TABLE sites ADD COLUMN {c} REAL")
        self._conn.commit()

    def _migrate_meters(self) -> None:
        """The connection point: AC type + fixed rated amperage + meter number, belonging
        to one site, supplied by one utility, priced by 0..1 tariff (utility/tariff filled
        by the later Utility+Tariff feature)."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS meters(
                   id TEXT PRIMARY KEY,
                   site_id TEXT NOT NULL DEFAULT '',
                   utility_id TEXT, tariff_id TEXT,
                   name TEXT NOT NULL DEFAULT 'Meter 1',
                   meter_number TEXT NOT NULL DEFAULT '',
                   ac_type TEXT NOT NULL DEFAULT 'single',
                   rated_amps REAL,
                   pto_status TEXT NOT NULL DEFAULT 'unknown',
                   timezone TEXT NOT NULL DEFAULT '',
                   is_default INTEGER NOT NULL DEFAULT 0,
                   created_at REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL DEFAULT 0)""")
        self._conn.commit()

    def _migrate_gateway_meter(self) -> None:
        """Gateway → Meter link (a gateway connects to exactly one meter; its site is
        derived via the meter). Additive column on the existing gateways table."""
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(gateways)").fetchall()]
        if "meter_id" not in cols:
            self._conn.execute("ALTER TABLE gateways ADD COLUMN meter_id TEXT")
        # The aGate serial, locked to the gateway the first time it reports it (#381).
        # Empty until then; one gateway per serial.
        if "serial" not in cols:
            self._conn.execute("ALTER TABLE gateways ADD COLUMN serial TEXT NOT NULL DEFAULT ''")
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS gateways_serial "
                           "ON gateways(serial) WHERE serial != ''")
        self._conn.commit()

    def lock_gateway_serial(self, gw_id: str, serial: str, mock: bool = False) -> tuple[str, str]:
        """Lock ``serial`` to gateway ``gw_id`` the first time the aGate reports it (#381).
        Returns ``(outcome, detail)``: ``("locked"|"ok", serial)``; ``("mismatch", the
        serial it is locked to)``; ``("duplicate", the id of the gateway that has it)``;
        or ``("unregistered", "")`` when ``gw_id`` has no roster row.

        ``mock``: a mock gateway's aGate is the bridge's own emulator, so a change from one
        emulator serial to another (both ``MOCK…``) re-locks instead of stopping it.
        franklinwh-direct-connect-api 0.8.0 renamed them ``MOCK…`` → ``MOCKL…``."""
        serial = (serial or "").strip()
        with self._lock:
            row = self._conn.execute(
                "SELECT serial FROM gateways WHERE id=?", (gw_id,)).fetchone()
            if row is None:
                return ("unregistered", "")
            have = row[0] or ""
            if have and have.upper() == serial.upper():
                return ("ok", have)
            if have and not (mock and have.upper().startswith("MOCK")
                             and serial.upper().startswith("MOCK")):
                return ("mismatch", have)
            other = self._conn.execute(
                "SELECT id FROM gateways WHERE upper(serial)=upper(?) AND id!=?",
                (serial, gw_id)).fetchone()
            if other:
                return ("duplicate", other[0])
            self._conn.execute("UPDATE gateways SET serial=?, updated_at=? WHERE id=?",
                               (serial, time.time(), gw_id))
            self._conn.commit()
            return ("locked", serial)

    def sites(self) -> list[dict]:
        with self._lock:
            return self._ha_rows(self._conn.execute(
                "SELECT * FROM sites ORDER BY is_default DESC, name"))

    def site(self, sid: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute("SELECT * FROM sites WHERE id=?", (sid,)))
        return rows[0] if rows else None

    def create_site(self, *, sid: str, name: str, timezone: str = "", latitude=None,
                    longitude=None, postcode: str = "", currency: str = "", region: str = "",
                    is_default: bool = False, now: float | None = None) -> dict:
        ts = float(now if now is not None else time.time())
        with self._lock:
            if is_default:
                self._conn.execute("UPDATE sites SET is_default=0")
            self._conn.execute(
                "INSERT INTO sites(id,name,timezone,latitude,longitude,postcode,currency,"
                "region,is_default,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (sid, name, timezone, latitude, longitude, postcode, currency, region,
                 int(is_default), ts, ts))
            self._conn.commit()
        return self.site(sid)

    def update_site(self, sid: str, **fields) -> dict | None:
        allowed = {"name", "timezone", "latitude", "longitude", "postcode", "currency",
                   "region", "is_default"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.site(sid)
        with self._lock:
            if sets.get("is_default"):
                self._conn.execute("UPDATE sites SET is_default=0")
            if "is_default" in sets:
                sets["is_default"] = int(bool(sets["is_default"]))
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(f"UPDATE sites SET {cols}, updated_at=? WHERE id=?",
                               (*sets.values(), time.time(), sid))
            self._conn.commit()
        return self.site(sid)

    #: A site's location and PV array (#675); None clears one (the PV size then comes
    #: from the site's gateways).
    SITE_LOCATION = ("latitude", "longitude", "pv_kwp", "pv_tilt", "pv_azimuth")

    def set_site_location(self, sid: str, **fields) -> dict | None:
        sets = {k: v for k, v in fields.items() if k in self.SITE_LOCATION}
        if sets:
            with self._lock:
                cols = ", ".join(f"{k}=?" for k in sets)
                self._conn.execute(f"UPDATE sites SET {cols}, updated_at=? WHERE id=?",
                                   (*sets.values(), time.time(), sid))
                self._conn.commit()
        return self.site(sid)

    def delete_site(self, sid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM sites WHERE id=?", (sid,))
            self._conn.commit()
            return cur.rowcount > 0

    def meters(self, *, site_id: str | None = None) -> list[dict]:
        q = "SELECT * FROM meters"; args: list = []
        if site_id is not None:
            q += " WHERE site_id=?"; args.append(site_id)
        q += " ORDER BY is_default DESC, name"
        with self._lock:
            return self._ha_rows(self._conn.execute(q, args))

    def meter(self, mid: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute("SELECT * FROM meters WHERE id=?", (mid,)))
        return rows[0] if rows else None

    def create_meter(self, *, mid: str, site_id: str, name: str = "Meter 1",
                     meter_number: str = "", ac_type: str = "single", rated_amps=None,
                     utility_id=None, tariff_id=None, pto_status: str = "unknown",
                     pto_reference: str = "", timezone: str = "", is_default: bool = False,
                     now: float | None = None) -> dict:
        ts = float(now if now is not None else time.time())
        with self._lock:
            if is_default:
                self._conn.execute("UPDATE meters SET is_default=0 WHERE site_id=?", (site_id,))
            self._conn.execute(
                "INSERT INTO meters(id,site_id,utility_id,tariff_id,name,meter_number,ac_type,"
                "rated_amps,pto_status,pto_reference,timezone,is_default,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, site_id, utility_id, tariff_id, name, meter_number, ac_type, rated_amps,
                 pto_status, pto_reference, timezone, int(is_default), ts, ts))
            self._conn.commit()
        return self.meter(mid)

    def update_meter(self, mid: str, **fields) -> dict | None:
        allowed = {"site_id", "utility_id", "tariff_id", "name", "meter_number", "ac_type",
                   "rated_amps", "pto_status", "pto_reference", "timezone", "is_default"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.meter(mid)
        with self._lock:
            if sets.get("is_default"):
                row = self.meter(mid)
                self._conn.execute("UPDATE meters SET is_default=0 WHERE site_id=?",
                                   (sets.get("site_id") or (row or {}).get("site_id") or "",))
            if "is_default" in sets:
                sets["is_default"] = int(bool(sets["is_default"]))
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(f"UPDATE meters SET {cols}, updated_at=? WHERE id=?",
                               (*sets.values(), time.time(), mid))
            self._conn.commit()
        return self.meter(mid)

    def delete_meter(self, mid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM meters WHERE id=?", (mid,))
            self._conn.commit()
            return cur.rowcount > 0

    def ensure_default_site_meter(self) -> dict:
        """First-boot: guarantee one default Site + Meter and attach any unassigned gateway
        to the default meter. Idempotent; single-site installs never see the difference."""
        import uuid as _uuid
        made = {"site": False, "meter": False, "attached": 0}
        with self._lock:
            n_sites = self._conn.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
            n_meters = self._conn.execute("SELECT COUNT(*) FROM meters").fetchone()[0]
        if not n_sites:
            self.create_site(sid="site_" + _uuid.uuid4().hex[:8], name="Home", is_default=True)
            made["site"] = True
        default_site = next((s for s in self.sites() if s.get("is_default")), (self.sites() or [None])[0])
        if not n_meters and default_site:
            self.create_meter(mid="meter_" + _uuid.uuid4().hex[:8], site_id=default_site["id"],
                              name="Meter 1", is_default=True)
            made["meter"] = True
        default_meter = None
        if default_site:
            ms = self.meters(site_id=default_site["id"])
            default_meter = next((m for m in ms if m.get("is_default")), (ms or [None])[0])
        if default_meter:
            with self._lock:
                cur = self._conn.execute(
                    "UPDATE gateways SET meter_id=? WHERE meter_id IS NULL OR meter_id=''",
                    (default_meter["id"],))
                self._conn.commit()
                made["attached"] = cur.rowcount
        return made

    # ── utilities + tariffs (the supplier + its rate plans) ───────────────────
    _TARIFF_JSON = ("pricing", "demand_window", "bonus_window", "charge_window", "fixed_charges")

    def _migrate_utilities(self) -> None:
        """The electricity supplier: retailer + network/DNSP + the plan-level export/charge
        permissions. A meter is supplied by one utility; a utility offers many tariffs."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS utilities(
                   id TEXT PRIMARY KEY,
                   name TEXT NOT NULL DEFAULT '',
                   network_dnsp TEXT NOT NULL DEFAULT '',
                   country TEXT NOT NULL DEFAULT '',
                   plan_type TEXT NOT NULL DEFAULT 'unknown',
                   export_allowed INTEGER NOT NULL DEFAULT 1,
                   solar_export_allowed INTEGER NOT NULL DEFAULT 1,
                   battery_export_allowed INTEGER NOT NULL DEFAULT 1,
                   export_limit_kw REAL,
                   charging_allowed INTEGER NOT NULL DEFAULT 1,
                   discharging_allowed INTEGER NOT NULL DEFAULT 1,
                   created_at REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL DEFAULT 0)""")
        self._conn.commit()

    def _migrate_tariffs(self) -> None:
        """A rate plan under a utility: the seasonal-TOU/tiered rate model (`pricing`), the
        demand/bonus/export-charge windows, fixed charges, and the billing-cycle day."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS tariffs(
                   id TEXT PRIMARY KEY,
                   utility_id TEXT NOT NULL DEFAULT '',
                   name TEXT NOT NULL DEFAULT '',
                   pricing TEXT, demand_window TEXT, bonus_window TEXT, charge_window TEXT,
                   fixed_charges TEXT,
                   billing_cycle_day INTEGER NOT NULL DEFAULT 1,
                   plan_version TEXT NOT NULL DEFAULT '',
                   created_at REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL DEFAULT 0)""")
        self._conn.commit()

    def _decode_tariff(self, row: dict | None) -> dict | None:
        if row is None:
            return None
        import json as _json
        for k in self._TARIFF_JSON:
            v = row.get(k)
            if isinstance(v, str) and v:
                try:
                    row[k] = _json.loads(v)
                except Exception:  # noqa: BLE001
                    row[k] = None
            elif not v:
                row[k] = None
        return row

    def utilities(self) -> list[dict]:
        with self._lock:
            return self._ha_rows(self._conn.execute("SELECT * FROM utilities ORDER BY name"))

    def utility(self, uid: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute("SELECT * FROM utilities WHERE id=?", (uid,)))
        return rows[0] if rows else None

    def create_utility(self, *, uid: str, name: str = "", now: float | None = None, **fields) -> dict:
        ts = float(now if now is not None else time.time())
        allowed = ("network_dnsp", "country", "plan_type", "export_allowed",
                   "solar_export_allowed", "battery_export_allowed", "export_limit_kw",
                   "charging_allowed", "discharging_allowed", "export_note", "effective_start", "effective_end")
        for k in ("effective_start", "effective_end"):   # a blank date is no date
            if fields.get(k) == "":
                fields[k] = None
        cols = ["id", "name", "created_at", "updated_at"] + [k for k in allowed if k in fields]
        vals = [uid, name, ts, ts] + [fields[k] for k in allowed if k in fields]
        with self._lock:
            self._conn.execute(
                f"INSERT INTO utilities({','.join(cols)}) VALUES ({','.join('?'*len(cols))})", vals)
            self._conn.commit()
        return self.utility(uid)

    def update_utility(self, uid: str, **fields) -> dict | None:
        allowed = {"name", "network_dnsp", "country", "plan_type", "export_allowed",
                   "solar_export_allowed", "battery_export_allowed", "export_limit_kw",
                   "charging_allowed", "discharging_allowed", "export_note", "effective_start", "effective_end"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        for k in ("effective_start", "effective_end"):   # blank clears it (until blank = current)
            if sets.get(k) == "":
                sets[k] = None
        if not sets:
            return self.utility(uid)
        for k in ("export_allowed", "solar_export_allowed", "battery_export_allowed",
                  "charging_allowed", "discharging_allowed"):
            if k in sets:
                sets[k] = int(bool(sets[k]))
        with self._lock:
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(f"UPDATE utilities SET {cols}, updated_at=? WHERE id=?",
                               (*sets.values(), time.time(), uid))
            self._conn.commit()
        return self.utility(uid)

    def delete_utility(self, uid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM utilities WHERE id=?", (uid,))
            self._conn.commit()
            return cur.rowcount > 0

    def tariffs(self, *, utility_id: str | None = None) -> list[dict]:
        q = "SELECT * FROM tariffs"; args: list = []
        if utility_id is not None:
            q += " WHERE utility_id=?"; args.append(utility_id)
        q += " ORDER BY name"
        with self._lock:
            rows = self._ha_rows(self._conn.execute(q, args))
        return [self._decode_tariff(r) for r in rows]

    def tariff(self, tid: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute("SELECT * FROM tariffs WHERE id=?", (tid,)))
        return self._decode_tariff(rows[0]) if rows else None

    def create_tariff(self, *, tid: str, utility_id: str, name: str = "",
                      billing_cycle_day: int = 1, plan_version: str = "",
                      effective_start: str | None = None, effective_end: str | None = None,
                      meter_id: str | None = None,
                      now: float | None = None, **json_fields) -> dict:
        import json as _json
        ts = float(now if now is not None else time.time())
        j = {k: (_json.dumps(json_fields[k]) if json_fields.get(k) is not None else None)
             for k in self._TARIFF_JSON}
        with self._lock:
            self._conn.execute(
                "INSERT INTO tariffs(id,utility_id,name,pricing,demand_window,bonus_window,"
                "charge_window,fixed_charges,billing_cycle_day,plan_version,effective_start,"
                "effective_end,meter_id,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, utility_id, name, j["pricing"], j["demand_window"], j["bonus_window"],
                 j["charge_window"], j["fixed_charges"], int(billing_cycle_day), plan_version,
                 effective_start or None, effective_end or None, meter_id or None, ts, ts))
            self._conn.commit()
        return self.tariff(tid)

    def update_tariff(self, tid: str, **fields) -> dict | None:
        import json as _json
        scalar = {"utility_id", "name", "billing_cycle_day", "plan_version", "effective_start",
                  "effective_end", "meter_id"}
        sets: dict = {}
        for k, v in fields.items():
            if k in scalar and v is not None:
                sets[k] = int(v) if k == "billing_cycle_day" else v
            elif k in self._TARIFF_JSON and v is not None:
                sets[k] = _json.dumps(v)
        if not sets:
            return self.tariff(tid)
        with self._lock:
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(f"UPDATE tariffs SET {cols}, updated_at=? WHERE id=?",
                               (*sets.values(), time.time(), tid))
            self._conn.commit()
        return self.tariff(tid)

    def set_tariff_dates(self, tid: str, start: str | None, end: str | None) -> None:
        """Set both effective dates, None included (update_tariff skips None: an open end
        must be writable)."""
        with self._lock:
            self._conn.execute("UPDATE tariffs SET effective_start=?, effective_end=?, "
                               "updated_at=? WHERE id=?", (start, end, time.time(), tid))
            self._conn.commit()

    def set_meter_plan(self, mid: str, utility_id: str | None, tariff_id: str | None) -> None:
        """Point a meter at a tariff (and its utility), or at none (update_meter skips None)."""
        with self._lock:
            self._conn.execute("UPDATE meters SET utility_id=?, tariff_id=?, updated_at=? "
                               "WHERE id=?", (utility_id, tariff_id, time.time(), mid))
            self._conn.commit()

    def delete_tariff(self, tid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM tariffs WHERE id=?", (tid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ── notification devices ─────────────────────────────────────────────────
    # A named target: alias + which HA instance + which notify.* service. Separate
    # from the instance itself because one HA exposes many targets (a phone, a
    # speaker, a persistent notification) and each needs its own on/off WITHOUT
    # being deleted — turning a device off for a week should not lose its config.
    def _migrate_notify_devices(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS notify_devices(
                   id TEXT PRIMARY KEY,
                   alias TEXT NOT NULL,
                   instance_id TEXT NOT NULL,
                   service TEXT NOT NULL,
                   enabled INTEGER NOT NULL DEFAULT 1,
                   created_at REAL NOT NULL DEFAULT 0,
                   updated_at REAL NOT NULL DEFAULT 0)"""
        )
        # #281 device shape: `kind` sets the row's icon; `user_id` is the bridge account
        # the device belongs to, for Send to a role (#763).
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(notify_devices)")]
        if "kind" not in cols:
            self._conn.execute(
                "ALTER TABLE notify_devices ADD COLUMN kind TEXT NOT NULL DEFAULT 'other'")
        if "user_id" not in cols:
            self._conn.execute("ALTER TABLE notify_devices ADD COLUMN user_id TEXT")
        # Who each trigger (or, later, alert code) notifies (#281):
        # {"type": "all"} | {"type": "device", "ids": [...]} | {"type": "role", "role": ...}.
        # No row means all devices.
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS alert_targets(
                   code TEXT PRIMARY KEY,
                   target_json TEXT NOT NULL)""")
        self._conn.commit()

    def alert_targets(self) -> dict[str, dict]:
        with self._lock:
            rows = self._conn.execute("SELECT code, target_json FROM alert_targets").fetchall()
        return {code: json.loads(t) for code, t in rows}

    def set_alert_target(self, code: str, target: dict) -> None:
        with self._lock:
            if target.get("type") == "all":
                self._conn.execute("DELETE FROM alert_targets WHERE code=?", (code,))
            else:
                self._conn.execute(
                    "INSERT INTO alert_targets(code, target_json) VALUES (?,?) "
                    "ON CONFLICT(code) DO UPDATE SET target_json=excluded.target_json",
                    (code, json.dumps(target)))
            self._conn.commit()

    def notify_devices(self) -> list[dict]:
        with self._lock:
            return self._ha_rows(self._conn.execute(
                "SELECT * FROM notify_devices ORDER BY alias"))

    def notify_device(self, dev_id: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute(
                "SELECT * FROM notify_devices WHERE id=?", (dev_id,)))
        return rows[0] if rows else None

    def create_notify_device(self, *, dev_id: str, alias: str, instance_id: str,
                             service: str, enabled: bool = True, kind: str = "other",
                             now: float | None = None, user_id: str | None = None) -> dict:
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._conn.execute(
                "INSERT INTO notify_devices(id,alias,instance_id,service,enabled,kind,"
                "created_at,updated_at,user_id) VALUES (?,?,?,?,?,?,?,?,?)",
                (dev_id, alias, instance_id, service, int(enabled), kind, ts, ts, user_id or None))
            self._conn.commit()
        return self.notify_device(dev_id)

    def update_notify_device(self, dev_id: str, **fields) -> dict | None:
        allowed = {"alias", "instance_id", "service", "enabled", "kind", "user_id"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.notify_device(dev_id)
        if "enabled" in sets:
            sets["enabled"] = int(bool(sets["enabled"]))
        with self._lock:
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(
                f"UPDATE notify_devices SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), time.time(), dev_id))
            self._conn.commit()
        return self.notify_device(dev_id)

    def delete_notify_device(self, dev_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM notify_devices WHERE id=?", (dev_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ── schedules ────────────────────────────────────────────────────────────
    # `spec` holds the whole entry as JSON (trigger, action, conditions, HA
    # actions). Kept as one document rather than a dozen columns because the
    # shape is still moving; the columns here are only what queries need.
    def _migrate_schedules(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS schedules(
                   id TEXT PRIMARY KEY,
                   name TEXT NOT NULL,
                   enabled INTEGER NOT NULL DEFAULT 1,
                   spec TEXT NOT NULL,
                   last_fired_ts REAL,
                   last_fired_day TEXT,
                   last_result TEXT,
                   created_at REAL NOT NULL DEFAULT 0,
                   updated_at REAL NOT NULL DEFAULT 0)"""
        )
        self._conn.commit()

    def _sched_row(self, r: dict) -> dict:
        out = dict(r)
        try:
            out.update(json.loads(out.pop("spec") or "{}"))
        except (ValueError, TypeError):
            out["spec_error"] = "stored spec is not valid JSON"
        out["enabled"] = bool(out.get("enabled"))
        return out

    def schedules(self) -> list[dict]:
        with self._lock:
            rows = self._ha_rows(self._conn.execute(
                "SELECT * FROM schedules ORDER BY name"))
        return [self._sched_row(r) for r in rows]

    def schedule_specs(self) -> list[tuple[str, dict]]:
        """Each schedule's id and stored spec as saved (for one-off moves, #576)."""
        with self._lock:
            rows = self._conn.execute("SELECT id, spec FROM schedules").fetchall()
        out = []
        for sid, raw in rows:
            try:
                out.append((sid, json.loads(raw or "{}")))
            except (ValueError, TypeError):
                continue
        return out

    def schedule(self, sid: str) -> dict | None:
        with self._lock:
            rows = self._ha_rows(self._conn.execute(
                "SELECT * FROM schedules WHERE id=?", (sid,)))
        return self._sched_row(rows[0]) if rows else None

    def create_schedule(self, *, sid: str, name: str, spec: dict,
                        enabled: bool = True, now: float | None = None) -> dict:
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._conn.execute(
                "INSERT INTO schedules(id,name,enabled,spec,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?)",
                (sid, name, int(enabled), json.dumps(spec), ts, ts))
            self._conn.commit()
        return self.schedule(sid)

    def update_schedule(self, sid: str, *, name: str | None = None,
                        enabled: bool | None = None,
                        spec: dict | None = None) -> dict | None:
        sets: dict[str, Any] = {}
        if name is not None:
            sets["name"] = name
        if enabled is not None:
            sets["enabled"] = int(bool(enabled))
        if spec is not None:
            sets["spec"] = json.dumps(spec)
        if not sets:
            return self.schedule(sid)
        with self._lock:
            cols = ", ".join(f"{k}=?" for k in sets)
            self._conn.execute(
                f"UPDATE schedules SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), time.time(), sid))
            self._conn.commit()
        return self.schedule(sid)

    def delete_schedule(self, sid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM schedules WHERE id=?", (sid,))
            self._conn.commit()
            return cur.rowcount > 0

    def mark_schedule_fired(self, sid: str, day: str, result: str,
                            now: float | None = None) -> None:
        """Record the outcome — including a failure, so the UI can show WHY an
        entry did nothing rather than leaving the user to guess."""
        with self._lock:
            self._conn.execute(
                "UPDATE schedules SET last_fired_ts=?, last_fired_day=?, last_result=? "
                "WHERE id=?",
                (float(now if now is not None else time.time()), day, result, sid))
            self._conn.commit()

    # ── exposed HA entities ──────────────────────────────────────────────────
    # Which entities the user has marked visible/exposed. A HA can have thousands;
    # this is just the allowlist, keyed "<instance_id>:<entity_id>".
    def _migrate_ha_exposed(self) -> None:
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS ha_exposed(key TEXT PRIMARY KEY)")
        self._conn.commit()

    def ha_exposed_ids(self) -> set:
        with self._lock:
            return {r[0] for r in self._conn.execute("SELECT key FROM ha_exposed")}

    def set_ha_exposed(self, instance_id: str, entity_id: str, exposed: bool) -> None:
        key = f"{instance_id}:{entity_id}"
        with self._lock:
            if exposed:
                self._conn.execute(
                    "INSERT OR IGNORE INTO ha_exposed(key) VALUES (?)", (key,))
            else:
                self._conn.execute("DELETE FROM ha_exposed WHERE key=?", (key,))
            self._conn.commit()

    # ── schedule fire history ────────────────────────────────────────────────
    # Every fire (or skip, when run manually) is logged so a schedule that did
    # nothing can say why — the recurring complaint about schedulers.
    def _migrate_schedule_log(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS schedule_log(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts REAL NOT NULL,
                   schedule_id TEXT NOT NULL,
                   name TEXT,
                   status TEXT,
                   result TEXT)"""
        )
        # The stream was one undifferentiated list, and the measurement that forced
        # this split is worth keeping: execution was 2.2% of rows (9 of 405) while
        # `gated` alone was 76%. Under ONE 2000-row cap, routine chatter evicts the
        # errors long before they age out — the records that matter are the first to
        # go. `severity` gives each class its own budget.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(schedule_log)")]
        if "severity" not in cols:
            self._conn.execute(
                "ALTER TABLE schedule_log ADD COLUMN severity TEXT NOT NULL DEFAULT 'event'")
            # Backfill: classify what is already there rather than calling it all 'event'.
            self._conn.execute(
                "UPDATE schedule_log SET severity='error' WHERE status IN "
                "('error','failed','missed')")
            self._conn.execute(
                "UPDATE schedule_log SET severity='exception' WHERE status='exception'")
        # Which gateway's tick wrote the row (#205). A rule with gateway scope "all" writes
        # one row per gateway, and without this they could not be told apart. Rows from
        # before, and events that belong to no gateway (created, edited), are ''.
        if "gateway_id" not in cols:
            self._conn.execute(
                "ALTER TABLE schedule_log ADD COLUMN gateway_id TEXT NOT NULL DEFAULT ''")
        # Where the schedule came from (owner 2026-11-24): its ``origin`` tag
        # (``smart_dispatch``) or ``user``, set when the row is written so a run stays told
        # apart after its schedule is gone. Rows from before: from the schedules still
        # there, and Smart Dispatch's own created/replaced rows.
        if "source" not in cols:
            self._conn.execute(
                "ALTER TABLE schedule_log ADD COLUMN source TEXT NOT NULL DEFAULT 'user'")
            for sid, raw in self._conn.execute("SELECT id, spec FROM schedules").fetchall():
                try:
                    origin = json.loads(raw or "{}").get("origin")
                except (ValueError, TypeError, AttributeError):
                    continue
                if origin:
                    self._conn.execute("UPDATE schedule_log SET source=? WHERE schedule_id=?",
                                       (origin, sid))
            self._conn.execute(
                "UPDATE schedule_log SET source='smart_dispatch' WHERE result IN "
                "('created by Smart Dispatch', 'replaced by Smart Dispatch')")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_sched_log ON schedule_log(ts DESC)")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_sched_log_sev ON schedule_log(severity, ts DESC)")
        self._conn.commit()

    #: Which class each status belongs to. `event` is the routine narrative, `error` is
    #: a run that did not do what it said, `exception` is the bridge itself misbehaving
    #: — a bug, not a condition. Anything unlisted is an event: a new status should not
    #: silently claim the scarce error budget.
    LOG_SEVERITY: dict[str, str] = {
        "error": "error", "failed": "error", "missed": "error",
        # An UNKNOWN outcome is louder than a failure, not quieter: the write may
        # have landed and nobody can say what the device is doing (phase 3).
        "unknown": "error",
        "exception": "exception",
    }

    #: Rows kept per class. The error and exception budgets are small in absolute terms
    #: and enormous relative to how often they should occur — which is the point: a
    #: chatty `gated` stream can no longer push a failure out of the record.
    LOG_CAP: dict[str, int] = {"event": 2000, "error": 1000, "exception": 500}

    def log_schedule_event(self, schedule_id: str, name: str, status: str,
                           result: str, now: float | None = None,
                           severity: str | None = None, gateway_id: str = "") -> None:
        """Record one schedule event, capped WITHIN its class (see LOG_CAP)."""
        sev = severity or self.LOG_SEVERITY.get(status, "event")
        if sev not in self.LOG_CAP:
            sev = "event"
        with self._lock:
            row = self._conn.execute("SELECT spec FROM schedules WHERE id=?",
                                     (schedule_id,)).fetchone()
            try:
                source = (json.loads(row[0] or "{}").get("origin") if row else None) or "user"
            except (ValueError, TypeError, AttributeError):
                source = "user"
            self._conn.execute(
                "INSERT INTO schedule_log(ts, schedule_id, name, status, result, severity,"
                " gateway_id, source) VALUES (?,?,?,?,?,?,?,?)",
                (float(now if now is not None else time.time()),
                 schedule_id, name, status, result, sev, gateway_id or "", source))
            # Per-class cap: pruning only within the class that just grew means routine
            # chatter cannot evict an error, which a single shared cap guaranteed.
            self._conn.execute(
                "DELETE FROM schedule_log WHERE severity=? AND id NOT IN "
                "(SELECT id FROM schedule_log WHERE severity=? ORDER BY ts DESC LIMIT ?)",
                (sev, sev, self.LOG_CAP[sev]))
            self._conn.commit()

    def schedule_log(self, *, limit: int = 100, schedule_id: str | None = None,
                     status: str | None = None,
                     severity: str | None = None,
                     source: str | None = None) -> list[dict]:
        q = ("SELECT ts, schedule_id, name, status, result, severity, gateway_id, source "
             "FROM schedule_log")
        clauses, args = [], []
        if schedule_id:
            clauses.append("schedule_id=?"); args.append(schedule_id)
        if status:
            clauses.append("status=?"); args.append(status)
        if severity:
            clauses.append("severity=?"); args.append(severity)
        if source:
            clauses.append("source=?"); args.append(source)
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY ts DESC LIMIT ?"
        args.append(max(1, min(limit, 500)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ── connectivity history (RUNTIME_DESIGN §6.9, phase 2b) ─────────────────
    #: Consecutive failures before the link is declared down. The verdict was one
    #: sample — a single timed-out login flipped the UI to Offline while Modbus was
    #: still up and the data still fresh. The TRANSITION is the event, not the sample.
    LINK_STRIKES = 3

    #: Outage history is pruned by TIME, never by row count. A row cap would evict the
    #: long outages first, which is exactly the schedule_log mistake (§6.5) wearing a
    #: different hat — and the long ones are the only interesting ones.
    LINK_RETENTION_DAYS = 90

    #: A probe's verdict. `unknown` is NOT a failure dressed up: "connection refused"
    #: is the device answering, a timeout is nobody answering, and flattening both to
    #: False is what let a screen report Offline beside live values.
    LINK_OUTCOMES = ("ok", "failed", "unknown")

    #: The legs the poll cycle actually measures, named. "Connection history" meant
    #: nothing until it said WHICH connection — there are several, and the poller had
    #: been measuring three of them every cycle while recording only one.
    #:
    #: Not here, and deliberately: the aGate's own uplink to the FranklinWH cloud
    #: (:8883), the FleetView cloud API, and the MQTT broker. None is probed by the
    #: poll cycle, so recording them would mean inventing a probe rather than writing
    #: down a measurement already taken.
    LINK_LEGS: dict[str, str] = {
        "local_9000": "Direct Connect API — bridge to aGate",
        "modbus_502": "Modbus TCP — bridge to aGate's Modbus TCP Server",
        "icmp": "ICMP ping — bridge to aGate",
    }

    def _migrate_link_history(self) -> None:
        """Per-gateway link state + an outage log.

        None of this was recorded. "When did it first connect", "how long has this
        outage run", "how many retries" were unanswerable not because no screen showed
        them but because nothing wrote them down — so every outage was unrecoverable
        the moment it ended.
        """
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS link_state(
                   gateway_id TEXT NOT NULL,
                   leg TEXT NOT NULL DEFAULT 'local_9000',
                   state TEXT NOT NULL DEFAULT 'unknown',
                   first_ok_ts REAL, last_ok_ts REAL, last_probe_ts REAL,
                   down_since_ts REAL,
                   first_fail_ts REAL,
                   consecutive_failures INTEGER NOT NULL DEFAULT 0,
                   probes INTEGER NOT NULL DEFAULT 0,
                   failures INTEGER NOT NULL DEFAULT 0,
                   unknowns INTEGER NOT NULL DEFAULT 0,
                   missed_polls INTEGER NOT NULL DEFAULT 0,
                   last_outcome TEXT, last_error TEXT, last_latency_ms REAL,
                   PRIMARY KEY(gateway_id, leg))"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS link_outages(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   gateway_id TEXT NOT NULL,
                   leg TEXT NOT NULL DEFAULT 'local_9000',
                   started_ts REAL NOT NULL,
                   ended_ts REAL,
                   attempts INTEGER NOT NULL DEFAULT 0,
                   unknowns INTEGER NOT NULL DEFAULT 0,
                   last_error TEXT)"""
        )
        # CREATE TABLE IF NOT EXISTS is a no-op on a table that already exists, so a
        # database written by the single-leg version keeps its old shape and every
        # query naming `leg` fails. SQLite cannot ALTER a primary key, so the table is
        # rebuilt — carrying existing rows across as the leg they were actually
        # measuring (:9000), rather than discarding history to make a migration easy.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(link_state)")]
        if cols and "leg" not in cols:
            keep = [c for c in cols if c != "leg"]
            self._conn.execute("ALTER TABLE link_state RENAME TO link_state_old")
            self._conn.execute(
                """CREATE TABLE link_state(
                       gateway_id TEXT NOT NULL,
                       leg TEXT NOT NULL DEFAULT 'local_9000',
                       state TEXT NOT NULL DEFAULT 'unknown',
                       first_ok_ts REAL, last_ok_ts REAL, last_probe_ts REAL,
                       down_since_ts REAL,
                       first_fail_ts REAL,
                       consecutive_failures INTEGER NOT NULL DEFAULT 0,
                       probes INTEGER NOT NULL DEFAULT 0,
                       failures INTEGER NOT NULL DEFAULT 0,
                       unknowns INTEGER NOT NULL DEFAULT 0,
                       missed_polls INTEGER NOT NULL DEFAULT 0,
                       last_outcome TEXT, last_error TEXT, last_latency_ms REAL,
                       PRIMARY KEY(gateway_id, leg))"""
            )
            cl = ", ".join(keep)
            self._conn.execute(
                f"INSERT INTO link_state(leg, {cl}) SELECT 'local_9000', {cl} FROM link_state_old")
            self._conn.execute("DROP TABLE link_state_old")

        ocols = [r[1] for r in self._conn.execute("PRAGMA table_info(link_outages)")]
        if ocols and "leg" not in ocols:
            self._conn.execute(
                "ALTER TABLE link_outages ADD COLUMN leg TEXT NOT NULL DEFAULT 'local_9000'")

        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_outage_gw ON link_outages(gateway_id, started_ts DESC)")
        self._conn.commit()

    #: Hourly buckets kept. 90 days matches the outage retention, and is enough to see
    #: a weekly cycle and whether a change helped — the question the bridge could not
    #: answer when it found 38 TIME_WAIT sockets a minute, because nothing was counting.
    LINK_HOURLY_DAYS = 90

    def _migrate_link_hourly(self) -> None:
        """Per-gateway, per-leg, per-hour rollup.

        `link_state` answers "what is true now" and `link_outages` "when was it down".
        Neither answers "is this getting better or worse", which is what a before/after
        measurement needs — and it is the shape the Modbus Bridge adopted too, so the
        two bridges' numbers can be compared rather than merely coexisting.

        Latency is kept as count/sum/max plus a small reservoir, not as a percentile:
        percentiles cannot be merged across buckets, so storing them would make the
        daily and weekly views wrong in a way nobody would notice.
        """
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS link_hourly(
                   gateway_id TEXT NOT NULL,
                   leg TEXT NOT NULL,
                   hour_ts INTEGER NOT NULL,
                   probes INTEGER NOT NULL DEFAULT 0,
                   ok INTEGER NOT NULL DEFAULT 0,
                   failed INTEGER NOT NULL DEFAULT 0,
                   unknown INTEGER NOT NULL DEFAULT 0,
                   connects INTEGER NOT NULL DEFAULT 0,
                   reconnects INTEGER NOT NULL DEFAULT 0,
                   lat_n INTEGER NOT NULL DEFAULT 0,
                   lat_sum REAL NOT NULL DEFAULT 0,
                   lat_max REAL,
                   lat_samples TEXT,
                   last_error TEXT,
                   PRIMARY KEY(gateway_id, leg, hour_ts))"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_link_hourly ON link_hourly(hour_ts DESC)")
        self._conn.commit()

    #: How many latency samples to keep per bucket for percentiles. Small on purpose —
    #: enough for a usable p50/p95 at 120 probes/hour, cheap to store, and capped so a
    #: busy hour cannot bloat a row.
    LAT_RESERVOIR = 64

    def _roll_hourly(self, gateway_id: str, leg: str, outcome: str,
                     latency_ms: float | None, error: str, ts: float,
                     connects: int = 0, reconnects: int = 0) -> None:
        """Fold one probe into its hour bucket. Never raises — telemetry must not be
        able to break the thing it is measuring."""
        try:
            hour = int(ts // 3600) * 3600
            self._conn.execute(
                "INSERT OR IGNORE INTO link_hourly(gateway_id, leg, hour_ts) VALUES(?,?,?)",
                (gateway_id, leg, hour))
            row = self._conn.execute(
                "SELECT lat_samples FROM link_hourly WHERE gateway_id=? AND leg=? AND hour_ts=?",
                (gateway_id, leg, hour)).fetchone()
            samples = []
            if row and row[0]:
                try:
                    samples = json.loads(row[0])
                except (ValueError, TypeError):
                    samples = []
            if latency_ms is not None and len(samples) < self.LAT_RESERVOIR:
                samples.append(round(float(latency_ms), 1))
            self._conn.execute(
                "UPDATE link_hourly SET probes=probes+1,"
                " ok=ok+?, failed=failed+?, unknown=unknown+?,"
                " connects=connects+?, reconnects=reconnects+?,"
                " lat_n=lat_n+?, lat_sum=lat_sum+?,"
                " lat_max=MAX(COALESCE(lat_max,0), ?), lat_samples=?,"
                " last_error=COALESCE(NULLIF(?,''), last_error)"
                " WHERE gateway_id=? AND leg=? AND hour_ts=?",
                (1 if outcome == "ok" else 0,
                 1 if outcome == "failed" else 0,
                 1 if outcome == "unknown" else 0,
                 int(connects), int(reconnects),
                 1 if latency_ms is not None else 0,
                 float(latency_ms or 0.0), float(latency_ms or 0.0),
                 json.dumps(samples), error,
                 gateway_id, leg, hour))
        except Exception:  # noqa: BLE001
            pass

    def link_hourly(self, gateway_id: str | None = None, *, leg: str | None = None,
                    hours: int = 24, now: float | None = None) -> list[dict]:
        """Hourly rollup, newest first, with percentiles derived from the reservoir."""
        since = int(((now or time.time()) - hours * 3600) // 3600) * 3600
        q = "SELECT * FROM link_hourly WHERE hour_ts>=?"
        args: list = [since]
        if gateway_id:
            q += " AND gateway_id=?"; args.append(gateway_id)
        if leg:
            q += " AND leg=?"; args.append(leg)
        q += " ORDER BY hour_ts DESC, leg"
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        for r in rows:
            s = []
            try:
                s = sorted(json.loads(r.pop("lat_samples") or "[]"))
            except (ValueError, TypeError):
                s = []
            r["lat_avg"] = round(r["lat_sum"] / r["lat_n"], 1) if r["lat_n"] else None
            # Percentiles come from the RESERVOIR, which is capped — so they describe
            # the sampled probes, not every probe. Said plainly rather than implied.
            r["lat_p50"] = s[len(s) // 2] if s else None
            r["lat_p95"] = s[min(len(s) - 1, int(len(s) * 0.95))] if s else None
            r["lat_sampled"] = len(s)
            r["label"] = self.LINK_LEGS.get(r.get("leg") or "", r.get("leg") or "")
        return rows

    def prune_link_hourly(self, *, days: int | None = None, now: float | None = None) -> int:
        d = int(self.LINK_HOURLY_DAYS if days is None else days)
        cutoff = float(now if now is not None else time.time()) - d * 86400
        with self._lock:
            cur = self._conn.execute("DELETE FROM link_hourly WHERE hour_ts < ?", (cutoff,))
            self._conn.commit()
            return cur.rowcount or 0

    def record_link_probe(self, gateway_id: str, outcome: str, *,
                          leg: str = "local_9000",
                          latency_ms: float | None = None, error: str = "",
                          expected_interval_s: float | None = None,
                          strikes: int | None = None, now: float | None = None,
                          connects: int = 0, reconnects: int = 0) -> dict:
        """Record one probe of the bridge→gateway link and return what it changed.

        Returns ``{state, transition, consecutive_failures, outage_s}`` where
        ``transition`` is ``'down'``, ``'up'`` or ``None``. **Callers notify on the
        transition and on nothing else** — alerting on the returned state every tick is
        the alert-spam failure this exists to prevent.

        A gateway is declared down only after ``strikes`` consecutive non-ok probes, and
        recovers on the first ok. `unknown` counts toward the strikes — not knowing is
        not evidence of health — but is tallied separately so a link that times out can
        be told from one that is actively refusing.
        """
        ts = float(now if now is not None else time.time())
        if outcome not in self.LINK_OUTCOMES:
            outcome = "failed"
        n = int(self.LINK_STRIKES if strikes is None else strikes)
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO link_state(gateway_id, leg) VALUES(?,?)",
                (gateway_id, leg))
            cur = self._conn.execute(
                "SELECT * FROM link_state WHERE gateway_id=? AND leg=?", (gateway_id, leg))
            row = dict(zip([c[0] for c in cur.description], cur.fetchone()))

            # Missed polls: a gap wider than the expected cadence means cycles that
            # should have happened did not. Counted from the GAP rather than from a
            # tick, because the cycles that go missing are precisely the ones that
            # never ran to report themselves.
            missed = int(row["missed_polls"] or 0)
            if expected_interval_s and row["last_probe_ts"]:
                gap = ts - float(row["last_probe_ts"])
                missed += max(0, int(gap // float(expected_interval_s)) - 1)

            ok = outcome == "ok"
            streak = 0 if ok else int(row["consecutive_failures"] or 0) + 1
            # When the run of failures BEGAN. The outage is dated from here, not from
            # the strike that confirmed it — otherwise every outage silently
            # under-reports its length by (strikes - 1) poll intervals.
            first_fail = None if ok else (row["first_fail_ts"] or ts)
            was = row["state"] or "unknown"
            # A leg that has never succeeded is `unknown`, not `up`. Holding the
            # previous verdict during the debounce is right for a link that WAS up;
            # for one that has never connected there is no previous verdict to hold,
            # and reporting `up` would be asserting something never observed.
            if ok:
                state = "up"
            elif streak >= n:
                state = "down"
            else:
                state = was if was in ("up", "down") else "unknown"
            transition = None
            down_since = row["down_since_ts"]
            outage_s = None

            if state == "down" and was != "down":
                transition = "down"
                down_since = float(first_fail or ts)
                self._conn.execute(
                    "INSERT INTO link_outages(gateway_id, leg, started_ts, attempts,"
                    " unknowns, last_error) VALUES(?,?,?,?,?,?)",
                    (gateway_id, leg, down_since, streak,
                     1 if outcome == "unknown" else 0, error))
            elif state == "down":
                self._conn.execute(
                    "UPDATE link_outages SET attempts=attempts+1, last_error=?,"
                    " unknowns=unknowns+? WHERE id=(SELECT id FROM link_outages"
                    " WHERE gateway_id=? AND leg=? AND ended_ts IS NULL"
                    " ORDER BY started_ts DESC LIMIT 1)",
                    (error, 1 if outcome == "unknown" else 0, gateway_id, leg))
            elif ok and was == "down":
                transition = "up"
                outage_s = None if not down_since else ts - float(down_since)
                self._conn.execute(
                    "UPDATE link_outages SET ended_ts=? WHERE gateway_id=? AND leg=?"
                    " AND ended_ts IS NULL", (ts, gateway_id, leg))
                down_since = None

            self._conn.execute(
                "UPDATE link_state SET state=?, last_probe_ts=?, consecutive_failures=?,"
                " probes=probes+1, failures=failures+?, unknowns=unknowns+?,"
                " missed_polls=?, last_outcome=?, last_error=?, last_latency_ms=?,"
                " first_ok_ts=COALESCE(first_ok_ts, ?), last_ok_ts=?, down_since_ts=?,"
                " first_fail_ts=? WHERE gateway_id=? AND leg=?",
                (state, ts, streak, 0 if ok else 1, 1 if outcome == "unknown" else 0,
                 missed, outcome, error, latency_ms,
                 ts if ok else None, ts if ok else row["last_ok_ts"], down_since,
                 first_fail, gateway_id, leg))
            # Guarded at the CALL SITE as well as inside _roll_hourly. The inner guard
            # cannot protect against the rollup itself being broken or replaced, and
            # the rule is that telemetry must never break the thing it measures — a
            # lost bucket is a gap in a chart; a lost probe is a gap in the record.
            try:
                self._roll_hourly(gateway_id, leg, outcome, latency_ms, error, ts,
                                  connects=connects, reconnects=reconnects)
            except Exception:  # noqa: BLE001
                pass
            self._conn.commit()
        return {"leg": leg, "state": state, "transition": transition,
                "consecutive_failures": streak, "outage_s": outage_s}

    def link_state(self, gateway_id: str, leg: str = "local_9000") -> dict | None:
        """One leg's recorded state, or None if that leg was never probed."""
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM link_state WHERE gateway_id=? AND leg=?", (gateway_id, leg))
            row = cur.fetchone()
            if row is None:
                return None
            out = dict(zip([c[0] for c in cur.description], row))
        if out.get("down_since_ts"):
            out["down_for_s"] = time.time() - float(out["down_since_ts"])
        out["label"] = self.LINK_LEGS.get(out.get("leg") or "", out.get("leg") or "")
        return out

    def link_states(self, gateway_id: str) -> list[dict]:
        """Every leg recorded for this gateway, in the catalogue's order so the display
        is stable rather than ordered by whichever happened to be probed first."""
        out = [self.link_state(gateway_id, leg) for leg in self.LINK_LEGS]
        return [r for r in out if r]

    def link_outages(self, gateway_id: str | None = None, *, limit: int = 50,
                     leg: str | None = None, open_only: bool = False) -> list[dict]:
        q = "SELECT * FROM link_outages"
        clauses, args = [], []
        if gateway_id:
            clauses.append("gateway_id=?"); args.append(gateway_id)
        if leg:
            clauses.append("leg=?"); args.append(leg)
        if open_only:
            clauses.append("ended_ts IS NULL")
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY started_ts DESC LIMIT ?"
        args.append(max(1, min(limit, 500)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        for r in rows:
            if r.get("ended_ts"):
                r["duration_s"] = float(r["ended_ts"]) - float(r["started_ts"])
            r["label"] = self.LINK_LEGS.get(r.get("leg") or "", r.get("leg") or "")
        return rows

    def prune_link_outages(self, *, days: int | None = None, now: float | None = None) -> int:
        """Age out CLOSED outages. An open one is never pruned, however old — a running
        outage is the live answer to 'how long has this been down'."""
        d = int(self.LINK_RETENTION_DAYS if days is None else days)
        cutoff = float(now if now is not None else time.time()) - d * 86400
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM link_outages WHERE ended_ts IS NOT NULL AND ended_ts < ?",
                (cutoff,))
            self._conn.commit()
            return cur.rowcount or 0

    # ── control audit trail (off-grid / reboot / mode / reserve / modbus) ──────
    def _migrate_control_log(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS control_log(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts REAL NOT NULL,
                   gateway_id TEXT,
                   source TEXT,
                   action TEXT NOT NULL,
                   detail TEXT,
                   result TEXT,
                   ok INTEGER)"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_control_log ON control_log(ts DESC)")
        self._conn.commit()

    def log_control_event(self, action: str, *, gateway_id: str | None = None,
                          source: str = "ui", detail: str = "", result: str = "",
                          ok: bool | None = None, now: float | None = None,
                          outcome: dict | None = None) -> None:
        """Record one consequential control invocation. Never raises.

        A command to the aGate also becomes Home Assistant's Last Command and Last Command
        Result (command_feedback): this trail is the one place commands are recorded.
        ``outcome`` (optional): ``{"result", "message", "detail"}`` when the caller knows
        them better than the result text tells."""
        ts = float(now if now is not None else time.time())
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO control_log(ts, gateway_id, source, action, detail, "
                    "result, ok) VALUES (?,?,?,?,?,?,?)",
                    (ts, gateway_id, source,
                     action, detail, result, None if ok is None else int(bool(ok))))
                # Cap the trail so it cannot grow without bound.
                self._conn.execute(
                    "DELETE FROM control_log WHERE id NOT IN "
                    "(SELECT id FROM control_log ORDER BY ts DESC LIMIT 2000)")
                self._conn.commit()
        except Exception:  # pragma: no cover — auditing must never break a control action
            pass
        try:
            from . import command_feedback
            command_feedback.recorded(action, gateway_id=gateway_id, source=source,
                                      detail=detail, result=result, ok=ok, ts=ts,
                                      outcome=outcome)
        except Exception:  # noqa: BLE001 — feedback must never break a control action
            pass

    def control_log(self, *, limit: int = 100, gateway_id: str | None = None,
                    action: str | None = None) -> list[dict]:
        q = ("SELECT ts, gateway_id, source, action, detail, result, ok "
             "FROM control_log")
        clauses, args = [], []
        if gateway_id:
            clauses.append("gateway_id=?"); args.append(gateway_id)
        if action:
            clauses.append("action=?"); args.append(action)
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY ts DESC LIMIT ?"
        args.append(max(1, min(limit, 500)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ── software version / update history (support bundle) ────────────────────
    def _migrate_version_history(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS version_history(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts REAL NOT NULL,
                   version TEXT,
                   build TEXT)"""
        )
        self._conn.commit()

    def record_version(self, version: str, build: str = "", now: float | None = None) -> bool:
        """Append a row only when version/build changed from the newest one — so this is an
        UPDATE history, not a per-boot log. Returns True if a new row was written."""
        try:
            with self._lock:
                cur = self._conn.execute(
                    "SELECT version, build FROM version_history ORDER BY ts DESC LIMIT 1")
                last = cur.fetchone()
                if last and last[0] == version and last[1] == (build or ""):
                    return False
                self._conn.execute(
                    "INSERT INTO version_history(ts, version, build) VALUES (?,?,?)",
                    (float(now if now is not None else time.time()), version, build or ""))
                self._conn.commit()
                return True
        except Exception:  # pragma: no cover
            return False

    def version_history(self, *, limit: int = 50) -> list[dict]:
        try:
            with self._lock:
                cur = self._conn.execute(
                    "SELECT ts, version, build FROM version_history ORDER BY ts DESC LIMIT ?",
                    (max(1, min(limit, 500)),))
                cols = [c[0] for c in cur.description]
                return [dict(zip(cols, r)) for r in cur.fetchall()]
        except Exception:  # pragma: no cover
            return []

    # ── disclaimer acknowledgements (unofficial-app modal) ─────────────────────
    def _migrate_disclaimer_acks(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS disclaimer_acks(
                   client_id TEXT PRIMARY KEY,
                   ts REAL NOT NULL,
                   ip TEXT,
                   version TEXT)"""
        )
        self._conn.commit()

    def record_disclaimer_ack(self, client_id: str, *, ip: str = "",
                              version: str = "", now: float | None = None) -> None:
        """Persist that a browser agreed to the disclaimer (source of truth for don't-show-again)."""
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT OR REPLACE INTO disclaimer_acks(client_id, ts, ip, version) "
                    "VALUES (?,?,?,?)",
                    (client_id, float(now if now is not None else time.time()), ip, version))
                self._conn.commit()
        except Exception:  # pragma: no cover
            pass

    def disclaimer_agreed_by_anyone(self) -> bool:
        """Has the disclaimer been accepted on this installation at all? (#303)

        The question is asked once per installation, not per browser: a per-browser key
        lives in browser storage, which every new device, address or storage clear loses."""
        try:
            with self._lock:
                return self._conn.execute(
                    "SELECT 1 FROM disclaimer_acks LIMIT 1").fetchone() is not None
        except Exception:  # pragma: no cover
            return False

    def disclaimer_agreed(self, client_id: str) -> bool:
        """Has this client already agreed? (DB is authoritative — survives a localStorage clear.)"""
        if not client_id:
            return False
        try:
            with self._lock:
                cur = self._conn.execute(
                    "SELECT 1 FROM disclaimer_acks WHERE client_id=? LIMIT 1", (client_id,))
                return cur.fetchone() is not None
        except Exception:  # pragma: no cover
            return False

    # ── application logs (Logs tab) — durable in the DB, not a rewritten JSONL file ──
    def _migrate_app_logs(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS app_logs(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts REAL NOT NULL,
                   level TEXT,
                   level_no INTEGER,
                   name TEXT,
                   message TEXT)"""
        )
        self._conn.execute("CREATE INDEX IF NOT EXISTS ix_app_logs_ts ON app_logs(ts DESC)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS ix_app_logs_level ON app_logs(level_no)")
        # Mask a generated first-admin password an older version kept in the stored log.
        for rid, msg in self._conn.execute(
                "SELECT id, message FROM app_logs WHERE message LIKE "
                "'Security: first admin created. Username: admin  Password: %'").fetchall():
            self._conn.execute("UPDATE app_logs SET message=? WHERE id=?",
                               (re.sub(r"Password: \S+", "Password: ********", msg), rid))
        self._conn.commit()

    #: Keep the newest this-many log rows. Bigger than the old 5,000-line file — it's a DB.
    _APP_LOG_CAP = 50000

    def log_line(self, ts: float, level: str, level_no: int, name: str,
                 message: str) -> None:
        """Append one log line. Retention is applied periodically (not every insert, so a
        burst is cheap). Never raises — logging must not break on a DB hiccup."""
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO app_logs(ts, level, level_no, name, message) "
                    "VALUES (?,?,?,?,?)",
                    (float(ts), level, int(level_no), name, message))
                self._app_log_writes = getattr(self, "_app_log_writes", 0) + 1
                if self._app_log_writes % 500 == 0:
                    self._conn.execute(
                        "DELETE FROM app_logs WHERE id NOT IN "
                        "(SELECT id FROM app_logs ORDER BY ts DESC LIMIT ?)",
                        (self._APP_LOG_CAP,))
                self._conn.commit()
        except Exception:  # pragma: no cover — logging must never raise
            pass

    def log_bulk(self, entries: list[dict]) -> int:
        """Batch-insert log rows (used to import the legacy JSONL file once). Returns count."""
        rows = [(float(e.get("ts") or 0), e.get("level") or "", int(e.get("level_no") or 0),
                 e.get("name") or "", e.get("message") or "") for e in entries]
        if not rows:
            return 0
        try:
            with self._lock:
                self._conn.executemany(
                    "INSERT INTO app_logs(ts, level, level_no, name, message) VALUES (?,?,?,?,?)",
                    rows)
                self._conn.execute(
                    "DELETE FROM app_logs WHERE id NOT IN "
                    "(SELECT id FROM app_logs ORDER BY ts DESC LIMIT ?)", (self._APP_LOG_CAP,))
                self._conn.commit()
            return len(rows)
        except Exception:  # pragma: no cover
            return 0

    def _app_logs_where(self, *, level_no_min: int, since: float | None,
                        until: float | None, name: str | None, search: str | None):
        clauses, args = [], []
        if level_no_min:
            clauses.append("level_no >= ?"); args.append(int(level_no_min))
        if since is not None:
            clauses.append("ts >= ?"); args.append(float(since))
        if until is not None:
            clauses.append("ts <= ?"); args.append(float(until))
        if name:
            clauses.append("name = ?"); args.append(name)
        if search:
            clauses.append("message LIKE ?"); args.append(f"%{search}%")
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), args

    def logs(self, *, limit: int = 200, offset: int = 0, level_no_min: int = 0,
             since: float | None = None, until: float | None = None,
             name: str | None = None, search: str | None = None) -> list[dict]:
        """Newest-first page of log rows, with filters + offset pagination."""
        where, args = self._app_logs_where(level_no_min=level_no_min, since=since,
                                            until=until, name=name, search=search)
        q = ("SELECT ts, level, name, message FROM app_logs" + where +
             " ORDER BY ts DESC LIMIT ? OFFSET ?")
        args = args + [max(1, min(limit, 5000)), max(0, offset)]
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def logs_count(self, *, level_no_min: int = 0, since: float | None = None,
                   until: float | None = None, name: str | None = None,
                   search: str | None = None) -> int:
        """Total rows matching the filters — for pagination (has_more / total)."""
        where, args = self._app_logs_where(level_no_min=level_no_min, since=since,
                                           until=until, name=name, search=search)
        with self._lock:
            cur = self._conn.execute("SELECT COUNT(*) FROM app_logs" + where, args)
            return int(cur.fetchone()[0])

    def clear_logs(self) -> None:
        """Delete all app_logs rows (test isolation)."""
        try:
            with self._lock:
                self._conn.execute("DELETE FROM app_logs")
                self._conn.commit()
        except Exception:  # pragma: no cover
            pass

    def log_sources(self) -> list[str]:
        """Distinct logger names present — for the Source filter dropdown."""
        with self._lock:
            cur = self._conn.execute(
                "SELECT DISTINCT name FROM app_logs WHERE name IS NOT NULL ORDER BY name")
            return [r[0] for r in cur.fetchall()]

    # ── closed billing periods (FEAT-BILLING-SERVICE history) ──────────────────
    def _migrate_billing_periods(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS billing_periods(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   closed_at REAL NOT NULL,
                   gateway_id TEXT, meter_id TEXT, utility_id TEXT, tariff_id TEXT,
                   retailer TEXT, network TEXT, plan_version TEXT, tariff_name TEXT,
                   period_start REAL, period_end REAL,
                   import_kwh REAL, import_cost REAL, export_credit REAL,
                   demand_peak_kw REAL, demand_charge REAL,
                   bonus_credit REAL, export_charge REAL, fixed_total REAL, net_total REAL)"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_billing_periods ON billing_periods(period_start DESC)")
        self._conn.commit()

    def _migrate_outus_bills(self) -> None:
        """Closed periods' bills worked out by hems, as OUTUS bills (#613). A recalculation
        adds a new row and marks the old one superseded; nothing is edited in place."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS outus_bills(
                   id TEXT PRIMARY KEY, meter_id TEXT NOT NULL,
                   period_start REAL NOT NULL, period_end REAL NOT NULL,
                   status TEXT NOT NULL, net_total REAL, doc TEXT NOT NULL,
                   created_at REAL NOT NULL)""")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_outus_bills ON outus_bills(meter_id, period_start DESC)")
        self._conn.commit()

    def save_outus_bill(self, doc: dict, meter_id: str, period_start: float,
                        period_end: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO outus_bills(id, meter_id, period_start, period_end, status,"
                " net_total, doc, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (doc["id"], meter_id, float(period_start), float(period_end), doc["status"],
                 doc.get("net_total"), json.dumps(doc), time.time()))
            self._conn.commit()

    def supersede_outus_bill(self, bid: str) -> None:
        with self._lock:
            row = self._conn.execute("SELECT doc FROM outus_bills WHERE id=?", (bid,)).fetchone()
            if row:
                doc = {**json.loads(row[0]), "status": "superseded"}
                self._conn.execute("UPDATE outus_bills SET status='superseded', doc=? WHERE id=?",
                                   (json.dumps(doc), bid))
                self._conn.commit()

    def outus_bills(self, meter_id: str, *, include_superseded: bool = False,
                    period_start: float | None = None) -> list[dict]:
        """The meter's kept bills, newest period first (and newest first within one)."""
        q = "SELECT doc FROM outus_bills WHERE meter_id=?"
        args: list = [meter_id]
        if not include_superseded:
            q += " AND status != 'superseded'"
        if period_start is not None:
            q += " AND period_start=?"
            args.append(float(period_start))
        with self._lock:
            rows = self._conn.execute(q + " ORDER BY period_start DESC, created_at DESC", args).fetchall()
        return [json.loads(r[0]) for r in rows]

    def outus_bill(self, bid: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT doc, meter_id, period_start, period_end FROM outus_bills"
                                     " WHERE id=?", (bid,)).fetchone()
        return {**json.loads(row[0]), "x-meter-id": row[1], "x-start": row[2], "x-end": row[3]} if row else None

    def first_reading_ts(self, gateway_ids: list[str]) -> int | None:
        if not gateway_ids:
            return None
        marks = ",".join("?" * len(gateway_ids))
        with self._lock:
            row = self._conn.execute(f"SELECT MIN(ts) FROM metrics WHERE gateway_id IN ({marks})"
                                     " AND grid_w IS NOT NULL", gateway_ids).fetchone()
        return int(row[0]) if row and row[0] is not None else None

    #: The columns a closed-period snapshot may set (besides the id + timestamps).
    _BILLING_PERIOD_COLS = (
        "gateway_id", "meter_id", "utility_id", "tariff_id", "retailer", "network",
        "plan_version", "tariff_name", "period_start", "period_end", "import_kwh",
        "import_cost", "export_credit", "demand_peak_kw", "demand_charge", "bonus_credit",
        "export_charge", "fixed_total", "net_total")

    def record_billing_period(self, **fields) -> None:
        """Persist one closed billing period (rollover / tariff change / manual close). Never
        raises; unknown fields are ignored. One row per (gateway_id, period_start): a manual
        early close writes a provisional row that the automatic rollover close later REPLACES
        with the final numbers, so there is never a duplicate for the same period."""
        try:
            cols = ["closed_at"] + [c for c in self._BILLING_PERIOD_COLS if c in fields]
            vals = [float(time.time())] + [fields[c] for c in self._BILLING_PERIOD_COLS if c in fields]
            with self._lock:
                # Replace any existing snapshot for the same (gateway, period_start).
                if fields.get("period_start") is not None:
                    self._conn.execute(
                        "DELETE FROM billing_periods WHERE IFNULL(gateway_id,'')=IFNULL(?,'') "
                        "AND period_start=?", (fields.get("gateway_id"), fields["period_start"]))
                self._conn.execute(
                    f"INSERT INTO billing_periods({','.join(cols)}) "
                    f"VALUES ({','.join('?' * len(cols))})", vals)
                self._conn.commit()
        except Exception:  # pragma: no cover — history must never break the tick
            pass

    def billing_periods(self, *, limit: int = 60, gateway_id: str | None = None,
                        meter_id: str | None = None,
                        gateway_ids: list[str] | None = None) -> list[dict]:
        """Closed periods, newest first. ``meter_id`` (#611): the meter's periods, plus rows
        from before #611 that only name one of ``gateway_ids``."""
        q = ("SELECT closed_at, gateway_id, meter_id, utility_id, tariff_id, retailer, "
             "network, plan_version, tariff_name, period_start, period_end, import_kwh, "
             "import_cost, export_credit, demand_peak_kw, demand_charge, bonus_credit, "
             "export_charge, fixed_total, net_total FROM billing_periods")
        args: list = []
        if meter_id:
            ids = list(gateway_ids or [])
            q += " WHERE meter_id=?"; args.append(meter_id)
            if ids:
                q += f" OR (meter_id IS NULL AND gateway_id IN ({','.join('?' * len(ids))}))"
                args.extend(ids)
        elif gateway_id:
            q += " WHERE gateway_id=?"; args.append(gateway_id)
        q += " ORDER BY period_start DESC LIMIT ?"; args.append(max(1, min(limit, 200)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ── CloudFront PoP edge metrics (FEAT-CLOUD-POP-METRICS) ────────────────────
    def _migrate_cloud_pop(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS cloud_pop_samples(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts REAL NOT NULL, pop TEXT, requests INTEGER DEFAULT 0,
                   hits INTEGER DEFAULT 0, misses INTEGER DEFAULT 0, trace_id TEXT)"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_cloud_pop_ts ON cloud_pop_samples(ts DESC)")
        # The poll's franklinwh-cloud call counters (JSON), kept with its edge sample.
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(cloud_pop_samples)")}
        if "api" not in cols:
            self._conn.execute("ALTER TABLE cloud_pop_samples ADD COLUMN api TEXT")
        self._conn.commit()

    def record_cloud_pop(self, *, pop, requests=0, hits=0, misses=0, trace_id=None,
                         api: dict | None = None,
                         retain_days: int = 30, max_rows: int = 50000) -> None:
        """Append one CloudFront-edge sample (one per cloud poll). Disk-safe: purges rows older
        than ``retain_days`` AND caps the table at ``max_rows`` (oldest dropped). Never raises."""
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO cloud_pop_samples(ts, pop, requests, hits, misses, trace_id, api) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (float(time.time()), pop, int(requests or 0), int(hits or 0),
                     int(misses or 0), trace_id, json.dumps(api) if api else None))
                if retain_days:
                    self._conn.execute("DELETE FROM cloud_pop_samples WHERE ts < ?",
                                       (time.time() - retain_days * 86400,))
                if max_rows:
                    self._conn.execute(
                        "DELETE FROM cloud_pop_samples WHERE id NOT IN "
                        "(SELECT id FROM cloud_pop_samples ORDER BY ts DESC LIMIT ?)", (max_rows,))
                self._conn.commit()
        except Exception:  # pragma: no cover — metrics must never break the poll
            pass

    def cloud_pop_samples(self, *, since_ts: float | None = None, limit: int = 20000) -> list[dict]:
        q = "SELECT ts, pop, requests, hits, misses, trace_id, api FROM cloud_pop_samples"
        args: list = []
        if since_ts is not None:
            q += " WHERE ts >= ?"; args.append(float(since_ts))
        q += " ORDER BY ts ASC LIMIT ?"; args.append(max(1, min(limit, 100000)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ── notification delivery log (FEAT-NOTIFY trigger engine) ─────────────────
    def _migrate_notify_log(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS notify_log(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts REAL NOT NULL,
                   event TEXT NOT NULL,
                   title TEXT,
                   message TEXT,
                   device TEXT,
                   ok INTEGER)"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_notify_log ON notify_log(ts DESC)")
        self._conn.commit()

    def _notify_rows(self, event: str | None = None, limit: int | None = None,
                     since: float | None = None) -> list[dict]:
        """One row per device delivery, newest first: sends recorded in the ledger
        (``notify_ledger``, #374) and, for history, the rows the bridge wrote to
        ``notify_log`` before it. A send that reached no device is one row with
        ``ok`` None."""
        ev = " AND event=?" if event else ""
        args = [event] if event else []
        if since is not None:
            ev += " AND ts>=?"
            args.append(float(since))
        lim = f" LIMIT {int(limit)}" if limit else ""
        with self._lock:
            sent = self._conn.execute(
                "SELECT ts, event, gateway, title, message, direction, detail, status FROM notify_ledger "
                f"WHERE direction IN ('SENT','ERROR','SKIPPED'){ev} ORDER BY ts DESC, id DESC{lim}",
                args).fetchall()
            old = self._conn.execute(
                "SELECT ts, event, title, message, device, ok FROM notify_log "
                f"WHERE 1=1{ev} ORDER BY ts DESC{lim}", args).fetchall()
        names = {f"{d['instance_id']}::{d['service'].removeprefix('notify.')}": d["alias"]
                 for d in self.notify_devices()}
        rows = []
        for ts, e, gw, title, message, direction, detail, status in sent:
            base = {"ts": ts, "event": e, "gateway": gw, "title": title, "message": message}
            deliveries = json.loads(detail) if detail else []
            if not deliveries:
                # Since franklinwh-ha-notify 0.1.4 a send with no targets is SKIPPED
                # too ("no targets"); the status tells it from notifications being off.
                off = direction == "SKIPPED" and (status or "").startswith("notifications are off")
                rows.append({**base, "ok": None, "device": "(notifications off)" if off else "(no devices)"})
            for x in deliveries:
                key = x.get("target") or ""
                rows.append({**base, "ok": int(bool(x.get("ok"))),
                             "device": names.get(key) or key.split("::", 1)[-1]})
        rows += [{"ts": r[0], "event": r[1], "gateway": None, "title": r[2], "message": r[3],
                  "device": r[4], "ok": r[5]} for r in old]
        rows.sort(key=lambda r: r["ts"], reverse=True)
        return rows[:limit] if limit else rows

    def notify_log(self, *, limit: int = 100, event: str | None = None) -> list[dict]:
        return self._notify_rows(event, max(1, min(limit, 500)))

    def notify_recent(self, since: float) -> list[dict]:
        """Sends since ``since``, newest first, ONE row per send (the Open alerts dialog's
        Recent notifications): its device rows grouped back together. ``devices`` lists
        where it went, ``failed`` the devices it did not reach, and ``ok`` is 0 when any
        delivery failed, 1 when every one went through, None when it reached no device."""
        out: list[dict] = []
        by_key: dict[tuple, dict] = {}
        for r in self._notify_rows(since=since):
            key = (r["ts"], r["event"], r["title"], r["message"])
            g = by_key.get(key)
            if g is None:
                g = {"ts": r["ts"], "event": r["event"], "gateway": r["gateway"],
                     "title": r["title"], "message": r["message"], "devices": [],
                     "failed": [], "ok": None}
                by_key[key] = g
                out.append(g)
            g["devices"].append(r["device"])
            if r["ok"] == 0:
                g["failed"].append(r["device"])
                g["ok"] = 0
            elif r["ok"] == 1 and g["ok"] is None:
                g["ok"] = 1
        return out

    def notify_stats(self) -> list[dict]:
        """Per-event delivery count + last timestamp (successful or not)."""
        out: dict[str, dict] = {}
        for r in self._notify_rows():
            s = out.setdefault(r["event"], {"event": r["event"], "count": 0,
                                            "last_ts": r["ts"], "delivered": 0})
            s["count"] += 1
            s["delivered"] += 1 if r["ok"] == 1 else 0
        return list(out.values())

    # ── scheduled battery dispatches (for interruption reconcile) ──────────────
    def _migrate_notify_ledger(self) -> None:
        """franklinwh-ha-notify's send/tap record and its open requests (#374). The
        package leaves its tables to the bridge (``Ledger(create=False)``,
        ``Requests.persistent(create=False)``). Its SCHEMA only adds (``IF NOT EXISTS``),
        so applying it on every start migrates any earlier version: SCHEMA_VERSION 1 -> 2
        adds ``notify_requests``."""
        from franklinwh_ha_notify import SCHEMA
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def _migrate_occurrences(self) -> None:
        """The execution queue: one row per EXPECTED run of a schedule.

        This is the table that makes silence detectable. Until now a run that never
        happened left no trace — an outage, a failed action and a schedule nobody
        enabled were indistinguishable, because the only evidence of a run was the
        log line written *after* it succeeded. Recording what is expected, before it
        happens, turns "nothing in the log" from ambiguous into answerable.

        `occurrence_key` identifies one particular run — the date for a daily rule, the
        slot timestamp for cron/interval. It replaces `schedules.last_fired_day`, which
        could only say "something happened today" and could not distinguish a success
        from a user stopping it, nor survive a second gateway.

        UNIQUE(schedule_id, occurrence_key, gateway_id) is `max_instances` expressed in
        the schema: one run per rule per occurrence per gateway, enforced where it
        cannot be forgotten.
        """
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS occurrences(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   schedule_id TEXT NOT NULL,
                   name TEXT,
                   gateway_id TEXT NOT NULL DEFAULT '',
                   occurrence_key TEXT NOT NULL,
                   due_ts REAL NOT NULL,
                   window_end_ts REAL,
                   status TEXT NOT NULL DEFAULT 'pending',
                   attempts INTEGER NOT NULL DEFAULT 0,
                   first_attempt_ts REAL, last_attempt_ts REAL,
                   started_ts REAL, ended_ts REAL,
                   outcome TEXT, reason TEXT,
                   created_ts REAL NOT NULL,
                   UNIQUE(schedule_id, occurrence_key, gateway_id))"""
        )
        # Finding the work to do, and the work that silently did not happen, are the
        # two hot queries; both filter on status.
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_occ_status ON occurrences(status, window_end_ts)")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_occ_schedule ON occurrences(schedule_id, due_ts)")
        # BR-50: what the device was set to BEFORE this run overrode it, so exit can put
        # it back. Stored on the run rather than in memory because the thing that has to
        # survive is a restart — an override the bridge forgets is an override that
        # becomes permanent.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(occurrences)")]
        if "prior_state" not in cols:
            self._conn.execute("ALTER TABLE occurrences ADD COLUMN prior_state TEXT")
        # Ask before continuing (#374 P4): the question this run is waiting on, and what
        # was decided, so a restart finds the question again instead of asking twice,
        # and never decides a run twice.
        if "ask_request_id" not in cols:
            self._conn.execute("ALTER TABLE occurrences ADD COLUMN ask_request_id TEXT")
        if "ask_decision" not in cols:
            self._conn.execute("ALTER TABLE occurrences ADD COLUMN ask_decision TEXT")
        self._conn.commit()

    def set_occurrence_ask(self, occ_id: int, *, request_id: str | None = None,
                           decision: dict | None = None) -> None:
        """Record the run's question, or what was decided. Each is written once."""
        with self._lock:
            self._conn.execute(
                "UPDATE occurrences SET ask_request_id=COALESCE(ask_request_id,?), "
                "ask_decision=COALESCE(ask_decision,?) WHERE id=?",
                (request_id, json.dumps(decision) if decision is not None else None,
                 int(occ_id)))
            self._conn.commit()

    def occurrence_ask(self, *, schedule_id: str, gateway_id: str,
                       occurrence_key: str) -> tuple[str | None, dict | None]:
        """(request id, decision) recorded for one run's question."""
        with self._lock:
            row = self._conn.execute(
                "SELECT ask_request_id, ask_decision FROM occurrences WHERE schedule_id=? "
                "AND gateway_id=? AND occurrence_key=?",
                (schedule_id, gateway_id or "", occurrence_key)).fetchone()
        if not row:
            return None, None
        try:
            return row[0], (json.loads(row[1]) if row[1] else None)
        except (ValueError, TypeError):
            return row[0], None

    def set_prior_state(self, occ_id: int, prior: dict) -> None:
        """Record what to put back. Written once, at the moment of override."""
        with self._lock:
            self._conn.execute(
                "UPDATE occurrences SET prior_state=COALESCE(prior_state,?) WHERE id=?",
                (json.dumps(prior), int(occ_id)))
            self._conn.commit()

    def prior_state(self, *, schedule_id: str, gateway_id: str,
                    occurrence_key: str) -> dict | None:
        """The captured pre-override state for one run, if any."""
        with self._lock:
            row = self._conn.execute(
                "SELECT prior_state FROM occurrences WHERE schedule_id=? AND gateway_id=? "
                "AND occurrence_key=?",
                (schedule_id, gateway_id or "", occurrence_key)).fetchone()
        if not row or not row[0]:
            return None
        try:
            return json.loads(row[0])
        except (ValueError, TypeError):
            return None

    def _migrate_price_series(self) -> None:
        """A Dynamic (live) plan's prices per meter (#910): a row when the price changes,
        ``until`` when it was last seen at that price ($/kWh)."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS price_series(
                   meter_id TEXT NOT NULL, start INTEGER NOT NULL, until INTEGER NOT NULL,
                   import REAL, export REAL, kind TEXT NOT NULL DEFAULT 'actual', source TEXT,
                   PRIMARY KEY(meter_id, start))""")
        self._conn.commit()

    def price_rows(self, meter_id: str, start: int, end: int) -> list[dict]:
        """The meter's price rows that cover [start, end), oldest first: the row in force at
        ``start`` and every row starting before ``end``."""
        with self._lock:
            cur = self._conn.execute(
                "SELECT meter_id,start,until,import,export,kind,source FROM price_series "
                "WHERE meter_id=? AND start<? AND start>=COALESCE((SELECT MAX(start) FROM "
                "price_series WHERE meter_id=? AND start<=?), ?) ORDER BY start",
                (meter_id, int(end), meter_id, int(start), int(start)))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def last_price_row(self, meter_id: str) -> dict | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT meter_id,start,until,import,export,kind,source FROM price_series "
                "WHERE meter_id=? ORDER BY start DESC LIMIT 1", (meter_id,))
            cols = [c[0] for c in cur.description]
            r = cur.fetchone()
        return dict(zip(cols, r)) if r else None

    def add_price_row(self, meter_id: str, start: int, until: int, imp, exp, kind: str,
                      source: str | None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO price_series(meter_id,start,until,import,export,kind,source)"
                " VALUES (?,?,?,?,?,?,?)", (meter_id, int(start), int(until), imp, exp, kind, source))
            self._conn.commit()

    def touch_price_row(self, meter_id: str, start: int, until: int) -> None:
        with self._lock:
            self._conn.execute("UPDATE price_series SET until=? WHERE meter_id=? AND start=?",
                               (int(until), meter_id, int(start)))
            self._conn.commit()

    def _migrate_dispatches(self) -> None:
        """One row per force dispatch a schedule starts. Left 'active' if the bridge
        stops before a clean release, so a boot reconcile can detect interruptions."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS dispatches(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   schedule_id TEXT, name TEXT, gateway_id TEXT, host TEXT,
                   direction TEXT, watts INTEGER, power_mode TEXT, target_soc INTEGER,
                   window_start_ts REAL, window_end_ts REAL,
                   started_ts REAL, ended_ts REAL,
                   status TEXT NOT NULL DEFAULT 'active')"""
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_dispatch_active ON dispatches(status)")
        self._conn.commit()

    # ── occurrences: the execution queue ─────────────────────────────────────
    #: Terminal states. An occurrence in one of these is finished and is never
    #: retried — `stopped` included, because an operator's decision is not a failure
    #: to recover from.
    OCC_TERMINAL = ("ok", "missed", "skipped", "stopped", "unknown")

    #: `paused` is deliberately NOT terminal, and that is the whole difference between
    #: it and `stopped`. Stop releases control and ends the occurrence; Pause releases
    #: control and KEEPS it, so Resume can re-enter while the window is still open.
    #: Overloading one verb with both meanings is what left this bridge unable to
    #: either resume or explain itself.
    OCC_RESUMABLE = ("paused", "failed")

    def claim_occurrence(self, *, schedule_id: str, name: str, gateway_id: str,
                         occurrence_key: str, due_ts: float,
                         window_end_ts: float | None, now=None) -> dict | None:
        """Register that this run is EXPECTED, and return it. Idempotent.

        Returns the row whether it was just created or already existed, so a caller
        can see a run that is already finished and leave it alone. Returns None only
        if the row cannot be read back.

        The UNIQUE constraint does the work: two ticks racing, or two gateways being
        evaluated concurrently, cannot produce two runs of the same occurrence.
        """
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO occurrences"
                "(schedule_id, name, gateway_id, occurrence_key, due_ts, window_end_ts,"
                " status, created_ts) VALUES(?,?,?,?,?,?, 'pending', ?)",
                (schedule_id, name, gateway_id or "", occurrence_key, float(due_ts),
                 None if window_end_ts is None else float(window_end_ts), ts))
            self._conn.commit()
            cur = self._conn.execute(
                "SELECT * FROM occurrences WHERE schedule_id=? AND occurrence_key=? "
                "AND gateway_id=?", (schedule_id, occurrence_key, gateway_id or ""))
            row = cur.fetchone()
            if row is None:
                return None
            return dict(zip([c[0] for c in cur.description], row))

    def coalesce_occurrences(self, *, schedule_id: str, gateway_id: str,
                             keep_id: int, keep_due_ts: float, now=None) -> list[dict]:
        """Collapse an older backlog into the run about to happen (`coalesce`).

        A bridge that was down for two hours comes back to find several of a rule's
        slots still open. APScheduler's `coalesce` says: do the work ONCE, not once per
        slot missed — replaying a backlog of battery setpoints is worse than skipping
        it, because every one of those windows was decided against conditions that have
        since moved on.

        Older OPEN runs for the same rule on the same gateway are therefore closed as
        `skipped`, naming the run that absorbed them, and the newest proceeds. Runs
        already terminal are left alone; nothing that recorded a verdict is rewritten.
        Returns what was collapsed so the caller can say so out loud.
        """
        ts = float(now if now is not None else time.time())
        marks = ",".join("?" * len(self.OCC_TERMINAL))
        with self._lock:
            cur = self._conn.execute(
                f"SELECT * FROM occurrences WHERE schedule_id=? AND gateway_id=? "
                f"AND id<>? AND due_ts<=? AND status NOT IN ({marks})",
                (schedule_id, gateway_id or "", int(keep_id), float(keep_due_ts),
                 *self.OCC_TERMINAL))
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            if not rows:
                return []
            keep_key = self._conn.execute(
                "SELECT occurrence_key FROM occurrences WHERE id=?", (int(keep_id),)
            ).fetchone()
            label = keep_key[0] if keep_key else str(keep_id)
            self._conn.executemany(
                "UPDATE occurrences SET status='skipped', outcome='skipped', "
                "reason=?, ended_ts=? WHERE id=?",
                [(f"coalesced into the run for {label}", ts, r["id"]) for r in rows])
            self._conn.commit()
        return rows

    def occurrence_attempt(self, occ_id: int, *, now=None) -> None:
        """Record that an attempt is starting. Counting attempts is what separates
        'failed once, will retry' from 'tried eleven times and is thrashing'."""
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._conn.execute(
                "UPDATE occurrences SET status='running', attempts=attempts+1, "
                "last_attempt_ts=?, first_attempt_ts=COALESCE(first_attempt_ts,?), "
                "started_ts=COALESCE(started_ts,?) WHERE id=?", (ts, ts, ts, occ_id))
            self._conn.commit()

    def finish_occurrence(self, occ_id: int, *, status: str, outcome: str = "",
                          reason: str = "", now=None) -> None:
        """Close an occurrence with a verdict and, where it matters, a reason.

        `reason` is not decoration: `skipped` without one is indistinguishable from a
        bug, and 'why did my rule not run' is the question this table exists to answer.
        """
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._conn.execute(
                "UPDATE occurrences SET status=?, outcome=?, reason=?, ended_ts=? "
                "WHERE id=?", (status, outcome or "", reason or "", ts, occ_id))
            self._conn.commit()

    def reopen_occurrence(self, occ_id: int) -> None:
        """Return a run to `pending` so the next tick retries it within its window.

        This is the whole of retry-within-window and resume-after-stop: nothing is
        re-scheduled, the row simply becomes claimable again and the existing tick
        picks it up. `attempts` is deliberately NOT reset — the history of how hard
        this has been tried is the evidence a crash loop is visible by.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE occurrences SET status='pending', ended_ts=NULL WHERE id=?",
                (occ_id,))
            self._conn.commit()

    def pause_occurrence(self, occ_id: int, *, reason: str = "", now=None) -> None:
        """Release control but KEEP the occurrence, so Resume can re-enter it.

        Distinct from `finish_occurrence(status='stopped')`, which ends it. The pair
        exists because one verb cannot mean both "I am done with this" and "hold my
        place" without the user guessing which they got.
        """
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._conn.execute(
                "UPDATE occurrences SET status='paused', ended_ts=?, "
                "reason=? WHERE id=?", (ts, reason or "paused by user", occ_id))
            self._conn.commit()

    def resume_occurrence(self, occ_id: int, *, now=None) -> tuple[bool, str]:
        """Re-enter a paused occurrence, but only while its window is still open.

        Returns (ok, reason). Refusing after the window has closed is the point: a
        resume that silently did nothing would be worse than an error, because the
        operator would believe the rule was running again.
        """
        ts = float(now if now is not None else time.time())
        with self._lock:
            cur = self._conn.execute(
                "SELECT status, window_end_ts FROM occurrences WHERE id=?", (occ_id,))
            row = cur.fetchone()
            if row is None:
                return False, "no such occurrence"
            status, wend = row[0], row[1]
            if status != "paused":
                return False, f"not paused (is '{status}')"
            if wend is not None and float(wend) <= ts:
                return False, "window has closed — resume is only valid inside it"
            self._conn.execute(
                "UPDATE occurrences SET status='pending', ended_ts=NULL, reason='' "
                "WHERE id=?", (occ_id,))
            self._conn.commit()
            return True, ""

    def resolve_paused_on_boot(self, *, now=None) -> list[dict]:
        """A restart while paused resolves to terminal.

        Pause is in-flight intent held by a running process. Once that process is
        gone, nobody is holding the place any more, and a pause that outlives its
        process becomes an occurrence nobody can account for — the same silent state
        this table exists to remove. So on boot they become `stopped`, with the reason
        recorded rather than inferred.
        """
        ts = float(now if now is not None else time.time())
        with self._lock:
            cur = self._conn.execute("SELECT * FROM occurrences WHERE status='paused'")
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            if rows:
                self._conn.execute(
                    "UPDATE occurrences SET status='stopped', ended_ts=?, "
                    "reason='paused when the bridge restarted — resolved to stopped' "
                    "WHERE status='paused'", (ts,))
                self._conn.commit()
            return rows

    def sweep_missed(self, *, grace_s: float = 0.0, now=None) -> list[dict]:
        """Close out runs whose window shut while they were still pending.

        This is the detection the whole table is for. A run that never happened
        produces no event by definition, so it can only be found by comparing what was
        expected against what completed — which requires the expectation to have been
        written down first.

        `grace_s` is `misfire_grace_time`: how late is still worth running. Rows inside
        the grace are left alone for the tick to catch up.
        """
        ts = float(now if now is not None else time.time())
        cutoff = ts - max(0.0, float(grace_s))
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM occurrences WHERE status IN ('pending','running','failed') "
                "AND window_end_ts IS NOT NULL AND window_end_ts < ?", (cutoff,))
            # 'paused' is excluded on purpose: a user holding their place is not a
            # missed run. It resolves to 'stopped' at the next boot instead.
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            for r in rows:
                self._conn.execute(
                    "UPDATE occurrences SET status='missed', ended_ts=?, "
                    "reason=CASE WHEN ifnull(reason,'')='' THEN ? ELSE reason END "
                    "WHERE id=?",
                    (ts, f"window closed at {r['window_end_ts']:.0f} with "
                          f"{r['attempts']} attempt(s) and no success", r["id"]))
            self._conn.commit()
            return rows

    def due_occurrences(self, *, gateway_id: str | None = None, now=None) -> list[dict]:
        """Runs that should be acted on right now: claimed, not finished, window open."""
        ts = float(now if now is not None else time.time())
        q = ("SELECT * FROM occurrences WHERE status IN ('pending','failed') "
             "AND due_ts <= ? AND (window_end_ts IS NULL OR window_end_ts > ?)")
        args: list = [ts, ts]
        if gateway_id is not None:
            q += " AND gateway_id=?"
            args.append(gateway_id)
        q += " ORDER BY due_ts"
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def occurrences_for(self, schedule_id: str, *, status: str | None = None) -> list[dict]:
        """Rows for one schedule, newest first. Used to find a paused run, which
        `due_occurrences` deliberately excludes — paused work is not claimable."""
        q = "SELECT * FROM occurrences WHERE schedule_id=?"
        args: list = [schedule_id]
        if status:
            q += " AND status=?"
            args.append(status)
        q += " ORDER BY due_ts DESC"
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def occurrences_recent(self, *, schedule_id: str | None = None,
                           limit: int = 50) -> list[dict]:
        """The execution queue as a feed: pending, running and finished, newest first."""
        q = "SELECT * FROM occurrences"
        args: list = []
        if schedule_id:
            q += " WHERE schedule_id=?"
            args.append(schedule_id)
        q += " ORDER BY due_ts DESC LIMIT ?"
        args.append(max(1, min(int(limit), 500)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def occurrence_stats(self, schedule_id: str | None = None) -> list[dict]:
        """Per-rule execution history: runs, first, last, last failure.

        Reads off occurrences rather than `schedule_log`, where execution was 2% of
        rows and a FIFO cap evicted it before it aged out.
        """
        q = ("SELECT schedule_id, name, COUNT(*) AS runs, "
             " SUM(status='ok') AS ok, SUM(status='missed') AS missed, "
             " SUM(status IN ('failed','unknown')) AS failed, "
             " SUM(status='skipped') AS skipped, SUM(status='stopped') AS stopped, "
             " SUM(status='paused') AS paused, "
             " MIN(due_ts) AS first_ts, MAX(due_ts) AS last_ts, "
             " MAX(CASE WHEN status IN ('failed','unknown','missed') THEN due_ts END) "
             "   AS last_failure_ts "
             "FROM occurrences")
        args: list = []
        if schedule_id:
            q += " WHERE schedule_id=?"
            args.append(schedule_id)
        q += " GROUP BY schedule_id ORDER BY runs DESC"
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def prune_occurrences(self, *, keep_days: int = 90, now=None) -> int:
        """Age out finished runs. Unlike schedule_log's row cap, this prunes by TIME
        and only terminal rows, so a burst of noise cannot evict real history."""
        ts = float(now if now is not None else time.time())
        cutoff = ts - max(1, int(keep_days)) * 86400.0
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM occurrences WHERE due_ts < ? AND status NOT IN "
                "('pending','running')", (cutoff,))
            self._conn.commit()
            return cur.rowcount or 0

    def record_dispatch(self, *, schedule_id, name, gateway_id, host, direction,
                        watts, power_mode, target_soc, window_start_ts, window_end_ts,
                        now=None) -> int:
        """Mark a dispatch active. Any earlier 'active' row for the same aGate is closed
        first — an aGate holds at most one force at a time. Matched on the host, because
        a Battery Control force carries no gateway id and still replaces a schedule's
        (#189); on the gateway only when there is no host."""
        ts = float(now if now is not None else time.time())
        with self._lock:
            if host:
                self._conn.execute(
                    "UPDATE dispatches SET status='superseded', ended_ts=? "
                    "WHERE status='active' AND host=?", (ts, host))
            else:
                self._conn.execute(
                    "UPDATE dispatches SET status='superseded', ended_ts=? "
                    "WHERE status='active' AND ifnull(gateway_id,'')=ifnull(?,'') "
                    "AND ifnull(host,'')=''", (ts, gateway_id))
            cur = self._conn.execute(
                "INSERT INTO dispatches(schedule_id, name, gateway_id, host, direction, "
                "watts, power_mode, target_soc, window_start_ts, window_end_ts, "
                "started_ts, status) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'active')",
                (schedule_id, name, gateway_id, host, direction, int(watts or 0),
                 power_mode, int(target_soc or 0), window_start_ts, window_end_ts, ts))
            self._conn.commit()
            return int(cur.lastrowid)

    def end_dispatch(self, dispatch_id: int, *, status: str = "ended", now=None) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE dispatches SET status=?, ended_ts=? WHERE id=?",
                (status, float(now if now is not None else time.time()), int(dispatch_id)))
            self._conn.commit()

    def end_active_dispatches(self, *, host=None, gateway_id=None,
                              status: str = "ended", now=None) -> int:
        """Close any 'active' rows (optionally scoped to a host/gateway) — used on a
        clean release when the caller does not hold the row id."""
        ts = float(now if now is not None else time.time())
        q = "UPDATE dispatches SET status=?, ended_ts=? WHERE status='active'"
        args = [status, ts]
        if host is not None:
            q += " AND ifnull(host,'')=ifnull(?,'')"; args.append(host)
        if gateway_id is not None:
            q += " AND ifnull(gateway_id,'')=ifnull(?,'')"; args.append(gateway_id)
        with self._lock:
            cur = self._conn.execute(q, args)
            self._conn.commit()
            return cur.rowcount

    def active_dispatches(self, *, host=None) -> list[dict]:
        q = "SELECT * FROM dispatches WHERE status='active'"
        args = []
        if host is not None:
            q += " AND ifnull(host,'')=ifnull(?,'')"; args.append(host)
        q += " ORDER BY started_ts DESC"
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def start_bms_session(self, *, gateway_id=None, apower_sn=None, dev_id=1,
                          interval_s=15.0, planned=20, label=None, now=None) -> int:
        ts = int(now if now is not None else time.time())
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO bms_sessions(started_ts, gateway_id, apower_sn, dev_id, "
                "interval_s, planned, label) VALUES (?,?,?,?,?,?,?)",
                (ts, gateway_id, apower_sn, dev_id, interval_s, planned, label))
            self._conn.commit()
            return int(cur.lastrowid)

    def add_bms_sample(self, session_id: int, cells: dict, ts=None) -> None:
        """Store one snapshot. Cell arrays are JSON; everything else is nullable."""
        ts = int(ts if ts is not None else time.time())
        volts = cells.get("batVolt") if isinstance(cells.get("batVolt"), list) else None
        temps = cells.get("batTemp") if isinstance(cells.get("batTemp"), list) else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO bms_samples(session_id, ts, soc, soh, pack_v, current_a, "
                "volts, temps) VALUES (?,?,?,?,?,?,?,?)",
                (session_id, ts, _num(cells.get("batSoc")), _num(cells.get("batSoh")),
                 _num(cells.get("batTotalVolt")), _num(cells.get("currGrp")),
                 json.dumps(volts) if volts else None,
                 json.dumps(temps) if temps else None))
            self._conn.commit()

    def end_bms_session(self, session_id: int, now=None, reason: str | None = None) -> None:
        with self._lock:
            self._conn.execute("UPDATE bms_sessions SET ended_ts=?, end_reason=? WHERE id=?",
                               (int(now if now is not None else time.time()), reason,
                                session_id))
            self._conn.commit()

    def bms_sessions(self, limit: int = 200, apower_sn: str | None = None) -> list[dict]:
        """Session list, newest first, with the actual sample count and span."""
        sql = ("SELECT s.*, COUNT(x.id) AS samples, MIN(x.ts) AS first_ts, "
               "MAX(x.ts) AS last_ts FROM bms_sessions s "
               "LEFT JOIN bms_samples x ON x.session_id = s.id")
        args: list = []
        if apower_sn:
            sql += " WHERE s.apower_sn = ?"
            args.append(apower_sn)
        sql += " GROUP BY s.id ORDER BY s.started_ts DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            cur = self._conn.execute(sql, args)
            cols = [c[0] for c in cur.description]
            rows = cur.fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def bms_session(self, session_id: int) -> dict | None:
        """One session with its samples, cell arrays parsed back to lists."""
        with self._lock:
            hc = self._conn.execute("SELECT * FROM bms_sessions WHERE id=?", (session_id,))
            hcols = [c[0] for c in hc.description]
            head = hc.fetchone()
            if head is None:
                return None
            sc = self._conn.execute(
                "SELECT * FROM bms_samples WHERE session_id=? ORDER BY ts", (session_id,))
            scols = [c[0] for c in sc.description]
            rows = sc.fetchall()
        out = dict(zip(hcols, head))
        samples = []
        for r in rows:
            d = dict(zip(scols, r))
            for key in ("volts", "temps"):
                try:
                    d[key] = json.loads(d[key]) if d[key] else None
                except (TypeError, ValueError):
                    d[key] = None
            samples.append(d)
        out["samples"] = samples
        return out

    def delete_bms_session(self, session_id: int) -> int:
        with self._lock:
            self._conn.execute("DELETE FROM bms_samples WHERE session_id=?", (session_id,))
            cur = self._conn.execute("DELETE FROM bms_sessions WHERE id=?", (session_id,))
            self._conn.commit()
            return cur.rowcount

    #: Bytes counted per sample on top of its two cell arrays (ids, times, SoC and the rest).
    BMS_ROW_BYTES = 64

    def bms_bytes(self) -> int:
        """About how much the recordings take: each sample's cell arrays plus a fixed
        allowance for the rest of its row."""
        with self._lock:
            got = self._conn.execute(
                "SELECT COALESCE(SUM(COALESCE(LENGTH(volts),0) + COALESCE(LENGTH(temps),0) + ?),0) "
                "FROM bms_samples", (self.BMS_ROW_BYTES,)).fetchone()[0]
        return int(got or 0)

    def prune_bms(self, keep_days: float, max_mb: float, now: int | None = None) -> int:
        """Delete finished recordings older than ``keep_days``, then the oldest finished
        ones while the recordings are over ``max_mb``. A recording still running is never
        deleted. Returns how many recordings were deleted."""
        now = int(time.time()) if now is None else int(now)
        cutoff = now - float(keep_days) * 86400
        with self._lock:
            old = [r[0] for r in self._conn.execute(
                "SELECT id FROM bms_sessions WHERE ended_ts IS NOT NULL AND started_ts < ?",
                (cutoff,))]
        for sid in old:
            self.delete_bms_session(sid)
        deleted = len(old)
        cap = float(max_mb) * 1_000_000
        while self.bms_bytes() > cap:
            with self._lock:
                row = self._conn.execute(
                    "SELECT id FROM bms_sessions WHERE ended_ts IS NOT NULL "
                    "ORDER BY started_ts LIMIT 1").fetchone()
            if row is None:
                break
            self.delete_bms_session(row[0])
            deleted += 1
        return deleted

    def _bms_schedule_row(self, cols, r) -> dict:
        d = dict(zip(cols, r))
        d["days"] = [int(x) for x in (d.get("days") or "").split(",") if x != ""]
        d["enabled"] = bool(d.get("enabled"))
        return d

    def bms_schedules(self, gateway_id: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM bms_schedules", []
        if gateway_id:
            sql += " WHERE gateway_id = ?"
            args.append(gateway_id)
        with self._lock:
            cur = self._conn.execute(sql + " ORDER BY at, id", args)
            cols = [c[0] for c in cur.description]
            rows = cur.fetchall()
        return [self._bms_schedule_row(cols, r) for r in rows]

    def add_bms_schedule(self, *, gateway_id, at: str, minutes: int, interval_s: float,
                         days: list[int], dev_id: int = 1) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO bms_schedules(gateway_id, at, minutes, interval_s, days, dev_id) "
                "VALUES (?,?,?,?,?,?)",
                (gateway_id, at, int(minutes), float(interval_s),
                 ",".join(str(int(d)) for d in sorted(set(days))), int(dev_id)))
            self._conn.commit()
            return int(cur.lastrowid)

    def update_bms_schedule(self, schedule_id: int, *, enabled: bool) -> int:
        with self._lock:
            cur = self._conn.execute("UPDATE bms_schedules SET enabled=? WHERE id=?",
                                     (1 if enabled else 0, schedule_id))
            self._conn.commit()
            return cur.rowcount

    def set_bms_schedule_ran(self, schedule_id: int, day: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE bms_schedules SET last_run=? WHERE id=?",
                               (day, schedule_id))
            self._conn.commit()

    def delete_bms_schedule(self, schedule_id: int) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM bms_schedules WHERE id=?", (schedule_id,))
            self._conn.commit()
            return cur.rowcount

    def _migrate_tariff_dates(self) -> None:
        """Tariff effective_start / effective_end (ISO dates) — supersede, never delete."""
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(tariffs)")]
        for c in ("effective_start", "effective_end"):
            if c not in cols:
                self._conn.execute(f"ALTER TABLE tariffs ADD COLUMN {c} TEXT")
        self._conn.commit()

    def _migrate_tariff_meter(self) -> None:
        """Which meter a tariff prices (owner 2026-11-13: one tariff in force per meter,
        dated). Backfilled from each meter's current tariff."""
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(tariffs)")]
        if "meter_id" not in cols:
            self._conn.execute("ALTER TABLE tariffs ADD COLUMN meter_id TEXT")
        mcols = [r[1] for r in self._conn.execute("PRAGMA table_info(meters)")]
        if "tariff_id" in mcols:      # a very old meters table has no tariff yet
            order = "ORDER BY m.is_default DESC " if "is_default" in mcols else ""
            self._conn.execute(
                "UPDATE tariffs SET meter_id=(SELECT m.id FROM meters m WHERE "
                f"m.tariff_id=tariffs.id {order}LIMIT 1) WHERE meter_id IS NULL")
        self._conn.commit()

    def _migrate_service_details(self) -> None:
        """Richer service fields ported from the Modbus bridge: a PTO reference on the
        meter (pairs with the existing pto_status) and a free-text export-restriction note
        on the utility."""
        mcols = [r[1] for r in self._conn.execute("PRAGMA table_info(meters)")]
        if "pto_reference" not in mcols:
            self._conn.execute("ALTER TABLE meters ADD COLUMN pto_reference TEXT NOT NULL DEFAULT ''")
        ucols = [r[1] for r in self._conn.execute("PRAGMA table_info(utilities)")]
        if "export_note" not in ucols:
            self._conn.execute("ALTER TABLE utilities ADD COLUMN export_note TEXT NOT NULL DEFAULT ''")
        # Provider (retailer) tenure — effective dates so a provider switch is recorded as
        # supersede-don't-delete (AU/NZ retailer switching). Mirrors tariff effective dates.
        for c in ("effective_start", "effective_end"):
            if c not in ucols:
                self._conn.execute(f"ALTER TABLE utilities ADD COLUMN {c} TEXT")
        self._conn.commit()

    # ── alerts (#271; shared spec v1, franklinwh-modbus-bridge#324) ─────────────
    #: Closed alerts kept this long (spec §7). Open ones are never pruned.
    ALERT_RETENTION_DAYS = 90

    #: "Open" as the UI means it: still owed an acknowledgement, or a condition that is
    #: still active (acknowledged or not — the red bar stays until it resolves).
    _ALERT_OPEN_SQL = "(acked_ts IS NULL OR (kind='condition' AND resolved_ts IS NULL))"

    def _migrate_alerts(self) -> None:
        """Stored alert records and their per-channel delivery outbox.

        A record, not a flag, so several faults, their history and who acknowledged them
        all survive a restart. The row is written before anything is delivered: a
        delivery that fails is retried from `alert_deliveries` and never loses the alert.
        """
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS alerts(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   gateway_id TEXT NOT NULL DEFAULT '',
                   kind TEXT NOT NULL,
                   severity TEXT NOT NULL,
                   code TEXT NOT NULL,
                   title TEXT,
                   message TEXT,
                   opened_ts REAL NOT NULL,
                   last_ts REAL NOT NULL,
                   count INTEGER NOT NULL DEFAULT 1,
                   resolved_ts REAL,
                   acked_by TEXT,
                   acked_ts REAL)"""
        )
        # Dismissed (#727): the bar of an acknowledged, still-active condition is hidden
        # until it resolves. A new occurrence is a new row, so it shows again.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(alerts)").fetchall()]
        if "dismissed_ts" not in cols:
            self._conn.execute("ALTER TABLE alerts ADD COLUMN dismissed_ts REAL")
        if "dismissed_by" not in cols:
            self._conn.execute("ALTER TABLE alerts ADD COLUMN dismissed_by TEXT")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_alerts_code ON alerts(gateway_id, code, opened_ts DESC)")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_alerts_opened ON alerts(opened_ts DESC)")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS alert_deliveries(
                   alert_id INTEGER NOT NULL,
                   channel TEXT NOT NULL,
                   attempts INTEGER NOT NULL DEFAULT 0,
                   delivered_ts REAL,
                   last_error TEXT,
                   PRIMARY KEY(alert_id, channel))"""
        )
        self._conn.commit()

    def _alert_rows(self, cur) -> list[dict]:
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def insert_alert(self, *, gateway_id: str, kind: str, severity: str, code: str,
                     title: str, message: str, opened_ts: float,
                     last_ts: float | None = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO alerts(gateway_id, kind, severity, code, title, message,"
                " opened_ts, last_ts, count) VALUES (?,?,?,?,?,?,?,?,1)",
                (gateway_id or "", kind, severity, code, title, message,
                 float(opened_ts), float(last_ts if last_ts is not None else opened_ts)))
            self._conn.commit()
            return int(cur.lastrowid)

    def alert(self, alert_id: int) -> dict | None:
        with self._lock:
            rows = self._alert_rows(self._conn.execute(
                "SELECT * FROM alerts WHERE id=?", (int(alert_id),)))
        return rows[0] if rows else None

    def open_condition(self, gateway_id: str, code: str) -> dict | None:
        """The active (unresolved) condition for (gateway_id, code). At most one exists."""
        with self._lock:
            rows = self._alert_rows(self._conn.execute(
                "SELECT * FROM alerts WHERE gateway_id=? AND code=? AND kind='condition'"
                " AND resolved_ts IS NULL ORDER BY opened_ts DESC LIMIT 1",
                (gateway_id or "", code)))
        return rows[0] if rows else None

    def open_conditions(self) -> list[dict]:
        with self._lock:
            return self._alert_rows(self._conn.execute(
                "SELECT * FROM alerts WHERE kind='condition' AND resolved_ts IS NULL"))

    def latest_alert(self, gateway_id: str, code: str, *, unacked: bool = False) -> dict | None:
        q = "SELECT * FROM alerts WHERE gateway_id=? AND code=?"
        if unacked:
            q += " AND acked_ts IS NULL"
        with self._lock:
            rows = self._alert_rows(self._conn.execute(
                q + " ORDER BY last_ts DESC LIMIT 1", (gateway_id or "", code)))
        return rows[0] if rows else None

    def merge_alert(self, alert_id: int, *, message: str | None, now: float) -> None:
        """Fold a repeat into an existing alert: count + 1, last_ts moves (spec §3)."""
        with self._lock:
            self._conn.execute(
                "UPDATE alerts SET count=count+1, last_ts=?,"
                " message=COALESCE(?, message) WHERE id=?",
                (float(now), message, int(alert_id)))
            self._conn.commit()

    def touch_alert(self, alert_id: int, *, now: float) -> None:
        """A condition still bad: last_ts says when it was last seen bad."""
        with self._lock:
            self._conn.execute("UPDATE alerts SET last_ts=? WHERE id=?",
                               (float(now), int(alert_id)))
            self._conn.commit()

    def resolve_alert(self, alert_id: int, *, resolved_ts: float) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE alerts SET resolved_ts=? WHERE id=? AND resolved_ts IS NULL",
                (float(resolved_ts), int(alert_id)))
            self._conn.commit()

    def ack_alert(self, alert_id: int, *, acked_by: str, now: float) -> dict | None:
        """Acknowledge once. Returns the row, or None if there is no such alert. An
        alert already acknowledged keeps its first acknowledgement."""
        with self._lock:
            self._conn.execute(
                "UPDATE alerts SET acked_by=?, acked_ts=? WHERE id=? AND acked_ts IS NULL",
                (acked_by, float(now), int(alert_id)))
            self._conn.commit()
            rows = self._alert_rows(self._conn.execute(
                "SELECT * FROM alerts WHERE id=?", (int(alert_id),)))
        return rows[0] if rows else None

    def dismiss_alert(self, alert_id: int, *, dismissed_by: str, now: float) -> dict | None:
        """Dismiss once (#727). Returns the row, or None if there is no such alert."""
        with self._lock:
            self._conn.execute(
                "UPDATE alerts SET dismissed_by=?, dismissed_ts=? WHERE id=? AND dismissed_ts IS NULL",
                (dismissed_by, float(now), int(alert_id)))
            self._conn.commit()
            rows = self._alert_rows(self._conn.execute(
                "SELECT * FROM alerts WHERE id=?", (int(alert_id),)))
        return rows[0] if rows else None

    def alerts(self, *, open_only: bool = False, kind: str | None = None,
               since: float | None = None, gateway_id: str | None = None,
               limit: int = 100) -> list[dict]:
        """Alerts newest first. `open_only` is the UI's set (see _ALERT_OPEN_SQL)."""
        clauses, args = [], []
        if open_only:
            clauses.append(self._ALERT_OPEN_SQL)
        if kind:
            clauses.append("kind=?"); args.append(kind)
        if since is not None:
            clauses.append("last_ts>=?"); args.append(float(since))
        if gateway_id is not None:
            clauses.append("gateway_id=?"); args.append(gateway_id)
        q = "SELECT * FROM alerts"
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY opened_ts DESC, id DESC LIMIT ?"
        args.append(max(1, min(int(limit), 500)))
        with self._lock:
            return self._alert_rows(self._conn.execute(q, args))

    def alert_summary(self) -> dict:
        """`{level, open, latest_id}` over the open set (spec §4), plus `changed_ts`: the
        latest open, resolve or acknowledgement of any alert. `open` and `latest_id`
        cannot see a condition resolving while it is unacknowledged; this can."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*), MAX(id),"
                " SUM(CASE WHEN severity='critical' THEN 1 ELSE 0 END)"
                f" FROM alerts WHERE {self._ALERT_OPEN_SQL}").fetchone()
            changed = self._conn.execute(
                "SELECT MAX(MAX(opened_ts, COALESCE(resolved_ts, 0), COALESCE(acked_ts, 0)))"
                " FROM alerts").fetchone()[0]
        n, latest, crit = int(row[0] or 0), row[1], int(row[2] or 0)
        level = "critical" if crit else ("warning" if n else "ok")
        return {"level": level, "open": n, "latest_id": latest, "changed_ts": changed}

    def prune_alerts(self, *, days: int | None = None, now: float | None = None) -> int:
        """Age out CLOSED alerts — acknowledged and, for a condition, resolved — by the
        later of the two times. An open alert is never pruned, however old (spec §7)."""
        d = int(self.ALERT_RETENTION_DAYS if days is None else days)
        cutoff = float(now if now is not None else time.time()) - d * 86400
        where = (f"NOT {self._ALERT_OPEN_SQL}"
                 " AND MAX(COALESCE(acked_ts,0), COALESCE(resolved_ts,0)) < ?")
        with self._lock:
            self._conn.execute(
                "DELETE FROM alert_deliveries WHERE alert_id IN"
                f" (SELECT id FROM alerts WHERE {where})", (cutoff,))
            cur = self._conn.execute(f"DELETE FROM alerts WHERE {where}", (cutoff,))
            self._conn.commit()
            return cur.rowcount or 0

    # The delivery outbox: one row per (alert, channel); `delivered_ts` NULL = still owed.
    # A delivery deliberately not made (no HA configured, acknowledged before it went out)
    # is closed with a `skipped: …` last_error, so it is recorded rather than retried.
    def queue_delivery(self, alert_id: int, channel: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO alert_deliveries(alert_id, channel) VALUES (?,?)",
                (int(alert_id), channel))
            self._conn.commit()

    def pending_deliveries(self) -> list[dict]:
        with self._lock:
            return self._alert_rows(self._conn.execute(
                "SELECT * FROM alert_deliveries WHERE delivered_ts IS NULL"
                " AND (last_error IS NULL OR last_error NOT LIKE 'skipped:%')"
                " ORDER BY alert_id, channel"))

    def record_delivery(self, alert_id: int, channel: str, *, ok: bool, error: str = "",
                        now: float | None = None, attempted: bool = True) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE alert_deliveries SET attempts=attempts+?, delivered_ts=?,"
                " last_error=? WHERE alert_id=? AND channel=?",
                (1 if attempted else 0,
                 float(now if now is not None else time.time()) if ok else None,
                 None if ok else (error or "failed")[:300], int(alert_id), channel))
            self._conn.commit()

    def alert_deliveries(self, alert_id: int | None = None) -> list[dict]:
        q, args = "SELECT * FROM alert_deliveries", []
        if alert_id is not None:
            q += " WHERE alert_id=?"; args.append(int(alert_id))
        with self._lock:
            return self._alert_rows(self._conn.execute(q + " ORDER BY alert_id, channel", args))

    # ── app_config (generic KV; JSON-encoded values) ─────────────────────────
    # ── FranklinWH app messages (#1047) ─────────────────────────────────────────
    #: Rows kept per gateway; older ones are dropped.
    CLOUD_MESSAGES_CAP = 500
    #: Message id -> event code entries kept per gateway (cloud_tables).
    CLOUD_MESSAGE_EVENTS_CAP = 2000

    def _migrate_control_locks(self) -> None:
        """Home Assistant's Control Locks (control_lock), per gateway: each lock's state and
        when it last changed, and the master's re-arm deadline. No row: the defaults."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS control_locks(
                   gateway_id TEXT NOT NULL,
                   lock TEXT NOT NULL,
                   on_state INTEGER NOT NULL,
                   updated_ts REAL,
                   rearm_at REAL,
                   PRIMARY KEY(gateway_id, lock))""")
        self._conn.commit()

    def control_locks(self, gateway_id: str) -> dict:
        """lock -> {"on", "updated_ts", "rearm_at"} for one gateway (empty: defaults)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT lock, on_state, updated_ts, rearm_at FROM control_locks "
                "WHERE gateway_id=?", (gateway_id,)).fetchall()
        return {r[0]: {"on": bool(r[1]), "updated_ts": r[2], "rearm_at": r[3]} for r in rows}

    def set_control_lock(self, gateway_id: str, lock: str, on: bool,
                         updated_ts: float | None, *, rearm_at: float | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO control_locks(gateway_id, lock, on_state, updated_ts, rearm_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT(gateway_id, lock) DO UPDATE SET "
                "on_state=excluded.on_state, updated_ts=excluded.updated_ts, "
                "rearm_at=excluded.rearm_at",
                (gateway_id, lock, int(bool(on)), updated_ts, rearm_at))
            self._conn.commit()

    def _migrate_cloud_messages(self) -> None:
        """The FranklinWH app's push messages, by the cloud's message id, per gateway:
        what has been seen (so a restart never announces one again) and the Logs view."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS cloud_messages(
                   gateway_id TEXT NOT NULL,
                   msg_id TEXT NOT NULL,
                   title TEXT, content TEXT, type INTEGER, sub_type INTEGER,
                   msg_time TEXT, seen_ts REAL NOT NULL,
                   PRIMARY KEY(gateway_id, msg_id))""")
        self._conn.execute("CREATE INDEX IF NOT EXISTS ix_cloud_messages "
                           "ON cloud_messages(gateway_id, seen_ts DESC)")
        # The message's UTC instant (epoch s), from creationTime; rows stored before it
        # existed are converted on read.
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(cloud_messages)")]
        if "msg_ts" not in cols:
            self._conn.execute("ALTER TABLE cloud_messages ADD COLUMN msg_ts REAL")
        # The app's category (cloud_tables) and whether the message had no gateway (a
        # promotion): rows stored before them are Other until the next categorise.
        if "category" not in cols:
            self._conn.execute("ALTER TABLE cloud_messages ADD COLUMN category TEXT")
        if "account_wide" not in cols:
            self._conn.execute("ALTER TABLE cloud_messages ADD COLUMN account_wide INTEGER")
        # Message id -> the cloud's event code (NULL: looked up, not found), per gateway.
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS cloud_message_events(
                   gateway_id TEXT NOT NULL,
                   msg_id TEXT NOT NULL,
                   event INTEGER,
                   seen_ts REAL NOT NULL,
                   PRIMARY KEY(gateway_id, msg_id))""")
        self._conn.commit()

    def add_cloud_messages(self, gateway_id: str, rows: list[dict], now: float) -> list[dict]:
        """Store the messages not seen before; return those, in the order given."""
        new: list[dict] = []
        with self._lock:
            for r in rows:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO cloud_messages(gateway_id, msg_id, title, content, "
                    "type, sub_type, msg_time, msg_ts, seen_ts, account_wide) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (gateway_id, r["msg_id"], r.get("title"), r.get("content"), r.get("type"),
                     r.get("sub_type"), r.get("time"), r.get("ts"), float(now),
                     None if r.get("account_wide") is None else int(bool(r["account_wide"]))))
                if cur.rowcount:
                    new.append(r)
            if new:
                self._conn.execute(
                    "DELETE FROM cloud_messages WHERE gateway_id=? AND msg_id NOT IN "
                    "(SELECT msg_id FROM cloud_messages WHERE gateway_id=? "
                    "ORDER BY seen_ts DESC, CAST(msg_id AS INTEGER) DESC LIMIT ?)",
                    (gateway_id, gateway_id, self.CLOUD_MESSAGES_CAP))
            self._conn.commit()
        return new

    def cloud_message_count(self, gateway_id: str) -> int:
        """How many app messages are stored for this gateway."""
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM cloud_messages WHERE "
                                          "gateway_id=?", (gateway_id,)).fetchone()[0])

    def cloud_messages(self, gateway_id: str | None = None, *, limit: int = 200) -> list[dict]:
        """Stored app messages, newest first: by when the bridge first saw them, then by
        the cloud's id (one page arrives at once)."""
        q = ("SELECT gateway_id, msg_id, title, content, type, sub_type, msg_time AS time, "
             "msg_ts AS ts, seen_ts, category FROM cloud_messages")
        args: list = []
        if gateway_id:
            q += " WHERE gateway_id=?"
            args.append(gateway_id)
        q += " ORDER BY seen_ts DESC, CAST(msg_id AS INTEGER) DESC LIMIT ?"
        args.append(max(1, min(int(limit), 1000)))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        from .cloud_messages import utc_epoch
        for r in rows:
            if r["ts"] is None:
                r["ts"] = utc_epoch(r["time"])
        return rows

    def cloud_message_events(self, gateway_id: str) -> dict:
        """Message id -> the cloud's event code (None: looked up, not found)."""
        with self._lock:
            return {r[0]: r[1] for r in self._conn.execute(
                "SELECT msg_id, event FROM cloud_message_events WHERE gateway_id=?",
                (gateway_id,))}

    def set_cloud_message_events(self, gateway_id: str, events: dict, now: float) -> None:
        """Keep event codes by message id; a found code is never replaced by None."""
        with self._lock:
            for msg_id, event in (events or {}).items():
                self._conn.execute(
                    "INSERT INTO cloud_message_events(gateway_id, msg_id, event, seen_ts) "
                    "VALUES (?,?,?,?) ON CONFLICT(gateway_id, msg_id) DO UPDATE SET "
                    "event=COALESCE(excluded.event, cloud_message_events.event), "
                    "seen_ts=excluded.seen_ts",
                    (gateway_id, str(msg_id), event, float(now)))
            self._conn.execute(
                "DELETE FROM cloud_message_events WHERE gateway_id=? AND msg_id NOT IN "
                "(SELECT msg_id FROM cloud_message_events WHERE gateway_id=? "
                "ORDER BY seen_ts DESC, CAST(msg_id AS INTEGER) DESC LIMIT ?)",
                (gateway_id, gateway_id, self.CLOUD_MESSAGE_EVENTS_CAP))
            self._conn.commit()

    def set_cloud_message_categories(self, gateway_id: str, fn) -> None:
        """Set each stored message's category to ``fn(msg_id, account_wide)``."""
        with self._lock:
            rows = self._conn.execute("SELECT msg_id, account_wide, category FROM "
                                      "cloud_messages WHERE gateway_id=?",
                                      (gateway_id,)).fetchall()
            for msg_id, aw, cat in rows:
                new = fn(msg_id, bool(aw))
                if new != cat:
                    self._conn.execute("UPDATE cloud_messages SET category=? WHERE "
                                       "gateway_id=? AND msg_id=?", (new, gateway_id, msg_id))
            self._conn.commit()

    def _migrate_app_config(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS app_config(
                   key TEXT PRIMARY KEY,
                   value TEXT NOT NULL,
                   updated_at REAL NOT NULL DEFAULT 0)""")
        self._conn.commit()

    def get_config(self, key: str, default=None):
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM app_config WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_config(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO app_config(key,value,updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                "updated_at=excluded.updated_at",
                (key, value, time.time()))
            self._conn.commit()

    def prune(self, retention_days: int, now: int) -> int:
        """Delete rows older than ``retention_days``, and roll the full poll of rows
        older than :data:`POLL_RAW_DAYS` up into hourly mean/min/max. Returns metrics
        rows deleted. ``retention_days`` 0 keeps every row (Forever, #540)."""
        self._roll_up_poll(now - POLL_RAW_DAYS * 86400)
        if retention_days <= 0:
            return 0
        cutoff = now - retention_days * 86400
        with self._lock:
            cur = self._conn.execute("DELETE FROM metrics WHERE ts < ?", (cutoff,))
            self._conn.execute("DELETE FROM metrics_poll_hourly WHERE ts < ?", (cutoff,))
            self._conn.commit()
            return cur.rowcount

    def _roll_up_poll(self, before: int) -> None:
        """Hours wholly before ``before``: their polls become one hourly row per gateway
        (mean/min/max of each number, like Home Assistant's long-term statistics), and
        the per-poll JSON is cleared. The chart columns are left as they are."""
        before -= before % 3600
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, COALESCE(gateway_id, ''), poll FROM metrics "
                "WHERE poll IS NOT NULL AND ts < ? ORDER BY ts", (before,)).fetchall()
            if not rows:
                return
            hours: dict = {}
            for ts, gw, poll in rows:
                try:
                    vals = json.loads(poll)
                except ValueError:
                    continue
                h = hours.setdefault((gw, ts - ts % 3600), {"n": 0, "acc": {}})
                h["n"] += 1
                for k, v in vals.items():
                    a = h["acc"].setdefault(k, [0.0, 0, v, v])
                    a[0] += v
                    a[1] += 1
                    a[2] = min(a[2], v)
                    a[3] = max(a[3], v)
            for (gw, hts), h in hours.items():
                stats = {k: {"mean": round(a[0] / a[1], 3), "min": a[2], "max": a[3]}
                         for k, a in h["acc"].items()}
                self._conn.execute(
                    "INSERT OR IGNORE INTO metrics_poll_hourly(ts, gateway_id, n, stats) "
                    "VALUES (?,?,?,?)", (hts, gw, h["n"], json.dumps(stats, separators=(",", ":"))))
            self._conn.execute(
                "UPDATE metrics SET poll = NULL WHERE poll IS NOT NULL AND ts < ?", (before,))
            self._conn.commit()

    def poll_hourly(self, start: int, end: int, gateway: str | None = None) -> list[dict]:
        """Hourly mean/min/max of every polled number, for hours older than
        :data:`POLL_RAW_DAYS`."""
        gw_sql = " AND gateway_id = :gw" if gateway is not None else ""
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, n, stats FROM metrics_poll_hourly "
                "WHERE ts BETWEEN :s AND :e" + gw_sql + " ORDER BY ts",
                {"s": start, "e": end, "gw": gateway}).fetchall()
        return [{"ts": ts, "n": n, "stats": json.loads(stats)} for ts, n, stats in rows]

    def first_ts(self, gateway: str | None = None) -> int | None:
        """The oldest stored sample's time (epoch s), for one gateway or all; None if empty."""
        if gateway is not None:
            sql, args = "SELECT MIN(ts) FROM metrics WHERE gateway_id = ?", (gateway,)
        else:
            sql, args = "SELECT MIN(ts) FROM metrics", ()
        with self._lock:
            return self._conn.execute(sql, args).fetchone()[0]

    def info(self, gateway: str | None = None) -> dict:
        if gateway is not None:
            sql = "SELECT COUNT(*), MIN(ts), MAX(ts) FROM metrics WHERE gateway_id = ?"
            args: tuple = (gateway,)
        else:
            sql, args = "SELECT COUNT(*), MIN(ts), MAX(ts) FROM metrics", ()
        with self._lock:
            row = self._conn.execute(sql, args).fetchone()
        db_bytes = None
        if self.path != ":memory:":
            try:
                db_bytes = Path(self.path).stat().st_size
            except OSError:
                db_bytes = None
        return {
            "count": row[0] or 0,
            "first_ts": row[1],
            "last_ts": row[2],
            "db_bytes": db_bytes,
        }

    # ── scheduled health check: daily snapshot and reports ──────────────────────
    #: Snapshot columns (health_report.py fills them). Daily totals are Wh.
    HEALTH_DAILY_COLS = ("gateway_id", "day", "ts", "soh", "soc", "battery_charged_wh",
                         "battery_discharged_wh", "solar_wh", "grid_import_wh",
                         "grid_export_wh", "load_wh", "alerts", "log_warnings",
                         "log_errors")

    def _migrate_health(self) -> None:
        """``health_daily``: one row per gateway per site day (gateway '' is the bridge
        itself), kept for good, so trends outlive the purges. ``health_reports``: the
        daily and weekly reports, their body as JSON."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS health_daily(
                   gateway_id TEXT NOT NULL, day TEXT NOT NULL, ts REAL NOT NULL,
                   soh REAL, soc REAL, battery_charged_wh REAL,
                   battery_discharged_wh REAL, solar_wh REAL, grid_import_wh REAL,
                   grid_export_wh REAL, load_wh REAL, alerts INTEGER,
                   log_warnings INTEGER, log_errors INTEGER,
                   PRIMARY KEY(gateway_id, day))""")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS health_reports(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   kind TEXT NOT NULL, period TEXT NOT NULL, ts REAL NOT NULL,
                   level TEXT NOT NULL, headline TEXT NOT NULL, body TEXT NOT NULL)""")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_health_reports ON health_reports(kind, ts DESC)")
        self._conn.commit()

    def health_snapshot_days(self, day: str) -> set[str]:
        """The gateways (and '' for the bridge) that already have a row for ``day``."""
        with self._lock:
            return {r[0] for r in self._conn.execute(
                "SELECT gateway_id FROM health_daily WHERE day=?", (day,))}

    def save_health_snapshot(self, row: dict) -> None:
        cols = self.HEALTH_DAILY_COLS
        with self._lock:
            self._conn.execute(
                f"INSERT OR IGNORE INTO health_daily({', '.join(cols)}) "
                f"VALUES ({', '.join('?' * len(cols))})", tuple(row.get(c) for c in cols))
            self._conn.commit()

    def health_snapshots(self, gateway_id: str | None = None, days: int = 31) -> list[dict]:
        """Newest first; ``gateway_id`` '' is the bridge's own row."""
        q, args = "SELECT * FROM health_daily", []
        if gateway_id is not None:
            q += " WHERE gateway_id=?"; args.append(gateway_id)
        q += " ORDER BY day DESC, gateway_id LIMIT ?"
        args.append(int(days) * (1 if gateway_id is not None else 50))
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def day_energy(self, gateway_id: str, start: float, end: float) -> dict | None:
        """The day's daily counters (kWh, the aGate resets them at midnight) as their
        highest value in [start, end), and the last SoC; None with no poll that day."""
        keys = ("kwh_fhp_chg", "kwh_fhp_di", "kwh_sun", "kwh_uti_in", "kwh_uti_out",
                "kwh_load")
        sel = ", ".join(f"MAX(json_extract(poll, '$.\"power.{k}\"'))" for k in keys)
        with self._lock:
            row = self._conn.execute(
                f"SELECT COUNT(*), {sel} FROM metrics WHERE gateway_id=? AND ts>=? AND ts<?",
                (gateway_id, start, end)).fetchone()
            if not row or not row[0]:
                return None
            soc = self._conn.execute(
                "SELECT soc FROM metrics WHERE gateway_id=? AND ts>=? AND ts<? AND soc IS "
                "NOT NULL ORDER BY ts DESC LIMIT 1", (gateway_id, start, end)).fetchone()
        return {**dict(zip(keys, row[1:])), "soc": soc[0] if soc else None}

    def soc_series(self, gateway_id: str, start: float, end: float) -> list[float]:
        """The gateway's SoC readings in [start, end), oldest first."""
        with self._lock:
            return [r[0] for r in self._conn.execute(
                "SELECT soc FROM metrics WHERE gateway_id=? AND ts>=? AND ts<? AND soc IS NOT "
                "NULL ORDER BY ts", (gateway_id, start, end))]

    def count_alerts_opened(self, start: float, end: float,
                            gateway_id: str | None = None) -> int:
        q, args = "SELECT COUNT(*) FROM alerts WHERE opened_ts>=? AND opened_ts<?", [start, end]
        if gateway_id is not None:
            q += " AND gateway_id=?"; args.append(gateway_id)
        with self._lock:
            return int(self._conn.execute(q, args).fetchone()[0])

    def count_logs(self, start: float, end: float, level_no_min: int,
                   level_no_max: int = 100) -> int:
        with self._lock:
            return int(self._conn.execute(
                "SELECT COUNT(*) FROM app_logs WHERE ts>=? AND ts<? AND level_no>=? AND "
                "level_no<=?", (start, end, level_no_min, level_no_max)).fetchone()[0])

    def problem_logs(self, since: float, until: float, limit: int = 100000) -> list[tuple]:
        """``(ts, level_no, name, message)`` of warnings and worse, oldest first."""
        with self._lock:
            return self._conn.execute(
                "SELECT ts, level_no, name, message FROM app_logs WHERE ts>=? AND ts<=? AND "
                "level_no>=30 ORDER BY ts LIMIT ?", (since, until, limit)).fetchall()

    def save_health_report(self, kind: str, period: str, ts: float, level: str,
                           headline: str, body: str, keep_days: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO health_reports(kind, period, ts, level, headline, body) "
                "VALUES (?,?,?,?,?,?)", (kind, period, ts, level, headline, body))
            self._conn.execute("DELETE FROM health_reports WHERE ts<?",
                               (ts - keep_days * 86400,))
            self._conn.commit()
            return int(cur.lastrowid)

    def _health_rows(self, q: str, args) -> list[dict]:
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def health_report(self, report_id: int) -> dict | None:
        rows = self._health_rows("SELECT * FROM health_reports WHERE id=?", (int(report_id),))
        return rows[0] if rows else None

    def latest_health_report(self, kind: str = "daily") -> dict | None:
        rows = self._health_rows("SELECT * FROM health_reports WHERE kind=? "
                                 "ORDER BY ts DESC, id DESC LIMIT 1", (kind,))
        return rows[0] if rows else None

    def has_health_report(self, kind: str, period: str) -> bool:
        return bool(self._health_rows("SELECT id FROM health_reports WHERE kind=? AND "
                                      "period=? LIMIT 1", (kind, period)))

    def health_reports(self, kind: str | None = None, limit: int = 60) -> list[dict]:
        q, args = "SELECT id, kind, period, ts, level, headline FROM health_reports", []
        if kind:
            q += " WHERE kind=?"; args.append(kind)
        q += " ORDER BY ts DESC, id DESC LIMIT ?"
        args.append(max(1, min(int(limit), 400)))
        return self._health_rows(q, args)

    # ── FranklinWH TOU schedule: dated copies from the cloud (cloud_tou.py) ────────
    def _migrate_wear(self) -> None:
        """Battery wear (#713, hems): ``wear_samples`` every few minutes (SoC and the aGate's
        daily charge and discharge counters, for SoC-matched efficiency) and
        ``wear_events``, each charge or discharge block hems's tracker closed, as JSON."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS wear_samples(
                   gateway_id TEXT NOT NULL, ts REAL NOT NULL, soc REAL, chg_kwh REAL,
                   dis_kwh REAL, power_w REAL, temp_c REAL, PRIMARY KEY(gateway_id, ts))""")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS wear_events(
                   id INTEGER PRIMARY KEY AUTOINCREMENT, gateway_id TEXT NOT NULL,
                   start REAL NOT NULL, body TEXT NOT NULL)""")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_wear_events ON wear_events(gateway_id, start)")

    def wear_sample_add(self, gateway_id: str, ts: float, *, soc, chg_kwh, dis_kwh,
                        power_w, temp_c) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO wear_samples VALUES (?,?,?,?,?,?,?)",
                (gateway_id, ts, soc, chg_kwh, dis_kwh, power_w, temp_c))
            self._conn.commit()

    def wear_samples(self, gateway_id: str, since: float) -> list[dict]:
        """Oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, soc, chg_kwh, dis_kwh, power_w, temp_c FROM wear_samples "
                "WHERE gateway_id=? AND ts>=? ORDER BY ts", (gateway_id, since)).fetchall()
        return [{"ts": r[0], "soc": r[1], "chg": r[2], "dis": r[3], "power_w": r[4],
                 "temp_c": r[5]} for r in rows]

    def wear_samples_prune(self, before: float) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM wear_samples WHERE ts < ?", (before,))
            self._conn.commit()

    def wear_event_add(self, gateway_id: str, event: dict) -> None:
        with self._lock:
            self._conn.execute("INSERT INTO wear_events(gateway_id, start, body) VALUES (?,?,?)",
                               (gateway_id, event.get("start") or 0, json.dumps(event)))
            self._conn.commit()

    def wear_events(self, gateway_id: str, limit: int = 50) -> list[dict]:
        """Newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT body FROM wear_events WHERE gateway_id=? ORDER BY start DESC LIMIT ?",
                (gateway_id, int(limit))).fetchall()
        return [json.loads(r[0]) for r in rows]

    def _migrate_cloud_tou(self) -> None:
        """One row per distinct schedule per gateway: ``first_ts`` when it was first read,
        ``checked_ts`` when it was last read unchanged; ``body`` is the schedule as JSON."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS cloud_tou(
                   id INTEGER PRIMARY KEY AUTOINCREMENT, gateway_id TEXT NOT NULL,
                   first_ts REAL NOT NULL, checked_ts REAL NOT NULL, cloud_updated TEXT,
                   digest TEXT NOT NULL, reason TEXT NOT NULL, body TEXT NOT NULL)""")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_cloud_tou ON cloud_tou(gateway_id, first_ts DESC)")
        self._conn.commit()

    def _cloud_tou_rows(self, q: str, args) -> list[dict]:
        with self._lock:
            cur = self._conn.execute(q, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def latest_cloud_tou(self, gateway_id: str) -> dict | None:
        rows = self._cloud_tou_rows("SELECT * FROM cloud_tou WHERE gateway_id=? "
                                    "ORDER BY first_ts DESC, id DESC LIMIT 1", (gateway_id,))
        return rows[0] if rows else None

    def save_cloud_tou(self, gateway_id: str, ts: float, cloud_updated: str, digest: str,
                       reason: str, body: str) -> tuple[dict, bool]:
        """A new copy when the schedule differs from the latest, else the latest checked
        again. Returns (row, changed)."""
        last = self.latest_cloud_tou(gateway_id)
        with self._lock:
            if last and last["digest"] == digest:
                self._conn.execute("UPDATE cloud_tou SET checked_ts=? WHERE id=?",
                                   (ts, last["id"]))
                changed = False
            else:
                self._conn.execute(
                    "INSERT INTO cloud_tou(gateway_id, first_ts, checked_ts, cloud_updated, "
                    "digest, reason, body) VALUES (?,?,?,?,?,?,?)",
                    (gateway_id, ts, ts, cloud_updated, digest, reason, body))
                changed = True
            self._conn.commit()
        return self.latest_cloud_tou(gateway_id), changed

    def _migrate_cloud_tou_backups(self) -> None:
        """The schedule as the cloud returned it (``body``, raw) before each edit or restore
        from the bridge (#421), so it can be put back."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS cloud_tou_backups(
                   id INTEGER PRIMARY KEY AUTOINCREMENT, gateway_id TEXT NOT NULL,
                   ts REAL NOT NULL, reason TEXT NOT NULL, body TEXT NOT NULL)""")
        self._conn.commit()

    def add_cloud_tou_backup(self, gateway_id: str, ts: float, reason: str, body: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO cloud_tou_backups(gateway_id, ts, reason, body) VALUES (?,?,?,?)",
                (gateway_id, ts, reason, body))
            self._conn.commit()
            return int(cur.lastrowid)

    def cloud_tou_backup(self, gateway_id: str, backup_id: int) -> dict | None:
        rows = self._cloud_tou_rows("SELECT * FROM cloud_tou_backups WHERE gateway_id=? AND id=?",
                                    (gateway_id, int(backup_id)))
        return rows[0] if rows else None

    def cloud_tou_backups(self, gateway_id: str, limit: int = 20) -> list[dict]:
        return self._cloud_tou_rows(
            "SELECT id, ts, reason FROM cloud_tou_backups WHERE gateway_id=? "
            "ORDER BY ts DESC, id DESC LIMIT ?", (gateway_id, max(1, min(int(limit), 200))))

    def cloud_tou_history(self, gateway_id: str, limit: int = 50) -> list[dict]:
        return self._cloud_tou_rows(
            "SELECT id, first_ts, checked_ts, cloud_updated, reason FROM cloud_tou "
            "WHERE gateway_id=? ORDER BY first_ts DESC, id DESC LIMIT ?",
            (gateway_id, max(1, min(int(limit), 500))))

    # ── admin: storage insight + backup / restore / vacuum ────────────────────
    #: Tables surfaced in the storage view, richest-first bias handled at call time.
    _STORAGE_TABLES = ("metrics", "bms_samples", "bms_sessions", "dispatches",
                       "schedule_log", "control_log", "app_config", "gateways",
                       "sites", "meters", "utilities", "tariffs", "schedules",
                       "notify_devices", "ha_instances", "ha_exposed",
                       "health_daily", "health_reports")
    #: Of those, the time-series tables whose age span is worth showing.
    _TS_TABLES = frozenset({"metrics", "bms_samples", "schedule_log", "control_log",
                            "dispatches"})

    def storage_stats(self) -> dict:
        """Disk-usage insight: total DB bytes + SQLite page accounting + per-table row
        counts and time span (days). Read-only; never raises on a missing table."""
        db_bytes = page_size = page_count = freelist = None
        if self.path != ":memory:":
            try:
                db_bytes = Path(self.path).stat().st_size
            except OSError:
                db_bytes = None
        side = {}
        for suffix in ("wal", "shm"):
            try:
                side[suffix] = Path(self.path + "-" + suffix).stat().st_size if self.path != ":memory:" else None
            except OSError:
                side[suffix] = None
        tables: list[dict] = []
        with self._lock:
            try:
                sizes = dict(self._conn.execute(
                    "SELECT name, SUM(pgsize) FROM dbstat GROUP BY name").fetchall())
            except Exception:  # noqa: BLE001 — SQLite built without dbstat
                sizes = {}
            try:
                page_size = self._conn.execute("PRAGMA page_size").fetchone()[0]
                page_count = self._conn.execute("PRAGMA page_count").fetchone()[0]
                freelist = self._conn.execute("PRAGMA freelist_count").fetchone()[0]
            except Exception:  # pragma: no cover
                pass
            existing = {r[0] for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for t in self._STORAGE_TABLES:
                if t not in existing:
                    continue
                try:
                    rows = self._conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                except Exception:  # pragma: no cover
                    rows = None
                span = None
                if t in self._TS_TABLES and rows:
                    try:
                        lo, hi = self._conn.execute(
                            f"SELECT MIN(ts), MAX(ts) FROM {t}").fetchone()
                        if lo and hi:
                            span = round((hi - lo) / 86400, 1)
                    except Exception:  # pragma: no cover
                        span = None
                tables.append({"name": t, "rows": rows, "span_days": span,
                               "bytes": sizes.get(t)})
        tables.sort(key=lambda x: (x["rows"] or 0), reverse=True)
        total = sum(v for v in (db_bytes, side["wal"], side["shm"]) if v)
        return {"db_bytes": db_bytes, "wal_bytes": side["wal"], "shm_bytes": side["shm"],
                "total_bytes": total, "page_size": page_size, "page_count": page_count,
                "freelist_count": freelist, "tables": tables}

    def backup_to(self, dest_path: str) -> int:
        """Write a CONSISTENT snapshot of the live DB to ``dest_path`` (SQLite online-backup
        API — safe while the bridge keeps running). Returns the snapshot size in bytes."""
        dst = sqlite3.connect(dest_path)
        try:
            with self._lock:
                self._conn.backup(dst)
        finally:
            dst.close()
        return Path(dest_path).stat().st_size

    def restore_from(self, src_path: str) -> None:
        """Replace the live DB CONTENT with a backup file, in place, via the online-backup
        API — atomic within the live connection, so no reconnect/restart is needed and open
        handles keep working. DESTRUCTIVE: the current content is overwritten."""
        src = sqlite3.connect(src_path)
        try:
            with self._lock:
                src.backup(self._conn)
                self._conn.commit()
        finally:
            src.close()

    def vacuum(self) -> int:
        """Compact the DB file (reclaim freelist pages). Returns the new size in bytes."""
        with self._lock:
            prev = self._conn.isolation_level
            try:
                self._conn.isolation_level = None      # VACUUM can't run in a transaction
                self._conn.execute("VACUUM")
            finally:
                self._conn.isolation_level = prev
        try:
            return Path(self.path).stat().st_size
        except OSError:
            return 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def history_bucket(start: int, bucket: int | None, now: float | None = None) -> int | None:
    """The bucket to read ``start``.. with: never finer than 5 minutes once the window
    reaches back past POLL_RAW_DAYS, where only 5-minute rows are left (#540); finer
    would show the gaps between them as breaks."""
    now = time.time() if now is None else now
    if bucket and bucket < ROLLUP_BUCKET_S and start < now - POLL_RAW_DAYS * 86400:
        return ROLLUP_BUCKET_S
    return bucket


def history_maintenance(store: "MetricsStore", retention_days: int, now: int | None = None,
                        *, bms_keep_days: float | None = None,
                        bms_max_mb: float | None = None) -> dict:
    """Delete what is past ``retention_days`` (0 = Forever), then keep older samples
    as 5-minute rows. Logs what it did (#540); nothing when there was nothing to do.
    Battery recordings are purged by their own age and size limits when given."""
    now = int(time.time()) if now is None else int(now)
    deleted = store.prune(retention_days, now)
    if deleted:
        log.info("Local history: deleted %d rows older than %d days", deleted, retention_days)
    if bms_keep_days is not None and bms_max_mb is not None:
        gone = store.prune_bms(bms_keep_days, bms_max_mb, now)
        if gone:
            log.info("Battery recordings: deleted %d (over %g days or %g MB)",
                     gone, bms_keep_days, bms_max_mb)
    done = store.roll_up(now)
    if done["samples"]:
        log.info("Local history: %d samples older than %d days kept as %d five-minute rows "
                 "(full resolution for the last %d days)",
                 done["samples"], POLL_RAW_DAYS, done["rows"], POLL_RAW_DAYS)
    return {"deleted": deleted, **done}


_last_maintenance: dict[str, float] = {}


def maybe_maintain(store: "MetricsStore", retention_days: int, *,
                   bms_keep_days: float | None = None,
                   bms_max_mb: float | None = None) -> dict | None:
    """history_maintenance at most once an hour per database, however many pollers
    call it."""
    now = time.time()
    if now - _last_maintenance.get(store.path, 0.0) < 3600:
        return None
    _last_maintenance[store.path] = now
    return history_maintenance(store, retention_days, int(now),
                               bms_keep_days=bms_keep_days, bms_max_mb=bms_max_mb)


def _tiers_json(tiers) -> str | None:
    """Serialise the tier block, keeping only the four known array keys.

    Anything unexpected → None. Recording nothing is better than recording
    something that later reads as data.
    """
    if not isinstance(tiers, dict):
        return None
    kept = {k: v for k, v in tiers.items() if k in _TIER_KEYS and isinstance(v, list)}
    if not kept:
        return None
    try:
        return json.dumps(kept, separators=(",", ":"))
    except (TypeError, ValueError):
        return None


def _poll_json(poll) -> str | None:
    """Every number in the poll summary as one flat JSON object, keyed by path
    (``battery.apowers[0].soc``). Booleans are kept as 0/1. Text is left out, so serials
    and names are never stored here. Anything unusable → None."""
    if not isinstance(poll, dict):
        return None
    flat: dict = {}

    def walk(v, path):
        if isinstance(v, bool):
            flat[path] = int(v)
        elif isinstance(v, (int, float)):
            flat[path] = v
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(x, f"{path}.{k}" if path else str(k))
        elif isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                walk(x, f"{path}[{i}]")

    walk(poll, "")
    return json.dumps(flat, separators=(",", ":")) if flat else None


def _num(v):
    """Coerce to float for the numeric columns; None/non-numeric → None (NULL)."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _round(v, ndigits):
    if v is None:
        return None
    r = round(float(v), ndigits)
    return int(r) if ndigits == 0 else r


# -- process-global singleton (app + poller share ONE instance) -----------------
_stores: dict[str, MetricsStore] = {}
_stores_lock = threading.Lock()


def get_store(settings: Settings) -> MetricsStore | None:
    """Return the shared store. Lazily created and keyed by ``metrics_db`` so the app and
    poller share a single instance/connection.

    Always open, whatever ``metrics_active`` says: the same database holds the gateway
    roster, setup state and settings, not only metric history. Returning None when metrics
    were off made a fresh add-on install unable to add any gateway (#81). Whether history
    samples are *recorded* is the poller's decision (``metrics_active``), not this one's."""
    key = settings.metrics_db
    with _stores_lock:
        store = _stores.get(key)
        if store is None:
            store = MetricsStore(key)
            _stores[key] = store
        return store


def reset_store() -> None:
    """Test hook — close and forget all cached stores."""
    with _stores_lock:
        for store in _stores.values():
            try:
                store.close()
            except Exception:  # noqa: BLE001
                pass
        _stores.clear()
