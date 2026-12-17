"""Shared display-name settings for Nora Invest's bot and Mini App."""
import html
import json
from pathlib import Path
import unicodedata

DEFAULT = "Nora Invest"
THEME_DEFAULT = "obsidian"
THEME_IDS = frozenset(
    theme["id"] for theme in json.loads(
        (Path(__file__).resolve().parent / "miniapp" / "src" / "themes.json").read_text()
    )
)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS brand_settings (
        id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL, updated_by INTEGER NOT NULL,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")


def name(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='brand_settings' AND type='table'").fetchone():
        return DEFAULT
    row = db.execute("SELECT name FROM brand_settings WHERE id=1").fetchone()
    return row[0] if row else DEFAULT


def update(db, value, admin):
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("Enter a brand name without line breaks or control characters.")
    value = " ".join(value.split())
    if not 2 <= len(value) <= 40 or not any(char.isalnum() for char in value):
        raise ValueError("Use 2–40 characters, including at least one letter or number.")
    with db:
        initialize(db)
        db.execute("""
            INSERT INTO brand_settings(id,name,updated_by) VALUES (1,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,updated_by=excluded.updated_by,
            updated_at=CURRENT_TIMESTAMP
        """, (value, admin))
    return value


def heading(text, value):
    if text.startswith("<b>NORA INVEST  /  "):
        return text.replace("<b>NORA INVEST  /  ", "<b>" + html.escape(value.upper()) + "  /  ", 1)
    return text



def theme(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='theme_settings' AND type='table'").fetchone():
        return THEME_DEFAULT
    row = db.execute("SELECT theme FROM theme_settings WHERE id=1").fetchone()
    return row[0] if row and row[0] in THEME_IDS else THEME_DEFAULT


def update_theme(db, value, admin):
    if value not in THEME_IDS:
        raise ValueError("Choose one of the available themes.")
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS theme_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), theme TEXT NOT NULL, updated_by INTEGER NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("""INSERT INTO theme_settings(id,theme,updated_by) VALUES (1,?,?)
                      ON CONFLICT(id) DO UPDATE SET theme=excluded.theme,updated_by=excluded.updated_by,
                      updated_at=CURRENT_TIMESTAMP""", (value, admin))
    return value
