"""Automatic 30-minute link fetching scheduler for SurfaceTrace-IN.

Ensures new clearnet links, documents, .onion mentions, threat scores, and
operational status snapshots are fetched and updated automatically every 30 minutes
(1800 seconds), whether launched via `run.py`, `cli.py monitor`, or `streamlit run app.py`.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from st.collect import ahmia, github, rss, seed, web_search
from st.db import get_conn, init_db, log_run, save_hits
from st.export import export_csv
from st.extract import extract_pending
from st.fetch import fetch_pending
from st.score import score_all
from st.stix import export_stix
from st.verify import verify_operational_status
from st.volatility import (
    LIVE_DATA_TTL_HOURS,
    purge_expired_live_data,
    record_status_snapshot,
)

AUTO_FETCH_INTERVAL_SECONDS = 1800  # 30 minutes

_SCHEDULER_LOCK = threading.Lock()
_SCHEDULER_THREAD: threading.Thread | None = None
_STOP_EVENT = threading.Event()
_NEXT_REFRESH_AT: datetime | None = None
_LAST_REFRESH_AT: datetime | None = None

logger = logging.getLogger("st.scheduler")


def _load_queries(queries_file: Path | str | None = None) -> list[str]:
    q_path = Path(queries_file) if queries_file else (Path(__file__).resolve().parents[2] / "config" / "queries.txt")
    queries: list[str] = []
    if q_path.exists():
        with open(q_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    queries.append(line)
    return queries or ['"terrorism in India" "dark web" forum']


def _ensure_meta_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_meta (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        """
    )


def set_scheduler_meta(
    last_refresh_at: str | None = None,
    next_refresh_at: str | None = None,
    syncing: bool | None = None,
    db_path: Path | str | None = None,
) -> None:
    """Persist scheduler timestamps and sync state in SQLite app_meta."""
    try:
        init_db(db_path)
        conn = get_conn(db_path)
        _ensure_meta_table(conn)
        updates: list[tuple[str, str]] = []
        if last_refresh_at is not None:
            updates.append(("scheduler_last_refresh_at", last_refresh_at))
        if next_refresh_at is not None:
            updates.append(("scheduler_next_refresh_at", next_refresh_at))
        if syncing is not None:
            updates.append(("scheduler_syncing", "1" if syncing else "0"))
        if updates:
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
                    updates,
                )
        conn.close()
    except Exception:
        pass


def get_scheduler_meta(db_path: Path | str | None = None) -> dict[str, str]:
    """Read persisted scheduler metadata from SQLite app_meta."""
    try:
        conn = get_conn(db_path)
        _ensure_meta_table(conn)
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM app_meta WHERE key LIKE 'scheduler_%'")
        data = {r["key"]: r["value"] for r in cur.fetchall()}
        conn.close()
        return data
    except Exception:
        return {}


def _parse_iso_dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def run_fetch_cycle(
    source: str | None = None,
    limit: int = 80,
    queries_file: Path | str | None = None,
    refresh_exports: bool = True,
) -> dict[str, Any]:
    """Execute one complete collect -> fetch -> extract -> score -> snapshot cycle."""
    init_db()
    set_scheduler_meta(syncing=True)
    started_at = datetime.now(timezone.utc).isoformat()
    queries = _load_queries(queries_file)

    collector_map = {
        "seed": seed.search,
        "web_search": web_search.search,
        "ahmia": ahmia.search,
        "github": github.search,
        "rss": rss.search,
    }
    if source and source in collector_map:
        active_collectors = {source: collector_map[source]}
    else:
        active_collectors = collector_map

    collected = 0
    collect_err = None
    try:
        if "seed" in active_collectors:
            collected += save_hits(active_collectors["seed"]("", max_results=50))
        for src_name, search_fn in active_collectors.items():
            if src_name == "seed":
                continue
            has_creds = (
                (src_name == "github" and bool(os.environ.get("GITHUB_TOKEN")))
                or (
                    src_name == "web_search"
                    and (
                        (bool(os.environ.get("SEARCH_API_KEY")) and bool(os.environ.get("SEARCH_ENGINE_ID")))
                        or bool(os.environ.get("SEARXNG_BASE_URL"))
                    )
                )
            )
            run_queries = queries if has_creds else queries[:10]
            for query in run_queries:
                try:
                    collected += save_hits(search_fn(query, max_results=10))
                except Exception:
                    continue
    except Exception as e:
        collect_err = str(e)
    finally:
        log_run("collect", items=collected, error=collect_err, started_at=started_at)

    fetched = fetch_pending(limit=limit)
    extracted = extract_pending()
    scored = score_all()
    verified = verify_operational_status(origin_scope="live")
    snapshots = record_status_snapshot()
    purged = purge_expired_live_data(ttl_hours=LIVE_DATA_TTL_HOURS)

    if refresh_exports:
        try:
            out_dir = Path("output")
            out_dir.mkdir(exist_ok=True)
            export_csv(str(out_dir / "leads.csv"), masked=True)
            export_stix(output_path=out_dir / "threat_intel_stix.json", masked=True, min_band="all")
        except Exception:
            pass

    global _LAST_REFRESH_AT
    _LAST_REFRESH_AT = datetime.now(timezone.utc)
    set_scheduler_meta(last_refresh_at=_LAST_REFRESH_AT.isoformat(), syncing=False)

    return {
        "collected": collected,
        "fetched": fetched,
        "extracted": extracted,
        "scored": scored,
        "verified": verified["updated"],
        "snapshots": snapshots,
        "purged_docs": purged["purged_docs"],
        "purged_leads": purged["purged_leads"],
        "finished_at": _LAST_REFRESH_AT.isoformat(),
    }


def _last_collect_dt() -> datetime | None:
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT COALESCE(MAX(finished_at), MAX(started_at)) FROM runs WHERE stage = 'collect'")
        row = cur.fetchone()
        conn.close()
        if not row or not row[0]:
            return None
        ts = row[0].replace("Z", "+00:00")
        last_dt = datetime.fromisoformat(ts)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        return last_dt
    except Exception:
        return None


def _seconds_since_last_collect() -> float | None:
    last_dt = _last_collect_dt()
    if last_dt is None:
        return None
    return max(0.0, (datetime.now(timezone.utc) - last_dt).total_seconds())


def get_scheduler_status(interval: int = AUTO_FETCH_INTERVAL_SECONDS) -> dict[str, Any]:
    """Return auto-fetch status, last refresh timestamp, and next scheduled refresh time."""
    now = datetime.now(timezone.utc)
    disabled = os.environ.get("ST_DISABLE_BG_FETCH") == "1"
    meta = get_scheduler_meta()

    meta_last = _parse_iso_dt(meta.get("scheduler_last_refresh_at"))
    collect_last = _last_collect_dt()
    candidates = [dt for dt in (_LAST_REFRESH_AT, meta_last, collect_last) if dt is not None]
    last_dt = max(candidates) if candidates else None

    if disabled:
        return {
            "active": False,
            "syncing": False,
            "interval_seconds": interval,
            "last_refresh_at": last_dt.isoformat() if last_dt else None,
            "next_refresh_at": None,
        }

    syncing = meta.get("scheduler_syncing") == "1"
    meta_next = _parse_iso_dt(meta.get("scheduler_next_refresh_at"))
    next_dt = _NEXT_REFRESH_AT if (_NEXT_REFRESH_AT and _NEXT_REFRESH_AT > now) else None
    if next_dt is None and meta_next and meta_next > now:
        next_dt = meta_next
    if next_dt is None and last_dt is not None:
        candidate = last_dt + timedelta(seconds=interval)
        if candidate > now:
            next_dt = candidate

    return {
        "active": True,
        "syncing": syncing,
        "interval_seconds": interval,
        "last_refresh_at": last_dt.isoformat() if last_dt else None,
        "next_refresh_at": next_dt.isoformat() if next_dt else None,
    }


def _scheduler_loop(interval: int, limit: int) -> None:
    global _NEXT_REFRESH_AT

    while not _STOP_EVENT.is_set():
        elapsed = _seconds_since_last_collect()
        if elapsed is not None and elapsed < interval:
            wait_sec = max(1.0, interval - elapsed)
            _NEXT_REFRESH_AT = datetime.now(timezone.utc) + timedelta(seconds=wait_sec)
            set_scheduler_meta(next_refresh_at=_NEXT_REFRESH_AT.isoformat(), syncing=False)
            if _STOP_EVENT.wait(timeout=wait_sec):
                break
        else:
            # Brief startup buffer (3s) before executing overdue cycle
            set_scheduler_meta(syncing=True)
            if _STOP_EVENT.wait(timeout=3):
                break

        try:
            run_fetch_cycle(limit=limit, refresh_exports=True)
        except Exception as exc:
            logger.warning("Auto-fetch cycle encountered an error: %s", exc)
            set_scheduler_meta(syncing=False)

        _NEXT_REFRESH_AT = datetime.now(timezone.utc) + timedelta(seconds=interval)
        set_scheduler_meta(next_refresh_at=_NEXT_REFRESH_AT.isoformat(), syncing=False)
        if _STOP_EVENT.wait(timeout=interval):
            break


def start_background_scheduler(
    interval: int = AUTO_FETCH_INTERVAL_SECONDS,
    limit: int = 80,
) -> threading.Thread | None:
    """Start a singleton daemon thread to automatically fetch new links every 30 mins.

    Skipped automatically if an external monitor (`ST_EXTERNAL_MONITOR=1`) is already
    running or if explicitly disabled (`ST_DISABLE_BG_FETCH=1`).
    """
    global _SCHEDULER_THREAD

    if os.environ.get("ST_DISABLE_BG_FETCH") == "1" or os.environ.get("ST_EXTERNAL_MONITOR") == "1":
        return None

    with _SCHEDULER_LOCK:
        if _SCHEDULER_THREAD is not None and _SCHEDULER_THREAD.is_alive():
            return _SCHEDULER_THREAD

        _STOP_EVENT.clear()
        thread = threading.Thread(
            target=_scheduler_loop,
            args=(interval, limit),
            name="SurfaceTraceAutoFetch30m",
            daemon=True,
        )
        thread.start()
        _SCHEDULER_THREAD = thread
        return thread
