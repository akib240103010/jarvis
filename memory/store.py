from datetime import datetime
import sqlite3

from config import DB_PATH


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the SQLite tables for facts, notes, and reminders if missing."""
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS facts (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message TEXT NOT NULL,
                remind_at TEXT NOT NULL,
                notified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )


# --- Long-Term Memory Facts ---

def save_fact(key: str, value: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_key = key.strip().lower()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO facts (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (clean_key, value.strip(), now),
        )


def delete_fact(key: str) -> bool:
    clean_key = key.strip().lower()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM facts WHERE key = ?", (clean_key,))
        return cur.rowcount > 0


def get_fact(key: str) -> str | None:
    clean_key = key.strip().lower()
    with _connect() as conn:
        row = conn.execute(
            "SELECT value FROM facts WHERE key = ?", (clean_key,)
        ).fetchone()
        return str(row["value"]) if row else None


def get_all_facts() -> dict[str, str]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT key, value FROM facts ORDER BY key ASC"
        ).fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}


# --- Notes ---

def create_note(title: str, content: str) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO notes (title, content, created_at) VALUES (?, ?, ?)",
            (title.strip(), content.strip(), now),
        )
        return int(cur.lastrowid)


def search_notes(query: str = "") -> list[dict]:
    cleaned = query.strip().lower()
    with _connect() as conn:
        if cleaned:
            pattern = f"%{cleaned}%"
            rows = conn.execute(
                """
                SELECT id, title, content, created_at
                FROM notes
                WHERE LOWER(title) LIKE ? OR LOWER(content) LIKE ?
                ORDER BY id DESC
                LIMIT 15
                """,
                (pattern, pattern),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, title, content, created_at
                FROM notes
                ORDER BY id DESC
                LIMIT 15
                """
            ).fetchall()
        return [dict(r) for r in rows]


def remove_note(note_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        return cur.rowcount > 0


# --- Reminders ---

def create_reminder(message: str, remind_at_iso: str) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO reminders (message, remind_at, notified, created_at)
            VALUES (?, ?, 0, ?)
            """,
            (message.strip(), remind_at_iso, now),
        )
        return int(cur.lastrowid)


def get_pending_reminders() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, message, remind_at
            FROM reminders
            WHERE notified = 0
            ORDER BY remind_at ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def pop_due_reminders() -> list[dict]:
    """Return all due reminders and mark them notified in one transaction."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, message, remind_at
            FROM reminders
            WHERE notified = 0 AND remind_at <= ?
            ORDER BY remind_at ASC
            """,
            (now,),
        ).fetchall()

        if not rows:
            return []

        ids = [r["id"] for r in rows]
        placeholders = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE reminders SET notified = 1 WHERE id IN ({placeholders})",
            ids,
        )
        return [dict(r) for r in rows]


def remove_reminder(reminder_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        return cur.rowcount > 0


# Ensure tables exist whenever this module is imported
init_db()