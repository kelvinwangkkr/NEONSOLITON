#!/usr/bin/env python3
"""Runnable Deterministic Eval Harness CLI for SOLITON Quant Platform (v2).

Invokes the modular `evals/` package across all four platform modules:
  - Module 1 (01_ingestion)           : E1.1 Freshness & Receipts, E1.2 Cost Guard, E1.3 Schema & Fill
  - Module 2 (02_cleaning_pit)        : E2.1 Dividend Integrity, E2.2 Corporate Action Outliers,
                                        E2.3 Publication Lag (+10d SI / +45d PB), E2.4 Survivorship Audit
  - Module 3 (03_backtest_alpha)      : E3.1 Bitwise Future Leakage, E3.2 $10k Cost/Borrow/Deadband Realism,
                                        E3.3 Robustness/Corr/DSR, E3.4 Regularized Kelly Sizing
  - Module 4 (04_accounting_risk_ibkr): E4.1 SQLite Double-Entry Recon (<$0.01), E4.2 Pre-Trade Hard Rails,
                                        E4.3 Drawdown Kill-Switch Ladder, E4.4 Slippage Parity Monitor

Writes machine-readable report to work/results/eval_report_v2.json and appends
module KPIs to work/results/eval_scorecard.csv (both gitignored).
Exits 0 iff 100% of hard evals pass.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.scorecard import run_all_evals  # noqa: E402


def main() -> int:
    all_hard_passed, _ = run_all_evals(verbose=True)
    return 0 if all_hard_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
