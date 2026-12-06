#!/usr/bin/env python3
"""One-Command Multi-Venue Setup & Read-Only Connectivity Verifier (IBKR, Kalshi Perps, Coinbase, Alpaca).

Safe by design:
  - Loads credentials strictly from gitignored `work/.env` (and/or OS environment variables).
  - NEVER prints secret values, private keys, or raw API tokens.
  - Performs strictly READ-ONLY probes (account balance/NAV, public perp markets, contract previews).
  - Zero orders are ever created, staged, or submitted by this script.

Usage:
  work\\.venv\\Scripts\\python.exe execution/venue_setup_check.py
  work\\.venv\\Scripts\\python.exe execution/venue_setup_check.py --init-env
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import shutil
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
ENV_TEMPLATE = ROOT / "execution/.env.example"
WORK_ENV = ROOT / "work/.env"
SECRETS_DIR = ROOT / "work/secrets"


def load_work_env(path: Path = WORK_ENV) -> int:
    """Minimal zero-dependency .env loader into os.environ (does not overwrite existing env vars)."""
    if not path.exists():
        return 0
    loaded = 0
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v
            loaded += 1
    return loaded


def init_work_env() -> None:
    WORK_ENV.parent.mkdir(parents=True, exist_ok=True)
    SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    if not WORK_ENV.exists():
        shutil.copyfile(ENV_TEMPLATE, WORK_ENV)
        print(f"[INIT] Created {WORK_ENV} from template (gitignored). Put private keys in {SECRETS_DIR}.")
    else:
        print(f"[INIT] {WORK_ENV} already exists (left untouched).")


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    s = socket.socket()
    s.settimeout(timeout)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()


def check_ibkr() -> dict[str, Any]:
    host = os.environ.get("IBKR_HOST", "127.0.0.1")
    port = int(os.environ.get("IBKR_PORT", "4002"))
    acct = os.environ.get("IBKR_ACCOUNT_ID", "DU0000000")
    client_id = int(os.environ.get("IBKR_CLIENT_ID", "17"))
    paper_4002 = _port_open(host, 4002)
    paper_7497 = _port_open(host, 7497)
    target_open = _port_open(host, port)

    if not target_open:
        return {
            "venue": "IBKR_PAPER",
            "status": "ACTION_NEEDED",
            "detail": f"Port {port} closed (4002={paper_4002}, 7497={paper_7497}). Start IB Gateway/TWS Paper and enable API socket.",
        }

    try:
        from ib_async import IB  # type: ignore[import-not-found]
    except ImportError:
        return {
            "venue": "IBKR_PAPER",
            "status": "SDK_MISSING",
            "detail": "Run with work\\.venv\\Scripts\\python.exe (ib_async installed there).",
        }

    ib = IB()
    try:
        ib.connect(host, port, clientId=client_id, readonly=True, timeout=4.0)
        accts = ib.managedAccounts()
        use_acct = acct if acct in accts else (accts[0] if accts else acct)
        nav = None
        for row in ib.accountSummary(use_acct):
            if row.tag == "NetLiquidation" and row.currency == "USD":
                nav = float(row.value)
                break
        n_pos = len(ib.positions(use_acct))
        return {
            "venue": "IBKR_PAPER",
            "status": "CONNECTED_OK",
            "detail": f"Account={use_acct} (DU_paper={use_acct.startswith('DU')}), NAV=${nav:,.2f}, positions={n_pos}" if nav is not None else f"Connected accounts={accts}, positions={n_pos}",
        }
    except Exception as exc:  # noqa: BLE001
        return {"venue": "IBKR_PAPER", "status": "ERROR", "detail": f"Socket open on {port} but API connect failed: {type(exc).__name__}"}
    finally:
        if ib.isConnected():
            ib.disconnect()


def _sign_kalshi_pss(priv_pem_bytes: bytes, message: str) -> str:
    from cryptography.hazmat.primitives import hashes, serialization  # type: ignore[import-not-found]
    from cryptography.hazmat.primitives.asymmetric import ed25519, padding  # type: ignore[import-not-found]

    key = serialization.load_pem_private_key(priv_pem_bytes, password=None)
    if isinstance(key, ed25519.Ed25519PrivateKey):
        sig = key.sign(message.encode("utf-8"))
    else:
        sig = key.sign(
            message.encode("utf-8"),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
            hashes.SHA256(),
        )
    return base64.b64encode(sig).decode("ascii")


def check_kalshi_perps() -> dict[str, Any]:
    mode = os.environ.get("KALSHI_MODE", "DEMO").upper()
    base = "https://external-api.kalshi.com" if mode == "LIVE" else "https://external-api.demo.kalshi.co"
    key_id = os.environ.get("KALSHI_API_KEY_ID", "").strip()
    key_path_str = os.environ.get("KALSHI_PRIVATE_KEY_PATH", "").strip()

    # 1. Public unauthenticated probe of Kalshi Perps /margin markets endpoint
    pub_info = ""
    try:
        req = urllib.request.Request(f"{base}/trade-api/v2/margin/markets?limit=5", headers={"User-Agent": "SOLITON/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            mkts = data.get("markets", data.get("data", []))
            pub_info = f"Public /margin/markets reachable ({len(mkts)} sample contracts)"
    except urllib.error.HTTPError as e:
        pub_info = f"Endpoint reachable (HTTP {e.code})"
    except Exception as exc:  # noqa: BLE001
        pub_info = f"Network unreachable ({type(exc).__name__})"

    if not key_id or not key_path_str:
        return {
            "venue": f"KALSHI_PERPS_{mode}",
            "status": "ACTION_NEEDED",
            "detail": f"{pub_info}. Set KALSHI_API_KEY_ID & KALSHI_PRIVATE_KEY_PATH in work/.env.",
        }

    key_path = Path(key_path_str) if Path(key_path_str).is_absolute() else (ROOT / key_path_str)
    if not key_path.exists():
        return {
            "venue": f"KALSHI_PERPS_{mode}",
            "status": "ACTION_NEEDED",
            "detail": f"Private key file missing at {key_path}. Save downloaded .pem there.",
        }

    try:
        ts_ms = str(int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000))
        path_only = "/trade-api/v2/margin/fee_tiers"
        sig = _sign_kalshi_pss(key_path.read_bytes(), ts_ms + "GET" + path_only)
        req = urllib.request.Request(
            base + path_only,
            headers={
                "KALSHI-ACCESS-KEY": key_id,
                "KALSHI-ACCESS-TIMESTAMP": ts_ms,
                "KALSHI-ACCESS-SIGNATURE": sig,
                "User-Agent": "SOLITON/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        return {
            "venue": f"KALSHI_PERPS_{mode}",
            "status": "CONNECTED_OK",
            "detail": f"Authenticated OK on {base}; keys={list(body.keys())[:4]}",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "venue": f"KALSHI_PERPS_{mode}",
            "status": "AUTH_ERROR",
            "detail": f"{pub_info}; auth check failed ({type(exc).__name__}: {exc})",
        }


def check_coinbase() -> dict[str, Any]:
    api_key = os.environ.get("COINBASE_API_KEY", "").strip()
    api_secret = os.environ.get("COINBASE_API_SECRET", "").strip()
    if not api_key or not api_secret:
        return {
            "venue": "COINBASE_PERPS",
            "status": "ACTION_NEEDED",
            "detail": "Set COINBASE_API_KEY & COINBASE_API_SECRET (CDP read-only key) in work/.env.",
        }
    try:
        from coinbase.rest import RESTClient  # type: ignore[import-not-found]
    except ImportError:
        return {"venue": "COINBASE_PERPS", "status": "SDK_MISSING", "detail": "Run with work\\.venv\\Scripts\\python.exe."}
    try:
        client = RESTClient(api_key=api_key, api_secret=api_secret.replace("\\n", "\n"))
        accts = client.get_accounts(limit=5)
        n_accts = len(getattr(accts, "accounts", []) or [])
        return {
            "venue": "COINBASE_PERPS",
            "status": "CONNECTED_OK",
            "detail": f"Authenticated OK (read-only); accounts_sample={n_accts}. Ready for US5/AIP/GOL previews.",
        }
    except Exception as exc:  # noqa: BLE001
        return {"venue": "COINBASE_PERPS", "status": "AUTH_ERROR", "detail": f"Auth check failed: {type(exc).__name__}"}


def check_alpaca() -> dict[str, Any]:
    api_key = os.environ.get("ALPACA_API_KEY", "").strip()
    secret_key = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    is_paper = os.environ.get("ALPACA_PAPER", "true").lower() != "false"
    if not api_key or not secret_key:
        return {
            "venue": "ALPACA_PAPER" if is_paper else "ALPACA_LIVE",
            "status": "ACTION_NEEDED",
            "detail": "Set ALPACA_API_KEY & ALPACA_SECRET_KEY (Paper keys) in work/.env.",
        }
    base = "https://paper-api.alpaca.markets" if is_paper else "https://api.alpaca.markets"
    try:
        req = urllib.request.Request(
            f"{base}/v2/account",
            headers={
                "APCA-API-KEY-ID": api_key,
                "APCA-API-SECRET-KEY": secret_key,
                "User-Agent": "SOLITON/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            acct = json.loads(resp.read().decode("utf-8", errors="replace"))
        eq = float(acct.get("equity", 0.0))
        bp = float(acct.get("buying_power", 0.0))
        return {
            "venue": "ALPACA_PAPER" if is_paper else "ALPACA_LIVE",
            "status": "CONNECTED_OK",
            "detail": f"Status={acct.get('status')}, Equity=${eq:,.2f}, BuyingPower=${bp:,.2f}",
        }
    except Exception as exc:  # noqa: BLE001
        return {"venue": "ALPACA_PAPER", "status": "AUTH_ERROR", "detail": f"Auth check failed: {type(exc).__name__}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify read-only connectivity across IBKR, Kalshi Perps, Coinbase, Alpaca.")
    parser.add_argument("--init-env", action="store_true", help="Create gitignored work/.env from template if missing.")
    args = parser.parse_args()

    if args.init_env or not WORK_ENV.exists():
        init_work_env()

    n_loaded = load_work_env()
    checks = [check_ibkr(), check_kalshi_perps(), check_coinbase(), check_alpaca()]

    print("=" * 94)
    print(f"SOLITON MULTI-VENUE READINESS DASHBOARD (loaded {n_loaded} vars from work/.env; Databento queued for Sunday)")
    print("=" * 94)
    for c in checks:
        print(f"  [{c['status']:13s}] {c['venue']:18s} | {c['detail']}")
    print("=" * 94)
    print(f"Credentials file (gitignored): {WORK_ENV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
