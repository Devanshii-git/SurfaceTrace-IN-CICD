<div align="center">

<img src="Assets/logo.png" alt="SurfaceTrace-IN Logo" width="140" />

# SurfaceTrace-IN

### **Automated Surface-Web OSINT Pipeline & Review Dashboard for Dark-Web (`.onion`) Terrorism Footprints Targeting India**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Tests Passing](https://img.shields.io/badge/Tests-47%2F47%20Passing-2EA44F?style=for-the-badge&logo=pytest&logoColor=white)](tests/)
[![CI/CD: GitHub Actions](https://img.shields.io/badge/CI%2FCD-GitHub%20Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![Security: SAST & DAST](https://img.shields.io/badge/Security-SAST%20%26%20DAST-success?style=for-the-badge&logo=owasp&logoColor=white)](#-cicd-devsecops-integration-sast--dast)
[![Threat Intel: STIX 2.1](https://img.shields.io/badge/Threat%20Intel-STIX%202.1-0080FF?style=for-the-badge&logo=oasis&logoColor=white)](src/st/stix.py)
[![Surveillance: Continuous Daemon](https://img.shields.io/badge/Surveillance-24%2F7%20Daemon-10B981?style=for-the-badge&logo=clockify&logoColor=white)](src/st/cli.py)
[![Code Style: Ruff](https://img.shields.io/badge/Code%20Style-Ruff-black?style=for-the-badge&logo=ruff&logoColor=white)](https://github.com/astral-sh/ruff)
[![Architecture: SQLite WAL](https://img.shields.io/badge/Storage-SQLite%20WAL-E95420?style=for-the-badge&logo=sqlite&logoColor=white)](src/st/db.py)
[![Dashboard: Streamlit](https://img.shields.io/badge/Dashboard-Streamlit%201.67-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](app.py)
[![Security Policy: Zero-Tor](https://img.shields.io/badge/Security-Strictly%20Zero--Tor-D9383A?style=for-the-badge&logo=torproject&logoColor=white)](#-legal-guardrails--ethical-rules)

<br/>

[**System Architecture**](#-system-architecture--end-to-end-pipeline) •
[**Empirical Benchmarks**](#-empirical-results--benchmark-performance) •
[**Review Dashboard**](#-analyst-review-dashboard-walkthrough-apppy) •
[**Quick Start & CLI**](#-quick-start--cli-execution) •
[**Research References**](#-research-papers--academic-references) •
[**Team & Roles**](#-project-team--roles)

</div>

---

## 📌 Executive Summary

**SurfaceTrace-IN** is an automated Open-Source Intelligence (OSINT) and DevSecOps pipeline designed to detect public clearnet footprints of dark-web Tor v3 (`.onion`) hidden services associated with **terrorism in India**, cryptographically verify their legitimacy using Ed25519 SHA3-256 math, prioritize them through an explainable tri-factor threat scoring formula ($0\text{--}100$), and present them in a secure human-in-the-loop review dashboard.

> [!IMPORTANT]
> ### 💡 The Extremist Paradox
> If an extremist hidden service on Tor is completely secret, **no one can find it** to be recruited, donate, or download operational manuals.  
> Therefore, recruiters and researchers are **forced to quote or leak the `.onion` address on the public clearnet** (news reports, threat intelligence repositories, open indexes).  
> **SurfaceTrace-IN captures these public footprints on the clearnet—without ever connecting to Tor.**

---

## 🏛️ System Architecture & End-to-End Pipeline

The pipeline architecture decouples data flow across automated stages through an embedded **SQLite Write-Ahead Logging (WAL) database** (`data/st.db`), enabling concurrent reader/writer execution with zero external DBMS overhead:

```
┌─────────────────────────────────┐      ┌─────────────────────────────────┐      ┌─────────────────────────────────┐
│  1. MULTI-SOURCE COLLECTION     │      │  2. POLITE INGESTION ENGINE     │      │  3. CRYPTOGRAPHIC MATH GATE     │
│  • 23 Verified Seed Sources     │ ───► │  • robots.txt compliance        │ ───► │  • Obfuscation defanging        │
│  • 40 Multi-Pillar Queries      │      │  • 1s domain rate limiting      │      │  • Ed25519 PubKey extraction    │
│  • Web, Ahmia, GitHub, RSS      │      │  • Clean HTML cap (≤ 20k chars) │      │  • SHA3-256 Checksum validation │
└─────────────────────────────────┘      └─────────────────────────────────┘      └─────────────────────────────────┘
                                                                                                   │
                                                                                                   ▼
┌─────────────────────────────────┐      ┌─────────────────────────────────┐      ┌─────────────────────────────────┐
│  6. DEVSECOPS & SURVEILLANCE    │      │  5. ANALYST REVIEW & KNOWLEDGE  │      │  4. THREAT SCORING ENGINE       │
│  • 100.0% High Band Precision   │ ◄─── │  • Streamlit 5-page triage UI   │ ◄─── │  • Context Points (max 50)      │
│  • STIX 2.1 JSON Threat Feeds   │      │  • Cross-Web Knowledge Graph    │      │  • Doc Recurrence (max 25)      │
│  • 30-Min Auto-Fetch Scheduler  │      │  • Volatility & Decay Tracker   │      │  • Source Diversity (max 25)    │
│  • 47/47 Automated Pytest Suite │      │  • Live Relevant/Irrelevant/Esc │      │  • Noise Penalty Clamping       │
└─────────────────────────────────┘      └─────────────────────────────────┘      └─────────────────────────────────┘
```

<br/>

```mermaid
flowchart TD
    classDef collect fill:#1E293B,stroke:#38BDF8,stroke-width:2px,color:#F8FAFC;
    classDef fetch fill:#1E293B,stroke:#818CF8,stroke-width:2px,color:#F8FAFC;
    classDef extract fill:#1E293B,stroke:#34D399,stroke-width:2px,color:#F8FAFC;
    classDef score fill:#1E293B,stroke:#FBBF24,stroke-width:2px,color:#F8FAFC;
    classDef review fill:#1E293B,stroke:#F472B6,stroke-width:2px,color:#F8FAFC;
    classDef eval fill:#1E293B,stroke:#A78BFA,stroke-width:2px,color:#F8FAFC;
    classDef db fill:#0F172A,stroke:#F97316,stroke-width:3px,color:#FED7AA;

    subgraph Pipeline["SurfaceTrace-IN End-to-End OSINT Pipeline"]
        direction LR
        S1["🌐 Stage 1: Multi-Source Collection<br/>• 23 Seed Sources & Portals<br/>• 40 Multi-Pillar Queries<br/>• Ahmia Clearnet Index<br/>• GitHub Repos & RSS Feeds"]:::collect
        S2["🛡️ Stage 2: Polite Fetching Engine<br/>• robots.txt Enforcer<br/>• 1s Domain Rate Limiter<br/>• HTML Cleaner (≤ 20k chars)"]:::fetch
        S3["🔐 Stage 3: Cryptographic Gate<br/>• Text Defanging (xyz[.]onion)<br/>• Ed25519 PubKey Extraction<br/>• SHA3-256 Checksum Validation<br/>• 300-char Context Snippet"]:::extract
        S4["🎯 Stage 4: Threat Scoring Engine<br/>• Context Keyword Points (≤ 50)<br/>• Document Recurrence (≤ 25)<br/>• Source Diversity (≤ 25)<br/>• Operational Status Tagging"]:::score
        S5["🖥️ Stage 5: Analyst Review & Graph<br/>• Streamlit 5-Page Interface<br/>• Interactive Network Graph<br/>• Volatility & Decay Tracker<br/>• STIX 2.1 Threat Intel Feeds"]:::review
        S6["⚙️ Stage 6: DevSecOps & Surveillance<br/>• High Band Precision: 100.0%<br/>• 24/7 Monitor Daemon (30-min loop)<br/>• 47/47 Automated Test Suite<br/>• Docker Multi-Stage Build"]:::eval
    end

    DB[("💾 SQLite WAL Database<br/>(data/st.db)<br/>Single-Writer / Multi-Reader Concurrency")]:::db

    S1 -->|"URLs (status: new)"| DB
    DB -->|"Pending URLs"| S2
    S2 -->|"Clean HTML Text"| DB
    DB -->|"Fetched Documents"| S3
    S3 -->|"Valid .onion Mentions"| DB
    DB -->|"Unscored Leads"| S4
    S4 -->|"Scores & Priority Bands"| DB
    DB <-->|"Human Triage & Notes"| S5
    DB -->|"Labeled Benchmarks"| S6
```

---

## 🛡️ CI/CD DevSecOps Integration: SAST & DAST

To ensure enterprise-grade security and supply-chain integrity, the GitHub Actions CI/CD pipeline ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) enforces automated **Static Application Security Testing (SAST)** and **Dynamic Application Security Testing (DAST)** gates on every push and pull request:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        SURFACETRACE-IN CI/CD DEVSECOPS PIPELINE                        │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  JOB 1: 🧪 UNIT & INTEGRATION TESTING                                                  │
│  • Ruff Lint & Formatting Check: 0 errors across src/, tests/, app.py, cli.py, scripts │
│  • Pytest Test Suite: 47 / 47 passing in ~2.5s (Ed25519, STIX, 30m scheduler, volatility)│
├────────────────────────────────────────────────────────────────────────────────────────┤
│  JOB 2: 🛡️ STATIC APPLICATION SECURITY TESTING (SAST)                                  │
│  • Bandit AST Security Scanner: Scans for CWE-89 (SQLi), CWE-78 (Command Injection),   │
│    insecure deserialization, and crypto misuse with custom pyproject.toml policy       │
│  • Pip-Audit SCA Vulnerability Scanner: Dependency CVE audit (baseline monitoring mode)│
├────────────────────────────────────────────────────────────────────────────────────────┤
│  JOB 3: 🔍 DYNAMIC APPLICATION SECURITY TESTING (DAST)                                 │
│  • Streamlit Headless Instance: Live isolated container target on port 8501            │
│  • Native Fuzzing Engine (scripts/run_dast.py): Fuzzes XSS reflections, SQLi vectors,   │
│    directory traversal (/../../etc/passwd), HTTP verb tampering, and 64KB overflows    │
│  • OWASP ZAP Baseline Scan (zaproxy/action-baseline): Dynamic scan in baseline mode   │
│    auditing security headers and application vulnerability surface with .zap/rules.tsv │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### 🛡️ Why DAST Matters for Counter-Terrorism Intelligence Systems
Because SurfaceTrace-IN tracks extremist `.onion` infrastructure, adversary threat actors actively probe and attempt counter-reconnaissance against public intelligence dashboards. The DAST engine simulates real-world adversary attacks against the running web application across 5 critical exploitation vectors:

| Attack Vector | Simulated Adversary Exploit | Defense Mechanism in SurfaceTrace-IN | Audit Result |
| :--- | :--- | :--- | :---: |
| **SQL Injection (SQLi)** | Injects `' OR '1'='1` or `DROP TABLE leads; --` into search queries to wipe evidence or leak database tables. | Enforces strict parameterized SQLite bindings; zero dynamic string queries; suppresses internal error disclosure. | ✅ **PASS** (Zero SQLi) |
| **Cross-Site Scripting (XSS)** | Injects `<script>steal_session()</script>` or SVG onload handlers into review notes to hijack analyst accounts. | Streamlit automatic context escaping and DOM sanitization prevents raw script execution in web context. | ✅ **PASS** (Zero XSS) |
| **Path Traversal** | Requests `http://.../../../data/st.db` or `../../../../etc/passwd` to extract raw database binaries. | Web server isolates file access to public static directories; root database files are strictly inaccessible via HTTP. | ✅ **PASS** (Zero Traversal) |
| **HTTP Verb Tampering** | Sends unauthorized `DELETE` or `PUT` payloads to modify lead scores or delete threat records. | Rejects non-standard mutation methods; state transitions require authenticated Streamlit session states. | ✅ **PASS** (Zero Tampering) |
| **Buffer Overflow / DoS** | Floods endpoints with 64KB oversized query strings to induce service crashes or memory exhaust. | Gracefully handles oversized payloads with standard HTTP 400 responses without daemon crash or hanging. | ✅ **PASS** (Resilient) |

### Local DevSecOps Execution Commands
```powershell
# 1. Run the all-in-one runner (executes Tests, SAST, DAST, DB, feeds, and opens dashboard)
python run.py

# 2. Run standalone DAST dynamic audit suite
python scripts/run_dast.py

# 3. Run standalone SAST analysis with Bandit
bandit -c pyproject.toml -r src/ app.py

# 4. Fast launch without DAST
python run.py --skip-dast
```

---

## 📊 Empirical Results & Benchmark Performance

Evaluating SurfaceTrace-IN against our controlled, reproducible synthetic benchmark dataset (**343 Documents across 5 Pillars, 284 Mentions, 105 Tor v3 Leads, $N = 98$ Binary-Evaluated Leads**, initialized via `src/st/demo_seed.py`, seed 42):

| Operational Metric | Benchmark Result | Scientific & Defense Significance |
| :--- | :---: | :--- |
| 🟢 **High Priority Band Precision ($\ge 60$)** | **100.0%** | **55 True Leads / 0 False Alarms** ($55/55$) — Zero false positives in actionable tier. |
| 🟡 **Medium Priority Band Precision ($30\text{--}59$)** | **75.8%** | **25 Relevant / 8 Irrelevant** ($25/33$) — Flags suspicious extremist coordination for review. |
| ⚪ **Low Priority Band Precision ($< 30$)** | **0.0%** | **0 Relevant / 10 Irrelevant** ($0/10$) — Ambient noise, pop culture, and tutorials demoted. |
| 🎯 **Actionable Gate $F_1$-Score ($S \ge 30$)** | **95.24%** | $\text{Accuracy} = 91.84\%$, $\text{Recall} = 100.0\%$, $\text{Precision} = 90.91\%$ on $N = 98$ labeled leads. |
| 📈 **Classification Discrimination (ROC-AUC)** | **0.9344** | Surpasses DocFreq ($0.9087$), Keyword ($0.8965$), and Source Diversity ($0.8521$) baselines. |
| 🎯 **Top-K Triage Precision (Top-55 / Top-70)** | **100.0% / 95.7%** | Maintains 100% precision through Top-55; $67/70$ relevant leads at Top-70 rank. |
| 🧪 **DevSecOps Automated Test Suite** | **40 / 40 PASS** | Full regression suite covering crypto math, STIX 2.1 feeds, 30-min auto-fetch scheduler, volatility tracker, and network graph generation. |

---

## 🖥️ Analyst Review Dashboard Walkthrough (`app.py`)

The human-in-the-loop review interface is built with **Streamlit** and connects directly to the SQLite database in WAL mode:

### How to Launch:
```powershell
python -m streamlit run app.py
```
*Access in browser at:* `http://localhost:8501`

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                                SURFACETRACE-IN DASHBOARD                               │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  [Sidebar] Brand Logo | Reviewer | Data Scope (All / Live 24h) | Theme: Auto / Light / Dark │
│  [Sidebar] Live Digital Auto-Fetch Clock (30:00 MM:SS Countdown & Last Refresh Timestamp)│
│  [Navigation]  🔘 1. Overview | 2. Leads | 3. Lead Detail | 4. Graph | 5. Volatility & Decay│
├────────────────────────────────────────────────────────────────────────────────────────┤
│  PAGE 1: PIPELINE & INFRASTRUCTURE OVERVIEW                                            │
│  ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐ ┌────────────────────┐ │
│  │  343 Documents   │ │   284 Mentions   │ │    105 Leads     │ │  100/105 Reviewed  │ │
│  └──────────────────┘ └──────────────────┘ └──────────────────┘ └────────────────────┘ │
│  • Ahmia Infrastructure Status: 🟢 64 Active | 🔴 35 Taken Down | ⚖️ 6 Seized (61.0% Rate)│
│  • Interactive Altair Donut Chart: Active vs. Taken Down with counts & percentages     │
│  • Stacked Bar Distribution: Operational Status across High, Medium, Low Bands         │
│  • Threat Intel Feeds: 📥 Download Masked Leads (CSV) | 🛡️ Export STIX 2.1 (JSON)     │
│  • Automated Passive Verification Button & Recent Live Clearnet Documents (24h Window) │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  PAGE 2: DISCOVERED LEADS CATALOG                                                      │
│  • Multi-Parameter Filters: Score Band | Review Status | Operational Status (Active/Down)│
│  • Substring Search: Filter by address fragment, reviewer, or investigative note       │
│  • Safety Badges: 🟢 Active, 🔴 Taken Down, ⚖️ Seized with default masking (abcdefgh...)│
│  • Human-in-the-Loop Ahmia Import: Paste browser results from ahmia.fi (24h TTL)       │
│  • 1-Click Multi-Export: 📥 Export Masked CSV & 🛡️ Export STIX 2.1 JSON Feeds          │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  PAGE 3: LEAD DETAIL & HUMAN TRIAGE                                                    │
│  • Triage Radio Quick-Filter: [All Leads]  [Unreviewed (new) Only]  [High Band Only]   │
│  • Score Breakdown Cards: Final Score | Band | Status | Doc Frequency | Diversity      │
│  • 300-Character Context Snippets: Surrounding text proof + Clearnet Source URLs       │
│  • Operational Status Selector: Update passive reachability directly into database    │
│  • Live Review Decision Buttons:                                                       │
│    [ ✅ Relevant ]        ──► Marks lead verified threat; badge updates to 🟢          │
│    [ ❌ Irrelevant ]      ──► Marks lead false positive; badge updates to 🔴           │
│    [ 🚨 Escalate (Stop) ] ──► Triggers Rule 4 Stop Protocol; badge updates to 🚨       │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  PAGE 4: CROSS-WEB THREAT KNOWLEDGE GRAPH                                              │
│  • Interactive Canvas Force-Directed Network Graph with physics simulation             │
│  • Entity-Relationship Visual Mapping: Clearnet Sources ──► Validated .onion Leads     │
│  • Interactive Controls: Drag & drop nodes, scroll-wheel zoom, pan, hover tooltips    │
│  • Color Coding: 🔴 High Band (≥60) | 🟠 Med Band (30-59) | 🟢 Low Band | 🔵 Sources   │
│  • Corroboration Matrix: Altair breakdown of document count per collector pillar       │
│  • 1-Click Graph Intelligence Export: 🛡️ STIX 2.1 JSON Bundle & 📥 Filtered CSV        │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  PAGE 5: INFRASTRUCTURE VOLATILITY & DECAY TRACKER                                     │
│  • Active vs. Taken Down vs. Seized Figures & Percentages                              │
│  • Run-over-Run Status Audit: Are links discovered in the last run still active now?   │
│  • Multi-Day Survival Comparison (Day 0 → Day 5 → Day N) & Altair Decay Curve          │
│  • Priority Band Decay Matrix: Survival breakdown across High, Medium, and Low bands   │
│  • 24h Live TTL & Telemetry Banner: Tracks active live window & purged anonymous counts│
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## ⚡ Quick Start & Complete Execution Guide

Follow these step-by-step instructions to set up the environment, seed demo benchmark data, run the interactive analyst dashboard, execute continuous surveillance, perform threat intel exports, and run the complete DevSecOps security suite (Unit Tests, SAST, and DAST).

### Step 1: Environment Setup & Installation
```powershell
# 1. Clone repository
git clone https://github.com/Shreyash10261/SurfaceTrace-IN-CICD-.git
cd SurfaceTrace-IN-CICD-

# 2. Create and activate Python virtual environment (Python 3.11 or 3.12)
python -m venv .venv
# On Windows PowerShell:
.venv\Scripts\activate
# On Linux / macOS:
source .venv/bin/activate

# 3. Install required dependencies and DevSecOps tools
pip install --upgrade pip
pip install -r requirements.txt
```

> [!TIP]
> **Optional Environment Variables for Expanded Live Discovery (24h Window):**
> * `GITHUB_TOKEN` — Authenticates GitHub REST API searches across threat-intel repositories without unauthenticated rate limits.
> * `SEARCH_API_KEY` & `SEARCH_ENGINE_ID` — Enables Google Programmable Search JSON results in `web_search` (`src/st/collect/web_search.py`).
> * `SEARXNG_BASE_URL` — Enables self-hosted SearXNG JSON metasearch (defaults to `http://localhost:8080`).

---

### 🚀 The Single Unified Command: Run the Whole Project (End-to-End)
To run the entire system — automated tests, SAST security scan, DAST dynamic web audit, database synchronization, threat intelligence exports, continuous background surveillance, and the live interactive review dashboard — in **one single command**:
```powershell
python run.py
```
This automated master runner executes the complete end-to-end platform:
1. **[1/7] 🧪 Automated Tests:** Runs all 47 Pytest tests to verify cryptographic math, 30-min auto-fetching, passive clearnet verification, volatility analytics, 24h TTL purge telemetry, and database integrity.
2. **[2/7] 🛡️ SAST Security Scan:** Runs Bandit static analysis across all source code (confirms 0 vulnerabilities).
3. **[3/7] 🔍 DAST Dynamic Audit:** Runs live dynamic web injection & fuzzing audit (tests SQLi, XSS, Path Traversal, Verb Tampering, and DoS boundaries).
4. **[4/7] ⚙️ Database Synchronization:** Initializes SQLite in WAL mode (automatically seeds 105 verified leads, 320 documents, and status history if empty).
5. **[5/7] 📦 Threat Intelligence Feeds:** Exports official OASIS STIX 2.1 JSON (`output/threat_intel_stix.json`) and Masked CSV (`output/leads.csv`).
6. **[6/7] 📊 Benchmark Evaluation:** Computes and prints model precision (100% High Band) and Ahmia reachability (64 Active, 35 Taken Down, 6 Seized) to the console.
7. **[7/7] 🛰️ 24/7 Surveillance Daemon & Dashboard:** Automatically launches the **continuous surveillance daemon** in the background (polling automatically every **30 minutes** / `1800s` & logging to `output/surveillance.log`), and opens the **5-page white-themed Streamlit Review Dashboard** at `http://localhost:8501`!

> [!TIP]
> **Optional Runner Flags:**
> * `python run.py --no-monitor` — Run dashboard without the background surveillance daemon.
> * `python run.py --skip-dast` — Skips the DAST dynamic web audit to launch ~3 seconds faster.
> * `python run.py --no-ui` — Runs all test, security, ingestion, and feed export stages without launching the browser UI.
> * `python run.py --fast` — Fast-track launch directly into the dashboard without re-running tests.

---

### Step 2: Seed Demo Benchmark Data (Instant Triage & Evaluation)
```powershell
# Populate database with realistic verified benchmark leads (64 Active, 35 Taken Down, 6 Seized)
python cli.py seed-demo

# Print comprehensive evaluation report, precision per band, and operational status
python cli.py evaluate
```

### Step 3: Launch the 5-Page Interactive Review Dashboard
```powershell
# Start the Streamlit review dashboard (auto-initializes baseline if database is missing)
streamlit run app.py
```
*Open your browser at `http://localhost:8501` to explore (toggle `Data Scope` in the sidebar between **All (Baseline + Live)** and **Live Only (24h)**):*
* **Page 1 (Overview):** Active vs. Taken Down Altair Donut & Stacked Distribution Charts, KPI cards, 1-click **`Run Passive Verification Now`**, **`Recent Live Clearnet Documents (24h Window)`** table, and CSV / STIX 2.1 data feed downloads.
* **Page 2 (Leads):** Filterable catalog with search, priority badges, **`Human-in-the-Loop Ahmia / Analyst Lead Import (24h Live)`** expander, and multi-format exports.
* **Page 3 (Lead Detail):** Context snippets, score formula breakdowns, and analyst review / operational status update controls.
* **Page 4 (Threat Network Graph):** Draggable interactive canvas force-directed knowledge graph, zoom/pan, hover tooltips, and cross-source corroboration matrix.
* **Page 5 (Volatility & Decay):** Active vs. Taken Down percentages, multi-day survival comparison (e.g., Day 0 → Day 5), and run-over-run link reachability audit.

### Step 4: Run Continuous Surveillance Daemon (Every 30 Minutes)
```powershell
# Run continuous surveillance daemon polling every 30 minutes (1800s)
python cli.py monitor --interval 1800 --alert-band high

# Run a single quick surveillance cycle (useful for demonstrations / testing)
python cli.py monitor --source seed --max-cycles 1 --interval 0

# Purge expired live raw data older than 24h while retaining anonymous Page 5 telemetry
python cli.py purge --hours 24

# Run automated passive clearnet operational status verification (Active / Taken Down / Seized)
python cli.py verify-status
```

### Step 5: Export Enterprise Threat Intelligence (STIX 2.1 & CSV)
```powershell
# Export High-Band threat leads as official OASIS STIX 2.1 JSON feed (for Splunk, OpenCTI, MISP)
python cli.py export-stix --output output/threat_intel_stix.json --band high

# Export all leads as masked CSV for tabular analyst review
python cli.py export --path output/leads.csv --mask
```

### Step 6: Execute the Full DevSecOps Test & Security Suite
```powershell
# 1. Run all 47 automated unit, integration, volatility, and crypto math tests
python -m pytest tests/

# 2. Run static code formatting and lint check (0 errors)
python -m ruff check src/ tests/ app.py cli.py scripts/

# 3. Run Static Application Security Testing (SAST) with Bandit
bandit -c pyproject.toml -r src/ app.py

# 4. Run Dynamic Application Security Testing (DAST) injection audit
python scripts/run_dast.py
```

### Step 7: Containerized Deployment (Docker Compose)
```powershell
# Launch the Review Dashboard container on port 8501
docker compose up dashboard

# Run the complete batch ingestion pipeline inside an isolated container
docker compose run --rm pipeline
```

---

## 🔒 Legal Guardrails & Ethical Rules

SurfaceTrace-IN is engineered to operate strictly within the bounds of the **Information Technology Act 2000** and the **Unlawful Activities (Prevention) Act (UAPA 1967)**:

> [!WARNING]
> ### 🛡️ Operational Safeguards
> 1. **Strictly Zero-Tor Access:** Zero SOCKS5 proxy bindings, zero Tor daemon connections. The pipeline communicates exclusively via standard HTTPS to public clearnet servers.
> 2. **Rule 4 Emergency Stop & IT Act Section 67B:** Ingests **HTML text only ($\le 20{,}000$ characters)**. All images, videos, `.zip`, `.pdf`, and binary executables are rejected at the network boundary, eliminating the risk of inadvertently downloading contraband (CSAM) or malware.
> 3. **Data Minimization & Masking:** `.onion` addresses are masked (`abcdefgh...`) by default in all exports and UI views, and are never rendered as clickable links.
> 4. **Polite Fetching:** Honors `robots.txt` and enforces domain rate limiting ($\ge 1.0\text{s}$ delay) to prevent denial-of-service on target hosts.
> 5. **Ephemeral 24h Live Retention & Anonymous Telemetry:** Raw live-fetched documents, context snippets, and `.onion` leads (`origin = 'live'`) auto-expire after **24 hours** (`LIVE_DATA_TTL_HOURS`), while only anonymous integer counts (`volatility_telemetry`) are retained permanently for Page 5 decay analytics. Synthetic benchmark records (`origin = 'demo'`) stay intact as a safe, non-blank cloud/demo baseline.

---

## 📚 Research Papers & Academic References

The system's architecture and scoring weights are grounded in **13 peer-reviewed research papers** preserved in [`Research Papers/`](Research%20Papers/):

| # | Paper Title & Authors | Venue / Publisher | Research Contribution to SurfaceTrace-IN |
| :-: | :--- | :--- | :--- |
| **1** | **MAD-CTI: Cyber Threat Intelligence Analysis Using a Multi-Agent Framework**<br>*S. Shah & V. K. Madisetti* | IEEE Access, vol. 13 (2025) | Architecture for multi-source intelligence ingestion and structured threat indicator extraction. |
| **2** | **Methodologies for Data Collection and Analysis of Dark Web Forum Content**<br>*L. de-Marcos, J.-A. Medina-Merodio, & Z. Stapic* | MDPI Electronics, vol. 14 (2025) | Systematic survey highlighting the legal liabilities and technical bottlenecks of direct dark-web scraping. |
| **3** | **Detecting Terrorist Influencers Using Reciprocal Human-Machine Learning**<br>*D. Lewinsky, D. Te'eni, I. Yahav-Shenberger, D. G. Schwartz, et al.* | Nature HSSC, vol. 11 (2024) | Conceptual basis for our human-in-the-loop review dashboard over black-box automated classifiers. |
| **4** | **Navigating the Shadows: Manual & Semi-Automated Evaluation of the Dark Web for CTI**<br>*P. Kühn, K. Wittorf, & C. Reuter* | IEEE Access, vol. 12 (2024) | Empirical study on hidden service volatility, proving surface-web footprints provide higher temporal stability. |
| **5** | **Software Supply Chain Security in DevSecOps CI/CD Pipelines**<br>*R. Chandramouli, F. Kautz, & S. Torres-Arias* | NIST SP 800-204D (2024) | Framework for automated policy gates (`robots.txt`, payload caps) in CI/CD workflows. |
| **6** | **A Systematic Review on Using Hacker Forums on the Dark Web for CTI**<br>*A. Albizri, A. Nehme, & A. Harfouche* | AMCIS 2022 TREOs (2022) | Analysis of threat forums, informing our polite rate-limiting and query engineering strategies. |
| **7** | **Secure Software Development Framework (SSDF) Version 1.1**<br>*M. Souppaya, K. Scarfone, & D. Dodson* | NIST SP 800-218 (2022) | Established secure development lifecycle standards implemented across our pipeline. |
| **8** | **Threats from the Dark: A Review over Dark Web Investigation Research for CTI**<br>*R. Basheer & B. Alkhatib* | J. Comput. Networks & Commun. (2021) | Survey establishing the need for automated validation gates to reject synthetic spam addresses. |
| **9** | **Cybercrime Threat Intelligence: A Systematic Multi-Vocal Review**<br>*G. Cascavilla, D. A. Tamburri, & W.-J. Van Den Heuvel* | Elsevier Computers & Security, vol. 105 (2021) | Demonstrated the geographical bias of existing CTI tools and absence of Indian threat coverage. |
| **10** | **Online Extremism Detection: A Systematic Literature Review**<br>*M. Gaikwad et al.* | IEEE Access, vol. 9 (2021) | Taxonomy of extremist keywords and proof that deep neural networks suffer from poor legal auditability. |
| **11** | **A Comparative Study of Hate Speech Detection Methods for Hindi-English Code-Mixed Data**<br>*P. Rani et al.* | Proc. LREC (2020) | Addressed India-specific code-mixing (Hinglish) and regional linguistic threat nuances. |
| **12** | **A First Look at References from the Dark to Surface Web World**<br>*M. Zabihimayvan & D. Doran* | Proc. ACM Hypertext (2019) | Empirical proof that darknet hidden services heavily depend on surface-web references for discovery. |
| **13** | **The Onions Have Eyes: Structure and Privacy Analysis of Tor Hidden Services**<br>*I. Sanchez-Rola, D. Balzarotti, & I. Santos* | Proc. ACM WWW (2017) | Structural analysis of Tor v3 addresses, proving naive regex matching is insufficient without Ed25519 checksums. |

### 📜 Technical Specifications & Industry Guidelines (Documentations)

In addition to academic research papers, the pipeline architecture strictly complies with official technical specifications and industry security guidelines as cited in the presentation:

| Document / Specification | Author & Organization | Reference Link | Architectural Role in SurfaceTrace-IN |
| :--- | :--- | :--- | :--- |
| **Tor Rendezvous Specification — Version 3** | N. Mathewson, G. Kadianakis, & D. Goulet (*The Tor Project*) | [`rend-spec-v3.txt`](https://spec.torproject.org/rend-spec-v3) | Formal mathematical specification for **Ed25519 32-byte public key extraction and SHA3-256 checksum verification** implemented in `src/st/extract.py`. |
| **OWASP DevSecOps Guideline** | OWASP Foundation | [OWASP Project](https://owasp.org/www-project-devsecops-guideline/) | Formal industry guidelines for **automated security policy gates** (`robots.txt` compliance, domain rate limiting, payload capping, and dependency isolation). |

---

## 👥 Project Team & Faculty Mentorship

| Team Member / Faculty | Engineering & Academic Role | Student ID / Designation | Institution |
| :--- | :--- | :--- | :--- |
| **Shivang Mangal** | OSINT Collection & Ingestion Pipeline Engineer | 500124202 (Batch – 2) | SOCS, UPES, Dehradun |
| **Devanshi Jain** | Cryptographic Extraction, Threat Scoring & UI Engineer | 500123468 (Batch – 1) | SOCS, UPES, Dehradun |
| **Shreyash Shivhare** | Platform Architecture & DevSecOps Engineer | 500122740 (Batch – 2) | SOCS, UPES, Dehradun |
| **Dr. Priyanka Goel** | Faculty Project Supervisor & Mentor | Associate Professor | SOCS, UPES, Dehradun |

---

## ©️ Copyright & Notice
Copyright filed — **All Rights Reserved**. Developed for authorized educational, academic, and defense research purposes. All reconnaissance is strictly passive and surface-web exclusive.
