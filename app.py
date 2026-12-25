"""Boki.blog: a small multi-user blog.

Run it with:   flask --app app run
Full setup steps are in README.md.
"""
import json
import calendar
import hashlib
import hmac
import os
import random
import re
import secrets
import sqlite3
import time
import uuid
import unicodedata
from datetime import datetime
from functools import wraps
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urlsplit

import click
import regex
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)
from markupsafe import Markup, escape
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.environ.get(
    "BLOG_DATA_DIR", os.path.join(BASE_DIR, "instance"))
UPLOAD_DIR = os.path.join(INSTANCE_DIR, "uploads")
FONT_DIR = os.path.join(BASE_DIR, "static", "fonts")
os.makedirs(INSTANCE_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)
DB_PATH = os.environ.get("BLOG_DB", os.path.join(INSTANCE_DIR, "blog.db"))

PER_PAGE = 10
MAX_IMAGE_BYTES = 5 * 1024 * 1024
UNLOCK_SECONDS = 30 * 60          # how long the signup page stays unlocked
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


# ----------------------------------------------------------------------
# App setup
# ----------------------------------------------------------------------

def load_secret_key():
    """Return the configured cookie-signing key after validating its length."""
    key = os.environ.get("SECRET_KEY")
    if not key or len(key.encode("utf-8")) < 32:
        raise RuntimeError(
            "Set SECRET_KEY to a value of at least 32 bytes in the environment.")
    return key


app = Flask(__name__)
app.config.update(
    SECRET_KEY=load_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("BLOG_HTTPS") == "1",
    PERMANENT_SESSION_LIFETIME=14 * 24 * 3600,
    MAX_CONTENT_LENGTH=6 * 1024 * 1024,
    TEMPLATES_AUTO_RELOAD=True,
    SITE_NAME=os.environ.get("SITE_NAME", "Boki.blog"),
)


# ----------------------------------------------------------------------
# Database
# ----------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    bio           TEXT NOT NULL DEFAULT '',
    avatar        TEXT,
    profile_bg    TEXT NOT NULL DEFAULT '#D9DD92',
    profile_text  TEXT NOT NULL DEFAULT '#2E2836'
);

CREATE TABLE IF NOT EXISTS posts (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT,
    image      TEXT,
    text_color TEXT NOT NULL DEFAULT '#2E2836',
    title_color TEXT NOT NULL DEFAULT '#2E2836',
    background_color TEXT NOT NULL DEFAULT '#D9DD92',
    accent_color TEXT NOT NULL DEFAULT '#6A2E35',
    surface_color TEXT NOT NULL DEFAULT '#D3BE7A',
    button_text_color TEXT NOT NULL DEFAULT '#D9DD92'
);
CREATE INDEX IF NOT EXISTS posts_created ON posts(created_at);
CREATE INDEX IF NOT EXISTS posts_user ON posts(user_id, created_at);

CREATE TABLE IF NOT EXISTS calendar_access (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS calendar_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS calendar_entries_day ON calendar_entries(day, id);

CREATE TABLE IF NOT EXISTS post_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    image TEXT,
    video_url TEXT NOT NULL DEFAULT '',
    text_color TEXT NOT NULL DEFAULT '#2E2836',
    title_color TEXT NOT NULL DEFAULT '#2E2836',
    background_color TEXT NOT NULL DEFAULT '#D9DD92',
    accent_color TEXT NOT NULL DEFAULT '#6A2E35',
    surface_color TEXT NOT NULL DEFAULT '#D3BE7A',
    button_text_color TEXT NOT NULL DEFAULT '#D9DD92',
    saved INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS post_drafts_user ON post_drafts(user_id, updated_at);

CREATE TABLE IF NOT EXISTS likes (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    post_id    INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, post_id)
);
CREATE INDEX IF NOT EXISTS likes_post_time ON likes(post_id, created_at);

CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    post_id    INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    image      TEXT,
    parent_id  INTEGER REFERENCES comments(id) ON DELETE SET NULL,
    edited_at  TEXT
);
CREATE INDEX IF NOT EXISTS comments_post_time ON comments(post_id, created_at);

CREATE TABLE IF NOT EXISTS comment_likes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    comment_id INTEGER NOT NULL REFERENCES comments(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, comment_id)
);

CREATE TABLE IF NOT EXISTS follows (
    follower_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    followed_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (follower_id, followed_id),
    CHECK (follower_id <> followed_id)
);
CREATE INDEX IF NOT EXISTS follows_followed ON follows(followed_id);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    link TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    is_read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications(user_id, is_read, id);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS crossword_state (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    solution   TEXT NOT NULL,
    clues      TEXT NOT NULL,
    alternate_clues TEXT NOT NULL DEFAULT '{}',
    post_id    INTEGER REFERENCES posts(id) ON DELETE SET NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS crossword_completions (
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    puzzle_version INTEGER NOT NULL,
    guess        TEXT,
    completed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, puzzle_version)
);

CREATE TABLE IF NOT EXISTS crossword_progress (
    user_id        INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    puzzle_version INTEGER NOT NULL,
    answers        TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS bokword_archive (
    id         INTEGER PRIMARY KEY,
    solution   TEXT NOT NULL,
    clues      TEXT NOT NULL,
    alternate_clues TEXT NOT NULL DEFAULT '{}',
    victors    TEXT NOT NULL DEFAULT '[]',
    post_id    INTEGER REFERENCES posts(id) ON DELETE SET NULL,
    cleared_at TEXT NOT NULL DEFAULT (datetime('now')),
    position   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS boknections_archive (
    id         INTEGER PRIMARY KEY,
    puzzle     TEXT NOT NULL,
    victors    TEXT NOT NULL DEFAULT '[]',
    post_id    INTEGER REFERENCES posts(id) ON DELETE SET NULL,
    cleared_at TEXT NOT NULL DEFAULT (datetime('now')),
    position   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS boknections_state (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    puzzle     TEXT NOT NULL,
    post_id    INTEGER REFERENCES posts(id) ON DELETE SET NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    archive_id INTEGER REFERENCES boknections_archive(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS boknections_progress (
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    puzzle_version INTEGER NOT NULL,
    attempts_used  INTEGER NOT NULL DEFAULT 0,
    locked         TEXT NOT NULL DEFAULT '[]',
    wild_found     INTEGER NOT NULL DEFAULT 0,
    solved         INTEGER NOT NULL DEFAULT 0,
    placement      TEXT,
    PRIMARY KEY (user_id, puzzle_version)
);

CREATE TABLE IF NOT EXISTS bokopsaraki_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    start_word TEXT NOT NULL,
    end_word TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS bokopsaraki_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    puzzle_version INTEGER NOT NULL,
    current_word TEXT NOT NULL,
    solved INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, puzzle_version)
);
CREATE TABLE IF NOT EXISTS bokopsaraki_words (
    word TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS bokopsaraki_history (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    puzzle_version INTEGER NOT NULL,
    word TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bokopsaraki_history_player
    ON bokopsaraki_history(user_id, puzzle_version, id);

CREATE TABLE IF NOT EXISTS hidden_bok_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    answer TEXT NOT NULL,
    hint TEXT NOT NULL,
    alternate_hint TEXT NOT NULL DEFAULT '',
    alternate_hint_available INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    archive_id INTEGER REFERENCES hidden_bok_archive(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS hidden_bok_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    puzzle_version INTEGER NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    cells TEXT,
    solved INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, puzzle_version)
);
CREATE TABLE IF NOT EXISTS hidden_bok_archive (
    id INTEGER PRIMARY KEY,
    answer TEXT NOT NULL,
    hint TEXT NOT NULL,
    victors TEXT NOT NULL DEFAULT '[]',
    cleared_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS archive_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game TEXT NOT NULL,
    entry_id INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT '{}',
    won INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, game, entry_id)
);
"""


COWARD_USERNAME = "Coward"
COWARD_PASSWORD = "IDELETECOMMENT"
DELETED_COMMENT_TEXT = "I deleted my comment"


def migrate_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    conn.execute("DELETE FROM settings WHERE key = 'spotlight_user_id'")
    user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    comment_columns = {row[1] for row in conn.execute("PRAGMA table_info(comments)")}
    if "email" in user_columns:
        conn.execute("DROP INDEX IF EXISTS users_email_unique")
        conn.execute("ALTER TABLE users DROP COLUMN email")
    migrations = {
        "users": {
            "bio": "TEXT NOT NULL DEFAULT ''",
            "avatar": "TEXT",
            "avatar_position_x": "INTEGER NOT NULL DEFAULT 50",
            "avatar_position_y": "INTEGER NOT NULL DEFAULT 50",
            "profile_bg": "TEXT NOT NULL DEFAULT '#D9DD92'",
            "profile_text": "TEXT NOT NULL DEFAULT '#2E2836'",
            "boknections_victories": "INTEGER NOT NULL DEFAULT 0",
            "bokopsaraki_victories": "INTEGER NOT NULL DEFAULT 0",
            "hidden_bok_use_alternate_hint": "INTEGER NOT NULL DEFAULT 0",
            "session_nonce": "TEXT NOT NULL DEFAULT ''",
        },
        "posts": {
            "image": "TEXT",
            "video_url": "TEXT NOT NULL DEFAULT ''",
            "text_color": "TEXT NOT NULL DEFAULT '#2E2836'",
            "title_color": "TEXT NOT NULL DEFAULT '#2E2836'",
            "background_color": "TEXT NOT NULL DEFAULT '#D9DD92'",
            "accent_color": "TEXT NOT NULL DEFAULT '#6A2E35'",
            "surface_color": "TEXT NOT NULL DEFAULT '#D3BE7A'",
            "button_text_color": "TEXT NOT NULL DEFAULT '#D9DD92'",
        },
        "post_drafts": {
            "saved": "INTEGER NOT NULL DEFAULT 1",
        },
        "crossword_completions": {
            "guess": "TEXT",
        },
        "crossword_state": {
            "alternate_clues": "TEXT NOT NULL DEFAULT '{}'",
            "post_id": "INTEGER REFERENCES posts(id) ON DELETE SET NULL",
        },
        "bokword_archive": {
            "alternate_clues": "TEXT NOT NULL DEFAULT '{}'",
        },
        "hidden_bok_progress": {
            "cells": "TEXT",
        },
        "boknections_progress": {
            "placement": "TEXT",
        },
        "hidden_bok_state": {
            "archive_id": "INTEGER REFERENCES hidden_bok_archive(id) ON DELETE SET NULL",
            "alternate_hint": "TEXT NOT NULL DEFAULT ''",
            "alternate_hint_available": "INTEGER NOT NULL DEFAULT 0",
        },
        "boknections_state": {
            "archive_id": "INTEGER REFERENCES boknections_archive(id) ON DELETE SET NULL",
            "post_id": "INTEGER REFERENCES posts(id) ON DELETE SET NULL",
        },
        "boknections_archive": {
            "post_id": "INTEGER REFERENCES posts(id) ON DELETE SET NULL",
        },
        "comments": {
            "image": "TEXT",
            "parent_id": "INTEGER REFERENCES comments(id) ON DELETE SET NULL",
            "edited_at": "TEXT",
            "is_deleted": "INTEGER NOT NULL DEFAULT 0",
        },
    }
    for table, columns in migrations.items():
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column, definition in columns.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                if table == "hidden_bok_state" and column == "alternate_hint_available" and "show_alternate_hint" in existing:
                    conn.execute("UPDATE hidden_bok_state SET alternate_hint_available = show_alternate_hint")
    if "is_deleted" not in comment_columns:
        conn.execute(
            "UPDATE comments SET is_deleted = 1 WHERE user_id IN "
            "(SELECT id FROM users WHERE username = ? COLLATE NOCASE)",
            (COWARD_USERNAME,))
    conn.execute(
        "UPDATE users SET session_nonce = lower(hex(randomblob(32))) WHERE session_nonce = ''")
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS users_session_nonce AFTER INSERT ON users
           WHEN NEW.session_nonce = ''
           BEGIN
             UPDATE users SET session_nonce = lower(hex(randomblob(32))) WHERE id = NEW.id;
           END""")
    if "bokword_victories" not in user_columns:
        conn.execute(
            "ALTER TABLE users ADD COLUMN bokword_victories "
            "INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "UPDATE users SET bokword_victories = ("
            "SELECT COUNT(*) FROM crossword_completions c "
            "WHERE c.user_id = users.id)")
    conn.execute("CREATE INDEX IF NOT EXISTS comments_parent ON comments(parent_id)")
    if not conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (COWARD_USERNAME,)).fetchone():
        conn.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                     (COWARD_USERNAME, generate_password_hash(COWARD_PASSWORD)))
    has_pw = conn.execute(
        "SELECT 1 FROM settings WHERE key = 'signup_password_hash'").fetchone()
    if not has_pw:
        password = os.environ.get("SIGNUP_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(9)
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)",
                     ("signup_password_hash", generate_password_hash(password)))
        if generated:
            print("\n  Signup password (share it with people you invite):\n"
                  f"    {password}\n"
                  "  You can change it later on the Admin page.\n")
    conn.commit()
    conn.close()


migrate_db()


_schema_checked = {}


def ensure_schema(conn):
    """Create any missing tables/columns once per database file version."""
    try:
        stamp = os.stat(DB_PATH).st_ino, os.stat(DB_PATH).st_size > 0
    except OSError:
        return
    if _schema_checked.get("stamp") == stamp:
        return
    migrate_db()
    _schema_checked["stamp"] = stamp


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        ensure_schema(g.db)
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def get_setting(key):
    row = db().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(key, value):
    db().execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    db().commit()


def notify_users(user_ids, message, link):
    excluded = coward_id()
    db().executemany(
        "INSERT INTO notifications (user_id, message, link) VALUES (?, ?, ?)",
        ((user_id, message, link) for user_id in set(user_ids)
         if user_id != excluded))


def notify_everyone(message, link):
    notify_users((row["id"] for row in db().execute("SELECT id FROM users")), message, link)


# ----------------------------------------------------------------------
# Post queries
# ----------------------------------------------------------------------

POST_COLS = """
    p.id, p.title, p.body, p.created_at, p.updated_at, p.user_id, u.username,
    EXISTS(
      SELECT 1 FROM crossword_completions c
      JOIN crossword_state s ON s.id = 1
      WHERE c.user_id = u.id AND c.puzzle_version = s.version
    ) AS crossword_star,
    u.avatar AS author_avatar, u.avatar_position_x AS author_avatar_x,
    u.avatar_position_y AS author_avatar_y, p.image, p.video_url, p.text_color, p.title_color,
    p.background_color, p.accent_color, p.surface_color, p.button_text_color,
    (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
    (SELECT COUNT(*) FROM comments cm WHERE cm.post_id = p.id) AS comment_count,
    EXISTS(SELECT 1 FROM likes l WHERE l.post_id = p.id AND l.user_id = ?) AS liked
"""
POST_FROM = "FROM posts p JOIN users u ON u.id = p.user_id"
SORTS = {
    "new": "p.created_at DESC, p.id DESC",
    "liked": "like_count DESC, p.created_at DESC, p.id DESC",
}


def viewer_id():
    return g.user["id"] if g.user else -1


def get_crossword():
    row = db().execute(
        "SELECT solution, clues, alternate_clues, post_id, version, updated_at FROM crossword_state WHERE id = 1"
    ).fetchone()
    if row is None or row["solution"] == "#" * 225:
        return None
    return {
        "solution": row["solution"],
        "clues": json.loads(row["clues"]),
        "alternate_clues": json.loads(row["alternate_clues"]),
        "post_id": row["post_id"],
        "version": row["version"],
        "updated_at": row["updated_at"],
    }


def crossword_entries(solution):
    across_entries = []
    down_entries = []

    for row in range(15):
        for col in range(15):
            index = row * 15 + col
            if solution[index] == "#":
                continue
            across_start = col == 0 or solution[index - 1] == "#"
            if across_start:
                across_length = 0
                while (col + across_length < 15
                       and solution[index + across_length] != "#"):
                    across_length += 1
                if across_length >= 2:
                    across_entries.append({
                        "key": f"A-{row}-{col}", "direction": "across",
                        "number": len(across_entries) + 1, "row": row, "col": col,
                        "length": across_length,
                    })

    for col in range(15):
        for row in range(15):
            index = row * 15 + col
            if solution[index] == "#" or (row > 0 and solution[index - 15] != "#"):
                continue
            down_length = 0
            while (row + down_length < 15
                   and solution[index + down_length * 15] != "#"):
                down_length += 1
            if down_length >= 2:
                down_entries.append({
                    "key": f"D-{row}-{col}", "direction": "down",
                    "number": len(down_entries) + 1, "row": row, "col": col,
                    "length": down_length,
                })

    return across_entries + down_entries


CONN_TAG_RE = re.compile(r"~!conn([AD])(\d+)")
CONN_PLACEHOLDER = Markup(
    '<span class="conn-paren">(</span>🐍<span class="conn-paren">)</span>')


def render_hint(hint):
    """Escape a hint and swap each ~!conn tag for the snake placeholder."""
    parts = CONN_TAG_RE.split(hint)
    # split() with two capture groups yields text, letter, number, text, ...
    return Markup("").join(
        escape(part) if i % 3 == 0 else CONN_PLACEHOLDER if i % 3 == 1 else ""
        for i, part in enumerate(parts))


def crossword_connections(entries, clues):
    """Map owner entry key -> connected entry key, from ~!conn tags in hints.

    Returns (connections, error message or None).
    """
    by_code = {
        ("A" if e["direction"] == "across" else "D", e["number"]): e
        for e in entries
    }
    connections = {}
    for entry in entries:
        tags = CONN_TAG_RE.findall(clues.get(entry["key"], ""))
        if not tags:
            continue
        if len(tags) > 1:
            return None, "A hint can contain only one ~!conn tag."
        letter, number = tags[0]
        target = by_code.get((letter, int(number)))
        if target is None:
            return None, f"Connection ~!conn{letter}{number} does not match an answer."
        connections[entry["key"]] = target["key"]
    targets = list(connections.values())
    if len(set(targets)) != len(targets):
        return None, "Each answer can only be the target of one connection."
    for start in connections:
        visited = set()
        current = start
        while current in connections:
            if current in visited:
                return None, "Snake-word connections cannot form a cycle."
            visited.add(current)
            current = connections[current]
    return connections, None


SCATTER_KEY_RE = re.compile(r"S-([1-9]\d*)\Z")
SCATTER_TAG_RE = re.compile(r"~!scat((?:\(\d+,\d+\))+)\s*\Z")
SCATTER_CELL_RE = re.compile(r"\((\d+),(\d+)\)")


def parse_scatter_hint(hint, solution):
    match = SCATTER_TAG_RE.search(hint)
    if not match or "~!scat" in hint[:match.start()] or not hint[:match.start()].strip():
        return None, "Each scatter clue needs a hint followed by ~!scat(1,1)(1,2)."
    cells = []
    for row, col in SCATTER_CELL_RE.findall(match.group(1)):
        row, col = int(row), int(col)
        if not (1 <= row <= 15 and 1 <= col <= 15):
            return None, "Scatter cells must use rows and columns from 1 to 15."
        index = (row - 1) * 15 + col - 1
        if solution[index] == "#":
            return None, "Scatter words cannot use blocked cells."
        if index in cells:
            return None, "A scatter word cannot use the same cell twice."
        cells.append(index)
    if len(cells) < 2:
        return None, "A scatter word needs at least two cells."
    return (hint[:match.start()].strip(), cells), None


def normalize_crossword_text(text):
    uppercase = unicodedata.normalize("NFC", text).upper()
    return uppercase.replace("Ι\u0308\u0301", "Ϊ").replace("Υ\u0308\u0301", "Ϋ")


# Capital letters that look identical in Latin and Greek. Answers are compared
# with these folded together, so typing the Latin P where the grid has Greek Ρ
# (or the reverse) counts as correct. Accented Greek vowels are NOT folded.
_LATIN_LOOKALIKES = "ABEHIKMNOPTXYZ"
_GREEK_LOOKALIKES = "ΑΒΕΗΙΚΜΝΟΡΤΧΥΖ"
_LOOKALIKE_TO_GREEK = str.maketrans(_LATIN_LOOKALIKES, _GREEK_LOOKALIKES)


def crossword_match_key(text):
    """Form of a normalized crossword string used only to compare answers."""
    return text.translate(_LOOKALIKE_TO_GREEK)


def completed_crossword_answer(guess, solution):
    if guess and len(guess) == 225 and crossword_match_key(guess) == crossword_match_key(solution):
        return guess
    return solution


def validate_crossword(solution_text, clues_text):
    rows = [
        normalize_crossword_text(row)
        for row in solution_text.replace("\r", "").splitlines()
    ]
    if len(rows) != 15 or any(len(row) != 15 for row in rows):
        return None, None, "The crossword grid must have exactly 15 rows of 15 cells."
    solution = "".join(rows)
    if any(
        char != "#" and not (
            "A" <= char <= "Z"
            or "\u0391" <= char <= "\u03a9" and char.isalpha()
            or char in "\u0386\u0388\u0389\u038a\u038c\u038e\u038f\u03aa\u03ab"
        )
        for char in solution
    ):
        return None, None, "Fill every open square with a Latin or Greek letter; use # for blocked squares."
    entries = crossword_entries(solution)
    try:
        clues = json.loads(clues_text)
    except (TypeError, json.JSONDecodeError):
        return None, None, "The clue data is invalid. Reload the admin page and try again."
    if not isinstance(clues, dict):
        return None, None, "The clue data is invalid."
    expected_keys = {entry["key"] for entry in entries}
    scatter_keys = {key for key in clues if isinstance(key, str) and SCATTER_KEY_RE.fullmatch(key)}
    if set(clues) != expected_keys | scatter_keys or any(
            not isinstance(hint, str) for hint in clues.values()):
        return None, None, "The grid changed; check the generated clues and try saving again."
    stripped = {key: hint.strip() for key, hint in clues.items()}
    connections, conn_error = crossword_connections(entries, stripped)
    if conn_error:
        return None, None, conn_error
    connected_targets = set(connections.values())
    normalized_clues = {}
    covered = set()
    for entry in entries:
        start = entry["row"] * 15 + entry["col"]
        step = 1 if entry["direction"] == "across" else 15
        covered.update(start + step * i for i in range(entry["length"]))
    for key in expected_keys:
        hint = stripped[key]
        if key in connected_targets and not hint:
            normalized_clues[key] = ""
            continue
        if not hint or len(hint) > 200:
            return None, None, "Provide a hint of at most 200 characters for every answer."
        normalized_clues[key] = hint
    for key in scatter_keys:
        hint = stripped[key]
        if len(hint) > 2000:
            return None, None, "Scatter clues and cell lists are too long."
        parsed, error = parse_scatter_hint(hint, solution)
        if error:
            return None, None, error
        if len(parsed[0]) > 200:
            return None, None, "Scatter hints must be at most 200 characters."
        if "~!conn" in parsed[0]:
            return None, None, "Scatter hints cannot contain snake connections."
        covered.update(parsed[1])
        normalized_clues[key] = hint
    active = {index for index, char in enumerate(solution) if char != "#"}
    if not active:
        return None, None, "Add letters to the grid before saving."
    if covered != active:
        return None, None, "Every open square must belong to an across, down, or scatter answer."
    return solution, normalized_clues, None


def validate_alternate_clues(raw, clues):
    try:
        alternate = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return None, "The alternate clue data is invalid."
    if (not isinstance(alternate, dict) or set(alternate) - set(clues)
            or any(not isinstance(value, str) or len(value.strip()) > 200
                   or CONN_TAG_RE.search(value) or "~!scat" in value for value in alternate.values())):
        return None, "Alternate clues must be at most 200 characters and cannot contain connection tags."
    return {key: value.strip() for key, value in alternate.items() if value.strip()}, None


# ----------------------------------------------------------------------
# Wild Card Boknections (monthly game)
# ----------------------------------------------------------------------

BOKNECTIONS_ATTEMPTS = 10
BOKNECTIONS_GROUPS = 4


def boknections_enabled():
    return get_setting("boknections_enabled") == "1"


def get_bokopsaraki():
    return db().execute(
        "SELECT answer, hint, alternate_hint, alternate_hint_available, version, archive_id "
        "FROM hidden_bok_state WHERE id = 1"
    ).fetchone()


def hidden_bok_key(value):
    return unicodedata.normalize("NFC", " ".join(value.split())).casefold()


def hidden_bok_shape(answer):
    return [len(regex.findall(r"\X", word)) for word in answer.split()]


def hidden_bok_cells(answer, shape):
    words = answer.split()
    result = []
    for index, length in enumerate(shape):
        chars = regex.findall(r"\X", words[index]) if index < len(words) else []
        result.append((chars[:length] + [""] * length)[:length])
    return result


def correct_hidden_bok_cells(cells, answer):
    solution = hidden_bok_cells(answer, hidden_bok_shape(answer))
    return [[cell if hidden_bok_key(cell) == hidden_bok_key(correct) else ""
             for cell, correct in zip(word, answer_word)]
            for word, answer_word in zip(cells, solution)]


def validate_hidden_bok_cells(cells, shape):
    if not isinstance(cells, list) or len(cells) != len(shape):
        abort(400)
    if not all(isinstance(word, list) and len(word) == length
               for word, length in zip(cells, shape)):
        abort(400)
    if not all(isinstance(cell, str) and (not cell or (
            len(cell) <= 500 and not any(char.isspace() for char in cell)
            and regex.fullmatch(r"\X", cell))) for word in cells for cell in word):
        abort(400)
    guess = " ".join("".join(word) for word in cells)
    if len(guess) > 500:
        abort(400)
    return guess


def submitted_hidden_bok_cells(shape):
    raw = request.form.get("cells")
    if raw is None:
        return None, request.form.get("answer", "")
    try:
        cells = json.loads(raw)
    except ValueError:
        abort(400)
    return cells, validate_hidden_bok_cells(cells, shape)


def fish_usernames():
    if "fish_users" not in g:
        rows = db().execute(
            "SELECT u.username FROM hidden_bok_progress p "
            "JOIN hidden_bok_state s ON s.id = 1 AND s.version = p.puzzle_version "
            "JOIN users u ON u.id = p.user_id WHERE p.solved = 1").fetchall()
        g.fish_users = {row["username"] for row in rows}
    return g.fish_users


def get_boknections():
    row = db().execute(
        "SELECT puzzle, post_id, version FROM boknections_state WHERE id = 1").fetchone()
    if row is None:
        return None
    data = json.loads(row["puzzle"])
    return {"categories": data["categories"], "wild": data["wild"], "post_id": row["post_id"],
            "version": row["version"]}


def validate_boknections_form(form):
    """Return (puzzle dict, None) or (None, error message)."""
    def clean(name, limit):
        value = " ".join(form.get(name, "").split())
        if not value or len(value) > limit:
            return None
        return unicodedata.normalize("NFC", value)

    categories = []
    for i in range(1, BOKNECTIONS_GROUPS + 1):
        title = clean(f"cat{i}_title", 60)
        if title is None:
            return None, f"Category {i} needs a title of at most 60 characters."
        words = []
        for j in range(1, 4):
            word = clean(f"cat{i}_word{j}", 40)
            if word is None:
                return None, f"Category {i}, word {j} must be 1 to 40 characters."
            words.append(word)
        categories.append({"title": title, "words": words})
    wild = clean("wild", 40)
    if wild is None:
        return None, "The wild card must be 1 to 40 characters."
    everything = [w for c in categories for w in c["words"]] + [wild]
    if len({w.casefold() for w in everything}) != len(everything):
        return None, "All 13 words must be different from each other."
    puzzle = {"categories": categories, "wild": wild}
    return puzzle, None


def get_boknections_progress(user_id, version):
    row = db().execute(
        "SELECT attempts_used, locked, wild_found, solved, placement FROM boknections_progress "
        "WHERE user_id = ? AND puzzle_version = ?", (user_id, version)).fetchone()
    if row is None:
        return {"attempts_used": 0, "locked": [], "wild_found": False,
                "solved": False, "placement": None}
    return {"attempts_used": row["attempts_used"],
            "locked": json.loads(row["locked"]),
            "wild_found": bool(row["wild_found"]), "solved": bool(row["solved"]),
            "placement": json.loads(row["placement"]) if row["placement"] else None}


def validate_boknections_placement(value, puzzle):
    if not isinstance(value, dict):
        abort(400)
    groups, wild = value.get("groups"), value.get("wild")
    if (not isinstance(groups, list) or len(groups) > BOKNECTIONS_GROUPS
            or not all(isinstance(group, list) and len(group) == 3
                       and all(word is None or isinstance(word, str) for word in group)
                       for group in groups)
            or not (wild is None or isinstance(wild, str))):
        abort(400)
    available = {word for category in puzzle["categories"] for word in category["words"]}
    available.add(puzzle["wild"])
    placed = [word for group in groups for word in group if word is not None]
    if wild is not None:
        placed.append(wild)
    if len(placed) != len(set(placed)) or not set(placed) <= available:
        abort(400)
    return {"groups": groups, "wild": wild}


def remaining_boknections_placement(placement, categories, newly, wild_found):
    if placement is None:
        return None
    found = [set(categories[i]["words"]) for i in newly]
    return {
        "groups": [group for group in placement["groups"]
                   if not (all(isinstance(word, str) for word in group) and set(group) in found)],
        "wild": None if wild_found else placement.get("wild"),
    }


def boknections_board(puzzle, progress):
    """Everything the games page needs, without leaking unsolved answers."""
    categories = puzzle["categories"]
    over = (progress["attempts_used"] >= BOKNECTIONS_ATTEMPTS
            and not progress["solved"])
    shown = []
    for index, category in enumerate(categories):
        found = index in progress["locked"]
        if found or over:
            shown.append({"title": category["title"], "words": category["words"],
                          "missed": not found})
    wild_shown = progress["wild_found"] or over
    finished = progress["solved"] or over
    placed = {w for c in shown for w in c["words"]}
    if wild_shown:
        placed.add(puzzle["wild"])
    words = [w for c in categories for w in c["words"]] + [puzzle["wild"]]
    random.Random(puzzle["version"]).shuffle(words)
    return {
        "prepared": True,
        "version": puzzle["version"],
        "post_id": puzzle.get("post_id"),
        "locked": shown,
        "wild": puzzle["wild"] if wild_shown else None,
        "wild_missed": over and not progress["wild_found"],
        "open_groups": 0 if finished else BOKNECTIONS_GROUPS - len(shown),
        "wild_open": not wild_shown,
        "pool": [] if finished else [w for w in words if w not in placed],
        "attempts_used": progress["attempts_used"],
        "attempts_left": max(0, BOKNECTIONS_ATTEMPTS - progress["attempts_used"]),
        "attempts_max": BOKNECTIONS_ATTEMPTS,
        "solved": progress["solved"],
        "over": over,
        "placement": progress.get("placement"),
    }


def guest_usernames():
    """Usernames of the current guest game authors; one query per request."""
    if "guest_users" not in g:
        rows = db().execute(
            "SELECT u.username FROM settings s JOIN users u "
            "ON CAST(u.id AS TEXT) = s.value "
            "WHERE s.key IN ('guest_author_bokword', 'guest_author_boknections')"
        ).fetchall()
        g.guest_users = {row["username"] for row in rows}
    return g.guest_users


def guest_game(username):
    rows = db().execute(
        "SELECT s.key FROM settings s JOIN users u "
        "ON CAST(u.id AS TEXT) = s.value "
        "WHERE u.username = ? AND s.key IN "
        "('guest_author_bokword', 'guest_author_boknections')", (username,)
    ).fetchall()
    if any(row["key"] == "guest_author_boknections" for row in rows):
        return "boknections"
    if any(row["key"] == "guest_author_bokword" for row in rows):
        return "bokword"
    return None


def flower_usernames():
    """Usernames that solved the current Boknections; one query per request."""
    if "flower_users" not in g:
        g.flower_users = set()
        if boknections_enabled():
            rows = db().execute(
                "SELECT u.username FROM boknections_progress p "
                "JOIN boknections_state s ON s.id = 1 AND s.version = p.puzzle_version "
                "JOIN users u ON u.id = p.user_id WHERE p.solved = 1").fetchall()
            g.flower_users = {row["username"] for row in rows}
    return g.flower_users


def get_post(post_id):
    return db().execute(
        f"SELECT {POST_COLS} {POST_FROM} WHERE p.id = ?",
        (viewer_id(), post_id)).fetchone()


def fetch_posts(where="1 = 1", params=(), sort="new", page=1):
    total = db().execute(
        f"SELECT COUNT(*) {POST_FROM} WHERE {where}", params).fetchone()[0]
    pages = max(1, -(-total // PER_PAGE))
    page = min(max(page, 1), pages)
    rows = db().execute(
        f"SELECT {POST_COLS} {POST_FROM} WHERE {where} "
        f"ORDER BY {SORTS[sort]} LIMIT ? OFFSET ?",
        (viewer_id(), *params, PER_PAGE, (page - 1) * PER_PAGE)).fetchall()
    return rows, total, page, pages


def like_pattern(text):
    """Escape LIKE wildcards so searches match literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def normalize_color(value):
    value = value.strip()
    if re.fullmatch(r"[0-9A-Fa-f]{6}", value):
        value = "#" + value
    return value.upper() if HEX_COLOR_RE.fullmatch(value) else None


def video_source(value):
    if not value:
        return None
    if len(value) > 2048 or any(ord(char) < 33 for char in value):
        raise ValueError("Enter a valid HTTPS video URL.")
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        raise ValueError("Enter a valid HTTPS video URL.")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or port not in (None, 443):
        raise ValueError("Enter a valid HTTPS video URL.")
    video_id = None
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        elif parsed.path.startswith(("/embed/", "/shorts/")):
            video_id = parsed.path.split("/")[-1]
    elif host == "youtu.be":
        video_id = parsed.path.lstrip("/")
    if video_id and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return ("embed", f"https://www.youtube-nocookie.com/embed/{video_id}")
    if host in ("vimeo.com", "www.vimeo.com", "player.vimeo.com"):
        match = re.fullmatch(r"/(?:video/)?([0-9]+)", parsed.path)
        if match:
            return ("embed", f"https://player.vimeo.com/video/{match.group(1)}")
    if re.search(r"\.(?:mp4|webm)$", parsed.path, re.IGNORECASE):
        return ("video", value)
    raise ValueError("Use a YouTube, Vimeo, or direct HTTPS MP4/WebM video URL.")


def normalize_avatar_position(value):
    try:
        position = int(value)
    except (TypeError, ValueError):
        return None
    return position if 0 <= position <= 100 else None


def read_uploaded_image(upload):
    if upload is None or not upload.filename:
        return None
    data = upload.stream.read(MAX_IMAGE_BYTES + 1)
    upload.stream.seek(0)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Images must be 5 MB or smaller.")
    extension = None
    for signature, supported_extension in IMAGE_SIGNATURES:
        if data.startswith(signature):
            extension = supported_extension
            break
    if extension is None and len(data) >= 12 and data[:4] == b"RIFF" \
            and data[8:12] == b"WEBP":
        extension = "webp"
    if extension is None:
        raise ValueError("Upload a PNG, JPEG, GIF or WebP image.")
    return data, extension


def store_uploaded_image(image):
    if image is None:
        return None
    data, extension = image
    filename = f"{uuid.uuid4().hex}.{extension}"
    with open(os.path.join(UPLOAD_DIR, filename), "xb") as saved:
        saved.write(data)
    return filename


def remove_uploaded_image(filename):
    if filename:
        path = os.path.join(UPLOAD_DIR, os.path.basename(filename))
        if os.path.isfile(path):
            os.remove(path)


# ----------------------------------------------------------------------
# Request hooks, helpers, template filters
# ----------------------------------------------------------------------

@app.before_request
def load_user_and_check_csrf():
    g.user = None
    user_id = session.get("user_id")
    if user_id:
        g.user = db().execute(
            """SELECT u.id, u.username, u.is_admin, u.password_hash, u.session_nonce,
                      EXISTS(SELECT 1 FROM calendar_access ca WHERE ca.user_id = u.id) AS calendar_access,
                      EXISTS(
                        SELECT 1 FROM crossword_completions c
                        JOIN crossword_state s ON s.id = 1
                        WHERE c.user_id = u.id AND c.puzzle_version = s.version
                      ) AS crossword_star
               FROM users u WHERE u.id = ?""",
            (user_id,)).fetchone()
        if g.user is None or g.user["username"].casefold() == COWARD_USERNAME.casefold() or not hmac.compare_digest(
                session.get("auth_binding", ""), user_auth_binding(g.user)):
            g.user = None
            session.clear()
    g.can_bokword = g.can_boknections = False
    if g.user:
        g.can_bokword = bool(g.user["is_admin"]) or (
            current_guest_author("bokword") == g.user["id"])
        g.can_boknections = bool(g.user["is_admin"]) or (
            current_guest_author("boknections") == g.user["id"])
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not secrets.compare_digest(sent.encode(), session["csrf"].encode()):
            abort(400, "Your session expired. Go back, reload the page and try again.")
    if g.user is None and request.endpoint not in GUEST_ENDPOINTS:
        flash("Log in to continue.", "info")
        return redirect(url_for("login", next=request.full_path.rstrip("?")))


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; "
        "frame-src https://www.youtube-nocookie.com https://player.vimeo.com; media-src 'self' https:; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'self'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


app.jinja_env.globals["csrf_token"] = lambda: session.get("csrf", "")
app.jinja_env.globals["has_guest"] = lambda username: username in guest_usernames()
app.jinja_env.globals["guest_game"] = guest_game
app.jinja_env.globals["has_flower"] = lambda username: username in flower_usernames()
app.jinja_env.globals["has_fish"] = lambda username: username in fish_usernames()


@app.context_processor
def inject_site():
    unread = 0
    if g.user:
        unread = db().execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
            (g.user["id"],)).fetchone()[0]
    context = {"site_name": app.config["SITE_NAME"], "unread_notifications": unread}
    if request.endpoint in ("post", "new_post", "edit_post", "edit_draft", "save_draft", "home", "explore", "profile"):
        context["post_fonts"] = available_post_fonts()
    return context


def parse_ts(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


@app.template_filter("date")
def date_filter(value):
    dt = parse_ts(value)
    return f"{dt.day} {dt:%b %Y}"


@app.template_filter("iso")
def iso_filter(value):
    return parse_ts(value).strftime("%Y-%m-%d")


@app.template_filter("wordcount")
def wordcount_filter(text):
    return len(formatted_inline(text).striptags().split())


@app.template_filter("readtime")
def readtime_filter(text):
    return wordcount_filter(text)


@app.template_filter("excerpt")
def excerpt_filter(text, length=190):
    formatted = formatted_inline(text)
    flat = " ".join(formatted.striptags().split())
    if len(flat) <= length:
        return formatted
    
    # Truncate formatted HTML while preserving tags and respecting word boundaries
    # First, find where to truncate the plain text version
    truncated_text = flat[:length].rsplit(" ", 1)[0].rstrip(".,;:!? ")
    target_length = len(truncated_text)
    
    # Now truncate the HTML to match this length
    char_count = 0
    truncated_html = ""
    in_tag = False
    tag_buffer = ""
    open_tags = []
    
    for char in str(formatted):
        if char == "<":
            in_tag = True
            tag_buffer = "<"
            truncated_html += char
        elif char == ">" and in_tag:
            in_tag = False
            tag_buffer += char
            truncated_html += char
            
            # Track opening and closing tags for proper nesting
            if tag_buffer.startswith("</"):
                # Closing tag
                tag_name = tag_buffer[2:-1].split()[0].lower()
                if open_tags and open_tags[-1] == tag_name:
                    open_tags.pop()
            else:
                # Opening tag (not self-closing)
                tag_name = tag_buffer[1:-1].split()[0].lower()
                if not tag_buffer.endswith("/>"):
                    open_tags.append(tag_name)
            tag_buffer = ""
        elif in_tag:
            tag_buffer += char
            truncated_html += char
        else:
            # Only count characters outside of tags
            if char_count >= target_length:
                break
            truncated_html += char
            char_count += 1
    
    # Close any remaining open tags
    for tag in reversed(open_tags):
        truncated_html += f"</{tag}>"
    
    # Add ellipsis
    truncated_html += "..."
    
    return Markup(truncated_html)


@app.template_filter("home_excerpt")
def home_excerpt_filter(text, length=190):
    class ExcerptParser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.tags = []
            self.runs = []
            self.pending_space = None

        def handle_starttag(self, tag, attrs):
            self.tags.append((tag, self.get_starttag_text()))

        def handle_endtag(self, tag):
            if self.tags and self.tags[-1][0] == tag:
                self.tags.pop()

        def handle_data(self, data):
            for part in re.findall(r"\s+|\S+", data):
                if part.isspace():
                    if self.runs and self.pending_space is None:
                        self.pending_space = tuple(self.tags)
                else:
                    if self.pending_space is not None:
                        self.runs.append((" ", self.pending_space))
                    self.runs.append((part, tuple(self.tags)))
                    self.pending_space = None

    parser = ExcerptParser()
    parser.feed(str(formatted_inline(text)))
    parser.close()
    flat = "".join(part for part, _ in parser.runs)
    truncated = len(flat) > length
    target = flat[:length].rsplit(" ", 1)[0].rstrip(".,;:!? ") if truncated else flat
    remaining = len(target)
    result = Markup("")
    active = ()
    for part, tags in parser.runs:
        if remaining <= 0:
            break
        common = 0
        while common < len(active) and common < len(tags) and active[common] == tags[common]:
            common += 1
        for tag, _ in reversed(active[common:]):
            result += Markup("</{}>").format(tag)
        for _, opening in tags[common:]:
            result += Markup(opening)
        result += escape(part[:remaining])
        remaining -= len(part)
        active = tags
    for tag, _ in reversed(active):
        result += Markup("</{}>").format(tag)
    return result + ("..." if truncated else "")


@app.template_filter("paragraphs")
def paragraphs_filter(text):
    """Turn plain text into safe HTML paragraphs (all HTML is escaped)."""
    parts = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    html = "".join(
        "<p>%s</p>" % escape(part.strip()).replace("\n", Markup("<br>"))
        for part in parts if part.strip())
    return Markup(html)


POST_LOCAL_FONTS = (
    ("wingdings", "Wingdings"),
    ("wingdings2", "Wingdings 2"),
    ("wingdings3", "Wingdings 3"),
    ("webdings", "Webdings"),
    ("impact", "Impact"),
    ("jokerman", "Jokerman"),
    ("comicsans", "Comic Sans MS"),
)
FONT_EXTENSIONS = {".woff2", ".woff", ".ttf", ".otf"}


def available_post_fonts():
    fonts = [{"id": key, "label": name, "local": name, "variants": [], "aliases": []}
             for key, name in POST_LOCAL_FONTS]
    builtins = {font["id"]: font for font in fonts}
    try:
        with os.scandir(FONT_DIR) as entries:
            files = sorted((entry.name for entry in entries
                            if entry.is_file(follow_symlinks=False)
                            and os.path.splitext(entry.name)[1].lower() in FONT_EXTENSIONS),
                           key=str.casefold)
    except FileNotFoundError:
        app.logger.warning("Post font directory is missing: %s", FONT_DIR)
        return fonts
    groups = {}
    special = {
        "comic": ("comicsans", 400, "normal"),
        "comicbd": ("comicsans", 700, "normal"),
        "comici": ("comicsans", 400, "italic"),
        "comicz": ("comicsans", 700, "italic"),
        "wingding": ("wingdings", 400, "normal"),
        "wingdng2": ("wingdings2", 400, "normal"),
        "wingdng3": ("wingdings3", 400, "normal"),
    }
    for filename in files:
        stem = os.path.splitext(filename)[0]
        match = re.match(r"^(.*?)[ _.-]+(regular|bold[ _.-]*italic|bold[ _.-]*oblique|bold|italic|oblique)$",
                         stem, re.IGNORECASE)
        if stem.casefold() in special:
            family, weight, style = special[stem.casefold()]
        else:
            family = match.group(1) if match else stem
            variant = re.sub(r"[^a-z]", "", match.group(2).casefold()) if match else "regular"
            weight = 700 if "bold" in variant else 400
            style = "italic" if "italic" in variant or "oblique" in variant else "normal"
        normalized = re.sub(r"[^a-z0-9]", "", family.casefold())
        if normalized == "comicsansms":
            normalized = "comicsans"
        key = ("builtin", normalized) if normalized in builtins else ("custom", family.casefold())
        groups.setdefault(key, []).append((filename, weight, style, family))
    for (kind, key), variants in groups.items():
        variants.sort(key=lambda item: (item[1] != 400 or item[2] != "normal", item[0].casefold()))
        font = builtins[key] if kind == "builtin" else None
        if font is None:
            filename, _, _, family = variants[0]
            font_id = "custom-" + hashlib.sha256(filename.encode("utf-8")).hexdigest()
            label = filename if variants[0][1:3] == (400, "normal") else family
            font = {"id": font_id, "label": label, "local": None, "variants": [], "aliases": []}
            fonts.append(font)
        used = set()
        for filename, weight, style, _ in variants:
            if (weight, style) not in used:
                font["variants"].append({"url_filename": quote(filename, safe=""),
                                         "weight": weight, "style": style})
                used.add((weight, style))
            alias = "custom-" + hashlib.sha256(filename.encode("utf-8")).hexdigest()
            if alias != font["id"]:
                font["aliases"].append({"id": alias, "url_filename": quote(filename, safe="")})
    return fonts


FORMAT_TAGS = {"b": "strong", "i": "em", "u": "u", "s": "s"}
FORMAT_TOKEN_RE = re.compile(
    r"\[(?:font=(?P<font>[a-z0-9_-]{1,80})|size=(?P<size>[89]|[1-6][0-9]|7[0-2])"
    r"|/(?P<closing>font|size)|(?P<slash>/?)(?P<tag>b|i|u|s))\]", re.IGNORECASE)


def formatted_inline(text):
    stack = [(None, [], "")]
    position = 0
    for token in FORMAT_TOKEN_RE.finditer(text):
        stack[-1][1].append(escape(text[position:token.start()]))
        font_id, size, closing, slash, tag = token.groups()
        name = "font" if font_id else "size" if size else (closing or tag).lower()
        closing = closing or slash
        if not closing:
            stack.append((name, [], token.group()))
        elif len(stack) > 1 and stack[-1][0] == name:
            _, parts, opening = stack.pop()
            if name == "font":
                font_id = FORMAT_TOKEN_RE.fullmatch(opening).group("font").lower()
                start = Markup('<span class="post-font-{0}">').format(font_id)
                end = Markup("</span>")
            elif name == "size":
                size = FORMAT_TOKEN_RE.fullmatch(opening).group("size")
                start = Markup('<span style="font-size: {0}px">').format(size)
                end = Markup("</span>")
            else:
                tag = FORMAT_TAGS[name]
                start = Markup("<{0}>").format(tag)
                end = Markup("</{0}>").format(tag)
            stack[-1][1].append(start + Markup("").join(parts) + end)
        else:
            stack[-1][1].append(escape(token.group()))
        position = token.end()
    stack[-1][1].append(escape(text[position:]))
    while len(stack) > 1:
        _, parts, opening = stack.pop()
        stack[-1][1].append(escape(opening) + Markup("").join(parts))
    return Markup("").join(stack[0][1])


@app.template_filter("formatted_paragraphs")
def formatted_paragraphs(text):
    parts = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    return Markup("").join(
        Markup("<p>") + formatted_inline(part.strip()).replace("\n", Markup("<br>")) + Markup("</p>")
        for part in parts if part.strip())


@app.template_filter("formatted_editor")
def formatted_editor(text):
    parts = re.split(r"(\n[ \t]*\n)", text.replace("\r\n", "\n"))
    return Markup("").join(formatted_inline(part) for part in parts)


GUEST_ENDPOINTS = {None, "static", "home", "login", "logout", "signup",
                   "signup_unlock", "signup_create"}


def safe_next(target):
    """Only allow redirects to paths on this site."""
    if target and target.startswith("/") and not target.startswith("//") \
            and "\\" not in target:
        return target
    return None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Log in to continue.", "info")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user["is_admin"]:
            abort(403, "Only the site admin can do that.")
        return view(*args, **kwargs)
    return wrapped


def calendar_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not (g.user["is_admin"] or g.user["calendar_access"]):
            abort(403, "You do not have access to the calendar.")
        return view(*args, **kwargs)
    return wrapped


def game_author_required(game):
    """Allow admins and the guest author chosen for one game ('bokword' or 'boknections')."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not getattr(g, f"can_{game}"):
                abort(403, "Only the site admin or this game's guest author can do that.")
            return view(*args, **kwargs)
        return wrapped
    return decorator


_attempts = {}


def throttled(bucket, limit, window):
    """Return True when this client has made too many attempts recently."""
    now = time.time()
    key = (bucket, request.remote_addr)
    recent = [t for t in _attempts.get(key, []) if now - t < window]
    if len(recent) >= limit:
        _attempts[key] = recent
        return True
    recent.append(now)
    _attempts[key] = recent
    return False


def user_auth_binding(user):
    return hmac.digest(
        app.config["SECRET_KEY"].encode("utf-8"),
        f'{user["id"]}:{user["session_nonce"]}:{user["password_hash"]}'.encode("utf-8"),
        "sha256").hex()


def log_in(user_id):
    user = db().execute(
        "SELECT id, password_hash, session_nonce FROM users WHERE id = ?", (user_id,)).fetchone()
    session.clear()
    session["user_id"] = user_id
    session["auth_binding"] = user_auth_binding(user)
    session["csrf"] = secrets.token_urlsafe(32)
    session.permanent = True


# ----------------------------------------------------------------------
# Public pages
# ----------------------------------------------------------------------

def crossword_view(crossword):
    """Return (entries ready for display, set of connected grid cells)."""
    entries = crossword_entries(crossword["solution"]) or []
    connections, _ = crossword_connections(entries, crossword["clues"])
    connections = connections or {}
    owner_of = {target: owner for owner, target in connections.items()}
    by_key = {e["key"]: e for e in entries}
    shown = {"across": 0, "down": 0}
    for entry in entries:
        hint = render_hint(crossword["clues"].get(entry["key"], ""))
        entry["hint"] = hint
        entry["hidden"] = entry["key"] in owner_of
        entry["previous"] = owner_of.get(entry["key"])
        entry["next"] = connections.get(entry["key"])
        # Snake-word targets are not hints of their own, so they use no number.
        if not entry["hidden"]:
            shown[entry["direction"]] += 1
            entry["display_number"] = shown[entry["direction"]]
        cells = set()
        current = entry["key"]
        while current:
            part = by_key[current]
            step = 1 if part["direction"] == "across" else 15
            start = part["row"] * 15 + part["col"]
            cells.update(start + step * i for i in range(part["length"]))
            current = connections.get(current)
        entry["lengths"] = str(len(cells))
    connected_cells = set()
    for entry in entries:
        if entry["previous"] or entry["next"]:
            step = 1 if entry["direction"] == "across" else 15
            start = entry["row"] * 15 + entry["col"]
            connected_cells.update(start + step * i for i in range(entry["length"]))
    scatter_keys = sorted(
        (key for key in crossword["clues"] if SCATTER_KEY_RE.fullmatch(key)),
        key=lambda key: int(key[2:]))
    for number, key in enumerate(scatter_keys, 1):
        parsed, error = parse_scatter_hint(crossword["clues"][key], crossword["solution"])
        if error:
            raise ValueError(f"Invalid scatter clue {key}: {error}")
        hint, cells = parsed
        entries.append({
            "key": key, "direction": "scatter", "number": number,
            "display_number": number, "row": cells[0] // 15, "col": cells[0] % 15,
            "length": len(cells), "lengths": str(len(cells)), "cells": cells,
            "hint": render_hint(hint), "hidden": False, "previous": None, "next": None,
        })
    return entries, connected_cells


def current_guest_author(game):
    value = get_setting(f"guest_author_{game}")
    return int(value) if value and value.isdigit() else None


@app.get("/")
def home():
    if g.user is None:
        return render_template("welcome.html")
    top_week = db().execute(
        f"""SELECT * FROM (
                SELECT {POST_COLS},
                  (SELECT COUNT(*) FROM likes w
                    WHERE w.post_id = p.id
                      AND w.created_at >= datetime('now', '-7 days')) AS week_likes
                {POST_FROM})
            WHERE week_likes > 0
            ORDER BY week_likes DESC, like_count DESC, created_at DESC
            LIMIT 4""", (viewer_id(),)).fetchall()

    featured = None
    featured_id = get_setting("featured_post_id")
    if featured_id:
        featured = get_post(int(featured_id))

    latest_admin_post = db().execute(
        f"SELECT {POST_COLS} {POST_FROM} WHERE u.is_admin = 1 "
        "ORDER BY p.created_at DESC, p.id DESC LIMIT 1",
        (viewer_id(),)).fetchone()

    candidates = db().execute(
        f"SELECT {POST_COLS} {POST_FROM} "
        "WHERE p.created_at BETWEEN datetime('now', '-7 days') AND datetime('now') "
        "ORDER BY p.created_at DESC, p.id DESC",
        (viewer_id(),)).fetchall()
    longest_post = max(candidates, key=lambda p: wordcount_filter(p["body"]), default=None)
    return render_template("home.html", top_week=top_week, featured=featured,
                           longest_post=longest_post, latest_admin_post=latest_admin_post)


@app.get("/games")
@login_required
def games():
    crossword = get_crossword()
    crossword_entries_list = []
    crossword_completed = False
    crossword_answers = ""
    crossword_saved = {}
    connected_cells = set()
    if crossword:
        completion = db().execute(
            "SELECT guess FROM crossword_completions "
            "WHERE user_id = ? AND puzzle_version = ?",
            (g.user["id"], crossword["version"])).fetchone()
        guess = completion["guess"] if completion else None
        crossword_completed = completion is not None
        if crossword_completed:
            crossword_answers = completed_crossword_answer(guess, crossword["solution"])
        else:
            progress = db().execute(
                "SELECT answers FROM crossword_progress "
                "WHERE user_id = ? AND puzzle_version = ?",
                (g.user["id"], crossword["version"])).fetchone()
            if progress:
                crossword_saved = json.loads(progress["answers"])
        crossword_entries_list, connected_cells = crossword_view(crossword)

    boknections = None
    if boknections_enabled():
        boknections = {"prepared": False}
        puzzle = get_boknections()
        if puzzle:
            progress = get_boknections_progress(g.user["id"], puzzle["version"])
            boknections = boknections_board(puzzle, progress)

    bokopsaraki = None
    if get_setting("bokopsaraki_enabled") == "1":
        puzzle = get_bokopsaraki()
        if puzzle:
            progress = db().execute(
                "SELECT answer, cells, solved FROM hidden_bok_progress "
                "WHERE user_id = ? AND puzzle_version = ?",
                (g.user["id"], puzzle["version"])).fetchone()
            bokopsaraki = {
                "puzzle": puzzle,
                "shape": hidden_bok_shape(puzzle["answer"]),
                "answer": progress["answer"] if progress else "",
                "solved": bool(progress["solved"]) if progress else False,
                "use_alternate_hint": bool(db().execute(
                    "SELECT hidden_bok_use_alternate_hint FROM users WHERE id = ?",
                    (g.user["id"],)).fetchone()[0]),
            }
            bokopsaraki["cells"] = (
                json.loads(progress["cells"]) if progress and progress["cells"] else
                hidden_bok_cells(bokopsaraki["answer"], bokopsaraki["shape"]))
        else:
            bokopsaraki = {"puzzle": None}

    return render_template("games.html",
                           boknections=boknections, bokopsaraki=bokopsaraki,
                           crossword=crossword,
                           crossword_entries=crossword_entries_list,
                           crossword_connected_cells=connected_cells,
                           crossword_completed=crossword_completed,
                           crossword_answers=crossword_answers,
                           crossword_saved=crossword_saved)


@app.get("/explore")
def explore():
    q = request.args.get("q", "").strip()[:100]
    kind = request.args.get("type", "all")
    sort = request.args.get("sort", "new")
    if kind not in ("all", "posts", "users"):
        kind = "all"
    if sort not in SORTS:
        sort = "new"
    page = request.args.get("page", 1, type=int)
    user_page = request.args.get("user_page", 1, type=int)
    user_per_page = request.args.get("user_per_page", type=int)
    if user_per_page is not None:
        user_per_page = min(max(user_per_page, 1), 100)
    user_limit = user_per_page or PER_PAGE

    users, posts, total, pages, user_total, user_pages = [], [], 0, 1, 0, 1
    if kind in ("all", "users"):
        if q:
            user_where = ("u.username LIKE ? ESCAPE '\\' AND "
                          "(u.username <> ? COLLATE NOCASE OR u.username = ? COLLATE NOCASE)")
            user_params = (like_pattern(q), COWARD_USERNAME, q)
        else:
            user_where = "u.username <> ? COLLATE NOCASE"
            user_params = (COWARD_USERNAME,)
        user_total = db().execute(
            f"SELECT COUNT(*) FROM users u WHERE {user_where}", user_params).fetchone()[0]
        user_pages = max(1, -(-user_total // user_limit))
        user_page = min(max(user_page, 1), user_pages)
        users = db().execute(
            f"""SELECT u.username, u.created_at, u.avatar,
                       u.avatar_position_x, u.avatar_position_y,
                       EXISTS(
                         SELECT 1 FROM crossword_completions c
                         JOIN crossword_state s ON s.id = 1
                         WHERE c.user_id = u.id AND c.puzzle_version = s.version
                       ) AS crossword_star,
                       (SELECT COUNT(*) FROM posts WHERE user_id = u.id) AS post_count
                FROM users u WHERE {user_where}
                ORDER BY u.username COLLATE NOCASE, u.id LIMIT ? OFFSET ?""",
            (*user_params, user_limit, (user_page - 1) * user_limit)).fetchall()
    if q:
        pattern = like_pattern(q)
        if kind in ("all", "posts"):
            posts, total, page, pages = fetch_posts(
                "(p.title LIKE ? ESCAPE '\\' OR p.body LIKE ? ESCAPE '\\' "
                "OR u.username LIKE ? ESCAPE '\\')",
                (pattern, pattern, pattern), sort, page)
    else:
        if kind in ("all", "posts"):
            posts, total, page, pages = fetch_posts(sort=sort, page=page)

    return render_template("explore.html", q=q, kind=kind, sort=sort, users=users,
                           posts=posts, total=total, page=page, pages=pages,
                           user_total=user_total, user_page=user_page, user_pages=user_pages,
                           user_per_page=user_per_page)


@app.get("/scores")
@login_required
def scores():
    game = request.args.get("game", "bokword")
    columns = {
        "bokword": ("Bokword", "bokword_victories"),
        "boknections": ("Boknections", "boknections_victories"),
        "bokopsaraki": ("Hidden Bok", "bokopsaraki_victories"),
    }
    if game not in columns:
        game = "bokword"
    boknections_on = boknections_enabled()
    bokopsaraki_on = get_setting("bokopsaraki_enabled") == "1"
    enabled = {"bokword": True, "boknections": boknections_on, "bokopsaraki": bokopsaraki_on}
    boards = []
    for key, (label, score_column) in columns.items():
        if not enabled[key] and key != game:
            continue
        users = db().execute(
            f"""SELECT id, username, {score_column} AS victories,
                       EXISTS(
                         SELECT 1 FROM crossword_completions c
                         JOIN crossword_state s ON s.id = 1
                         WHERE c.user_id = users.id AND c.puzzle_version = s.version
                       ) AS crossword_star
                FROM users
                WHERE is_admin = 0 AND username <> ? COLLATE NOCASE AND {score_column} > 0
                ORDER BY victories DESC, username COLLATE NOCASE
                LIMIT 100""",
            (COWARD_USERNAME,)).fetchall()
        boards.append({"key": key, "label": label, "users": users})
    return render_template("scores.html", game=game, boards=boards,
                           boknections_enabled=boknections_on, bokopsaraki_enabled=bokopsaraki_on)


@app.get("/post/<int:post_id>")
def post(post_id):
    row = get_post(post_id)
    if row is None:
        abort(404)
    is_featured = get_setting("featured_post_id") == str(post_id)
    rows = db().execute(
        """SELECT c.id, c.body, c.created_at, c.image, c.parent_id, c.edited_at, c.is_deleted,
                  c.user_id, u.username, u.avatar,
                  (SELECT COUNT(*) FROM comment_likes l WHERE l.comment_id = c.id) AS like_count,
                  EXISTS(SELECT 1 FROM comment_likes l WHERE l.comment_id = c.id AND l.user_id = ?) AS liked,
                  u.avatar_position_x, u.avatar_position_y,
                  EXISTS(
                    SELECT 1 FROM crossword_completions x
                    JOIN crossword_state s ON s.id = 1
                    WHERE x.user_id = u.id AND x.puzzle_version = s.version
                  ) AS crossword_star
           FROM comments c JOIN users u ON u.id = c.user_id
           WHERE c.post_id = ? ORDER BY c.created_at, c.id""", (viewer_id(), post_id)).fetchall()
    ids = {r["id"] for r in rows}
    children = {}
    for r in rows:
        key = r["parent_id"] if r["parent_id"] in ids else None
        children.setdefault(key, []).append(r)
    comments = []

    def walk(parent, depth):
        for r in children.get(parent, []):
            comments.append({"row": r, "depth": min(depth, 3)})
            walk(r["id"], depth + 1)

    walk(None, 0)
    return render_template("post.html", post=row, is_featured=is_featured,
                           comments=comments, coward=COWARD_USERNAME,
                           video=video_source(row["video_url"]))


@app.get("/u/<username>")
def profile(username):
    user = db().execute(
        """SELECT u.id, u.username, u.is_admin, u.created_at, u.bio, u.avatar,
                  u.avatar_position_x, u.avatar_position_y, u.profile_bg, u.profile_text,
                  u.bokword_victories, u.boknections_victories, u.bokopsaraki_victories,
                  EXISTS(SELECT 1 FROM calendar_access ca WHERE ca.user_id = u.id) AS calendar_access,
                  (SELECT COUNT(*) FROM follows f WHERE f.followed_id = u.id) AS follower_count,
                  EXISTS(
                    SELECT 1 FROM crossword_completions c
                    JOIN crossword_state s ON s.id = 1
                    WHERE c.user_id = u.id AND c.puzzle_version = s.version
                  ) AS crossword_star
           FROM users u WHERE u.username = ?""",
        (username,)).fetchone()
    if user is None:
        abort(404)
    page = request.args.get("page", 1, type=int)
    posts, total, page, pages = fetch_posts("p.user_id = ?", (user["id"],), "new", page)
    total_likes = db().execute(
        "SELECT COUNT(*) FROM likes l JOIN posts p ON p.id = l.post_id "
        "WHERE p.user_id = ?", (user["id"],)).fetchone()[0]
    following = bool(db().execute(
        "SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?",
        (viewer_id(), user["id"])).fetchone())
    return render_template("profile.html", profile_user=user, posts=posts,
                           total=total, total_likes=total_likes, page=page, pages=pages,
                           coward=COWARD_USERNAME, following=following)


@app.post("/u/<username>/calendar-access")
@admin_required
def toggle_calendar_access(username):
    user = db().execute("SELECT id, username, is_admin FROM users WHERE username = ?", (username,)).fetchone()
    if user is None:
        abort(404)
    if user["is_admin"] or user["username"].casefold() == COWARD_USERNAME.casefold():
        abort(400, "Calendar access cannot be changed for this account.")
    if db().execute("SELECT 1 FROM calendar_access WHERE user_id = ?", (user["id"],)).fetchone():
        db().execute("DELETE FROM calendar_access WHERE user_id = ?", (user["id"],))
        flash("Calendar access removed.", "ok")
    else:
        db().execute("INSERT INTO calendar_access (user_id) VALUES (?)", (user["id"],))
        flash("Calendar access granted.", "ok")
    db().commit()
    return redirect(url_for("profile", username=user["username"]))


@app.get("/calendar")
@calendar_required
def calendar_page():
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    month = request.args.get("month")
    if month is None:
        month = now.strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        abort(400, "Choose a valid calendar month.")
    try:
        current = datetime.strptime(month + "-01", "%Y-%m-%d")
    except ValueError:
        abort(400, "Choose a valid calendar month.")
    year, number = current.year, current.month
    previous = f"{year - 1:04d}-12" if number == 1 and year > 1 else (
        f"{year:04d}-{number - 1:02d}" if number > 1 else None)
    following = f"{year + 1:04d}-01" if number == 12 and year < 9999 else (
        f"{year:04d}-{number + 1:02d}" if number < 12 else None)
    entries = db().execute(
        "SELECT id, day, title FROM calendar_entries "
        "WHERE (day >= ? AND day <= ?) OR day = ? ORDER BY day, id",
        (month + "-01", month + "-31", today)).fetchall()
    by_day = {}
    for entry in entries:
        by_day.setdefault(entry["day"], []).append(entry)
    weeks = [[{"date": f"{month}-{day:02d}", "number": day,
               "entries": by_day.get(f"{month}-{day:02d}", [])} if day else None for day in week]
             for week in calendar.monthcalendar(year, number)]
    return render_template("calendar.html", month=current, weeks=weeks, previous=previous, following=following,
                           today=today, today_entries=by_day.get(today, []))


def calendar_day_or_404(day):
    if not valid_date(day):
        abort(404)
    return day


@app.get("/calendar/day/<day>")
@calendar_required
def calendar_day(day):
    calendar_day_or_404(day)
    entries = db().execute(
        "SELECT e.*, u.username FROM calendar_entries e JOIN users u ON u.id = e.user_id "
        "WHERE e.day = ? ORDER BY e.id", (day,)).fetchall()
    return render_template("calendar_day.html", day=day, entries=entries)


def calendar_entry_or_404(entry_id):
    entry = db().execute("SELECT * FROM calendar_entries WHERE id = ?", (entry_id,)).fetchone()
    if entry is None:
        abort(404)
    if not (g.user["is_admin"] or entry["user_id"] == g.user["id"]):
        abort(403, "You can only manage your own calendar entries.")
    return entry


@app.route("/calendar/day/<day>/new", methods=["GET", "POST"])
@app.route("/calendar/entry/<int:entry_id>/edit", methods=["GET", "POST"])
@calendar_required
def calendar_edit(day=None, entry_id=None):
    entry = calendar_entry_or_404(entry_id) if entry_id is not None else None
    day = entry["day"] if entry else calendar_day_or_404(day)
    title = request.form.get("title", "") if request.method == "POST" else (entry["title"] if entry else "")
    body = request.form.get("body", "") if request.method == "POST" else (entry["body"] if entry else "")
    errors = []
    if request.method == "POST":
        title, body = title.strip(), body.strip()
        if not title or len(title) > 120:
            errors.append("Enter a title of up to 120 characters.")
        if not body or len(body) > 20000:
            errors.append("Enter a body of up to 20,000 characters.")
        if not errors:
            if entry:
                db().execute("UPDATE calendar_entries SET title = ?, body = ?, updated_at = datetime('now') "
                             "WHERE id = ?", (title, body, entry_id))
            else:
                db().execute("INSERT INTO calendar_entries (user_id, day, title, body) VALUES (?, ?, ?, ?)",
                             (g.user["id"], day, title, body))
            db().commit()
            flash("Calendar entry saved.", "ok")
            return redirect(url_for("calendar_day", day=day))
    return render_template("calendar_edit.html", day=day, entry=entry, title=title, body=body,
                           errors=errors, post_fonts=available_post_fonts())


@app.post("/calendar/entry/<int:entry_id>/delete")
@calendar_required
def calendar_delete(entry_id):
    entry = calendar_entry_or_404(entry_id)
    db().execute("DELETE FROM calendar_entries WHERE id = ?", (entry_id,))
    db().commit()
    flash("Calendar entry deleted.", "ok")
    return redirect(url_for("calendar_day", day=entry["day"]))


@app.post("/u/<username>/follow")
@login_required
def toggle_follow(username):
    user = db().execute("SELECT id, username FROM users WHERE username = ?", (username,)).fetchone()
    if user is None:
        abort(404)
    if user["id"] == g.user["id"] or user["username"].casefold() == COWARD_USERNAME.casefold():
        abort(400, "You cannot follow this account.")
    existing = db().execute(
        "SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?",
        (g.user["id"], user["id"])).fetchone()
    if existing:
        db().execute("DELETE FROM follows WHERE follower_id = ? AND followed_id = ?",
                     (g.user["id"], user["id"]))
    else:
        db().execute("INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)",
                     (g.user["id"], user["id"]))
        notify_users([user["id"]], f"{g.user['username']} started following you.",
                     url_for("profile", username=g.user["username"]))
    db().commit()
    return redirect(url_for("profile", username=user["username"]))


@app.get("/notifications")
@login_required
def notifications():
    rows = db().execute(
        "SELECT id, message, link, created_at, is_read FROM notifications "
        "WHERE user_id = ? ORDER BY id DESC", (g.user["id"],)).fetchall()
    if rows:
        db().execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND id <= ?",
                     (g.user["id"], rows[0]["id"]))
        db().commit()
    return render_template("notifications.html", notifications=rows, unread_notifications=0)


@app.get("/notifications/unread")
@login_required
def unread_notifications():
    count = db().execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
        (g.user["id"],)).fetchone()[0]
    response = jsonify(unread=count)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/uploads/<path:filename>")
def uploaded_file(filename):
    if os.path.basename(filename) != filename:
        abort(404)
    if db().execute("SELECT 1 FROM post_drafts WHERE image = ?", (filename,)).fetchone():
        abort(404)
    return send_from_directory(UPLOAD_DIR, filename)


# ----------------------------------------------------------------------
# Writing and liking posts
# ----------------------------------------------------------------------

def get_draft(draft_id):
    row = db().execute(
        "SELECT * FROM post_drafts WHERE id = ? AND user_id = ?",
        (draft_id, g.user["id"])).fetchone()
    if row is None:
        abort(404)
    return row


@app.get("/drafts")
@login_required
def drafts():
    rows = db().execute(
        "SELECT id, title, updated_at, saved FROM post_drafts WHERE user_id = ? "
        "ORDER BY updated_at DESC, id DESC", (g.user["id"],)).fetchall()
    response = app.make_response(render_template("drafts.html", drafts=rows))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/draft/<int:draft_id>/image")
@login_required
def draft_image(draft_id):
    draft = get_draft(draft_id)
    if not draft["image"]:
        abort(404)
    response = send_from_directory(UPLOAD_DIR, draft["image"])
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.route("/draft/<int:draft_id>", methods=["GET"])
@login_required
def edit_draft(draft_id):
    draft = get_draft(draft_id)
    response = app.make_response(render_template(
        "post_form.html", mode="new", draft=draft, post=draft,
        **{name: draft[name] for name in (
            "title", "body", "text_color", "title_color", "background_color",
            "accent_color", "surface_color", "button_text_color")}))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/draft/<int:draft_id>/save")
@login_required
def save_draft(draft_id):
    draft = get_draft(draft_id)
    fields = ("title", "body", "video_url", "text_color", "title_color",
              "background_color", "accent_color", "surface_color", "button_text_color")
    values = {name: request.form.get(name, "") for name in fields}
    if any(len(values[name]) > limit for name, limit in (
            ("title", 120), ("body", 20000), ("video_url", 2048),
            *[(name, 7) for name in fields[3:]])):
        error = "A draft field exceeds its maximum length."
    elif wordcount_filter(values["body"]) < 20:
        error = "A draft needs at least 20 words in the post body."
    else:
        try:
            image_data = read_uploaded_image(request.files.get("image"))
            error = None
        except ValueError as exc:
            error = str(exc)
    if error:
        if request.accept_mimetypes.best == "application/json":
            return jsonify(error=error), 400
        flash(error, "error")
        return render_template(
            "post_form.html", mode="new", draft=draft, post=draft,
            **{name: values[name] for name in fields if name != "video_url"}), 400
    old_image = draft["image"]
    image = store_uploaded_image(image_data) if image_data else old_image
    if not image_data and request.form.get("remove_image") == "1":
        image = None
    db().execute(
        "UPDATE post_drafts SET title = ?, body = ?, video_url = ?, text_color = ?, "
        "title_color = ?, background_color = ?, accent_color = ?, surface_color = ?, "
        "button_text_color = ?, image = ?, saved = 1, updated_at = datetime('now') "
        "WHERE id = ? AND user_id = ?",
        (*[values[name] for name in fields], image, draft_id, g.user["id"]))
    db().commit()
    if old_image != image:
        remove_uploaded_image(old_image)
    if request.accept_mimetypes.best == "application/json":
        return jsonify(saved=True, has_image=bool(image))
    flash("Draft saved.", "ok")
    return redirect(url_for("drafts"))


@app.post("/draft/<int:draft_id>/delete")
@login_required
def delete_draft(draft_id):
    draft = get_draft(draft_id)
    db().execute("DELETE FROM post_drafts WHERE id = ?", (draft_id,))
    db().commit()
    remove_uploaded_image(draft["image"])
    flash("Draft deleted.", "ok")
    return redirect(url_for("drafts"))


def validate_post_form():
    title = request.form.get("title", "").strip()
    body = request.form.get("body", "").strip()
    text_color = normalize_color(request.form.get("text_color", ""))
    title_color = normalize_color(request.form.get("title_color", ""))
    background_color = normalize_color(request.form.get("background_color", ""))
    accent_color = normalize_color(request.form.get("accent_color", ""))
    surface_color = normalize_color(request.form.get("surface_color", ""))
    button_text_color = normalize_color(request.form.get("button_text_color", ""))
    errors = []
    if not title:
        errors.append("Give your post a title.")
    elif len(title) > 120:
        errors.append("The title can be at most 120 characters.")
    if not body:
        errors.append("The post body cannot be empty.")
    elif len(body) > 20000:
        errors.append("The post body can be at most 20,000 characters.")
    if text_color is None:
        errors.append("Enter a valid body text color in #RRGGBB format.")
    if title_color is None:
        errors.append("Enter a valid title color in #RRGGBB format.")
    if background_color is None:
        errors.append("Enter a valid background color in #RRGGBB format.")
    if accent_color is None:
        errors.append("Enter a valid accent color in #RRGGBB format.")
    if surface_color is None:
        errors.append("Enter a valid surface color in #RRGGBB format.")
    if button_text_color is None:
        errors.append("Enter a valid button text color in #RRGGBB format.")
    try:
        video_source(request.form.get("video_url", "").strip())
    except ValueError as exc:
        errors.append(str(exc))
    try:
        image = read_uploaded_image(request.files.get("image"))
    except ValueError as exc:
        errors.append(str(exc))
        image = None
    return (title, body, text_color, title_color, background_color,
            accent_color, surface_color, button_text_color, image, errors)


@app.route("/new", methods=["GET", "POST"])
@login_required
def new_post():
    if request.method == "POST":
        draft_id = request.form.get("draft_id", type=int)
        if "draft_id" in request.form and draft_id is None:
            abort(400, "Invalid draft.")
        draft = get_draft(draft_id) if draft_id is not None else None
        (title, body, text_color, title_color, background_color,
         accent_color, surface_color, button_text_color, image_data, errors) = validate_post_form()
        if not errors:
            image = store_uploaded_image(image_data) if image_data else (
                draft["image"] if draft and request.form.get("remove_image") != "1" else None)
            cur = db().execute(
                "INSERT INTO posts (user_id, title, body, image, text_color, title_color, "
                "background_color, accent_color, surface_color, button_text_color, video_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (g.user["id"], title, body, image, text_color, title_color,
                 background_color, accent_color, surface_color, button_text_color,
                 request.form.get("video_url", "").strip()))
            followers = db().execute(
                "SELECT follower_id FROM follows WHERE followed_id = ?", (g.user["id"],)).fetchall()
            notify_users((row["follower_id"] for row in followers),
                         f"{g.user['username']} published a new post: {title}",
                         url_for("post", post_id=cur.lastrowid))
            if draft:
                db().execute("DELETE FROM post_drafts WHERE id = ?", (draft_id,))
            db().commit()
            if draft and draft["image"] != image:
                remove_uploaded_image(draft["image"])
            flash("Post published.", "ok")
            return redirect(url_for("post", post_id=cur.lastrowid))
        for e in errors:
            flash(e, "error")
        return render_template("post_form.html", mode="new", title=title, body=body,
                               text_color=text_color or "#2E2836",
                               title_color=title_color or "#2E2836",
                               background_color=background_color or "#D9DD92",
                               accent_color=accent_color or "#6A2E35",
                               surface_color=surface_color or "#D3BE7A",
                               button_text_color=button_text_color or "#D9DD92",
                               draft=draft, post=draft)
    cur = db().execute("INSERT INTO post_drafts (user_id, saved) VALUES (?, 0)", (g.user["id"],))
    db().commit()
    draft = get_draft(cur.lastrowid)
    response = app.make_response(render_template(
        "post_form.html", mode="new", title="", body="",
        text_color="#2E2836", title_color="#2E2836",
        background_color="#D9DD92", accent_color="#6A2E35",
        surface_color="#D3BE7A", button_text_color="#D9DD92",
        draft=draft, post=draft))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/post/<int:post_id>/edit", methods=["GET", "POST"])
@login_required
def edit_post(post_id):
    row = get_post(post_id)
    if row is None:
        abort(404)
    if row["user_id"] != g.user["id"]:
        abort(403, "You can only edit your own posts.")
    if request.method == "POST":
        (title, body, text_color, title_color, background_color,
         accent_color, surface_color, button_text_color, image_data, errors) = validate_post_form()
        if not errors:
            old_image = row["image"]
            image = old_image
            if image_data:
                image = store_uploaded_image(image_data)
            elif request.form.get("remove_image") == "1":
                image = None
            db().execute(
                "UPDATE posts SET title = ?, body = ?, image = ?, text_color = ?, "
                "title_color = ?, background_color = ?, accent_color = ?, "
                "surface_color = ?, button_text_color = ?, video_url = ?, updated_at = datetime('now') "
                "WHERE id = ?",
                (title, body, image, text_color, title_color, background_color,
                 accent_color, surface_color, button_text_color,
                 request.form.get("video_url", "").strip(), post_id))
            db().commit()
            if image != old_image:
                remove_uploaded_image(old_image)
            flash("Changes saved.", "ok")
            return redirect(url_for("post", post_id=post_id))
        for e in errors:
            flash(e, "error")
        return render_template("post_form.html", mode="edit", post=row,
                               title=title, body=body,
                               text_color=text_color or "#2E2836",
                               title_color=title_color or "#2E2836",
                               background_color=background_color or "#D9DD92",
                               accent_color=accent_color or "#6A2E35",
                               surface_color=surface_color or "#D3BE7A",
                               button_text_color=button_text_color or "#D9DD92")
    return render_template("post_form.html", mode="edit", post=row,
                           title=row["title"], body=row["body"],
                           text_color=row["text_color"],
                           title_color=row["title_color"],
                           background_color=row["background_color"],
                           accent_color=row["accent_color"],
                           surface_color=row["surface_color"],
                           button_text_color=row["button_text_color"])


@app.post("/post/<int:post_id>/delete")
@login_required
def delete_post(post_id):
    row = get_post(post_id)
    if row is None:
        abort(404)
    if row["user_id"] != g.user["id"] and not g.user["is_admin"]:
        abort(403, "You can only delete your own posts.")
    image = row["image"]
    comment_images = [r[0] for r in db().execute(
        "SELECT image FROM comments WHERE post_id = ? AND image IS NOT NULL",
        (post_id,))]
    db().execute("DELETE FROM posts WHERE id = ?", (post_id,))
    if get_setting("featured_post_id") == str(post_id):
        db().execute("DELETE FROM settings WHERE key = 'featured_post_id'")
    db().commit()
    remove_uploaded_image(image)
    for filename in comment_images:
        remove_uploaded_image(filename)
    flash("Post deleted.", "ok")
    return redirect(url_for("profile", username=row["username"]))


@app.post("/post/<int:post_id>/like")
@login_required
def toggle_like(post_id):
    post_row = get_post(post_id)
    if post_row is None:
        abort(404)
    existing = db().execute(
        "SELECT 1 FROM likes WHERE user_id = ? AND post_id = ?",
        (g.user["id"], post_id)).fetchone()
    if existing:
        db().execute("DELETE FROM likes WHERE user_id = ? AND post_id = ?",
                     (g.user["id"], post_id))
        liked = False
    else:
        db().execute("INSERT INTO likes (user_id, post_id) VALUES (?, ?)",
                     (g.user["id"], post_id))
        notify_users([post_row["user_id"]], f"{g.user['username']} liked your post: {post_row['title']}",
                     url_for("post", post_id=post_id))
        liked = True
    db().commit()

    # Return JSON if requested via AJAX, otherwise redirect
    if request.headers.get("Accept") == "application/json":
        like_count = db().execute(
            "SELECT COUNT(*) FROM likes WHERE post_id = ?",
            (post_id,)).fetchone()[0]
        return jsonify({"liked": liked, "like_count": like_count})

    return redirect(safe_next(request.form.get("next"))
                    or url_for("post", post_id=post_id))


def comment_input(allow_empty_body=False):
    body = request.form.get("body", "").strip()
    error = None
    image_data = None
    try:
        image_data = read_uploaded_image(request.files.get("image"))
    except ValueError as exc:
        error = str(exc)
    if error is None:
        if len(body) > 3000:
            error = "Comments can be at most 3,000 characters."
        elif not body and not image_data and not allow_empty_body:
            error = "Write a comment or attach an image before submitting."
    return body, image_data, error


def get_comment(comment_id):
    row = db().execute(
        "SELECT c.*, u.username FROM comments c JOIN users u ON u.id = c.user_id "
        "WHERE c.id = ?", (comment_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def coward_id():
    return db().execute(
        "SELECT id FROM users WHERE username = ?", (COWARD_USERNAME,)).fetchone()[0]


@app.post("/post/<int:post_id>/comments")
@login_required
def add_comment(post_id):
    post_row = get_post(post_id)
    if post_row is None:
        abort(404)
    parent_id = request.form.get("parent_id", type=int)
    if parent_id is not None:
        parent = db().execute(
            "SELECT post_id, user_id, is_deleted FROM comments WHERE id = ?", (parent_id,)).fetchone()
        if parent is None or parent["post_id"] != post_id:
            abort(400, "That comment can't be replied to.")
    body, image_data, error = comment_input()
    if error:
        flash(error, "error")
    else:
        image = store_uploaded_image(image_data) if image_data else None
        cursor = db().execute(
            "INSERT INTO comments (user_id, post_id, body, image, parent_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (g.user["id"], post_id, body, image, parent_id))
        link = url_for("post", post_id=post_id) + f"#comment-{cursor.lastrowid}"
        notify_users([post_row["user_id"]], f"{g.user['username']} commented on your post: {post_row['title']}", link)
        if parent_id is not None and not parent["is_deleted"]:
            notify_users([parent["user_id"]], f"{g.user['username']} replied to your comment", link)
        db().commit()
        flash("Reply added." if parent_id else "Comment added.", "ok")
        return redirect(url_for("post", post_id=post_id) + f"#comment-{cursor.lastrowid}")
    return redirect(url_for("post", post_id=post_id) + "#comments")


@app.post("/comment/<int:comment_id>/like")
@login_required
def toggle_comment_like(comment_id):
    comment = get_comment(comment_id)
    if comment["is_deleted"]:
        abort(400, "Deleted comments cannot be liked.")
    existing = db().execute(
        "SELECT 1 FROM comment_likes WHERE user_id = ? AND comment_id = ?",
        (g.user["id"], comment_id)).fetchone()
    if existing:
        db().execute("DELETE FROM comment_likes WHERE user_id = ? AND comment_id = ?",
                     (g.user["id"], comment_id))
    else:
        db().execute("INSERT INTO comment_likes (user_id, comment_id) VALUES (?, ?)",
                     (g.user["id"], comment_id))
        notify_users([comment["user_id"]], f"{g.user['username']} liked your comment",
                     url_for("post", post_id=comment["post_id"]) + f"#comment-{comment_id}")
    db().commit()
    return redirect(url_for("post", post_id=comment["post_id"]) + f"#comment-{comment_id}")


@app.post("/comment/<int:comment_id>/edit")
@login_required
def edit_comment(comment_id):
    row = get_comment(comment_id)
    if row["user_id"] != g.user["id"] and not g.user["is_admin"]:
        abort(403, "You can only edit your own comments.")
    if row["is_deleted"]:
        abort(403, "Deleted comments can't be edited.")
    body, image_data, error = comment_input(allow_empty_body=True)
    new_image = None
    if error is None:
        keeps_image = bool(row["image"]) and request.form.get("remove_image") != "1"
        if not body and not image_data and not keeps_image:
            error = "A comment needs text or an image."
    if error:
        flash(error, "error")
        return redirect(url_for("post", post_id=row["post_id"]) + f"#comment-{comment_id}")
    image = row["image"]
    if image_data:
        new_image = store_uploaded_image(image_data)
        image = new_image
    elif request.form.get("remove_image") == "1":
        image = None
    db().execute(
        "UPDATE comments SET body = ?, image = ?, edited_at = datetime('now') "
        "WHERE id = ?", (body, image, comment_id))
    db().commit()
    if row["image"] and row["image"] != image:
        remove_uploaded_image(row["image"])
    flash("Comment updated.", "ok")
    return redirect(url_for("post", post_id=row["post_id"]) + f"#comment-{comment_id}")


@app.post("/comment/<int:comment_id>/delete")
@login_required
def delete_comment(comment_id):
    row = get_comment(comment_id)
    if row["user_id"] != g.user["id"] and not g.user["is_admin"]:
        abort(403, "You can only delete your own comments.")
    has_replies = db().execute(
        "SELECT 1 FROM comments WHERE parent_id = ?", (comment_id,)).fetchone()
    if has_replies:
        db().execute("DELETE FROM comment_likes WHERE comment_id = ?", (comment_id,))
        db().execute(
            "UPDATE comments SET user_id = ?, body = ?, image = NULL, "
            "edited_at = NULL, is_deleted = 1 WHERE id = ?",
            (coward_id(), DELETED_COMMENT_TEXT, comment_id))
    else:
        parent_id = row["parent_id"]
        db().execute("DELETE FROM comments WHERE id = ?", (comment_id,))
        # Drop placeholder ancestors that no longer have any replies.
        while parent_id is not None:
            parent = db().execute(
                "SELECT c.id, c.parent_id, c.image, c.is_deleted FROM comments c "
                "JOIN users u ON u.id = c.user_id WHERE c.id = ?",
                (parent_id,)).fetchone()
            if parent is None or not parent["is_deleted"] or \
                    db().execute("SELECT 1 FROM comments WHERE parent_id = ?",
                                 (parent["id"],)).fetchone():
                break
            db().execute("DELETE FROM comments WHERE id = ?", (parent["id"],))
            parent_id = parent["parent_id"]
    db().commit()
    remove_uploaded_image(row["image"])
    flash("Comment deleted.", "ok")
    return redirect(url_for("post", post_id=row["post_id"]) + "#comments")


# ----------------------------------------------------------------------
# Accounts: log in, log out, protected sign up
# ----------------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("home"))
    next_url = safe_next(request.values.get("next"))
    if request.method == "POST":
        if throttled("login", 10, 300):
            abort(429, "Too many log-in attempts. Wait a few minutes and try again.")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?",
            (username,)).fetchone()
        # Always run a hash check so response time does not reveal valid usernames.
        stored = user["password_hash"] if user else generate_password_hash("x")
        if check_password_hash(stored, password) and user and \
                username.casefold() != COWARD_USERNAME.casefold():
            log_in(user["id"])
            return redirect(next_url or url_for("home"))
        flash("Wrong username or password.", "error")
    return render_template("login.html", next_url=next_url)


@app.post("/logout")
def logout():
    session.clear()
    flash("You are logged out.", "ok")
    return redirect(url_for("home"))


@app.route("/settings", methods=["GET", "POST"])
@login_required
def account_settings():
    settings = db().execute(
        "SELECT username, bio, avatar, avatar_position_x, avatar_position_y, "
        "profile_bg, profile_text "
        "FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        bio = request.form.get("bio", "").strip()
        profile_bg = normalize_color(request.form.get("profile_bg", ""))
        profile_text = normalize_color(request.form.get("profile_text", ""))
        avatar_position_x = normalize_avatar_position(
            request.form.get("avatar_position_x", "50"))
        avatar_position_y = normalize_avatar_position(
            request.form.get("avatar_position_y", "50"))
        errors = []
        if not USERNAME_RE.fullmatch(username):
            errors.append("Usernames are 3 to 24 characters: letters, numbers and underscores.")
        if len(bio) > 500:
            errors.append("Your bio can be at most 500 characters.")
        if profile_bg is None:
            errors.append("Enter a valid profile background color in #RRGGBB format.")
        if profile_text is None:
            errors.append("Enter a valid profile text color in #RRGGBB format.")
        if avatar_position_x is None or avatar_position_y is None:
            errors.append("Choose valid profile picture framing positions.")
        try:
            image_data = read_uploaded_image(request.files.get("avatar"))
        except ValueError as exc:
            errors.append(str(exc))
            image_data = None

        new_avatar = None
        if not errors:
            if image_data:
                new_avatar = store_uploaded_image(image_data)
            avatar = new_avatar or settings["avatar"]
            if request.form.get("remove_avatar") == "1" and not new_avatar:
                avatar = None
            try:
                db().execute(
                    "UPDATE users SET username = ?, bio = ?, avatar = ?, "
                    "avatar_position_x = ?, avatar_position_y = ?, "
                    "profile_bg = ?, profile_text = ? WHERE id = ?",
                    (username, bio, avatar, avatar_position_x, avatar_position_y,
                     profile_bg, profile_text, g.user["id"]))
                db().commit()
            except sqlite3.IntegrityError:
                if new_avatar:
                    remove_uploaded_image(new_avatar)
                errors.append("That username is already taken.")
            else:
                if avatar != settings["avatar"]:
                    remove_uploaded_image(settings["avatar"])
                flash("Account settings saved.", "ok")
                return redirect(url_for("account_settings"))

        for error in errors:
            flash(error, "error")
        return render_template("settings.html", settings={
            "username": username, "bio": bio, "avatar": settings["avatar"],
            "avatar_position_x": avatar_position_x if avatar_position_x is not None
            else settings["avatar_position_x"],
            "avatar_position_y": avatar_position_y if avatar_position_y is not None
            else settings["avatar_position_y"],
            "profile_bg": profile_bg or "#D9DD92",
            "profile_text": profile_text or "#2E2836",
        })
    return render_template("settings.html", settings=settings)


@app.post("/settings/password")
@login_required
def change_password():
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    password_hash = db().execute(
        "SELECT password_hash FROM users WHERE id = ?", (g.user["id"],)).fetchone()[0]
    if not check_password_hash(password_hash, current):
        flash("Your current password is incorrect.", "error")
    elif len(new) < 8 or len(new) > 128:
        flash("Passwords must be between 8 and 128 characters.", "error")
    elif new != confirm:
        flash("The new passwords do not match.", "error")
    else:
        db().execute("UPDATE users SET password_hash = ? WHERE id = ?",
                     (generate_password_hash(new), g.user["id"]))
        db().commit()
        user = db().execute(
            "SELECT id, password_hash, session_nonce FROM users WHERE id = ?",
            (g.user["id"],)).fetchone()
        session["auth_binding"] = user_auth_binding(user)
        flash("Password changed.", "ok")
    return redirect(url_for("account_settings"))


@app.post("/settings/delete")
@login_required
def delete_account():
    current = request.form.get("current_password", "")
    row = db().execute(
        "SELECT password_hash, avatar FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    if not check_password_hash(row["password_hash"], current):
        flash("Your current password is incorrect; your account was not deleted.", "error")
        return redirect(url_for("account_settings"))

    remove_user_account(g.user["id"], row["avatar"])
    session.clear()
    flash("Your account was deleted. Your posts and comments now belong to Coward.", "ok")
    return redirect(url_for("home"))


def remove_user_account(user_id, avatar):
    user = db().execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    placeholder_id = coward_id()
    if user_id == placeholder_id:
        raise ValueError("The Coward account cannot be removed.")
    db().execute(
        "UPDATE posts SET user_id = ?, body = body || ? WHERE user_id = ?",
        (placeholder_id, f"\n\nOriginally by {user['username']}", user_id))
    db().execute(
        "UPDATE comments SET user_id = ?, body = body || ? WHERE user_id = ?",
        (placeholder_id, f"\n\nOriginally by {user['username']}", user_id))
    db().execute(
        "UPDATE calendar_entries SET user_id = ?, body = body || ? WHERE user_id = ?",
        (placeholder_id, f"\n\nOriginally by {user['username']}", user_id))
    db().execute(
        "DELETE FROM settings WHERE key IN ('guest_author_bokword', 'guest_author_boknections') "
        "AND value = ?", (str(user_id),))
    draft_images = [row[0] for row in db().execute(
        "SELECT image FROM post_drafts WHERE user_id = ? AND image IS NOT NULL", (user_id,))]
    db().execute("DELETE FROM users WHERE id = ?", (user_id,))
    db().commit()
    remove_uploaded_image(avatar)
    for image in draft_images:
        remove_uploaded_image(image)


def signup_unlocked():
    return time.time() - session.get("signup_unlocked_at", 0) < UNLOCK_SECONDS


@app.get("/signup")
def signup():
    if g.user:
        return redirect(url_for("home"))
    return render_template("signup.html", unlocked=signup_unlocked(),
                           form={}, errors=[])


@app.post("/signup/unlock")
def signup_unlock():
    if throttled("signup-gate", 8, 600):
        abort(429, "Too many attempts. Wait ten minutes and try again.")
    attempt = request.form.get("signup_password", "")
    if check_password_hash(get_setting("signup_password_hash"), attempt):
        session["signup_unlocked_at"] = time.time()
        return redirect(url_for("signup"))
    flash("That is not the signup password.", "error")
    return redirect(url_for("signup"))


@app.post("/signup")
def signup_create():
    if g.user:
        return redirect(url_for("home"))
    if not signup_unlocked():
        flash("Enter the signup password first.", "error")
        return redirect(url_for("signup"))

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    confirm = request.form.get("confirm", "")
    errors = []
    if not USERNAME_RE.match(username):
        errors.append("Usernames are 3 to 24 characters: letters, numbers and underscores.")
    if len(password) < 8:
        errors.append("Passwords need at least 8 characters.")
    elif len(password) > 128:
        errors.append("Passwords can be at most 128 characters.")
    elif password != confirm:
        errors.append("The two passwords do not match.")

    if not errors:
        try:
            cur = db().execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, generate_password_hash(password)))
            db().commit()
        except sqlite3.IntegrityError as exc:
            errors.append("That username is taken.")
        else:
            log_in(cur.lastrowid)
            flash(f"Welcome, {username}.", "ok")
            return redirect(url_for("home"))

    return render_template("signup.html", unlocked=True,
                           form={"username": username}, errors=errors)


# ----------------------------------------------------------------------
# Admin
# ----------------------------------------------------------------------

def crossword_admin_context():
    crossword = get_crossword()
    boknections = get_boknections()
    rows, clues = [], {}
    if crossword:
        rows = [crossword["solution"][r * 15:(r + 1) * 15] for r in range(15)]
        clues = crossword["clues"]
    return {"boknections_on": boknections_enabled(),
            "boknections_puzzle": boknections,
            "boknections_post_label": post_picker_label(boknections["post_id"]) if boknections else "",
            "crossword": crossword, "crossword_rows": rows,
            "crossword_clues": clues,
            "crossword_alternate_clues": crossword["alternate_clues"] if crossword else {},
            "crossword_post_label": post_picker_label(crossword["post_id"]) if crossword else ""}


@app.get("/guest")
@login_required
def guest_panel():
    if g.user["is_admin"] or not (g.can_bokword or g.can_boknections):
        abort(403, "This page is for guest game authors.")
    return render_template("guest.html", **crossword_admin_context())


def games_redirect(anchor):
    """Send admins to the admin panel and guest authors to their own page."""
    target = "admin" if g.user["is_admin"] else "guest_panel"
    return redirect(url_for(target) + anchor)


@app.get("/admin")
@admin_required
def admin():
    is_admin = True
    featured_id = get_setting("featured_post_id")
    featured_post = None
    if featured_id and featured_id.isdigit():
        featured_post = db().execute(
            """SELECT p.id, p.title, u.username,
                      EXISTS(
                        SELECT 1 FROM crossword_completions c
                        JOIN crossword_state s ON s.id = 1
                        WHERE c.user_id = u.id AND c.puzzle_version = s.version
                      ) AS crossword_star
               FROM posts p
               JOIN users u ON u.id = p.user_id
               WHERE p.id = ?""", (featured_id,)
        ).fetchone()
    stats = {
        "users": db().execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "posts": db().execute("SELECT COUNT(*) FROM posts").fetchone()[0],
        "likes": db().execute("SELECT COUNT(*) FROM likes").fetchone()[0],
    }
    guest_authors = {}
    for game in ("bokword", "boknections"):
        author_id = current_guest_author(game)
        row = author_id and db().execute(
            "SELECT id, username FROM users WHERE id = ?", (author_id,)).fetchone()
        guest_authors[game] = dict(row) if row else None
    bokword_guest = guest_authors["bokword"]["username"] if guest_authors["bokword"] else ""
    return render_template("admin.html", stats=stats, featured_post=featured_post,
                           is_admin=is_admin, guest_authors=guest_authors,
                           bokword_guest=bokword_guest,
                           bokopsaraki=get_bokopsaraki(),
                           bokopsaraki_enabled=get_setting("bokopsaraki_enabled") == "1",
                           **crossword_admin_context())


@app.get("/admin/search/users")
@admin_required
def search_admin_users():
    query = request.args.get("q", "").strip()[:100]
    pattern = like_pattern(query)
    rows = db().execute(
        "SELECT id, username, bokword_victories, boknections_victories, bokopsaraki_victories "
        "FROM users WHERE username LIKE ? ESCAPE '\\' "
        "AND username <> ? COLLATE NOCASE ORDER BY username LIMIT 12",
        (pattern, COWARD_USERNAME)).fetchall()
    return jsonify(results=[
        {"id": r["id"], "label": r["username"],
         "bokword_victories": r["bokword_victories"],
         "boknections_victories": r["boknections_victories"],
         "bokopsaraki_victories": r["bokopsaraki_victories"]}
        for r in rows])


@app.post("/admin/guest-author")
@admin_required
def admin_guest_author():
    game = request.form.get("game", "")
    if game not in ("bokword", "boknections"):
        abort(400)
    user_id = request.form.get("user_id", "").strip()
    key = f"guest_author_{game}"
    label = "Bokword" if game == "bokword" else "Boknections"
    if not user_id:
        db().execute("DELETE FROM settings WHERE key = ?", (key,))
        db().commit()
        flash(f"The {label} guest author was removed.", "ok")
    else:
        user = db().execute(
            "SELECT id, username FROM users WHERE id = ? AND username <> ? COLLATE NOCASE",
            (user_id, COWARD_USERNAME)).fetchone() if user_id.isdigit() else None
        if user is None:
            flash("Choose a user from the list.", "error")
        else:
            set_setting(key, str(user["id"]))
            flash(f"{user['username']} is now the {label} guest author.", "ok")
    return redirect(url_for("admin") + "#guest-authors")


@app.post("/admin/scores")
@admin_required
def admin_scores():
    user_id = request.form.get("user_id", "").strip()
    user = db().execute(
        "SELECT id FROM users WHERE id = ? AND username <> ? COLLATE NOCASE",
        (user_id, COWARD_USERNAME)).fetchone() if user_id.isdigit() else None
    raw_bokword = request.form.get("bokword_victories", "").strip()
    raw_boknections = request.form.get("boknections_victories", "").strip()
    raw_bokopsaraki = request.form.get("bokopsaraki_victories", "").strip()
    if user is None or any(
            not value.isdigit() or int(value) > 2147483647
            for value in (raw_bokword, raw_boknections, raw_bokopsaraki)):
        flash("Choose a user and enter whole victory counts from 0 to 2,147,483,647.", "error")
        return redirect(url_for("admin") + "#scores")
    db().execute(
        "UPDATE users SET bokword_victories = ?, boknections_victories = ?, "
        "bokopsaraki_victories = ? WHERE id = ?",
        (int(raw_bokword), int(raw_boknections), int(raw_bokopsaraki), user["id"]))
    db().commit()
    flash("Victory counts updated.", "ok")
    return redirect(url_for("admin") + "#scores")


@app.post("/admin/users/delete")
@admin_required
def admin_delete_user():
    user_id = request.form.get("user_id", "").strip()
    user = db().execute(
        "SELECT id, username, avatar FROM users WHERE id = ? "
        "AND username <> ? COLLATE NOCASE",
        (user_id, COWARD_USERNAME)).fetchone() if user_id.isdigit() else None
    admin = db().execute(
        "SELECT password_hash FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    if user is None:
        flash("Choose a user from the list.", "error")
    elif user["id"] == g.user["id"]:
        flash("Use account settings to delete your own account.", "error")
    elif request.form.get("confirm_username", "").strip() != user["username"]:
        flash("Enter the selected username exactly to confirm deletion.", "error")
    elif not check_password_hash(admin["password_hash"], request.form.get("current_password", "")):
        flash("Your password is incorrect; the account was not deleted.", "error")
    else:
        remove_user_account(user["id"], user["avatar"])
        flash(f"The account {user['username']} was deleted. Its posts and comments now belong to Coward.", "ok")
    return redirect(url_for("admin") + "#remove-user")


@app.post("/admin/boknections/toggle")
@game_author_required("boknections")
def admin_toggle_boknections():
    enabled = request.form.get("enabled") == "1"
    set_setting("boknections_enabled", "1" if enabled else "0")
    flash("Wild Card Boknections is now "
          + ("shown on the Games page." if enabled else "hidden."), "ok")
    return games_redirect("#boknections")


@app.post("/admin/bokopsaraki/toggle")
@admin_required
def admin_toggle_bokopsaraki():
    enabled = request.form.get("enabled") == "1"
    set_setting("bokopsaraki_enabled", "1" if enabled else "0")
    flash("Hidden Bok is now " + ("shown." if enabled else "hidden."), "ok")
    return redirect(url_for("admin") + "#bokopsaraki")


@app.post("/admin/bokopsaraki")
@admin_required
def admin_save_bokopsaraki():
    answer, hint, error = validate_hidden_bok_form(request.form)
    alternate_hint = request.form.get("alternate_hint", "").strip()
    if not error and len(alternate_hint) > 10000:
        error = "The alternate hint must be at most 10000 characters."
    if error:
        flash(error, "error")
        return redirect(url_for("admin") + "#bokopsaraki")
    db().execute("BEGIN IMMEDIATE")
    current = get_bokopsaraki()
    if current is None:
        db().execute("INSERT INTO hidden_bok_state (id, answer, hint, alternate_hint) VALUES (1, ?, ?, ?)",
                     (answer, hint, alternate_hint))
        flash("Hidden Bok puzzle saved.", "ok")
        notify_everyone("A new Hidden Bok puzzle is available.", url_for("games") + "#bokopsaraki")
    elif current["answer"] != answer:
        archive_current_hidden_bok(current)
        db().execute("UPDATE hidden_bok_state SET answer = ?, hint = ?, alternate_hint = ?, "
                     "alternate_hint_available = 0, version = version + 1, archive_id = NULL WHERE id = 1",
                     (answer, hint, alternate_hint))
        db().execute("DELETE FROM hidden_bok_progress")
        flash("Hidden Bok puzzle archived and replaced; current badges were reset.", "ok")
        notify_everyone("A new Hidden Bok puzzle is available.", url_for("games") + "#bokopsaraki")
    elif (current["hint"], current["alternate_hint"]) != (hint, alternate_hint):
        db().execute("UPDATE hidden_bok_state SET hint = ?, alternate_hint = ?, "
                     "alternate_hint_available = CASE WHEN ? = '' THEN 0 ELSE alternate_hint_available END WHERE id = 1",
                     (hint, alternate_hint, alternate_hint))
        flash("Hidden Bok hints updated; progress was kept.", "ok")
    else:
        flash("No Hidden Bok changes to save.", "info")
    db().commit()
    return redirect(url_for("admin") + "#bokopsaraki")


@app.post("/admin/hidden-bok/hint")
@admin_required
def admin_toggle_hidden_bok_hint():
    db().execute("BEGIN IMMEDIATE")
    current = get_bokopsaraki()
    if current is None or not current["alternate_hint"]:
        db().rollback()
        flash("Save an alternate hint before making it available.", "error")
    else:
        db().execute("UPDATE hidden_bok_state SET alternate_hint_available = 1 - alternate_hint_available WHERE id = 1")
        db().commit()
        flash("Alternate hint availability updated; progress was kept.", "ok")
    return redirect(url_for("admin") + "#bokopsaraki")


@app.post("/hidden-bok/hint")
@login_required
def select_hidden_bok_hint():
    choice = request.form.get("enabled")
    if choice not in ("0", "1"):
        abort(400)
    db().execute("BEGIN IMMEDIATE")
    puzzle = get_bokopsaraki()
    if (get_setting("bokopsaraki_enabled") != "1" or puzzle is None or
            request.form.get("version", type=int) != puzzle["version"] or
            not puzzle["alternate_hint_available"] or not puzzle["alternate_hint"]):
        db().rollback()
        return jsonify(error="The alternate hint is unavailable; reload the page."), 409
    db().execute("UPDATE users SET hidden_bok_use_alternate_hint = ? WHERE id = ?",
                 (int(choice), g.user["id"]))
    db().commit()
    if request.accept_mimetypes.best == "application/json":
        return jsonify(enabled=choice == "1")
    return redirect(url_for("games") + "#bokopsaraki")


@app.post("/bokopsaraki/play")
@login_required
def play_bokopsaraki():
    version = request.form.get("version", type=int)
    if request.form.get("action") not in ("save", "check"):
        abort(400)
    db().execute("BEGIN IMMEDIATE")
    puzzle = get_bokopsaraki()
    if get_setting("bokopsaraki_enabled") != "1" or puzzle is None or version != puzzle["version"]:
        db().rollback()
        return jsonify(error="The puzzle is unavailable or has changed; reload and try again."), 409
    cells, guess = submitted_hidden_bok_cells(hidden_bok_shape(puzzle["answer"]))
    if len(guess) > 500:
        abort(400)
    progress = db().execute("SELECT solved FROM hidden_bok_progress WHERE user_id = ? AND puzzle_version = ?",
                            (g.user["id"], version)).fetchone()
    solved = (request.form.get("action") == "check"
              and (cells is None or all(cell for word in cells for cell in word))
              and hidden_bok_key(guess) == hidden_bok_key(puzzle["answer"]))
    was_solved = bool(progress and progress["solved"])
    if was_solved:
        db().commit()
        return jsonify(solved=True, saved=True)
    if request.form.get("action") == "check" and not solved and cells is not None:
        cells = correct_hidden_bok_cells(cells, puzzle["answer"])
        guess = validate_hidden_bok_cells(cells, hidden_bok_shape(puzzle["answer"]))
    db().execute(
        "INSERT INTO hidden_bok_progress (user_id, puzzle_version, answer, cells, solved) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(user_id, puzzle_version) DO UPDATE SET answer = excluded.answer, "
        "cells = excluded.cells, solved = MAX(solved, excluded.solved)",
        (g.user["id"], version, guess,
         json.dumps(cells, ensure_ascii=False) if cells is not None else None, int(solved)))
    if solved and not was_solved:
        db().execute("UPDATE users SET bokopsaraki_victories = bokopsaraki_victories + 1 WHERE id = ?",
                     (g.user["id"],))
    db().commit()
    return jsonify(solved=solved, saved=True, cells=cells)


@app.post("/admin/boknections")
@game_author_required("boknections")
def admin_save_boknections():
    puzzle, error = validate_boknections_form(request.form)
    post_id, post_error = parse_post_id(request.form.get("post_id"))
    error = error or post_error
    if error:
        flash(error, "error")
        return games_redirect("#boknections")
    action = request.form.get("action", "save")
    if action not in ("save", "publish"):
        abort(400)
    db().execute("BEGIN IMMEDIATE")
    state = db().execute(
        "SELECT puzzle, post_id, version, archive_id FROM boknections_state WHERE id = 1").fetchone()
    if state is not None and action == "save":
        old_puzzle = json.loads(state["puzzle"])
        if "hint" in old_puzzle:
            puzzle["hint"] = old_puzzle["hint"]
    serialized = json.dumps(puzzle, ensure_ascii=False, sort_keys=True)
    if state is None:
        db().execute(
            "INSERT INTO boknections_state (id, puzzle, post_id, version) VALUES (1, ?, ?, 1)",
            (serialized, post_id))
        flash("Boknections puzzle saved.", "ok")
        notify_everyone("A new Boknections puzzle is available.", url_for("games") + "#boknections")
    elif action == "publish":
        archive_current_boknections(state)
        db().execute(
            "UPDATE boknections_state SET puzzle = ?, post_id = ?, version = version + 1, archive_id = NULL, "
            "updated_at = datetime('now') WHERE id = 1", (serialized, post_id))
        db().execute("DELETE FROM boknections_progress")
        flash("New Boknections published; attempts and flowers were reset.", "ok")
        notify_everyone("A new Boknections puzzle is available.", url_for("games") + "#boknections")
    elif old_puzzle != puzzle or state["post_id"] != post_id:
        remap_boknections_progress(old_puzzle, puzzle, version=state["version"])
        db().execute("UPDATE boknections_state SET puzzle = ?, post_id = ?, updated_at = datetime('now') WHERE id = 1",
                     (serialized, post_id))
        if state["archive_id"] is not None:
            archived = db().execute("SELECT puzzle FROM boknections_archive WHERE id = ?",
                                    (state["archive_id"],)).fetchone()
            remap_boknections_progress(json.loads(archived["puzzle"]), puzzle, entry_id=state["archive_id"])
            db().execute("UPDATE boknections_archive SET puzzle = ?, post_id = ? WHERE id = ?",
                         (serialized, post_id, state["archive_id"]))
        flash("Boknections updated; attempts and flowers were kept.", "ok")
    else:
        flash("No Boknections changes to save.", "info")
    db().commit()
    return games_redirect("#boknections")


@app.post("/admin/crossword")
@game_author_required("bokword")
def admin_save_crossword():
    raw_grid = request.form.get("grid", "")
    raw_clues = request.form.get("clues", "")
    raw_alternate = request.form.get("alternate_clues", "{}")
    if len(raw_grid) > 1000 or len(raw_clues) > 60000 or len(raw_alternate) > 60000:
        flash("The crossword grid or clues are too large.", "error")
        return games_redirect("#crossword")
    solution, clues, error = validate_crossword(raw_grid, raw_clues)
    if error:
        flash(error, "error")
        return games_redirect("#crossword")
    alternate, error = validate_alternate_clues(raw_alternate, clues)
    post_id, post_error = parse_post_id(request.form.get("post_id"))
    error = error or post_error
    if error:
        flash(error, "error")
        return games_redirect("#crossword")

    serialized_clues = json.dumps(clues, ensure_ascii=False, sort_keys=True)
    serialized_alternate = json.dumps(alternate, ensure_ascii=False, sort_keys=True)
    db().execute("BEGIN IMMEDIATE")
    state = db().execute(
        "SELECT solution, clues, alternate_clues, post_id, version FROM crossword_state WHERE id = 1"
    ).fetchone()
    if state is None:
        db().execute(
            "INSERT INTO crossword_state (id, solution, clues, alternate_clues, post_id, version) "
            "VALUES (1, ?, ?, ?, ?, 1)", (solution, serialized_clues, serialized_alternate, post_id))
        flash("Weekly Bokword puzzle published.", "ok")
        notify_everyone("A new Bokword puzzle is available.", url_for("games") + "#bokword")
    elif (state["solution"] != solution or state["clues"] != serialized_clues
          or state["alternate_clues"] != serialized_alternate or state["post_id"] != post_id):
        if state["solution"] != solution:
            db().execute(
                "UPDATE crossword_completions SET guess = ? WHERE puzzle_version = ?",
                (solution, state["version"]))
        db().execute(
            "UPDATE crossword_state SET solution = ?, clues = ?, alternate_clues = ?, post_id = ?, "
            "updated_at = datetime('now') WHERE id = 1",
            (solution, serialized_clues, serialized_alternate, post_id))
        flash("Weekly Bokword puzzle updated; saved answers and stars were kept.", "ok")
        if state["solution"] != solution:
            notify_everyone("A new Bokword puzzle is available.", url_for("games") + "#bokword")
    else:
        flash("No crossword changes to save.", "info")
    db().commit()
    return games_redirect("#crossword")


@app.post("/admin/crossword/reset")
@game_author_required("bokword")
def admin_reset_crossword():
    db().execute("BEGIN IMMEDIATE")
    state = db().execute(
        "SELECT version FROM crossword_state WHERE id = 1"
    ).fetchone()
    if state is None:
        db().execute(
            "INSERT INTO crossword_state (id, solution, clues, version) "
            "VALUES (1, ?, '{}', 1)", ("#" * 225,))
    else:
        db().execute(
            "UPDATE crossword_state SET solution = ?, clues = '{}', alternate_clues = '{}', post_id = NULL, version = version + 1, "
            "updated_at = datetime('now') WHERE id = 1", ("#" * 225,))
    db().execute("DELETE FROM crossword_completions")
    db().execute("DELETE FROM crossword_progress")
    db().commit()
    flash(
        "The Bokword was cleared; all solver stars and saved answers were removed.",
        "ok")
    return games_redirect("#crossword")


@app.post("/admin/crossword/archive")
@admin_required
def admin_archive_current_crossword():
    db().execute("BEGIN IMMEDIATE")
    crossword = get_crossword()
    if crossword is None:
        db().rollback()
        flash("There is no published Bokword to archive.", "error")
        return redirect(url_for("admin") + "#crossword")
    serialized = json.dumps(crossword["clues"], ensure_ascii=False, sort_keys=True)
    existing = db().execute(
        "SELECT id FROM bokword_archive WHERE solution = ? AND clues = ? AND alternate_clues = ? ORDER BY id LIMIT 1",
        (crossword["solution"], serialized, json.dumps(crossword["alternate_clues"], ensure_ascii=False, sort_keys=True))).fetchone()
    victors = [row["username"] for row in db().execute(
        "SELECT u.username FROM crossword_completions c "
        "JOIN users u ON u.id = c.user_id WHERE c.puzzle_version = ? "
        "ORDER BY c.completed_at, u.username", (crossword["version"],))]
    if existing:
        entry_id = existing["id"]
        merge_archive_victors("bokword_archive", entry_id, victors)
        db().execute("UPDATE bokword_archive SET post_id = ? WHERE id = ?", (crossword["post_id"], entry_id))
    else:
        entry_id = add_archive_entry(crossword["solution"], crossword["clues"], victors,
                                     post_id=crossword["post_id"],
                                     alternate_clues=crossword["alternate_clues"])
    copy_bokword_progress(crossword, entry_id)
    db().commit()
    if existing:
        flash("This Bokword is already in the archive; new players' progress was saved.", "info")
        return redirect(url_for("admin") + "#crossword")
    flash("The current Bokword was added to the archive with its solvers as "
          "original victors.", "ok")
    return redirect(url_for("admin") + "#crossword")


@app.post("/admin/boknections/archive")
@admin_required
def admin_archive_current_boknections():
    db().execute("BEGIN IMMEDIATE")
    state = db().execute(
        "SELECT puzzle, post_id, version, archive_id FROM boknections_state WHERE id = 1").fetchone()
    if state is None:
        db().rollback()
        flash("There is no published Boknections to archive.", "error")
    else:
        archive_current_boknections(state)
        db().commit()
        flash("The current Boknections and its solvers were saved to the archive.", "ok")
    return redirect(url_for("admin") + "#boknections")


@app.post("/admin/hidden-bok/archive")
@admin_required
def admin_archive_current_hidden_bok():
    db().execute("BEGIN IMMEDIATE")
    state = get_bokopsaraki()
    if state is None:
        db().rollback()
        flash("There is no published Hidden Bok to archive.", "error")
    else:
        archive_current_hidden_bok(state)
        db().commit()
        flash("The current Hidden Bok and its solvers were saved to the archive.", "ok")
    return redirect(url_for("admin") + "#bokopsaraki")


@app.post("/crossword/progress")
@login_required
def save_crossword_progress():
    db().execute("BEGIN IMMEDIATE")
    crossword = get_crossword()
    if crossword is None:
        abort(404)
    if request.form.get("version", type=int) != crossword["version"]:
        return jsonify(error="The Bokword was reset; reload the page."), 409
    if db().execute("SELECT 1 FROM crossword_completions WHERE user_id = ? AND puzzle_version = ?",
                    (g.user["id"], crossword["version"])).fetchone():
        return jsonify(error="You already solved this Bokword; reload the page."), 409
    try:
        raw = json.loads(request.form.get("answers", "{}"))
        displayed = json.loads(request.form.get("displayed", "null"))
    except ValueError:
        abort(400)
    if not isinstance(raw, dict) or (displayed is not None and
            (not isinstance(displayed, list) or any(
                type(index) is not int or not 0 <= index < 225 for index in displayed))):
        abort(400)
    existing = db().execute(
        "SELECT answers FROM crossword_progress WHERE user_id = ? AND puzzle_version = ?",
        (g.user["id"], crossword["version"])).fetchone()
    answers = json.loads(existing["answers"]) if existing else {}
    indices = range(225) if displayed is None else displayed
    for index in indices:
        char = crossword["solution"][index]
        if char != "#":
            answers.pop(str(index), None)
    for key, value in raw.items():
        if not (key.isdigit() and 0 <= int(key) < 225 and isinstance(value, str)):
            continue
        value = normalize_crossword_text(value)
        if len(value) == 1 and crossword["solution"][int(key)] != "#":
            answers[key] = value
    db().execute(
        "INSERT INTO crossword_progress (user_id, puzzle_version, answers) "
        "VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
        "puzzle_version = excluded.puzzle_version, answers = excluded.answers",
        (g.user["id"], crossword["version"],
         json.dumps(answers, ensure_ascii=False)))
    db().commit()
    return jsonify(saved=True)


@app.post("/crossword/solve")
@login_required
def solve_crossword():
    db().execute("BEGIN IMMEDIATE")
    crossword = get_crossword()
    if crossword is None:
        abort(404)
    if request.form.get("version", type=int) != crossword["version"]:
        return jsonify(error="The Bokword was reset; reload the page."), 409
    if db().execute("SELECT 1 FROM crossword_completions WHERE user_id = ? AND puzzle_version = ?",
                    (g.user["id"], crossword["version"])).fetchone():
        return jsonify(error="You already solved this Bokword; reload the page."), 409
    guess = normalize_crossword_text(request.form.get("guess", ""))
    solved = len(guess) == 225 and (
        crossword_match_key(guess) == crossword_match_key(crossword["solution"]))
    if solved:
        award = db().execute(
            "INSERT OR IGNORE INTO crossword_completions "
            "(user_id, puzzle_version, guess) VALUES (?, ?, ?)",
            (g.user["id"], crossword["version"], guess))
        if award.rowcount:
            db().execute(
                "UPDATE users SET bokword_victories = bokword_victories + 1 "
                "WHERE id = ?", (g.user["id"],))
        db().execute(
            "UPDATE crossword_completions SET guess = ? WHERE user_id = ? AND puzzle_version = ?",
            (guess, g.user["id"], crossword["version"]))
        existing = db().execute("SELECT answers FROM crossword_progress WHERE user_id = ? AND puzzle_version = ?",
                                (g.user["id"], crossword["version"])).fetchone()
        answers = json.loads(existing["answers"]) if existing else {}
        answers.update({str(i): char for i, char in enumerate(guess) if char != "#"})
        db().execute(
            "INSERT INTO crossword_progress (user_id, puzzle_version, answers) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET puzzle_version = excluded.puzzle_version, answers = excluded.answers",
            (g.user["id"], crossword["version"], json.dumps(answers, ensure_ascii=False)))
        db().commit()
    if request.accept_mimetypes.best == "application/json":
        return jsonify(solved=solved)
    if solved:
        flash("Crossword solved! You earned a star by your name." if award.rowcount
              else "Crossword solved! Your existing star was kept.", "ok")
    else:
        flash("Not quite yet. Keep trying!", "info")
    return redirect(url_for("games") + "#bokword")


@app.post("/boknections/check")
@app.post("/boknections-archive/<int:entry_id>/check")
@login_required
def check_boknections(entry_id=None):
    if entry_id is not None:
        row = db().execute("SELECT puzzle FROM boknections_archive WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            abort(404)
        puzzle = json.loads(row["puzzle"])
        puzzle["version"] = entry_id
    else:
        puzzle = get_boknections() if boknections_enabled() else None
    if puzzle is None:
        abort(404)
    user_id, version = g.user["id"], puzzle["version"]
    db().execute("BEGIN IMMEDIATE")
    if entry_id is None:
        db().execute(
            "INSERT OR IGNORE INTO boknections_progress (user_id, puzzle_version) "
            "VALUES (?, ?)", (user_id, version))
        progress = get_boknections_progress(user_id, version)
    else:
        progress, _ = load_archive_progress("boknections", entry_id)
        progress = {"attempts_used": progress.get("attempts_used", 0),
                    "locked": progress.get("locked", []),
                    "wild_found": progress.get("wild_found", False),
                    "solved": progress.get("solved", False)}
    if progress["solved"] or progress["attempts_used"] >= BOKNECTIONS_ATTEMPTS:
        return jsonify(error="You have no attempts left."), 400

    categories = puzzle["categories"]
    open_indexes = [i for i in range(BOKNECTIONS_GROUPS)
                    if i not in progress["locked"]]
    try:
        placement = json.loads(request.form.get("placement", ""))
        groups = placement["groups"]
        wild_word = placement.get("wild")
    except (TypeError, ValueError, KeyError, AttributeError):
        return jsonify(error="Fill a category or the wild card before checking."), 400
    if progress["wild_found"]:
        wild_word = None
    remaining = [w for i in open_indexes for w in categories[i]["words"]]
    if not progress["wild_found"]:
        remaining.append(puzzle["wild"])
    valid_shape = (
        isinstance(groups, list) and len(groups) <= len(open_indexes)
        and all(isinstance(group, list) and len(group) == 3
                and all(isinstance(w, str) for w in group) for group in groups)
        and (wild_word is None or isinstance(wild_word, str)))
    submitted = [w for group in groups for w in group] if valid_shape else []
    if wild_word is not None:
        submitted.append(wild_word)
    if (not valid_shape or not submitted or len(set(submitted)) != len(submitted)
            or not set(submitted) <= set(remaining)):
        return jsonify(error="Fill a category or the wild card before checking."), 400

    newly = []
    for group in groups:
        for i in open_indexes:
            if i not in newly and set(group) == set(categories[i]["words"]):
                newly.append(i)
                break
    wild_now = progress["wild_found"] or wild_word == puzzle["wild"]
    locked = sorted(progress["locked"] + newly)
    solved = len(locked) == BOKNECTIONS_GROUPS and wild_now
    if entry_id is not None:
        state, won = load_archive_progress("boknections", entry_id)
        placement = remaining_boknections_placement(state.get("placement"), categories, newly, wild_now)
        if placement is not None:
            state["placement"] = placement
        state.update(attempts_used=progress["attempts_used"] + 1, locked=locked,
                     wild_found=wild_now, solved=solved)
        save_archive_state("boknections", entry_id, state, won or solved)
    else:
        saved_placement = remaining_boknections_placement(progress["placement"], categories, newly, wild_now)
        db().execute(
            "UPDATE boknections_progress SET attempts_used = attempts_used + 1, "
            "locked = ?, wild_found = ?, solved = ?, placement = ? WHERE user_id = ? AND puzzle_version = ?",
            (json.dumps(locked), int(wild_now), int(solved),
             json.dumps(saved_placement, ensure_ascii=False) if saved_placement is not None else None,
             user_id, version))
    if solved and entry_id is None:
        db().execute(
            "UPDATE users SET boknections_victories = boknections_victories + 1 "
            "WHERE id = ?", (user_id,))
    db().commit()
    used = progress["attempts_used"] + 1
    return jsonify(solved=solved, correct=len(newly) + int(wild_now and not progress["wild_found"]),
                   attempts_left=BOKNECTIONS_ATTEMPTS - used,
                   over=not solved and used >= BOKNECTIONS_ATTEMPTS)


@app.post("/boknections/progress")
@login_required
def save_boknections_progress():
    try:
        placement = json.loads(request.form.get("state", ""))
    except ValueError:
        abort(400)
    db().execute("BEGIN IMMEDIATE")
    puzzle = get_boknections() if boknections_enabled() else None
    if puzzle is None or request.form.get("version", type=int) != puzzle["version"]:
        db().rollback()
        return jsonify(error="The puzzle is unavailable or has changed; reload and try again."), 409
    placement = validate_boknections_placement(placement, puzzle)
    progress = get_boknections_progress(g.user["id"], puzzle["version"])
    if progress["solved"] or progress["attempts_used"] >= BOKNECTIONS_ATTEMPTS:
        db().rollback()
        return jsonify(error="The puzzle is already finished."), 409
    db().execute(
        "INSERT INTO boknections_progress (user_id, puzzle_version, placement) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, puzzle_version) DO UPDATE SET placement = excluded.placement",
        (g.user["id"], puzzle["version"], json.dumps(placement, ensure_ascii=False)))
    db().commit()
    return jsonify(saved=True)


@app.get("/admin/search/posts")
@login_required
def search_admin_posts():
    if not (g.can_bokword or g.can_boknections):
        abort(403, "Only the site admin or a game guest author can do that.")
    query = request.args.get("q", "").strip()[:100]
    if len(query) < 2:
        return jsonify(results=[])
    pattern = like_pattern(query)
    rows = db().execute(
        """SELECT p.id, p.title, u.username
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE p.title LIKE ? ESCAPE '\\' OR u.username LIKE ? ESCAPE '\\'
           ORDER BY p.created_at DESC, p.id DESC LIMIT 12""",
        (pattern, pattern)).fetchall()
    return jsonify(results=[
        {"id": row["id"], "label": f'{row["title"]} (by {row["username"]})'}
        for row in rows
    ])


@app.post("/admin/featured")
@admin_required
def admin_featured():
    post_id = request.form.get("post_id", "").strip()
    if not post_id:
        db().execute("DELETE FROM settings WHERE key = 'featured_post_id'")
        db().commit()
        flash("Featured post cleared.", "ok")
    elif post_id.isdigit() and db().execute(
            "SELECT 1 FROM posts WHERE id = ?", (post_id,)).fetchone():
        previous = get_setting("featured_post_id")
        db().execute(
            "INSERT INTO settings (key, value) VALUES ('featured_post_id', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (post_id,))
        if previous != post_id:
            featured_post = get_post(int(post_id))
            notify_everyone(f"New featured post: {featured_post['title']}",
                            url_for("post", post_id=int(post_id)))
        db().commit()
        flash("Featured post updated.", "ok")
    else:
        flash("That post does not exist.", "error")
    return redirect(safe_next(request.form.get("next")) or url_for("admin"))


@app.post("/admin/signup-password")
@admin_required
def admin_signup_password():
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm", "")
    if len(new) < 8:
        flash("The signup password needs at least 8 characters.", "error")
    elif new != confirm:
        flash("The two passwords do not match.", "error")
    else:
        set_setting("signup_password_hash", generate_password_hash(new))
        flash("Signup password changed.", "ok")
    return redirect(url_for("admin"))


# ----------------------------------------------------------------------
# Game archives
# ----------------------------------------------------------------------

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_archive_progress(game, entry_id):
    if g.user is None:
        return {}, False
    row = db().execute(
        "SELECT state, won FROM archive_progress WHERE user_id = ? AND game = ? AND entry_id = ?",
        (g.user["id"], game, entry_id)).fetchone()
    return (json.loads(row["state"]), bool(row["won"])) if row else ({}, False)


def save_archive_state(game, entry_id, state, won):
    db().execute(
        "INSERT INTO archive_progress (user_id, game, entry_id, state, won) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(user_id, game, entry_id) DO UPDATE SET state = excluded.state, "
        "won = MAX(won, excluded.won)",
        (g.user["id"], game, entry_id, json.dumps(state, ensure_ascii=False), int(won)))


def archive_puzzle(game, entry_id):
    tables = {"bokword": "bokword_archive", "boknections": "boknections_archive",
              "hidden-bok": "hidden_bok_archive"}
    if game not in tables:
        abort(404)
    row = db().execute(f"SELECT * FROM {tables[game]} WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@app.post("/archive/<game>/<int:entry_id>/progress")
@login_required
def save_archive_progress(game, entry_id):
    row = archive_puzzle(game, entry_id)
    try:
        value = json.loads(request.form.get("state", request.form.get("answers", "")))
    except ValueError:
        abort(400)
    db().execute("BEGIN IMMEDIATE")
    state, won = load_archive_progress(game, entry_id)
    if game == "bokword":
        if not isinstance(value, dict):
            abort(400)
        answers = {}
        for key, letter in value.items():
            if isinstance(key, str) and key.isdigit() and 0 <= int(key) < 225 and isinstance(letter, str):
                letter = normalize_crossword_text(letter)
                if len(letter) == 1 and row["solution"][int(key)] != "#":
                    answers[key] = letter
        state["answers"] = answers
    elif game == "hidden-bok":
        if isinstance(value, list):
            state["answer"] = validate_hidden_bok_cells(value, hidden_bok_shape(row["answer"]))
            state["cells"] = value
        elif isinstance(value, str) and len(value) <= 500:
            state["answer"] = value
            state.pop("cells", None)
        else:
            abort(400)
    else:
        puzzle = json.loads(row["puzzle"])
        state["placement"] = validate_boknections_placement(value, puzzle)
    save_archive_state(game, entry_id, state, won)
    db().commit()
    return jsonify(saved=True)


@app.post("/archive/<game>/<int:entry_id>/reset")
@login_required
def reset_archive_progress(game, entry_id):
    archive_puzzle(game, entry_id)
    db().execute("BEGIN IMMEDIATE")
    _, won = load_archive_progress(game, entry_id)
    save_archive_state(game, entry_id, {}, won)
    db().commit()
    flash("Puzzle reset. Your archive victory is kept.", "ok")
    endpoints = {"bokword": "bokword_archive_entry", "boknections": "boknections_archive_entry",
                 "hidden-bok": "hidden_bok_archive_entry"}
    return redirect(url_for(endpoints[game], entry_id=entry_id))


def valid_date(value):
    if not DATE_RE.match(value or ""):
        return None
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None
    return value


def add_archive_entry(solution, clues, victors, post_id=None, cleared_at=None, alternate_clues=None):
    top = db().execute("SELECT MIN(position) FROM bokword_archive").fetchone()[0]
    position = 0 if top is None else top - 1
    cursor = db().execute(
        "INSERT INTO bokword_archive "
        "(solution, clues, alternate_clues, victors, post_id, cleared_at, position) "
        "VALUES (?, ?, ?, ?, ?, COALESCE(?, datetime('now')), ?)",
        (solution, json.dumps(clues, ensure_ascii=False, sort_keys=True),
         json.dumps(alternate_clues or {}, ensure_ascii=False, sort_keys=True),
         json.dumps(victors, ensure_ascii=False), post_id, cleared_at, position))
    return cursor.lastrowid


def add_boknections_archive_entry(puzzle, victors, cleared_at=None, post_id=None):
    top = db().execute("SELECT MIN(position) FROM boknections_archive").fetchone()[0]
    position = 0 if top is None else top - 1
    cursor = db().execute(
        "INSERT INTO boknections_archive "
        "(puzzle, victors, cleared_at, position, post_id) VALUES (?, ?, COALESCE(?, datetime('now')), ?, ?)",
        (json.dumps(puzzle, ensure_ascii=False, sort_keys=True),
         json.dumps(victors, ensure_ascii=False), cleared_at, position, post_id))
    return cursor.lastrowid


def remap_boknections_progress(old_puzzle, new_puzzle, *, version=None, entry_id=None):
    old_words = [word for category in old_puzzle["categories"] for word in category["words"]] + [old_puzzle["wild"]]
    new_words = [word for category in new_puzzle["categories"] for word in category["words"]] + [new_puzzle["wild"]]
    replacements = dict(zip(old_words, new_words))
    if old_words == new_words:
        return

    def remap(placement):
        if placement is None:
            return None
        return {
            "groups": [[replacements.get(word, word) for word in group] for group in placement["groups"]],
            "wild": replacements.get(placement["wild"], placement["wild"]),
        }

    if version is not None:
        rows = db().execute(
            "SELECT user_id, placement FROM boknections_progress WHERE puzzle_version = ? AND placement IS NOT NULL",
            (version,)).fetchall()
        for row in rows:
            placement = remap(json.loads(row["placement"]))
            db().execute("UPDATE boknections_progress SET placement = ? WHERE user_id = ? AND puzzle_version = ?",
                         (json.dumps(placement, ensure_ascii=False), row["user_id"], version))
    else:
        rows = db().execute(
            "SELECT user_id, state FROM archive_progress WHERE game = 'boknections' AND entry_id = ?",
            (entry_id,)).fetchall()
        for row in rows:
            state = json.loads(row["state"])
            if state.get("placement") is not None:
                state["placement"] = remap(state["placement"])
                db().execute(
                    "UPDATE archive_progress SET state = ? WHERE user_id = ? AND game = 'boknections' AND entry_id = ?",
                    (json.dumps(state, ensure_ascii=False), row["user_id"], entry_id))


def validate_hidden_bok_form(form):
    answer = unicodedata.normalize("NFC", " ".join(form.get("answer", "").split()))
    hint = form.get("hint", "").strip()
    if not answer or len(answer) > 500 or not hint or len(hint) > 10000:
        return None, None, "Enter an answer of up to 500 characters and a hint of up to 10000 characters."
    return answer, hint, None


def add_hidden_bok_archive_entry(answer, hint, victors, cleared_at=None):
    cursor = db().execute(
        "INSERT INTO hidden_bok_archive (answer, hint, victors, cleared_at) "
        "VALUES (?, ?, ?, COALESCE(?, datetime('now')))",
        (answer, hint, json.dumps(victors, ensure_ascii=False), cleared_at))
    return cursor.lastrowid


def copy_archive_progress(user_id, game, entry_id, state, won):
    db().execute(
        "INSERT INTO archive_progress (user_id, game, entry_id, state, won) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(user_id, game, entry_id) DO NOTHING",
        (user_id, game, entry_id, json.dumps(state, ensure_ascii=False), int(won)))


def copy_bokword_progress(crossword, entry_id):
    rows = db().execute(
        "SELECT players.user_id, p.answers, c.user_id AS completed_user, c.guess "
        "FROM (SELECT user_id FROM crossword_progress WHERE puzzle_version = ? "
        "UNION SELECT user_id FROM crossword_completions WHERE puzzle_version = ?) players "
        "LEFT JOIN crossword_progress p ON p.user_id = players.user_id AND p.puzzle_version = ? "
        "LEFT JOIN crossword_completions c ON c.user_id = players.user_id AND c.puzzle_version = ?",
        (crossword["version"],) * 4).fetchall()
    for row in rows:
        guess = row["guess"]
        solved = row["completed_user"] is not None
        state = {}
        if row["answers"]:
            state["answers"] = json.loads(row["answers"])
        elif guess:
            state["answers"] = {str(i): char for i, char in enumerate(guess) if char != "#"}
        if solved:
            state.update(solved=True, guess=completed_crossword_answer(guess, crossword["solution"]))
        copy_archive_progress(row["user_id"], "bokword", entry_id, state, solved)


def copy_boknections_progress(version, entry_id):
    rows = db().execute(
        "SELECT user_id, attempts_used, locked, wild_found, solved, placement "
        "FROM boknections_progress WHERE puzzle_version = ?", (version,)).fetchall()
    for row in rows:
        state = {"attempts_used": row["attempts_used"], "locked": json.loads(row["locked"]),
                 "wild_found": bool(row["wild_found"]), "solved": bool(row["solved"])}
        if row["placement"]:
            state["placement"] = json.loads(row["placement"])
        copy_archive_progress(row["user_id"], "boknections", entry_id, state, row["solved"])


def copy_hidden_bok_progress(version, entry_id):
    rows = db().execute(
        "SELECT user_id, answer, cells, solved FROM hidden_bok_progress WHERE puzzle_version = ?",
        (version,)).fetchall()
    for row in rows:
        state = {"answer": row["answer"], "solved": bool(row["solved"])}
        if row["cells"]:
            state["cells"] = json.loads(row["cells"])
        copy_archive_progress(row["user_id"], "hidden-bok", entry_id, state, row["solved"])


def merge_archive_victors(table, entry_id, victors):
    row = db().execute(f"SELECT victors FROM {table} WHERE id = ?", (entry_id,)).fetchone()
    existing = json.loads(row["victors"])
    merged = list(dict.fromkeys(existing + victors))
    db().execute(f"UPDATE {table} SET victors = ? WHERE id = ?",
                 (json.dumps(merged, ensure_ascii=False), entry_id))


def archive_current_boknections(state):
    victors = [row["username"] for row in db().execute(
        "SELECT u.username FROM boknections_progress p JOIN users u ON u.id = p.user_id "
        "WHERE p.puzzle_version = ? AND p.solved = 1 ORDER BY u.username", (state["version"],))]
    if state["archive_id"] is None:
        entry_id = add_boknections_archive_entry(json.loads(state["puzzle"]), victors, post_id=state["post_id"])
        db().execute("UPDATE boknections_state SET archive_id = ? WHERE id = 1", (entry_id,))
    else:
        entry_id = state["archive_id"]
        merge_archive_victors("boknections_archive", entry_id, victors)
        db().execute("UPDATE boknections_archive SET post_id = ? WHERE id = ?", (state["post_id"], entry_id))
    copy_boknections_progress(state["version"], entry_id)


def archive_current_hidden_bok(state):
    victors = [row["username"] for row in db().execute(
        "SELECT u.username FROM hidden_bok_progress p JOIN users u ON u.id = p.user_id "
        "WHERE p.puzzle_version = ? AND p.solved = 1 ORDER BY u.username", (state["version"],))]
    if state["archive_id"] is None:
        entry_id = add_hidden_bok_archive_entry(state["answer"], state["hint"], victors)
        db().execute("UPDATE hidden_bok_state SET archive_id = ? WHERE id = 1", (entry_id,))
    else:
        entry_id = state["archive_id"]
        db().execute("UPDATE hidden_bok_archive SET hint = ? WHERE id = ?", (state["hint"], entry_id))
        merge_archive_victors("hidden_bok_archive", entry_id, victors)
    copy_hidden_bok_progress(state["version"], entry_id)


def parse_victors(text):
    names = []
    for name in re.split(r"[\r\n,]+", text or ""):
        name = " ".join(name.split())
        if name and name not in names:
            names.append(name[:60])
    return names[:500]


def parse_post_id(text):
    """Return (post id or None, error message or None)."""
    text = (text or "").strip()
    if not text:
        return None, None
    if text.isdigit() and db().execute(
            "SELECT 1 FROM posts WHERE id = ?", (text,)).fetchone():
        return int(text), None
    return None, "That post does not exist."


def post_picker_label(post_id):
    if post_id is None:
        return ""
    row = db().execute(
        "SELECT p.title, u.username FROM posts p JOIN users u ON u.id = p.user_id WHERE p.id = ?",
        (post_id,)).fetchone()
    return f'{row["title"]} (by {row["username"]})' if row else ""


def archive_rows(order):
    return db().execute(
        "SELECT a.id, a.victors, a.cleared_at, a.post_id, a.position, "
        "p.title AS post_title, u.username AS post_author "
        "FROM bokword_archive a LEFT JOIN posts p ON p.id = a.post_id "
        "LEFT JOIN users u ON u.id = p.user_id "
        f"ORDER BY {order}").fetchall()


def get_archive_entry(entry_id):
    row = db().execute(
        "SELECT id, solution, clues, alternate_clues, victors, post_id, cleared_at "
        "FROM bokword_archive WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def archive_filter():
    sort = request.args.get("sort", "new")
    if sort not in ("new", "old", "custom"):
        sort = "new"
    date_from = valid_date(request.args.get("from", "")) if sort == "custom" else None
    date_to = valid_date(request.args.get("to", "")) if sort == "custom" else None
    orders = {
        "new": "a.cleared_at DESC, a.id DESC",
        "old": "a.cleared_at, a.id",
        "custom": "a.cleared_at DESC, a.id DESC",
    }
    clauses, params = [], []
    if date_from:
        clauses.append("date(a.cleared_at) >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("date(a.cleared_at) <= ?")
        params.append(date_to)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return sort, date_from or "", date_to or "", where, orders[sort], params


@app.get("/bokword-archive")
def bokword_archive():
    sort, date_from, date_to, where, order, params = archive_filter()
    rows = db().execute(
        "SELECT a.id, a.victors, a.cleared_at, a.post_id, p.title AS post_title "
        "FROM bokword_archive a LEFT JOIN posts p ON p.id = a.post_id "
        f"{where} ORDER BY {order}", params).fetchall()
    entries = [{"id": r["id"], "cleared_at": r["cleared_at"],
                "victor_count": len(json.loads(r["victors"])),
                "post_id": r["post_id"], "post_title": r["post_title"]}
               for r in rows]
    return render_template("archive.html", entries=entries, sort=sort,
                           date_from=date_from, date_to=date_to)


@app.get("/bokword-archive/<int:entry_id>")
def bokword_archive_entry(entry_id):
    row = get_archive_entry(entry_id)
    crossword = {"solution": row["solution"], "clues": json.loads(row["clues"]),
                 "alternate_clues": json.loads(row["alternate_clues"]), "post_id": row["post_id"]}
    entries, connected_cells = crossword_view(crossword)
    post = None
    if row["post_id"]:
        post = db().execute(
            "SELECT p.id, p.title, u.username FROM posts p "
            "JOIN users u ON u.id = p.user_id WHERE p.id = ?",
            (row["post_id"],)).fetchone()
    victors = json.loads(row["victors"])
    state, won = load_archive_progress("bokword", entry_id)
    existing = set()
    if victors:
        marks = ",".join("?" for _ in victors)
        existing = {r["username"] for r in db().execute(
            f"SELECT username FROM users WHERE username IN ({marks})", victors)}
    return render_template("archive_entry.html", entry=row, post=post,
                           crossword=crossword, crossword_entries=entries,
                           crossword_connected_cells=connected_cells,
                           crossword_completed=bool(state.get("solved")), crossword_answers=state.get("guess", ""),
                           crossword_saved=state.get("answers", {}), archive_won=won, victors=victors,
                           existing_users=existing)


@app.post("/bokword-archive/<int:entry_id>/check")
@login_required
def check_archive_bokword(entry_id):
    row = get_archive_entry(entry_id)
    guess = normalize_crossword_text(request.form.get("guess", ""))
    solved = len(guess) == 225 and (
        crossword_match_key(guess) == crossword_match_key(row["solution"]))
    if solved:
        db().execute("BEGIN IMMEDIATE")
        state, _ = load_archive_progress("bokword", entry_id)
        state.update(solved=True, guess=guess)
        save_archive_state("bokword", entry_id, state, True)
        db().commit()
    return jsonify(solved=solved)


@app.get("/boknections-archive")
def boknections_archive():
    sort, date_from, date_to, where, order, params = archive_filter()
    rows = db().execute(
        "SELECT a.id, a.victors, a.cleared_at FROM boknections_archive a "
        f"{where} ORDER BY {order}", params).fetchall()
    entries = [{"id": row["id"], "cleared_at": row["cleared_at"],
                "victor_count": len(json.loads(row["victors"]))}
               for row in rows]
    return render_template("archive_boknections.html", entries=entries, sort=sort,
                           date_from=date_from, date_to=date_to)


@app.get("/boknections-archive/<int:entry_id>")
def boknections_archive_entry(entry_id):
    row = db().execute(
        "SELECT id, puzzle, victors, post_id, cleared_at FROM boknections_archive WHERE id = ?",
        (entry_id,)).fetchone()
    if row is None:
        abort(404)
    victors = json.loads(row["victors"])
    existing = set()
    if victors:
        marks = ",".join("?" for _ in victors)
        existing = {r["username"] for r in db().execute(
            f"SELECT username FROM users WHERE username IN ({marks})", victors)}
    state, won = load_archive_progress("boknections", entry_id)
    puzzle = json.loads(row["puzzle"])
    puzzle["version"] = entry_id
    puzzle["post_id"] = row["post_id"]
    progress = {"attempts_used": state.get("attempts_used", 0),
                "locked": state.get("locked", []), "wild_found": state.get("wild_found", False),
                "solved": state.get("solved", False)}
    return render_template("archive_boknections_entry.html", entry=row,
                           boknections=boknections_board(puzzle, progress),
                           post_label=post_picker_label(row["post_id"]),
                           placement=state.get("placement"), archive_won=won, victors=victors,
                           existing_users=existing)


@app.get("/hidden-bok-archive")
def hidden_bok_archive():
    sort, date_from, date_to, where, order, params = archive_filter()
    rows = db().execute("SELECT a.id, a.cleared_at, a.victors FROM hidden_bok_archive a "
                        f"{where} ORDER BY {order}", params).fetchall()
    entries = [{"id": row["id"], "cleared_at": row["cleared_at"],
                "victor_count": len(json.loads(row["victors"]))}
               for row in rows]
    return render_template("archive_hidden_bok.html", entries=entries, sort=sort,
                           date_from=date_from, date_to=date_to)


@app.get("/hidden-bok-archive/<int:entry_id>")
def hidden_bok_archive_entry(entry_id):
    row = archive_puzzle("hidden-bok", entry_id)
    state, won = load_archive_progress("hidden-bok", entry_id)
    shape = hidden_bok_shape(row["answer"])
    victors = json.loads(row["victors"])
    existing = set()
    if victors:
        marks = ",".join("?" for _ in victors)
        existing = {r["username"] for r in db().execute(
            f"SELECT username FROM users WHERE username IN ({marks})", victors)}
    return render_template("archive_hidden_bok_entry.html", entry=row,
                           shape=shape, state=state,
                           cells=state.get("cells", hidden_bok_cells(state.get("answer", ""), shape)),
                           archive_won=won, victors=victors, existing_users=existing)


@app.post("/hidden-bok-archive/<int:entry_id>/check")
@login_required
def check_hidden_bok_archive(entry_id):
    row = archive_puzzle("hidden-bok", entry_id)
    cells, guess = submitted_hidden_bok_cells(hidden_bok_shape(row["answer"]))
    if len(guess) > 500:
        abort(400)
    solved = ((cells is None or all(cell for word in cells for cell in word))
              and hidden_bok_key(guess) == hidden_bok_key(row["answer"]))
    if not solved and cells is not None:
        cells = correct_hidden_bok_cells(cells, row["answer"])
        guess = validate_hidden_bok_cells(cells, hidden_bok_shape(row["answer"]))
    db().execute("BEGIN IMMEDIATE")
    state, won = load_archive_progress("hidden-bok", entry_id)
    state.update(answer=guess, solved=solved or state.get("solved", False))
    if cells is None:
        state.pop("cells", None)
    else:
        state["cells"] = cells
    save_archive_state("hidden-bok", entry_id, state, won or solved)
    db().commit()
    return jsonify(solved=solved, cells=cells)


@app.get("/admin/archive")
@admin_required
def admin_archive():
    rows = archive_rows("a.position, a.id")
    entries = [{"id": r["id"], "cleared_at": r["cleared_at"],
                "victors": "\n".join(json.loads(r["victors"])),
                "post_id": r["post_id"], "post_title": r["post_title"],
                "post_author": r["post_author"]} for r in rows]
    boknections_rows = db().execute(
        "SELECT a.id, a.puzzle, a.victors, a.cleared_at, a.position, a.post_id, "
        "p.title AS post_title, u.username AS post_author FROM boknections_archive a "
        "LEFT JOIN posts p ON p.id = a.post_id LEFT JOIN users u ON u.id = p.user_id "
        "ORDER BY a.position, a.id").fetchall()
    boknections_entries = [{
        "id": row["id"], "puzzle": json.loads(row["puzzle"]),
        "victors": "\n".join(json.loads(row["victors"])),
        "cleared_at": row["cleared_at"], "position": row["position"],
        "post_id": row["post_id"], "post_title": row["post_title"], "post_author": row["post_author"],
    } for row in boknections_rows]
    hidden_bok_entries = db().execute(
        "SELECT id, answer, cleared_at FROM hidden_bok_archive "
        "ORDER BY cleared_at DESC, id DESC").fetchall()
    return render_template("admin_archive.html", entries=entries,
                           boknections_entries=boknections_entries,
                           hidden_bok_entries=hidden_bok_entries)


@app.post("/admin/archive/add")
@admin_required
def admin_archive_add():
    raw_grid = request.form.get("grid", "")
    raw_clues = request.form.get("clues", "")
    raw_alternate = request.form.get("alternate_clues", "{}")
    if len(raw_grid) > 1000 or len(raw_clues) > 60000 or len(raw_alternate) > 60000:
        flash("The crossword grid or clues are too large.", "error")
        return redirect(url_for("admin_archive"))
    solution, clues, error = validate_crossword(raw_grid, raw_clues)
    alternate = None
    if not error:
        alternate, error = validate_alternate_clues(raw_alternate, clues)
    post_id, post_error = parse_post_id(request.form.get("post_id"))
    cleared = valid_date(request.form.get("cleared_date", ""))
    error = error or post_error
    if not error and request.form.get("cleared_date") and not cleared:
        error = "Enter a valid cleared date."
    if error:
        flash(error, "error")
        return redirect(url_for("admin_archive"))
    add_archive_entry(solution, clues, parse_victors(request.form.get("victors")),
                      post_id, f"{cleared} 12:00:00" if cleared else None, alternate)
    db().commit()
    flash("Bokword added to the archive.", "ok")
    return redirect(url_for("admin_archive"))


@app.post("/admin/archive/<int:entry_id>/update")
@admin_required
def admin_archive_update(entry_id):
    row = get_archive_entry(entry_id)
    post_id, error = parse_post_id(request.form.get("post_id"))
    cleared = valid_date(request.form.get("cleared_date", ""))
    if not error and not cleared:
        error = "Enter a valid cleared date."
    if error:
        flash(error, "error")
        return redirect(url_for("admin_archive"))
    cleared_at = row["cleared_at"]
    if cleared != cleared_at[:10]:
        cleared_at = f"{cleared} 12:00:00"
    db().execute(
        "UPDATE bokword_archive SET post_id = ?, victors = ?, cleared_at = ? "
        "WHERE id = ?",
        (post_id, json.dumps(parse_victors(request.form.get("victors")),
                             ensure_ascii=False), cleared_at, entry_id))
    db().commit()
    flash("Archive entry saved.", "ok")
    return redirect(url_for("admin_archive") + f"#entry-{entry_id}")


@app.post("/admin/archive/<int:entry_id>/delete")
@admin_required
def admin_archive_delete(entry_id):
    get_archive_entry(entry_id)
    db().execute("DELETE FROM archive_progress WHERE game = 'bokword' AND entry_id = ?", (entry_id,))
    db().execute("DELETE FROM bokword_archive WHERE id = ?", (entry_id,))
    db().commit()
    flash("Archive entry removed.", "ok")
    return redirect(url_for("admin_archive"))


@app.post("/admin/archive/<int:entry_id>/move")
@admin_required
def admin_archive_move(entry_id):
    get_archive_entry(entry_id)
    direction = request.form.get("direction")
    if direction not in ("up", "down"):
        abort(400)
    ids = [r["id"] for r in db().execute(
        "SELECT id FROM bokword_archive ORDER BY position, id")]
    index = ids.index(entry_id)
    swap = index - 1 if direction == "up" else index + 1
    if 0 <= swap < len(ids):
        ids[index], ids[swap] = ids[swap], ids[index]
    for position, archive_id in enumerate(ids):
        db().execute("UPDATE bokword_archive SET position = ? WHERE id = ?",
                     (position, archive_id))
    db().commit()
    return redirect(url_for("admin_archive") + f"#entry-{entry_id}")


@app.post("/admin/archive/boknections/add")
@admin_required
def admin_boknections_archive_add():
    puzzle, error = validate_boknections_form(request.form)
    post_id, post_error = parse_post_id(request.form.get("post_id"))
    error = error or post_error
    cleared = valid_date(request.form.get("cleared_date", ""))
    if not error and request.form.get("cleared_date") and not cleared:
        error = "Enter a valid cleared date."
    if error:
        flash(error, "error")
        return redirect(url_for("admin_archive", add="boknections", _anchor="add-boknections"))
    add_boknections_archive_entry(
        puzzle, parse_victors(request.form.get("victors")),
        f"{cleared} 12:00:00" if cleared else None, post_id)
    db().commit()
    flash("Boknections added to the archive.", "ok")
    return redirect(url_for("admin_archive", add="boknections", _anchor="add-boknections"))


@app.post("/admin/archive/hidden-bok/add")
@admin_required
def admin_hidden_bok_archive_add():
    answer, hint, error = validate_hidden_bok_form(request.form)
    cleared = valid_date(request.form.get("cleared_date", ""))
    if not error and request.form.get("cleared_date") and not cleared:
        error = "Enter a valid cleared date."
    if error:
        flash(error, "error")
        return redirect(url_for("admin_archive", add="hidden-bok", _anchor="add-hidden-bok"))
    add_hidden_bok_archive_entry(
        answer, hint, parse_victors(request.form.get("victors")),
        f"{cleared} 12:00:00" if cleared else None)
    db().commit()
    flash("Hidden Bok added to the archive.", "ok")
    return redirect(url_for("admin_archive", add="hidden-bok", _anchor="add-hidden-bok"))


@app.post("/admin/archive/hidden-bok/<int:entry_id>/delete")
@admin_required
def admin_hidden_bok_archive_delete(entry_id):
    db().execute("BEGIN IMMEDIATE")
    archive_puzzle("hidden-bok", entry_id)
    db().execute("DELETE FROM archive_progress WHERE game = 'hidden-bok' AND entry_id = ?", (entry_id,))
    db().execute("DELETE FROM hidden_bok_archive WHERE id = ?", (entry_id,))
    db().commit()
    flash("Hidden Bok removed from the archive.", "ok")
    return redirect(url_for("admin_archive"))


@app.post("/admin/archive/boknections/<int:entry_id>/update")
@admin_required
def admin_boknections_archive_update(entry_id):
    db().execute("BEGIN IMMEDIATE")
    row = db().execute(
        "SELECT cleared_at, puzzle FROM boknections_archive WHERE id = ?", (entry_id,)
    ).fetchone()
    if row is None:
        abort(404)
    puzzle, error = validate_boknections_form(request.form)
    post_id, post_error = parse_post_id(request.form.get("post_id"))
    error = error or post_error
    cleared = valid_date(request.form.get("cleared_date", ""))
    if not error and not cleared:
        error = "Enter a valid cleared date."
    if error:
        db().rollback()
        flash(error, "error")
        return redirect(url_for("admin_archive"))
    cleared_at = row["cleared_at"]
    if cleared != cleared_at[:10]:
        cleared_at = f"{cleared} 12:00:00"
    old_puzzle = json.loads(row["puzzle"])
    if "hint" in old_puzzle:
        puzzle["hint"] = old_puzzle["hint"]
    if old_puzzle != puzzle:
        remap_boknections_progress(old_puzzle, puzzle, entry_id=entry_id)
        db().execute("UPDATE boknections_state SET archive_id = NULL WHERE archive_id = ?", (entry_id,))
    db().execute(
        "UPDATE boknections_archive SET puzzle = ?, victors = ?, cleared_at = ?, post_id = ? "
        "WHERE id = ?",
        (json.dumps(puzzle, ensure_ascii=False, sort_keys=True),
         json.dumps(parse_victors(request.form.get("victors")),
                    ensure_ascii=False), cleared_at, post_id, entry_id))
    db().commit()
    flash("Boknections archive entry saved.", "ok")
    return redirect(url_for("admin_archive") + f"#boknections-entry-{entry_id}")


@app.post("/admin/archive/boknections/<int:entry_id>/delete")
@admin_required
def admin_boknections_archive_delete(entry_id):
    archive_puzzle("boknections", entry_id)
    db().execute("DELETE FROM archive_progress WHERE game = 'boknections' AND entry_id = ?", (entry_id,))
    db().execute("DELETE FROM boknections_archive WHERE id = ?", (entry_id,))
    db().commit()
    flash("Boknections removed from the archive.", "ok")
    return redirect(url_for("admin_archive"))


@app.post("/admin/archive/boknections/<int:entry_id>/move")
@admin_required
def admin_boknections_archive_move(entry_id):
    row = db().execute(
        "SELECT position FROM boknections_archive WHERE id = ?", (entry_id,)
    ).fetchone()
    if row is None:
        abort(404)
    direction = request.form.get("direction")
    if direction not in ("up", "down"):
        abort(400)
    ids = [r["id"] for r in db().execute(
        "SELECT id FROM boknections_archive ORDER BY position, id")]
    index = ids.index(entry_id)
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(ids):
        ids[index], ids[other] = ids[other], ids[index]
        for position, archive_id in enumerate(ids):
            db().execute("UPDATE boknections_archive SET position = ? WHERE id = ?",
                         (position, archive_id))
        db().commit()
    return redirect(url_for("admin_archive") + f"#boknections-entry-{entry_id}")


# ----------------------------------------------------------------------
# Errors
# ----------------------------------------------------------------------

@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(429)
def error_page(err):
    messages = {404: "We could not find that page."}
    message = getattr(err, "description", None)
    if err.code == 404 or not message:
        message = messages.get(err.code, "Something went wrong.")
    return render_template("error.html", code=err.code, message=message), err.code


# ----------------------------------------------------------------------
# Command line tools
# ----------------------------------------------------------------------

@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin(username, password):
    """Create an admin account (or make an existing user an admin)."""
    if not USERNAME_RE.match(username):
        raise click.ClickException("Usernames are 3-24 letters, numbers or underscores.")
    if len(password) < 8:
        raise click.ClickException("Passwords need at least 8 characters.")
    conn = sqlite3.connect(DB_PATH)
    existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if existing:
        conn.execute("UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?",
                     (generate_password_hash(password), existing[0]))
        click.echo(f"{username} is now an admin and the password was updated.")
    else:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (username, generate_password_hash(password)))
        click.echo(f"Admin account {username} created.")
    conn.commit()
    conn.close()


@app.cli.command("seed-demo")
def seed_demo():
    """Fill the database with demo users and posts (for trying things out)."""
    import random
    random.seed(7)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    pw = generate_password_hash("demo-password")
    names = ["admin", "mara", "jonas", "priya", "tomas"]
    for i, name in enumerate(names):
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (name, pw, 1 if name == "admin" else 0))
    ids = {n: conn.execute("SELECT id FROM users WHERE username = ?", (n,)).fetchone()[0]
           for n in names}
    topics = [
        ("Why I stopped fighting my build tools", "mara"),
        ("A beginner's guide to reading a stack trace", "jonas"),
        ("Notes from a week of offline-first coding", "priya"),
        ("What a hash table really costs", "tomas"),
        ("The case for boring technology", "mara"),
        ("Debugging a race condition at 2 a.m.", "jonas"),
        ("Small habits that made my code reviews better", "priya"),
        ("How I organize a growing side project", "tomas"),
        ("Learning functional programming the slow way", "mara"),
        ("Parsing ASCII maps for fun", "jonas"),
        ("Welcome to Boki.blog", "admin"),
        ("Three lessons from teaching a study group", "admin"),
    ]
    body = ("This is demo text for a sample post.\n\nIt has a few paragraphs so you can "
            "see how longer writing looks on the page. Replace it by writing your own.\n\n"
            "Posts are plain text. A blank line starts a new paragraph.")
    post_ids = []
    for i, (title, author) in enumerate(topics):
        days_ago = len(topics) - i
        cur = conn.execute(
            "INSERT INTO posts (user_id, title, body, created_at) "
            "VALUES (?, ?, ?, datetime('now', ?))",
            (ids[author], title, body, f"-{days_ago} days"))
        post_ids.append(cur.lastrowid)
    for pid in post_ids:
        for name in random.sample(names, random.randint(0, len(names))):
            conn.execute(
                "INSERT OR IGNORE INTO likes (user_id, post_id, created_at) "
                "VALUES (?, ?, datetime('now', ?))",
                (ids[name], pid, f"-{random.randint(0, 9)} days"))
    conn.execute("INSERT OR REPLACE INTO settings VALUES ('featured_post_id', ?)",
                 (str(post_ids[4]),))
    conn.commit()
    conn.close()
    click.echo("Demo data added. Log in as any of "
               f"{', '.join(names)} with the password: demo-password")


if __name__ == "__main__":
    app.run(debug=False)