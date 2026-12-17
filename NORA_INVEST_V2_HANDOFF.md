# Nora Invest V2 demo handoff

## Scope

This is an isolated Telegram Mini App demo. The existing Nora Invest bot and its SQLite file remain separate. The demo uses the existing integer-amount and ledger helpers with its own SQLite database. Everything financial is simulated. There is a single optional admin ID and there is no dual-admin or dual-approval implementation.

## Source map

- `api/main.py` provides FastAPI routes, Telegram launch validation, short-lived bearer sessions, one-time launch fingerprints, profile preferences, wallet simulation, activity, statements, support threads, and the single-admin demo console.
- `api/demo_launcher.py` is the optional separate development bot. It sets a Web App menu button and provides an inline launcher. It drains the demo notification outbox and opens owned request or support detail links.
- `miniapp/` contains the React, TypeScript, Vite and CSS frontend. The built SPA is served from the same origin as the API.
- `requirements-demo.txt` and `.env.demo.example` describe the dependencies and environment variables.
- `tests/test_demo.py` covers authentication, isolation, exact amounts, idempotency, reserve release, PDF and CSV, authorization, support, and legacy smoke checks.
- `tests/browser_demo.py` is the loopback-only synthetic browser smoke test. It does not login to Telegram or load the Telegram SDK.

## Run locally

From the project directory:

```sh
python3 -m pip install -r requirements-demo.txt
(cd miniapp && npm ci && npm run build)
NORA_LOCAL_PREVIEW=1 NORA_DEMO_DB=/tmp/nora-v2-local.sqlite \
  python3 -m uvicorn api.main:app --host 127.0.0.1 --port 3102
```

Open `http://127.0.0.1:3102/` on the same machine. Local preview is intentionally disabled when a demo Telegram token is configured. It also restricts the accepted client and Host to loopback. Do not expose this development mode through a proxy or a public tunnel. It uses a synthetic account and seeded demo ledger events.

## Test with Telegram

1. Create a separate development bot in BotFather. Do not reuse @Cloudkeyssbot.
2. Configure the dev bot’s Web App or Main Mini App with an HTTPS URL for the same-origin app and API. Keep `NORA_LOCAL_PREVIEW=0` for this environment.
3. Provide `NORA_DEMO_BOT_TOKEN`, `NORA_DEMO_DB`, and one `NORA_DEMO_ADMIN_ID` to the API. Provide the same values and `NORA_DEMO_APP_URL` to the optional launcher. Store the token securely.
4. Start the API and one `python3 -m api.demo_launcher` process. Open the development bot and tap the launch button. Initial Mini App authentication is based on signed Telegram launch data. Reopening the app is required after a used launch has expired or been signed out.
5. Test customer and admin accounts on actual Telegram clients. Do not upload real identity documents or share funds. This environment has no live chain or exchange adapter.

## Database and rollback

The API rejects the legacy database path and existing files without the demo marker. It creates only additive demo tables on its isolated database. A new SQLite file gives a fresh demo. Stop the V2 API and dev launcher to roll back the demo; the original bot requires no migration or rollback. Keep databases, tokens, and personal information out of version control.

## Implemented and limitations

- Customer tabs cover Home, Portfolio, Wallet, Support, and Profile. Activity, owned request details, filterable histories, statements, and account-specific support threads are linked from them. Wallet previews show the amount, simulated destination, zero fee, and total debit.
- The chart shows recorded simulated native balances. Fiat estimates use fixed timestamped stale demo quotes. There is no live price provider, exchange fill integration, market-based historical valuation, cost basis, or unrealized P/L.
- Identity review uses a synthetic status fixture with no upload UI. Email is editable but not verified. Nonessential notification preferences apply to the demo outbox.
- The admin console reviews synthetic identities, simulated withdrawals, and support threads, and displays recent ledger events, simulated reserve discrepancies, and a redacted audit CSV. The existing bot’s wallet reconciliation remains separate.
- The dedicated test bot and externally accessible HTTPS environment have not been configured. Launch and notification delivery inside Telegram, iOS and Android Telegram, and production readiness are unverified.
- No real custody, wallet payment collection, actual payouts, or live identity collection is in scope.

## Verification commands

```sh
python3 -m unittest discover -s tests -v
(cd miniapp && npm run build)
python3 tests/browser_demo.py
```

The browser test requires Python Playwright, a system Chromium executable, and the loopback demo server on port 3102. It writes `miniapp-preview.png` in the project directory.

Verified locally: frontend build and type check, four API regression tests, and Chromium at 390px dark and 320px light. The browser exercised simulated deposits, withdrawal confirmation, and support tickets. Telegram device testing remains pending.

## Linked Telegram account pilot

A Telegram-authenticated account can use the existing bot ledger when `NORA_LINKED_LEDGER` points to its SQLite file. The HTTP preview fixture retains its separate demo identity and cannot access linked balances. `NORA_DEMO_ALLOWED_USER_ID` can restrict Telegram launch to the configured pilot account. `NORA_LINKED_DEPOSITS=1` enables showing configured native-asset wallets and submitting transaction claims from that authenticated Mini App. Claims enter the original bot's review queue and never credit a balance directly. Its chain watcher and manual attribution workflow still apply. Linked withdrawals use the same saved addresses, reserve, and admin payout queue as the bot. Identity changes continue in the bot. Fixed demo quotes are excluded from linked accounts. Disable linked claims by removing `NORA_LINKED_DEPOSITS` and restarting the API.
