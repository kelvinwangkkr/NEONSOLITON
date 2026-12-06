"""Persistent Autonomous Strategy Registry & Self-Improving Promotion/Decay Engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SEED_REGISTRY_PATH = ROOT / "swarm_engine/seed_registry.json"
LIVE_REGISTRY_PATH = ROOT / "work/swarm/registry.json"


class StrategyStage(str, Enum):
    IDEA = "IDEA"
    PREREGISTERED = "PREREGISTERED"
    BACKTEST_PASS = "BACKTEST_PASS"
    PAPER_SHADOW = "PAPER_SHADOW"
    ACTIVE_LIVE = "ACTIVE_LIVE"
    DECAY_THROTTLED = "DECAY_THROTTLED"
    RETIRED = "RETIRED"


@dataclass
class StrategyRecord:
    strategy_id: str
    origin: str                         # "internal" or "wiki_inspired"
    asset_class: str
    primary_venue: str
    backup_venue: str
    stage: str
    is_sharpe: float | None = None
    oos_sharpe: float | None = None
    oos_2x_sharpe: float | None = None
    oos_max_dd_pct: float | None = None
    max_corr_with_book: float | None = None
    e31_leakage_diff: float | None = None
    paper_days_clean: int = 0
    paper_rolling_sharpe: float | None = None
    realized_vs_modeled_slippage: float | None = None
    live_60d_sharpe: float | None = None
    live_dd_pct: float | None = None
    risk_multiplier: float = 1.0
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_or_init_registry(path: Path = LIVE_REGISTRY_PATH) -> list[StrategyRecord]:
    src = path if path.exists() else SEED_REGISTRY_PATH
    data = json.loads(src.read_text(encoding="utf-8"))
    records = [StrategyRecord(**{k: v for k, v in item.items() if k in StrategyRecord.__dataclass_fields__}) for item in data["strategies"]]
    if not path.exists():
        save_registry(records, path)
    return records


def save_registry(records: list[StrategyRecord], path: Path = LIVE_REGISTRY_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": "1.0", "strategies": [r.to_dict() for r in records]}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def evaluate_lifecycle_transition(
    rec: StrategyRecord,
    *,
    e24_survivor_free_certified: bool = False,
    kelvin_live_approved: bool = False,
) -> tuple[str, float, str]:
    """Deterministic self-improving lifecycle transition & risk-multiplier rule.

    Returns (new_stage, new_risk_multiplier, reason).
    """
    st = StrategyStage(rec.stage)

    # 1. Promotion from PREREGISTERED -> BACKTEST_PASS (strict E3.1-E3.4 gate)
    if st == StrategyStage.PREREGISTERED:
        if (
            rec.e31_leakage_diff == 0.0
            and (rec.is_sharpe or -9.0) >= 0.30
            and (rec.oos_sharpe or -9.0) >= 0.65
            and (rec.oos_2x_sharpe or -9.0) >= 0.35
            and (rec.max_corr_with_book if rec.max_corr_with_book is not None else 1.0) < 0.35
        ):
            return StrategyStage.BACKTEST_PASS.value, 0.0, "Passed E3.1-E3.4 backtest gates"
        return StrategyStage.RETIRED.value, 0.0, "Failed backtest gate -> retired to wiki graveyard"

    # 2. Promotion from BACKTEST_PASS -> PAPER_SHADOW (allowed immediately for Stage 2 Paper/Demo)
    if st == StrategyStage.BACKTEST_PASS:
        if rec.e31_leakage_diff == 0.0 and (rec.oos_2x_sharpe or 0.0) >= 0.35:
            return StrategyStage.PAPER_SHADOW.value, 0.0, "Ready for Stage 2 IBKR Paper / Kalshi Demo forward test"
        return st.value, 0.0, "Held at BACKTEST_PASS pending E3.1/2x-cost check"

    # 3. Promotion from PAPER_SHADOW -> ACTIVE_LIVE (requires 20+ clean days, parity, E2.4 & Kelvin sign-off)
    if st == StrategyStage.PAPER_SHADOW:
        slip_ok = (rec.realized_vs_modeled_slippage is not None) and (rec.realized_vs_modeled_slippage <= 1.50)
        sr_ok = (rec.paper_rolling_sharpe is not None) and (rec.paper_rolling_sharpe >= 0.30)
        if rec.paper_days_clean >= 20 and slip_ok and sr_ok and e24_survivor_free_certified and kelvin_live_approved:
            return StrategyStage.ACTIVE_LIVE.value, 1.0, "Passed 20+ day parity, E2.4 & Kelvin approval -> ACTIVE_LIVE"
        if (rec.realized_vs_modeled_slippage or 0.0) > 2.0 or (rec.paper_rolling_sharpe is not None and rec.paper_rolling_sharpe < -1.0 and rec.paper_days_clean >= 20):
            return StrategyStage.RETIRED.value, 0.0, "Failed Stage 2 forward parity -> retired & logged to eval regression queue"
        return st.value, 0.0, "Continuing Stage 2 forward parity / awaiting E2.4 & Kelvin approval"

    # 4. Self-improving decay monitoring on ACTIVE_LIVE
    if st == StrategyStage.ACTIVE_LIVE:
        if (rec.live_dd_pct is not None and rec.live_dd_pct <= -25.0) or (rec.live_60d_sharpe is not None and rec.live_60d_sharpe <= -0.75):
            return StrategyStage.RETIRED.value, 0.0, "Severe live decay/DD -> auto-retired (weight=0)"
        if (
            (rec.live_dd_pct is not None and rec.live_dd_pct <= -15.0)
            or (rec.live_60d_sharpe is not None and rec.live_60d_sharpe < 0.0)
            or ((rec.realized_vs_modeled_slippage or 0.0) > 1.50)
        ):
            return StrategyStage.DECAY_THROTTLED.value, 0.5, "Live decay or slippage drift -> throttled to 0.5x risk"
        return StrategyStage.ACTIVE_LIVE.value, 1.0, "Healthy ACTIVE_LIVE"

    # 5. Recovery or retirement from DECAY_THROTTLED
    if st == StrategyStage.DECAY_THROTTLED:
        if (rec.live_dd_pct is not None and rec.live_dd_pct <= -25.0) or (rec.live_60d_sharpe is not None and rec.live_60d_sharpe <= -0.50):
            return StrategyStage.RETIRED.value, 0.0, "Continued decay while throttled -> RETIRED"
        if (rec.live_60d_sharpe is not None and rec.live_60d_sharpe >= 0.60) and ((rec.realized_vs_modeled_slippage or 1.0) <= 1.30):
            return StrategyStage.ACTIVE_LIVE.value, 1.0, "Recovered live Sharpe & slippage parity -> restored to 1.0x"
        return StrategyStage.DECAY_THROTTLED.value, 0.5, "Remaining throttled at 0.5x"

    return st.value, 0.0, f"Stage {st.value} unchanged"
