"""Unit tests for STIX 2.1 Threat Intel Export and Continuous Monitor daemon.

Tests OASIS STIX 2.1 bundle generation, schema compliance, CLI commands,
and continuous monitor daemon execution.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from st.cli import app
from st.db import get_conn, init_db
from st.stix import export_stix, generate_stix_bundle
from tests.helpers import make_valid_v3

runner = CliRunner()


@pytest.fixture
def mock_stix_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "test_stix.db"
    init_db(db_file)

    addr_high = make_valid_v3()
    addr_med = make_valid_v3()
    addr_low = make_valid_v3()

    conn = get_conn(db_file)
    with conn:
        conn.execute(
            """
            INSERT INTO documents (id, url, source, status)
            VALUES (1, 'https://example.com/1', 'ahmia', 'done'),
                   (2, 'https://example.com/2', 'rss', 'done')
            """
        )
        conn.execute("INSERT INTO onion_mentions (onion, doc_id, context) VALUES (?, 1, 'ctx high 1')", (addr_high,))
        conn.execute("INSERT INTO onion_mentions (onion, doc_id, context) VALUES (?, 2, 'ctx high 2')", (addr_high,))
        conn.execute("INSERT INTO onion_mentions (onion, doc_id, context) VALUES (?, 1, 'ctx med 1')", (addr_med,))

        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status, reviewer, note, updated_at)
            VALUES (?, 85, 'high', 'active', 2, 2, 'relevant', 'Analyst', 'High threat terror link', '2026-11-22T06:00:00Z'),
                   (?, 45, 'medium', 'taken_down', 1, 1, 'new', NULL, NULL, '2026-11-22T06:00:00Z'),
                   (?, 15, 'low', 'active', 1, 1, 'irrelevant', 'Analyst', 'Noise', '2026-11-22T06:00:00Z')
            """,
            (addr_high, addr_med, addr_low),
        )
    conn.close()
    return db_file


def test_generate_stix_bundle(mock_stix_db: Path):
    # 1. Masked High-Band export
    bundle = generate_stix_bundle(db_path=mock_stix_db, masked=True, min_band="high")
    assert bundle["type"] == "bundle"
    assert bundle["spec_version"] == "2.1"
    assert bundle["id"].startswith("bundle--")

    objects = bundle["objects"]
    # 1 lead * 3 objects (indicator, infrastructure, relationship) = 3 objects
    assert len(objects) == 3

    indicators = [o for o in objects if o["type"] == "indicator"]
    infras = [o for o in objects if o["type"] == "infrastructure"]
    rels = [o for o in objects if o["type"] == "relationship"]

    assert len(indicators) == 1
    assert len(infras) == 1
    assert len(rels) == 1

    ind = indicators[0]
    assert ind["spec_version"] == "2.1"
    assert ind["confidence"] == 85
    assert "band:high" in ind["labels"]
    assert "status:active" in ind["labels"]
    assert ind["pattern"].startswith("[domain-name:value = '")
    assert ind["pattern"].endswith("...']")

    inf = infras[0]
    assert inf["spec_version"] == "2.1"
    assert "operational-status:active" in inf["labels"]

    rel = rels[0]
    assert rel["relationship_type"] == "indicates"
    assert rel["source_ref"] == ind["id"]
    assert rel["target_ref"] == inf["id"]


def test_generate_stix_bundle_all_unmasked(mock_stix_db: Path):
    bundle = generate_stix_bundle(db_path=mock_stix_db, masked=False, min_band="all")
    # 3 leads * 3 objects = 9 objects
    assert len(bundle["objects"]) == 9

    indicators = [o for o in bundle["objects"] if o["type"] == "indicator"]
    assert len(indicators) == 3
    # Unmasked indicators should end with .onion']
    for ind in indicators:
        assert ind["pattern"].endswith(".onion']")


def test_export_stix_file(tmp_path: Path, mock_stix_db: Path):
    out_file = tmp_path / "threat_intel.json"
    exported_path = export_stix(output_path=out_file, db_path=mock_stix_db, masked=True, min_band="all")
    assert exported_path.exists()

    with open(exported_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["type"] == "bundle"
    assert len(data["objects"]) == 9


def test_cli_export_stix(tmp_path: Path, mock_stix_db: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_PATH", str(mock_stix_db))
    out_file = tmp_path / "cli_stix.json"

    res = runner.invoke(app, ["export-stix", "--output", str(out_file), "--band", "high"])
    assert res.exit_code == 0
    assert "Exported STIX 2.1 threat feed (HIGH band)" in res.stdout
    assert out_file.exists()


def test_cli_monitor_single_cycle(tmp_path: Path, mock_stix_db: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_PATH", str(mock_stix_db))

    # Mock collectors to return empty fast
    monkeypatch.setattr("st.collect.seed.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.web_search.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.ahmia.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.github.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.rss.search", lambda *args, **kwargs: [])

    res = runner.invoke(app, ["monitor", "--source", "seed", "--max-cycles", "1", "--interval", "0", "--limit", "5"])
    assert res.exit_code == 0
    assert "Continuous Surveillance Daemon Started" in res.stdout
    assert "Cycle #1" in res.stdout
    assert "Reached max requested cycles" in res.stdout


def test_auto_fetch_scheduler_30min_default(tmp_path: Path, mock_stix_db: Path, monkeypatch: pytest.MonkeyPatch):
    from st.scheduler import (
        AUTO_FETCH_INTERVAL_SECONDS,
        get_scheduler_status,
        run_fetch_cycle,
        start_background_scheduler,
    )

    assert AUTO_FETCH_INTERVAL_SECONDS == 1800

    monkeypatch.setenv("DATABASE_PATH", str(mock_stix_db))
    monkeypatch.setattr("st.collect.seed.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.web_search.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.ahmia.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.github.search", lambda *args, **kwargs: [])
    monkeypatch.setattr("st.collect.rss.search", lambda *args, **kwargs: [])

    res = run_fetch_cycle(source="seed", limit=5, refresh_exports=False)
    assert res["snapshots"] == 3

    status = get_scheduler_status()
    assert status["active"] is True
    assert status["syncing"] is False
    assert status["interval_seconds"] == 1800
    assert status["last_refresh_at"] is not None
    assert status["next_refresh_at"] is not None

    from st.scheduler import get_scheduler_meta

    meta = get_scheduler_meta(mock_stix_db)
    assert "scheduler_last_refresh_at" in meta
    assert meta.get("scheduler_syncing") == "0"

    monkeypatch.setenv("ST_DISABLE_BG_FETCH", "1")
    assert start_background_scheduler() is None
    paused = get_scheduler_status()
    assert paused["active"] is False
    monkeypatch.delenv("ST_DISABLE_BG_FETCH")
    monkeypatch.setenv("ST_EXTERNAL_MONITOR", "1")
    assert start_background_scheduler() is None
