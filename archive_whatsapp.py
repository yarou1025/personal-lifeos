#!/usr/bin/env python3
"""Archive LifeOS's persisted WhatsApp user messages without asking an LLM.

SQLite is authoritative; Markdown exports are replaceable, atomic views.
Never changes Hermes history, existing diaries, or assistant messages.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import logging
import os
from pathlib import Path
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Paris")
LOG = logging.getLogger("lifeos.archive")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def sync(source: Path, root: Path, chat_id: str) -> dict:
    """Recover complete user text, including historical/compacted user rows.

    Message IDs, not text hashes, deduplicate retries: identical messages sent
    twice are both retained. A failed export is retried on the next pass.
    """
    if not source.is_file():
        raise FileNotFoundError("Hermes source database is not available")
    archive = root / "archive" / "whatsapp"
    archive.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(archive / "archive.db", timeout=30)) as target:
        target.execute("PRAGMA synchronous=FULL")
        target.executescript("""
            CREATE TABLE IF NOT EXISTS messages (
                source_id INTEGER PRIMARY KEY,
                session_id TEXT NOT NULL,
                timestamp REAL NOT NULL,
                day TEXT NOT NULL,
                content TEXT NOT NULL,
                platform_message_id TEXT
            );
            CREATE TABLE IF NOT EXISTS dirty_days (day TEXT PRIMARY KEY);
        """)
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as src:
            rows = src.execute("""
                SELECT m.id, m.session_id, m.timestamp, m.content, m.platform_message_id
                FROM messages m JOIN sessions s ON s.id=m.session_id
                WHERE s.source='whatsapp' AND s.chat_id=?
                  AND (s.profile_name='lifeos' OR s.profile_name IS NULL)
                  AND m.role='user' AND m.content IS NOT NULL AND m.content!=''
                ORDER BY m.id
            """, (chat_id,)).fetchall()
        inserted = 0
        with target:
            for ident, session, stamp, content, platform_id in rows:
                if not isinstance(content, str) or stamp is None:
                    continue
                day = datetime.fromtimestamp(stamp, TZ).date().isoformat()
                old = target.execute("SELECT day,content FROM messages WHERE source_id=?", (ident,)).fetchone()
                if old and old == (day, content):
                    continue
                target.execute("""INSERT INTO messages VALUES (?,?,?,?,?,?)
                    ON CONFLICT(source_id) DO UPDATE SET timestamp=excluded.timestamp,
                    day=excluded.day, content=excluded.content""",
                    (ident, session, stamp, day, content, platform_id))
                target.execute("INSERT OR IGNORE INTO dirty_days VALUES (?)", (day,))
                if old:
                    target.execute("INSERT OR IGNORE INTO dirty_days VALUES (?)", (old[0],))
                else:
                    inserted += 1
        # Commit the source text BEFORE exporting. Dirty flags survive crashes.
        days = [r[0] for r in target.execute("SELECT day FROM dirty_days")]
        for day in days:
            entries = target.execute("SELECT source_id,timestamp,content FROM messages WHERE day=? ORDER BY timestamp,source_id", (day,)).fetchall()
            parts = [f"# WhatsApp original messages — {day}\n\n",
                     "Raw user messages, not an AI-written diary. Europe/Paris.\n\n"]
            for ident, stamp, text in entries:
                clock = datetime.fromtimestamp(stamp, TZ).isoformat(timespec="seconds")
                parts.append(f"## {clock} · source {ident}\n\n{text}\n\n")
            atomic_write(archive / day[:4] / day[5:7] / f"{day}.md", "".join(parts))
            with target:
                target.execute("DELETE FROM dirty_days WHERE day=?", (day,))
        total = target.execute("SELECT count(*) FROM messages").fetchone()[0]
        result = {"ok": True, "inserted": inserted, "total": total, "exported_days": len(days),
                  "last_success_at": datetime.now(TZ).isoformat(timespec="seconds")}
        atomic_write(archive / "status.json", json.dumps(result, indent=2) + "\n")
        return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path(os.environ.get("HERMES_SOURCE_DB", "/source/state.db")))
    p.add_argument("--root", type=Path, default=Path(os.environ.get("LIFEOS_ROOT", "/lifeos")))
    p.add_argument("--chat-id", default=os.environ.get("LIFEOS_CHAT_ID"))
    p.add_argument("--watch", action="store_true")
    p.add_argument("--interval", type=float, default=5)
    args = p.parse_args()
    if not args.chat_id:
        p.error("--chat-id or LIFEOS_CHAT_ID is required")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        try:
            result = sync(args.source, args.root, args.chat_id)
            if result["inserted"] or not args.watch:
                LOG.info("Archive status: %s", json.dumps(result))
        except Exception:
            LOG.exception("Archive failed; source history is unchanged; will retry")
            if not args.watch:
                raise
        if not args.watch:
            break
        time.sleep(max(args.interval, 1))


if __name__ == "__main__":
    main()
