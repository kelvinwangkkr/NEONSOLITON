# Phase A Reading Log (`_gemini_pack_20261205`)

One line per file opened during Phase A (5 Dec 2026). All paths are relative to `_gemini_pack_20261205` unless prefixed with `NEONSOLITON:`. Course directory and item identifiers under `2_courses/` and `6_skills_and_method/course_playbook/` are anonymized per `AGENTS.md`.

## Repository Rules and Prompt
- `NEONSOLITON:AGENTS.md` — Read-only source rules, branch/commit/push rules, no raw licensed data or named course providers/instructors/items in Git, evidence tagging (`[file]`, `[inference]`, `[opinion]`), stop-point discipline.
- `NEONSOLITON:antigravity/PROMPT_REVIEW.md` — Phase A reading order, 8-section review structure, TTAN scorecard/entry/Max-lag challenge requirements, Phase A stop point before Phase B.

## 1. Context, Planning, and Build Plan (`1_context/`)
- `1_context/START_HERE.md` — Two-operator firm structure (Kelvin, Monsoon), OneDrive vs Git split, active lanes, data locations, standing operational rules, security note on key file at workspace root.
- `1_context/planning/plan.md` — Master operational plan (§0–§15, Appendix A): current state as of early Dec 2026, stage gates, trust-streak criteria (§9), research/risk/portfolio milestones, open rulings, and backlog.
- `1_context/planning/data-register.md` — Inventory of licensed market-data feeds (Bloomberg nightly 66-name open book, 2,721-name universe, `mdx`, `rbf`), AlphaSense/Quartr/SEC filing intake, missing borrow/short/point-in-time historical feeds.
- `1_context/planning/for-raj.md` — Engineering handoff items R1–R19 and open technical decisions D1–D25 (including unresolved two-repo split D24), all still marked "Not yet sent".
- `1_context/planning/LATER_LIST.md` — Deferred engineering and process backlog items parked outside the immediate ramp.
- `1_context/project_context/kelvin_working_preferences.md` — Kelvin's register and formatting preferences (direct plain prose, `mm`/`bn` units, no filler).
- `1_context/research/Soliton_Agent_Automation_Build_Plan.md` — Firm's own 5 Dec automation roadmap (§0–§10): data-desk-first priority, permanent human gates, Phase 0 cleanup of 39 GB Codex message loop, proposed 10 `#agent-*` channels, Phase 1–3 rollout through Apr 2027.

## 2. Operational Lanes (`1_context/lanes/`)
- `1_context/lanes/planning.md` — Active coordination log, open rulings waiting on Kelvin, PR queue (#70/#81/#82 stale; PR #108/#109 merged on `main` after pack skill snapshot), Linear backlog (33 tickets Todo, 10+ past due), `Claude Code Key.txt` exposure.
- `1_context/lanes/monsoon.md` — Monsoon's day-to-day run operations, manual AlphaSense/chat relay bottleneck, TTAN/NAVN/ACN ramp coordination, misrouted chat entry on 3 Dec 18:36 ET.
- `1_context/lanes/market-data.md` — Nightly Bloomberg Excel job logs through 4 Dec 2026: silent failures on 4 Dec (refresh exit 1, post-close exit 255, Excel RPC crash), missing 4 Dec close/IGV data for TTAN post-print, OneDrive conflict copies.
- `1_context/lanes/risk-track.md` — Unruled draft risk mandate (file 07, 14 open lines), unruled Stage 0 position-event ledger (file 08, 6 open items), absence of factor risk model, misrouted chat message on 2 Dec 23:37 ET.
- `1_context/lanes/backtest-monsoon.md` — Strategy/backtest workstream (`strategy_process_v1`), unruled research notes (GDDY/J/ANGI/backtest designs), largely disconnected from the automation build plan.
- `1_context/lanes/skill-scaling.md` — Skill governance and Git commit flow: separation between lesson capture and repo commits, Gate D failing on ~24 of 35 completed runs due to hand-scripted workbooks bypassing `soliton.render`, PR #108/#109 status.
- `1_context/lanes/idea-gen.md` — Idea generation lane log: inactive since 14 Nov 2026; screening cadence and funnel tracking unbuilt.
- `1_context/lanes/course.md` — Method/training intake lane log: inactive since 22 Oct 2026; 0 of 14 short-side method notes converted into SOLITON skills.
- `1_context/lanes/ttan-own-deepdive.md` — TTAN own deep-dive log including Finding 74 (three competing EV/NTM-revenue builds on one day due to diluted-share/FY29 basis mismatch).
- `1_context/lanes/data-monsoon.md` — Monsoon's market-data operations companion log tracking feed health and file drops.
- `1_context/lanes/skill-scaling-monsoon.md` — Monsoon's skill-scaling log flagging PR #104 merged into `claude/coverage-path-fix` instead of `main` (4 Dec 19:00 ET).
- `1_context/lanes/risk-monsoon.md` — Monsoon's risk-track companion log mirroring open rulings on draft files 07 and 08.

## 3. TTAN Q3 FY2027 Post-Print Run (`3_names/TTAN/runs/postprint_q3fy27_20261204/`)
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/RUN_PROMPT_v1.md` — Run brief for 4 Dec post-print loop (passes 1A/1B/2/3), primary-only intake rule before sell-side, 14:30 ET deadline, practice mode (no trade execution).
- `3_names/TTAN/runs/postprint_q3fy27_20261204/log/RUN_LOG.md` — Timestamped run chronology: 11:45 ET anchor C ruling (post-release), 15:57 ET chat override of P7 to 1.0, 5 Dec 14:40 ET sell-side copy on live disk (not in pack), unclosed 10-Q/4 Dec close gaps.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/STATUS.json` — Post-print run state confirming Pass 1A/1B completed while Pass 2/3, 10-Q check, and 4 Dec close remain open.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/frozen/TTAN_preview_Q3FY27_v3_FROZEN_20261202.md` — Frozen Q3 preview (§0–§13): line-by-line hit bands (§4), restated GTV kill <15% (§8), 10 Brier probability predictions (§12), conditional action/entry rules and 20/50/30 weights (§13).
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/frozen/TTAN_estimates_freeze_Q3FY27_20261202.json` — Frozen machine-readable Q3 estimates, Section 4 hit rules (`hit_rules`), and Q4 guide midpoint band (`guidance_call`); contains zero licensed figures and is loaded directly by `check_ttan_scorecard.py`.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/frozen/TTAN_catalyst_path_v2_FROZEN_20261202.md` — Frozen catalyst scorecard rules P0–P8 (weights, hold/mixed/kill lines, explicit P5 "ramp stretched" kill line, P2 subscription-at-hold requirement for "More bullish", March D8b Max count catalyst).
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/frozen/TTAN_part3_expectations_valuation_v1_20261116.md` — Frozen valuation basis (13 Nov 6.4x EV/FY29E rev multiple claiming zero re-rating in base case, negative FCF after SBC, downside risk case framing).
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/frozen/TTAN_part4_debates_checkpoint2_v1_20261119.md` — Five core debates (Max uplift/customer-vs-location ambiguity in §9 #5, base subscription deceleration, GTV, margin/SBC, AI usage) and Checkpoint 2 proposals unruled until 2 Dec.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/frozen/TTAN_KW_question_log_v12_addendum_20261202.md` — Pre-print rulings and open questions entering Q3 earnings (anchor debate, Max billing lag framing).
- `3_names/TTAN/runs/postprint_q3fy27_20261204/_brief/primary/TTAN_Q3FY27_primary_intake_20261204.md` — Company-reported Q3 FY27 figures from release, deck, and call transcript (3 Dec 2026); confirms 10-Q not yet filed and PDF downloads blocked by HTTP 403 proxy.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/events/TTAN_print_scorecard_Q3FY27.json` — Committed scorecard JSON showing in-place overwrite of P7 to 1.0 (total 10.0) while retaining Pass 1A 11:50 ET stamp and stale 8.5 fragility arithmetic.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/events/TTAN_print_scorecard_Q3FY27.csv` — Tabular scorecard matching the overwritten JSON (P7=1, P0=10.0 of 10).
- `3_names/TTAN/runs/postprint_q3fy27_20261204/research/TTAN_postprint_pass1A_Q3FY27.md` — Primary-only scoring (still reports P7=0.5 and 9.5/10), Step 4 Brier table (sum 1.079, mean 0.108), Step 5 entry-anchor comparison (Anchors A/B/C), Step 6 thesis check and CFO warning on replacing Max count metric.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/research/TTAN_postprint_pass1B_Q3FY27.md` — Post-print debate update; Step 9 Debate 2 adds back $1.0mm–$1.5mm of Max lag to Q3 subscription net add ($6.745mm -> $7.7mm–$8.2mm), contradicting Model v0.4.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/research/review_questions_pass1.md` — Open post-print questions queued for Kelvin/sell-side pass, including Max level vs pace, gross retention 10-Q check, and entry close price.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/log/coverage_log_entry_draft_20261204.md` — Draft coverage log entry summarizing Pass 1A/1B findings and open items.
- `3_names/TTAN/research/TTAN_max_and_ai_moat_v1_20261115.md` — Earlier deep-dive research note on TTAN Max pricing, AI modules, and moat durability.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/models/TTAN_model_v0_4_changes_20261204.md` — Changelog from v0.3 to v0.4 (`level` and `pace` variants), confirming DRIVERS billing ramp `[0, 0.20, 0.40, 0.70, 1.00]` was kept unchanged.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/models/TTAN_model_v0_4_level_20261204.xlsx` — Programmatically audited `DRIVERS`, `MOD`, `Valuation`, `D1 Max uplift`, and `D2 Base subscription` tabs: exact cohort ramp `[0, 0.2, 0.4, 0.7, 1.0]`, `$70.2k` uplift, `MOD` R19 anchored formula `S19+T17+(T18-S18)` implying `+$5.903mm` Q3 base sub add (below `$6.8mm` Bear case and `$6.0mm` 8Q historical min), Q3 non-GAAP gross margin `74.36%` (`MOD!S44`), diluted EPS `$0.354` (`MOD!S72`), stale Valuation spot price (`$82.61`), stale 31 Jul cash (`$479.538mm`), stale 30/50/20 weights (`$95.67`), FY27 FCF ex-SBC `-$93.68mm`.
- `3_names/TTAN/runs/postprint_q3fy27_20261204/models/TTAN_model_v0_4_pace_20261204.xlsx` — Programmatically audited `DRIVERS`, `MOD`, and `Valuation` tabs: confirms identical Q3 implied base add (`+$5.903mm`), higher FY28–FY29 Max trajectory (`Val_T = $99.36`), and larger FY28/FY29 downside under a 1-quarter ramp stretch.

## 4. Other Covered Names (`3_names/`)
- `3_names/NAVN/runs/ramp_20261126/STATUS.json` — NAVN ramp status (Q3 FY27 preview ready ahead of 8 Dec print; post-print spec written; no live paper position).
- `3_names/NAVN/runs/ramp_20261126/events/NAVN_watch_list_v7.md` — Event watch list and triggers for NAVN ahead of earnings.
- `3_names/NAVN/runs/ramp_20261126/research/NAVN_thesis_record_v2.md` — Thesis record, variant view, and key KPIs for NAVN.
- `3_names/NAVN/runs/ramp_20261126/risk/NAVN_risk_card_v2.md` — Single-name risk card (downside framing, qualitative liquidity/factor notes, no live portfolio risk budget link).
- `3_names/NAVN/runs/ramp_20261126/research/NAVN_after_print_spec_v1.md` — Pre-committed post-print scoring and refresh plan for NAVN Q3 FY27.
- `3_names/NAVN/runs/ramp_20261126/previews/NAVN_Q3_FY2027/NAVN_Q3_FY2027_preview_v2.md` — Second preview built in SOLITON (not yet locked via `soliton.lock` or registered in an official preview registry).
- `3_names/NAVN/runs/ramp_20261126/log/kelvin_review_v1.md` — Kelvin's review log on NAVN ramp outputs and open follow-ups.
- `3_names/CRWV/runs/ramp_20261126/STATUS.json` — CRWV ramp state and open rulings.
- `3_names/CRWV/runs/ramp_20261126/research/CRWV_key_debates_v3.md` — Structured debate tree and KPIs for CRWV.
- `3_names/CRWV/runs/ramp_20261126/events/CRWV_watch_list_v3.md` — Catalyst and event watch list for CRWV.
- `3_names/CRWV/runs/ramp_20261126/research/CRWV_thesis_record_v2.md` — CRWV thesis record and base/bear/bull framing (`$100mm` paper NAV assumption).
- `3_names/CRWV/runs/ramp_20261126/risk/CRWV_risk_card_v1.md` — CRWV risk card (`$100mm` NAV sizing basis, standalone without portfolio correlation/factor limits).
- `3_names/CRWV/runs/ramp_20261126/research/CRWV_model_changes_for_ruling_v1.md` — Model revision proposals queued for Kelvin ruling, including `M4` (`-$19.16` to `-$36.58/sh` prepayment double-count) and `M5` (`-$6.16/sh` missed loss-year dilution) cutting base value from `$72.30` to `~$42`.
- `3_names/NBIS/runs/ramp_20261126/STATUS.json` — Skimmed ramp completion and open Gate D/review status for NBIS.
- `3_names/ACN/runs/ramp_20261126/STATUS.json` — Skimmed ACN ramp timing (12 min initial reading vs 170 min model/Gate D friction; preview ahead of 14 Dec unassigned).
- `3_names/ACN/runs/ramp_20261126/research/FOCUS.md` — Skimmed ACN focus note; reveals inconsistent `$1bn` paper NAV assumption (vs `$100mm` in CRWV/risk).
- `3_names/ETN/runs/ramp_20261126/STATUS.json` — Skimmed ETN ramp status and completion state.
- `3_names/PCOR/runs/ramp_20261126/STATUS.json` — Skimmed PCOR ramp status and completion state.
- `3_names/PCOR/runs/ramp_20261126/research/FOCUS.md` — Skimmed PCOR focus note and open research checkpoints.

## 5. Skills, Adopted Playbook, and Method Files (`6_skills_and_method/` and `2_courses/`)
- `6_skills_and_method/skills/records-and-procedures/README.md` — Architecture of SOLITON's canonical records and procedures (pack snapshot at commit `d82049b`, 30 Nov; lags `main` PRs #108/#109).
- `6_skills_and_method/skills/records-and-procedures/run-order.md` — Prescribed end-to-end research sequence from screen through debrief and refresh.
- `6_skills_and_method/skills/records-and-procedures/procedures/screens.md` — Idea-generation screening procedure (defined in skill docs, not running in production).
- `6_skills_and_method/skills/records-and-procedures/procedures/model.md` — Model construction, XBRL tie, and model-check rules (`soliton.render` / `soliton.modelcheck`, bypassed by hand-scripted runs).
- `6_skills_and_method/skills/records-and-procedures/procedures/valuation.md` — Valuation framework (scenarios, target dates, multiple discipline, downside risk case).
- `6_skills_and_method/skills/records-and-procedures/procedures/preview.md` — Frozen earnings preview procedure (`soliton.lock` / pre-print Brier probabilities / conditional action plan).
- `6_skills_and_method/skills/records-and-procedures/procedures/debrief.md` — Post-print debrief and scoring procedure (`soliton.score`, immutable frozen baseline, primary-first intake).
- `6_skills_and_method/skills/records-and-procedures/records/key-debates.md` — Schema for key debates and testable KPIs.
- `6_skills_and_method/skills/records-and-procedures/records/calendar.md` — Schema for catalyst calendar (`soliton.calendar` currently holds 0 covered names).
- `6_skills_and_method/skills/records-and-procedures/records/thesis-record.md` — Schema for single-name thesis record and conviction tiers.
- `6_skills_and_method/skills/records-and-procedures/records/watch-list.md` — Schema for event watch lists and alert triggers.
- `6_skills_and_method/skills/records-and-procedures/records/risk-card.md` — Schema for single-name risk cards and downside stops.
- `6_skills_and_method/skills/records-and-procedures/records/expectations-ledger.md` — Schema for tracking consensus vs internal expectations and forecast calibration.
- `6_skills_and_method/course_playbook/playbook_adopted_text_Claude_20261021.md` — Adopted playbook topics T1–T16 (read T1, T3, T4, T5, T7, T10, T11, T12, T13, T15): idea funnel, variant perception, earnings preview/post-print discipline, catalyst mapping, short-selling framework, sizing by conviction/vol/downside, factor/idiosyncratic risk separation, portfolio construction and gross/net discipline.
- `2_courses/` (directory structure and curriculum overview — anonymized) — Verified presence of 15 fundamental analysis modules, factor and portfolio risk curriculum (`curriculum.tsv`), lesson transcripts/reviews, and AI-in-research materials; confirmed factor-risk, short-side, sizing, and portfolio-construction teachings exist in source material but are largely unimplemented in SOLITON's live workflow.


## 6. Live-Disk Audit (`Soliton Hedge Fund/SOLITON/` — Outside Pack, Read-Only)
- `LIVE:SOLITON/research/ontologies_draft_20261121/README.md` — Discovered 9 drafted strategy ontologies (`GX`, `GM`, `LS`, `AC`, `VS`, `ED`, `MT`, `HC`, `QC`) built from `13f_screen_v3r2_20261117`, noting pod shops were out of scope in the first draft.
- `LIVE:SOLITON/research/13f_screen_20261117/v2/thesis_backout_proposal.txt` — 5-step proposal to back out a fund's thesis from 13F entry windows, transcript/filing KPI diffs, and crowding divergence.
- `LIVE:SOLITON/Claude outputs/risk_track_20261126/07_risk_mandate_draft_for_rulings_Claude_20261202.md` — Draft 14-line paper-book risk mandate confirming `$100mm` NAV, 5% long / 3% short caps, and 1.0%/0.5%/0.25% loss allowances were decided on 26 Nov.
- `LIVE:SOLITON/Claude outputs/risk_track_20261126/08_stage0_ledger_design_note_DRAFT_20261203.md` — Draft Stage 0 hash-chained append-only JSONL paper position ledger (`src/soliton/risk/ledger.py`, `marks.py`, rulings `R1–R6`).
- `LIVE:SOLITON/Claude outputs/lanes/monsoon.md` — Live 4–5 Dec operational log (up to 15:15 ET 5 Dec): archival of 585 old `Claude outputs` items, removal of 65 duplicate flat coverage folders, OneDrive -> Google Drive slim mirror, setup of `GEMINI Soliton/gemini_run.py`.
- `LIVE:SOLITON/Claude outputs/market_data_refresh/` (`universe_20261205_013000.log`, `merge_flat_stores_b_20261205_033002.log`, `mdx_console.log`) — Verified 5 Dec overnight SHA-256 snapshot run succeeded (5,845 lines), while stopgap 03:30 merge task hit `Errno 22` on OneDrive cloud stub (`TOST`) and `mdx` fired twice.
- `LIVE:SOLITON/outputs/SOLITON_active_project_operations.md` — Verified automated 09:14 AM daily theory loop (Session 103 on 5 Dec, `E-849`, 2,349 directories, 490 KB `PROJECT.md`) publishing hypothetical essays with zero workflow/code/trade changes.

## 7. Phase B Reference Files (`_gemini_pack_20261205/`)
- `1_context/monsoon/acturner_repo_review_20261205.md` — Reference review of an outside discretionary AI trading desk: patterns to adapt (single order path, forecast ledger, sealed theses/blind reviews, append-only risk ledger with judged vs. measured correlations, reconciling attribution ledgers, assumption-stating tools, fixed `RULES.md` + separate repo board) vs. anti-patterns to reject (`--danger-override`, return-target risk, Kelly floor, 7-day reallocation, 1-year replay as backtest, dropped CI).
- `1_context/repo_rules/AGENTS.md` — SOLITON workspace instructions (evidence standards, provenance, PIT contamination rules, writer custody, context CLI).
- `1_context/repo_rules/CLAUDE.md` — SOLITON shared project context (separate code repo `C:/Users/kelvi/dev/soliton`, PR review separation, restricted course handling).
- `1_context/unified_risk_context.md` — Consolidated 1 Nov risk and investment-firm context (one economic book, variable-net & deliberate factor tilts, Sharpe vs. dollars trade-off, factor residual ≠ alpha, analyst vs. PM credit/shadow counterfactuals, prepared decisions, open limits).
- `5_series_and_universe/_paper_book/scenarios.json` — Six historical stress replay windows (`tariff_2025`, `deepseek_2025`, `software_2026`, `unwind_2024`, `banks_2023`, `rates_2022`).
- `5_series_and_universe/_paper_book/themes.json` — 26 sector/theme baskets and style ETFs (`XLK`, `IGV`, `vertical_saas`, `ai_buildout`, `MTUM`, `VLUE`, `QUAL`, `USMV`, `IWF`, `IWM`, etc.).
- `4_market_data/` & `5_series_and_universe/` (programmatic aggregate schema audit via `strategies/code/audit_market_data_inventory.py`) — Verified 3,690 market-data files (2,713 daily snapshots, 66 5yr price/comp/13F-holder histories, 65 5yr short-interest histories, 46 2yr consensus histories & implied-move snapshots) and 856 `_series` files (including 213 securities in `bloomberg_daily_20261129` with `close_bid`/`close_ask`/`vwap`, `FINRA/`, `etf_holdings_20261129/`, `index_membership_20261129/`).
