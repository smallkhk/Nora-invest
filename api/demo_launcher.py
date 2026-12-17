"""Optional Telegram launch bot for the isolated Mini App demo."""
import json
import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.error import HTTPError
from api.main import connect
from urllib.request import Request, urlopen

TOKEN = os.environ["NORA_DEMO_BOT_TOKEN"]
URL = os.environ["NORA_DEMO_APP_URL"]


def telegram(method, **args):
    request = Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=json.dumps(args).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=35) as response:
        return json.load(response)["result"]


def run():
    parsed = urlsplit(URL)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise SystemExit("Set an HTTPS demo URL.")
    profile = telegram("getMe")
    if profile["username"].casefold() == "cloudkeyssbot":
        raise SystemExit("Use a separate Telegram development bot.")
    action = {"text": "Open Nora Invest Demo", "web_app": {"url": URL}}
    telegram("setChatMenuButton", menu_button={"type": "web_app", **action})
    offset = 0
    db = connect()
    while True:
        for row in db.execute("SELECT id,user_id,body FROM notices WHERE state='pending' ORDER BY id LIMIT 20").fetchall():
            event = json.loads(row["body"])
            query = dict(parse_qsl(parsed.query))
            query["open"] = event["route"]
            target = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))
            link = {"text":"Open demo update","web_app":{"url":target}}
            try:
                telegram("sendMessage",chat_id=row["user_id"],text=event["label"],
                         reply_markup={"inline_keyboard":[[link]]})
            except HTTPError as error:
                if error.code not in {400,403}:
                    continue
                state = "undeliverable"
            else:
                state = "sent"
            with db:
                db.execute("UPDATE notices SET state=? WHERE id=?",(state,row["id"]))
        for update in telegram("getUpdates", offset=offset, timeout=25, allowed_updates=["message"]):
            chat = update.get("message", {}).get("chat", {})
            if chat.get("type") == "private":
                telegram("sendMessage", chat_id=chat["id"],
                         text="Nora Invest Demo · simulated funds only.",
                         reply_markup={"inline_keyboard": [[action]]})
            offset = update["update_id"] + 1


if __name__ == "__main__":
    try:
        run()
    except OSError as error:
        raise SystemExit(f"Telegram demo launcher failed ({getattr(error, 'code', type(error).__name__)}).") from None
