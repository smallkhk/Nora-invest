"""Isolated Telegram Mini App demo. No live chain or custody adapters."""
import csv
import hashlib
import hmac
import io
import json
import os
import re
from pathlib import Path
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from threading import Lock
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import httpx
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool

import bot
import branding
import finance
import inbox
import market_watch

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.getenv("NORA_DEMO_DB", str(ROOT / "nora_demo.sqlite3"))).resolve()
TOKEN = os.getenv("NORA_DEMO_BOT_TOKEN", "")
ADMIN = int(os.getenv("NORA_DEMO_ADMIN_ID", "0"))
ALLOWED_USER = int(os.getenv("NORA_DEMO_ALLOWED_USER_ID", "0"))
LEDGER = os.getenv("NORA_LINKED_LEDGER", "")
DEPOSITS = os.getenv("NORA_LINKED_DEPOSITS") == "1"
FIXTURE_USER = 900000000001
PREVIEW = os.getenv("NORA_LOCAL_PREVIEW") == "1"
PREVIEW_HOST = os.getenv("NORA_PREVIEW_HOST", "")
PREVIEW_KEY = os.getenv("NORA_PREVIEW_KEY", "")
PRICES = {"BTC": "68000", "ETH": "3400", "BSC": "590"}
MARKED_AT = "2025-01-01T00:00:00Z"
app = FastAPI(title="Nora Invest Demo", version="1.0", docs_url=None, redoc_url=None)


launch_attempts = defaultdict(deque)
attempt_lock = Lock()


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.url.path.startswith("/api/auth/") and request.url.path != "/api/auth/logout":
        now = time.monotonic()
        address = request.client.host if request.client else "unknown"
        with attempt_lock:
            for peer in list(launch_attempts):
                timestamps = launch_attempts[peer]
                while timestamps and timestamps[0] <= now - 60:
                    timestamps.popleft()
                if not timestamps:
                    del launch_attempts[peer]
            records = launch_attempts[address]
            if len(records) >= 30 or len(launch_attempts) > 5000:
                return Response(status_code=429)
            records.append(now)
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def capture(db, user):
    name = " ".join(str(user.get(field) or "")[:120] for field in ("first_name", "last_name")).strip()
    db.execute("INSERT INTO profiles(user_id,telegram_name,username) VALUES (?,?,?) "
               "ON CONFLICT(user_id) DO UPDATE SET telegram_name=excluded.telegram_name,username=excluded.username",
               (user["id"],name,str(user.get("username",""))[:64]))


def connect():
    if DB == (ROOT / "telegram.sqlite3").resolve() or (DB.exists() and
            (ROOT / "telegram.sqlite3").exists() and DB.samefile(ROOT / "telegram.sqlite3")):
        raise RuntimeError("Use a separate demo database.")
    if DB.exists() and DB.stat().st_size:
        with sqlite3.connect(DB) as check:
            if not check.execute("SELECT 1 FROM sqlite_master WHERE name='miniapp_demo'").fetchone():
                raise RuntimeError("Refusing to open a database without the demo marker.")
    with sqlite3.connect(DB) as initial:
        initial.execute("CREATE TABLE IF NOT EXISTS miniapp_demo (marker TEXT PRIMARY KEY)")
    db = bot.open_store(DB, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS launch_curve_drafts(
            chain TEXT NOT NULL, contract TEXT NOT NULL, configuration TEXT NOT NULL,
            updated_by INTEGER NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chain,contract)
        );
        CREATE TABLE IF NOT EXISTS launch_coin_logos(
            chain TEXT NOT NULL, contract TEXT NOT NULL, png BLOB NOT NULL, revision TEXT NOT NULL,
            PRIMARY KEY(chain,contract)
        );
        CREATE TABLE IF NOT EXISTS launch_coin(id INTEGER PRIMARY KEY CHECK(id=1),chain TEXT,contract TEXT);
        CREATE TABLE IF NOT EXISTS transaction_pins (
            user_id INTEGER PRIMARY KEY, salt BLOB NOT NULL, digest BLOB NOT NULL,
            failures INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS pool_memberships (
            user_id INTEGER NOT NULL, pool TEXT NOT NULL, joined INTEGER NOT NULL,
            PRIMARY KEY(user_id, pool)
        );
        CREATE TABLE IF NOT EXISTS pool_rates (pool TEXT PRIMARY KEY, rate TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pool_earnings (
            user_id INTEGER NOT NULL, pool TEXT NOT NULL, units TEXT NOT NULL, reference TEXT NOT NULL,
            PRIMARY KEY(user_id, pool, reference)
        );
        CREATE TABLE IF NOT EXISTS reserve_addresses (
            user_id INTEGER NOT NULL, network TEXT NOT NULL, address TEXT NOT NULL,
            PRIMARY KEY(user_id, network)
        );
        CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,user_id INTEGER,expires INTEGER);
        CREATE TABLE IF NOT EXISTS launches(hash TEXT PRIMARY KEY,expires INTEGER);
        CREATE TABLE IF NOT EXISTS demo_ids(user_id INTEGER PRIMARY KEY, id_state TEXT DEFAULT 'Not started',
            notifications INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS demo_ops(user_id INTEGER, key TEXT, payload TEXT, request_id INTEGER,
            PRIMARY KEY(user_id,key));
        CREATE TABLE IF NOT EXISTS demo_tickets(id INTEGER PRIMARY KEY,user_id INTEGER,subject TEXT,
            status TEXT DEFAULT 'open',created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS demo_messages(id INTEGER PRIMARY KEY,ticket_id INTEGER,author_id INTEGER,
            staff INTEGER,body TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS demo_audit(id INTEGER PRIMARY KEY,actor INTEGER,action TEXT,record_id INTEGER,
            created TEXT DEFAULT CURRENT_TIMESTAMP);
    """)
    return db


def database():
    db = connect()
    try:
        yield db
    finally:
        db.close()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def validate_init(raw, token, now):
    if not token or len(raw) > 8192:
        raise ValueError
    pairs = parse_qsl(raw, strict_parsing=True)
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    received = data.pop("hash")
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    expected = hmac.new(key, "\n".join(f"{k}={v}" for k, v in sorted(data.items())).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(received, expected) or not 0 <= now - int(data["auth_date"]) <= 300:
        raise ValueError
    user = json.loads(data["user"])
    if type(user.get("id")) is not int or not 0 < user["id"] < 2**53:
        raise ValueError
    return user, expected, int(data["auth_date"])


class Launch(BaseModel):
    init_data: str


class Money(BaseModel):
    network: str
    amount: str = Field(max_length=32)
    key: str = Field(min_length=12, max_length=100)
    destination: str = Field(default="", max_length=100)


class Ticket(BaseModel):
    subject: str = Field(min_length=3, max_length=80)
    body: str = Field(min_length=2, max_length=1500)


class Message(BaseModel):
    body: str = Field(min_length=2, max_length=1500)


class Preferences(BaseModel):
    legal_name: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=254)
    notifications: bool = True


def authorize(authorization: str = Header(default=""), db=Depends(database)):
    scheme, _, token = authorization.partition(" ")
    row = db.execute("SELECT user_id FROM sessions WHERE hash=? AND expires>?", (digest(token), int(time.time()))).fetchone()
    if scheme != "Bearer" or not row:
        raise HTTPException(401, "Open Nora Invest from its Telegram test bot.")
    return row[0]


def linked(user):
    return bool(LEDGER and user != FIXTURE_USER)


def demo_only(user=Depends(authorize)):
    if linked(user):
        raise HTTPException(403, "This action is only available in the demo.")
    return user


def connect_ledger(write=False):
    path = Path(LEDGER).resolve()
    if path == DB or not path.is_file():
        raise HTTPException(503, "The bot ledger is unavailable.")
    connection = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                                 uri=True, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    return connection


def ledger_database(user=Depends(authorize), demo=Depends(database)):
    if not linked(user):
        yield demo
        return
    db = connect_ledger()
    try:
        yield db
    finally:
        db.close()


class LinkedClaim(BaseModel):
    network: str
    address: str = Field(max_length=100)
    txid: str = Field(max_length=66)


@app.get("/api/linked/wallets")
def linked_wallets(user=Depends(authorize),db=Depends(ledger_database)):
    if not linked(user):
        raise HTTPException(404)
    rows = db.execute("SELECT network,address FROM wallets ORDER BY network").fetchall() if DEPOSITS else []
    registered = bool(db.execute("SELECT 1 FROM users WHERE id=?",(user,)).fetchone())
    return {"wallets":[dict(row) for row in rows] if registered else [],"registered":registered,"enabled":DEPOSITS}


@app.post("/api/linked/deposits")
def linked_deposit(body: LinkedClaim,user=Depends(authorize)):
    if not linked(user) or not DEPOSITS:
        raise HTTPException(403, "Deposits are unavailable for this session.")
    db=connect_ledger(write=True)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM users WHERE id=?", (user,)).fetchone():
                raise HTTPException(409,"Start the Nora Invest bot before submitting a deposit.")
            wallet=db.execute("SELECT address FROM wallets WHERE network=?", (body.network,)).fetchone()
            if not wallet or wallet[0] != body.address:
                raise HTTPException(409,"This deposit address changed. Refresh Wallet before continuing.")
            try:
                reply,_=finance.handle(db,user,ADMIN,"/claim",[body.network,body.txid],bot.valid_address)
            except finance.FinanceError as error:
                raise HTTPException(422,str(error))
            except sqlite3.IntegrityError:
                raise HTTPException(409,"This transaction was already submitted.")
        return {"message":reply}
    finally:
        db.close()


class PayoutAddress(BaseModel):
    network: str
    address: str = Field(max_length=100)


class LinkedWithdrawal(PayoutAddress):
    amount: str = Field(max_length=32)


def require_linked(user):
    if not linked(user):
        raise HTTPException(403, "Open the linked Telegram account first.")


def check_address(body):
    if body.network not in finance.ASSETS or not bot.valid_address(body.network, body.address):
        raise HTTPException(422, "Use a valid mainnet address for the selected network.")


class CreatePin(BaseModel):
    pin: str = Field(pattern=r"^[0-9]{6}$")


class ReservePayoutAddress(PayoutAddress):
    pin: str = Field(pattern=r"^[0-9]{6}$")


def transaction_pin_hash(pin, salt):
    return hashlib.scrypt(pin.encode("ascii"), salt=salt, n=2**15, r=8, p=1,
                          maxmem=64 * 1024 * 1024, dklen=32)


@app.get("/api/linked/transaction-pin")
def transaction_pin_status(user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    return {"configured": bool(db.execute("SELECT 1 FROM transaction_pins WHERE user_id=?", (user,)).fetchone())}


@app.post("/api/linked/transaction-pin")
def create_transaction_pin(body: CreatePin, user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    if db.execute("SELECT 1 FROM transaction_pins WHERE user_id=?", (user,)).fetchone():
        raise HTTPException(409, "A transaction PIN already exists.")
    salt = secrets.token_bytes(16)
    pin_hash = transaction_pin_hash(body.pin, salt)
    with db:
        result = db.execute(
            "INSERT OR IGNORE INTO transaction_pins(user_id,salt,digest) VALUES (?,?,?)",
            (user, salt, pin_hash),
        )
        if not result.rowcount:
            raise HTTPException(409, "A transaction PIN already exists.")
    return {"configured": True}


def check_transaction_pin(db, user, pin):
    row = db.execute(
        "SELECT salt,digest,failures,locked_until FROM transaction_pins WHERE user_id=?", (user,)
    ).fetchone()
    if not row:
        return 409, "Create your transaction PIN before saving an address."
    salt, pin_hash, failures, locked_until = row
    now = int(time.time())
    if locked_until > now:
        return 429, "Too many attempts. Try again after the 15-minute lockout."
    if not hmac.compare_digest(transaction_pin_hash(pin, salt), pin_hash):
        failures = (0 if locked_until else failures) + 1
        db.execute("UPDATE transaction_pins SET failures=?, locked_until=? WHERE user_id=?",
                   (failures, now + 900 if failures >= 5 else 0, user))
        if failures >= 5:
            return 429, "Too many attempts. Try again after the 15-minute lockout."
        return 403, "Incorrect transaction PIN."
    db.execute("UPDATE transaction_pins SET failures=0, locked_until=0 WHERE user_id=?", (user,))
    return None


@app.get("/api/linked/reserve-addresses")
def reserve_addresses(user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    return {"addresses": [dict(row) for row in db.execute(
        "SELECT network,address FROM reserve_addresses WHERE user_id=? ORDER BY network", (user,)
    )], "project_id": walletconnect_project_id()}


@app.put("/api/linked/reserve-addresses")
def add_reserve_address(body: ReservePayoutAddress, user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    body.address = body.address.strip()
    if body.network == "TRON":
        alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
        if not re.fullmatch(r"T[1-9A-HJ-NP-Za-km-z]{33}", body.address):
            raise HTTPException(422, "Use a valid Tron mainnet address.")
        number = 0
        for character in body.address:
            number = number * 58 + alphabet.index(character)
        data = number.to_bytes(25, "big")
        payload, checksum = data[:-4], data[-4:]
        if payload[0] != 0x41 or hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4] != checksum:
            raise HTTPException(422, "Use a valid Tron mainnet address.")
    else:
        check_address(body)
    if body.network in {"ETH", "BSC"} and int(body.address, 16) == 0:
        raise HTTPException(422, "Use a nonzero payout address.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        rejection = check_transaction_pin(db, user, body.pin)
        if rejection is None:
            db.execute(
                "INSERT INTO reserve_addresses(user_id,network,address) VALUES (?,?,?) "
                "ON CONFLICT(user_id,network) DO UPDATE SET address=excluded.address",
                (user, body.network, body.address),
            )
    if rejection:
        raise HTTPException(*rejection)
    return {"message": "Address added to reserve", "network": body.network, "address": body.address}


@app.get("/api/linked/withdrawal-addresses")
def payout_addresses(user=Depends(authorize), db=Depends(ledger_database)):
    require_linked(user)
    return {"addresses": [dict(row) for row in db.execute(
        "SELECT network,address FROM withdrawal_addresses WHERE user_id=? ORDER BY network", (user,),
    )]}


@app.put("/api/linked/withdrawal-addresses")
def save_payout_address(body: PayoutAddress, user=Depends(authorize)):
    require_linked(user)
    check_address(body)
    db = connect_ledger(write=True)
    try:
        with db:
            finance.lock_withdrawal_account(db, user)
            db.execute("INSERT INTO withdrawal_addresses(user_id,network,address) VALUES (?,?,?) "
                       "ON CONFLICT(user_id,network) DO UPDATE SET address=excluded.address",
                       (user, body.network, body.address))
        return payout_addresses(user, db)
    except finance.FinanceError as error:
        raise HTTPException(409, str(error)) from error
    finally:
        db.close()


@app.post("/api/linked/withdrawals/preview")
def linked_withdrawal_preview(body: LinkedWithdrawal, user=Depends(authorize)):
    require_linked(user)
    check_address(body)
    try:
        value = finance.amount_units(body.network, body.amount)
    except finance.FinanceError as error:
        raise HTTPException(422, str(error)) from error
    db = connect_ledger(write=True)
    try:
        request = finance.preview_withdrawal(db, user, body.network, body.address, value, reuse=True)
        return request_view(request, user, db)
    except finance.FinanceError as error:
        raise HTTPException(409, str(error)) from error
    finally:
        db.close()


@app.post("/api/linked/withdrawals/{rid}/{action}")
def linked_withdrawal_finish(rid: int, action: str, user=Depends(authorize)):
    require_linked(user)
    if action not in {"confirm", "cancel"}:
        raise HTTPException(404)
    db = connect_ledger(write=True)
    try:
        request_view(rid, user, db)
        finance.finish_withdrawal(db, user, rid, confirm=action=="confirm", retry=True)
        return request_view(rid, user, db)
    except finance.FinanceError as error:
        raise HTTPException(409, str(error)) from error
    finally:
        db.close()


def staff(user=Depends(demo_only)):
    if not ADMIN or user != ADMIN:
        raise HTTPException(403, "Operations access required.")
    return user


def session(db, user):
    key = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(key), user, int(time.time()) + 900))
    return {"token": key, "demo": True, "version": 1}


@app.post("/api/auth/telegram")
def auth(body: Launch, db=Depends(database)):
    now = int(time.time())
    try:
        user, fingerprint, launched_at = validate_init(body.init_data, TOKEN, now)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(401, "Invalid or expired Telegram launch.")
    if user["id"] == FIXTURE_USER or (ALLOWED_USER and user["id"] != ALLOWED_USER):
        raise HTTPException(403, "This demo is limited to the configured test account.")
    try:
        with db:
            db.execute("DELETE FROM launches WHERE expires<?", (now,))
            db.execute("DELETE FROM sessions WHERE expires<?", (now,))
            db.execute("INSERT INTO launches VALUES (?,?)", (fingerprint, launched_at + 301))
            db.execute("INSERT OR IGNORE INTO users VALUES (?)", (user["id"],))
            capture(db, user)
            return session(db, user["id"])
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Launch already used. Reopen the Mini App.")


@app.post("/api/auth/local-preview")
def local(request: Request, x_nora_preview_key: str = Header(default=""), db=Depends(database)):
    loopback = (PREVIEW and request.client.host in {"127.0.0.1", "::1", "testclient"}
                and request.url.hostname in {"127.0.0.1", "localhost", "testserver"})
    hosted = (bool(PREVIEW_HOST and PREVIEW_KEY) and request.url.hostname == PREVIEW_HOST
              and hmac.compare_digest(x_nora_preview_key.encode(), PREVIEW_KEY.encode()))
    if not (hosted or (loopback and not TOKEN)):
        raise HTTPException(404)
    with db:
        user = FIXTURE_USER
        db.execute("INSERT OR IGNORE INTO users VALUES (?)", (user,))
        if not db.execute("SELECT 1 FROM profiles WHERE user_id=?", (user,)).fetchone():
            capture(db, {"id": user, "first_name": "Alex", "last_name": "Demo"})
            finance.entry(db, user, "BTC", 5500000, "deposit", "fixture-opening", "Synthetic opening event")
            finance.entry(db, user, "BTC", -300000, "trade result", "fixture-loss", "Synthetic fixture")
            finance.entry(db, user, "ETH", 7 * 10**17, "deposit", "fixture-opening", "Synthetic opening event")
            db.execute("UPDATE ledger SET created=datetime('now','-3 days') WHERE user_id=? AND reference='fixture-opening'", (user,))
        return session(db, user)


class BrandName(BaseModel):
    name: str = Field(max_length=80)


@app.put("/api/linked/branding")
def update_brand(body: BrandName, user=Depends(authorize)):
    require_linked(user)
    if not ADMIN or user != ADMIN:
        raise HTTPException(403, "Brand settings are restricted to the admin.")
    db = connect_ledger(write=True)
    try:
        return {"name": branding.update(db, body.name, user)}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    finally:
        db.close()


class ThemeChoice(BaseModel):
    theme: str = Field(max_length=30)


@app.put("/api/linked/theme")
def save_theme(body: ThemeChoice, user=Depends(authorize)):
    require_linked(user)
    if not ADMIN or user != ADMIN:
        raise HTTPException(403, "Appearance settings are restricted to the admin.")
    db = connect_ledger(write=True)
    try:
        return {"theme": branding.update_theme(db, body.theme, user)}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    finally:
        db.close()


def linked_admin(user=Depends(authorize)):
    require_linked(user)
    if not ADMIN or user != ADMIN:
        raise HTTPException(403, "This inbox is restricted to the admin.")
    return user


def walletconnect_project_id():
    project_id = os.getenv("NORA_WALLETCONNECT_PROJECT_ID", "").strip()
    return project_id if re.fullmatch(r"[a-fA-F0-9]{32}", project_id) else ""


@app.get("/api/linked/launch-wallet")
def launch_wallet_config(admin=Depends(linked_admin)):
    factory = os.getenv("NORA_TEST_TOKEN_FACTORY", "").strip()
    return {"factory": factory if re.fullmatch(r"0x[a-fA-F0-9]{40}", factory) else "",
            "project_id": walletconnect_project_id(),
            "chain_id": 56}


class LaunchCoin(BaseModel):
    chain: str = Field(pattern=r"^(ethereum|bsc)$")
    contract: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")


@app.get("/api/linked/launch-coin")
def launch_coin(user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    coin = db.execute("SELECT chain, contract FROM launch_coin WHERE id=1").fetchone()
    if coin is None:
        return {"status": "unconfigured"}
    logo = db.execute("SELECT revision FROM launch_coin_logos WHERE chain=? AND contract=?",
                      (coin["chain"], coin["contract"])).fetchone()
    return {**dict(coin), "logo_revision": logo[0] if logo else None,
            **market_watch.snapshot(coin["chain"], coin["contract"])}


@app.put("/api/linked/launch-coin")
def update_launch_coin(body: LaunchCoin, admin=Depends(linked_admin), db=Depends(database)):
    with db:
        db.execute("INSERT OR REPLACE INTO launch_coin VALUES (1, ?, ?)",
                   (body.chain, body.contract.lower()))
    return {"saved": True}


@app.delete("/api/linked/launch-coin")
def remove_launch_coin(admin=Depends(linked_admin), db=Depends(database)):
    with db:
        db.execute("DELETE FROM launch_coin WHERE id=1")
    return {"removed": True}


def normalize_token_logo(data):
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as source:
            if source.width > 4096 or source.height > 4096 or getattr(source, "is_animated", False):
                raise ValueError("Unsupported image dimensions or frames.")
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            logo = Image.new("RGBA", (256, 256))
            logo.paste(image, ((256 - image.width) // 2, (256 - image.height) // 2))
            output = io.BytesIO()
            logo.save(output, "PNG", optimize=True)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(422, "Choose a PNG, JPEG, or WebP image up to 4096 pixels per side.") from error


async def read_token_image(request: Request):
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > 2 * 1024 * 1024:
            raise HTTPException(413, "The image must be 2 MB or smaller.")
        payload.extend(chunk)
    return await run_in_threadpool(normalize_token_logo, payload)


@app.post("/api/linked/launch-wallet/flap-metadata")
async def upload_flap_metadata(request: Request, creator: str = Query(pattern=r"^0x[0-9a-fA-F]{40}$"),
                               description: str = Query(default="", max_length=100),
                               admin=Depends(linked_admin)):
    png = await read_token_image(request)
    operations = {
        "query": "mutation Create($file: Upload!, $meta: MetadataInput!) { create(file: $file, meta: $meta) }",
        "variables": {"file": None, "meta": {"description": description.strip(),
            "website": None, "twitter": None, "telegram": None, "creator": creator.lower()}},
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post("https://funcs.flap.sh/api/upload", files={
                "operations": (None, json.dumps(operations)),
                "map": (None, '{"0":["variables.file"]}'),
                "0": ("token-logo.png", png, "image/png"),
            })
            response.raise_for_status()
            result = response.json()["data"]["create"]
            if not isinstance(result, str) or not re.fullmatch(r"(?:b[a-z2-7]{30,100}|Qm[1-9A-HJ-NP-Za-km-z]{44})", result):
                raise ValueError("Flap returned an invalid CID")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(502, "Flap could not accept the token branding. Try again shortly.") from error
    return {"cid": result}


@app.put("/api/linked/launch-coin/logo/{chain}/{contract}")
async def save_token_logo(chain: str, contract: str, request: Request,
                          admin=Depends(linked_admin), db=Depends(database)):
    png = await read_token_image(request)
    revision = hashlib.sha256(png).hexdigest()[:16]
    with db:
        saved = db.execute(
            "INSERT INTO launch_coin_logos(chain,contract,png,revision) "
            "SELECT chain,contract,?,? FROM launch_coin WHERE id=1 AND chain=? AND contract=? "
            "ON CONFLICT(chain,contract) DO UPDATE SET png=excluded.png,revision=excluded.revision",
            (png, revision, chain, contract.lower()),
        )
        if saved.rowcount != 1:
            raise HTTPException(409, "The featured token changed. Reopen the card and try again.")
    return {"logo_revision": revision}


@app.get("/api/token-logos/{chain}/{contract}.png")
def token_logo(chain: str, contract: str, db=Depends(database)):
    logo = db.execute("SELECT png FROM launch_coin_logos WHERE chain=? AND contract=?",
                      (chain, contract.lower())).fetchone()
    if logo is None:
        raise HTTPException(404, "Token logo unavailable.")
    return Response(logo[0], media_type="image/png")


class CurveDraft(BaseModel):
    chain: str = Field(pattern=r"^(ethereum|bsc)$")
    contract: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    start_price: str = Field(pattern=r"^[0-9]{1,12}(?:\.[0-9]{1,18})?$")
    end_price: str = Field(pattern=r"^[0-9]{1,12}(?:\.[0-9]{1,18})?$")
    allocation: int = Field(ge=1, le=10**12)
    seed_reserve: str = Field(pattern=r"^[0-9]{1,12}(?:\.[0-9]{1,18})?$")


def curve_summary(draft: CurveDraft):
    from fractions import Fraction

    start, end, seed = (Fraction(value) for value in
                        (draft.start_price, draft.end_price, draft.seed_reserve))
    if start <= 0 or end <= start:
        raise HTTPException(422, "The final price must exceed a positive starting price.")
    # The area under a linear marginal-price curve is its gross buy-side proceeds.
    proceeds = (start + end) * draft.allocation / 2

    def quote(value):
        # Decimal inputs have at most 18 places. A division by two adds at most one.
        units = value * 10**19
        whole, tail = divmod(int(units), 10**19)
        return (f"{whole}.{tail:019d}").rstrip("0").rstrip(".")

    return {**draft.model_dump(), "dex_liquidity": "unlocked", "estimated_proceeds": quote(proceeds),
            "estimated_total_reserve": quote(seed + proceeds),
            "reserve_asset": "ETH" if draft.chain == "ethereum" else "BNB"}


@app.get("/api/linked/launch-coin/curve")
def read_curve_draft(admin=Depends(linked_admin), db=Depends(database)):
    row = db.execute(
        "SELECT d.configuration FROM launch_curve_drafts d JOIN launch_coin c "
        "ON d.chain=c.chain AND d.contract=c.contract WHERE c.id=1"
    ).fetchone()
    return {"draft": curve_summary(CurveDraft.model_validate_json(row[0])) if row else None}


@app.put("/api/linked/launch-coin/curve")
def save_curve_draft(body: CurveDraft, admin=Depends(linked_admin), db=Depends(database)):
    summary = curve_summary(body)
    contract = body.contract.lower()
    with db:
        saved = db.execute(
            "INSERT INTO launch_curve_drafts(chain,contract,configuration,updated_by) "
            "SELECT chain,contract,?,? FROM launch_coin WHERE id=1 AND chain=? AND contract=? "
            "ON CONFLICT(chain,contract) DO UPDATE SET configuration=excluded.configuration, "
            "updated_by=excluded.updated_by, updated_at=CURRENT_TIMESTAMP",
            (body.model_dump_json(), admin, body.chain, contract),
        )
        if saved.rowcount != 1:
            raise HTTPException(409, "The featured token changed. Reopen the card and try again.")
    return {"draft": summary}


class InboxReview(BaseModel):
    action: str = Field(max_length=12)
    proof: str = Field(min_length=1,max_length=200)


class LinkedSupportMessage(BaseModel):
    message: str = Field(min_length=2,max_length=1500)
    request_id: int | None = Field(default=None, ge=1, le=10**15)
    resolve: bool = False


@app.get("/api/linked/inbox")
def linked_inbox(admin=Depends(linked_admin),db=Depends(ledger_database)):
    result = inbox.overview(db)
    for row in result["requests"]:
        for field in ("amount","confirmed_amount"):
            row[field] = native(row["network"],int(row[field])) if row[field] else None
    return result


@app.post("/api/linked/inbox/requests/{rid}")
def linked_inbox_review(rid: int, body: InboxReview, admin=Depends(linked_admin)):
    if body.action not in {"credit","paid","reject"} or not body.proof.strip():
        raise HTTPException(422,"Choose a decision and enter its reference or reason.")
    db=connect_ledger(write=True)
    try:
        return {"message":finance.settle(db,rid,body.action,body.proof.strip())}
    except finance.FinanceError as error:
        raise HTTPException(409,str(error)) from error
    except sqlite3.IntegrityError as error:
        raise HTTPException(409,"This transaction was already used.") from error
    finally:
        db.close()


class AdminMessage(BaseModel):
    user_id: int = Field(ge=1,le=2**53-1)
    message: str = Field(min_length=2,max_length=1500)


@app.get("/api/linked/inbox/users")
def inbox_users(q: str = Query("",max_length=100),admin=Depends(linked_admin),db=Depends(ledger_database)):
    query=q.strip().lstrip("@").lower()
    return [dict(row) for row in db.execute(
        "SELECT u.id,p.telegram_name,p.username FROM users u LEFT JOIN profiles p ON p.user_id=u.id "
        "WHERE u.id!=? AND instr(lower(coalesce(p.telegram_name,'')||' '||coalesce(p.username,'')||' '||u.id),?)>0 "
        "ORDER BY u.id DESC LIMIT 15",(admin,query))]


class Announcement(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    silent: bool
    operation: str = Field(pattern=r"^[a-f0-9-]{36}$")


@app.get("/api/linked/inbox/announcements")
def announcements(admin=Depends(linked_admin), db=Depends(ledger_database)):
    rows = db.execute("""
        SELECT a.id,a.body,a.silent,a.created,
            COUNT(n.id) AS total,
            COUNT(CASE WHEN n.state='sent' THEN 1 END) AS sent,
            COUNT(CASE WHEN n.state='undeliverable' THEN 1 END) AS failed
        FROM (SELECT * FROM announcements ORDER BY id DESC LIMIT 10) a
        LEFT JOIN announcement_notices d ON d.announcement_id=a.id
        LEFT JOIN notices n ON n.id=d.notice_id
        GROUP BY a.id ORDER BY a.id DESC
    """)
    return {"audience": db.execute("SELECT COUNT(*) FROM users WHERE id > 0").fetchone()[0],
            "history": [dict(row) for row in rows]}


@app.post("/api/linked/inbox/announcements", status_code=202)
def send_announcement(body: Announcement, admin=Depends(linked_admin)):
    message = body.message.strip()
    if not message:
        raise HTTPException(422, "Enter an announcement.")
    db = connect_ledger(write=True)
    try:
        return {"id": finance.queue_announcement(db, admin, message, body.silent, body.operation)}
    except finance.FinanceError as error:
        raise HTTPException(409, str(error)) from error
    finally:
        db.close()


POOL_NETWORKS = {"BTC": "BTC", "ETH": "ETH", "BNB": "BSC", "TRX": "TRON", "USDT": "TRON", "USDC": "ETH"}
POOL_DECIMALS = {"BTC": 8, "ETH": 18, "BNB": 18, "TRX": 6, "USDT": 6, "USDC": 6}


class PoolRate(BaseModel):
    rate: str = Field(pattern=r"^[0-9]{1,3}(?:\.[0-9]{1,4})?$")


class PoolEarning(BaseModel):
    user_id: int = Field(gt=0, le=2**53 - 1)
    amount: str = Field(pattern=r"^[0-9]{1,12}(?:\.[0-9]{1,18})?$")
    reference: str = Field(min_length=3, max_length=120)


def require_pool(pool):
    if pool not in POOL_NETWORKS:
        raise HTTPException(404, "Pool not found.")
    return POOL_NETWORKS[pool]


def pool_earnings(db, user, pool):
    precision = POOL_DECIMALS[pool]
    units = sum(int(row[0]) for row in db.execute(
        "SELECT units FROM pool_earnings WHERE user_id=? AND pool=?", (user, pool)
    ))
    whole, fraction = divmod(units, 10**precision)
    return f"{whole}.{fraction:0{precision}d}".rstrip("0").rstrip(".")


@app.get("/api/linked/mining-pools")
def mining_pools(user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    memberships = db.execute("SELECT pool,joined FROM pool_memberships WHERE user_id=?", (user,)).fetchall()
    return {"rates": dict(db.execute("SELECT pool,rate FROM pool_rates").fetchall()),
            "joined": [{"pool": row[0], "joined": row[1], "earnings": pool_earnings(db,user,row[0])}
                       for row in memberships]}


@app.put("/api/linked/mining-pools/{pool}/join")
def join_pool(pool: str, user=Depends(authorize), db=Depends(database)):
    require_linked(user)
    network = require_pool(pool)
    with db:
        db.execute(
            "INSERT OR IGNORE INTO pool_memberships(user_id,pool,joined) "
            "SELECT ?,?,? FROM reserve_addresses WHERE user_id=? AND network=?",
            (user,pool,int(time.time()),user,network),
        )
        row = db.execute("SELECT joined FROM pool_memberships WHERE user_id=? AND pool=?", (user,pool)).fetchone()
        if row is None:
            raise HTTPException(409, "Save your payout address before joining.")
    return {"pool": pool, "joined": row[0], "earnings": pool_earnings(db,user,pool)}


@app.put("/api/linked/mining-pools/{pool}/rate")
def set_pool_rate(pool: str, body: PoolRate, admin=Depends(linked_admin), db=Depends(database)):
    require_pool(pool)
    if Decimal(body.rate) > 100:
        raise HTTPException(422, "Enter a daily estimate between 0 and 100%.")
    with db:
        db.execute("INSERT INTO pool_rates VALUES (?,?) ON CONFLICT(pool) DO UPDATE SET rate=excluded.rate",
                   (pool,body.rate))
    return {"rate": body.rate}


@app.post("/api/linked/mining-pools/{pool}/earnings")
def record_pool_earning(pool: str, body: PoolEarning, admin=Depends(linked_admin), db=Depends(database)):
    require_pool(pool)
    whole, _, fractions = body.amount.partition(".")
    precision = POOL_DECIMALS[pool]
    if len(fractions) > precision:
        raise HTTPException(422, f"Use up to {precision} decimal places for this pool.")
    units = int(whole + fractions.ljust(precision,"0"))
    reference = body.reference.strip()
    if not units or len(reference) < 3:
        raise HTTPException(422, "Enter a positive amount and a supporting reference.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM pool_memberships WHERE user_id=? AND pool=?", (body.user_id,pool)).fetchone():
            raise HTTPException(404, "This Telegram user has not joined the pool.")
        cursor = db.execute("INSERT OR IGNORE INTO pool_earnings VALUES (?,?,?,?)",
                            (body.user_id,pool,str(units),reference))
        if not cursor.rowcount:
            raise HTTPException(409, "That earnings reference was already recorded.")
    return {"earnings": pool_earnings(db,body.user_id,pool)}


class BalanceAdjustment(BaseModel):
    network: str = Field(pattern=r"^(BTC|ETH|BSC)$")
    direction: str = Field(pattern=r"^(add|subtract)$")
    amount: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=3, max_length=200)
    operation: str = Field(pattern=r"^[a-f0-9-]{36}$")
    expected: str = Field(pattern=r"^-?[0-9]{1,60}$")


@app.get("/api/linked/inbox/users/{user_id}/balances")
def admin_balances(user_id: int, admin=Depends(linked_admin), db=Depends(ledger_database)):
    if not db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
        raise HTTPException(404, "Account not found.")
    result = {}
    for network in finance.ASSETS:
        available = finance.balance(db, user_id, network)
        result[network] = {"amount": native(network, available), "units": str(available)}
    return result


@app.post("/api/linked/inbox/users/{user_id}/balances")
def admin_adjust_balance(user_id: int, body: BalanceAdjustment, admin=Depends(linked_admin)):
    db = connect_ledger(write=True)
    try:
        value = finance.amount_units(body.network, body.amount)
        if body.direction == "subtract":
            value = -value
        if len(body.reason.strip()) < 3:
            raise HTTPException(422, "Enter a reason for the adjustment.")
        available = finance.adjust_balance(db, admin, user_id, body.network, value,
                                           body.reason.strip(), body.operation, int(body.expected))
        return {"amount": native(body.network, available), "units": str(available)}
    except finance.FinanceError as error:
        raise HTTPException(409, str(error)) from error
    finally:
        db.close()


@app.post("/api/linked/inbox/messages")
def start_admin_conversation(body: AdminMessage,admin=Depends(linked_admin)):
    message=body.message.strip()
    if len(message)<2:
        raise HTTPException(422,"Enter a message.")
    db=connect_ledger(write=True)
    try:
        with db:
            if body.user_id==admin or not db.execute("SELECT 1 FROM users WHERE id=?",(body.user_id,)).fetchone():
                raise HTTPException(404,"User unavailable.")
            ticket=db.execute("INSERT INTO support_tickets(user_id,body) VALUES (?,?)",(body.user_id,message)).lastrowid
            db.execute("INSERT INTO support_initiators VALUES (?,?)",(ticket,admin))
            db.execute("INSERT INTO support_status VALUES (?,'in progress')",(ticket,))
            finance.notice(db,body.user_id,f"You have a new message in Nora Invest Support (#{ticket}). Open the Mini App to read and reply.")
        return support_conversation(db,ticket,admin,True)
    finally:
        db.close()


@app.get("/api/linked/support")
def linked_support(user=Depends(authorize),db=Depends(ledger_database)):
    require_linked(user)
    return inbox.tickets(db,user)


def support_conversation(db,rid,user,admin=False):
    result=inbox.conversation(db,rid,user,admin)
    if not result:
        raise HTTPException(404,"Ticket unavailable.")
    return result


@app.get("/api/linked/support/{rid}")
def read_linked_ticket(rid: int,user=Depends(authorize),db=Depends(ledger_database)):
    require_linked(user)
    return support_conversation(db,rid,user,user==ADMIN)


@app.post("/api/linked/support")
def create_linked_ticket(body: LinkedSupportMessage,user=Depends(authorize)):
    require_linked(user)
    message=body.message.strip()
    if len(message)<2:
        raise HTTPException(422,"Enter a support message.")
    db=connect_ledger(write=True)
    try:
        with db:
            if body.request_id is not None:
                request_view(body.request_id,user,db)
            ticket=db.execute("INSERT INTO support_tickets(user_id,body,request_id) VALUES (?,?,?)",
                              (user,message,body.request_id)).lastrowid
            finance.notice(db,ADMIN,f"Support #{ticket} · account {user}. Open the Mini App admin inbox to reply.")
        return support_conversation(db,ticket,user)
    finally:
        db.close()


@app.post("/api/linked/support/{rid}")
def reply_linked_ticket(rid: int,body: LinkedSupportMessage,user=Depends(authorize)):
    require_linked(user)
    message=body.message.strip()
    if len(message)<2:
        raise HTTPException(422,"Enter a reply.")
    admin=user==ADMIN
    if body.resolve and not admin:
        raise HTTPException(403,"Only the admin can resolve a ticket.")
    db=connect_ledger(write=True)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            ticket=support_conversation(db,rid,user,admin)
            if ticket["status"]=="resolved":
                raise HTTPException(409,"This ticket is resolved.")
            if admin:
                db.execute("INSERT INTO support_status VALUES (?,?) ON CONFLICT(ticket_id) DO UPDATE SET status=excluded.status",
                           (rid,"resolved" if body.resolve else "in progress"))
            db.execute("INSERT INTO support_replies(ticket_id,author_id,staff,body) VALUES (?,?,?,?)",
                       (rid,user,int(admin),message))
            recipient=ticket["user_id"] if admin else ADMIN
            finance.notice(db,recipient,f"Support #{rid} updated. Open Support in the Nora Invest Mini App.")
        return support_conversation(db,rid,user,admin)
    finally:
        db.close()


def notice_target(db,user,body):
    match=re.search(r"(Deposit|Withdrawal|Support) #([0-9]{1,15})",body,re.I)
    if match:
        title,record=match[1].lower(),int(match[2])
        if title=="support":
            if db.execute("SELECT 1 FROM support_tickets WHERE id=? AND user_id=?",(record,user)).fetchone():
                return {"kind":"support","id":record}
        elif db.execute("SELECT 1 FROM requests WHERE id=? AND user_id=? AND kind=?",(record,user,title)).fetchone():
            return {"kind":"request","id":record}
    execution=re.search(r"^Execution(?: reference)? · ([A-Za-z0-9_.:-]{3,80})$",body,re.M)
    if execution:
        candidates=db.execute("SELECT id,network FROM ledger WHERE user_id=? AND kind='trade result' AND reference=?",
                              (user,execution[1])).fetchall()
        matching=[row for row in candidates if re.search(r" "+finance.ASSETS[row["network"]]+r" after fees",body)]
        if len(matching)==1:
            return {"kind":"trade","id":matching[0]["id"]}
    return None


@app.get("/api/linked/notifications")
def notifications(before: int | None = Query(default=None,ge=1,le=10**15),
                  user=Depends(authorize),db=Depends(ledger_database)):
    require_linked(user)
    seen=db.execute("SELECT seen_through FROM notice_reads WHERE user_id=?",(user,)).fetchone()
    cursor=seen[0] if seen else 0
    rows=db.execute("SELECT id,body FROM notices WHERE user_id=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT 26",
                    (user,before,before)).fetchall()
    return {"items":[{"id":row["id"],"text":row["body"],"unread":row["id"]>cursor,
                       "target":notice_target(db,user,row["body"])} for row in rows[:25]],
            "next":rows[24]["id"] if len(rows)>25 else None}


class NoticeRead(BaseModel):
    through: int = Field(ge=1,le=10**15)


@app.post("/api/linked/notifications/read")
def read_notifications(body: NoticeRead,user=Depends(authorize)):
    require_linked(user)
    db=connect_ledger(write=True)
    try:
        with db:
            if not db.execute("SELECT 1 FROM notices WHERE id=? AND user_id=?",(body.through,user)).fetchone():
                raise HTTPException(404,"Notification unavailable.")
            db.execute("INSERT INTO notice_reads VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET "
                       "seen_through=max(seen_through,excluded.seen_through)",(user,body.through))
        return {"ok":True}
    finally:
        db.close()


@app.get("/api/linked/trade-receipts/{rid}")
def trade_receipt(rid: int,user=Depends(authorize),db=Depends(ledger_database)):
    require_linked(user)
    row=db.execute("SELECT network,amount,reference,details,created FROM ledger "
                   "WHERE id=? AND user_id=? AND kind='trade result'",(rid,user)).fetchone()
    if not row:
        raise HTTPException(404,"Receipt unavailable.")
    return {"amount":finance.display(row["network"],int(row["amount"])),"reference":row["reference"],
            "pair":row["details"],"created":row["created"]}


@app.get("/api/me")
def me(user=Depends(authorize), db=Depends(ledger_database)):
    row = db.execute("SELECT telegram_name,full_name,email FROM profiles WHERE user_id=?", (user,)).fetchone()
    if linked(user):
        identity=db.execute("SELECT state FROM identity_reviews WHERE user_id=? ORDER BY id DESC LIMIT 1",(user,)).fetchone()
        return {"name":row[0] if row else "Telegram user","legal_name":row[1] if row else None,
                "email":row[2] if row else None,"email_verified":False,
                "identity":identity[0].title() if identity else "Not started","notifications":False,
                "admin":False,"demo":False,"brand":branding.name(db),"theme":branding.theme(db),"can_brand":bool(ADMIN and user==ADMIN)}
    settings = db.execute("SELECT id_state,notifications FROM demo_ids WHERE user_id=?", (user,)).fetchone()
    return {"name": row[0] if row else "Telegram user", "legal_name": row[1] if row else None,
            "email": row[2] if row else None, "email_verified": False, "identity": settings[0] if settings else "Not started",
            "notifications": bool(settings[1]) if settings else True, "admin": user == ADMIN, "demo": True,"brand":branding.DEFAULT,"theme":branding.THEME_DEFAULT,"can_brand":False}


class LinkedProfile(BaseModel):
    legal_name: str = Field(max_length=120)
    email: str = Field(max_length=254)


@app.patch("/api/linked/profile")
def linked_profile(body: LinkedProfile, user=Depends(authorize)):
    require_linked(user)
    name,email=" ".join(body.legal_name.split()),body.email.strip()
    if name and (len(name)<2 or not any(char.isalpha() for char in name)):
        raise HTTPException(422,"Enter a valid full name.")
    if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email):
        raise HTTPException(422,"Enter a valid email address.")
    db=connect_ledger(write=True)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM users WHERE id=?",(user,)).fetchone():
                raise HTTPException(409,"Start the bot before editing your profile.")
            existing=db.execute("SELECT full_name FROM profiles WHERE user_id=?",(user,)).fetchone()
            review=db.execute("SELECT state FROM identity_reviews WHERE user_id=? ORDER BY id DESC LIMIT 1",(user,)).fetchone()
            if review and review[0] in {"uploading","pending","approved"} and name != ((existing[0] or "") if existing else ""):
                raise HTTPException(409,"Contact support to change a name tied to an identity review.")
            db.execute("INSERT INTO profiles(user_id,full_name,email) VALUES (?,?,?) "
                       "ON CONFLICT(user_id) DO UPDATE SET full_name=excluded.full_name,email=excluded.email",
                       (user,name,email))
        return me(user,db)
    finally:
        db.close()


@app.patch("/api/me/preferences")
def preferences(body: Preferences, user=Depends(demo_only), db=Depends(database)):
    import re
    if body.email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", body.email):
        raise HTTPException(422, "Enter a valid email address.")
    with db:
        db.execute("UPDATE profiles SET full_name=?,email=? WHERE user_id=?", (body.legal_name.strip(),body.email.strip(),user))
        db.execute("INSERT INTO demo_ids(user_id,notifications) VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET notifications=excluded.notifications", (user,int(body.notifications)))
    return me(user, db)


@app.post("/api/demo/identity")
def test_identity(user=Depends(demo_only), db=Depends(database)):
    with db:
        db.execute("INSERT INTO demo_ids(user_id,id_state) VALUES (?,'Synthetic fixture pending') ON CONFLICT(user_id) DO UPDATE SET id_state=excluded.id_state", (user,))
    return me(user, db)


@app.post("/api/auth/logout")
def logout(authorization: str = Header(default=""), user=Depends(authorize), db=Depends(database)):
    with db:
        db.execute("DELETE FROM sessions WHERE hash=?", (digest(authorization.partition(" ")[2]),))
    return {"ok": True}


def demo_notice(db, user, label, route):
    setting = db.execute("SELECT notifications FROM demo_ids WHERE user_id=?", (user,)).fetchone()
    if setting and not setting[0]:
        return
    finance.notice(db,user,json.dumps({"label":"DEMO · "+label,"route":route}))


def native(network, amount):
    return finance.display(network, amount).split()[0]


@app.get("/api/assets")
def assets(user=Depends(authorize)):
    return [{"network": k,"symbol": finance.ASSETS[k],"name": finance.ASSET_NAMES[k][1]} for k in PRICES]


@app.get("/api/market/prices")
def prices(user=Depends(authorize)):
    return ({"usd": {}, "timestamp": None, "source": "Live quotes unavailable", "stale": True}
            if linked(user) else {"usd": PRICES, "timestamp": MARKED_AT, "source": "Fixed demo fixture", "stale": True})


@app.get("/api/portfolio")
def portfolio(user=Depends(authorize), db=Depends(ledger_database)):
    output = []
    with db:
        db.execute("BEGIN")
        for asset in assets(user):
            key = asset["network"]
            total = finance.balance(db, user, key)
            reserved = sum(int(r[0]) for r in db.execute(
                "SELECT amount FROM requests WHERE user_id=? AND network=? AND kind='withdrawal' AND state='pending'", (user,key)))
            realized = sum(int(r[0]) for r in db.execute(
                "SELECT amount FROM ledger WHERE user_id=? AND network=? AND kind='trade result'", (user,key)))
            output.append({**asset, "available": native(key,total), "reserved": native(key,reserved),
                           "realized": native(key,realized), "unrealized": None, "cost_basis": None,
                           "estimated_usd": None if linked(user) else str(Decimal(native(key,total)) * Decimal(PRICES[key]))})
    return {"assets": output, "prices": prices(user), "demo": not linked(user)}


@app.get("/api/portfolio/history")
def history(network: str = "BTC", period: str = "1W", user=Depends(authorize), db=Depends(ledger_database)):
    periods = {"1D": 1,"1W": 7,"1M": 30,"1Y": 365,"ALL": 36500}
    if network not in PRICES or period not in periods:
        raise HTTPException(422,"Unknown asset or period.")
    end = datetime.now(UTC)
    cutoff = (end - timedelta(days=periods[period])).strftime("%Y-%m-%d %H:%M:%S")
    points, balance = [], 0
    for created, value in db.execute("SELECT created,amount FROM ledger WHERE user_id=? AND network=? ORDER BY created,id", (user,network)):
        if not points and created >= cutoff:
            points.append([cutoff,native(network,balance)])
        balance += int(value)
        if created >= cutoff:
            points.append([created,native(network,balance)])
    if not points:
        points.append([cutoff,native(network,balance)])
    points.append([end.strftime("%Y-%m-%d %H:%M:%S"),native(network,balance)])
    return {"points": points,"label": ("Recorded available balance · UTC" if linked(user) else "Simulated available balance · UTC"),"symbol":finance.ASSETS[network]}


@app.get("/api/activity")
def activity(network: str = "", kind: str = "", since: str = "", offset: int = Query(0, ge=0, le=10000), user=Depends(authorize), db=Depends(ledger_database)):
    rows = db.execute("SELECT id,network,kind,amount,reference,created FROM ledger WHERE user_id=? AND (?='' OR network=?) AND (?='' OR kind=?) AND (?='' OR created>=?) ORDER BY id DESC LIMIT 26 OFFSET ?",(user,network,network,kind,kind,since,since,offset)).fetchall()
    return {"items": [{**dict(r),"amount":native(r["network"],int(r["amount"]))} for r in rows[:25]],
            "next":offset+25 if len(rows)>25 else None}


@app.get("/api/requests")
def requests(status: str = "", offset: int = Query(0,ge=0,le=10000),user=Depends(authorize),db=Depends(ledger_database)):
    rows = db.execute("SELECT id,kind,network,state,created FROM requests WHERE user_id=? AND (?='' OR state=?) ORDER BY id DESC LIMIT 26 OFFSET ?",(user,status,status,offset)).fetchall()
    return {"items":[dict(r) for r in rows[:25]],"next":offset+25 if len(rows)>25 else None}


@app.get("/api/requests/{rid}")
def request_view(rid: int,user=Depends(authorize),db=Depends(ledger_database)):
    row = db.execute("SELECT id,kind,network,amount,address,state,created FROM requests WHERE id=? AND user_id=?", (rid,user)).fetchone()
    if not row:
        raise HTTPException(404,"Request unavailable.")
    out = dict(row)
    out["amount"] = native(out["network"],int(out["amount"])) if out["amount"] else None
    if linked(user):
        entry=db.execute("SELECT txid FROM requests WHERE id=? AND user_id=?",(rid,user)).fetchone()
        if out["kind"] == "deposit" and out["amount"] is None:
            credited=db.execute("SELECT amount FROM ledger WHERE user_id=? AND network=? AND kind='deposit' AND reference=?",
                                (user,out["network"],str(rid))).fetchone()
            out["amount"]=native(out["network"],int(credited[0])) if credited else None
        return {**out,"receipt":entry[0],"fee":None,"total":out["amount"]}
    return {**out,"receipt":f"SIMULATED-{rid}","fee":"0","total":out["amount"]}


def save_request(body, kind, user, db):
    if body.network not in PRICES:
        raise HTTPException(422,"Choose a supported asset.")
    try:
        value = finance.amount_units(body.network,body.amount)
    except finance.FinanceError as error:
        raise HTTPException(422,str(error))
    if kind == "withdrawal" and not body.destination.startswith("demo:"):
        raise HTTPException(422,"Use a simulated destination beginning with demo:.")
    payload = json.dumps([kind,body.network,str(value),body.destination])
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT payload,request_id FROM demo_ops WHERE user_id=? AND key=?", (user,body.key)).fetchone()
        if old:
            if old[0] != payload:
                raise HTTPException(409,"This confirmation key was already used.")
            return request_view(old[1],user,db)
        if kind == "withdrawal" and value > finance.balance(db,user,body.network):
            raise HTTPException(409,"Insufficient simulated balance.")
        state = "credit" if kind == "deposit" else "draft"
        dest = "SIMULATED — NO TRANSFER" if kind=="deposit" else body.destination
        rid = db.execute("INSERT INTO requests(user_id,kind,network,address,amount,state) VALUES (?,?,?,?,?,?)",
                         (user,kind,body.network,dest,str(value),state)).lastrowid
        db.execute("INSERT INTO demo_ops VALUES (?,?,?,?)",(user,body.key,payload,rid))
        if kind == "deposit":
            finance.entry(db,user,body.network,value,"deposit",rid,"Simulated fixture")
            demo_notice(db,user,"Simulated deposit credited",f"request:{rid}")
    return request_view(rid,user,db)


@app.post("/api/demo/deposits")
def deposit(body: Money,user=Depends(demo_only),db=Depends(database)):
    return save_request(body,"deposit",user,db)


@app.post("/api/demo/withdrawals/preview")
def preview(body: Money,user=Depends(demo_only),db=Depends(database)):
    return save_request(body,"withdrawal",user,db)


@app.post("/api/demo/withdrawals/{rid}/{action}")
def withdrawal(rid: int,action: str,user=Depends(demo_only),db=Depends(database)):
    if action not in {"confirm","cancel"}:
        raise HTTPException(404)
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = request_view(rid,user,db)
        if old["kind"] != "withdrawal":
            raise HTTPException(404)
        if old["state"] == ("pending" if action=="confirm" else "expired"):
            return old
        if old["state"] != "draft":
            raise HTTPException(409,"Preview is already closed.")
        state = "expired"
        if action == "confirm":
            state = "pending"
            amount = finance.amount_units(old["network"],old["amount"])
            if amount > finance.balance(db,user,old["network"]):
                raise HTTPException(409,"Insufficient simulated balance.")
            finance.entry(db,user,old["network"],-amount,"withdrawal reserved",rid,"Simulated withdrawal")
            demo_notice(db,user,"Simulated withdrawal pending",f"request:{rid}")
        db.execute("UPDATE requests SET state=? WHERE id=?",(state,rid))
    return request_view(rid,user,db)


def ticket_view(db,rid,user,operator=False):
    row = db.execute("SELECT id,subject,status,created FROM demo_tickets WHERE id=? AND (? OR user_id=?)", (rid,operator,user)).fetchone()
    if not row:
        raise HTTPException(404,"Ticket unavailable.")
    messages = db.execute("SELECT id,staff,body,created FROM demo_messages WHERE ticket_id=? ORDER BY id LIMIT 100",(rid,))
    return {**dict(row),"messages":[dict(message) for message in messages]}


@app.get("/api/support/tickets")
def tickets(user=Depends(demo_only),db=Depends(database)):
    return [dict(row) for row in db.execute("SELECT id,subject,status,created FROM demo_tickets WHERE user_id=? ORDER BY id DESC LIMIT 30",(user,))]


@app.post("/api/support/tickets")
def create_ticket(body: Ticket,user=Depends(demo_only),db=Depends(database)):
    with db:
        rid=db.execute("INSERT INTO demo_tickets(user_id,subject) VALUES (?,?)",(user,body.subject)).lastrowid
        db.execute("INSERT INTO demo_messages(ticket_id,author_id,staff,body) VALUES (?,?,0,?)",(rid,user,body.body))
    return ticket_view(db,rid,user)


@app.get("/api/support/tickets/{rid}")
def view_ticket(rid: int,user=Depends(demo_only),db=Depends(database)):
    return ticket_view(db,rid,user)


@app.post("/api/support/tickets/{rid}/messages")
def ticket_message(rid: int,body: Message,user=Depends(demo_only),db=Depends(database)):
    ticket_view(db,rid,user)
    with db:
        result=db.execute("UPDATE demo_tickets SET status=status WHERE id=? AND status!='resolved'",(rid,))
        if not result.rowcount:
            raise HTTPException(409,"This ticket is resolved.")
        db.execute("INSERT INTO demo_messages(ticket_id,author_id,staff,body) VALUES (?,?,0,?)",(rid,user,body.body))
    return ticket_view(db,rid,user)


def reconciliation(db):
    result = []
    for network, symbol in finance.ASSETS.items():
        available = sum(int(r[0]) for r in db.execute("SELECT amount FROM ledger WHERE network=?", (network,)))
        pending = db.execute("SELECT id,user_id,amount FROM requests WHERE network=? AND kind='withdrawal' AND state='pending'", (network,)).fetchall()
        held = sum(int(row["amount"]) for row in pending)
        discrepancies = []
        for row in pending:
            recorded = sum(int(r[0]) for r in db.execute(
                "SELECT amount FROM ledger WHERE network=? AND user_id=? AND reference=? AND kind IN ('withdrawal reserved','withdrawal released')",
                (network,row["user_id"],str(row["id"])),
            ))
            if recorded != -int(row["amount"]):
                discrepancies.append(row["id"])
        result.append({"symbol":symbol,"available":native(network,available),"reserved":native(network,held),"discrepancies":discrepancies})
    return result


@app.get("/api/ops/audit.csv")
def redacted_audit(user=Depends(staff),db=Depends(database)):
    buffer = io.StringIO()
    out = csv.writer(buffer)
    out.writerow(["SIMULATED AUDIT","Action","UTC"])
    for row in db.execute("SELECT id,action,created FROM demo_audit ORDER BY id DESC LIMIT 500"):
        out.writerow(row)
    return Response(buffer.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=nora-demo-audit.csv"})


@app.get("/api/ops")
def operations(user=Depends(staff),db=Depends(database)):
    return {"accounts":db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "pending_identities":[r[0] for r in db.execute("SELECT user_id FROM demo_ids WHERE id_state='Synthetic fixture pending' LIMIT 30")],
            "pending_payouts":[dict(r) for r in db.execute("SELECT id,network,amount FROM requests WHERE kind='withdrawal' AND state='pending' LIMIT 30")],
            "tickets":[dict(r) for r in db.execute("SELECT id,subject,status FROM demo_tickets ORDER BY id DESC LIMIT 30")],
            "audit":[dict(r) for r in db.execute("SELECT actor,action,record_id,created FROM demo_audit ORDER BY id DESC LIMIT 30")],
            "reconciliation":reconciliation(db),
            "ledger":[dict(r) for r in db.execute("SELECT network,kind,amount,created FROM ledger ORDER BY id DESC LIMIT 20")],
            "adapter":"Simulation only","worker":"No live wallet worker in demo"}


@app.post("/api/ops/review/{kind}/{rid}/{action}")
def decide(kind: str,rid: int,action: str,user=Depends(staff),db=Depends(database)):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if kind=="identity" and action in {"approve","decline"}:
            state = "Synthetic fixture approved" if action=="approve" else "Synthetic fixture declined"
            changed=db.execute("UPDATE demo_ids SET id_state=? WHERE user_id=? AND id_state='Synthetic fixture pending'",(state,rid)).rowcount
        elif kind=="payout" and action in {"paid","decline"}:
            row=db.execute("SELECT user_id,network,amount FROM requests WHERE id=? AND kind='withdrawal' AND state='pending'",(rid,)).fetchone()
            changed=bool(row)
            if row:
                if action=="decline":
                    finance.entry(db,row["user_id"],row["network"],int(row["amount"]),"withdrawal released",rid,"Simulated decline")
                db.execute("UPDATE requests SET state=? WHERE id=?",("paid" if action=="paid" else "reject",rid))
                demo_notice(db,row["user_id"],"Simulated withdrawal updated",f"request:{rid}")
        else:
            raise HTTPException(404)
        if not changed:
            raise HTTPException(409,"Request is already closed or unavailable.")
        db.execute("INSERT INTO demo_audit(actor,action,record_id) VALUES (?,?,?)",(user,kind+"."+action,rid))
    return operations(user,db)


@app.get("/api/ops/tickets/{rid}")
def staff_ticket(rid: int,user=Depends(staff),db=Depends(database)):
    return ticket_view(db,rid,user,True)


@app.post("/api/ops/tickets/{rid}/{action}")
def staff_ticket_update(rid: int,action: str,body: Message,user=Depends(staff),db=Depends(database)):
    if action not in {"reply","resolve"}:
        raise HTTPException(404)
    ticket_view(db,rid,user,True)
    with db:
        changed=db.execute("UPDATE demo_tickets SET status=? WHERE id=? AND status!='resolved'",("resolved" if action=="resolve" else "in progress",rid))
        if not changed.rowcount:
            raise HTTPException(409,"This ticket is resolved.")
        db.execute("INSERT INTO demo_messages(ticket_id,author_id,staff,body) VALUES (?,?,1,?)",(rid,user,body.body))
        db.execute("INSERT INTO demo_audit(actor,action,record_id) VALUES (?,?,?)",(user,"ticket."+action,rid))
        owner=db.execute("SELECT user_id FROM demo_tickets WHERE id=?",(rid,)).fetchone()[0]
        demo_notice(db,owner,"Support ticket updated",f"ticket:{rid}")
    return ticket_view(db,rid,user,True)


@app.get("/api/statements")
def statement_options(user=Depends(authorize)):
    return {"periods":["30d","all"],"formats":["csv","pdf"]}


@app.get("/api/statements/{period}/{fmt}")
def statement(period: str,fmt: str,user=Depends(authorize),db=Depends(ledger_database)):
    if period not in {"30d","all"} or fmt not in {"csv","pdf"}:
        raise HTTPException(404)
    cutoff=(datetime.now(UTC)-timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S") if period=="30d" else ""
    title="ACCOUNT LEDGER STATEMENT" if linked(user) else "SIMULATED / NORA INVEST DEMO"
    filename="nora-statement" if linked(user) else "nora-demo"
    output=[[title],["Period",period],["Asset","Opening","Movements","Closing"]]
    ledger=db.execute("SELECT network,kind,created,amount FROM ledger WHERE user_id=? ORDER BY created,id",(user,)).fetchall()
    for network,symbol in finance.ASSETS.items():
        opening=sum(int(r["amount"]) for r in ledger if r["network"]==network and r["created"]<cutoff)
        movements=sum(int(r["amount"]) for r in ledger if r["network"]==network and r["created"]>=cutoff)
        output.append([symbol,*[native(network,n) for n in (opening,movements,opening+movements)]])
    output.append(["UTC","Asset","Type","Amount"])
    output += [[r["created"],finance.ASSETS[r["network"]],r["kind"],native(r["network"],int(r["amount"]))] for r in ledger if r["created"]>=cutoff]
    if fmt=="csv":
        buffer=io.StringIO()
        csv.writer(buffer).writerows(output)
        return Response(buffer.getvalue(),media_type="text/csv",headers={"Content-Disposition":f"attachment; filename={filename}.csv"})
    from reportlab.pdfgen.canvas import Canvas
    buffer=io.BytesIO()
    pdf=Canvas(buffer)
    y=780
    for row in output:
        if y==780:
            pdf.setFont("Helvetica-Bold",16)
            pdf.drawString(40,810,title)
            pdf.setFont("Helvetica",9)
        pdf.drawString(40,y,"   |   ".join(row))
        y-=14
        if y<50:
            pdf.showPage()
            y=780
    pdf.save()
    return Response(buffer.getvalue(),media_type="application/pdf",headers={"Content-Disposition":f"attachment; filename={filename}.pdf"})


if (ROOT / "miniapp" / "dist").is_dir():
    app.mount("/",StaticFiles(directory=ROOT / "miniapp" / "dist",html=True),name="miniapp")
