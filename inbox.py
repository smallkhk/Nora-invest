"""Shared operations inbox on the existing Nora Invest ledger."""

def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS support_status (
            ticket_id INTEGER PRIMARY KEY, status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS notice_reads (
            user_id INTEGER PRIMARY KEY, seen_through INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS support_initiators (
            ticket_id INTEGER PRIMARY KEY, admin_id INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS support_replies (
            id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL, author_id INTEGER NOT NULL,
            staff INTEGER NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)


def overview(db):
    requests = db.execute("""
        SELECT r.id,r.user_id,r.kind,r.network,r.amount,r.address,r.txid,r.created,
               c.confirmed_amount,p.telegram_name
        FROM requests r LEFT JOIN chain_checks c ON r.id=c.request_id
        LEFT JOIN profiles p ON p.user_id=r.user_id
        WHERE r.state='pending' ORDER BY r.id LIMIT 100
    """)
    return {
        "requests":[dict(row) for row in requests],
        "identity":[dict(row) for row in db.execute(
            "SELECT id,user_id,full_name,submitted_at FROM identity_reviews WHERE state='pending' ORDER BY id LIMIT 50"
        )],
        "support":tickets(db),
        "counts":{
            **dict(db.execute("SELECT kind,COUNT(*) FROM requests WHERE state='pending' GROUP BY kind")),
            "identity":db.execute("SELECT COUNT(*) FROM identity_reviews WHERE state='pending'").fetchone()[0],
            "support":db.execute("SELECT COUNT(*) FROM support_tickets t LEFT JOIN support_status s ON s.ticket_id=t.id "
                                 "WHERE COALESCE(s.status,'open')!='resolved'").fetchone()[0],
        },
    }


def tickets(db, owner=None):
    condition = "WHERE t.user_id=?" if owner is not None else ""
    values = (owner,) if owner is not None else ()
    rows = db.execute(
        "SELECT t.id,t.user_id,t.request_id,t.created,substr(t.body,1,120) AS summary,coalesce(s.status,'open') AS status "
        "FROM support_tickets t LEFT JOIN support_status s ON s.ticket_id=t.id " + condition +
        " ORDER BY CASE WHEN COALESCE(s.status,'open')='resolved' THEN 1 ELSE 0 END,t.id DESC LIMIT 50", values,
    )
    return [dict(row) for row in rows]


def conversation(db, ticket_id, user, admin=False):
    row = db.execute(
        "SELECT t.*,coalesce(s.status,'open') AS status FROM support_tickets t "
        "LEFT JOIN support_status s ON s.ticket_id=t.id WHERE t.id=? AND (? OR user_id=?)",
        (ticket_id, admin, user),
    ).fetchone()
    if not row:
        return None
    replies = [dict(reply) for reply in db.execute(
        "SELECT id,staff,body,created FROM support_replies WHERE ticket_id=? ORDER BY id DESC LIMIT 99", (ticket_id,),
    )]
    return {"id":row["id"],"user_id":row["user_id"],"request_id":row["request_id"],"status":row["status"],
            "messages":[{"id":0,"staff":bool(db.execute("SELECT 1 FROM support_initiators WHERE ticket_id=?",(ticket_id,)).fetchone()),"body":row["body"],"created":row["created"]},*reversed(replies)]}
