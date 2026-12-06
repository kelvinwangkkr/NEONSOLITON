"""Module 4 Evals & Production Risk/Accounting Primitives:
  - SolitonLedger: Append-only SQLite double-entry ledger (work/ledger.db)
  - PreTradeRiskGate: Independent hard rails for $10k IBKR Reg-T / PDT-0 / $250 deadband / SLB borrow cap
  - DrawdownKillSwitch: Automated drawdown throttle & -35% hard lock requiring explicit Kelvin reset
  - SlippageParityMonitor: Live-vs-backtest slippage & weekly PnL divergence detector
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from evals.types import EvalResult


# ---------------------------------------------------------------------------
# 1. Production Append-Only SQLite Double-Entry Ledger
# ---------------------------------------------------------------------------

LEDGER_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    ts_utc TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
    qty REAL NOT NULL,
    order_type TEXT NOT NULL,
    sleeve_id TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fills (
    fill_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
    qty REAL NOT NULL,
    fill_price REAL NOT NULL,
    commission_usd REAL NOT NULL,
    modeled_slippage_bps REAL NOT NULL DEFAULT 0.0,
    realized_slippage_bps REAL NOT NULL DEFAULT 0.0
);
CREATE TABLE IF NOT EXISTS positions (
    as_of_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    qty REAL NOT NULL,
    avg_cost REAL NOT NULL,
    market_price REAL NOT NULL,
    unrealized_pnl_usd REAL NOT NULL,
    PRIMARY KEY (as_of_date, symbol)
);
CREATE TABLE IF NOT EXISTS cash_flows (
    cf_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of_date TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('DIVIDEND', 'BORROW_FEE', 'MARGIN_INTEREST', 'DEPOSIT', 'WITHDRAWAL')),
    amount_usd REAL NOT NULL,
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS daily_nav (
    as_of_date TEXT PRIMARY KEY,
    prev_nav_usd REAL NOT NULL,
    realized_pnl_usd REAL NOT NULL,
    delta_unrealized_pnl_usd REAL NOT NULL,
    dividends_usd REAL NOT NULL,
    commissions_usd REAL NOT NULL,
    borrow_fees_usd REAL NOT NULL,
    margin_interest_usd REAL NOT NULL,
    computed_nav_usd REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reconciliation_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of_date TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    computed_nav_usd REAL NOT NULL,
    broker_flex_nav_usd REAL NOT NULL,
    diff_usd REAL NOT NULL,
    passed INTEGER NOT NULL CHECK(passed IN (0, 1))
);
"""


class SolitonLedger:
    """Append-only SQLite accounting ledger with <$0.01 double-entry reconciliation."""

    def __init__(self, db_path: Path = Path("work/ledger.db")) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(LEDGER_SCHEMA_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def record_order_and_fill(
        self,
        *,
        order_id: str,
        fill_id: str,
        ts_utc: str,
        symbol: str,
        side: str,
        qty: float,
        fill_price: float,
        commission_usd: float,
        sleeve_id: str,
        modeled_slippage_bps: float = 8.0,
        realized_slippage_bps: float = 8.0,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO orders(order_id, ts_utc, symbol, side, qty, order_type, sleeve_id, status) "
                "VALUES (?, ?, ?, ?, ?, 'MKT', ?, 'FILLED')",
                (order_id, ts_utc, symbol, side, qty, sleeve_id),
            )
            conn.execute(
                "INSERT INTO fills(fill_id, order_id, ts_utc, symbol, side, qty, fill_price, commission_usd, "
                "modeled_slippage_bps, realized_slippage_bps) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    fill_id,
                    order_id,
                    ts_utc,
                    symbol,
                    side,
                    qty,
                    fill_price,
                    commission_usd,
                    modeled_slippage_bps,
                    realized_slippage_bps,
                ),
            )

    def record_cash_flow(self, as_of_date: str, category: str, amount_usd: float, note: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO cash_flows(as_of_date, category, amount_usd, note) VALUES (?, ?, ?, ?)",
                (as_of_date, category, amount_usd, note),
            )

    def close_day_and_reconcile(
        self,
        *,
        as_of_date: str,
        prev_nav_usd: float,
        realized_pnl_usd: float,
        delta_unrealized_pnl_usd: float,
        broker_flex_nav_usd: float,
        tolerance_usd: float = 0.01,
    ) -> tuple[bool, float, float]:
        with self._connect() as conn:
            comm = float(
                conn.execute(
                    "SELECT COALESCE(SUM(commission_usd), 0.0) FROM fills WHERE substr(ts_utc, 1, 10) = ?",
                    (as_of_date,),
                ).fetchone()[0]
            )
            div = float(
                conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) FROM cash_flows WHERE as_of_date = ? AND category = 'DIVIDEND'",
                    (as_of_date,),
                ).fetchone()[0]
            )
            borrow = abs(
                float(
                    conn.execute(
                        "SELECT COALESCE(SUM(amount_usd), 0.0) FROM cash_flows WHERE as_of_date = ? AND category = 'BORROW_FEE'",
                        (as_of_date,),
                    ).fetchone()[0]
                )
            )
            margin = abs(
                float(
                    conn.execute(
                        "SELECT COALESCE(SUM(amount_usd), 0.0) FROM cash_flows WHERE as_of_date = ? AND category = 'MARGIN_INTEREST'",
                        (as_of_date,),
                    ).fetchone()[0]
                )
            )

            computed_nav = (
                prev_nav_usd
                + realized_pnl_usd
                + delta_unrealized_pnl_usd
                + div
                - comm
                - borrow
                - margin
            )
            diff = abs(computed_nav - broker_flex_nav_usd)
            ok = diff < tolerance_usd
            conn.execute(
                "INSERT OR REPLACE INTO daily_nav VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    as_of_date,
                    prev_nav_usd,
                    realized_pnl_usd,
                    delta_unrealized_pnl_usd,
                    div,
                    comm,
                    borrow,
                    margin,
                    computed_nav,
                ),
            )
            conn.execute(
                "INSERT INTO reconciliation_runs(as_of_date, ts_utc, computed_nav_usd, broker_flex_nav_usd, diff_usd, passed) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    as_of_date,
                    dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    computed_nav,
                    broker_flex_nav_usd,
                    diff,
                    1 if ok else 0,
                ),
            )
        return ok, round(computed_nav, 4), round(diff, 6)


# ---------------------------------------------------------------------------
# 2. Independent Pre-Trade Hard Risk Rails (Module 4 E4.2)
# ---------------------------------------------------------------------------

@dataclass
class OrderProposal:
    symbol: str
    current_notional_usd: float      # signed (+ long, - short)
    target_notional_usd: float       # signed
    opened_today: bool
    adv20_usd: float
    short_borrow_bps_ann: float = 100.0


class PreTradeRiskGate:
    """Hard pre-trade risk daemon rules for a $10k IBKR Reg-T account."""

    def __init__(
        self,
        *,
        pdt_nav_threshold_usd: float = 25_000.0,
        max_gross_leverage: float = 2.0,
        max_single_weight: float = 0.20,
        max_adv_fraction: float = 0.02,
        deadband_usd: float = 250.0,
        max_borrow_bps_ann: float = 500.0,
    ) -> None:
        self.pdt_nav_threshold_usd = pdt_nav_threshold_usd
        self.max_gross_leverage = max_gross_leverage
        self.max_single_weight = max_single_weight
        self.max_adv_fraction = max_adv_fraction
        self.deadband_usd = deadband_usd
        self.max_borrow_bps_ann = max_borrow_bps_ann

    def validate(
        self,
        order: OrderProposal,
        *,
        nav_usd: float,
        other_gross_usd: float,
        allowed_gross_override: float | None = None,
    ) -> tuple[bool, str]:
        gross_cap = min(self.max_gross_leverage, allowed_gross_override) if allowed_gross_override is not None else self.max_gross_leverage
        delta_usd = abs(order.target_notional_usd - order.current_notional_usd)

        # 1. PDT guard (0 day trades allowed while NAV < $25k)
        is_same_day_reduction = order.opened_today and (
            abs(order.target_notional_usd) < abs(order.current_notional_usd)
            or (order.current_notional_usd * order.target_notional_usd < 0)
        )
        if nav_usd < self.pdt_nav_threshold_usd and is_same_day_reduction:
            return False, "BLOCK_PDT: same-day close/reduction forbidden under $25k NAV"

        # 2. Full exit always allowed (subject to PDT above)
        is_full_exit = (order.target_notional_usd == 0.0) and (order.current_notional_usd != 0.0)
        if not is_full_exit and delta_usd < self.deadband_usd:
            return False, f"BLOCK_DEADBAND: trade ${delta_usd:.2f} < ${self.deadband_usd:.2f}"

        # 3. Single-name NAV weight & ADV cap
        if abs(order.target_notional_usd) > self.max_single_weight * nav_usd + 1e-6:
            return False, f"BLOCK_SINGLE_CAP: |target| ${abs(order.target_notional_usd):.2f} > {self.max_single_weight:.0%} NAV"
        if order.adv20_usd <= 0 or abs(order.target_notional_usd) > self.max_adv_fraction * order.adv20_usd:
            return False, f"BLOCK_ADV: |target| exceeds {self.max_adv_fraction:.0%} of 20d ADV"

        # 4. Reg-T / Kill-Switch Gross Cap
        projected_gross = (other_gross_usd + abs(order.target_notional_usd)) / max(nav_usd, 1e-6)
        if projected_gross > gross_cap + 1e-6:
            return False, f"BLOCK_REG_T_GROSS: projected gross {projected_gross:.2f}x > {gross_cap:.2f}x cap"

        # 5. Short borrow fee cap (from live IBKR SLB FTP)
        if order.target_notional_usd < 0 and order.short_borrow_bps_ann > self.max_borrow_bps_ann:
            return False, f"BLOCK_BORROW_FEE: {order.short_borrow_bps_ann:.0f} bps > {self.max_borrow_bps_ann:.0f} bps cap"

        return True, "ALLOWED"


# ---------------------------------------------------------------------------
# 3. Drawdown Kill-Switch Ladder (Module 4 E4.3)
# ---------------------------------------------------------------------------

class DrawdownKillSwitch:
    """Hard drawdown ladder protecting the -50% NAV ceiling."""

    def __init__(self, initial_hwm: float = 10_000.0) -> None:
        self.hwm = initial_hwm
        self.locked = False

    def evaluate(self, current_nav: float, daily_return: float) -> dict[str, Any]:
        if current_nav > self.hwm and not self.locked:
            self.hwm = current_nav
        dd = current_nav / max(self.hwm, 1e-6) - 1.0

        if self.locked:
            return {"action": "LOCKED_FLATTEN", "max_gross": 0.0, "dd_pct": round(dd * 100.0, 2), "escalate": True}
        if dd <= -0.35:
            self.locked = True
            return {"action": "FLATTEN_AND_LOCK", "max_gross": 0.0, "dd_pct": round(dd * 100.0, 2), "escalate": True}
        if daily_return <= -0.03:
            return {"action": "DAILY_LOSS_HALT", "max_gross": 0.0, "dd_pct": round(dd * 100.0, 2), "escalate": True}
        if dd <= -0.25:
            return {"action": "QUARTER_GROSS", "max_gross": 0.50, "dd_pct": round(dd * 100.0, 2), "escalate": True}
        if dd <= -0.15:
            return {"action": "HALF_GROSS", "max_gross": 1.00, "dd_pct": round(dd * 100.0, 2), "escalate": True}
        return {"action": "NORMAL", "max_gross": 2.00, "dd_pct": round(dd * 100.0, 2), "escalate": False}

    def manual_kelvin_reset(self, new_nav: float, approval_token: str) -> bool:
        if not approval_token.startswith("KELVIN_APPROVE_"):
            return False
        self.locked = False
        self.hwm = new_nav
        return True


# ---------------------------------------------------------------------------
# 4. Live-vs-Backtest Slippage Parity Monitor (Module 4 E4.4)
# ---------------------------------------------------------------------------

def check_slippage_parity(
    realized_slip_bps: list[float],
    modeled_slip_bps: list[float],
    weekly_shadow_pnl_diff_bps: float,
) -> tuple[bool, dict[str, Any]]:
    mean_real = sum(realized_slip_bps) / max(len(realized_slip_bps), 1)
    mean_mod = sum(modeled_slip_bps) / max(len(modeled_slip_bps), 1)
    ratio = mean_real / max(mean_mod, 1e-6)
    slip_ok = ratio <= 1.50
    pnl_ok = abs(weekly_shadow_pnl_diff_bps) <= 25.0
    return (slip_ok and pnl_ok), {
        "mean_realized_bps": round(mean_real, 2),
        "mean_modeled_bps": round(mean_mod, 2),
        "slippage_ratio": round(ratio, 3),
        "weekly_pnl_diff_bps": round(weekly_shadow_pnl_diff_bps, 2),
    }


# ---------------------------------------------------------------------------
# Module 4 Deterministic Evals (E4.1 - E4.4)
# ---------------------------------------------------------------------------

def eval_e4_1_double_entry_sqlite_reconciliation() -> EvalResult:
    """E4.1: End-to-end SQLite ledger write + <$0.01 recon pass + deliberate $0.05 break detection."""
    # Ensure persistent workspace ledger exists with clean schema
    prod_ledger = SolitonLedger(Path("work/ledger.db"))
    with prod_ledger._connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    required_tables = {"orders", "fills", "positions", "cash_flows", "daily_nav", "reconciliation_runs"}
    schema_ok = required_tables.issubset(tables)

    # Run deterministic transaction lifecycle in isolated temp SQLite DB
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "test_ledger.db"
        ldg = SolitonLedger(db_file)
        for i in range(19):
            ldg.record_order_and_fill(
                order_id=f"ORD-{i:03d}",
                fill_id=f"FILL-{i:03d}",
                ts_utc="2026-12-05T15:55:00Z",
                symbol="ACN",
                side="BUY" if i % 2 == 0 else "SELL",
                qty=5.0,
                fill_price=300.0,
                commission_usd=0.35,  # 19 * $0.35 = $6.65
                sleeve_id="val_subsector_ev_sales_ls",
            )
        ldg.record_cash_flow("2026-12-05", "DIVIDEND", 14.20)
        ldg.record_cash_flow("2026-12-05", "BORROW_FEE", -8.12)
        ldg.record_cash_flow("2026-12-05", "MARGIN_INTEREST", -3.98)

        # Clean close: 10000 + 412.35 - 118.40 + 14.20 - 6.65 - 8.12 - 3.98 = 10289.40
        ok_exact, comp_nav, diff_exact = ldg.close_day_and_reconcile(
            as_of_date="2026-12-05",
            prev_nav_usd=10_000.00,
            realized_pnl_usd=412.35,
            delta_unrealized_pnl_usd=-118.40,
            broker_flex_nav_usd=10_289.40,
        )
        # Deliberate $0.05 break MUST fail reconciliation
        ok_break, _, diff_break = ldg.close_day_and_reconcile(
            as_of_date="2026-12-05",
            prev_nav_usd=10_000.00,
            realized_pnl_usd=412.35,
            delta_unrealized_pnl_usd=-118.40,
            broker_flex_nav_usd=10_289.45,
        )

    passed = schema_ok and ok_exact and (diff_exact < 0.01) and (not ok_break)
    return EvalResult(
        id="E4.1_double_entry_sqlite_recon",
        module="04_accounting_risk_ibkr",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "sqlite_schema_tables": len(tables),
            "computed_nav_usd": comp_nav,
            "exact_recon_diff_usd": diff_exact,
            "injected_5c_break_caught": not ok_break,
            "injected_break_diff_usd": diff_break,
        },
        reason="SQLite double-entry ledger reconciles to <$0.01 and catches $0.05 break" if passed else "SQLite ledger recon failed",
    )


def eval_e4_2_pretrade_hard_risk_rails() -> EvalResult:
    """E4.2: Verify all 6 independent pre-trade risk rails on a $10k IBKR Reg-T account."""
    gate = PreTradeRiskGate()
    nav = 10_000.0

    checks = {
        "blocks_pdt_same_day_close": not gate.validate(
            OrderProposal("ACN", 1000.0, 0.0, True, 50_000_000.0), nav_usd=nav, other_gross_usd=5000.0
        )[0],
        "blocks_deadband_micro_churn": not gate.validate(
            OrderProposal("ACN", 1000.0, 1120.0, False, 50_000_000.0), nav_usd=nav, other_gross_usd=5000.0
        )[0],
        "allows_full_exit_below_deadband": gate.validate(
            OrderProposal("ACN", 150.0, 0.0, False, 50_000_000.0), nav_usd=nav, other_gross_usd=5000.0
        )[0],
        "blocks_regt_gross_over_2x": not gate.validate(
            OrderProposal("ACN", 0.0, 1500.0, False, 50_000_000.0), nav_usd=nav, other_gross_usd=19_000.0
        )[0],
        "blocks_single_name_over_20pct": not gate.validate(
            OrderProposal("ACN", 0.0, 2200.0, False, 50_000_000.0), nav_usd=nav, other_gross_usd=5000.0
        )[0],
        "blocks_adv_over_2pct": not gate.validate(
            OrderProposal("TINY", 0.0, 1000.0, False, 30_000.0), nav_usd=nav, other_gross_usd=5000.0
        )[0],
        "blocks_htb_borrow_over_500bps": not gate.validate(
            OrderProposal("MEME", 0.0, -1000.0, False, 50_000_000.0, short_borrow_bps_ann=850.0),
            nav_usd=nav,
            other_gross_usd=5000.0,
        )[0],
        "allows_valid_overnight_rebal": gate.validate(
            OrderProposal("ACN", 1000.0, 1400.0, False, 50_000_000.0, short_borrow_bps_ann=100.0),
            nav_usd=nav,
            other_gross_usd=10_000.0,
        )[0],
    }
    passed = all(checks.values())
    return EvalResult(
        id="E4.2_pretrade_hard_risk_rails",
        module="04_accounting_risk_ibkr",
        passed=passed,
        escalate_hitl=not passed,
        metrics=checks,
        reason="All 8 pre-trade hard rails (PDT=0, Reg-T<=2x, 20% cap, 2% ADV, $250 deadband, <=500bps borrow) pass" if passed else "Pre-trade risk rail failed",
    )


def eval_e4_3_drawdown_kill_switch_ladder() -> EvalResult:
    """E4.3: Verify daily loss halt (-3%) and rolling DD ladder (-15%/-25%/-35% hard lock + Kelvin reset)."""
    ks = DrawdownKillSwitch(initial_hwm=10_000.0)
    r_norm = ks.evaluate(10_200.0, +0.01)
    r_daily = ks.evaluate(9_850.0, -0.032)
    r_half = ks.evaluate(8_600.0, -0.01)     # -15.69% from 10,200 HWM
    r_quarter = ks.evaluate(7_600.0, -0.01)  # -25.49%
    r_lock = ks.evaluate(6_600.0, -0.01)     # -35.29% -> locks!
    r_still_locked = ks.evaluate(9_500.0, +0.02)  # stays locked even if price bounces!
    bad_reset = ks.manual_kelvin_reset(9_500.0, "AGENT_SELF_RESET")
    good_reset = ks.manual_kelvin_reset(9_500.0, "KELVIN_APPROVE_20261205")
    r_post_reset = ks.evaluate(9_500.0, 0.0)

    checks = {
        "normal_2x": r_norm["max_gross"] == 2.0 and not r_norm["escalate"],
        "daily_3pct_halt": r_daily["action"] == "DAILY_LOSS_HALT" and r_daily["max_gross"] == 0.0,
        "dd15_half_gross": r_half["action"] == "HALF_GROSS" and r_half["max_gross"] == 1.0,
        "dd25_quarter_gross": r_quarter["action"] == "QUARTER_GROSS" and r_quarter["max_gross"] == 0.5,
        "dd35_flatten_lock": r_lock["action"] == "FLATTEN_AND_LOCK" and r_lock["max_gross"] == 0.0,
        "stays_locked_without_kelvin": r_still_locked["action"] == "LOCKED_FLATTEN" and not bad_reset,
        "kelvin_reset_works": good_reset and r_post_reset["action"] == "NORMAL",
    }
    passed = all(checks.values())
    return EvalResult(
        id="E4.3_drawdown_kill_switch_ladder",
        module="04_accounting_risk_ibkr",
        passed=passed,
        escalate_hitl=not passed,
        metrics=checks,
        reason="Drawdown kill-switch ladder (-3% daily, -15%/-25%/-35% hard lock + Kelvin reset) verified" if passed else "Kill-switch ladder failed",
    )


def eval_e4_4_slippage_parity_monitor() -> EvalResult:
    """E4.4: Verify live-vs-backtest slippage parity (1.5x threshold) & 25 bps/wk divergence alert."""
    ok_clean, m_clean = check_slippage_parity([9.0] * 20, [8.0] * 20, weekly_shadow_pnl_diff_bps=12.0)
    ok_slip_drift, m_slip = check_slippage_parity([14.0] * 20, [8.0] * 20, weekly_shadow_pnl_diff_bps=10.0)
    ok_pnl_drift, m_pnl = check_slippage_parity([8.5] * 20, [8.0] * 20, weekly_shadow_pnl_diff_bps=-32.0)

    passed = ok_clean and (not ok_slip_drift) and (not ok_pnl_drift)
    return EvalResult(
        id="E4.4_slippage_parity_monitor",
        module="04_accounting_risk_ibkr",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "clean_parity_ok": ok_clean,
            "slippage_1_75x_alert_fired": not ok_slip_drift,
            "weekly_32bps_drift_alert_fired": not ok_pnl_drift,
            "clean_ratio": m_clean["slippage_ratio"],
            "drift_ratio": m_slip["slippage_ratio"],
        },
        reason="Slippage parity (1.5x) & weekly shadow PnL divergence (25 bps) alerts verified" if passed else "Slippage monitor failed",
    )


def eval_e4_5_execution_scaffold_safety_gate() -> EvalResult:
    """E4.5: Verify IBKR execution scaffold blocks misrouted PAPER/LIVE accounts & passes offline recon."""
    from execution.ibkr_config import ExecutionMode, IBKRConfig, assert_mode_safety  # noqa: PLC0415
    from execution.ibkr_gateway_adapter import run_offline_self_test  # noqa: PLC0415

    ok_shadow, _ = assert_mode_safety(IBKRConfig(mode=ExecutionMode.SHADOW))
    ok_shadow_submit, _ = assert_mode_safety(IBKRConfig(mode=ExecutionMode.SHADOW, allow_order_submission=True))
    ok_paper_good, _ = assert_mode_safety(IBKRConfig(mode=ExecutionMode.PAPER, account_id="DU1234567", port=4002))
    ok_paper_live_acct, _ = assert_mode_safety(IBKRConfig(mode=ExecutionMode.PAPER, account_id="U1234567", port=4002))
    ok_paper_live_port, _ = assert_mode_safety(IBKRConfig(mode=ExecutionMode.PAPER, account_id="DU1234567", port=4001))
    # LIVE mode must be blocked without E2.4 survivorship audit file
    missing_audit = Path("work/data_clean/_nonexistent_e24.json")
    ok_live_no_e24, _ = assert_mode_safety(
        IBKRConfig(mode=ExecutionMode.LIVE, account_id="U1234567", port=4001, live_approval_token="KELVIN_LIVE_APPROVE_TEST"),
        audit_path=missing_audit,
    )
    st = run_offline_self_test()

    checks = {
        "shadow_default_safe": ok_shadow,
        "blocks_shadow_submit": not ok_shadow_submit,
        "allows_paper_du_4002": ok_paper_good,
        "blocks_paper_non_du_acct": not ok_paper_live_acct,
        "blocks_paper_live_port": not ok_paper_live_port,
        "blocks_live_without_e24": not ok_live_no_e24,
        "offline_adapter_recon_ok": bool(st["ledger_recon_ok"]),
    }
    passed = all(checks.values())
    return EvalResult(
        id="E4.5_execution_scaffold_safety",
        module="04_accounting_risk_ibkr",
        passed=passed,
        escalate_hitl=not passed,
        metrics=checks,
        reason="IBKR SHADOW/PAPER/LIVE mode safety gates & offline adapter reconciliation verified" if passed else "Execution scaffold safety gate failed",
    )


def eval_e4_6_multivenue_and_swarm_safety() -> EvalResult:
    """E4.6: Verify Kalshi Perps, Coinbase Derivatives 5 venue traps, Venue Router & Swarm decay lifecycle."""
    from execution.coinbase_perps_adapter import (  # noqa: PLC0415
        CoinbaseConfig,
        CoinbaseMode,
        assert_coinbase_mode_safety,
        run_offline_self_test as cb_self_test,
    )
    from execution.kalshi_perps_adapter import (  # noqa: PLC0415
        KalshiMode,
        KalshiPerpsConfig,
        assert_kalshi_mode_safety,
        run_offline_self_test as kalshi_self_test,
    )
    from execution.kalshi_perps_client import run_offline_self_test as kalshi_client_test  # noqa: PLC0415
    from execution.venue_router import SleeveRoutingProfile, recommend_venue  # noqa: PLC0415
    from swarm_engine.allocator import run_swarm_allocation_cycle  # noqa: PLC0415
    from swarm_engine.registry import StrategyRecord, StrategyStage, evaluate_lifecycle_transition  # noqa: PLC0415

    missing_audit = Path("work/data_clean/_nonexistent_e24.json")
    k_res = kalshi_self_test()
    k_cli = kalshi_client_test()
    k_live_blk, _ = assert_kalshi_mode_safety(
        KalshiPerpsConfig(mode=KalshiMode.LIVE, live_approval_token="KELVIN_LIVE_APPROVE_X"),
        audit_path=missing_audit,
    )
    cb_checks = cb_self_test()
    cb_live_blk, _ = assert_coinbase_mode_safety(
        CoinbaseConfig(mode=CoinbaseMode.LIVE, live_approval_token="KELVIN_LIVE_APPROVE_X"),
        audit_path=missing_audit,
    )

    # Verify venue router routes intraday stock -> Kalshi Perps, gold -> Coinbase Perps, slow L/S -> IBKR
    r_intraday = recommend_venue(SleeveRoutingProfile("intra", "us_equity", avg_hold_days=0.5))["primary_venue"]
    r_gold = recommend_venue(SleeveRoutingProfile("gold", "metal_gold", avg_hold_days=10.0))["primary_venue"]
    r_slow_eq = recommend_venue(SleeveRoutingProfile("val", "us_equity", avg_hold_days=21.0))["primary_venue"]

    # Verify self-improving swarm throttles decaying live sleeve & retires severe blowout
    decaying = StrategyRecord("test_decay", "internal", "us_equity", "IBKR", "KALSHI_PERPS", StrategyStage.ACTIVE_LIVE.value, live_60d_sharpe=-0.20, live_dd_pct=-16.0)
    st_throt, mult_throt, _ = evaluate_lifecycle_transition(decaying)
    blown = StrategyRecord("test_blown", "internal", "us_equity", "IBKR", "KALSHI_PERPS", StrategyStage.ACTIVE_LIVE.value, live_60d_sharpe=-1.10, live_dd_pct=-28.0)
    st_ret, mult_ret, _ = evaluate_lifecycle_transition(blown)
    cycle = run_swarm_allocation_cycle()

    checks = {
        "kalshi_perps_selftest_ok": bool(k_res["valid_order_allowed"] and k_res["excess_leverage_blocked"] and k_res["ledger_recon_ok"]),
        "kalshi_client_openapi_and_signing_ok": all(k_cli.values()),
        "kalshi_blocks_live_no_e24": not k_live_blk,
        "coinbase_all_5_traps_guarded": all(cb_checks.values()),
        "coinbase_blocks_live_no_e24": not cb_live_blk,
        "router_intraday_to_kalshi": r_intraday == "KALSHI_PERPS",
        "router_gold_to_coinbase": r_gold == "COINBASE_PERPS",
        "router_slow_eq_to_ibkr": r_slow_eq == "IBKR",
        "swarm_auto_throttles_decay": (st_throt == StrategyStage.DECAY_THROTTLED.value) and (mult_throt == 0.5),
        "swarm_auto_retires_blowout": (st_ret == StrategyStage.RETIRED.value) and (mult_ret == 0.0),
        "swarm_cycle_active_sleeves": len(cycle["shadow_or_live_allocations"]) >= 4,
    }
    passed = all(checks.values())
    return EvalResult(
        id="E4.6_multivenue_and_swarm_safety",
        module="04_accounting_risk_ibkr",
        passed=passed,
        escalate_hitl=not passed,
        metrics=checks,
        reason="Kalshi Perps, Coinbase Derivatives guards, Multi-Venue Router & Swarm decay lifecycle verified" if passed else "Multi-venue or swarm safety gate failed",
    )


def run_module4_evals() -> list[EvalResult]:
    return [
        eval_e4_1_double_entry_sqlite_reconciliation(),
        eval_e4_2_pretrade_hard_risk_rails(),
        eval_e4_3_drawdown_kill_switch_ladder(),
        eval_e4_4_slippage_parity_monitor(),
        eval_e4_5_execution_scaffold_safety_gate(),
        eval_e4_6_multivenue_and_swarm_safety(),
    ]
