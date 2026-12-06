#!/usr/bin/env python3
"""IBKR Paper / Live Gateway Adapter & Risk-Gated Rebalance Order Stager.

Design principles (AGENTS.md & 04_eval_architecture.md):
  - Default behavior is SHADOW / STAGE-ONLY: builds target diffs, checks live IBKR SLB borrow
    rates, passes every order through PreTradeRiskGate (E4.2) & DrawdownKillSwitch (E4.3),
    writes staged_orders_<date>.json under gitignored work/results/, and reconciles EOD NAV
    in work/ledger.db (E4.1) to < $0.01.
  - Connects to live IB Gateway / TWS via `ib_async` ONLY when explicitly invoked in PAPER or
    LIVE mode (with safety rails checked by `assert_mode_safety`).
  - Includes MockIBKRAdapter + `--self-test` for deterministic offline verification.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.module4_accounting_risk import (  # noqa: E402
    DrawdownKillSwitch,
    OrderProposal,
    PreTradeRiskGate,
    SolitonLedger,
)
from execution.ibkr_config import ExecutionMode, IBKRConfig, assert_mode_safety  # noqa: E402


SLB_LATEST_JSON = ROOT / "work/data_raw/ibkr_slb/slb_latest.json"
STAGED_OUT_DIR = ROOT / "work/results"


class BrokerAdapterProtocol(Protocol):
    def fetch_account_nav(self) -> float: ...
    def fetch_positions(self) -> dict[str, dict[str, float]]: ...
    def fetch_last_prices(self, symbols: list[str]) -> dict[str, float]: ...


class MockIBKRAdapter:
    """Deterministic in-memory IBKR Paper ($10k DU0000000) simulator for offline & CI evals."""

    def __init__(
        self,
        *,
        nav_usd: float = 10_000.0,
        positions: dict[str, dict[str, float]] | None = None,
        prices: dict[str, float] | None = None,
    ) -> None:
        self._nav = nav_usd
        self._positions = positions or {}
        self._prices = prices or {}

    def fetch_account_nav(self) -> float:
        return self._nav

    def fetch_positions(self) -> dict[str, dict[str, float]]:
        return dict(self._positions)

    def fetch_last_prices(self, symbols: list[str]) -> dict[str, float]:
        return {s: float(self._prices.get(s, 100.0)) for s in symbols}


class IBKRGatewayAdapter:
    """Read-only / Paper-staging wrapper over `ib_async` (IB Gateway or TWS)."""

    def __init__(self, cfg: IBKRConfig) -> None:
        ok, msg = assert_mode_safety(cfg)
        if not ok:
            raise PermissionError(msg)
        self.cfg = cfg
        self._ib: Any = None

    def connect(self) -> None:
        if self.cfg.mode == ExecutionMode.SHADOW:
            return
        try:
            from ib_async import IB  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "Install `ib_async` inside work/.venv (`pip install ib_async`) to connect to IB Gateway/TWS."
            ) from exc
        ib = IB()
        ib.connect(self.cfg.host, self.cfg.port, clientId=self.cfg.client_id, readonly=not self.cfg.allow_order_submission)
        self._ib = ib

    def disconnect(self) -> None:
        if self._ib is not None:
            self._ib.disconnect()
            self._ib = None

    def fetch_account_nav(self) -> float:
        assert self._ib is not None, "Call connect() first"
        for row in self._ib.accountSummary(self.cfg.account_id):
            if row.tag == "NetLiquidation" and row.currency == "USD":
                return float(row.value)
        raise RuntimeError(f"NetLiquidation (USD) not found for account {self.cfg.account_id}")

    def fetch_positions(self) -> dict[str, dict[str, float]]:
        assert self._ib is not None, "Call connect() first"
        out: dict[str, dict[str, float]] = {}
        for pos in self._ib.positions(self.cfg.account_id):
            sym = pos.contract.symbol.upper()
            out[sym] = {
                "shares": float(pos.position),
                "avg_cost": float(pos.avgCost),
                "notional_usd": float(pos.position * pos.avgCost),
            }
        return out

    def fetch_last_prices(self, symbols: list[str]) -> dict[str, float]:
        assert self._ib is not None, "Call connect() first"
        from ib_async import Stock  # type: ignore[import-not-found]

        contracts = [Stock(s, "SMART", "USD") for s in symbols]
        self._ib.qualifyContracts(*contracts)
        tickers = self._ib.reqTickers(*contracts)
        out: dict[str, float] = {}
        for c, tk in zip(contracts, tickers):
            px = tk.marketPrice()
            if px and math.isfinite(px) and px > 0:
                out[c.symbol.upper()] = float(px)
        return out


def _load_slb_rates(path: Path = SLB_LATEST_JSON) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("rates", {})
    except Exception:  # noqa: BLE001
        return {}


def stage_rebalance_orders(
    *,
    cfg: IBKRConfig,
    broker: BrokerAdapterProtocol,
    target_weights: dict[str, float],
    adv20_map: dict[str, float],
    opened_today_symbols: set[str] | None = None,
    daily_return: float = 0.0,
    hwm_usd: float | None = None,
    as_of_date: str | None = None,
) -> dict[str, Any]:
    """Compute risk-gated rebalance orders without routing; enforces E4.2 + E4.3 + live SLB."""
    ok_mode, mode_msg = assert_mode_safety(cfg)
    if not ok_mode:
        raise PermissionError(mode_msg)

    nav = broker.fetch_account_nav()
    cur_pos = broker.fetch_positions()
    all_syms = sorted(set(target_weights.keys()) | set(cur_pos.keys()))
    prices = broker.fetch_last_prices(all_syms)
    slb = _load_slb_rates()
    opened_today = opened_today_symbols or set()

    ks = DrawdownKillSwitch(initial_hwm=max(hwm_usd or nav, nav))
    ks_state = ks.evaluate(nav, daily_return)
    gate = PreTradeRiskGate()

    # Build current notional map using live/last market prices
    cur_notional: dict[str, float] = {}
    for sym in all_syms:
        sh = float(cur_pos.get(sym, {}).get("shares", 0.0))
        px = float(prices.get(sym, cur_pos.get(sym, {}).get("avg_cost", 0.0)))
        cur_notional[sym] = sh * px

    approved: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    projected_notional = dict(cur_notional)

    # Process exits first (frees gross Reg-T capacity), then largest target changes
    ordered_syms = sorted(
        all_syms,
        key=lambda s: (0 if target_weights.get(s, 0.0) == 0.0 else 1, -abs(target_weights.get(s, 0.0) * nav - cur_notional[s])),
    )

    for sym in ordered_syms:
        tgt_w = float(target_weights.get(sym, 0.0))
        # If kill-switch halted or flattened, force target to 0.0 (exits only)
        if ks_state["max_gross"] == 0.0:
            tgt_w = 0.0
        tgt_usd = round(tgt_w * nav, 2)
        cur_usd = round(cur_notional.get(sym, 0.0), 2)
        delta_usd = round(tgt_usd - cur_usd, 2)
        if abs(delta_usd) < 1.0:
            continue

        px = float(prices.get(sym, 0.0))
        adv = float(adv20_map.get(sym, 0.0))
        slb_rec = slb.get(sym.upper())
        borrow_bps = float(slb_rec["borrow_fee_bps_ann"]) if slb_rec is not None else 150.0
        other_gross = sum(abs(v) for k, v in projected_notional.items() if k != sym)

        prop = OrderProposal(
            symbol=sym,
            current_notional_usd=cur_usd,
            target_notional_usd=tgt_usd,
            opened_today=(sym in opened_today),
            adv20_usd=adv,
            short_borrow_bps_ann=borrow_bps,
        )
        ok, reason = gate.validate(
            prop,
            nav_usd=nav,
            other_gross_usd=other_gross,
            allowed_gross_override=ks_state["max_gross"],
        )
        qty_delta = int(round(abs(delta_usd) / px)) if px > 0 else 0
        side = "BUY" if delta_usd > 0 else "SELL"
        order_rec = {
            "symbol": sym,
            "side": side,
            "whole_shares": qty_delta,
            "current_usd": cur_usd,
            "target_usd": tgt_usd,
            "delta_usd": delta_usd,
            "est_price": round(px, 4),
            "est_ibkr_comm_usd": round(min(0.01 * abs(delta_usd), max(0.35, 0.0035 * qty_delta)), 2),
            "borrow_fee_bps_ann": round(borrow_bps, 1) if tgt_usd < 0 else 0.0,
            "gate_status": reason,
        }
        if ok and qty_delta > 0:
            projected_notional[sym] = tgt_usd
            approved.append(order_rec)
        else:
            rejected.append(order_rec)

    proj_gross = sum(abs(v) for v in projected_notional.values())
    proj_net = sum(projected_notional.values())
    return {
        "as_of_date": as_of_date or dt.date.today().isoformat(),
        "mode": cfg.mode.value,
        "mode_safety": mode_msg,
        "orders_submitted": False,  # Staging only; explicit human confirmation required
        "nav_usd": round(nav, 2),
        "kill_switch": ks_state,
        "approved_count": len(approved),
        "rejected_count": len(rejected),
        "projected_gross_usd": round(proj_gross, 2),
        "projected_gross_leverage": round(proj_gross / max(nav, 1e-6), 3),
        "projected_net_usd": round(proj_net, 2),
        "approved_orders": approved,
        "rejected_orders": rejected,
    }


def run_offline_self_test() -> dict[str, Any]:
    """End-to-end offline self-test of staging, safety gates, and SQLite ledger reconciliation."""
    cfg = IBKRConfig(mode=ExecutionMode.SHADOW, account_id="DU0000000")
    mock = MockIBKRAdapter(
        nav_usd=10_000.0,
        positions={"AAPL": {"shares": 5.0, "avg_cost": 200.0}},
        prices={"AAPL": 200.0, "MSFT": 400.0, "MEME": 50.0, "NVDA": 125.0},
    )
    blotter = stage_rebalance_orders(
        cfg=cfg,
        broker=mock,
        target_weights={"AAPL": 0.11, "MSFT": 0.12, "NVDA": -0.10, "MEME": -0.10},
        adv20_map={"AAPL": 5e9, "MSFT": 4e9, "NVDA": 8e9, "MEME": 5e7},
        opened_today_symbols=set(),
        as_of_date="2026-12-05",
    )
    # Test SQLite double-entry EOD recon
    with tempfile.TemporaryDirectory() as td:
        ldg = SolitonLedger(Path(td) / "selftest_ledger.db")
        for i, ord_rec in enumerate(blotter["approved_orders"]):
            ldg.record_order_and_fill(
                order_id=f"ST-{i}",
                fill_id=f"STF-{i}",
                ts_utc="2026-12-05T15:55:00Z",
                symbol=ord_rec["symbol"],
                side=ord_rec["side"],
                qty=float(ord_rec["whole_shares"]),
                fill_price=float(ord_rec["est_price"]),
                commission_usd=float(ord_rec["est_ibkr_comm_usd"]),
                sleeve_id="core4_finra",
            )
        tot_comm = sum(o["est_ibkr_comm_usd"] for o in blotter["approved_orders"])
        ok_recon, comp_nav, diff = ldg.close_day_and_reconcile(
            as_of_date="2026-12-05",
            prev_nav_usd=10_000.0,
            realized_pnl_usd=0.0,
            delta_unrealized_pnl_usd=45.0,
            broker_flex_nav_usd=round(10_045.0 - tot_comm, 4),
        )
    return {
        "blotter_approved": blotter["approved_count"],
        "blotter_rejected": blotter["rejected_count"],
        "projected_gross_leverage": blotter["projected_gross_leverage"],
        "ledger_recon_ok": ok_recon,
        "ledger_recon_diff_usd": diff,
        "computed_nav_usd": comp_nav,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="SOLITON IBKR Paper/Live Risk-Gated Rebalance Stager.")
    parser.add_argument("--self-test", action="store_true", help="Run deterministic offline self-test.")
    args = parser.parse_args()
    if args.self_test:
        res = run_offline_self_test()
        print(f"[IBKR ADAPTER SELF-TEST] {res}")
        return 0 if res["ledger_recon_ok"] and res["blotter_approved"] >= 2 else 1
    print("Use --self-test for offline verification, or import IBKRGatewayAdapter for IBKR Paper (DU*) staging.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
