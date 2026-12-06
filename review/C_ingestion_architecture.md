# SOLITON Institutional Data Ingestion & 2,900+ Coverage Registry Architecture

*Prepared: 5 Dec 2026 | Companion to [B_design.md](B_design.md) and [`strategies/code/coverage_registry.py`](../strategies/code/coverage_registry.py)*

---

## 1. Executive Summary & Confirmed Data Rulings

SOLITON tracks **2,922 securities** in `coverage/_universe/ticker_region_map.csv`, including **67 open-for-writes names** (46 core MVP names + 21 active expansion names). Previously, only Bloomberg ran on a Windows schedule — and its nightly 2,721-name × 59-field bulk workbook (~160,500 BDP cells/night; ~3.5M cells/month) tripped Bloomberg Desktop's `#N/A Review` quota hold. Meanwhile, Quartr (transcripts, conferences, earnings decks, IR presentations), SEC filings, and sell-side reminders had no deterministic daily automation or central freshness registry.

### Confirmed Source-of-Truth Rulings (5 Dec 2026)

| Data Domain | Primary Source | Secondary / Supplement | Automation Target |
| :--- | :--- | :--- | :--- |
| **Consensus Estimates** | **Bloomberg** *(FMP estimates are inaccurate — DO NOT use as primary)* | Daloopa historicals + broker models | Local budget-capped BBG → staged to Postgres *(upgrade later: BBG Data License / Visible Alpha)* |
| **Daily Prices (OHLCV)** | **Tiingo** (Raj Cloud Run, keyed by OpenFIGI) | Bloomberg (non-US fallback) | **100% Automated in `soliton-cm/soliton`** across all US/ADR names |
| **SEC Filings, Form 4, 13D/13G** | **SEC EDGAR** (Raj Cloud Run `poll-edgar` + `load-edgar`) | Local `filings_de/` for non-SEC issuers | **100% Automated in `soliton-cm/soliton`** |
| **Short Interest** | **FINRA Query API** (Raj Cloud Run) | **Bloomberg** (non-US & cross-check) | **Automated in `soliton-cm/soliton`** + BBG supplement |
| **Stock Borrow Fee / Avail.** | **IBorrowDesk** (Raj Cloud Run) | **Bloomberg** supplement | **Automated in `soliton-cm/soliton`** + BBG supplement |
| **Earnings Calls, Conferences, Decks & IR Presentations** | **Quartr Pro** (incremental per `quartr_company_id`) | FMP transcripts (broad 2k+ baseline in Cloud Run) | **New `soliton.quartr` Cloud Run Job** (replaces ad-hoc laptop MCP catch-ups) |
| **Active HF Holders & Manager Letters** | **`hfbestideas.com/api/mcp`** (OAuth Streamable HTTP) | Raj EDGAR Form 4 + 13D/13G | Budget-capped (≤10 names/day, respecting 100 req / 50 pitch daily cap); **retire BBG weekly `holders`** |
| **Structured Historicals & KPIs** | **Daloopa** (going live next week) | SEC XBRL (fallback) | **New `soliton.daloopa` loader / GCS staging** |
| **Options Implied Earnings Move** | **Bloomberg** (weekly, T0/T1 only) | — | Budget-capped local BBG weekly |
| **Sell-Side Research & Broker Models** | **AlphaSense** *(manual — Kelvin)* | — | **Automated T-7 pre-print & T+1 post-print reminders** from central registry |

---

## 2. Three-Tier Coverage & Rate-Limit Budget Design (2,922 Names)

Every security in the universe belongs to one of three dynamically managed tiers:

1. **`T0_ACTIVE` (~10–15 names):** Open core names with an earnings print in `[today - 3d, today + 14d]` (auto-promoted by the registry) plus live portfolio positions.
   - **BBG Consensus:** Daily (~25 fields/name ≈ 375 cells/day).
   - **Quartr:** Daily incremental sweep for new calls, conferences, decks, and IR presentations.
   - **Manual AlphaSense Reminders:** Automatic `P0_CRITICAL` / `P1_HIGH` reminders at **T-7..T-0** (if sell-side >10d old) and **T+1..T+5** (if sell-side predates print date); auto-clears the moment a fresh AlphaSense pack is filed.
2. **`T1_CORE` (67 open names / 46 MVP core, scaling to ~100):** Active coverage bench.
   - **BBG Consensus:** Daily (~25 fields/name ≈ 1,150–1,675 cells/day) + weekly implied move (~4 fields).
   - **Quartr:** Daily incremental watermark sweep across all T0/T1 `quartr_company_id`s.
   - **`hfbestideas`:** Quarterly post-13F window (batched ≤10 names/day) + pre-print on-demand.
3. **`T2_UNIVERSE` (~2,855 names):** Broad screening and comp universe.
   - **Cloud Run (Zero BBG Quota):** All US/ADR SEC filers run automatically in Raj's Cloud Run for Tiingo prices, SEC EDGAR, FINRA SI, IBorrowDesk borrow, and FMP baseline transcripts.
   - **BBG Rotating Lean Queue:** **120 stalest T2 names/day × 12 lean fields** (`FY1/FY2` Revenue, EBITDA, EPS, shares, market cap, net debt/EV, short interest) = **~1,440 cells/day**, rotating through the entire 2,855-name universe every ~24 trading days (~1×/month).
   - **Quartr:** Event-triggered (on earnings date or promotion to T1).

### Bloomberg Desktop Monthly Cell Budget Comparison

- **Old bulk pull (`universe.py`):** 2,721 names × 59 fields × 22 trading days = **~3,530,000 cells/month** → guaranteed `#N/A Review` lock.
- **New tiered budget:**
  - T0/T1 daily consensus (46–67 names × 25 fields × 22 days): **~25,300–36,850 cells/month**
  - T2 rotating lean queue (120 names/day × 12 fields × 22 days): **~31,680 cells/month**
  - Weekly implied move + non-US SI supplement: **~800 cells/month**
  - **Total: ~58,000–69,000 cells/month (~12–14% of a 500k monthly Desktop cap)** — safe margin, zero burst trips, backed by `run_bloomberg_job.py`'s `#N/A Review` circuit breaker.

---

## 3. Central Watermark & Queue Backbone (`coverage_registry.py`)

Implemented in [`strategies/code/coverage_registry.py`](../strategies/code/coverage_registry.py) (stdlib Python, injectable `as_of` clock matching Raj's `ADR 0053`, zero external dependencies) with three normalized tables that lift-and-shift 1:1 into Postgres:

1. `securities`: `ticker` (PK), `relpath`, `company`, `region`, `country`, `tier`, `cik`, `figi`, `bbg_security`, `quartr_company_id`, `currency`, `is_sec_filer`, `has_model_dir`, `next_earnings_date`, `earnings_date_status`, `next_event_date`, `next_event_desc`.
2. `source_watermarks`: `(ticker, source)` PK, `last_pulled_at`, `latest_data_dt`, `file_count`, `status` (`ok`/`stale`/`missing`/`na`/`error`), `sla_days`, `notes`.
3. `pull_runs`: append-only batch audit log with `circuit_breaker_tripped` flag.

### Key Operational Guarantees
- **Per-ticker atomic commit (`record-pull`):** If a batch stops at ticker #47, the next run resumes at ticker #48 without re-pulling 1–47.
- **Hard budget caps (`next-batch --source <src> --limit <N>`):** Pullers never exceed daily quotas (`120` for BBG T2, `10` for `hfbestideas`, `75` for Quartr).
- **Zero-nag manual reminders (`reminders`):** Automatically emits `ALPHASENSE_PRE_PRINT`, `ALPHASENSE_POST_PRINT`, `QUARTR_POST_PRINT`, `MODEL_MISSING`, and `EVENT_FOLLOWUP` alerts, and clears them automatically once fresh files land.

---

## 4. Monday Engineering Roadmap for `soliton-cm/soliton` (With Raj)

All new institutional pullers should be built as clean, tested packages/PRs inside `soliton-cm/soliton` (passing `uv run pyright`, `uv run pytest`, `pre-commit`, and Raj's `ADR` + `store/` + `clock` standards):

1. **PR 1 — Onboard Core 67 Names + Benchmark ETFs (`SPY`, `IGV`, `QQQ`, `XLI`):**
   - Load exported `raj_security_master_core.csv` into `COVERAGE`, `PRICE_COVERAGE`, and `TRANSCRIPT_COVERAGE`.
   - **Important:** Do **not** treat FMP `consensus_estimates` as production primary — flag FMP estimates as secondary/experimental and stage Bloomberg consensus snapshots as primary.
   - Graduate Tier-2 US SEC filers (~2,500+ names) into Cloud Run Tiingo/EDGAR/FINRA/IBorrowDesk jobs in controlled waves (e.g., 500 names/wave) with rate-limit verification.
2. **PR 2 — Non-SEC Issuer Support (`ADR`):**
   - Extend `issuers` to support non-US companies without an SEC CIK (keyed by OpenFIGI / LEI alongside optional `cik`), unblocking European and Asian coverage (e.g., Xetra-listed issuers).
3. **PR 3 — Institutional Quartr Loader (`soliton.quartr` Cloud Run Job):**
   - Daily Cloud Scheduler job looping over registered `quartr_company_id`s, fetching only events newer than each name's watermark (`earnings calls`, `conference transcripts`, `investor days`, `earnings decks`, `presentations`), storing immutable raw responses in GCS and indexed rows in Postgres (`known_at` stamped), and mirroring cleanly into the coverage folder structure.
4. **PR 4 — Lift-and-Shift Coverage Registry & Slack Reminder Bot:**
   - Migrate `securities`, `source_watermarks`, and `pull_runs` from local SQLite into Postgres (`packages/registry/`).
   - Post Kelvin's daily 07:30 ET **Manual Pull & Pre-Print Digest** (AlphaSense T-7 / T+1 + Investor Day reminders) to Slack via Raj's existing `slack_adapter`.
5. **PR 5 — Bloomberg Consensus & Daloopa Staging Tables:**
   - Add Postgres ingestion endpoints/tables for validated local Bloomberg consensus snapshots and Daloopa structured KPI exports so cloud agents and local analysts read identical point-in-time numbers.

---

## 5. Immediate Local Workstation Fixes (Before Monday's Re-Enable)

1. **Patch `ops/marketdata/refresh_bbg.ps1`:**
   - Add `-SkipUniverse` (default `$true` — permanently retire the 2,721 × 59 bulk workbook).
   - Add `-Tickers <list>` for on-demand pre-print pulls and `-T2BatchJson <path>` for the 12-field lean rotating T2 batch from `coverage_registry.py next-batch`.
   - Retire the weekly Bloomberg `holders` sheet (replaced by `hfbestideas` MCP).
   - Keep wrapped by [`strategies/code/run_bloomberg_job.py`](../strategies/code/run_bloomberg_job.py) (`#N/A Review` circuit breaker).
2. **Monday Morning Pre-Flight Check:**
   - Open one blank Excel cell with `=BDP("AAPL US Equity","PX_LAST")` to confirm Bloomberg's `#N/A Review` hold has cleared before running T0/T1 refresh (starting with `NAVN` ahead of Tuesday's print).
3. **Google Drive Mirror Hygiene:**
   - The disabled `Soliton mirror to Google Drive` Windows task still pointed to the superseded `mirror_to_gdrive_v3.cmd` (moved to `gdrive_mirror/old/` on Dec 5). Re-point to `gdrive_mirror/mirror_to_gdrive.cmd` (or trigger manually via `START_MIRROR.cmd`) once ready.
