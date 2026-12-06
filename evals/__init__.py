"""SOLITON Independent Eval & Risk Harness (Modules 1-4).

Implements the deterministic verification gates specified in
strategies/reports/04_eval_architecture.md across:
  - Module 1: Data Ingestion (freshness, cost guard, schema & fill)
  - Module 2: Data Cleaning & PIT Verification (dividends, corporate actions, pub lag, survivorship)
  - Module 3: Backtest & Alpha Integrity (bitwise leakage, $10k realism, correlation/DSR, Kelly sizing)
  - Module 4: Accounting, Hard Risk Rails & IBKR Execution (SQLite double-entry, PDT/Reg-T, DD ladder, slippage parity)
"""

from evals.types import EvalResult

__all__ = ["EvalResult"]
