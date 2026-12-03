"""CLI module for SurfaceTrace-IN.

Owned by Shreyash.
Provides the Typer CLI commands: collect, fetch, extract, score, run-all, export, evaluate.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import typer

from st.db import get_conn, init_db, log_run, save_hits
from st.evaluate import evaluate as run_eval
from st.export import export_csv, mask_onion
from st.extract import extract_pending
from st.fetch import fetch_pending
from st.score import score_all

app = typer.Typer(
    name="st",
    help="SurfaceTrace-IN: Surface-web discovery pipeline for .onion footprints.",
    add_completion=False,
)

DEFAULT_QUERIES_PATH = Path(__file__).resolve().parents[2] / "config" / "queries.txt"


def load_queries(path: Path | str | None = None) -> list[str]:
    """Load query strings from queries.txt."""
    q_path = Path(path) if path else DEFAULT_QUERIES_PATH
    queries = []
    if q_path.exists():
        with open(q_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    queries.append(line)
    return queries or ['"terrorism in India" "dark web" forum']


@app.command()
def collect(
    source: Optional[str] = typer.Option(
        None, "--source", "-s", help="Specific collector to run: seed, web_search, ahmia, github, rss"
    ),
    queries_file: Optional[Path] = typer.Option(None, "--queries", help="Custom queries.txt file"),
) -> None:
    """Run search queries on surface-web collectors and save result URLs."""
    init_db()
    started_at = datetime.now(timezone.utc).isoformat()
    queries = load_queries(queries_file)

    from st.collect import ahmia, github, rss, seed, web_search

    collector_map = {
        "seed": seed.search,
        "web_search": web_search.search,
        "ahmia": ahmia.search,
        "github": github.search,
        "rss": rss.search,
    }

    if source:
        if source not in collector_map:
            typer.echo(f"Error: Unknown source '{source}'. Available: {list(collector_map.keys())}")
            raise typer.Exit(code=1)
        active_collectors = {source: collector_map[source]}
    else:
        active_collectors = collector_map

    total_inserted = 0
    error_msg = None

    try:
        # Run seed collector once (it ignores query)
        if "seed" in active_collectors:
            seed_hits = active_collectors["seed"]("", max_results=50)
            total_inserted += save_hits(seed_hits)

        # Run query-based collectors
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
                    hits = search_fn(query, max_results=10)
                    total_inserted += save_hits(hits)
                except Exception as e:
                    typer.echo(f"Warning: collector {src_name} failed on '{query}': {e}")

        typer.echo(f"✓ Collect stage complete: {total_inserted} new documents saved.")
    except Exception as e:
        error_msg = str(e)
        typer.echo(f"Error during collect stage: {e}")
        raise
    finally:
        log_run("collect", items=total_inserted, error=error_msg, started_at=started_at)


@app.command("fetch")
def fetch_cmd(
    limit: int = typer.Option(200, "--limit", "-n", help="Maximum documents to fetch"),
) -> None:
    """Fetch content for pending documents."""
    init_db()
    typer.echo(f"Fetching up to {limit} pending documents...")
    fetched = fetch_pending(limit=limit)
    typer.echo(f"✓ Fetch stage complete: {fetched} documents successfully fetched.")


@app.command()
def extract() -> None:
    """Extract and validate .onion addresses from fetched documents."""
    init_db()
    typer.echo("Extracting .onion addresses from fetched documents...")
    extracted = extract_pending()
    typer.echo(f"✓ Extract stage complete: {extracted} onion mentions extracted.")


@app.command()
def score() -> None:
    """Score all leads based on context keywords, recurrence, and source diversity."""
    init_db()
    typer.echo("Scoring onion leads...")
    scored = score_all()
    typer.echo(f"✓ Score stage complete: {scored} leads scored.")


@app.command("run-all")
def run_all(
    limit: int = typer.Option(200, "--limit", help="Max documents to fetch in this run"),
) -> None:
    """Execute collect -> fetch -> extract -> score end-to-end."""
    init_db()
    typer.echo("=" * 60)
    typer.echo("SurfaceTrace-IN: End-to-End Pipeline Execution")
    typer.echo("=" * 60)

    collect(source=None, queries_file=None)
    fetch_cmd(limit=limit)
    extract()
    score()
    from st.verify import verify_operational_status

    ver_res = verify_operational_status(origin_scope="live")
    typer.echo(
        f"✓ Passive Verification: checked {ver_res['checked']} live lead(s), "
        f"updated {ver_res['updated']} status(es)."
    )

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM documents")
    docs_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM onion_mentions")
    mentions_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM leads")
    leads_cnt = cur.fetchone()[0]
    cur.execute("SELECT band, COUNT(*) FROM leads GROUP BY band")
    band_dist = dict(cur.fetchall())
    conn.close()

    typer.echo("=" * 60)
    typer.echo(
        f"✓ Pipeline Run Complete:\n"
        f"  Total Documents: {docs_cnt}\n"
        f"  Onion Mentions:  {mentions_cnt}\n"
        f"  Unique Leads:    {leads_cnt}\n"
        f"  Bands:           High: {band_dist.get('high', 0)}, "
        f"Medium: {band_dist.get('medium', 0)}, Low: {band_dist.get('low', 0)}"
    )
    typer.echo("=" * 60)


@app.command("export")
def export_cmd(
    path: str = typer.Option("output/leads.csv", "--path", "-o", help="Output CSV path"),
    mask: bool = typer.Option(True, "--mask/--no-mask", help="Mask onion addresses (first 8 chars + ...)"),
) -> None:
    """Export scored leads to CSV."""
    init_db()
    export_csv(path=path, masked=mask)
    typer.echo(f"✓ Exported leads to {path} (masked={mask})")


@app.command("export-stix")
def export_stix_cmd(
    output: str = typer.Option("output/threat_intel_stix.json", "--output", "-o", help="Output STIX 2.1 JSON path"),
    mask: bool = typer.Option(True, "--mask/--no-mask", help="Mask onion addresses"),
    band: str = typer.Option("high", "--band", "-b", help="Filter leads by minimum band: high, medium, low, all"),
) -> None:
    """Export discovered leads as an official STIX 2.1 JSON threat intelligence bundle."""
    init_db()
    from st.stix import export_stix

    out_path = export_stix(output_path=output, masked=mask, min_band=band)
    typer.echo(f"✓ Exported STIX 2.1 threat feed ({band.upper()} band) to {out_path}")


@app.command("monitor")
def monitor_cmd(
    interval: int = typer.Option(1800, "--interval", "-i", help="Interval between surveillance cycles in seconds (default: 1800 / 30 mins)"),
    max_cycles: Optional[int] = typer.Option(None, "--max-cycles", "-c", help="Max cycles to run before exiting (default: infinite)"),
    limit: int = typer.Option(80, "--limit", help="Max documents to fetch per cycle"),
    alert_band: str = typer.Option("high", "--alert-band", "-a", help="Trigger alert on new leads in this band: high, medium, low"),
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Specific collector to run: seed, ahmia, github, rss, web_search (default: all)"),
) -> None:
    """Run continuous automated surveillance daemon on a scheduled timer.

    Continuously polls surface-web feeds (Ahmia, RSS, GitHub), executes the cryptographic gate,
    updates the database, and flags new high-priority threat leads with terminal alerts.
    """
    from st.scheduler import set_scheduler_meta
    from st.verify import verify_operational_status
    from st.volatility import LIVE_DATA_TTL_HOURS, purge_expired_live_data, record_status_snapshot

    init_db()
    typer.echo("=" * 65)
    typer.echo("🛰️  SurfaceTrace-IN Continuous Surveillance Daemon Started")
    typer.echo(f"   Polling Interval : {interval} seconds ({interval // 60} mins)")
    typer.echo(f"   Alert Threshold  : {alert_band.upper()} band")
    typer.echo(f"   Target Collector : {source or 'All Surface Collectors'}")
    typer.echo(f"   Max Cycles       : {max_cycles if max_cycles else 'Continuous (Ctrl+C to stop)'}")
    typer.echo("=" * 65)

    cycle = 0
    try:
        while True:
            cycle += 1
            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            typer.echo(f"\n[Cycle #{cycle} @ {now_str}] Executing surveillance cycle...")
            set_scheduler_meta(syncing=True)

            # Snapshot known leads before cycle
            conn = get_conn()
            cur = conn.cursor()
            cur.execute("SELECT onion, score, band FROM leads")
            before_leads = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
            conn.close()

            # Execute pipeline stages
            collect(source=source, queries_file=None)
            fetch_cmd(limit=limit)
            extract()
            score()
            ver = verify_operational_status(origin_scope="live")
            if ver["checked"] > 0:
                typer.echo(
                    f"🛡️  Passive Verify: checked {ver['checked']} live lead(s) "
                    f"(Active={ver['active']}, Down={ver['taken_down']}, Seized={ver['seized']}, Updated={ver['updated']})."
                )

            # Snapshot leads after cycle
            conn = get_conn()
            cur = conn.cursor()
            cur.execute("SELECT onion, score, band, source_count, operational_status FROM leads")
            after_leads = {r[0]: {"score": r[1], "band": r[2], "source_count": r[3], "op_status": r[4]} for r in cur.fetchall()}
            recorded_cnt = record_status_snapshot(conn=conn)
            purged = purge_expired_live_data(conn=conn, ttl_hours=LIVE_DATA_TTL_HOURS)
            conn.close()
            typer.echo(f"📸 Status snapshot recorded for {recorded_cnt} leads.")
            if purged["purged_leads"] or purged["purged_docs"]:
                typer.echo(
                    f"🧹 24h TTL Purge: removed {purged['purged_docs']} live doc(s) & "
                    f"{purged['purged_leads']} live lead(s) (telemetry preserved)."
                )

            # Refresh exported threat intelligence feeds after each cycle
            try:
                from st.stix import export_stix

                out_dir = Path("output")
                out_dir.mkdir(exist_ok=True)
                export_csv(str(out_dir / "leads.csv"), masked=True)
                export_stix(output_path=out_dir / "threat_intel_stix.json", masked=True, min_band="all")
            except Exception:
                pass

            done_dt = datetime.now(timezone.utc)
            next_dt = done_dt + timedelta(seconds=interval) if interval > 0 else done_dt
            set_scheduler_meta(
                last_refresh_at=done_dt.isoformat(),
                next_refresh_at=next_dt.isoformat(),
                syncing=False,
            )

            # Detect brand new or newly elevated alert-band leads
            target_bands = {"high": ["high"], "medium": ["high", "medium"], "low": ["high", "medium", "low"]}.get(alert_band.lower(), ["high"])

            new_alerts = []
            for onion, data in after_leads.items():
                if data["band"] in target_bands:
                    if onion not in before_leads or before_leads[onion][1] not in target_bands:
                        new_alerts.append((onion, data))

            if new_alerts:
                typer.echo(f"🚨 [SURVEILLANCE ALERT] Discovered {len(new_alerts)} new/elevated {alert_band.upper()} priority lead(s):")
                for onion, data in new_alerts:
                    masked = mask_onion(onion)
                    typer.echo(
                        f"   • {masked} | Score: {data['score']}/100 ({data['band'].upper()}) | "
                        f"Sources: {data['source_count']} | Status: {data['op_status']}"
                    )
            else:
                typer.echo(f"✓ Cycle #{cycle} complete: 0 new {alert_band.upper()} leads detected. Surveillance steady.")

            if max_cycles is not None and cycle >= max_cycles:
                typer.echo(f"\n[Monitor] Reached max requested cycles ({max_cycles}). Exiting cleanly.")
                break

            if interval > 0:
                typer.echo(f"[Monitor] Sleeping for {interval}s until next cycle...")
                time.sleep(interval)

    except KeyboardInterrupt:
        typer.echo("\n[Monitor] Surveillance daemon stopped by operator (Ctrl+C). Exiting.")


@app.command("evaluate")
def evaluate_cmd() -> None:
    """Evaluate pipeline precision per band and baseline comparison."""
    init_db()
    metrics = run_eval()

    typer.echo("=" * 60)
    typer.echo("SurfaceTrace-IN Evaluation Results")
    typer.echo("=" * 60)
    typer.echo(f"Total Documents: {metrics['total_documents']}")
    typer.echo(f"Total Leads:     {metrics['total_leads']} (Reviewed: {metrics['reviewed_leads']})")
    typer.echo(f"Label Counts:    {metrics['counts_per_label']}")
    typer.echo(f"Band Counts:     {metrics['counts_per_band']}")
    typer.echo("-" * 60)
    typer.echo("Precision per Band (relevant / (relevant + irrelevant)):")
    for b, data in metrics["precision_per_band"].items():
        typer.echo(f"  {b.capitalize():<8}: {data['precision'] * 100:.1f}% (rel: {data['relevant']}, irrel: {data['irrelevant']})")
    typer.echo("-" * 60)
    typer.echo(f"Documents per Source: {metrics['documents_per_source']}")
    typer.echo(f"Leads per Source:     {metrics['leads_per_source']}")
    if metrics.get("operational_status_counts"):
        op = metrics["operational_status_counts"]
        typer.echo("-" * 60)
        typer.echo(
            f"Operational Status (Ahmia Passive Verification):\n"
            f"  Active:     {op.get('active', 0)}\n"
            f"  Taken Down: {op.get('taken_down', 0)}\n"
            f"  Seized:     {op.get('seized', 0)}"
        )
    if metrics["baseline_comparison"].get("sample_size", 0) > 0:
        base = metrics["baseline_comparison"]
        typer.echo("-" * 60)
        typer.echo(
            f"Baseline Comparison (Top {base['sample_size']} leads):\n"
            f"  Our Score Model Precision:    {base['our_model_precision'] * 100:.1f}%\n"
            f"  Doc Frequency Baseline Prec:  {base['doc_count_baseline_precision'] * 100:.1f}%"
        )
    typer.echo("=" * 60)


@app.command("seed-demo")
def seed_demo_cmd() -> None:
    """Populate data/demo.db and sync to data/st.db with realistic test leads."""
    from st.demo_seed import generate_demo_database

    typer.echo("Generating realistic demo dataset per blueprint specifications...")
    generate_demo_database()
    typer.echo("✓ Demo dataset ready for Streamlit dashboard and evaluation.")


@app.command("purge")
def purge_cmd(
    hours: int = typer.Option(24, "--hours", "-h", help="Delete live raw records older than N hours (default: 24)"),
) -> None:
    """Purge expired live-fetched raw documents/leads while preserving anonymous Page 5 telemetry."""
    from st.volatility import purge_expired_live_data

    init_db()
    res = purge_expired_live_data(ttl_hours=hours)
    typer.echo(
        f"✓ Purged {res['purged_docs']} live doc(s) and {res['purged_leads']} live lead(s) "
        f"older than {hours}h (anonymous telemetry preserved)."
    )


@app.command("verify-status")
def verify_status_cmd(
    all_leads: bool = typer.Option(False, "--all", help="Verify both demo and live leads (default: live only)"),
    remote: bool = typer.Option(True, "--remote/--local-only", help="Use configured clearnet APIs when available"),
) -> None:
    """Passively verify operational status (Active / Taken Down / Seized) using clearnet cues."""
    from st.verify import verify_operational_status

    init_db()
    scope = None if all_leads else "live"
    res = verify_operational_status(origin_scope=scope, use_remote_apis=remote)
    typer.echo(
        f"✓ Verified {res['checked']} lead(s): "
        f"Active={res['active']}, Taken Down={res['taken_down']}, Seized={res['seized']} "
        f"({res['updated']} updated)."
    )


