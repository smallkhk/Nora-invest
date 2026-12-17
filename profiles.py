import re
from html import escape

DOCUMENT_TYPES = {"image/jpeg", "image/png", "application/pdf"}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS profiles (
            user_id INTEGER PRIMARY KEY, telegram_name TEXT, username TEXT,
            full_name TEXT, email TEXT, editing TEXT
        );
        CREATE TABLE IF NOT EXISTS identity_reviews (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, source_message INTEGER NOT NULL,
            full_name TEXT NOT NULL, state TEXT NOT NULL, reviewer_id INTEGER, admin_message INTEGER,
            submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT,
            UNIQUE(user_id, source_message)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_identity_review
            ON identity_reviews(user_id) WHERE state IN ('uploading', 'pending');
    """)


def capture(db, sender):
    name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name"))))
    with db:
        db.execute("""
            INSERT INTO profiles(user_id,telegram_name,username) VALUES (?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET telegram_name=excluded.telegram_name,username=excluded.username
        """, (sender["id"], name, sender.get("username")))


def latest_review(db, user):
    row = db.execute(
        "SELECT state FROM identity_reviews WHERE user_id=? ORDER BY id DESC LIMIT 1",
        (user,),
    ).fetchone()
    return row[0] if row else None


def reserve_upload(db, user, message):
    row = db.execute("SELECT full_name,editing FROM profiles WHERE user_id=?", (user,)).fetchone()
    if not row or row[1] != "identity_upload":
        return None
    file = message["photo"][-1] if message.get("photo") else message.get("document", {})
    allowed = message.get("photo") or file.get("mime_type") in DOCUMENT_TYPES
    if not allowed or file.get("file_size", 0) > 10_000_000:
        raise ValueError("Upload an ID photo, JPEG, PNG, or PDF under 10 MB.")
    with db:
        already = db.execute(
            "SELECT id,full_name,state FROM identity_reviews WHERE user_id=? AND source_message=?",
            (user, message["message_id"]),
        ).fetchone()
        if already:
            return already[:2] if already[2] == "uploading" else None
        review_id = db.execute(
            "INSERT INTO identity_reviews(user_id,source_message,full_name,state) VALUES (?,?,?,'uploading')",
            (user, message["message_id"], row[0]),
        ).lastrowid
    return review_id, row[0]


def finish_upload(db, review_id, user, admin_message):
    with db:
        db.execute(
            "UPDATE identity_reviews SET state='pending',admin_message=? WHERE id=? AND state='uploading'",
            (admin_message, review_id),
        )
        db.execute("UPDATE profiles SET editing=NULL WHERE user_id=?", (user,))


def cancel_upload(db, review_id):
    with db:
        db.execute("DELETE FROM identity_reviews WHERE id=? AND state='uploading'", (review_id,))


def review(db, reviewer, command, args):
    if command == "/identity_queue":
        pending = db.execute(
            "SELECT id,full_name FROM identity_reviews WHERE state='pending' ORDER BY id LIMIT 15"
        ).fetchall()
        queue = "\n".join(f"#{review_id} · {escape(name)}" for review_id, name in pending)
        return "<b>NORA INVEST  /  IDENTITY QUEUE</b>\n\n🪪 <b>Pending reviews</b>\n" + (queue or "No pending submissions."), [["Admin"]]
    if len(args) != 1 or not re.fullmatch(r"[0-9]{1,15}", args[0]):
        return "Choose Approve or Decline on the ID submission.", [["Admin"]]
    review_id = int(args[0])
    state = "approved" if command == "/identity_approve" else "declined"
    with db:
        submission = db.execute(
            "SELECT user_id,admin_message FROM identity_reviews WHERE id=? AND state='pending'", (review_id,),
        ).fetchone()
        if not submission:
            return "This submission is already closed or unavailable.", [["Admin"]]
        db.execute(
            "UPDATE identity_reviews SET state=?,reviewer_id=?,reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
            (state, reviewer, review_id),
        )
        message = ("✅ Your identity was approved." if state == "approved"
                   else "Your identity submission was declined. You can submit another ID from Account.")
        db.execute("INSERT INTO notices(user_id,body) VALUES (?,?)", (submission[0], message))
    return f"Identity submission #{review_id} · {state}.", [["Admin"]]


def handle(db, user, admin, message, command, args):
    if command in {"/identity_queue", "/identity_approve", "/identity_decline"}:
        if user != admin:
            return "This action is restricted to the admin.", [["Main menu"]]
        return review(db, user, command, args)
    with db:
        db.execute("INSERT OR IGNORE INTO profiles(user_id) VALUES (?)", (user,))
    name, username, full_name, email, field = db.execute(
        "SELECT telegram_name,username,full_name,email,editing FROM profiles WHERE user_id=?", (user,),
    ).fetchone()
    status = latest_review(db, user)
    if command in {"/set_full_name", "/set_email"}:
        field = "full_name" if command == "/set_full_name" else "email"
        if field == "full_name" and status in {"uploading", "pending", "approved"}:
            return "Contact support to change a legal name tied to an identity review.", [["Account"]]
        with db:
            db.execute("UPDATE profiles SET editing=? WHERE user_id=?", (field, user))
        prompt = "Enter your full legal name as it appears on your ID." if field == "full_name" else "Enter your email address."
        return prompt, [["Account"]]
    if field in {"full_name", "email"} and not command.startswith("/"):
        value = " ".join(message.split())
        if field == "email":
            valid = len(value) <= 254 and bool(re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", value))
        else:
            valid = 2 <= len(value) <= 120 and any(char.isalpha() for char in value)
        if not valid:
            return "Please check the value and try again.", [["Account"]]
        with db:
            db.execute(f"UPDATE profiles SET {field}=?,editing=NULL WHERE user_id=?", (value, user))
        return "✅ Profile saved.", [["Account"]]
    if field == "identity_upload" and not command.startswith("/"):
        return "Send your ID as a photo, JPEG, PNG, or PDF.", [["Account"]]
    if command in {"/identity", "/identity_status"}:
        if status in {"pending", "uploading", "approved"}:
            label = "✅ Identity approved." if status == "approved" else "🕒 Your identity review is pending."
            return label, [["Account"]]
        if not full_name or not email:
            return "Add your full name and email before starting verification.", [["/set_full_name", "/set_email"], ["Account"]]
        with db:
            db.execute("UPDATE profiles SET editing='identity_upload' WHERE user_id=?", (user,))
        return ("<b>NORA INVEST  /  IDENTITY</b>\n\n🪪 <b>Upload your ID</b>\n"
                "Send one clear photo or PDF of your government-issued ID.\n\n"
                "<b>Who can see it?</b>\nYour submission goes to the Nora Invest admin for manual review. "
                "Tap Account to cancel before uploading."), [["Account"]]
    if command.startswith("/") and field:
        with db:
            db.execute("UPDATE profiles SET editing=NULL WHERE user_id=?", (user,))
    if command == "/account":
        badge, label = {
            "approved": ("✅", "Approved"),
            "pending": ("⏳", "Awaiting admin review"),
            "uploading": ("⏳", "Submitting"),
            "declined": ("⚠️", "Declined · you can resubmit"),
        }.get(status, ("○", "Not started"))
        handle = f"  <code>@{escape(username)}</code>" if username else ""
        legal = escape(full_name) if full_name else "<i>Add your name</i>"
        contact = escape(email) if email else "<i>Add your email</i>"
        if not full_name or not email:
            guidance = "Add your legal name and email to start ID verification."
        elif status in {"pending", "uploading"}:
            guidance = "The bot will message you when the admin finishes reviewing your ID."
        elif status == "approved":
            guidance = ""
        else:
            guidance = "Use Verify identity to submit your government-issued ID."
        rows = [
            "<b>NORA INVEST  /  ACCOUNT</b>",
            f"👤 <b>{escape(name or 'Telegram member')}</b>{handle}",
            "", "<b>Profile details</b>",
            f"Full name   {legal}", f"Email   {contact}",
            "", "<b>🪪 Identity verification</b>", f"{badge} {label}",
        ]
        if guidance:
            rows.append(f"<i>{guidance}</i>")
        return "\n".join(rows), [
            ["/set_full_name", "/set_email"], ["/identity"], ["Portfolio", "Main menu"],
        ]
    return None
