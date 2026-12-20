import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.error import URLError
from urllib.request import Request, urlopen

import branding
import finance
import inbox
import flows
import operations
import profiles

NETWORKS = {
    "BTC": ("Bitcoin", "BTC"),
    "ETH": ("Ethereum", "ETH"),
    "BSC": ("BNB Smart Chain", "BNB"),
}
BUTTONS = {
    "Deposit": ("📥 Deposit", "/deposit"),
    "Portfolio": ("📊 Portfolio", "/portfolio"),
    "Activity": ("🧾 Activity", "/activity"),
    "Account": ("👤 Account", "/account"),
    "Withdraw": ("📤 Withdraw", "/withdraw"),
    "Help": ("💬 Help", "/help"),
    "Admin": ("🔐 Admin dashboard", "/admin"),
    "Pending requests": ("📋 Pending requests", "/review"),
    "Record trade": ("📝 Record trade", "/trade"),
    "Main menu": ("🏠 Main menu", "/start"),
}
PROFILE_BUTTONS = {
    "/set_full_name": "✏️ Full name",
    "/set_email": "✉️ Email",
    "/identity": "🪪 Verify identity",
    "/identity_queue": "🪪 Identity review",
}
WELCOME = (
    "☁️ Nora Invest\n\n"
    "Welcome. Your account is ready. Use the buttons below to view your portfolio, "
    "review transactions, or open your account details.\n\n"
    "📥 Open Deposit to see the supported networks and their current status."
)
COVER = Path(__file__).with_name("welcome.jpg")
PORTFOLIO_COVER = Path(__file__).with_name("portfolio.jpg")
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def valid_address(network, address):
    if network in {"ETH", "BSC"}:
        return bool(re.fullmatch(r"0x[0-9a-fA-F]{40}", address)) and int(address[2:], 16) > 0
    if re.fullmatch(r"[13][1-9A-HJ-NP-Za-km-z]{25,34}", address):
        number = 0
        for char in address:
            number = number * 58 + BASE58.index(char)
        leading = len(address) - len(address.lstrip("1"))
        decoded = bytes(leading) + number.to_bytes((number.bit_length() + 7) // 8, "big")
        return len(decoded) == 25 and decoded[-4:] == hashlib.sha256(
            hashlib.sha256(decoded[:-4]).digest()
        ).digest()[:4]
    if not re.fullmatch(r"bc1[" + BECH32 + r"]{7,87}", address.lower()):
        return False
    if address != address.lower() and address != address.upper():
        return False
    values = [BECH32.index(char) for char in address.lower()[3:]]
    version = values[0]
    program_bits = 5 * (len(values) - 7)
    length, padding = divmod(program_bits, 8)
    if version > 16 or not 2 <= length <= 40 or padding >= 5:
        return False
    if values[-7] & ((1 << padding) - 1) or (version == 0 and length not in {20, 32}):
        return False
    checksum = 1
    for value in [3, 3, 0, 2, 3, *values]:
        top = checksum >> 25
        checksum = ((checksum & 0x1FFFFFF) << 5) ^ value
        for bit, generator in enumerate((0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3)):
            if top & (1 << bit):
                checksum ^= generator
    return checksum == (1 if version == 0 else 0x2bc830a3)


def open_store(path, *, check_same_thread=True):
    db = sqlite3.connect(path, check_same_thread=check_same_thread)
    db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS wallets (network TEXT PRIMARY KEY, address TEXT NOT NULL)")
    finance.initialize(db)
    branding.initialize(db)
    profiles.initialize(db)
    flows.initialize(db)
    operations.initialize(db)
    inbox.initialize(db)
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS refreshed_menu (user_id INTEGER PRIMARY KEY)")
    return db


def reply(db, user_id, admin_id, message):
    with db:
        db.execute("INSERT OR IGNORE INTO users VALUES (?)", (user_id,))
    if message.strip().casefold() in {"balance", "check balance", "my balance"}:
        message = "/balance"
    command, *args = BUTTONS.get(message, ("", message))[1].split()
    command = command.split("@", 1)[0]
    if command == "/launch":
        command = "/start"
        message = " ".join((command, *args))
    try:
        result = operations.handle(db, user_id, admin_id, command, args, message)
        if result is not None:
            return result
        result = flows.handle(db, user_id, admin_id, command, args, message, valid_address)
        if result is not None:
            return result
        result = profiles.handle(db, user_id, admin_id, message, command, args)
        if result is not None:
            return result
        result = finance.handle(db, user_id, admin_id, command, args, valid_address)
    except finance.FinanceError as error:
        return str(error), None
    except (ValueError, OverflowError):
        return "Check the ID or amount and try again.", None
    except sqlite3.IntegrityError:
        return "That claim, transaction, or trade allocation has already been recorded.", None
    if result is not None:
        return result
    if command in {"/setwallet", "/disablewallet"} and user_id == admin_id:
        expected = 2 if command == "/setwallet" else 1
        if len(args) != expected or args[0].upper() not in NETWORKS:
            return "Choose BTC, ETH, or BSC. See /admin for command formats.", None
        network = args[0].upper()
        if command == "/disablewallet":
            with db:
                db.execute("DELETE FROM wallets WHERE network = ?", (network,))
            return f"{NETWORKS[network][0]} deposits disabled.", None
        address = args[1]
        if not valid_address(network, address):
            return f"Enter a valid mainnet address for {NETWORKS[network][0]}.", None
        with db:
            db.execute("INSERT INTO wallets VALUES (?, ?) ON CONFLICT(network) DO UPDATE SET address = excluded.address", (network, address))
        return f"{NETWORKS[network][0]} deposit wallet saved.\n{address}", None
    if command == "/deposit":
        wallets = dict(db.execute("SELECT network, address FROM wallets"))
        title = "<b>NORA INVEST  /  DEPOSIT</b>"
        live = os.getenv("TELEGRAM_ENABLE_DEPOSITS") == "1"
        navigation = [["Portfolio", "Activity"], ["Main menu"]]
        if not args:
            choices = [[f"/deposit {code}"] for code in NETWORKS if code in wallets]
            state = "Choose a network to see its current deposit address." if choices else "No deposit wallets are configured."
            availability = "" if live else "\n\n⚠️ Deposits are in test mode. Please wait before sending funds."
            return f"{title}\n\n📥 <b>Deposit crypto</b>\n{state}{availability}", choices + navigation
        network = args[0].upper()
        if network not in wallets:
            return f"{title}\n\n⚠️ This network is unavailable.", [["Deposit"], *navigation]
        name, asset = NETWORKS[network]
        address = wallets[network]
        instructions = (
            f"Send native {asset} on {name} only. Save your transfer receipt.\n"
            "Tap Submit transaction to send the transaction ID."
            if live else "⚠️ Deposits are in test mode. Please wait before sending funds."
        )
        buttons = [["Deposit", "Activity"], ["Portfolio", "Main menu"]]
        if live:
            buttons.insert(0, [{"text": "📋 Copy address", "copy_text": {"text": address}},
                               {"text": "🔎 Submit transaction", "callback_data": f"/deposit_claim {network}"}])
        return f"{title}\n\n📥 <b>{name} · {asset}</b>\n\nDeposit address\n<code>{address}</code>\n\n{instructions}", buttons
    choices = [["Portfolio", "Deposit"], ["Withdraw", "Activity"], ["Account", "Help"]]
    if user_id == admin_id:
        choices.append(["Admin"])
    return WELCOME, choices


def inline_keyboard(keyboard):
    rows = []
    for row in keyboard or [["Main menu"]]:
        buttons = []
        for action in row:
            if isinstance(action, dict):
                buttons.append(action)
                continue
            if action.startswith("/deposit "):
                code = action.split()[1]
                text = f"{NETWORKS[code][0]} · {NETWORKS[code][1]}"
            elif action.startswith("/asset "):
                network = action.split()[1]
                text = f"{finance.ASSET_NAMES[network][0]} {finance.ASSETS[network]}"
            elif action == "/balance":
                text = "↻ Refresh"
            elif action.startswith("/review "):
                text = f"Review #{action.split()[1]}"
            elif action.startswith("/confirmwithdraw "):
                text = "✅ Confirm withdrawal"
            elif action.startswith("/identity_approve "):
                text = "✅ Approve ID"
            elif action.startswith("/identity_decline "):
                text = "Decline"
            elif action in PROFILE_BUTTONS:
                text = PROFILE_BUTTONS[action]
            else:
                text, action = BUTTONS[action]
            buttons.append({"text": text, "callback_data": action})
        rows.append(buttons)
    return {"inline_keyboard": rows}


def send_cover(token, chat_id, caption, markup, cover=COVER, parse_mode=None):
    boundary = uuid.uuid4().hex
    fields = {
        "chat_id": str(chat_id),
        "caption": caption,
        "reply_markup": json.dumps(markup),
    }
    if parse_mode:
        fields["parse_mode"] = parse_mode
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        for key, value in fields.items()
    ]
    parts.extend([
        f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="{cover.name}"\r\n'
        "Content-Type: image/jpeg\r\n\r\n".encode(),
        cover.read_bytes(),
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    request = Request(
        f"https://api.telegram.org/bot{token}/sendPhoto", data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urlopen(request, timeout=40) as response:
        return json.load(response)["result"]


def run(token, admin_id, db):
    def telegram(method, **params):
        request = Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=40) as response:
            return json.load(response)["result"]

    def refresh_keyboard(user_id):
        if db.execute("SELECT 1 FROM refreshed_menu WHERE user_id=?", (user_id,)).fetchone():
            return
        telegram("sendMessage", chat_id=user_id, text=f"☁️ Your {branding.name(db)} menu is ready below.",
                 reply_markup={"remove_keyboard": True})
        with db:
            db.execute("INSERT OR IGNORE INTO refreshed_menu VALUES (?)", (user_id,))

    def deliver_identity(user_id, message):
        try:
            submission = profiles.reserve_upload(db, user_id, message)
        except ValueError as error:
            telegram("sendMessage", chat_id=user_id, text=str(error))
            return
        if not submission:
            telegram("sendMessage", chat_id=user_id, text="Open Account → Verify identity before uploading an ID.")
            return
        review_id, full_name = submission
        markup = inline_keyboard([[f"/identity_approve {review_id}", f"/identity_decline {review_id}"]])
        try:
            sent = telegram(
                "copyMessage", from_chat_id=user_id, chat_id=admin_id, message_id=message["message_id"],
                protect_content=True, caption=f"🪪 Identity review #{review_id}\n{full_name}\nAccount · {user_id}",
                reply_markup=markup,
            )
        except URLError:
            profiles.cancel_upload(db, review_id)
            telegram("sendMessage", chat_id=user_id, text="The ID could not be delivered for review. Try again shortly.")
            return
        profiles.finish_upload(db, review_id, user_id, sent["message_id"])
        telegram("sendMessage", chat_id=user_id, text="✅ ID submitted. The admin will review it.",
                 reply_markup=inline_keyboard([["Account"]]))

    offset = 0
    connected = False
    db_path = db.execute("PRAGMA database_list").fetchone()[2]
    checks = ThreadPoolExecutor(max_workers=1)

    def check_chain():
        chain_db = sqlite3.connect(db_path)
        try:
            finance.check_next_claim(chain_db, admin_id)
        finally:
            chain_db.close()

    pending_check = None
    next_check = 0
    notices_after = 0
    while True:
        if db_path and time.monotonic() >= next_check and (pending_check is None or pending_check.done()):
            if pending_check and pending_check.exception():
                print("Deposit watcher will retry after an internal error.", flush=True)
            pending_check = checks.submit(check_chain)
            next_check = time.monotonic() + 5
        pending_notices = []
        if time.monotonic() >= notices_after:
            pending_notices = db.execute(
                "SELECT n.id,n.user_id,n.body,a.silent FROM notices n "
                "LEFT JOIN announcement_notices d ON d.notice_id=n.id "
                "LEFT JOIN announcements a ON a.id=d.announcement_id "
                "WHERE n.state='pending' ORDER BY (a.id IS NOT NULL),n.id LIMIT 30"
            ).fetchall()
        for notice_id, user, body, silent in pending_notices:
            options = {} if silent is None else {"disable_notification": bool(silent)}
            try:
                telegram("sendMessage", chat_id=user, text=body, **options)
            except URLError as error:
                code = getattr(error, "code", None)
                if code == 429:
                    try:
                        delay = int(json.load(error).get("parameters", {}).get("retry_after", 30))
                    except (ValueError, TypeError):
                        delay = 30
                    notices_after = time.monotonic() + max(delay, 1)
                    break
                if code in {400, 403}:
                    with db:
                        db.execute("UPDATE notices SET state='undeliverable' WHERE id=?", (notice_id,))
                continue
            with db:
                db.execute("UPDATE notices SET state='sent' WHERE id=?", (notice_id,))
            if silent is not None:
                time.sleep(0.06)
        try:
            updates = telegram("getUpdates", offset=offset, timeout=1 if len(pending_notices) == 30 else 25, allowed_updates=["message", "callback_query"])
        except URLError as error:
            status = getattr(error, "code", type(error).__name__)
            print(f"Telegram polling failed ({status}). Retrying.", flush=True)
            connected = False
            time.sleep(5)
            continue
        if not connected:
            print("Telegram polling active.", flush=True)
            connected = True
        for update in updates:
            callback = update.get("callback_query")
            message = callback.get("message", {}) if callback else update.get("message", {})
            sender = callback["from"] if callback else message.get("from", {})
            content = (callback.get("data", "") if callback else message.get("text", "")).strip()
            chat = message.get("chat", {})
            is_private_owner = chat.get("type") == "private" and sender.get("id") == chat["id"]
            if is_private_owner and not callback and (message.get("photo") or message.get("document")):
                profiles.capture(db, sender)
                try:
                    deliver_identity(sender["id"], message)
                except URLError as error:
                    print(f"Telegram ID upload reply failed ({type(error).__name__}).", flush=True)
            elif is_private_owner and content:
                if callback:
                    try:
                        telegram("answerCallbackQuery", callback_query_id=callback["id"])
                    except URLError:
                        print("Telegram callback acknowledgement expired or failed.", flush=True)
                profiles.capture(db, sender)
                body, keyboard = reply(db, sender["id"], admin_id, content)
                markup = inline_keyboard(keyboard)
                try:
                    is_welcome = body == WELCOME
                    if is_welcome:
                        refresh_keyboard(chat["id"])
                    is_overview = body.startswith(finance.PORTFOLIO_TITLE)
                    styles = {"parse_mode": "HTML"} if body.startswith("<b>NORA INVEST  /  ") else {}
                    cover = None
                    brand_name = branding.name(db)
                    if is_welcome:
                        body = body.replace(branding.DEFAULT, brand_name, 1)
                    else:
                        body = branding.heading(body, brand_name)
                    if is_welcome and not callback:
                        cover = COVER
                    elif is_overview and content != "/balance":
                        cover = PORTFOLIO_COVER
                    if cover and cover.is_file():
                        try:
                            send_cover(token, chat["id"], body, markup, cover, **styles)
                        except URLError:
                            telegram("sendMessage", chat_id=chat["id"], text=body, reply_markup=markup, **styles)
                    else:
                        telegram("sendMessage", chat_id=chat["id"], text=body, reply_markup=markup, **styles)
                except URLError as error:
                    print(f"Telegram reply failed ({type(error).__name__}).", flush=True)
            offset = update["update_id"] + 1


if __name__ == "__main__":
    run(os.environ["TELEGRAM_BOT_TOKEN"], int(os.environ["TELEGRAM_ADMIN_ID"]),
        open_store(os.environ.get("TELEGRAM_DB_PATH", "telegram.sqlite3")))
