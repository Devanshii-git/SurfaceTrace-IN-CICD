"""Unit tests for infrastructure volatility, longitudinal decay, and run-over-run tracking."""
from __future__ import annotations

from pathlib import Path

from st.db import get_conn, init_db
from st.volatility import (
    compute_volatility_metrics,
    ensure_history_populated,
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
