"""User accounts stored in a small SQLite database file (data/app.db).

Passwords are never stored. We store only a one-way "hash" made by Werkzeug:
the same password always gives a matching hash, but the hash cannot be turned back into the password.
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class UsernameTakenError(Exception):
    pass


@contextmanager
def connect(path):
    """Open the database, save changes if all went well, and always close it.

    (A plain "with sqlite3.connect(...)" saves changes but does NOT close the file,
    which keeps it locked on Windows.)
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:  # commit on success, roll back on error
            yield conn
    finally:
        conn.close()


def init_db(path):
    with connect(path) as conn:
        conn.executescript(SCHEMA)


def create_user(path, username, password):
    password_hash = generate_password_hash(password)  # scrypt with a random salt
    try:
        with connect(path) as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)", (username, password_hash)
            )
            return cur.lastrowid
    except sqlite3.IntegrityError as exc:
        raise UsernameTakenError(username) from exc


def check_login(path, username, password):
    """Return the user's id if the username and password match, otherwise None."""
    with connect(path) as conn:
        row = conn.execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row and check_password_hash(row["password_hash"], password):
        return row["id"]
    return None


def get_username(path, user_id):
    with connect(path) as conn:
        row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    return row["username"] if row else None
