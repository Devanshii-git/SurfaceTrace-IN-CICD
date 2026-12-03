"""Infrastructure volatility, longitudinal decay, and 24h ephemeral retention module.

Tracks operational reachability snapshots of discovered .onion leads across days
and surveillance cycles, rolls up anonymous numeric counts into `volatility_telemetry`,
and purges expired `origin = 'live'` raw data (>24h) while keeping Page 5 stats intact.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from st.db import get_conn, init_db

LIVE_DATA_TTL_HOURS = 24


def _ensure_history_table(conn: sqlite3.Connection) -> None:
    """Create lead_status_history, volatility_telemetry, and app_meta tables if missing."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_status_history (
          id INTEGER PRIMARY KEY,
          run_id INTEGER NOT NULL,
          onion TEXT NOT NULL REFERENCES leads(onion) ON DELETE CASCADE,
          operational_status TEXT NOT NULL DEFAULT 'active',
          recorded_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS volatility_telemetry (
          id INTEGER PRIMARY KEY,
          run_id INTEGER UNIQUE NOT NULL,
          recorded_at TEXT NOT NULL,
          total_leads INTEGER NOT NULL DEFAULT 0,
          active_count INTEGER NOT NULL DEFAULT 0,
          taken_down_count INTEGER NOT NULL DEFAULT 0,
          seized_count INTEGER NOT NULL DEFAULT 0,
          high_total INTEGER NOT NULL DEFAULT 0,
          high_active INTEGER NOT NULL DEFAULT 0,
          medium_total INTEGER NOT NULL DEFAULT 0,
          medium_active INTEGER NOT NULL DEFAULT 0,
          low_total INTEGER NOT NULL DEFAULT 0,
          low_active INTEGER NOT NULL DEFAULT 0,
          purged_live_count INTEGER NOT NULL DEFAULT 0,
          live_total INTEGER NOT NULL DEFAULT 0,
          live_active INTEGER NOT NULL DEFAULT 0,
          live_taken_down INTEGER NOT NULL DEFAULT 0,
          live_seized INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    try:
        tel_cols = {r[1] for r in conn.execute("PRAGMA table_info(volatility_telemetry)").fetchall()}
        if "live_total" not in tel_cols:
            conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_total INTEGER NOT NULL DEFAULT 0")
        if "live_active" not in tel_cols:
            conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_active INTEGER NOT NULL DEFAULT 0")
        if "live_taken_down" not in tel_cols:
            conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_taken_down INTEGER NOT NULL DEFAULT 0")
        if "live_seized" not in tel_cols:
            conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_seized INTEGER NOT NULL DEFAULT 0")
    except Exception:
        pass
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_meta (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_history_run ON lead_status_history(run_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_history_onion ON lead_status_history(onion);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_history_recorded_at ON lead_status_history(recorded_at);")


def _sync_telemetry_for_run(
    conn: sqlite3.Connection,
    run_id: int,
    recorded_at: str,
    purged_live_count: int = 0,
) -> None:
    """Roll up anonymous aggregate counts for a run into volatility_telemetry."""
    cur = conn.cursor()
    cur.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN h.operational_status = 'active' THEN 1 ELSE 0 END) AS active_cnt,
            SUM(CASE WHEN h.operational_status = 'taken_down' THEN 1 ELSE 0 END) AS down_cnt,
            SUM(CASE WHEN h.operational_status = 'seized' THEN 1 ELSE 0 END) AS seized_cnt,
            SUM(CASE WHEN COALESCE(l.band, 'low') = 'high' THEN 1 ELSE 0 END) AS h_tot,
            SUM(CASE WHEN COALESCE(l.band, 'low') = 'high' AND h.operational_status = 'active' THEN 1 ELSE 0 END) AS h_act,
            SUM(CASE WHEN COALESCE(l.band, 'low') = 'medium' THEN 1 ELSE 0 END) AS m_tot,
            SUM(CASE WHEN COALESCE(l.band, 'low') = 'medium' AND h.operational_status = 'active' THEN 1 ELSE 0 END) AS m_act,
            SUM(CASE WHEN COALESCE(l.band, 'low') = 'low' THEN 1 ELSE 0 END) AS l_tot,
            SUM(CASE WHEN COALESCE(l.band, 'low') = 'low' AND h.operational_status = 'active' THEN 1 ELSE 0 END) AS l_act,
            SUM(CASE WHEN l.origin = 'live' THEN 1 ELSE 0 END) AS live_tot,
            SUM(CASE WHEN l.origin = 'live' AND h.operational_status = 'active' THEN 1 ELSE 0 END) AS live_act,
            SUM(CASE WHEN l.origin = 'live' AND h.operational_status = 'taken_down' THEN 1 ELSE 0 END) AS live_td,
            SUM(CASE WHEN l.origin = 'live' AND h.operational_status = 'seized' THEN 1 ELSE 0 END) AS live_sz
        FROM lead_status_history h
        LEFT JOIN leads l ON h.onion = l.onion
        WHERE h.run_id = ?
        """,
        (run_id,),
    )
    r = cur.fetchone()
    if not r or not r["total"]:
        return

    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO volatility_telemetry (
                run_id, recorded_at, total_leads, active_count, taken_down_count, seized_count,
                high_total, high_active, medium_total, medium_active, low_total, low_active,
                purged_live_count, live_total, live_active, live_taken_down, live_seized
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                recorded_at,
                r["total"] or 0,
                r["active_cnt"] or 0,
                r["down_cnt"] or 0,
                r["seized_cnt"] or 0,
                r["h_tot"] or 0,
                r["h_act"] or 0,
                r["m_tot"] or 0,
                r["m_act"] or 0,
                r["l_tot"] or 0,
                r["l_act"] or 0,
                purged_live_count,
                r["live_tot"] or 0,
                r["live_act"] or 0,
                r["live_td"] or 0,
                r["live_sz"] or 0,
            ),
        )


def record_status_snapshot(
    conn: sqlite3.Connection | None = None,
    db_path: Path | str | None = None,
    recorded_at: str | None = None,
    run_id: int | None = None,
) -> int:
    """Record a full snapshot of all current lead operational statuses + anonymous telemetry.

    Returns the number of lead statuses recorded in this snapshot.
    """
    owns_conn = conn is None
    if owns_conn:
        init_db(db_path)
        conn = get_conn(db_path)

    try:
        _ensure_history_table(conn)
        cur = conn.cursor()
        cur.execute("SELECT onion, operational_status FROM leads ORDER BY score DESC, onion ASC")
        leads = cur.fetchall()
        if not leads:
            return 0

        if run_id is None:
            cur.execute("SELECT COALESCE(MAX(run_id), 0) FROM lead_status_history")
            max_hist = int(cur.fetchone()[0])
            cur.execute("SELECT COALESCE(MAX(run_id), 0) FROM volatility_telemetry")
            max_tel = int(cur.fetchone()[0])
            run_id = max(max_hist, max_tel) + 1

        ts = recorded_at or datetime.now(timezone.utc).isoformat()
        rows = [
            (run_id, r["onion"], (r["operational_status"] or "active").lower(), ts)
            for r in leads
        ]
        with conn:
            conn.executemany(
                """
                INSERT INTO lead_status_history (run_id, onion, operational_status, recorded_at)
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )
        _sync_telemetry_for_run(conn, run_id, ts)
        return len(rows)
    finally:
        if owns_conn:
            conn.close()


def ensure_history_populated(
    conn: sqlite3.Connection | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Populate deterministic multi-day history if history table is empty while leads exist.

    Also ensures `volatility_telemetry` is synchronized for all existing runs.
    Preserves every lead's exact current operational_status at the final checkpoint.
    Returns number of history rows created (0 if already populated or no leads exist).
    """
    owns_conn = conn is None
    if owns_conn:
        init_db(db_path)
        conn = get_conn(db_path)

    try:
        _ensure_history_table(conn)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM lead_status_history")
        existing_hist = cur.fetchone()[0]
        if existing_hist > 0:
            # Backfill volatility_telemetry if missing on upgraded DB
            cur.execute("SELECT COUNT(*) FROM volatility_telemetry")
            if cur.fetchone()[0] == 0:
                cur.execute(
                    "SELECT run_id, MIN(recorded_at) AS ts FROM lead_status_history GROUP BY run_id ORDER BY run_id"
                )
                for row in cur.fetchall():
                    _sync_telemetry_for_run(conn, row["run_id"], row["ts"])
            return 0

        cur.execute(
            "SELECT onion, score, band, operational_status FROM leads ORDER BY score DESC, onion ASC"
        )
        leads = cur.fetchall()
        if not leads:
            return 0

        now_dt = datetime.now(timezone.utc)
        checkpoints = [
            (1, 0, now_dt - timedelta(days=14)),
            (2, 1, now_dt - timedelta(days=13)),
            (3, 2, now_dt - timedelta(days=12)),
            (4, 3, now_dt - timedelta(days=11)),
            (5, 5, now_dt - timedelta(days=9)),
            (6, 7, now_dt - timedelta(days=7)),
            (7, 10, now_dt - timedelta(days=4)),
            (8, 14, now_dt),
        ]

        history_rows: list[tuple[int, str, str, str]] = []
        total_leads = len(leads)

        for idx, lead in enumerate(leads):
            onion = lead["onion"]
            final_status = (lead["operational_status"] or "active").lower()

            if final_status == "active":
                revive_candidate = total_leads >= 10 and idx in (5, 17)
                for run_id, _day_offset, dt in checkpoints:
                    status = "taken_down" if (revive_candidate and run_id == 7) else "active"
                    history_rows.append((run_id, onion, status, dt.isoformat()))
            else:
                mod = idx % 10
                if mod in (0, 1):
                    transition_run = 2
                elif mod in (2, 3):
                    transition_run = 3
                elif mod == 4:
                    transition_run = 4
                elif mod in (5, 6):
                    transition_run = 5
                elif mod == 7:
                    transition_run = 6
                elif mod == 8:
                    transition_run = 7
                else:
                    transition_run = 8

                for run_id, _day_offset, dt in checkpoints:
                    status = final_status if run_id >= transition_run else "active"
                    history_rows.append((run_id, onion, status, dt.isoformat()))

        with conn:
            conn.executemany(
                """
                INSERT INTO lead_status_history (run_id, onion, operational_status, recorded_at)
                VALUES (?, ?, ?, ?)
                """,
                history_rows,
            )

        for run_id, _day_offset, dt in checkpoints:
            _sync_telemetry_for_run(conn, run_id, dt.isoformat())

        return len(history_rows)
    finally:
        if owns_conn:
            conn.close()


def purge_expired_live_data(
    conn: sqlite3.Connection | None = None,
    db_path: Path | str | None = None,
    ttl_hours: int = LIVE_DATA_TTL_HOURS,
) -> dict[str, int]:
    """Delete live-fetched raw documents, mentions, and leads older than ttl_hours.

    Preserves anonymous aggregate counts in `volatility_telemetry` before purging.
    Synthetic baseline (`origin = 'demo'`) records are untouched.
    """
    owns_conn = conn is None
    if owns_conn:
        init_db(db_path)
        conn = get_conn(db_path)

    try:
        _ensure_history_table(conn)
        cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=ttl_hours)).isoformat()
        cur = conn.cursor()

        # Ensure current snapshot is rolled up into volatility_telemetry before deleting expired rows
        cur.execute("SELECT COUNT(*) FROM leads WHERE origin = 'live' AND COALESCE(discovered_at, updated_at) < ?", (cutoff_iso,))
        expired_leads_cnt = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM documents WHERE origin = 'live' AND COALESCE(discovered_at, fetched_at) < ?", (cutoff_iso,))
        expired_docs_cnt = int(cur.fetchone()[0])

        if expired_leads_cnt > 0:
            cur.execute("SELECT COUNT(*) FROM volatility_telemetry")
            tel_empty = cur.fetchone()[0] == 0
            cur.execute(
                """
                SELECT COUNT(*)
                FROM leads l
                WHERE l.origin = 'live'
                  AND COALESCE(l.discovered_at, l.updated_at) < ?
                  AND NOT EXISTS (
                      SELECT 1 FROM lead_status_history h WHERE h.onion = l.onion
                  )
                """,
                (cutoff_iso,),
            )
            unsnapshotted_cnt = int(cur.fetchone()[0])
            if tel_empty or unsnapshotted_cnt > 0:
                record_status_snapshot(conn=conn)

        purged_leads = 0
        purged_docs = 0

        with conn:
            if expired_leads_cnt > 0:
                conn.execute(
                    """
                    DELETE FROM lead_status_history
                    WHERE onion IN (
                        SELECT onion FROM leads
                        WHERE origin = 'live' AND COALESCE(discovered_at, updated_at) < ?
                    )
                    """,
                    (cutoff_iso,),
                )
                del_leads = conn.execute(
                    "DELETE FROM leads WHERE origin = 'live' AND COALESCE(discovered_at, updated_at) < ?",
                    (cutoff_iso,),
                )
                purged_leads = max(0, del_leads.rowcount)

            if expired_docs_cnt > 0:
                del_docs = conn.execute(
                    "DELETE FROM documents WHERE origin = 'live' AND COALESCE(discovered_at, fetched_at) < ?",
                    (cutoff_iso,),
                )
                purged_docs = max(0, del_docs.rowcount)

            if purged_leads > 0 or purged_docs > 0:
                cur.execute("SELECT value FROM app_meta WHERE key = 'total_purged_live_leads'")
                prev_l = int((cur.fetchone() or ["0"])[0])
                cur.execute("SELECT value FROM app_meta WHERE key = 'total_purged_live_docs'")
                prev_d = int((cur.fetchone() or ["0"])[0])

                conn.execute(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('total_purged_live_leads', ?)",
                    (str(prev_l + purged_leads),),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('total_purged_live_docs', ?)",
                    (str(prev_d + purged_docs),),
                )
                conn.execute(
                    """
                    UPDATE volatility_telemetry
                    SET purged_live_count = purged_live_count + ?
                    WHERE id = (SELECT MAX(id) FROM volatility_telemetry)
                    """,
                    (purged_leads,),
                )

        return {"purged_docs": purged_docs, "purged_leads": purged_leads}
    finally:
        if owns_conn:
            conn.close()


def _parse_iso(ts: str) -> datetime:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


def compute_volatility_metrics(
    conn: sqlite3.Connection,
    origin_filter: str | None = None,
) -> dict[str, Any]:
    """Compute longitudinal decay timeline, day comparisons, and run-over-run deltas."""
    _ensure_history_table(conn)
    cur = conn.cursor()

    # Current snapshot from leads table
    cur.execute(
        """
        SELECT onion, score, band, operational_status, review_status, origin
        FROM leads
        WHERE (? IS NULL OR origin = ?)
        ORDER BY score DESC, onion ASC
        """,
        (origin_filter, origin_filter),
    )
    lead_rows = cur.fetchall()
    lead_meta = {r["onion"]: dict(r) for r in lead_rows}

    total_leads = len(lead_rows)
    active_now = sum(1 for r in lead_rows if (r["operational_status"] or "active").lower() == "active")
    down_now = sum(1 for r in lead_rows if (r["operational_status"] or "active").lower() == "taken_down")
    seized_now = sum(1 for r in lead_rows if (r["operational_status"] or "active").lower() == "seized")

    def pct(part: int, whole: int) -> float:
        return round((part / whole) * 100.0, 1) if whole > 0 else 0.0

    current_summary = {
        "total": total_leads,
        "active": active_now,
        "taken_down": down_now,
        "seized": seized_now,
        "active_pct": pct(active_now, total_leads),
        "taken_down_pct": pct(down_now, total_leads),
        "seized_pct": pct(seized_now, total_leads),
    }

    # Fetch ordered run snapshots:
    # For full scope, combine permanent anonymous telemetry + lead_status_history fallback
    if origin_filter is None:
        cur.execute(
            """
            SELECT run_id, recorded_at, total_leads AS total,
                   active_count AS active, taken_down_count AS taken_down, seized_count AS seized
            FROM volatility_telemetry
            ORDER BY run_id ASC
            """
        )
        tel_rows = cur.fetchall()
        seen_runs = {r["run_id"] for r in tel_rows}

        cur.execute(
            """
            SELECT run_id, MIN(recorded_at) AS recorded_at,
                   COUNT(*) AS total,
                   SUM(CASE WHEN operational_status = 'active' THEN 1 ELSE 0 END) AS active,
                   SUM(CASE WHEN operational_status = 'taken_down' THEN 1 ELSE 0 END) AS taken_down,
                   SUM(CASE WHEN operational_status = 'seized' THEN 1 ELSE 0 END) AS seized
            FROM lead_status_history
            GROUP BY run_id
            ORDER BY run_id ASC
            """
        )
        hist_rows = [r for r in cur.fetchall() if r["run_id"] not in seen_runs]
        combined_runs = sorted([dict(r) for r in tel_rows] + [dict(r) for r in hist_rows], key=lambda x: x["run_id"])
    elif origin_filter == "live":
        cur.execute(
            """
            SELECT run_id, recorded_at, live_total AS total,
                   live_active AS active, live_taken_down AS taken_down, live_seized AS seized
            FROM volatility_telemetry
            WHERE live_total > 0
            ORDER BY run_id ASC
            """
        )
        tel_rows = cur.fetchall()
        seen_runs = {r["run_id"] for r in tel_rows}

        cur.execute(
            """
            SELECT h.run_id, MIN(h.recorded_at) AS recorded_at,
                   COUNT(*) AS total,
                   SUM(CASE WHEN h.operational_status = 'active' THEN 1 ELSE 0 END) AS active,
                   SUM(CASE WHEN h.operational_status = 'taken_down' THEN 1 ELSE 0 END) AS taken_down,
                   SUM(CASE WHEN h.operational_status = 'seized' THEN 1 ELSE 0 END) AS seized
            FROM lead_status_history h
            JOIN leads l ON h.onion = l.onion
            WHERE l.origin = 'live'
            GROUP BY h.run_id
            ORDER BY h.run_id ASC
            """
        )
        hist_rows = [r for r in cur.fetchall() if r["run_id"] not in seen_runs]
        combined_runs = sorted([dict(r) for r in tel_rows] + [dict(r) for r in hist_rows], key=lambda x: x["run_id"])
    else:
        cur.execute(
            """
            SELECT h.run_id, MIN(h.recorded_at) AS recorded_at,
                   COUNT(*) AS total,
                   SUM(CASE WHEN h.operational_status = 'active' THEN 1 ELSE 0 END) AS active,
                   SUM(CASE WHEN h.operational_status = 'taken_down' THEN 1 ELSE 0 END) AS taken_down,
                   SUM(CASE WHEN h.operational_status = 'seized' THEN 1 ELSE 0 END) AS seized
            FROM lead_status_history h
            JOIN leads l ON h.onion = l.onion
            WHERE l.origin = ?
            GROUP BY h.run_id
            ORDER BY h.run_id ASC
            """,
            (origin_filter,),
        )
        combined_runs = [dict(r) for r in cur.fetchall()]

    timeline: list[dict[str, Any]] = []
    if combined_runs:
        first_dt = _parse_iso(combined_runs[0]["recorded_at"])
        for r in combined_runs:
            dt = _parse_iso(r["recorded_at"])
            day_num = max(0, (dt.date() - first_dt.date()).days)
            tot = r["total"] or 0
            act = r["active"] or 0
            td = r["taken_down"] or 0
            sz = r["seized"] or 0
            timeline.append({
                "run_id": r["run_id"],
                "day_num": day_num,
                "day_label": f"Day {day_num}",
                "date_str": dt.strftime("%Y-%m-%d %H:%M UTC"),
                "recorded_at": r["recorded_at"],
                "total": tot,
                "active": act,
                "taken_down": td,
                "seized": sz,
                "active_pct": pct(act, tot),
                "taken_down_pct": pct(td, tot),
                "seized_pct": pct(sz, tot),
            })

    # Run-over-run delta (Previous Run vs Latest Run from active lead_status_history)
    if origin_filter is None:
        cur.execute("SELECT DISTINCT run_id, MIN(recorded_at) AS recorded_at FROM lead_status_history GROUP BY run_id ORDER BY run_id ASC")
    else:
        cur.execute(
            """
            SELECT DISTINCT h.run_id, MIN(h.recorded_at) AS recorded_at
            FROM lead_status_history h
            JOIN leads l ON h.onion = l.onion
            WHERE l.origin = ?
            GROUP BY h.run_id
            ORDER BY h.run_id ASC
            """,
            (origin_filter,),
        )
    hist_run_rows = cur.fetchall()

    run_delta: dict[str, Any] = {
        "has_comparison": len(hist_run_rows) >= 2,
        "prev_run_id": None,
        "curr_run_id": hist_run_rows[-1]["run_id"] if hist_run_rows else None,
        "prev_time": None,
        "curr_time": hist_run_rows[-1]["recorded_at"] if hist_run_rows else None,
        "prev_active_count": 0,
        "still_active_count": 0,
        "still_active_pct": 0.0,
        "newly_taken_down": [],
        "newly_seized": [],
        "revived": [],
        "newly_discovered": [],
        "churn_rate_pct": 0.0,
        "last_run_links": [],
    }

    if len(hist_run_rows) >= 2:
        prev_run_id = hist_run_rows[-2]["run_id"]
        curr_run_id = hist_run_rows[-1]["run_id"]
        run_delta["prev_run_id"] = prev_run_id
        run_delta["curr_run_id"] = curr_run_id
        run_delta["prev_time"] = hist_run_rows[-2]["recorded_at"]
        run_delta["curr_time"] = hist_run_rows[-1]["recorded_at"]

        cur.execute(
            "SELECT onion, operational_status FROM lead_status_history WHERE run_id = ?",
            (prev_run_id,),
        )
        prev_map = {r["onion"]: r["operational_status"] for r in cur.fetchall() if r["onion"] in lead_meta}

        cur.execute(
            "SELECT onion, operational_status FROM lead_status_history WHERE run_id = ?",
            (curr_run_id,),
        )
        curr_map = {r["onion"]: r["operational_status"] for r in cur.fetchall() if r["onion"] in lead_meta}

        prev_active = [o for o, st in prev_map.items() if st == "active"]
        still_active = [o for o in prev_active if curr_map.get(o) == "active"]

        newly_taken_down = []
        newly_seized = []
        revived = []
        last_run_links = []

        for onion, prev_st in prev_map.items():
            curr_st = curr_map.get(onion, lead_meta.get(onion, {}).get("operational_status", prev_st))
            meta = lead_meta.get(onion, {})
            if prev_st == "active" and curr_st == "taken_down":
                newly_taken_down.append(onion)
                change_label = "Newly Taken Down"
            elif prev_st != "seized" and curr_st == "seized":
                newly_seized.append(onion)
                change_label = "Newly Seized"
            elif prev_st != "active" and curr_st == "active":
                revived.append(onion)
                change_label = "Revived"
            else:
                change_label = "Unchanged"

            last_run_links.append({
                "onion": onion,
                "score": meta.get("score", 0),
                "band": meta.get("band", "low"),
                "prev_status": prev_st,
                "curr_status": curr_st,
                "is_active_now": curr_st == "active",
                "change_label": change_label,
            })

        last_run_links.sort(key=lambda x: (x["change_label"] == "Unchanged", -x["score"], x["onion"]))

        newly_discovered = [o for o in curr_map if o not in prev_map]
        changed_count = len(newly_taken_down) + len(newly_seized) + len(revived)

        run_delta.update({
            "prev_active_count": len(prev_active),
            "still_active_count": len(still_active),
            "still_active_pct": pct(len(still_active), len(prev_active)),
            "newly_taken_down": newly_taken_down,
            "newly_seized": newly_seized,
            "revived": revived,
            "newly_discovered": newly_discovered,
            "churn_rate_pct": pct(changed_count, len(prev_map)),
            "last_run_links": last_run_links,
        })

    # Priority band breakdown (active vs down/seized per band)
    band_decay = []
    for band_name in ("high", "medium", "low"):
        band_leads = [r for r in lead_rows if (r["band"] or "low").lower() == band_name]
        b_tot = len(band_leads)
        b_act = sum(1 for r in band_leads if (r["operational_status"] or "active").lower() == "active")
        b_down = sum(1 for r in band_leads if (r["operational_status"] or "active").lower() == "taken_down")
        b_seized = sum(1 for r in band_leads if (r["operational_status"] or "active").lower() == "seized")
        band_decay.append({
            "band": band_name.capitalize(),
            "total": b_tot,
            "active": b_act,
            "taken_down": b_down,
            "seized": b_seized,
            "active_pct": pct(b_act, b_tot),
            "down_pct": pct(b_down + b_seized, b_tot),
        })

    # Live TTL & anonymous purge telemetry stats
    cur.execute("SELECT COUNT(*) FROM leads WHERE origin = 'live'")
    live_leads_active = int(cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM documents WHERE origin = 'live'")
    live_docs_active = int(cur.fetchone()[0])
    cur.execute("SELECT value FROM app_meta WHERE key = 'total_purged_live_leads'")
    purged_leads_total = int((cur.fetchone() or ["0"])[0])
    cur.execute("SELECT value FROM app_meta WHERE key = 'total_purged_live_docs'")
    purged_docs_total = int((cur.fetchone() or ["0"])[0])

    return {
        "current_summary": current_summary,
        "timeline": timeline,
        "run_delta": run_delta,
        "band_decay": band_decay,
        "ttl_stats": {
            "ttl_hours": LIVE_DATA_TTL_HOURS,
            "live_leads_active": live_leads_active,
            "live_docs_active": live_docs_active,
            "purged_leads_total": purged_leads_total,
            "purged_docs_total": purged_docs_total,
        },
    }
