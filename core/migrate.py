"""Read-only legacy snapshot, then transactional and repeatable PostgreSQL import.

No LLM extraction. Legacy plans, CSV and pending state stay unclassified raw events.
No legacy credentials/configuration are copied. All output is private.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from datetime import datetime, timezone
from contextlib import closing
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Europe/Paris')
TABLES = ('journal_entries', 'tasks', 'daily_state', 'inbox_events', 'memories',
          'pending_actions', 'pending_notes')


def readonly(path):
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def snapshot(old, legacy, destination):
    destination.mkdir(parents=True, exist_ok=False)
    for relative in ('db/lifeos.db', 'archive/whatsapp/archive.db'):
        source = old / relative
        if not source.is_file():
            raise FileNotFoundError(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with closing(readonly(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('SQLite snapshot integrity check failed')
    for name in ('journal', 'notes'):
        if (old / name).is_dir():
            shutil.copytree(old / name, destination / name)
    if not legacy.is_dir():
        raise FileNotFoundError(legacy)
    shutil.copytree(legacy, destination / 'legacy')
    hashes = {str(p.relative_to(destination)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in destination.rglob('*') if p.is_file()}
    (destination / 'manifest.json').write_text(json.dumps(hashes, indent=2), encoding='utf-8')


def records(root):
    with closing(readonly(root / 'archive/whatsapp/archive.db')) as conn:
        for row in conn.execute('SELECT * FROM messages ORDER BY source_id'):
            row = dict(row)
            yield dict(source='whatsapp', external_id=str(row['source_id']),
                       text=row['content'], occurred_at=datetime.fromtimestamp(row['timestamp'], timezone.utc),
                       payload=row, journal_date=None)
    with closing(readonly(root / 'db/lifeos.db')) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in TABLES:
            if table not in tables:
                continue
            for row in conn.execute(f'SELECT * FROM "{table}"'):
                row = dict(row)
                ident = str(row.get('id', row.get('date')))
                stamp = row.get('timestamp')
                occurred = datetime.fromisoformat(stamp) if stamp else None
                if occurred and occurred.tzinfo is None:
                    occurred = occurred.replace(tzinfo=TZ)
                yield dict(source=f'legacy_sqlite.{table}', external_id=ident,
                           text=row.get('raw_text') or row.get('content') or json.dumps(row, ensure_ascii=False),
                           occurred_at=occurred, payload=row,
                           journal_date=row['date'] if table == 'journal_entries' else None)
    # Preserve documents as source artifacts, not invented daily entries or facts.
    for folder in ('journal', 'notes', 'legacy'):
        for path in sorted((root / folder).rglob('*')):
            if not path.is_file():
                continue
            data = path.read_bytes()
            relative = path.relative_to(root).as_posix()
            digest = hashlib.sha256(data).hexdigest()
            try:
                text = data.decode('utf-8-sig')
                encoding = 'utf-8-sig'
            except UnicodeDecodeError:
                # Exact binary remains in snapshot; never silently corrupt text.
                text = ''
                encoding = 'binary-in-snapshot'
            yield dict(source='legacy_file', external_id=f'{relative}:{digest}', text=text,
                       occurred_at=None, payload={'path': relative, 'sha256': digest,
                       'encoding': encoding, 'classification': 'unreviewed_source_document'}, journal_date=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', type=Path, default=Path('/old'))
    parser.add_argument('--legacy', type=Path, default=Path('/legacy'))
    parser.add_argument('--backups', type=Path, default=Path('/backups'))
    parser.add_argument('--apply', action='store_true', help='Import snapshot into PostgreSQL; default is inventory only')
    args = parser.parse_args()
    target = args.backups / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    snapshot(args.old, args.legacy, target)
    rows = list(records(target))
    counts = {}
    for row in rows:
        counts[row['source']] = counts.get(row['source'], 0) + 1
    report = {'snapshot': str(target), 'source_counts': counts, 'applied': args.apply}
    if args.apply:
        from storage import connect, save_event, save_journal
        with connect() as conn:
            for row in rows:
                event = save_event(conn, row['source'], row['external_id'], row['text'], row['occurred_at'], row['payload'])
                if row['journal_date']:
                    save_journal(conn, event, row['journal_date'], row['text'])
            report['database_counts'] = {table: conn.execute(f'SELECT count(*) AS n FROM {table}').fetchone()['n']
                                          for table in ('raw_events', 'journal_entries')}
    (target / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
