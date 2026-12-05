import os
import uuid
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connect():
    return psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)


def save_event(conn, source, external_id, text, occurred_at=None, payload=None):
    ident = uuid.uuid5(uuid.NAMESPACE_URL, f'lifeos:{source}:{external_id}')
    conn.execute('''INSERT INTO raw_events
        (id,source,external_id,raw_text,occurred_at,payload) VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (source,external_id) DO NOTHING''',
        (ident, source, external_id, text, occurred_at, Jsonb(payload or {})))
    existing = conn.execute('SELECT id,raw_text FROM raw_events WHERE source=%s AND external_id=%s',
                            (source, external_id)).fetchone()
    if existing['raw_text'] != text:
        raise ValueError('Source ID already exists with different content; explicit revision required')
    return existing['id']


def save_journal(conn, event_id, day, text):
    ident = uuid.uuid5(uuid.NAMESPACE_URL, f'lifeos:journal:{event_id}')
    conn.execute('''INSERT INTO journal_entries (id,source_event_id,entry_date,text)
        VALUES (%s,%s,%s,%s) ON CONFLICT (source_event_id) DO NOTHING''',
        (ident, event_id, day, text))
    return ident
