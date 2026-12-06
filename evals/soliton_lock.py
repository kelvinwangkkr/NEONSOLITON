#!/usr/bin/env python3
"""Unified Module 1 — E1.4: Immutable SHA-256 Lock & Verification Tool (`soliton_lock`).

Enforces strict immutability on `_FROZEN_` previews, catalyst paths, and scorecards:
  - `lock <file>` writes `<file>.sha256` JSON receipt and REFUSES to overwrite an
    existing lockfile (operator rulings/overrides must be separate dated addenda).
  - `verify <path>` verifies all `.sha256` lockfiles (and flags unlocked `_FROZEN_`
    files or tampered bytes).

Uses Python standard library only. Prints an explicit ASSUMPTIONS footer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def sha256_bytes(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def lockfile_for(target: Path) -> Path:
    return Path(f"{target}.sha256")


def lock_file(target: Path, *, locked_by: str = "soliton_lock") -> dict[str, Any]:
    """Create an immutable .sha256 lock receipt beside `target`. Refuses overwrite."""
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"Cannot lock missing file: {target}")
    lf = lockfile_for(target)
    if lf.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing lockfile {lf}. "
            "Record changes as a separate dated addendum rather than mutating a frozen record."
        )
    receipt = {
        "schema_version": 1,
        "filename": target.name,
        "sha256": sha256_bytes(target),
        "bytes": target.stat().st_size,
        "locked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "locked_by": locked_by,
    }
    lf.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def verify_path(target: Path, *, require_frozen_locks: bool = True) -> dict[str, Any]:
    """Verify SHA-256 integrity of a single file or recursively over a run directory."""
    checked = 0
    mismatches: list[str] = []
    missing_locks: list[str] = []

    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = [p for p in sorted(target.rglob("*")) if p.is_file()]
    else:
        return {
            "passed": False,
            "checked": 0,
            "mismatches": [f"Path not found: {target}"],
            "missing_locks": [],
        }

    for p in files:
        if p.name.endswith(".sha256"):
            continue
        lf = lockfile_for(p)
        is_frozen_named = "_FROZEN_" in p.name.upper() or p.parent.name.lower() == "frozen"
        if lf.exists():
            checked += 1
            try:
                rec = json.loads(lf.read_text(encoding="utf-8"))
                actual = sha256_bytes(p)
                if actual != rec.get("sha256"):
                    mismatches.append(f"{p.name}: expected {rec.get('sha256', '')[:12]}.. got {actual[:12]}..")
            except Exception as exc:  # noqa: BLE001
                mismatches.append(f"{p.name}: corrupt lockfile ({exc})")
        elif require_frozen_locks and is_frozen_named and p.suffix.lower() in (".md", ".json", ".csv"):
            missing_locks.append(p.name)

    passed = (len(mismatches) == 0) and (len(missing_locks) == 0)
    return {
        "passed": passed,
        "checked": checked,
        "mismatches": mismatches,
        "missing_locks": missing_locks,
        "assumptions": [
            f"require_frozen_locks={require_frozen_locks}",
            "Lock receipts are sidecar .sha256 JSON files; existing locks are never overwritten",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Immutable SHA-256 lock and verifier for SOLITON frozen artifacts.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lock = sub.add_parser("lock", help="Create a .sha256 lock receipt for a file.")
    p_lock.add_argument("path", type=Path)
    p_lock.add_argument("--by", default="soliton_lock")

    p_ver = sub.add_parser("verify", help="Verify lock receipts on a file or run directory.")
    p_ver.add_argument("path", type=Path)
    p_ver.add_argument("--allow-unlocked-frozen", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "lock":
        try:
            rec = lock_file(args.path, locked_by=args.by)
            print(f"LOCKED: {args.path} | sha256={rec['sha256']}")
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    res = verify_path(args.path, require_frozen_locks=not args.allow_unlocked_frozen)
    print(json.dumps(res, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
