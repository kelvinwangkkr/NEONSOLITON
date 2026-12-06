"""SOLITON Self-Improving Autonomous Strategy Swarm Engine.

Manages the full autonomous lifecycle of internal and wiki-inspired trading strategies
across IBKR, Kalshi Perps, and Coinbase Derivatives under immutable evals/ gates:
  IDEA -> PREREGISTERED -> BACKTEST_PASS -> PAPER_SHADOW -> ACTIVE_LIVE -> DECAY_THROTTLED -> RETIRED
"""

from swarm_engine.registry import StrategyRecord, StrategyStage, evaluate_lifecycle_transition, load_or_init_registry
from swarm_engine.allocator import run_swarm_allocation_cycle

__all__ = [
    "StrategyRecord",
    "StrategyStage",
    "evaluate_lifecycle_transition",
    "load_or_init_registry",
    "run_swarm_allocation_cycle",
]
