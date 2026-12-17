import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import escape
import os
from urllib.error import URLError

import finance
from flows import button, clear, step

ADMIN = "<b>NORA INVEST  /  ADMIN</b>"
TRACK = "<b>NORA INVEST  /  TRACKER</b>"
EXPLORERS = {"BTC": "https://blockstream.info/tx/", "ETH": "https://etherscan.io/tx/",
             "BSC": "https://bscscan.com/tx/"}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS account_controls (
            user_id INTEGER PRIMARY KEY, suspended INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS account_audit (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, admin_id INTEGER NOT NULL,
            suspended INTEGER NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS trade_batches (
            id INTEGER PRIMARY KEY, network TEXT NOT NULL, pair TEXT NOT NULL, reference TEXT NOT NULL,
            total TEXT NOT NULL, allocations TEXT NOT NULL, state TEXT NOT NULL,
            admin_id INTEGER NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS posted_execution
            ON trade_batches(network,reference) WHERE state='posted';
        CREATE TABLE IF NOT EXISTS support_tickets (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, body TEXT NOT NULL,
            request_id INTEGER, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)


def suspended(db, user):
    row = db.execute("SELECT suspended FROM account_controls WHERE user_id=?", (user,)).fetchone()
    return bool(row and row[0])


def tracker(db, user, request_id=None):
    if request_id is None:
        rows = db.execute(
            "SELECT id,kind,network FROM requests WHERE user_id=? AND state NOT IN ('draft','expired') "
            "ORDER BY id DESC LIMIT 15", (user,),
        ).fetchall()
        buttons = [[button(f"{'📥' if kind == 'deposit' else '📤'} #{rid} · {kind.title()} · {network}",
                           f"/track {rid}")] for rid, kind, network in rows]
        return f"{TRACK}\n\n" + ("Choose a request to view its status or receipt." if rows else "No submitted requests yet."), (
            buttons + [[button("💬 Contact support", "/support")], ["Activity", "Main menu"]])
    owner, kind, network, address, amount, txid, state = finance.get_request(db, request_id)
    if owner != user:
        raise finance.FinanceError("Request not found.")
    check = db.execute("SELECT confirmed_amount FROM chain_checks WHERE request_id=?", (request_id,)).fetchone()
    confirmed = check[0] if check else None
    if kind == "deposit" and state == "credit":
        amount = db.execute(
            "SELECT amount FROM ledger WHERE user_id=? AND network=? AND kind='deposit' AND reference=?",
            (user, network, str(request_id)),
        ).fetchone()[0]
    label = {"reject": "❌ Declined", "paid": "✅ Paid and confirmed", "credit": "✅ Credited to portfolio",
             "draft": "○ Awaiting your confirmation", "expired": "○ Preview closed"}.get(state)
    if not label:
        label = ("🔎 Confirmed on-chain · awaiting attribution" if confirmed
                 else "⏳ Submitted · checking blockchain") if kind == "deposit" else "⏳ Awaiting admin payout"
    rows = [TRACK, "", f"<b>{kind.title()} #{request_id}</b>", label, f"Network · {network}"]
    if amount or confirmed:
        rows.append(f"Amount · <b>{finance.display(network, int(amount or confirmed))}</b>")
    if kind == "withdrawal":
        rows.append(f"Destination\n<code>{address}</code>")
    buttons = []
    if txid:
        rows.append(f"Transaction\n<code>{txid}</code>")
        buttons.append([{"text": "↗ View on blockchain", "url": EXPLORERS[network] + txid}])
    if state == "reject":
        reason = db.execute("SELECT evidence FROM requests WHERE id=?", (request_id,)).fetchone()[0]
        rows.append(f"Reason · {escape(reason or 'Contact support for details.')}")
    buttons.extend([[button("↻ Refresh", f"/track {request_id}"), button("💬 Get help", f"/support {request_id}")],
                    [button("Back to tracker", "/track"), "Activity"]])
    return "\n".join(rows), buttons


def user_view(db, user):
    account = db.execute(
        "SELECT telegram_name,username,full_name,email FROM users LEFT JOIN profiles ON users.id=profiles.user_id "
        "WHERE users.id=?", (user,),
    ).fetchone()
    if not account:
        raise finance.FinanceError("User not found.")
    name, username, full_name, email = (escape(value or "—") for value in account)
    identity = db.execute("SELECT state FROM identity_reviews WHERE user_id=? ORDER BY id DESC LIMIT 1", (user,)).fetchone()
    blocked = suspended(db, user)
    rows = [ADMIN, "", f"👤 <b>{name}</b>  ·  <code>{user}</code>", f"Telegram · {username}",
            f"Name · {full_name}", f"Email · {email}", f"Identity · {identity[0] if identity else 'Not started'}",
            f"New money requests · {'Paused' if blocked else 'Allowed'}", "", "<b>Available balances</b>"]
    for network in finance.ASSETS:
        rows.append(finance.display(network, finance.balance(db, user, network)))
    return "\n".join(rows), [
        [button("Resume requests" if blocked else "Pause new requests", f"/ops_access {user} {0 if blocked else 1}")],
        [button("🧾 User requests", f"/ops_user_requests {user}"), button("👥 Users", "/ops_users")], ["Admin"],
    ]


def user_list(db, query=""):
    rows = db.execute(
        "SELECT users.id,telegram_name,username FROM users LEFT JOIN profiles ON users.id=profiles.user_id "
        "WHERE instr(lower(coalesce(telegram_name,'') || ' ' || coalesce(username,'') || ' ' || "
        "coalesce(full_name,'') || ' ' || cast(users.id AS TEXT)),lower(?))>0 ORDER BY users.id DESC LIMIT 12",
        (query.lstrip("@"),),
    ).fetchall()
    buttons = [[button(f"{name or username or 'Account'} · {user}"[:64], f"/ops_user {user}")] for user, name, username in rows]
    return f"{ADMIN}\n\n👥 <b>Users</b>\n" + ("Choose an account to manage." if rows else "No matching accounts."), (
        buttons + [[button("🔎 Search users", "/ops_search")], ["Admin"]])


def draft_trade(db, admin, message):
    header, *items = [line.strip() for line in message.splitlines() if line.strip()]
    parts = header.split()
    if len(parts) != 4 or not 1 <= len(items) <= 20:
        raise finance.FinanceError("Enter a trade header and 1–20 user allocations on separate lines.")
    network, pair, reference, total_text = parts
    network, pair = network.upper(), pair.upper()
    if network not in finance.ASSETS or not re.fullmatch(r"[A-Z0-9]{2,12}/[A-Z0-9]{2,12}", pair):
        raise finance.FinanceError("Use BTC, ETH, or BSC and a pair such as ETH/USDT.")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{3,80}", reference):
        raise finance.FinanceError("Enter a valid execution reference.")
    total = finance.amount_units(network, total_text, signed=True)
    allocations = {}
    for item in items:
        fields = item.split()
        if len(fields) != 2 or not re.fullmatch(r"[0-9]{1,16}", fields[0]):
            raise finance.FinanceError("Each allocation needs a Telegram user ID and a signed amount.")
        user, value = int(fields[0]), finance.amount_units(network, fields[1], signed=True)
        if user in allocations or (value > 0) != (total > 0):
            raise finance.FinanceError("Use each account once, with amounts in the same direction as the trade result.")
        if not db.execute("SELECT 1 FROM users WHERE id=?", (user,)).fetchone():
            raise finance.FinanceError(f"Account {user} has not started the bot.")
        allocations[user] = str(value)
    if sum(map(int, allocations.values())) != total:
        raise finance.FinanceError("Allocations must add up to the realized trade total.")
    with db:
        draft = db.execute(
            "INSERT INTO trade_batches(network,pair,reference,total,allocations,state,admin_id) VALUES (?,?,?,?,?,'draft',?)",
            (network, pair, reference, str(total), json.dumps(allocations), admin),
        ).lastrowid
    clear(db, admin)
    rows = [ADMIN, "", f"📈 <b>Review trade #{draft}</b>", f"{pair} · <code>{reference}</code>",
            f"Net after fees · <b>{finance.display(network, total)}</b>", "",
            *[f"<code>{user}</code> · {finance.display(network, int(value))}" for user, value in allocations.items()]]
    return "\n".join(rows), [[button("✅ Post allocations", f"/ops_post_trade {draft}"),
                               button("Cancel", f"/ops_cancel_trade {draft}")], ["Admin"]]


def post_trade(db, admin, draft):
    with db:
        changed = db.execute(
            "UPDATE trade_batches SET state='posted' WHERE id=? AND admin_id=? AND state='draft'", (draft, admin),
        ).rowcount
        if not changed:
            raise finance.FinanceError("This trade preview is already closed.")
        network, pair, reference, allocations = db.execute(
            "SELECT network,pair,reference,allocations FROM trade_batches WHERE id=?", (draft,),
        ).fetchone()
        if db.execute("SELECT 1 FROM ledger WHERE network=? AND kind='trade result' AND reference=?",
                      (network, reference)).fetchone():
            raise finance.FinanceError("This execution reference has already been allocated.")
        for user, raw in json.loads(allocations).items():
            user, value = int(user), int(raw)
            if value < 0 and -value > finance.balance(db, user, network):
                raise finance.FinanceError(f"Account {user} has insufficient available balance for this loss.")
            finance.entry(db, user, network, value, "trade result", reference, pair)
            finance.notice(db, user, f"🧾 Trade receipt · {pair}\nRealized {'profit' if value > 0 else 'loss'} · "
                                    f"{finance.display(network, value)} after fees\nExecution · {reference}")
    return f"{ADMIN}\n\n✅ Trade #{draft} posted. User receipts are queued.", [["Admin"]]


def chain_balance(network, address):
    if network == "BTC":
        base = os.getenv("BTC_ESPLORA_URL", "https://blockstream.info/api").rstrip("/")
        info = finance.fetch(f"{base}/address/{finance.btc_address(address)}")["chain_stats"]
        return info["funded_txo_sum"] - info["spent_txo_sum"]
    endpoint = os.getenv(f"{network}_RPC_URL", finance.PUBLIC_RPC[network])
    identity = finance.fetch(endpoint, {"jsonrpc":"2.0","id":1,"method":"eth_chainId","params":[]})["result"]
    if int(identity, 16) != finance.CHAINS[network]:
        raise finance.FinanceError("Wrong network.")
    result = finance.fetch(endpoint, {"jsonrpc":"2.0","id":1,"method":"eth_getBalance","params":[address, "latest"]})
    return int(result["result"], 16)


def reconciliation(db):
    wallets = dict(db.execute("SELECT network,address FROM wallets"))
    available = {network: 0 for network in finance.ASSETS}
    reserved = dict.fromkeys(finance.ASSETS, 0)
    uncredited = dict.fromkeys(finance.ASSETS, 0)
    for network, value in db.execute("SELECT network,amount FROM ledger"):
        available[network] += int(value)
    for network, value in db.execute("SELECT network,amount FROM requests WHERE kind='withdrawal' AND state='pending'"):
        reserved[network] += int(value)
    for network, value in db.execute(
        "SELECT requests.network, chain_checks.confirmed_amount FROM requests JOIN chain_checks "
        "ON requests.id=chain_checks.request_id WHERE state='pending' AND kind='deposit' "
        "AND confirmed_amount IS NOT NULL GROUP BY requests.network, requests.txid",
    ):
        uncredited[network] += int(value)

    def probe(item):
        network, address = item
        try:
            return network, chain_balance(network, address)
        except (ValueError, KeyError, TypeError, URLError, TimeoutError):
            return network, None

    with ThreadPoolExecutor(max_workers=3) as pool:
        balances = dict(pool.map(probe, wallets.items()))
    rows = [ADMIN, "", "📒 <b>Reconciliation · now</b>"]
    for network, (icon, name) in finance.ASSET_NAMES.items():
        liability = available[network] + reserved[network]
        wallet = balances.get(network)
        rows.extend(["", f"{icon} <b>{name}</b>",
                     f"Wallet · {finance.display(network, wallet) if wallet is not None else 'Unavailable' if network in wallets else 'No address configured'}",
                     f"Liabilities · {finance.display(network, liability)}",
                     f"Pending payouts · {finance.display(network, reserved[network])}",
                     f"Confirmed claims awaiting credit · {finance.display(network, uncredited[network])}"])
        if wallet is not None:
            rows.append(f"Wallet less liabilities · {finance.display(network, wallet - liability)}")
    rows.extend(["", "<i>Wallet figures cover configured addresses only. Uncredited figures cover submitted claims.</i>"])
    return "\n".join(rows), [
        [button(f"🔎 Scan {finance.ASSETS[network]}", f"/ops_scan {network}") for network in finance.ASSETS],
        [button("↻ Refresh reconciliation", "/ops_reconcile")], ["Admin"],
    ]


def unmatched_wallet_transfers(db, network):
    row = db.execute("SELECT address FROM wallets WHERE network=?", (network,)).fetchone()
    if not row:
        raise finance.FinanceError("Configure a wallet for this network first.")
    address = row[0]
    seen = {txid for txid, in db.execute("SELECT txid FROM receipts WHERE network=?", (network,))}
    seen.update(txid for txid, in db.execute(
        "SELECT txid FROM requests WHERE network=? AND kind='deposit' AND state='pending'", (network,),
    ))
    found = []
    try:
        if network == "BTC":
            base = os.getenv("BTC_ESPLORA_URL", "https://blockstream.info/api").rstrip("/")
            transactions = finance.fetch(f"{base}/address/{finance.btc_address(address)}/txs/chain")
            for tx in transactions:
                if tx["txid"] in seen:
                    continue
                amount = sum(output["value"] for output in tx["vout"]
                             if finance.btc_address(output.get("scriptpubkey_address", "")) == finance.btc_address(address))
                if amount > 0:
                    found.append((tx["txid"], amount))
            coverage = f"Checked the latest {len(transactions)} confirmed wallet transactions returned by the provider."
        else:
            endpoint = os.getenv(f"{network}_RPC_URL", finance.PUBLIC_RPC[network])

            def rpc(method, *params):
                return finance.fetch(endpoint, {"jsonrpc":"2.0","id":1,"method":method,"params":params})["result"]

            if int(rpc("eth_chainId"), 16) != finance.CHAINS[network]:
                raise finance.FinanceError("The RPC provider is on the wrong network.")
            tip = int(rpc("eth_blockNumber"), 16)
            heights = list(range(tip - 3, tip + 1))
            with ThreadPoolExecutor(max_workers=4) as pool:
                blocks = list(pool.map(lambda height: rpc("eth_getBlockByNumber", hex(height), True), heights))
            for block in blocks:
                if not block:
                    raise finance.FinanceError("The provider did not return the full block window. Try again.")
                for tx in block["transactions"]:
                    if (tx.get("to") or "").lower() != address.lower() or tx["hash"] in seen:
                        continue
                    value = int(tx["value"], 16)
                    if value > 0:
                        found.append((tx["hash"], value))
            coverage = f"Checked blocks {heights[0]}–{heights[-1]} for direct native transfers. Results require confirmation and receipt review."
    except (ValueError, KeyError, TypeError, URLError, TimeoutError) as error:
        if isinstance(error, finance.FinanceError):
            raise
        raise finance.FinanceError("The wallet scan could not finish. Try again later.") from error
    rows = [ADMIN, "", f"🔎 <b>{network} unmatched wallet activity</b>", f"<i>{coverage}</i>", ""]
    rows.append(f"Candidates found · {len(found)}")
    buttons = [[{"text": f"{finance.display(network, value)} · {txid[:10]}…", "url": EXPLORERS[network] + txid}]
               for txid, value in found[:8]]
    return "\n".join(rows), buttons + [[button("Reconciliation", "/ops_reconcile"), "Admin"]]


def handle(db, user, admin, command, args, message):
    current = db.execute("SELECT step,value FROM chat_steps WHERE user_id=?", (user,)).fetchone()
    if command == "/track":
        return tracker(db, user, int(args[0]) if args else None)
    if command == "/support":
        request = int(args[0]) if args else None
        if request is not None and finance.get_request(db, request)[0] != user:
            raise finance.FinanceError("Request not found.")
        step(db, user, "ops_support", value=str(request) if request is not None else None)
        return f"{TRACK}\n\n💬 <b>Contact support</b>\nDescribe the issue in one message. Keep passwords and ID images out of the message.", [["Activity", "Main menu"]]
    if current and current[0] == "ops_support" and not command.startswith("/"):
        if not 5 <= len(message) <= 1000:
            raise finance.FinanceError("Describe the issue in 5–1,000 characters.")
        with db:
            ticket = db.execute("INSERT INTO support_tickets(user_id,body,request_id) VALUES (?,?,?)",
                                (user, message, current[1])).lastrowid
            finance.notice(db, admin, f"Support #{ticket} · account {user}\n{message}")
        clear(db, user)
        return f"{TRACK}\n\n✅ Support request #{ticket} sent.", [["Activity"]]
    if user != admin:
        return None
    if command == "/ops_users":
        clear(db, admin)
        return user_list(db)
    if command == "/ops_search":
        step(db, admin, "ops_user_search")
        return f"{ADMIN}\n\n🔎 Send the user's name, username, or Telegram ID.", [["Admin"]]
    if command == "/ops_user" and args:
        return user_view(db, int(args[0]))
    if command == "/ops_user_requests" and args:
        target = int(args[0])
        rows = db.execute("SELECT id,kind,state FROM requests WHERE user_id=? ORDER BY id DESC LIMIT 12", (target,))
        choices = [[button(f"#{rid} · {kind.title()} · {status}", f"/admin_request {rid}")] for rid, kind, status in rows]
        return f"{ADMIN}\n\n🧾 Account {target} · request history" + ("" if choices else "\nNo requests yet."), choices + [
            [button("Back to user", f"/ops_user {target}")]]
    if command in {"/ops_access", "/ops_access_confirm"} and len(args) == 2 and args[1] in {"0", "1"}:
        target, value = map(int, args)
        if target == admin or not db.execute("SELECT id FROM users WHERE id=?", (target,)).fetchone():
            raise finance.FinanceError("This account cannot be changed.")
        if command == "/ops_access":
            return f"{ADMIN}\n\n{'Pause' if value else 'Resume'} new deposit and withdrawal requests for account {target}?", [
                [button("Confirm", f"/ops_access_confirm {target} {value}"), button("Cancel", f"/ops_user {target}")]]
        with db:
            if suspended(db, target) != bool(value):
                db.execute("INSERT OR REPLACE INTO account_controls VALUES (?,?)", (target, value))
                db.execute("INSERT INTO account_audit(user_id,admin_id,suspended) VALUES (?,?,?)", (target, admin, value))
                finance.notice(db, target, f"New deposit and withdrawal requests are {'paused' if value else 'available again'} for your account.")
        return user_view(db, target)
    if command == "/ops_trade":
        step(db, admin, "ops_trade_input")
        return (f"{ADMIN}\n\n📈 <b>New trade allocation</b>\nSend the network, pair, execution reference, and total after fees on the first line. "
                "Then add one user ID and signed amount per line.\n\n<pre>ETH ETH/USDT exec-42 0.03\n123456789 0.01\n987654321 0.02</pre>"), [["Admin"]]
    if command == "/ops_post_trade" and args:
        return post_trade(db, admin, int(args[0]))
    if command == "/ops_cancel_trade" and args:
        with db:
            db.execute("UPDATE trade_batches SET state='cancelled' WHERE id=? AND admin_id=? AND state='draft'", (int(args[0]), admin))
        return f"{ADMIN}\n\nTrade preview closed.", [["Admin"]]
    if command == "/ops_reconcile":
        return reconciliation(db)
    if command == "/ops_scan" and len(args) == 1 and args[0] in finance.ASSETS:
        return unmatched_wallet_transfers(db, args[0])
    if current and not command.startswith("/"):
        if current[0] == "ops_trade_input":
            return draft_trade(db, admin, message)
        if current[0] == "ops_user_search":
            clear(db, admin)
            return user_list(db, message.strip()[:120])
    return None
