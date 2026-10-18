#!/usr/bin/env python3
"""LifeOS deterministic state helpers (SQLite). Europe/Paris dates."""

from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
import re
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Paris")
NOTE_TYPES = ("insight", "moment", "line", "decision", "seed")
CONFIRM_PHRASES = {"同意", "確認", "确认", "approve", "ok", "對", "对", "yes", "y"}


def lifeos_root() -> Path:
    env = os.environ.get("LIFEOS_ROOT")
    if env:
        return Path(env).expanduser()
    # Resolve from this installed script, not the gateway's default profile.
    return Path(__file__).resolve().parent.parent


def db_path() -> Path:
    return lifeos_root() / "db" / "lifeos.db"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS journal_entries (
            id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            date TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            meta_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            priority INTEGER DEFAULT 0,
            due_at TEXT,
            project TEXT,
            source TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS daily_state (
            date TEXT PRIMARY KEY,
            morning_brief_sent_at TEXT,
            last_user_message_at TEXT,
            nudge_count INTEGER DEFAULT 0,
            evening_review_done INTEGER DEFAULT 0,
            summary TEXT
        );

        CREATE TABLE IF NOT EXISTS inbox_events (
            id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            source TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            processed INTEGER DEFAULT 0,
            classification TEXT,
            linked_task_id TEXT
        );

        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            type TEXT NOT NULL,
            title TEXT,
            content TEXT NOT NULL,
            importance INTEGER DEFAULT 0,
            source_event_id TEXT
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
        USING fts5(title, content, content='memories', content_rowid='id');

        CREATE TABLE IF NOT EXISTS pending_actions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            summary TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            approved_at TEXT,
            executed_at TEXT,
            result_json TEXT
        );

        CREATE TABLE IF NOT EXISTS pending_notes (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            status TEXT NOT NULL,
            proposals_json TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            source_event_id TEXT
        );
        """
    )
    conn.commit()


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def ensure_daily(conn: sqlite3.Connection, day: str | None = None) -> str:
    day = day or today_str()
    conn.execute(
        "INSERT OR IGNORE INTO daily_state(date, nudge_count, evening_review_done) VALUES (?, 0, 0)",
        (day,),
    )
    conn.commit()
    return day


def get_daily_state(conn: sqlite3.Connection, day: str | None = None) -> dict:
    day = ensure_daily(conn, day)
    row = conn.execute("SELECT * FROM daily_state WHERE date = ?", (day,)).fetchone()
    return dict(row)


def record_user_message(conn: sqlite3.Connection, text: str, source: str = "whatsapp") -> dict:
    day = ensure_daily(conn)
    ts = now_iso()
    event_id = f"evt-{uuid.uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO inbox_events(id, timestamp, source, raw_text, processed) VALUES (?, ?, ?, ?, 0)",
        (event_id, ts, source, text),
    )
    conn.execute(
        "UPDATE daily_state SET last_user_message_at = ? WHERE date = ?",
        (ts, day),
    )
    conn.commit()
    return {"event_id": event_id, "date": day, "last_user_message_at": ts}


def mark_morning_sent(conn: sqlite3.Connection) -> dict:
    day = ensure_daily(conn)
    ts = now_iso()
    conn.execute(
        "UPDATE daily_state SET morning_brief_sent_at = ? WHERE date = ?",
        (ts, day),
    )
    conn.commit()
    return {"date": day, "morning_brief_sent_at": ts}


def should_nudge(conn: sqlite3.Connection) -> dict:
    state = get_daily_state(conn)
    ok = (
        state.get("morning_brief_sent_at") is not None
        and state.get("last_user_message_at") is None
        and int(state.get("nudge_count") or 0) < 1
    )
    archive_db = lifeos_root() / "archive" / "whatsapp" / "archive.db"
    if archive_db.exists():
        with closing(sqlite3.connect(archive_db.resolve().as_uri() + "?mode=ro", uri=True)) as archive:
            replied = archive.execute("SELECT 1 FROM messages WHERE day=? LIMIT 1", (today_str(),)).fetchone()
        if replied:
            ok = False
    return {"should_nudge": ok, "state": state}


def increment_nudge(conn: sqlite3.Connection) -> dict:
    day = ensure_daily(conn)
    conn.execute(
        "UPDATE daily_state SET nudge_count = nudge_count + 1 WHERE date = ?",
        (day,),
    )
    conn.commit()
    return get_daily_state(conn, day)


def journal_path(day: str | None = None) -> Path:
    day = day or today_str()
    y, m, _ = day.split("-")
    path = lifeos_root() / "journal" / y / m / f"{day}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def append_journal(conn: sqlite3.Connection, text: str, meta: dict | None = None) -> dict:
    day = ensure_daily(conn)
    meta = meta or {}
    entry_id = f"journal-{uuid.uuid4().hex}"
    # Commit first: even an export failure must not lose the user's words.
    conn.execute(
        "INSERT INTO journal_entries VALUES (?, ?, ?, ?, ?)",
        (entry_id, now_iso(), day, text, json.dumps(meta, ensure_ascii=False)),
    )
    conn.commit()
    path = journal_path(day)
    ts = datetime.now(TZ).strftime("%H:%M")
    lines = [f"## {ts} capture", f"- note: {text.strip()}"]
    for key in ("completed", "activity", "tomorrow_intentions", "blockers"):
        vals = meta.get(key) or []
        if isinstance(vals, str):
            vals = [vals]
        for v in vals:
            lines.append(f"- {key}: {v}")
    if meta.get("energy") is not None:
        lines.append(f"- energy: {meta['energy']}")
    block = "\n".join(lines) + "\n\n"
    with path.open("a", encoding="utf-8") as f:
        if f.tell() == 0:
            f.write(f"# Journal {day}\n\n")
        f.write(f"<!-- {entry_id} -->\n{block}")
        f.flush()
        os.fsync(f.fileno())
    return {"ok": True, "entry_id": entry_id, "date": day, "path": str(path)}


def slugify(title: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff\-]+", "-", title.strip(), flags=re.UNICODE)
    s = re.sub(r"-+", "-", s).strip("-").lower()
    return (s or "note")[:40]


def propose_notes(conn: sqlite3.Connection, raw_text: str, proposals: list[dict], source_event_id: str | None = None) -> dict:
    note_id = f"NOTE-{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    # 30 min expiry
    from datetime import timedelta

    expires = (datetime.now(TZ) + timedelta(minutes=30)).isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO pending_notes(id, created_at, expires_at, status, proposals_json, raw_text, source_event_id)
           VALUES (?, ?, ?, 'PENDING', ?, ?, ?)""",
        (note_id, ts, expires, json.dumps(proposals, ensure_ascii=False), raw_text, source_event_id),
    )
    conn.commit()
    return {"id": note_id, "expires_at": expires, "proposals": proposals}


def get_pending_note(conn: sqlite3.Connection, note_id: str | None = None) -> dict | None:
    if note_id:
        row = conn.execute("SELECT * FROM pending_notes WHERE id = ?", (note_id,)).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM pending_notes WHERE status = 'PENDING' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    if not row:
        return None
    data = dict(row)
    data["proposals"] = json.loads(data["proposals_json"])
    return data


def capture_note(conn: sqlite3.Connection, note_type: str, title: str, body: str, tags: list[str] | None = None) -> dict:
    if note_type not in NOTE_TYPES:
        raise ValueError(f"invalid note type: {note_type}")
    day = today_str()
    ts = now_iso()
    note_dir = lifeos_root() / "notes" / note_type
    note_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{day}-{slugify(title)}.md"
    path = note_dir / fname
    n = 2
    while path.exists():
        path = note_dir / f"{day}-{slugify(title)}-{n}.md"
        n += 1
    tag_line = ", ".join(tags or [])
    content = (
        f"---\ntype: {note_type}\ntitle: {title}\ncaptured_at: {ts}\ntags: [{tag_line}]\n---\n\n{body.strip()}\n"
    )
    path.write_text(content, encoding="utf-8")
    cur = conn.execute(
        "INSERT INTO memories(timestamp, type, title, content, importance) VALUES (?, ?, ?, ?, 1)",
        (ts, note_type, title, body.strip()),
    )
    mem_id = cur.lastrowid
    conn.execute(
        "INSERT INTO memories_fts(rowid, title, content) VALUES (?, ?, ?)",
        (mem_id, title, body.strip()),
    )
    conn.commit()
    return {"path": str(path), "type": note_type, "title": title, "memory_id": mem_id}


def confirm_notes(conn: sqlite3.Connection, note_id: str | None, overrides: dict[int, str | None] | None = None) -> dict:
    pending = get_pending_note(conn, note_id)
    if not pending:
        return {"ok": False, "error": "no pending notes"}
    if pending["status"] != "PENDING":
        return {"ok": False, "error": f"status={pending['status']}"}
    if pending.get("expires_at") and datetime.fromisoformat(pending["expires_at"]) < datetime.now(TZ):
        conn.execute("UPDATE pending_notes SET status='EXPIRED' WHERE id=?", (pending["id"],))
        conn.commit()
        return {"ok": False, "error": "proposal expired; original text is still retained"}
    overrides = overrides or {}
    written = []
    for i, prop in enumerate(pending["proposals"], start=1):
        action = overrides.get(i, "keep")
        if action is None or action == "drop":
            continue
        ntype = action if action in NOTE_TYPES else prop.get("type")
        title = prop.get("title") or "untitled"
        body = prop.get("body") or pending["raw_text"]
        written.append(capture_note(conn, ntype, title, body, prop.get("tags")))
    conn.execute(
        "UPDATE pending_notes SET status = 'APPROVED' WHERE id = ?",
        (pending["id"],),
    )
    conn.commit()
    return {"ok": True, "id": pending["id"], "written": written}


def parse_confirm_text(text: str) -> dict:
    """Parse user confirmation reply into action."""
    t = text.strip()
    low = t.lower()
    if low in CONFIRM_PHRASES or t in CONFIRM_PHRASES:
        return {"action": "approve_all"}
    if "全當日記" in t or "全当日记" in t:
        return {"action": "journal_only"}
    overrides: dict[int, str | None] = {}
    for m in re.finditer(r"(\d+)\s*改\s*(\w+)", t):
        idx = int(m.group(1))
        typ = m.group(2).lower()
        if typ in NOTE_TYPES:
            overrides[idx] = typ
    for m in re.finditer(r"(?:不要|刪|删)\s*(\d+)", t):
        overrides[int(m.group(1))] = None
    if overrides:
        return {"action": "approve_partial", "overrides": overrides}
    return {"action": "unknown"}


def open_tasks(conn: sqlite3.Connection, limit: int = 10) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE status NOT IN ('done','cancelled') ORDER BY priority DESC, updated_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def cmd_init(_: argparse.Namespace) -> int:
    with closing(connect()) as conn, conn:
        init_db(conn)
    root = lifeos_root()
    for sub in ("journal", "notes", "audit", "cache/google", "config"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    print(json.dumps({"ok": True, "root": str(root), "db": str(db_path())}, ensure_ascii=False))
    return 0


def cmd_json(fn):
    def wrapper(args: argparse.Namespace) -> int:
        with closing(connect()) as conn, conn:
            init_db(conn)
            result = fn(conn, args)
        print(json.dumps(result, ensure_ascii=False, indent=2 if getattr(args, "pretty", False) else None))
        return 0

    return wrapper


@cmd_json
def cmd_daily(conn, _args):
    return get_daily_state(conn)


@cmd_json
def cmd_record(conn, args):
    return record_user_message(conn, args.text, args.source)


@cmd_json
def cmd_should_nudge(conn, _args):
    return should_nudge(conn)


@cmd_json
def cmd_mark_morning(conn, _args):
    return mark_morning_sent(conn)


@cmd_json
def cmd_nudge_inc(conn, _args):
    return increment_nudge(conn)


@cmd_json
def cmd_append_journal(conn, args):
    meta = {}
    if args.meta_json:
        meta = json.loads(args.meta_json)
    return append_journal(conn, args.text, meta)


@cmd_json
def cmd_propose(conn, args):
    proposals = json.loads(args.proposals_json)
    return propose_notes(conn, args.raw_text, proposals, args.source_event_id)


@cmd_json
def cmd_pending(conn, args):
    row = get_pending_note(conn, args.id)
    return row or {"ok": False, "error": "not found"}


@cmd_json
def cmd_confirm(conn, args):
    parsed = parse_confirm_text(args.text) if args.text else {"action": "approve_all"}
    if parsed["action"] == "journal_only":
        pending = get_pending_note(conn, args.id)
        if not pending:
            return {"ok": False, "error": "no pending"}
        j = append_journal(conn, pending["raw_text"])
        conn.execute("UPDATE pending_notes SET status = 'JOURNAL_ONLY' WHERE id = ?", (pending["id"],))
        conn.commit()
        return {"ok": True, "action": "journal_only", "journal": j}
    if parsed["action"] == "unknown" and not args.force:
        return {"ok": False, "error": "unrecognized confirmation", "parsed": parsed}
    overrides = parsed.get("overrides") if parsed.get("action") == "approve_partial" else None
    return confirm_notes(conn, args.id, overrides)


@cmd_json
def cmd_capture(conn, args):
    return capture_note(conn, args.type, args.title, args.body)


@cmd_json
def cmd_tasks(conn, args):
    return {"tasks": open_tasks(conn, args.limit)}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LifeOS state CLI")
    p.add_argument("--pretty", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init").set_defaults(func=cmd_init)

    s = sub.add_parser("daily")
    s.set_defaults(func=cmd_daily)

    s = sub.add_parser("record-user-message")
    s.add_argument("text")
    s.add_argument("--source", default="whatsapp")
    s.set_defaults(func=cmd_record)

    sub.add_parser("should-nudge").set_defaults(func=cmd_should_nudge)
    sub.add_parser("mark-morning-sent").set_defaults(func=cmd_mark_morning)
    sub.add_parser("increment-nudge").set_defaults(func=cmd_nudge_inc)

    s = sub.add_parser("append-journal")
    s.add_argument("text")
    s.add_argument("--meta-json", default="")
    s.set_defaults(func=cmd_append_journal)

    s = sub.add_parser("propose-notes")
    s.add_argument("raw_text")
    s.add_argument("proposals_json")
    s.add_argument("--source-event-id", default=None)
    s.set_defaults(func=cmd_propose)

    s = sub.add_parser("pending-notes")
    s.add_argument("--id", default=None)
    s.set_defaults(func=cmd_pending)

    s = sub.add_parser("confirm-notes")
    s.add_argument("--id", default=None)
    s.add_argument("--text", default="同意")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_confirm)

    s = sub.add_parser("capture-note")
    s.add_argument("type", choices=NOTE_TYPES)
    s.add_argument("title")
    s.add_argument("body")
    s.set_defaults(func=cmd_capture)

    s = sub.add_parser("tasks")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_tasks)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
