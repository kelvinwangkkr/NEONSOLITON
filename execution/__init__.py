"""SOLITON IBKR Paper & Live Execution Scaffold (Shadow-Safe by Default).

Implements Module 4 of strategies/reports/04_eval_architecture.md:
  - Default mode is SHADOW (read-only recommendation blotter; zero broker connection or order routing).
  - PAPER mode connects via `ib_async` strictly to an IBKR Paper account (`DU*`, IB Gateway port 4002
    or TWS port 7497) for 4-6 week Stage 2 parity testing.
  - LIVE mode (`$10k` official IBKR account) is hard-blocked unless ALL three hold:
      1. `E2.4_survivorship_audit` has certified survivor-free Databento validation (`production_promotion_allowed=True`),
      2. Kelvin supplies an explicit live approval token (`KELVIN_LIVE_APPROVE_*`), and
      3. Every order passes `PreTradeRiskGate` (`E4.2`) + `DrawdownKillSwitch` (`E4.3`) + live SLB borrow check.
"""

from execution.ibkr_config import ExecutionMode, IBKRConfig, assert_mode_safety
from execution.ibkr_gateway_adapter import (
    IBKRGatewayAdapter,
    MockIBKRAdapter,
    stage_rebalance_orders,
)

__all__ = [
    "ExecutionMode",
    "IBKRConfig",
    "assert_mode_safety",
    "IBKRGatewayAdapter",
    "MockIBKRAdapter",
    "stage_rebalance_orders",
]
