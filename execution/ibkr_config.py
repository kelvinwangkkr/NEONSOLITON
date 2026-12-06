"""Typed IBKR Execution Configuration & Hard Stage-Gate Enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EVAL_REPORT_V2 = ROOT / "work/results/eval_report_v2.json"
DATABENTO_AUDIT_JSON = ROOT / "work/data_clean/databento_equs_audit.json"


class ExecutionMode(str, Enum):
    SHADOW = "SHADOW"   # Stage 1: zero broker network calls, logs staged blotter only
    PAPER = "PAPER"     # Stage 2: IBKR Paper Gateway (port 4002 / TWS 7497), account MUST start with DU
    LIVE = "LIVE"       # Stage 3: Official IBKR account (port 4001 / TWS 7496), strictly gated


@dataclass(frozen=True)
class IBKRConfig:
    mode: ExecutionMode = ExecutionMode.SHADOW
    host: str = "127.0.0.1"
    port: int = 4002                  # 4002 = IB Gateway Paper, 7497 = TWS Paper, 4001 = IB Gateway Live
    client_id: int = 17
    account_id: str = "DU0000000"
    allow_order_submission: bool = False  # MUST stay False unless explicit CLI --submit + human sign-off
    live_approval_token: str = ""


def is_e24_survivorship_certified(audit_path: Path = DATABENTO_AUDIT_JSON) -> bool:
    """Return True iff Databento EQUS.MINI survivor-free audit verified 2021-2025 delistings > 0."""
    if not audit_path.exists():
        return False
    try:
        obj = json.loads(audit_path.read_text(encoding="utf-8"))
        return int(obj.get("delistings_2021_2025", 0)) > 0
    except Exception:  # noqa: BLE001
        return False


def assert_mode_safety(
    cfg: IBKRConfig,
    *,
    audit_path: Path = DATABENTO_AUDIT_JSON,
) -> tuple[bool, str]:
    """Hard safety gate preventing accidental live routing or uncertified promotion."""
    if cfg.mode == ExecutionMode.SHADOW:
        if cfg.allow_order_submission:
            return False, "BLOCK_SHADOW_SUBMIT: SHADOW mode can never submit orders"
        return True, "SHADOW_SAFE"

    if cfg.mode == ExecutionMode.PAPER:
        if not cfg.account_id.upper().startswith("DU"):
            return False, f"BLOCK_PAPER_NON_DU: PAPER mode requires a DU* paper account, got '{cfg.account_id}'"
        if cfg.port in (4001, 7496):
            return False, f"BLOCK_PAPER_LIVE_PORT: port {cfg.port} is a LIVE IBKR port, not Paper (4002/7497)"
        return True, f"PAPER_SAFE ({cfg.account_id} @ {cfg.host}:{cfg.port})"

    if cfg.mode == ExecutionMode.LIVE:
        if cfg.account_id.upper().startswith("DU"):
            return False, "BLOCK_LIVE_PAPER_ACCT: LIVE mode cannot target a DU* paper account"
        if not is_e24_survivorship_certified(audit_path):
            return False, "BLOCK_LIVE_E24_SURVIVORSHIP: Databento EQUS.MINI E2.4 survivor-free certification required before LIVE"
        if not cfg.live_approval_token.startswith("KELVIN_LIVE_APPROVE_"):
            return False, "BLOCK_LIVE_NO_KELVIN_TOKEN: Explicit Kelvin live promotion token required"
        return True, f"LIVE_AUTHORIZED ({cfg.account_id} @ {cfg.host}:{cfg.port})"

    return False, f"Unknown execution mode: {cfg.mode}"
