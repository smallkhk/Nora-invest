from html import escape

import branding
import finance

WITHDRAW = "<b>NORA INVEST  /  WITHDRAW</b>"
ADMIN = "<b>NORA INVEST  /  ADMIN</b>"


def button(text, callback):
    return {"text": text, "callback_data": callback}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS chat_steps (
            user_id INTEGER PRIMARY KEY, step TEXT NOT NULL, network TEXT, value TEXT
        );
        CREATE TABLE IF NOT EXISTS withdrawal_addresses (
            user_id INTEGER NOT NULL, network TEXT NOT NULL, address TEXT NOT NULL,
            PRIMARY KEY (user_id, network)
        );
    """)


def clear(db, user):
    with db:
        db.execute("DELETE FROM chat_steps WHERE user_id=?", (user,))
        db.execute("UPDATE profiles SET editing=NULL WHERE user_id=?", (user,))


def step(db, user, name, network=None, value=None):
    with db:
        db.execute("UPDATE profiles SET editing=NULL WHERE user_id=?", (user,))
        db.execute("INSERT OR REPLACE INTO chat_steps VALUES (?,?,?,?)", (user, name, network, value))


def withdrawal(db, user, command, args, message, current, address_valid):
    if command == "/withdraw" and not args:
        clear(db, user)
        lines = [WITHDRAW, "", "📤 <b>Choose what to withdraw</b>"]
        choices = []
        for network, (icon, name) in finance.ASSET_NAMES.items():
            amount = finance.display(network, finance.balance(db, user, network))
            choices.append([button(f"{icon} {name} · {amount}", f"/wallet_pick {network}")])
        return "\n".join(lines + ["Tap an asset to choose a payout wallet."]), choices + [["Portfolio", "Main menu"]]
    if command in {"/wallet_pick", "/wallet_add", "/wallet_use"}:
        if len(args) != 1 or args[0] not in finance.ASSETS:
            raise finance.FinanceError("Choose a network from Withdraw.")
        network = args[0]
        name = finance.ASSET_NAMES[network][1]
        saved = db.execute(
            "SELECT address FROM withdrawal_addresses WHERE user_id=? AND network=?", (user, network),
        ).fetchone()
        if command == "/wallet_pick":
            clear(db, user)
            rows = [WITHDRAW, "", f"👛 <b>{name} payout wallet</b>"]
            buttons = []
            if saved:
                rows.extend(["Saved address", f"<code>{saved[0]}</code>"])
                buttons.append([button("✅ Use saved address", f"/wallet_use {network}")])
            else:
                rows.append("Add the wallet address you want to withdraw to.")
            buttons.append([button("✏️ Change address" if saved else "➕ Add wallet address", f"/wallet_add {network}")])
            return "\n".join(rows), buttons + [["Withdraw"]]
        if command == "/wallet_add":
            step(db, user, "withdraw_address", network)
            return f"{WITHDRAW}\n\n➕ <b>Save a {name} address</b>\nPaste your wallet address in this chat.", [
                [button("Cancel", f"/wallet_pick {network}")]]
        if not saved:
            raise finance.FinanceError("Add a wallet address first.")
        return amount_prompt(db, user, network, saved[0])
    if not command.startswith("/") and current and current[0] in {"withdraw_address", "withdraw_amount"}:
        mode, network, address = current
        if mode == "withdraw_address":
            address = message.strip()
            if not address_valid(network, address):
                return f"{WITHDRAW}\n\n⚠️ <b>Address could not be validated</b>\nPaste a valid {finance.ASSET_NAMES[network][1]} mainnet address.", [
                    [button("Cancel", f"/wallet_pick {network}")]]
            with db:
                db.execute("INSERT OR REPLACE INTO withdrawal_addresses VALUES (?,?,?)", (user, network, address))
            return amount_prompt(db, user, network, address, saved=True)
        try:
            amount = finance.amount_units(network, message.strip())
            if amount > finance.balance(db, user, network):
                raise finance.FinanceError("That exceeds your available balance.")
        except finance.FinanceError as error:
            return f"{WITHDRAW}\n\n⚠️ {escape(str(error))}\nEnter another amount or tap Back.", [
                [button("Back to wallet", f"/wallet_pick {network}")]]
        body, choices = finance.handle(db, user, user, "/withdraw", [network, message.strip(), address], address_valid)
        confirmation = choices[0][0]
        request_id = confirmation.split()[1]
        clear(db, user)
        return body, [[confirmation], [button("Cancel withdrawal", f"/cancel_withdraw {request_id}")]]
    if command == "/cancel_withdraw":
        if len(args) == 1 and args[0].isdigit() and len(args[0]) <= 15:
            with db:
                db.execute("UPDATE requests SET state='expired' WHERE id=? AND user_id=? AND kind='withdrawal' AND state='draft'",
                           (args[0], user))
        clear(db, user)
        return f"{WITHDRAW}\n\nWithdrawal preview closed.", [["Withdraw", "Portfolio"]]
    return None


def amount_prompt(db, user, network, address, saved=False):
    available = finance.balance(db, user, network)
    buttons = [[button("Back to wallet", f"/wallet_pick {network}")]]
    status = "✅ Wallet address saved.\n\n" if saved else ""
    if available <= 0:
        clear(db, user)
        return (f"{WITHDRAW}\n\n{status}💰 <b>No {finance.ASSETS[network]} available to withdraw</b>\n"
                f"Destination\n<code>{address}</code>"), buttons + [["Portfolio"]]
    step(db, user, "withdraw_amount", network, address)
    return (f"{WITHDRAW}\n\n{status}💰 <b>Enter the amount</b>\n"
            f"Available · <b>{finance.display(network, available)}</b>\n"
            f"Destination\n<code>{address}</code>\n\nSend the amount as a number, for example <code>0.01</code>."), buttons


def admin_flow(db, admin, command, args, message, current, address_valid):
    if command == "/admin":
        clear(db, admin)
        pending = dict(db.execute("SELECT kind,COUNT(*) FROM requests WHERE state='pending' GROUP BY kind"))
        identity = db.execute("SELECT COUNT(*) FROM identity_reviews WHERE state='pending'").fetchone()[0]
        return (f"{ADMIN}\n\n🔐 <b>Operations dashboard</b>\n"
                f"📥 {pending.get('deposit', 0)} deposits  ·  📤 {pending.get('withdrawal', 0)} withdrawals\n"
                f"🪪 {identity} identity reviews pending"), [
            [button("📥 Deposits", "/admin_queue deposit"), button("📤 Withdrawals", "/admin_queue withdrawal")],
            [button("🪪 Identity", "/identity_queue"), button("👛 Wallets", "/admin_wallets")],
            [button("📈 Allocate trade", "/ops_trade"), button("📒 Reconcile", "/ops_reconcile")],
            [button("👥 Manage users", "/ops_users"), button("🎨 Brand name", "/admin_brand")], ["Main menu"],
        ]
    if command == "/admin_brand":
        step(db, admin, "admin_brand_input")
        return (f"{ADMIN}\n\n🎨 <b>Brand name</b>\nCurrent · {escape(branding.name(db))}\n"
                "Send the name you want displayed in the bot and Mini App."), [["Admin"]]
    if current and current[0] == "admin_brand_input" and not command.startswith("/"):
        try:
            value = branding.update(db, message, admin)
        except ValueError as error:
            return f"{ADMIN}\n\n⚠️ {escape(str(error))}", [["Admin"]]
        clear(db, admin)
        return f"{ADMIN}\n\n✅ Brand name saved · <b>{escape(value)}</b>", [["Admin"]]
    if command == "/admin_queue" and len(args) == 1 and args[0] in {"deposit", "withdrawal"}:
        clear(db, admin)
        kind = args[0]
        rows = db.execute("SELECT id,network,user_id FROM requests WHERE kind=? AND state='pending' ORDER BY id LIMIT 15", (kind,)).fetchall()
        buttons = [[button(f"#{request} · {network} · Account {user}", f"/admin_request {request}")] for request, network, user in rows]
        return f"{ADMIN}\n\n<b>{kind.title()} queue</b>\n" + ("Choose a request to review." if rows else "No pending requests."), buttons + [["Admin"]]
    if command == "/admin_request" and len(args) == 1 and args[0].isdigit() and len(args[0]) <= 15:
        clear(db, admin)
        request = int(args[0])
        user, kind, network, address, amount, txid, status = finance.get_request(db, request)
        body = f"{ADMIN}\n\n<b>{kind.title()} #{request}</b>\nAccount · {user}\nNetwork · {network}\n<code>{address}</code>"
        if amount:
            body += f"\nAmount · <b>{finance.display(network, int(amount))}</b>"
        if txid:
            body += f"\nTransaction\n<code>{escape(txid)}</code>"
        checked = db.execute("SELECT confirmed_amount FROM chain_checks WHERE request_id=?", (request,)).fetchone()
        if checked and checked[0]:
            body += f"\n✅ Confirmed on-chain · {finance.display(network, int(checked[0]))}"
        buttons = []
        if status == "pending":
            action = "credit" if kind == "deposit" else "paid"
            buttons.append([button("✅ Credit deposit" if kind == "deposit" else "✅ Record payout", f"/admin_decide {action} {request}"),
                            button("Decline", f"/admin_decide reject {request}")])
        return body, buttons + [["Admin"]]
    if command == "/admin_decide" and len(args) == 2 and args[0] in {"credit", "paid", "reject"} and args[1].isdigit() and len(args[1]) <= 15:
        action, request = args
        _, kind, _, _, _, _, status = finance.get_request(db, int(request))
        if status != "pending" or (action != "reject" and (action == "credit") != (kind == "deposit")):
            raise finance.FinanceError("This action is unavailable for that request.")
        step(db, admin, "admin_decision", action, request)
        prompts = {"credit": "Enter the reference that matches this deposit to the user.",
                   "paid": "Enter the transaction ID of the payout you already sent.",
                   "reject": "Enter the reason to share with the user."}
        return f"{ADMIN}\n\n<b>Request #{request}</b>\n{prompts[action]}", [[button("Cancel", f"/admin_request {request}")]]
    if command == "/admin_wallets":
        clear(db, admin)
        rows = dict(db.execute("SELECT network,address FROM wallets"))
        buttons = [[button(f"{'🟢' if network in rows else '⚪'} {name}",
                           f"/admin_wallet {network}")] for network, (_, name) in finance.ASSET_NAMES.items()]
        return f"{ADMIN}\n\n👛 <b>Deposit wallets</b>\nChoose a network to manage its address.", buttons + [["Admin"]]
    if command in {"/admin_wallet", "/admin_address", "/admin_disable", "/admin_disable_yes"} and len(args) == 1 and args[0] in finance.ASSETS:
        network = args[0]
        name = finance.ASSET_NAMES[network][1]
        clear(db, admin)
        if command == "/admin_address":
            step(db, admin, "admin_address", network)
            return f"{ADMIN}\n\n✏️ <b>{name} deposit address</b>\nPaste the new mainnet address.", [[button("Cancel", f"/admin_wallet {network}")]]
        if command == "/admin_disable":
            return f"{ADMIN}\n\nDisable {name} deposits?", [[button("Confirm disable", f"/admin_disable_yes {network}")], [button("Cancel", f"/admin_wallet {network}")]]
        if command == "/admin_disable_yes":
            with db:
                db.execute("DELETE FROM wallets WHERE network=?", (network,))
        row = db.execute("SELECT address FROM wallets WHERE network=?", (network,)).fetchone()
        address = f"🟢 Configured\n<code>{row[0]}</code>" if row else "⚪ Disabled"
        buttons = [[button("✏️ Change address" if row else "➕ Set address", f"/admin_address {network}")]]
        if row:
            buttons.append([button("Disable deposits", f"/admin_disable {network}")])
        return f"{ADMIN}\n\n👛 <b>{name} deposit wallet</b>\n{address}", buttons + [[button("Wallets", "/admin_wallets")]]
    if command == "/admin_trade":
        step(db, admin, "admin_trade")
        return (f"{ADMIN}\n\n📈 <b>Record a realized allocation</b>\n"
                "Send the account ID, network, signed amount, pair, and execution reference on one line.\n"
                "<code>12345678 ETH -0.01 ETH/USDT trade-145</code>"), [["Admin"]]
    if not command.startswith("/") and current:
        mode, network, value = current
        if mode == "admin_address":
            address = message.strip()
            if not address_valid(network, address):
                return f"{ADMIN}\n\n⚠️ Paste a valid {finance.ASSET_NAMES[network][1]} mainnet address.", [
                    [button("Cancel", f"/admin_wallet {network}")]]
            with db:
                db.execute("INSERT OR REPLACE INTO wallets VALUES (?,?)", (network, address))
            clear(db, admin)
            return f"{ADMIN}\n\n✅ Deposit wallet saved.\n<code>{address}</code>", [[button("Wallets", "/admin_wallets")], ["Admin"]]
        if mode == "admin_decision":
            reply = finance.handle(db, admin, admin, "/" + network, [value, *message.split()], address_valid)
            clear(db, admin)
            return f"{ADMIN}\n\n✅ {escape(reply[0])}", [["Admin"]]
        if mode == "admin_trade":
            args = message.split()
            if len(args) != 5:
                return f"{ADMIN}\n\n⚠️ Send all five fields shown above.", [["Admin"]]
            reply = finance.handle(db, admin, admin, "/trade", args, address_valid)
            if args[1].upper() in finance.ASSETS:
                clear(db, admin)
            return f"{ADMIN}\n\n{escape(reply[0])}", [["Admin"]]
    return None


def handle(db, user, admin, command, args, message, address_valid):
    current = db.execute("SELECT step,network,value FROM chat_steps WHERE user_id=?", (user,)).fetchone()
    if user == admin:
        result = admin_flow(db, user, command, args, message, current, address_valid)
        if result:
            return result
    if command == "/deposit_claim" and len(args) == 1 and args[0] in finance.ASSETS:
        step(db, user, "deposit_claim", args[0])
        return ("<b>NORA INVEST  /  DEPOSIT</b>\n\n🔎 <b>Submit transaction</b>\n"
                "Paste the transaction ID from your wallet or exchange receipt."), [["Deposit", "Main menu"]]
    if not command.startswith("/") and current and current[0] == "deposit_claim":
        network = current[1]
        try:
            body, buttons = finance.handle(db, user, admin, "/claim", [network, message.strip()], address_valid)
        except finance.FinanceError as error:
            return f"<b>NORA INVEST  /  DEPOSIT</b>\n\n⚠️ {escape(str(error))}", [["Deposit", "Main menu"]]
        clear(db, user)
        return f"<b>NORA INVEST  /  DEPOSIT</b>\n\n✅ {escape(body)}", buttons
    result = withdrawal(db, user, command, args, message, current, address_valid)
    if result:
        return result
    if command.startswith("/") and current:
        clear(db, user)
    return None
