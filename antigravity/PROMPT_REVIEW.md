# Review SOLITON, then design the path to trading

Read `AGENTS.md` in this repository first and follow it. Work on the branch `gemini/review-20261205`.

## Role
Phase A: a senior hedge-fund builder reviewing a fund in build. Phase B: the architect who designs what comes next for this firm as it is: two operators (Kelvin and Monsoon), AI agents doing the research, licensed data, a paper book, no broker connection and no live capital yet. Today is 5 Dec 2026.

## Source material (in `_gemini_pack_20261205`)
Read in this order. Keep a reading log as you go: `review/reading_log.md`, one line per file opened, with what you took from it.
1. `1_context/START_HERE.md`: how the system is organised and its rules.
2. `1_context/planning/plan.md` (section 0 first), then `data-register.md` and `for-raj.md` beside it.
3. `1_context/research/Soliton_Agent_Automation_Build_Plan.md`: the firm's own roadmap. Review it; do not rebuild it from nothing.
4. `1_context/lanes/`: `planning.md`, `monsoon.md`, `market-data.md`, `risk-track.md`, `backtest-monsoon.md`, `skill-scaling.md`, `idea-gen.md`, `course.md`.
5. `3_names/TTAN/runs/postprint_q3fy27_20261204/`: a live post-earnings loop. Read `_brief/RUN_PROMPT_v1.md`, `log/RUN_LOG.md`, `_brief/frozen/` (the preview v3 and catalyst path v2, both FROZEN), `events/` (the scorecard), `research/` (passes 1A and 1B) and `models/`.
6. `3_names/NAVN/` and `3_names/CRWV/` in full; skim `NBIS`, `ACN`, `ETN`, `PCOR`.
7. The method: `6_skills_and_method/skills/` (start with `records-and-procedures/`), `6_skills_and_method/course_playbook/`, and the course material in `2_courses/` (fundamental analysis modules 1 to 15; the factor and risk course; the lesson transcripts and reviews; the AI-in-research course).
8. For phase B only: `1_context/monsoon/acturner_repo_review_20261205.md` (a review of an outside discretionary desk run by AI agents; a reference design, not SOLITON's), `1_context/repo_rules/` (how SOLITON's own code repository is changed), `unified_risk_context.md` in `1_context/` if present, and `5_series_and_universe/_paper_book/`.

When files disagree, the later dated file wins. A FROZEN file is a record of what was believed on its date.

## Phase A: understand and find the gaps
Write `review/A_review.md` with these numbered sections.
1. Access check.
2. The system on one page: how a name moves from idea to a position; what is built, what is only planned, who or what does each step.
3. A stage table, one row per stage: idea generation, initiation, key debates and KPIs, model, preview, post-print, catalyst calendar, sizing, risk, portfolio. Columns: what the method files teach, what SOLITON does (with a file), the gap, the effect on returns (high, medium or low, with a reason).
4. The TTAN post-print run as a case.
   - Recompute the scorecard with code: check each row's band and score against its frozen rule, and the total. Save the script in `strategies/code/check_ttan_scorecard.py`. Report any row you would score differently.
   - Is the entry rule sound, including the choice of base value?
   - Test this challenge: a broker's management callback reports that upsells of the Max product to existing customers bill nothing in the first quarter after signing, 40% to 50% in the next two, and the full rate after about a year. Does the run's treatment of the Max billing lag, and model v0.4, hold up against that?
5. The firm's own build plan: what is right, what is missing, what is in the wrong order.
6. Where work stalls: approvals, handoffs between chats, follow-ups with no owner.
7. The ten gaps that matter most, ranked, each with the file it touches and a first step.
8. Not verified, assumptions, numbered questions for Kelvin.

Done when: every row of the stage table has a file path or says "nothing found"; section 4 names specific scorecard rows and preview sections; section 5 names sections of the build plan.

**Stop point.** Commit, push the branch, give a fifteen-line summary, and wait for the go-ahead before phase B.

## Phase B: design
Write `review/B_design.md` with these numbered sections. Build on phase A and on any corrections given at the stop point.
1. Design choices as a decision table: each choice, the options, your pick, the reason, what would change your mind.
2. Trading system, from research output to order: signals (thesis with guardrails and the catalyst calendar; event set-ups and post-print drift; factor exposures); portfolio construction (sizing, gross and net, sector and factor limits, liquidity, borrow); risk (stops by cause: thesis, risk, data, price; drawdown limits; limits around events); execution (order types, a cost model, capacity); records (the decision log, and scoring each call against its frozen prediction).
   - Adapt these patterns from the outside desk review and say where you depart from them: one order path with idempotent order intents and refusal to act on stale data; a forecast ledger scored against outcome and market; sealed theses and blind reviews; an append-only risk ledger with judged correlations beside measured ones; attribution ledgers that reconcile to the broker's record; tools that state their own assumptions.
   - Do not carry over: risk set from a return target; Kelly fractions on judgment inputs as a floor; capital moved on a week of returns; limits the trading agents can override; a one-year replay treated as a backtest.
   - Design what that desk lacks: a factor risk model, stress and earnings-gap scenarios, liquidity-aware sizing, attribution, cost analysis, calibration fed back into sizing.
   - Risk limits must be enforced by a process the research and trading agents cannot change.
3. Backtesting framework: point-in-time data, the universe as it stood on each date, costs, walk-forward splits, a log of every test, correction for multiple tests; how to test the fundamental process itself using frozen previews scored after the print; for each part, the data the firm has (check the data register, the market-data lane and `4_market_data/`) and the data that is missing.
4. Path to live, in stages (paper with real-time records, small size, scaled): the exit test, the checks, who approves, broker and API options, records to keep.
5. The next two weeks, day by day. Name the names closest to a first paper position and what each still needs.
6. Build list: the top 15, ranked by impact over effort, each with owner type (agent skill, code, data or person), the files it touches, and a test that shows it works.
7. How work reaches a code repository: which changes need a pull request; a fixed rules file no agent may edit; a separate board for repository work; tests that run on every pull request; separation of duties between agents that trade or size and the code that limits them; what stays out of Git; whether trading and backtest code belongs in SOLITON's existing repository or a new one.
8. Not verified, assumptions, numbered questions for Kelvin.

Done when: every item in sections 2 and 3 names the data it needs and whether the firm has it; section 5 names tickers and dates.

Commit, push the branch, and give a fifteen-line summary.
