"""Automated passive clearnet operational status verification for SurfaceTrace-IN.

Determines whether discovered `.onion` infrastructure is `active`, `taken_down`,
or `seized` strictly using passive surface-web signals (never connecting to Tor
or bypassing site anti-bot gates):
1. Clearnet advisory & snippet classification (law-enforcement seizure vs takedown cues).
2. Citing source reachability check (whether clearnet reference pages remain live).
3. Optional official clearnet JSON API corroboration (Google Custom Search / SearXNG / GitHub)
   when API credentials are configured in environment variables.
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from st.collect import github, web_search
from st.db import get_conn, init_db, log_run

_SEIZURE_PATTERNS = [
    re.compile(r"\b(?:domain|site|service|hidden\s+service|server|portal)\s+(?:has\s+been\s+)?seized\b", re.I),
    re.compile(r"\bseized\s+by\b", re.I),
    re.compile(r"\b(?:fbi|europol|interpol|nia|ncsc|law\s+enforcement|judicial)\b.*\b(?:seized|seizure|confiscated|dismantled)\b", re.I),
    re.compile(r"\b(?:seizure\s+notice|server\s+confiscated|operation\s+(?:takedown|specter|cronos))\b", re.I),
]

_TAKEDOWN_PATTERNS = [
    re.compile(r"\b(?:taken\s+down|shut\s+down|shutting\s+down|torn\s+down)\b", re.I),
    re.compile(r"\b(?:permanently\s+offline|currently\s+offline|went\s+offline|is\s+offline|now\s+offline)\b", re.I),
    re.compile(r"\b(?:defunct|discontinued|unreachable|no\s+longer\s+accessible|no\s+longer\s+online|closed\s+down|exit\s+scam)\b", re.I),
    re.compile(r"\b(?:site|forum|mirror|hidden\s+service)\s+(?:is\s+)?(?:down|inactive|suspended|dead)\b", re.I),
]

_ACTIVE_CORROBORATION_PATTERNS = [
    re.compile(r"\b(?:currently\s+active|remains\s+active|still\s+online|back\s+online|live\s+mirror|new\s+mirror)\b", re.I),
]


def classify_clearnet_status(texts: list[str]) -> tuple[str | None, str]:
    """Classify operational status cues across clearnet text snippets.

    Returns (status_or_none, reason). Returns None when no explicit lifecycle
    signal (seizure, takedown, or active-mirror cue) is present.
    """
    combined = " \n ".join(t for t in texts if t)
    if not combined.strip():
        return None, "no_text"

    for pat in _SEIZURE_PATTERNS:
        m = pat.search(combined)
        if m:
            return "seized", f"seizure_cue:{m.group(0)[:48]}"

    for pat in _TAKEDOWN_PATTERNS:
        m = pat.search(combined)
        if m:
            return "taken_down", f"takedown_cue:{m.group(0)[:48]}"

    for pat in _ACTIVE_CORROBORATION_PATTERNS:
        m = pat.search(combined)
        if m:
            return "active", f"active_cue:{m.group(0)[:48]}"

    return None, "no_explicit_lifecycle_cue"


def _remote_clearnet_corroboration(onion: str) -> list[str]:
    """Query configured official clearnet JSON APIs (no Tor / no anti-bot scraping)."""
    snippets: list[str] = []
    if os.environ.get("SEARCH_API_KEY") and os.environ.get("SEARCH_ENGINE_ID"):
        try:
            for hit in web_search.search(f'"{onion}"', max_results=3):
                if hit.get("title"):
                    snippets.append(str(hit["title"]))
        except Exception:
            pass
    elif os.environ.get("SEARXNG_BASE_URL"):
        try:
            for hit in web_search.search(f'"{onion}"', max_results=3):
                if hit.get("title"):
                    snippets.append(str(hit["title"]))
        except Exception:
            pass

    if os.environ.get("GITHUB_TOKEN"):
        try:
            for hit in github.search(onion, max_results=2):
                if hit.get("title"):
                    snippets.append(str(hit["title"]))
        except Exception:
            pass

    return snippets


def verify_operational_status(
    conn: sqlite3.Connection | None = None,
    db_path: Path | str | None = None,
    origin_scope: str | None = "live",
    respect_manual_override: bool = True,
    use_remote_apis: bool = True,
) -> dict[str, Any]:
    """Passively verify operational status (`active`, `taken_down`, `seized`) for leads.

    By default (`origin_scope='live'`), evaluates newly discovered / live-fetched
    leads while leaving the synthetic `demo` baseline untouched.
    """
    started_at = datetime.now(timezone.utc).isoformat()
    owns_conn = conn is None
    if owns_conn:
        init_db(db_path)
        conn = get_conn(db_path)

    checked = 0
    updated = 0
    counts = {"active": 0, "taken_down": 0, "seized": 0}
    changes: list[dict[str, str]] = []
    error_msg: str | None = None

    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT onion, operational_status, review_status, note, origin
            FROM leads
            WHERE (? IS NULL OR origin = ?)
            ORDER BY score DESC, onion ASC
            """,
            (origin_scope, origin_scope),
        )
        lead_rows = cur.fetchall()
        now_iso = datetime.now(timezone.utc).isoformat()

        for row in lead_rows:
            checked += 1
            onion = row["onion"]
            prev_status = (row["operational_status"] or "active").lower()
            note = row["note"] or ""

            if respect_manual_override and "[manual-status]" in note:
                counts[prev_status if prev_status in counts else "active"] += 1
                continue

            # Gather citing clearnet context snippets + document metadata
            cur.execute(
                """
                SELECT om.context, d.title, d.status
                FROM onion_mentions om
                JOIN documents d ON om.doc_id = d.id
                WHERE om.onion = ?
                """,
                (onion,),
            )
            mention_rows = cur.fetchall()
            texts: list[str] = []
            done_docs = 0
            failed_docs = 0
            for mr in mention_rows:
                if mr["context"]:
                    texts.append(mr["context"])
                if mr["title"]:
                    texts.append(mr["title"])
                if mr["status"] == "done":
                    done_docs += 1
                elif mr["status"] in ("failed", "blocked"):
                    failed_docs += 1

            if use_remote_apis:
                texts.extend(_remote_clearnet_corroboration(onion))

            cued_status, reason = classify_clearnet_status(texts)

            if cued_status in ("seized", "taken_down"):
                new_status = cued_status
            elif cued_status == "active" and done_docs > 0:
                new_status = "active"
            elif mention_rows and done_docs == 0 and failed_docs > 0:
                new_status = "taken_down"
            elif prev_status == "taken_down" and done_docs > 0 and cued_status is None:
                # Re-corroborated in live done clearnet documents with no takedown cues
                new_status = "active"
            else:
                new_status = prev_status if prev_status in counts else "active"

            counts[new_status] += 1

            if new_status != prev_status:
                updated += 1
                changes.append({"onion": onion, "from": prev_status, "to": new_status, "reason": reason})
                with conn:
                    conn.execute(
                        """
                        UPDATE leads
                        SET operational_status = ?, updated_at = ?
                        WHERE onion = ?
                        """,
                        (new_status, now_iso, onion),
                    )
    except Exception as exc:
        error_msg = str(exc)
        raise
    finally:
        if owns_conn:
            conn.close()
            log_run("verify", items=updated, error=error_msg, started_at=started_at, db_path=db_path)
        else:
            try:
                now_utc = datetime.now(timezone.utc).isoformat()
                with conn:
                    conn.execute(
                        "INSERT INTO runs (stage, started_at, finished_at, items, error) VALUES ('verify', ?, ?, ?, ?)",
                        (started_at, now_utc, updated, error_msg),
                    )
            except Exception:
                pass

    return {
        "checked": checked,
        "updated": updated,
        "active": counts["active"],
        "taken_down": counts["taken_down"],
        "seized": counts["seized"],
        "changes": changes,
    }
