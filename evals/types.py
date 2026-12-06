"""Shared types and helpers for the SOLITON Eval Harness."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class EvalResult:
    id: str
    module: str
    passed: bool
    reason: str
    metrics: dict[str, Any] = field(default_factory=dict)
    severity: str = "hard"          # "hard" (blocks promotion/exit!=0) or "advisory" (logs/flags HITL)
    escalate_hitl: bool = False     # True if Kelvin HITL review is required

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
