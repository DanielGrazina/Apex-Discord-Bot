import asyncio
import sqlite3
from datetime import datetime, timedelta
from config import DB_PATH


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db_sync() -> None:
    conn = _connect()
    c = conn.cursor()

    c.execute(
        """CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            author_id INTEGER NOT NULL,
            author_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            edited_at TEXT,
            attachment_url TEXT,
            message_id INTEGER,
            category TEXT DEFAULT 'General',
            pinned INTEGER DEFAULT 0
        )"""
    )

    c.execute(
        """CREATE TABLE IF NOT EXISTS agenda (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            author_id INTEGER NOT NULL,
            author_name TEXT NOT NULL,
            event_date TEXT NOT NULL,
            reminder_minutes INTEGER DEFAULT 30,
            completed INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            notified INTEGER DEFAULT 0
        )"""
    )

    conn.commit()
    conn.close()


async def init_db() -> None:
    await asyncio.to_thread(_init_db_sync)


# --- Notes ---

def _add_note_sync(
    title: str,
    content: str,
    author_id: int,
    author_name: str,
    attachment_url: str | None = None,
    category: str = "General",
) -> int:
    conn = _connect()
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    c.execute(
        """INSERT INTO notes (title, content, author_id, author_name, created_at, attachment_url, category)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (title, content, author_id, author_name, now, attachment_url, category),
    )
    note_id = c.lastrowid
    conn.commit()
    conn.close()
    return note_id


async def add_note(
    title: str,
    content: str,
    author_id: int,
    author_name: str,
    attachment_url: str | None = None,
    category: str = "General",
) -> int:
    return await asyncio.to_thread(
        _add_note_sync, title, content, author_id, author_name, attachment_url, category
    )


def _update_note_message_id_sync(note_id: int, message_id: int) -> None:
    conn = _connect()
    conn.execute("UPDATE notes SET message_id = ? WHERE id = ?", (message_id, note_id))
    conn.commit()
    conn.close()


async def update_note_message_id(note_id: int, message_id: int) -> None:
    await asyncio.to_thread(_update_note_message_id_sync, note_id, message_id)


def _get_notes_sync(limit: int = 10, offset: int = 0) -> tuple[list[dict], int]:
    conn = _connect()
    c = conn.cursor()
    c.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))
    rows = [dict(r) for r in c.fetchall()]
    total = c.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
    conn.close()
    return rows, total


async def get_notes(limit: int = 10, offset: int = 0) -> tuple[list[dict], int]:
    return await asyncio.to_thread(_get_notes_sync, limit, offset)


def _get_note_sync(note_id: int) -> dict | None:
    conn = _connect()
    row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


async def get_note(note_id: int) -> dict | None:
    return await asyncio.to_thread(_get_note_sync, note_id)


def _delete_note_sync(note_id: int) -> bool:
    conn = _connect()
    c = conn.cursor()
    c.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    affected = c.rowcount
    conn.commit()
    conn.close()
    return affected > 0


async def delete_note(note_id: int) -> bool:
    return await asyncio.to_thread(_delete_note_sync, note_id)


def _search_notes_sync(query: str) -> list[dict]:
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM notes WHERE title LIKE ? OR content LIKE ? ORDER BY id DESC LIMIT 20",
        (f"%{query}%", f"%{query}%"),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


async def search_notes(query: str) -> list[dict]:
    return await asyncio.to_thread(_search_notes_sync, query)


def _edit_note_sync(
    note_id: int, new_content: str | None = None, new_title: str | None = None
) -> bool:
    conn = _connect()
    c = conn.cursor()
    note = c.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if not note:
        conn.close()
        return False

    title = new_title if new_title else note["title"]
    content = new_content if new_content else note["content"]
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    c.execute(
        "UPDATE notes SET title = ?, content = ?, edited_at = ? WHERE id = ?",
        (title, content, now, note_id),
    )
    affected = c.rowcount
    conn.commit()
    conn.close()
    return affected > 0


async def edit_note(
    note_id: int, new_content: str | None = None, new_title: str | None = None
) -> bool:
    return await asyncio.to_thread(_edit_note_sync, note_id, new_content, new_title)


def _get_notes_by_category_sync(category: str, limit: int = 20) -> list[dict]:
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM notes WHERE category = ? ORDER BY id DESC LIMIT ?",
        (category, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


async def get_notes_by_category(category: str, limit: int = 20) -> list[dict]:
    return await asyncio.to_thread(_get_notes_by_category_sync, category, limit)


def _toggle_note_pin_sync(note_id: int) -> bool | None:
    conn = _connect()
    c = conn.cursor()
    note = c.execute("SELECT pinned FROM notes WHERE id = ?", (note_id,)).fetchone()
    if not note:
        conn.close()
        return None
    new_pin = 0 if note["pinned"] else 1
    c.execute("UPDATE notes SET pinned = ? WHERE id = ?", (new_pin, note_id))
    conn.commit()
    conn.close()
    return bool(new_pin)


async def toggle_note_pin(note_id: int) -> bool | None:
    return await asyncio.to_thread(_toggle_note_pin_sync, note_id)


# --- Agenda ---

def _add_event_sync(
    title: str,
    description: str | None,
    author_id: int,
    author_name: str,
    event_date: str,
    reminder_minutes: int = 30,
) -> int:
    conn = _connect()
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    c.execute(
        """INSERT INTO agenda (title, description, author_id, author_name, event_date, reminder_minutes, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (title, description, author_id, author_name, event_date, reminder_minutes, now),
    )
    event_id = c.lastrowid
    conn.commit()
    conn.close()
    return event_id


async def add_event(
    title: str,
    description: str | None,
    author_id: int,
    author_name: str,
    event_date: str,
    reminder_minutes: int = 30,
) -> int:
    return await asyncio.to_thread(
        _add_event_sync, title, description, author_id, author_name, event_date, reminder_minutes
    )


def _get_events_sync(
    limit: int = 10, offset: int = 0, future_only: bool = True
) -> tuple[list[dict], int]:
    conn = _connect()
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%dT%H:%M")
    if future_only:
        rows = c.execute(
            "SELECT * FROM agenda WHERE event_date >= ? AND completed = 0 ORDER BY event_date ASC LIMIT ? OFFSET ?",
            (now, limit, offset),
        ).fetchall()
        total = c.execute(
            "SELECT COUNT(*) FROM agenda WHERE event_date >= ? AND completed = 0",
            (now,),
        ).fetchone()[0]
    else:
        rows = c.execute(
            "SELECT * FROM agenda ORDER BY event_date DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        total = c.execute("SELECT COUNT(*) FROM agenda").fetchone()[0]
    conn.close()
    return [dict(r) for r in rows], total


async def get_events(
    limit: int = 10, offset: int = 0, future_only: bool = True
) -> tuple[list[dict], int]:
    return await asyncio.to_thread(_get_events_sync, limit, offset, future_only)


def _get_events_by_day_sync(date_prefix: str) -> list[dict]:
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM agenda WHERE event_date LIKE ? AND completed = 0 ORDER BY event_date ASC",
        (f"{date_prefix}%",),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


async def get_events_by_day(date_prefix: str) -> list[dict]:
    return await asyncio.to_thread(_get_events_by_day_sync, date_prefix)


def _get_events_by_range_sync(start_iso: str, end_iso: str) -> list[dict]:
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM agenda WHERE event_date >= ? AND event_date <= ? AND completed = 0 ORDER BY event_date ASC",
        (start_iso, end_iso),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


async def get_events_by_range(start_iso: str, end_iso: str) -> list[dict]:
    return await asyncio.to_thread(_get_events_by_range_sync, start_iso, end_iso)


def _get_event_sync(event_id: int) -> dict | None:
    conn = _connect()
    row = conn.execute("SELECT * FROM agenda WHERE id = ?", (event_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


async def get_event(event_id: int) -> dict | None:
    return await asyncio.to_thread(_get_event_sync, event_id)


def _delete_event_sync(event_id: int) -> bool:
    conn = _connect()
    c = conn.cursor()
    c.execute("DELETE FROM agenda WHERE id = ?", (event_id,))
    affected = c.rowcount
    conn.commit()
    conn.close()
    return affected > 0


async def delete_event(event_id: int) -> bool:
    return await asyncio.to_thread(_delete_event_sync, event_id)


def _complete_event_sync(event_id: int) -> bool:
    conn = _connect()
    c = conn.cursor()
    c.execute("UPDATE agenda SET completed = 1 WHERE id = ?", (event_id,))
    affected = c.rowcount
    conn.commit()
    conn.close()
    return affected > 0


async def complete_event(event_id: int) -> bool:
    return await asyncio.to_thread(_complete_event_sync, event_id)


def _get_due_reminders_sync() -> list[dict]:
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM agenda WHERE completed = 0 AND notified = 0"
    ).fetchall()
    conn.close()

    now = datetime.now()
    due = []
    for row in rows:
        try:
            event_dt = datetime.strptime(row["event_date"], "%Y-%m-%dT%H:%M")
            reminder_dt = event_dt - timedelta(minutes=row["reminder_minutes"])
            diff = (reminder_dt - now).total_seconds()
            if -45 <= diff <= 45:
                due.append(dict(row))
        except (ValueError, KeyError):
            continue
    return due


async def get_due_reminders() -> list[dict]:
    return await asyncio.to_thread(_get_due_reminders_sync)


def _mark_notified_sync(event_id: int) -> None:
    conn = _connect()
    conn.execute("UPDATE agenda SET notified = 1 WHERE id = ?", (event_id,))
    conn.commit()
    conn.close()


async def mark_notified(event_id: int) -> None:
    await asyncio.to_thread(_mark_notified_sync, event_id)
