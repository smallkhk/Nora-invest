from datetime import UTC, datetime
from html import escape
from textwrap import wrap
import json
import os
import re
from urllib.error import URLError
from urllib.request import Request, urlopen

DECIMALS = {"BTC": 8, "ETH": 18, "BSC": 18}
ASSETS = {"BTC": "BTC", "ETH": "ETH", "BSC": "BNB"}
PUBLIC_RPC = {
    "ETH": "https://ethereum-rpc.publicnode.com",
    "BSC": "https://bsc-rpc.publicnode.com",
}
CHAINS = {"ETH": 1, "BSC": 56}
CONFIRMATIONS = {"BTC": 6, "ETH": 64, "BSC": 30}


class FinanceError(ValueError):
    pass


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
            network TEXT NOT NULL, address TEXT NOT NULL, amount TEXT,
            txid TEXT, evidence TEXT, state TEXT NOT NULL DEFAULT 'pending',
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS pending_claim
            ON requests(user_id, network, txid)
            WHERE kind = 'deposit' AND state = 'pending';
        CREATE TABLE IF NOT EXISTS receipts (
            network TEXT NOT NULL, txid TEXT NOT NULL, request_id INTEGER NOT NULL UNIQUE,
            PRIMARY KEY (network, txid)
        );
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, network TEXT NOT NULL,
            amount TEXT NOT NULL, kind TEXT NOT NULL, reference TEXT NOT NULL,
            details TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, network, kind, reference)
        );
        CREATE TABLE IF NOT EXISTS chain_checks (
            request_id INTEGER PRIMARY KEY, next_check INTEGER NOT NULL,
            confirmed_amount TEXT
        );
        CREATE TABLE IF NOT EXISTS announcements (
            id INTEGER PRIMARY KEY, operation TEXT NOT NULL UNIQUE, admin INTEGER NOT NULL,
            body TEXT NOT NULL, silent INTEGER NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS announcement_notices (
            notice_id INTEGER PRIMARY KEY, announcement_id INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS announcement_deliveries ON announcement_notices(announcement_id);
        CREATE TABLE IF NOT EXISTS notices (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, body TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending'
        );
    """)


def amount_units(network, text, signed=False):
    precision = DECIMALS[network]
    sign = "-?" if signed else ""
    if not re.fullmatch(rf"{sign}[0-9]{{1,12}}(?:\.[0-9]{{1,{precision}}})?", text):
        raise FinanceError(f"Enter an amount with up to {precision} decimal places.")
    whole, _, fraction = text.lstrip("-").partition(".")
    value = int(whole + fraction.ljust(precision, "0"))
    if not value:
        raise FinanceError("Amount must be nonzero.")
    return -value if text.startswith("-") else value


def display(network, value):
    precision = DECIMALS[network]
    whole, fraction = divmod(abs(value), 10 ** precision)
    sign = "-" if value < 0 else ""
    number = f"{sign}{whole}.{fraction:0{precision}d}".rstrip("0").rstrip(".")
    return f"{number} {ASSETS[network]}"


def normalize_txid(network, value):
    pattern = r"[0-9a-f]{64}" if network == "BTC" else r"0x[0-9a-f]{64}"
    if not re.fullmatch(pattern, value.lower()):
        raise FinanceError("Enter a complete transaction ID for this network.")
    return value.lower()


def fetch(url, payload=None):
    request = Request(url, data=None if payload is None else json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", "User-Agent": "TelegramLedger/1"})
    with urlopen(request, timeout=8) as response:
        data = response.read(2_000_000)
    return json.loads(data)


def verified_amount(network, txid, address):
    try:
        return read_transfer(network, txid, address)
    except (URLError, TimeoutError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, FinanceError):
            raise
        raise FinanceError("The chain provider could not verify this transaction. Try again later.") from error


def btc_address(address):
    return address.lower() if address.lower().startswith("bc1") else address


def read_transfer(network, txid, address):
    if network == "BTC":
        base = os.getenv("BTC_ESPLORA_URL", "https://blockstream.info/api").rstrip("/")
        tx = fetch(f"{base}/tx/{txid}")
        tip = fetch(f"{base}/blocks/tip/height")
        status = tx["status"]
        if not status["confirmed"] or tip - status["block_height"] + 1 < CONFIRMATIONS[network]:
            raise FinanceError("This Bitcoin transfer needs more confirmations.")
        block = f"{base}/block-height/{status['block_height']}"
        with urlopen(block, timeout=8) as response:
            canonical_hash = response.read(128).decode().strip()
        if canonical_hash != status["block_hash"]:
            raise FinanceError("The Bitcoin transfer is no longer in the confirmed chain.")
        value = sum(output["value"] for output in tx["vout"]
                    if btc_address(output.get("scriptpubkey_address", "")) == btc_address(address))
    else:
        endpoint = os.getenv(f"{network}_RPC_URL", PUBLIC_RPC[network])

        def rpc(method, *params):
            response = fetch(endpoint, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            return response["result"]

        if int(rpc("eth_chainId"), 16) != CHAINS[network]:
            raise FinanceError("The RPC provider is connected to the wrong network.")
        tx = rpc("eth_getTransactionByHash", txid)
        receipt = rpc("eth_getTransactionReceipt", txid)
        if not tx or not receipt or int(receipt["status"], 16) != 1:
            raise FinanceError("This transfer has not succeeded on-chain.")
        height = int(receipt["blockNumber"], 16)
        tip = int(rpc("eth_blockNumber"), 16)
        block = rpc("eth_getBlockByNumber", receipt["blockNumber"], False)
        if not block or block["hash"] != receipt["blockHash"] or tip - height + 1 < CONFIRMATIONS[network]:
            raise FinanceError("This transfer needs more confirmations.")
        value = int(tx["value"], 16) if (tx.get("to") or "").lower() == address.lower() else 0
    if value <= 0:
        raise FinanceError("No matching native-asset transfer reached this address.")
    return value


def balance(db, user, network):
    rows = db.execute("SELECT amount FROM ledger WHERE user_id = ? AND network = ?", (user, network))
    return sum(int(value) for value, in rows)


def entry(db, user, network, value, kind, reference, details):
    db.execute(
        "INSERT INTO ledger(user_id,network,amount,kind,reference,details) VALUES (?,?,?,?,?,?)",
        (user, network, str(value), kind, str(reference), details),
    )


def notice(db, user, body):
    db.execute("INSERT INTO notices(user_id,body) VALUES (?,?)", (user, body))


def queue_announcement(db, admin, message, silent, operation):
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id,admin,body,silent FROM announcements WHERE operation=?",
                              (operation,)).fetchone()
        if existing:
            if tuple(existing)[1:] != (admin, message, silent):
                raise FinanceError("This announcement reference was already used.")
            return existing[0]
        announcement = db.execute(
            "INSERT INTO announcements(operation,admin,body,silent) VALUES (?,?,?,?)",
            (operation, admin, message, silent),
        ).lastrowid
        for user, in db.execute("SELECT id FROM users WHERE id > 0"):
            notice_id = db.execute("INSERT INTO notices(user_id,body) VALUES (?,?)",
                                   (user, message)).lastrowid
            db.execute("INSERT INTO announcement_notices VALUES (?,?)", (notice_id, announcement))
        return announcement


def adjust_balance(db, admin, user, network, value, reason, operation, expected):
    """Record a manual correction once, against the balance reviewed by the admin."""
    if not value or not reason.strip():
        raise FinanceError("Enter a nonzero amount and a reason.")
    details = json.dumps({"admin": admin, "reason": reason, "previous": expected})
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM users WHERE id=?", (user,)).fetchone():
            raise FinanceError("Account not found.")
        existing = db.execute(
            "SELECT amount,details FROM ledger WHERE user_id=? AND network=? "
            "AND kind='balance adjustment' AND reference=?", (user, network, operation)
        ).fetchone()
        if existing:
            if tuple(existing) != (str(value), details):
                raise FinanceError("This adjustment reference was already used.")
            return expected + value
        current = balance(db, user, network)
        if current != expected:
            raise FinanceError("The available balance changed. Select the account again to review it.")
        if value < 0 and current + value < 0:
            raise FinanceError("This deduction exceeds the available balance.")
        entry(db, user, network, value, "balance adjustment", operation, details)
        sign = "+" if value > 0 else ""
        notice(db, user, f"Balance adjustment · {sign}{display(network, value)}\n"
                         f"Reason · {escape(reason)}\nAvailable · {display(network, current + value)}")
        return current + value


def get_request(db, request_id):
    row = db.execute(
        "SELECT user_id,kind,network,address,amount,txid,state FROM requests WHERE id = ?",
        (request_id,),
    ).fetchone()
    if not row:
        raise FinanceError("Request not found.")
    return row


def settle(db, request_id, action, proof, verify=verified_amount):
    user, kind, network, address, amount, txid, state = get_request(db, request_id)
    if state != "pending":
        raise FinanceError("This request was already reviewed.")
    if action == "credit" and kind == "deposit":
        value = verify(network, txid, address)
    elif action == "paid" and kind == "withdrawal":
        txid = normalize_txid(network, proof)
        value = verify(network, txid, address)
        if value != int(amount):
            raise FinanceError("The confirmed payout amount differs from the request.")
    elif action != "reject":
        raise FinanceError("This action does not apply to that request.")
    with db:
        changed = db.execute(
            "UPDATE requests SET state = ?, txid = ?, evidence = ? WHERE id = ? AND state = 'pending'",
            (action, txid, proof, request_id),
        ).rowcount
        if not changed:
            raise FinanceError("This request was already reviewed.")
        if action != "reject":
            db.execute("INSERT INTO receipts VALUES (?,?,?)", (network, txid, request_id))
        if action == "credit":
            entry(db, user, network, value, "deposit", request_id, txid)
            notice(db, user, f"Deposit #{request_id} credited · {display(network, value)}")
        elif action == "paid":
            notice(db, user, f"Withdrawal #{request_id} confirmed · {display(network, value)}\n{txid}")
        else:
            if kind == "withdrawal":
                entry(db, user, network, int(amount), "withdrawal released", request_id, proof)
            notice(db, user, f"{kind.title()} #{request_id} declined · {proof}")
    return f"Request #{request_id} updated."


def request_view(db, request_id):
    user, kind, network, address, amount, txid, state = get_request(db, request_id)
    lines = [f"#{request_id} · {kind.title()} · {state}", f"Account · {user}", f"Network · {network}", address]
    if amount:
        lines.append(display(network, int(amount)))
    if txid:
        lines.append(txid)
    confirmed = db.execute("SELECT confirmed_amount FROM chain_checks WHERE request_id=?", (request_id,)).fetchone()
    if confirmed and confirmed[0]:
        lines.append(f"On-chain confirmation · {display(network, int(confirmed[0]))}")
    if state == "pending":
        if kind == "deposit":
            lines.append(f"/credit {request_id} ATTRIBUTION_REFERENCE")
        else:
            lines.append(f"/paid {request_id} TXID")
        lines.append(f"/reject {request_id} REASON")
    return "\n".join(lines)


PORTFOLIO_TITLE = "<b>NORA INVEST  /  PORTFOLIO</b>"
ASSET_TITLE = "<b>NORA INVEST  /  ASSET</b>"
ASSET_NAMES = {"BTC": ("🟠", "Bitcoin"), "ETH": ("🔷", "Ethereum"), "BSC": ("🟡", "BNB")}


def amount_cell(network, value, signed=False):
    number = display(network, value).split()[0]
    if signed and value > 0:
        number = "+" + number
    if len(number) <= 12:
        return number
    whole = number.partition(".")[0]
    if len(whole) > 10:
        sign = "-" if value < 0 else "+" if signed else ""
        digits = str(abs(value))
        exponent = len(digits) - DECIMALS[network] - 1
        return f"~{sign}{digits[0]}.{digits[1:3]}e{exponent}"
    short = number[:11].rstrip(".").rstrip("0") if "." in number[:11] else number[:11]
    if short.lstrip("+-").strip("0."):
        return "~" + short
    sign = "-" if value < 0 else ""
    return f"{'>' if sign else '<'}{sign}0.{('0' * (7 - len(sign)))}1"


def exact_amount_table(network, values, fields):
    labels = []
    for label, key in fields:
        exact = display(network, values[key])
        lines = wrap(exact, width=17, break_on_hyphens=False)
        labels.append(f"{label:<14}{lines[0]:>17}")
        labels.extend(f"{part:>31}" for part in lines[1:])
    return "<pre>" + escape("\n".join(labels)) + "</pre>"


def portfolio(db, user, selected=None):
    totals = {chain: {"available": 0, "deposit": 0, "trade result": 0, "gains": 0, "losses": 0, "held": 0, "paid": 0}
              for chain in ASSETS}
    with db:
        db.execute("BEGIN")
        for network, kind, amount in db.execute(
            "SELECT network,kind,amount FROM ledger WHERE user_id=?", (user,),
        ):
            value = int(amount)
            totals[network]["available"] += value
            if kind in {"deposit", "trade result"}:
                totals[network][kind] += value
            if kind == "trade result":
                totals[network]["gains" if value > 0 else "losses"] += value
        pending = {"deposit": 0, "withdrawal": 0}
        for network, kind, state, amount in db.execute(
            "SELECT network,kind,state,amount FROM requests WHERE user_id=? AND state IN ('pending','paid')",
            (user,),
        ):
            if state == "pending":
                pending[kind] += 1
                if kind == "withdrawal":
                    totals[network]["held"] += int(amount)
            elif kind == "withdrawal":
                totals[network]["paid"] += int(amount)

    stamp = datetime.now(UTC).strftime("%d %b %Y  ·  %H:%M:%S UTC")
    if selected:
        icon, name = ASSET_NAMES[selected]
        values = totals[selected]
        net = values["trade result"]
        marker = "↗" if net > 0 else "↘" if net < 0 else "—"
        rows = [
            ASSET_TITLE, f"{icon} <b>{name} · {ASSETS[selected]}</b>", f"<i>Updated {stamp}</i>",
            "", f"<b>{display(selected, values['available'])}</b> available",
            "", "<b>💼 Account movement</b>",
            exact_amount_table(selected, values, (("Reserved", "held"), ("Deposited", "deposit"), ("Withdrawn", "paid"))),
            "", f"<b>{marker} Realized performance</b>",
            exact_amount_table(selected, values, (("Gains", "gains"), ("Losses", "losses"), ("Net result", "trade result"))),
        ]
        return "\n".join(rows), [[{"text": "↻ Refresh asset", "callback_data": f"/asset {selected}"}, "Portfolio"],
                                  ["Activity", "Withdraw"], ["Main menu"]]

    rows = [PORTFOLIO_TITLE, f"<i>Updated {stamp}</i>", "", "<b>💼 Balances by asset</b>"]
    table = [f"{'Asset':<5}{'Available':>12}{'Realized P/L':>13}", "─" * 30]
    compact = False
    for network in ASSET_NAMES:
        values = totals[network]
        available = amount_cell(network, values["available"])
        realized = amount_cell(network, values["trade result"], signed=True)
        compact |= available[0] in "~<>" or realized[0] in "~<>"
        table.append(f"{ASSETS[network]:<5}{available:>12}{realized:>13}")
    rows.append("<pre>" + escape("\n".join(table)) + "</pre>")
    if compact:
        rows.append("<i>Open an asset for exact amounts.</i>")
    rows.extend(["", "<b>⏳ Pending requests</b>",
                 f"📥 {pending['deposit']} deposits  ·  📤 {pending['withdrawal']} withdrawals"])
    if not any(values["deposit"] or values["available"] or values["trade result"] for values in totals.values()):
        rows.extend(["", "<i>Your balances update after your first confirmed credit.</i>"])
    return "\n".join(rows), [
        [f"/asset {chain}" for chain in ASSETS], ["Deposit", "Withdraw"],
        ["Activity", "/balance"], ["Main menu"],
    ]


def activity(db, user):
    rows = db.execute(
        "SELECT kind,network,amount,reference,created FROM ledger WHERE user_id=? ORDER BY id DESC LIMIT 12",
        (user,),
    ).fetchall()
    entries = []
    for kind, network, amount, reference, created in rows:
        value = int(amount)
        signed = ("+" if value > 0 else "") + display(network, value)
        entries.append(f"{'↗' if value >= 0 else '↘'} <b>{escape(kind.title())}  ·  {signed}</b>\n"
                       f"<i>{created} UTC</i>  ·  <code>{escape(reference)}</code>")
    requests = db.execute(
        "SELECT id,kind,network,state FROM requests WHERE user_id=? ORDER BY id DESC LIMIT 8", (user,),
    )
    labels = {"pending": "In review", "credit": "Credited", "paid": "Paid", "reject": "Declined",
              "draft": "Awaiting confirmation", "expired": "Expired"}
    updates = [f"#{request_id}  ·  {kind.title()}  ·  {ASSETS[network]}  ·  {labels.get(state, state)}"
               for request_id, kind, network, state in requests]
    sections = ["<b>NORA INVEST  /  ACTIVITY</b>", "🧾 <b>Transaction history</b>"]
    if entries:
        sections.extend(["", "<b>Ledger entries</b>", "\n\n".join(entries)])
    if updates:
        sections.extend(["", "<b>Request status</b>", "\n".join(updates)])
    if not entries and not updates:
        sections.extend(["", "Your deposits, withdrawals, and trade results will appear here."])
    return "\n".join(sections)


def lock_withdrawal_account(db, user):
    if not db.execute("UPDATE users SET id=id WHERE id=?", (user,)).rowcount:
        raise FinanceError("Start the Nora Invest bot first.")


def check_money_requests(db, user):
    if db.execute("SELECT 1 FROM account_controls WHERE user_id=? AND suspended=1", (user,)).fetchone():
        raise FinanceError("New money requests are paused. Use Help to contact support.")


def preview_withdrawal(db, user, network, address, value, *, reuse=False):
    with db:
        lock_withdrawal_account(db, user)
        check_money_requests(db, user)
        if value > balance(db, user, network):
            raise FinanceError("Insufficient available balance.")
        if reuse:
            row = db.execute("SELECT id FROM requests WHERE user_id=? AND kind='withdrawal' AND state='draft' "
                             "AND network=? AND address=? AND amount=? ORDER BY id DESC LIMIT 1",
                             (user, network, address, str(value))).fetchone()
            if row:
                return row[0]
        db.execute("UPDATE requests SET state='expired' WHERE user_id=? AND kind='withdrawal' AND state='draft'",
                   (user,))
        return db.execute("INSERT INTO requests(user_id,kind,network,address,amount,state) "
                          "VALUES (?,'withdrawal',?,?,?,'draft')",
                          (user, network, address, str(value))).lastrowid


def finish_withdrawal(db, user, request, *, confirm, retry=False):
    with db:
        lock_withdrawal_account(db, user)
        target, kind, network, address, amount, _, state = get_request(db, request)
        if target != user or kind != "withdrawal":
            raise FinanceError("This withdrawal preview is unavailable.")
        allowed_replay = {"pending", "paid", "reject"} if confirm else {"expired"}
        if retry and state in allowed_replay:
            return network, int(amount)
        if state != "draft":
            raise FinanceError("This withdrawal preview is unavailable.")
        if confirm:
            check_money_requests(db, user)
            if int(amount) > balance(db, user, network):
                raise FinanceError("Insufficient available balance.")
            entry(db, user, network, -int(amount), "withdrawal reserved", request, address)
        db.execute("UPDATE requests SET state=? WHERE id=?", ("pending" if confirm else "expired", request))
        return network, int(amount)


def handle(db, user, admin_id, command, args, valid_address):
    if command in {"/portfolio", "/balance"}:
        return portfolio(db, user)
    if command == "/asset":
        if len(args) != 1 or args[0].upper() not in ASSETS:
            raise FinanceError("Choose BTC, ETH, or BNB from Portfolio.")
        return portfolio(db, user, args[0].upper())
    if command == "/activity":
        return activity(db, user), [[{"text": "🔎 Track requests", "callback_data": "/track"}], ["Portfolio", "Deposit"], ["Withdraw", "Main menu"]]
    if command == "/help":
        return ("<b>NORA INVEST  /  HELP</b>\n\n"
                "📥 <b>Deposits</b>\nSave your receipt. A confirmed transfer still needs to be matched to your account.\n\n"
                "📤 <b>Withdrawals</b>\nReview the network, amount, and address before confirming.\n\n"
                "🪪 <b>Identity</b>\nUse Account to submit your ID for manual review. "
                "Never share a wallet seed phrase."), [[{"text": "💬 Contact support", "callback_data": "/support"}], ["Deposit", "Withdraw"], ["Account", "Main menu"]]
    if command == "/withdraw" and not args:
        lines = ["<b>NORA INVEST  /  WITHDRAW</b>", "", "📤 <b>Available to withdraw</b>"]
        for network, (icon, name) in ASSET_NAMES.items():
            lines.append(f"{icon} {name}  ·  <b>{display(network, balance(db, user, network))}</b>")
        lines.extend(["", "<b>Create a withdrawal</b>", "<code>/withdraw NETWORK AMOUNT ADDRESS</code>",
                      "Use BTC, ETH, or BSC. Review the destination before confirming."])
        return "\n".join(lines), [["Portfolio", "Activity"], ["Main menu"]]
    if command == "/confirmwithdraw":
        if len(args) != 1:
            raise FinanceError("Use the confirmation command from your withdrawal preview.")
        request = int(args[0])
        network, amount = finish_withdrawal(db, user, request, confirm=True)
        return f"Withdrawal #{request} requested · {display(network, int(amount))} reserved.", [
            [{"text": "🔎 Track withdrawal", "callback_data": f"/track {request}"}], ["Portfolio"],
        ]
    if command in {"/claim", "/withdraw"}:
        if not args or args[0].upper() not in ASSETS:
            raise FinanceError("Choose BTC, ETH, or BSC.")
        network = args[0].upper()
        if command == "/claim":
            if len(args) != 2:
                raise FinanceError("Use /claim NETWORK TXID.")
            txid = normalize_txid(network, args[1])
            with db:
                db.execute("UPDATE users SET id=id WHERE id=?", (user,))
                if db.execute("SELECT 1 FROM account_controls WHERE user_id=? AND suspended=1", (user,)).fetchone():
                    raise FinanceError("New money requests are paused. Use Help to contact support.")
                row = db.execute("SELECT address FROM wallets WHERE network=?", (network,)).fetchone()
                if not row:
                    raise FinanceError("Deposits for this network are unavailable.")
                if db.execute("SELECT 1 FROM receipts WHERE network=? AND txid=?", (network, txid)).fetchone():
                    raise FinanceError("This transaction has already been reconciled.")
                request = db.execute(
                    "INSERT INTO requests(user_id,kind,network,address,txid) VALUES (?,'deposit',?,?,?)",
                    (user, network, row[0], txid),
                ).lastrowid
            return f"Deposit claim #{request} submitted for review.", [
                [{"text": "🔎 Track deposit", "callback_data": f"/track {request}"}], ["Activity", "Portfolio"],
            ]
        if len(args) != 3 or not valid_address(network, args[2]):
            raise FinanceError("Use /withdraw NETWORK AMOUNT VALID_DESTINATION_ADDRESS.")
        value = amount_units(network, args[1])
        address = args[2]
        request = preview_withdrawal(db, user, network, address, value)
        return (f"<b>NORA INVEST  /  WITHDRAW</b>\n\n📤 <b>Review withdrawal #{request}</b>\n"
                f"Amount · <b>{display(network, value)}</b>\nNetwork · {network}\n"
                f"Destination\n<code>{address}</code>\n\n"
                "Confirm to reserve this amount. The admin sends the payout and records its transaction ID."), [
            [f"/confirmwithdraw {request}"], ["Main menu"]
        ]
    if user != admin_id:
        return None
    if command == "/review":
        if args:
            return request_view(db, int(args[0])), None
        rows = db.execute(
            "SELECT id,kind,network FROM requests WHERE state='pending' ORDER BY id LIMIT 15",
        ).fetchall()
        if not rows:
            return "No pending requests.", None
        return "\n".join(f"#{i} · {kind.title()} · {network}" for i, kind, network in rows), [
            [f"/review {i}"] for i, _, _ in rows
        ]
    if command in {"/credit", "/paid", "/reject"}:
        if len(args) < 2 or len(" ".join(args[1:])) > 200:
            raise FinanceError("Provide the request ID and a transaction ID, attribution reference, or reason.")
        return settle(db, int(args[0]), command[1:], " ".join(args[1:])), None
    if command == "/trade":
        if len(args) != 5 or args[1].upper() not in ASSETS:
            return "Record a realized trade allocation after fees.\n/trade USER_ID NETWORK SIGNED_AMOUNT PAIR EXECUTION_REFERENCE", None
        account, network, amount, pair, reference = args
        network, pair = network.upper(), pair.upper()
        if not re.fullmatch(r"[A-Z0-9]{2,12}/[A-Z0-9]{2,12}", pair) or not re.fullmatch(r"[A-Za-z0-9_.:-]{3,80}", reference):
            raise FinanceError("Use a pair such as ETH/USDT and an external execution reference.")
        target = int(account)
        value = amount_units(network, amount, signed=True)
        with db:
            if not db.execute("UPDATE users SET id=id WHERE id=?", (target,)).rowcount:
                raise FinanceError("The user must start the bot first.")
            if db.execute("SELECT 1 FROM trade_batches WHERE network=? AND reference=? AND state='posted'",
                          (network, reference)).fetchone():
                raise FinanceError("This execution reference was already posted as a batch.")
            if value < 0 and -value > balance(db, target, network):
                raise FinanceError("This loss exceeds available balance. Reconcile outstanding withdrawals first.")
            entry(db, target, network, value, "trade result", reference, pair)
            notice(db, target, f"Realized {'profit' if value > 0 else 'loss'} · {pair}\n{display(network, value)} after fees\nExecution reference · {reference}")
        return f"Trade allocation recorded · {display(network, value)}.", None
    return None



def check_next_claim(db, admin, verify=verified_amount):
    pending = db.execute("""
        SELECT requests.id,user_id,network,txid,address FROM requests
        LEFT JOIN chain_checks ON requests.id=chain_checks.request_id
        WHERE kind='deposit' AND state='pending' AND confirmed_amount IS NULL
        AND COALESCE(next_check,0) <= unixepoch() ORDER BY COALESCE(next_check,0), requests.id LIMIT 1
    """).fetchone()
    if not pending:
        return
    request_id, user, network, txid, address = pending
    try:
        amount = str(verify(network, txid, address))
    except FinanceError:
        amount = None
    with db:
        db.execute("""
            INSERT INTO chain_checks VALUES (?, unixepoch()+120, ?)
            ON CONFLICT(request_id) DO UPDATE SET
            next_check=excluded.next_check, confirmed_amount=excluded.confirmed_amount
        """, (request_id, amount))
        if amount is not None:
            label = display(network, int(amount))
            notice(db, user, f"🔎 Deposit #{request_id} confirmed on-chain · {label}\nAwaiting account attribution.")
            notice(db, admin, f"Deposit #{request_id} confirmed on-chain · {label}\n/review {request_id}")
