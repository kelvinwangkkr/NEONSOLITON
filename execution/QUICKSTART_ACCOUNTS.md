# 4-Minute Venue Account & API Key Setup Checklist

All Python SDKs (`ib_async`, `cryptography`, `coinbase-advanced-py`, `alpaca-py`, `databento`, `duckdb`, `pyarrow`, `pandas`) are pre-installed in gitignored `work/.venv`.
Your gitignored credentials file is ready at: `work/.env` (and PEM key folder: `work/secrets/`).

---

## 1. Kalshi Perpetual Futures (Demo Sandbox — 0% PDT Single-Stock & Index Perps)
1. Sign up / log into Kalshi Demo: `https://demo.kalshi.co/` (separate sandbox account from production).
2. Go to **Account & Security -> API Keys -> Create New API Key**.
3. Save the downloaded private key file to:
   `work/secrets/kalshi_demo_private.pem`
4. Copy the **API Key ID** into `work/.env`:
   ```env
   KALSHI_MODE=DEMO
   KALSHI_API_KEY_ID=<your-key-id>
   KALSHI_PRIVATE_KEY_PATH=work/secrets/kalshi_demo_private.pem
   ```

## 2. Interactive Brokers (IBKR Paper Trading — Equities, SLB Shorts & Options)
1. Log into IBKR Client Portal (`https://www.interactivebrokers.com/portal/`) -> **Settings -> Paper Trading Account** (enable if not active; note your `DUxxxxxxx` paper account ID).
2. Download & install **IB Gateway** (lightweight, headless-friendly): `https://www.interactivebrokers.com/en/trading/ibgateway-stable.php`
3. Open **IB Gateway**, select **Paper Trading**, log in with your Paper credentials.
4. Click **Configure -> Settings -> API -> Settings**:
   - Check **Enable ActiveX and Socket Clients**
   - Check **Read-Only API** *(keep checked for Stage 1 verification)*
   - Confirm **Socket port = `4002`** (Paper default)
5. Put your `DUxxxxxxx` account ID in `work/.env`:
   ```env
   IBKR_MODE=PAPER
   IBKR_PORT=4002
   IBKR_ACCOUNT_ID=DUxxxxxxx
   ```

## 3. Coinbase US Derivatives (`US5`, `AIP`, `TEK`, 24/7 `GOL`, Crypto Perps)
1. Ensure your Coinbase account has **Coinbase Financial Markets / Derivatives** enabled (`https://www.coinbase.com/advanced-trade`).
2. Create a **Read-Only CDP API Key** at: `https://portal.cdp.coinbase.com/projects/api-keys` (select **View** permissions only for Stage 1 shadow).
3. Copy the Key Name (`organizations/.../apiKeys/...`) and EC Private Key into `work/.env`:
   ```env
   COINBASE_MODE=SHADOW
   COINBASE_API_KEY=organizations/.../apiKeys/...
   COINBASE_API_SECRET="-----BEGIN EC PRIVATE KEY-----\n...\n-----END EC PRIVATE KEY-----\n"
   ```

## 4. Alpaca Paper (Zero-Commission US Equities Secondary Sandbox)
1. Sign up / log in at: `https://app.alpaca.markets/paper/dashboard/overview`
2. Click **API Keys -> Generate New Key** (Paper Trading environment, `$100k` or reset to `$10k` paper equity!).
3. Paste into `work/.env`:
   ```env
   ALPACA_PAPER=true
   ALPACA_API_KEY=<your-paper-key>
   ALPACA_SECRET_KEY=<your-paper-secret>
   ```

---

## Verify All 4 Venues in One Command
Once you drop any key(s) into `work/.env` (or launch IB Gateway Paper), run:
```powershell
work\.venv\Scripts\python.exe execution\venue_setup_check.py
```
Every connected venue will flip from `[ACTION_NEEDED]` to **`[CONNECTED_OK]`** (strictly read-only — zero orders placed).
