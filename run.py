"""Master all-in-one launcher for SurfaceTrace-IN.

Executes the complete system in a single command:
1. Verifies database and seeds benchmark leads if needed.
2. Generates initial STIX 2.1 and CSV threat intelligence feeds.
3. Evaluates and prints terminal infrastructure metrics.
4. Automatically launches the Streamlit interactive dashboard in browser.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# Ensure src is on sys.path
SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from st.db import get_conn, init_db  # noqa: E402
from st.evaluate import evaluate  # noqa: E402
from st.export import export_csv  # noqa: E402
from st.stix import export_stix  # noqa: E402


def main() -> None:
    print("=" * 65)
    print("🛡️  SurfaceTrace-IN: Master All-in-One Launcher")
    print("=" * 65)

    # 1. Initialize and verify DB
    print("[1/4] Checking and initializing database...")
    init_db()

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM leads")
    lead_count = cur.fetchone()[0]
    conn.close()

    if lead_count == 0:
        print("[1/4] Database empty, seeding realistic benchmark data...")
        from st.demo_seed import generate_demo_database

        generate_demo_database()
        print("      ✓ 105 verified leads and 320 documents seeded.")
    else:
        print(f"      ✓ Database online ({lead_count} verified leads present).")

    # 2. Export Feeds
    print("\n[2/4] Generating Threat Intelligence Feeds...")
    out_dir = Path("output")
    out_dir.mkdir(exist_ok=True)

    export_csv(str(out_dir / "leads.csv"), masked=True)
    print("      ✓ Masked CSV feed exported -> output/leads.csv")

    export_stix(output_path=out_dir / "threat_intel_stix.json", masked=True, min_band="all")
    print("      ✓ STIX 2.1 JSON bundle exported -> output/threat_intel_stix.json")

    # 3. Print Quick Terminal Summary
    print("\n[3/4] Evaluating Threat Infrastructure:")
    metrics = evaluate()
    op = metrics.get("operational_status_counts", {})
    high_prec = metrics["precision_per_band"].get("high", {}).get("precision", 0) * 100
    print(f"      • High-Band Precision: {high_prec:.1f}%")
    print(f"      • Active Threat Sites: {op.get('active', 0)} | Offline: {op.get('taken_down', 0)} | Seized: {op.get('seized', 0)}")

    # 4. Launch Streamlit
    print("\n[4/4] 🚀 Launching Streamlit Interactive Dashboard...")
    print("      URL: http://localhost:8501")
    print("      Press Ctrl + C in this terminal to stop the application.")
    print("=" * 65 + "\n")

    cmd = [sys.executable, "-m", "streamlit", "run", "app.py"]
    try:
        subprocess.run(cmd)
    except KeyboardInterrupt:
        print("\n[Shutdown] SurfaceTrace-IN dashboard stopped cleanly.")


if __name__ == "__main__":
    main()
