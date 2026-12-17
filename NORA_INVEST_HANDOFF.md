# Nora Invest · Telegram bot handoff

This document describes the prototype, how to run it, and where to extend it. It contains no bot token, wallet private key, database contents, or customer identity documents.

## A · Application

Nora Invest is a Telegram-only crypto account and ledger interface. The Telegram display name is **Nora Invest**. The bot username is **@Cloudkeyssbot**. The operator executes trades manually and sends payouts manually. The bot tracks requests, verifies supported transfers on-chain, records ledger entries, and sends notifications.

## B · Bot interface

The private chat has inline buttons for Portfolio, Deposit, Withdraw, Activity, Account, Help, and the admin dashboard when authorized. The welcome and Portfolio screens have original cover art. Main screens share HTML formatting, headings, emoji, and navigation buttons. Older shortcuts remain available for compatibility.

## C · Customer accounts

A private chat interaction creates a local account keyed by numeric Telegram user ID. The bot captures the current Telegram first name, last name, and username. The account stays attached to the Telegram ID if a display name changes. The user adds a separate full legal name and email using Account buttons. Email is saved as supplied and is not email-verified.

## D · Deposits

The admin sets one shared receiving address per supported network. Users choose a network, see the current address, and can copy it when deposit instructions are enabled. The guided submit button asks for a transaction ID. A claim records the receiving address at the time it is submitted. The chain watcher checks pending claims and notifies the user and admin when a supported transfer confirms. Admin attribution is required before balance credit. Public transaction IDs are not proof of ownership.

## E · Endpoints and supported assets

| Network | Asset | Public endpoint | Confirmations |
| --- | --- | --- | --- |
| Bitcoin mainnet | BTC | Blockstream Esplora, `https://blockstream.info/api` | 6 |
| Ethereum mainnet | ETH | PublicNode, `https://ethereum-rpc.publicnode.com` | 64 |
| BNB Smart Chain mainnet | BNB | PublicNode, `https://bsc-rpc.publicnode.com` | 30 |

The EVM verifier checks chain ID, successful receipt, canonical block, destination, and native value. BTC verification matches confirmed outputs to the destination and checks the canonical block. ERC-20 and BEP-20 tokens, internal EVM transfers, Lightning, and testnet deposits are outside the current feature set. Public endpoints may rate-limit or change.

## F · Financial state and precision

Amounts are parsed into atomic units, stored as decimal strings in SQLite, and computed with Python integers. BTC uses 8 decimals. ETH and BNB use 18. Core ledger kinds are deposit, trade result, withdrawal reserved, and withdrawal released. A withdrawal reserve reduces available balance immediately after confirmation. A declined withdrawal releases the reserve. A paid withdrawal stays deducted. Deposits and payouts consume unique chain transaction references.

## G · Guided withdrawals

Withdraw shows network balances and asset buttons. Users can save or replace one withdrawal destination per network, use the saved address, enter an amount, and confirm a summary. The full address and exact amount are shown before confirmation. An unconfirmed preview can be canceled. The bot checks balance again before reserving funds and cannot confirm the same request twice. Admin sends the payout separately and provides the transaction ID for verification against the amount and destination.

## H · Hosting

The current bot has been run as a Python polling process on the Codex Cloud workspace for this chat. Telegram provides the user-facing URL. No webhook or public HTTP server is required for this polling setup. The workspace is temporary development hosting. The latest user request explicitly leaves production hosting for later.

## I · Identity review

Account → Verify identity accepts a photo, JPEG, PNG, or PDF up to 10 MB. The admin receives a content-protected copy through Telegram, with Approve ID and Decline buttons. Only the configured admin can make a decision. The bot records review state and notifies the applicant. ID images stay in Telegram. The local database stores submission metadata, not raw files. There is no Stripe integration.

## J · Journeys and navigation

Main user journeys are start → portfolio; account → full name/email → ID review; deposit → network → submit transaction → tracker; withdraw → network → saved address → amount → review → tracker. Admin journeys include deposits, withdrawals, ID review, wallets, trade allocations, reconciliation, and user management.

## K · Keys and environment

Required runtime variables are `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ADMIN_ID`. Optional variables are `TELEGRAM_DB_PATH`, `BTC_ESPLORA_URL`, `ETH_RPC_URL`, `BSC_RPC_URL`, and `TELEGRAM_ENABLE_DEPOSITS`. Keep deposit instructions disabled during development. Do not copy credentials into documentation, code, or a repository. Rotate the old token before a permanent deployment.

## L · Ledger and history

Portfolio shows each asset’s available balance and net realized result in a mobile-width table, with precise figures in asset detail. Asset detail shows deposits, withdrawals, reserves, gains, losses, and net P/L. Activity shows recent ledger entries and request states. Refresh reads current balances and appends a timestamped message. The bot does not edit or delete previous balance, error, or status messages.

## M · Managing users

Admin → Manage users lets the admin browse recent accounts and search by name, username, or numeric ID. An account view shows profile, identity status, available balances, and a link to request history. The admin can pause or resume new claims and withdrawal confirmations with a second confirmation. Changes are audited and the user receives a notice. Existing requests and read-only account access remain available.

## N · Notifications

SQLite stores queued notices for chain confirmation, deposit credit, payout confirmation, declines, ID decisions, account pauses or resumes, support submissions, and trade receipts. Telegram polling flushes the queue. A network interruption can delay delivery. The current outbox is not a guarantee of exactly-once Telegram delivery.

## O · Operations dashboard

Admin buttons open deposit and withdrawal queues, identity review, wallet management, user management, trade allocation, and reconciliation. Deposit decisions request an attribution reference. Payout decisions request a verified outgoing transaction ID. Declines ask for a reason. Wallet controls set or replace the address and can disable a network after confirmation.

## P · Payment verification

On-chain verification checks transfers against the saved destination for that request. Funds are credited only after a successful chain check and admin attribution. Payout confirmation checks exact amount, destination, chain, confirmations, and prior use. The watcher observes submitted claims, and the separate reconciliation scanner provides limited unmatched wallet candidates. Wallet activity does not by itself establish a trading result.

## Q · Quality checks

Local checks have used in-memory SQLite and mocked Telegram or chain calls. Covered cases include account and identity states, authorization, deposit deduplication, withdrawal preview and replay protection, refunding declined withdrawals, guided forms, tracker ownership, trade allocation atomicity, support, and reconciliation math. Historical confirmed native transfers were verified against live public endpoints for BTC, ETH, and BNB. No real-money end-to-end test was performed for this handoff.

## R · Receipts and reconciliation

Activity → Track requests shows owned deposit and withdrawal requests separately, including blockchain confirmation, attribution, payout, and decline states. A receipt shows amount, network, destination when relevant, and a fixed network explorer link when a transaction ID exists. Reconciliation compares available liabilities plus pending withdrawal reserves against configured wallet balances, and separately shows confirmed submitted claims awaiting credit. The BTC scan checks the provider’s most recent confirmed wallet activity. ETH/BSC scans cover four recent blocks for direct native-transfer candidates only. These are operational checks, not a complete wallet history, proof of solvency, or inventory of assets held off-wallet.

## S · Support

Help and the request tracker provide a Contact support action. The customer sends a short message and receives a ticket ID. The configured admin receives a notice containing the ticket and account IDs. A threaded support inbox and an in-bot admin reply workflow are possible additions.

## T · Trade allocation

Admin → Allocate trade accepts a header with network, pair, execution reference, and signed net result after fees, followed by one user ID and signed amount per line. The bot requires allocation amounts to sum to the declared trade result and previews the entries before posting. Posting is atomic, checks account balances for losses, prevents replay of the execution reference, and queues separate user receipts. The application records the operator’s reported trade execution; it does not place orders or independently verify exchange fills.

## U · User message retention

Telegram replies are appended as independent messages. New responses do not replace or delete the old messages. Users may delete items using Telegram. Removing the old on-screen reply keyboard was a UI migration, not deletion of historic messages.

## V · Version and source location

The prototype files are in `/workspace/work/telegram-investment`. That folder is not a Git checkout. A GitHub connector was authorized earlier, but this app has not been pushed to a repository. The runtime SQLite file and its journals, credentials, and customer information must stay out of source control and handoff copies.

## W · Watchers

The polling process handles Telegram updates. A separate worker checks one eligible pending deposit claim at a time and retries unconfirmed or unavailable checks after a delay. Confirmation requires admin matching before a credit posts. The asset wallet scanners are on-demand and intentionally bounded.

## X · Code map

| File | Responsibility |
| --- | --- |
| `bot.py` | Telegram API, polling, callbacks, HTML and image delivery, database initialization, address validation |
| `finance.py` | Atomic amounts, chain verification, requests, ledger, notices, portfolio, activity |
| `profiles.py` | Telegram profile capture, editable fields, manual ID review |
| `flows.py` | Guided wallet/address input, withdrawals, admin queues and wallet controls |
| `operations.py` | Tracking and receipts, support, user management, batch trades, reconciliation |
| `welcome.jpg`, `portfolio.jpg` | Branded Telegram cover images |
| `telegram.sqlite3` | Private runtime data. Exclude when sharing source. |

## Y · Running a development copy

Python 3.12 was used. Runtime modules use the Python standard library. Run a development copy with a separate bot token and database. Supply the required environment variables securely, then run `python3 bot.py` from the project directory. Only one polling process may use a token at a time. Telegram returns a 409 conflict if a webhook or another poller owns the update stream. Use a test admin account and simulated transactions before enabling real deposit instructions.

## Z · Next work

Production hosting, monitoring, backup and restore, token rotation, and a full prelaunch test remain pending. Other extension points include historical address tracking after a wallet rotation, broader indexed deposit discovery, asset/token support, off-wallet balance reconciliation, a support inbox, email verification, automated ID retention controls, and a more complete deployment-grade audit and recovery plan. The current bot is a development prototype for manual administration. Do not represent it as an automated exchange or accept customer funds based solely on these checks.
