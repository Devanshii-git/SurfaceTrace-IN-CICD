"""Unit tests for automated passive clearnet operational status verification."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from st.db import get_conn, init_db
from st.verify import classify_clearnet_status, verify_operational_status
from tests.helpers import make_valid_v3


def test_classify_clearnet_status_seizure_takedown_and_active():
    st_seized, reason_s = classify_clearnet_status(["Hidden service domain has been seized by FBI and Europol."])
    assert st_seized == "seized"
    assert reason_s.startswith("seizure_cue:")

    st_down, reason_d = classify_clearnet_status(["Reports confirm the darknet forum was taken down and is permanently offline."])
    assert st_down == "taken_down"
    assert reason_d.startswith("takedown_cue:")

    st_active, reason_a = classify_clearnet_status(["Security tracker states the forum remains active with a live mirror."])
    assert st_active == "active"
    assert reason_a.startswith("active_cue:")

    st_none, _ = classify_clearnet_status(["General geopolitical analysis without downtime statements."])
    assert st_none is None


def test_verify_operational_status_updates_live_and_preserves_demo(tmp_path: Path):
    db_file = tmp_path / "verify_live.db"
    init_db(db_file)
    conn = get_conn(db_file)
    now_iso = datetime.now(timezone.utc).isoformat()

    demo_onion = make_valid_v3()
    seized_live_onion = make_valid_v3()
    failed_live_onion = make_valid_v3()
    active_live_onion = make_valid_v3()

    with conn:
        # Demo lead whose context happens to mention offline/seized wording, must remain untouched under origin_scope='live'
        conn.execute(
            "INSERT INTO documents (url, title, source, status, text, origin, discovered_at) VALUES (?, 'Demo Doc', 'seed', 'done', 'offline', 'demo', ?)",
            ("https://example.org/demo", now_iso),
        )
        d_demo = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'domain seized notice')", (d_demo, demo_onion))
        conn.execute(
            "INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at) VALUES (?, 80, 'high', 'active', 1, 1, 'relevant', 'demo', ?)",
            (demo_onion, now_iso),
        )

        # Seized live lead
        conn.execute(
            "INSERT INTO documents (url, title, source, status, text, origin, discovered_at) VALUES (?, 'NIA Advisory', 'rss', 'done', 'advisory', 'live', ?)",
            ("https://example.org/seized", now_iso),
        )
        d_sz = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'NIA announced portal was seized by authorities during crackdown')",
            (d_sz, seized_live_onion),
        )
        conn.execute(
            "INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at) VALUES (?, 85, 'high', 'active', 1, 1, 'new', 'live', ?)",
            (seized_live_onion, now_iso),
        )

        # Failed source -> taken_down live lead
        conn.execute(
            "INSERT INTO documents (url, title, source, status, text, origin, discovered_at) VALUES (?, 'Dead Mirror Ref', 'seed', 'failed', '', 'live', ?)",
            ("https://example.org/dead", now_iso),
        )
        d_td = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'referenced forum link')",
            (d_td, failed_live_onion),
        )
        conn.execute(
            "INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at) VALUES (?, 60, 'high', 'active', 1, 1, 'new', 'live', ?)",
            (failed_live_onion, now_iso),
        )

        # Clean done clearnet document -> stays active
        conn.execute(
            "INSERT INTO documents (url, title, source, status, text, origin, discovered_at) VALUES (?, 'Active Intel', 'github', 'done', 'live intel', 'live', ?)",
            ("https://example.org/live", now_iso),
        )
        d_act = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'clearnet repo confirms service currently active')",
            (d_act, active_live_onion),
        )
        conn.execute(
            "INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, origin, discovered_at) VALUES (?, 70, 'high', 'taken_down', 1, 1, 'new', 'live', ?)",
            (active_live_onion, now_iso),
        )
    conn.close()

    res = verify_operational_status(db_path=db_file, origin_scope="live", use_remote_apis=False)
    assert res["checked"] == 3
    assert res["updated"] == 3
    assert res["seized"] == 1
    assert res["taken_down"] == 1
    assert res["active"] == 1

    conn = get_conn(db_file)
    statuses = {r["onion"]: r["operational_status"] for r in conn.execute("SELECT onion, operational_status FROM leads").fetchall()}
    runs = conn.execute("SELECT stage, items FROM runs WHERE stage = 'verify'").fetchall()
    conn.close()

    assert statuses[demo_onion] == "active"
    assert statuses[seized_live_onion] == "seized"
    assert statuses[failed_live_onion] == "taken_down"
    assert statuses[active_live_onion] == "active"  # revived automatically!
    assert len(runs) == 1
    assert runs[0]["items"] == 3


def test_verify_respects_manual_override(tmp_path: Path):
    db_file = tmp_path / "verify_override.db"
    init_db(db_file)
    conn = get_conn(db_file)
    now_iso = datetime.now(timezone.utc).isoformat()
    onion = make_valid_v3()

    with conn:
        conn.execute(
            "INSERT INTO documents (url, title, source, status, text, origin, discovered_at) VALUES (?, 'Report', 'rss', 'done', 'takedown', 'live', ?)",
            ("https://example.org/override", now_iso),
        )
        d_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("INSERT INTO onion_mentions (doc_id, onion, context) VALUES (?, ?, 'forum was shut down permanently')", (d_id, onion))
        conn.execute(
            "INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, note, origin, discovered_at) VALUES (?, 75, 'high', 'active', 1, 1, 'relevant', 'Verified manually [manual-status]', 'live', ?)",
            (onion, now_iso),
        )
    conn.close()

    res = verify_operational_status(db_path=db_file, origin_scope="live", respect_manual_override=True, use_remote_apis=False)
    assert res["checked"] == 1
    assert res["updated"] == 0
    assert res["active"] == 1
