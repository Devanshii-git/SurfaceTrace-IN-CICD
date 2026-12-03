"""Unit tests for infrastructure volatility, longitudinal decay, and run-over-run tracking."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from st.db import get_conn, init_db
from st.demo_seed import generate_demo_database
from st.score import score_all
from st.stix import generate_stix_bundle
from st.volatility import (
    LIVE_DATA_TTL_HOURS,
    compute_volatility_metrics,
    ensure_history_populated,
    purge_expired_live_data,
    record_status_snapshot,
)
from tests.helpers import make_valid_v3


def _seed_sample_leads(db_file: Path, statuses: list[tuple[str, int, str]]) -> list[str]:
    init_db(db_file)
    conn = get_conn(db_file)
    onions: list[str] = []
    with conn:
        for idx, (band, score, op_status) in enumerate(statuses):
            onion = make_valid_v3()
            onions.append(onion)
            conn.execute(
                """
                INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status)
                VALUES (?, ?, ?, ?, 2, 2, 'relevant')
                """,
                (onion, score, band, op_status),
            )
    conn.close()
    return onions


def test_lead_status_history_table_created(tmp_path: Path):
    db_file = tmp_path / "vol_init.db"
    init_db(db_file)
    conn = get_conn(db_file)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {r[0] for r in cur.fetchall()}
    conn.close()
    assert "lead_status_history" in tables


def test_record_status_snapshot_increments_run_id(tmp_path: Path):
    db_file = tmp_path / "vol_snap.db"
    _seed_sample_leads(db_file, [("high", 80, "active"), ("medium", 45, "taken_down")])

    count1 = record_status_snapshot(db_path=db_file, recorded_at="2026-11-20T10:00:00+00:00")
    count2 = record_status_snapshot(db_path=db_file, recorded_at="2026-11-20T10:30:00+00:00")
    assert count1 == 2
    assert count2 == 2

    conn = get_conn(db_file)
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT run_id FROM lead_status_history ORDER BY run_id")
    run_ids = [r[0] for r in cur.fetchall()]
    conn.close()
    assert run_ids == [1, 2]


def test_ensure_history_populated_preserves_final_status(tmp_path: Path):
    db_file = tmp_path / "vol_backfill.db"
    sample = [("high", 85, "active") for _ in range(10)] + [
        ("high", 70, "taken_down"),
        ("medium", 50, "taken_down"),
        ("low", 20, "seized"),
    ]
    onions = _seed_sample_leads(db_file, sample)

    conn = get_conn(db_file)
    inserted = ensure_history_populated(conn=conn)
    assert inserted == len(onions) * 8

    # Calling again is idempotent
    assert ensure_history_populated(conn=conn) == 0

    cur = conn.cursor()
    cur.execute(
        """
        SELECT h.onion, h.operational_status, l.operational_status AS current_status
        FROM lead_status_history h
        JOIN leads l ON h.onion = l.onion
        WHERE h.run_id = (SELECT MAX(run_id) FROM lead_status_history)
        """
    )
    rows = cur.fetchall()
    conn.close()

    assert len(rows) == len(onions)
    for r in rows:
        assert r["operational_status"] == r["current_status"]


def test_compute_volatility_metrics_run_delta(tmp_path: Path):
    db_file = tmp_path / "vol_delta.db"
    onions = _seed_sample_leads(
        db_file,
        [
            ("high", 90, "active"),     # stays active
            ("high", 80, "active"),     # newly taken down in run 2
            ("medium", 50, "active"),   # newly seized in run 2
            ("low", 20, "taken_down"),  # revived in run 2
        ],
    )

    # Run 1 snapshot
    record_status_snapshot(db_path=db_file, recorded_at="2026-11-28T09:00:00+00:00", run_id=1)

    # Update statuses in leads for Run 2
    conn = get_conn(db_file)
    with conn:
        conn.execute("UPDATE leads SET operational_status = 'taken_down' WHERE onion = ?", (onions[1],))
        conn.execute("UPDATE leads SET operational_status = 'seized' WHERE onion = ?", (onions[2],))
        conn.execute("UPDATE leads SET operational_status = 'active' WHERE onion = ?", (onions[3],))

    record_status_snapshot(conn=conn, recorded_at="2026-11-28T09:30:00+00:00", run_id=2)
    metrics = compute_volatility_metrics(conn)
    conn.close()

    delta = metrics["run_delta"]
    assert delta["has_comparison"] is True
    assert delta["prev_run_id"] == 1
    assert delta["curr_run_id"] == 2
    assert delta["prev_active_count"] == 3
    assert delta["still_active_count"] == 1
    assert delta["still_active_pct"] == 33.3
    assert delta["newly_taken_down"] == [onions[1]]
    assert delta["newly_seized"] == [onions[2]]
    assert delta["revived"] == [onions[3]]

    summary = metrics["current_summary"]
    assert summary["total"] == 4
    assert summary["active"] == 2
    assert summary["taken_down"] == 1
    assert summary["seized"] == 1
    assert summary["active_pct"] == 50.0


def test_compute_volatility_metrics_timeline_and_bands(tmp_path: Path):
    db_file = tmp_path / "vol_timeline.db"
    sample = [
        ("high", 90, "active"),
        ("high", 80, "taken_down"),
        ("medium", 50, "active"),
        ("low", 15, "seized"),
    ]
    _seed_sample_leads(db_file, sample)

    conn = get_conn(db_file)
    ensure_history_populated(conn=conn)
    metrics = compute_volatility_metrics(conn)
    conn.close()

    timeline = metrics["timeline"]
    assert len(timeline) == 8
    assert timeline[0]["day_label"] == "Day 0"
    assert timeline[0]["active_pct"] == 100.0
    assert timeline[4]["day_label"] == "Day 5"

    band_map = {b["band"]: b for b in metrics["band_decay"]}
    assert band_map["High"]["total"] == 2
    assert band_map["High"]["active"] == 1
    assert band_map["High"]["active_pct"] == 50.0
    assert band_map["Low"]["seized"] == 1


def test_origin_classification_and_score_all(tmp_path: Path):
    db_file = tmp_path / "origin_score.db"
    init_db(db_file)
    conn = get_conn(db_file)
    demo_onion = make_valid_v3()
    live_onion = make_valid_v3()
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with conn:
        conn.execute(
            """
            INSERT INTO documents (url, title, source, status, text, origin, discovered_at)
            VALUES (?, 'Demo Report', 'seed', 'extracted', 'terror attack explosives india', 'demo', ?)
            """,
            ("https://example.org/demo-doc", now_iso),
        )
        demo_doc_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            """
            INSERT INTO documents (url, title, source, status, text, origin, discovered_at)
            VALUES (?, 'Live Feed', 'ahmia', 'extracted', 'ied cell recruitment kashmir', 'live', ?)
            """,
            ("https://example.org/live-doc", now_iso),
        )
        live_doc_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'india terror threat')",
            (demo_doc_id, demo_onion),
        )
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'ied explosives alert')",
            (live_doc_id, live_onion),
        )
    conn.close()

    score_all(db_path=db_file)

    conn = get_conn(db_file)
    rows = {r["onion"]: dict(r) for r in conn.execute("SELECT onion, origin FROM leads").fetchall()}
    conn.close()
    assert rows[demo_onion]["origin"] == "demo"
    assert rows[live_onion]["origin"] == "live"


def test_purge_expired_live_data_preserves_demo_and_telemetry(tmp_path: Path):
    db_file = tmp_path / "ttl_purge.db"
    init_db(db_file)
    conn = get_conn(db_file)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    expired_ts = (now - timedelta(hours=LIVE_DATA_TTL_HOURS + 2)).isoformat()
    fresh_ts = (now - timedelta(minutes=20)).isoformat()

    demo_onion = make_valid_v3()
    expired_live_onion = make_valid_v3()
    fresh_live_onion = make_valid_v3()

    with conn:
        # Demo lead + doc (even if old timestamp, must NEVER be purged)
        conn.execute(
            """
            INSERT INTO documents (url, title, source, status, text, origin, discovered_at)
            VALUES ('https://example.org/demo-keep', 'Demo Doc', 'seed', 'extracted', 'demo text', 'demo', ?)
            """,
            (expired_ts,),
        )
        d_demo = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'demo ctx')",
            (d_demo, demo_onion),
        )
        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at)
            VALUES (?, 80, 'high', 'active', 1, 1, 'relevant', 'demo', ?)
            """,
            (demo_onion, expired_ts),
        )

        # Expired live lead + doc (>24h old -> must be purged)
        conn.execute(
            """
            INSERT INTO documents (url, title, source, status, text, origin, discovered_at)
            VALUES ('https://example.org/live-old', 'Old Live Doc', 'ahmia', 'extracted', 'old live', 'live', ?)
            """,
            (expired_ts,),
        )
        d_old = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'old live ctx')",
            (d_old, expired_live_onion),
        )
        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at)
            VALUES (?, 75, 'high', 'taken_down', 1, 1, 'new', 'live', ?)
            """,
            (expired_live_onion, expired_ts),
        )

        # Fresh live lead + doc (within 24h -> must remain)
        conn.execute(
            """
            INSERT INTO documents (url, title, source, status, text, origin, discovered_at)
            VALUES ('https://example.org/live-new', 'Fresh Live Doc', 'ahmia', 'extracted', 'fresh live', 'live', ?)
            """,
            (fresh_ts,),
        )
        d_new = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'fresh live ctx')",
            (d_new, fresh_live_onion),
        )
        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at)
            VALUES (?, 85, 'high', 'active', 1, 1, 'new', 'live', ?)
            """,
            (fresh_live_onion, fresh_ts),
        )

    # Record snapshot BEFORE purge so historical telemetry captures both live leads
    record_status_snapshot(conn=conn, recorded_at=fresh_ts, run_id=10)
    res = purge_expired_live_data(conn=conn, ttl_hours=LIVE_DATA_TTL_HOURS)

    assert res["purged_docs"] == 1
    assert res["purged_leads"] == 1

    remaining = {r["onion"]: r["origin"] for r in conn.execute("SELECT onion, origin FROM leads").fetchall()}
    assert demo_onion in remaining
    assert fresh_live_onion in remaining
    assert expired_live_onion not in remaining

    # Finding 1: expired live .onion address must be completely gone from lead_status_history too
    expired_hist_cnt = conn.execute(
        "SELECT COUNT(*) FROM lead_status_history WHERE onion = ?",
        (expired_live_onion,),
    ).fetchone()[0]
    assert expired_hist_cnt == 0

    # Anonymous telemetry retains pre-purge stats even though raw expired live lead is gone
    metrics_all = compute_volatility_metrics(conn, origin_filter=None)
    assert metrics_all["timeline"][-1]["total"] >= 2
    metrics_live = compute_volatility_metrics(conn, origin_filter="live")
    assert metrics_live["current_summary"]["total"] == 1
    # Finding 5: Live-scoped timeline retains both live leads from run 10 via volatility_telemetry
    assert metrics_live["timeline"][-1]["total"] == 2
    assert metrics_live["ttl_stats"]["live_leads_active"] == 1
    assert metrics_live["ttl_stats"]["purged_leads_total"] == 1
    assert metrics_live["ttl_stats"]["purged_docs_total"] == 1
    conn.close()


def test_purge_snapshots_unsnapshotted_live_lead_even_with_existing_telemetry(tmp_path: Path):
    db_file = tmp_path / "purge_unsnapshotted.db"
    onions = _seed_sample_leads(db_file, [("high", 85, "active")])

    # Populate initial telemetry with baseline lead (so volatility_telemetry is NOT empty)
    record_status_snapshot(db_path=db_file, recorded_at="2026-12-01T00:00:00+00:00", run_id=1)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    expired_ts = (now - timedelta(hours=LIVE_DATA_TTL_HOURS + 4)).isoformat()
    unsnapshotted_live_onion = make_valid_v3()

    conn = get_conn(db_file)
    with conn:
        conn.execute("UPDATE leads SET origin = 'demo' WHERE onion = ?", (onions[0],))
        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at)
            VALUES (?, 90, 'high', 'seized', 1, 1, 'new', 'live', ?)
            """,
            (unsnapshotted_live_onion, expired_ts),
        )

    # Call purge WITHOUT calling record_status_snapshot() first
    res = purge_expired_live_data(conn=conn, ttl_hours=LIVE_DATA_TTL_HOURS)
    assert res["purged_leads"] == 1
    assert conn.execute("SELECT COUNT(*) FROM leads WHERE onion = ?", (unsnapshotted_live_onion,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM lead_status_history WHERE onion = ?", (unsnapshotted_live_onion,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM leads WHERE onion = ?", (onions[0],)).fetchone()[0] == 1

    metrics_live = compute_volatility_metrics(conn, origin_filter="live")
    assert metrics_live["current_summary"]["total"] == 0
    assert len(metrics_live["timeline"]) >= 1
    assert metrics_live["timeline"][-1]["total"] == 1
    assert metrics_live["timeline"][-1]["seized"] == 1
    conn.close()


def test_stix_origin_filter_and_demo_seed_idempotent(tmp_path: Path):
    db_file = tmp_path / "seed_filter.db"
    result_path = generate_demo_database(db_file)
    assert result_path == db_file

    # Running a second time with same path must not crash with SameFileError
    result_path_2 = generate_demo_database(db_file)
    assert result_path_2 == db_file

    conn = get_conn(db_file)
    live_onion = make_valid_v3()
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with conn:
        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at)
            VALUES (?, 95, 'high', 'active', 3, 2, 'relevant', 'live', ?)
            """,
            (live_onion, now_iso),
        )
    conn.close()

    live_bundle = generate_stix_bundle(db_path=db_file, masked=False, min_band="high", origin="live")
    indicators = [o for o in live_bundle["objects"] if o["type"] == "indicator"]
    assert len(indicators) == 1
    assert live_onion in indicators[0]["pattern"]
