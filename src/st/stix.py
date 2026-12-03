"""STIX 2.1 Threat Intelligence Export module for SurfaceTrace-IN.

Generates official OASIS STIX 2.1 JSON bundles representing discovered
Tor v3 hidden service infrastructure, threat indicators, and observed relationships.
Enables plug-and-play integration with enterprise SIEM and CTI platforms
(e.g., OpenCTI, MISP, Splunk, Microsoft Sentinel).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from st.db import get_conn
from st.export import mask_onion

# Standard OASIS STIX 2.1 UUID Namespace (URL-based deterministic UUIDv5)
STIX_NAMESPACE = uuid.UUID("00abedb4-aa42-466c-9c01-fed23315a9b7")


def _deterministic_id(stix_type: str, identifier: str) -> str:
    """Generate deterministic STIX 2.1 ID for stable re-export."""
    val_uuid = uuid.uuid5(STIX_NAMESPACE, f"{stix_type}:{identifier}")
    return f"{stix_type}--{val_uuid}"


def generate_stix_bundle(
    db_path: Path | str | None = None,
    masked: bool = True,
    min_band: str = "high",
    origin: str | None = None,
) -> dict[str, Any]:
    """Generate a STIX 2.1 Bundle containing indicators, infrastructure, and relationships.

    Args:
        db_path: Path to SQLite database (defaults to DATABASE_PATH or default st.db).
        masked: Whether to mask .onion domains (first 8 chars + ...).
        min_band: Minimum band to export ('all', 'high', 'medium', 'low').
        origin: Optional origin filter ('demo' or 'live').

    Returns:
        A valid STIX 2.1 Bundle dictionary.
    """
    conn = get_conn(db_path)
    cur = conn.cursor()

    query = """
        SELECT onion, score, band, operational_status, doc_count, source_count,
               review_status, reviewer, note, updated_at
        FROM leads
        WHERE (? IS NULL OR origin = ?)
    """
    params: list[Any] = [origin, origin]

    band_order = {"high": ["high"], "medium": ["high", "medium"], "low": ["high", "medium", "low"], "all": None}
    allowed_bands = band_order.get(min_band.lower(), ["high"])

    if allowed_bands is not None:
        placeholders = ",".join("?" for _ in allowed_bands)
        query += f" AND band IN ({placeholders})"
        params.extend(allowed_bands)

    query += " ORDER BY score DESC"
    cur.execute(query, params)
    leads = cur.fetchall()

    now_iso = datetime.now(timezone.utc).isoformat()
    bundle_id = f"bundle--{uuid.uuid4()}"
    objects: list[dict[str, Any]] = []

    for row in leads:
        onion = row["onion"]
        score = row["score"]
        band = row["band"]
        op_status = row["operational_status"] or "active"
        doc_count = row["doc_count"]
        source_count = row["source_count"]
        review_status = row["review_status"]
        note = row["note"] or "Discovered via clearnet OSINT footprint."
        updated_at = row["updated_at"] or now_iso

        display_onion = mask_onion(onion) if masked else onion

        # 1. Indicator SDO
        indicator_id = _deterministic_id("indicator", onion)
        pattern_domain = display_onion if masked else onion
        indicator_obj = {
            "type": "indicator",
            "spec_version": "2.1",
            "id": indicator_id,
            "created": updated_at,
            "modified": updated_at,
            "name": f"Tor v3 Hidden Service Footprint: {display_onion}",
            "description": (
                f"Clearnet footprint of Tor v3 hidden service associated with terrorism context. "
                f"Threat Score: {score}/100 ({band.upper()} band). Review Status: {review_status}. Note: {note}"
            ),
            "indicator_types": ["malicious-activity", "anonymization"],
            "pattern": f"[domain-name:value = '{pattern_domain}']",
            "pattern_type": "stix",
            "pattern_version": "2.1",
            "valid_from": updated_at,
            "confidence": min(100, max(0, int(score))),
            "labels": [
                "terrorism-threat",
                "dark-web-footprint",
                f"band:{band}",
                f"status:{op_status}",
                f"review:{review_status}",
            ],
            "custom_properties": {
                "x_surfacetrace_score": score,
                "x_surfacetrace_band": band,
                "x_surfacetrace_operational_status": op_status,
                "x_surfacetrace_doc_count": doc_count,
                "x_surfacetrace_source_count": source_count,
            },
        }
        objects.append(indicator_obj)

        # 2. Infrastructure SDO
        infra_id = _deterministic_id("infrastructure", onion)
        infra_obj = {
            "type": "infrastructure",
            "spec_version": "2.1",
            "id": infra_id,
            "created": updated_at,
            "modified": updated_at,
            "name": f"Hidden Service: {display_onion}",
            "description": (
                f"Tor v3 hidden service infrastructure. Passive clearnet verification status: {op_status}. "
                f"Corroborated across {source_count} independent sources and {doc_count} clearnet documents."
            ),
            "infrastructure_types": ["anonymization", "command-and-control"],
            "labels": [
                "tor-v3",
                f"operational-status:{op_status}",
            ],
        }
        objects.append(infra_obj)

        # 3. Relationship SRO (Indicator -> Infrastructure)
        rel_id = _deterministic_id("relationship", f"{indicator_id}->{infra_id}")
        rel_obj = {
            "type": "relationship",
            "spec_version": "2.1",
            "id": rel_id,
            "created": updated_at,
            "modified": updated_at,
            "relationship_type": "indicates",
            "source_ref": indicator_id,
            "target_ref": infra_id,
            "description": "Indicator identifies surface-web presence of this hidden service.",
        }
        objects.append(rel_obj)

    conn.close()

    return {
        "type": "bundle",
        "id": bundle_id,
        "spec_version": "2.1",
        "objects": objects,
    }


def export_stix(
    output_path: str | Path,
    db_path: Path | str | None = None,
    masked: bool = True,
    min_band: str = "high",
) -> Path:
    """Generate and write a STIX 2.1 JSON bundle to disk."""
    bundle = generate_stix_bundle(db_path=db_path, masked=masked, min_band=min_band)
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=2, ensure_ascii=False)
    return out_file
