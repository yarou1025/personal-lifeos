"""Authenticated reliable capture API; all writes precede model execution."""
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Annotated
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from psycopg.types.json import Jsonb
from storage import connect
from capture_logic import route, utc_day_bounds

router = APIRouter(prefix='/life', tags=['Personal LifeOS'])


def authorize(user_id, chat_id):
    # Default deny; one private-chat owner, never trust IDs supplied by an LLM.
    allowed = os.environ.get('LIFEOS_TELEGRAM_CHAT_ID', '0')
    if allowed == '0' or str(user_id) != allowed or str(chat_id) != allowed:
        raise HTTPException(403, '此使用者或聊天室未獲授權')


def settings(conn, user_id, chat_id):
    authorize(user_id, chat_id)
    zone = os.environ.get('LIFEOS_DEFAULT_TIMEZONE', 'Asia/Taipei')
    ZoneInfo(zone)
    conn.execute('INSERT INTO capture_settings(user_id,chat_id,timezone) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                 (user_id, chat_id, zone))
    return conn.execute('SELECT * FROM capture_settings WHERE user_id=%s AND chat_id=%s',
                        (user_id, chat_id)).fetchone()


class Settings(BaseModel):
    user_id: int
    chat_id: int
    mode: str = Field(pattern=r'^(auto|diary|ask)$')
    timezone: str

    @field_validator('timezone')
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError('請提供有效的 IANA 時區，例如 Asia/Taipei') from exc
        return value


@router.get('/settings')
def get_settings(user_id: int, chat_id: int):
    with connect() as conn:
        return settings(conn, user_id, chat_id)


@router.put('/settings')
def put_settings(value: Settings):
    with connect() as conn:
        settings(conn, value.user_id, value.chat_id)
        conn.execute('UPDATE capture_settings SET mode=%s,timezone=%s WHERE user_id=%s AND chat_id=%s',
                     (value.mode, value.timezone, value.user_id, value.chat_id))
    return {'ok': True}


class Capture(BaseModel):
    user_id: int
    chat_id: int
    message_id: int
    content: str = Field(min_length=1, max_length=100000)
    recorded_at: datetime

    @field_validator('recorded_at')
    @classmethod
    def aware(cls, value):
        if value.utcoffset() is None:
            raise ValueError('訊息時間必須包含 UTC offset')
        return value


def enqueue(conn, message_id, intent):
    operations = {'journal': ['extract'], 'ask': ['answer', 'concern'],
                  'both': ['extract', 'answer'], 'search': ['search', 'concern']}.get(intent, [])
    for op in operations:
        conn.execute('''INSERT INTO capture_jobs(id,message_id,operation) VALUES (%s,%s,%s)
            ON CONFLICT(message_id,operation) DO NOTHING''', (uuid.uuid4(), message_id, op))


@router.post('/capture')
def capture(value: Capture):
    with connect() as conn:
        pref = settings(conn, value.user_id, value.chat_id)
        ident = uuid.uuid5(uuid.NAMESPACE_URL, f'lifeos:capture:{value.chat_id}:{value.message_id}')
        # Same lock also protects permanent deletion from an in-flight replay.
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (str(ident),))
        if conn.execute('SELECT 1 FROM capture_tombstones WHERE id=%s', (ident,)).fetchone():
            raise HTTPException(410, '此來源已刪除，不能因訊息重送而重新建立')
        intent, body = route(value.content, pref['mode'])
        if not body.strip():
            raise HTTPException(422, '請在指令後輸入內容')
        authorized = intent in ('journal', 'both')
        conn.execute('''INSERT INTO capture_messages
            (id,user_id,chat_id,message_id,content,recorded_at,timezone,mode,intent,journal_authorized,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
            (ident, value.user_id, value.chat_id, value.message_id, value.content, value.recorded_at,
             pref['timezone'], pref['mode'], intent, authorized,
             None if authorized else datetime.now(timezone.utc) + timedelta(days=7)))
        row = conn.execute('SELECT * FROM capture_messages WHERE id=%s FOR UPDATE', (ident,)).fetchone()
        if row['content'] is not None and row['content'] != value.content:
            raise HTTPException(409, '原訊息已存在；編輯事件須明確修訂，不能覆寫原文')
        if row['purged_at'] is not None:
            return {'message': row, 'confirmation': None, 'duplicate': True}
        confirmation = None
        if row['intent'] == 'uncertain':
            conn.execute('''INSERT INTO capture_confirmations(id,message_id) VALUES (%s,%s)
                ON CONFLICT(message_id) DO NOTHING''', (uuid.uuid4(), ident))
            confirmation = conn.execute('SELECT * FROM capture_confirmations WHERE message_id=%s', (ident,)).fetchone()
        else:
            enqueue(conn, ident, row['intent'])
        return {'message': row, 'confirmation': confirmation}


class Choice(BaseModel):
    user_id: int
    chat_id: int
    choice: str = Field(pattern=r'^(journal|ask|both|cancel)$')


@router.post('/confirm/{ident}')
def confirm(ident: uuid.UUID, value: Choice):
    authorize(value.user_id, value.chat_id)
    with connect() as conn:
        row = conn.execute('''SELECT c.*,m.user_id,m.chat_id,m.content FROM capture_confirmations c
            JOIN capture_messages m ON m.id=c.message_id WHERE c.id=%s FOR UPDATE OF c,m''', (ident,)).fetchone()
        if not row or (row['user_id'], row['chat_id']) != (value.user_id, value.chat_id):
            raise HTTPException(404, '找不到待確認訊息')
        if row['state'] != 'pending':
            return {'state': row['state'], 'choice': row['choice']}
        if row['expires_at'] <= datetime.now(timezone.utc) or row['content'] is None:
            conn.execute("UPDATE capture_confirmations SET state='expired' WHERE id=%s", (ident,))
            return {'state': 'expired'}
        state = 'cancelled' if value.choice == 'cancel' else 'done'
        authorized = value.choice in ('journal', 'both')
        conn.execute('UPDATE capture_confirmations SET state=%s,choice=%s WHERE id=%s', (state, value.choice, ident))
        conn.execute('''UPDATE capture_messages SET intent=%s,journal_authorized=%s,
            expires_at=CASE WHEN %s THEN NULL ELSE expires_at END,status=%s WHERE id=%s''',
            (value.choice, authorized, authorized, state, row['message_id']))
        enqueue(conn, row['message_id'], value.choice)
        return {'state': state, 'choice': value.choice}


@router.get('/messages')
def messages(user_id: int, chat_id: int, journal_only: bool = True,
             limit: int = Query(100, ge=1, le=500)):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT * FROM capture_messages WHERE user_id=%s AND chat_id=%s
            AND (%s=false OR journal_authorized) ORDER BY recorded_at DESC,id LIMIT %s''',
            (user_id, chat_id, journal_only, limit)).fetchall()


@router.get('/records')
def records(user_id: int, chat_id: int, q: str = '', topic: str = '',
            start: date | None = None, end: date | None = None,
            date_basis: str = Query('event', pattern=r'^(event|recorded)$'),
            timezone_name: str = 'Asia/Taipei', limit: int = Query(100, ge=1, le=500)):
    authorize(user_id, chat_id)
    try:
        ZoneInfo(timezone_name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, '時區不合法') from exc
    with connect() as conn:
        return conn.execute('''SELECT r.*,m.recorded_at,m.timezone,m.content AS original
            FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            WHERE m.user_id=%s AND m.chat_id=%s AND m.journal_authorized
            AND (r.content ILIKE %s OR to_tsvector('simple',r.content) @@ plainto_tsquery('simple',%s))
            AND (%s='' OR r.topics ? %s)
            AND (%s::date IS NULL OR CASE WHEN %s='event' THEN r.occurred_date >= %s
                 ELSE (m.recorded_at AT TIME ZONE %s)::date >= %s END)
            AND (%s::date IS NULL OR CASE WHEN %s='event' THEN r.occurred_date < %s
                 ELSE (m.recorded_at AT TIME ZONE %s)::date < %s END)
            ORDER BY r.occurred_date DESC NULLS LAST,r.id LIMIT %s''',
            (user_id, chat_id, '%' + q + '%', q, topic, topic,
             start, date_basis, start, timezone_name, start,
             end, date_basis, end, timezone_name, end, limit)).fetchall()


class RecordEdit(BaseModel):
    user_id: int
    chat_id: int
    expected_revision: int
    occurred_date: date | None
    domains: list[str] = Field(max_length=20)
    topics: list[str] = Field(max_length=50)
    confirm: bool = False


@router.patch('/records/{ident}')
def edit_record(ident: uuid.UUID, value: RecordEdit):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '需要明確確認')
    with connect() as conn:
        row = conn.execute('''SELECT r.* FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            WHERE r.id=%s AND m.user_id=%s AND m.chat_id=%s FOR UPDATE OF r''',
            (ident, value.user_id, value.chat_id)).fetchone()
        if not row:
            raise HTTPException(404, '找不到紀錄')
        if row['revision'] != value.expected_revision:
            raise HTTPException(409, '版本已變更，請重新載入')
        conn.execute('INSERT INTO knowledge_revisions(id,record_id,previous) VALUES (%s,%s,%s)',
                     (uuid.uuid4(), ident, Jsonb({k: str(v) if isinstance(v, (uuid.UUID, date)) else v for k, v in row.items()})))
        conn.execute('''UPDATE knowledge_records SET occurred_date=%s,domains=%s,topics=%s,
            temporal_precision=%s,confirmed=true,revision=revision+1 WHERE id=%s''',
            (value.occurred_date, Jsonb(value.domains), Jsonb(value.topics),
             'date' if value.occurred_date else 'unknown', ident))
        conn.execute('''UPDATE knowledge_reviews SET stale=true WHERE id IN
            (SELECT review_id FROM knowledge_evidence WHERE record_id=%s)''', (ident,))
    return {'ok': True}


class OwnerAction(BaseModel):
    user_id: int
    chat_id: int
    confirm: bool = False


@router.delete('/messages/{ident}')
def delete_message(ident: uuid.UUID, value: OwnerAction):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '刪除需要明確確認')
    with connect() as conn:
        # Remove affected reviews, not just their evidence links (which could leave private text).
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (str(ident),))
        row = conn.execute('SELECT id FROM capture_messages WHERE id=%s AND user_id=%s AND chat_id=%s FOR UPDATE',
                           (ident, value.user_id, value.chat_id)).fetchone()
        if not row:
            raise HTTPException(404, '找不到訊息')
        conn.execute('''DELETE FROM knowledge_reviews WHERE id IN (SELECT e.review_id FROM knowledge_evidence e
            JOIN knowledge_records r ON r.id=e.record_id WHERE r.message_id=%s)''', (ident,))
        # Experiment hypotheses may contain derived personal text; conservatively remove owner experiments.
        conn.execute('DELETE FROM life_experiments WHERE user_id=%s AND chat_id=%s', (value.user_id, value.chat_id))
        conn.execute('DELETE FROM review_jobs WHERE user_id=%s AND chat_id=%s', (value.user_id, value.chat_id))
        conn.execute('INSERT INTO capture_tombstones(id) VALUES (%s) ON CONFLICT DO NOTHING', (ident,))
        conn.execute('DELETE FROM capture_messages WHERE id=%s', (ident,))
    return {'ok': True, 'notice': '線上原文與衍生資料已刪除；既有備份依保留政策到期清除'}


@router.get('/messages/{ident}')
def message_detail(ident: uuid.UUID, user_id: int, chat_id: int):
    authorize(user_id, chat_id)
    with connect() as conn:
        row = conn.execute('SELECT * FROM capture_messages WHERE id=%s AND user_id=%s AND chat_id=%s',
                           (ident, user_id, chat_id)).fetchone()
        if not row:
            raise HTTPException(404, '找不到原始訊息')
        rows = conn.execute('''SELECT id,content,source_excerpt,occurred_date,information_type,domains,topics
            FROM knowledge_records WHERE message_id=%s ORDER BY ordinal''', (ident,)).fetchall()
        return {'message': row, 'records': rows}


@router.post('/messages/{ident}/journal')
def save_as_journal(ident: uuid.UUID, value: OwnerAction):
    """Explicitly save USER input from an ask/search; never save the AI answer."""
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '新增日記需要明確確認')
    with connect() as conn:
        row = conn.execute('''SELECT * FROM capture_messages WHERE id=%s AND user_id=%s AND chat_id=%s
            FOR UPDATE''', (ident, value.user_id, value.chat_id)).fetchone()
        if not row:
            raise HTTPException(404, '找不到原始訊息')
        if row['content'] is None or (not row['journal_authorized'] and row['expires_at'] is not None
                                     and row['expires_at'] <= datetime.now(timezone.utc)):
            raise HTTPException(410, '原文已到期，請重新傳送要記錄的內容')
        if row['journal_authorized']:
            return {'ok': True, 'already_saved': True}
        if row['intent'] not in ('ask', 'search'):
            raise HTTPException(409, '請使用原訊息的確認按鈕')
        conn.execute('''UPDATE capture_messages SET journal_authorized=true,expires_at=NULL,
            intent='both',status='pending' WHERE id=%s''', (ident,))
        enqueue(conn, ident, 'journal')
        return {'ok': True, 'already_saved': False}


@router.get('/concerns')
def concerns(user_id: int, chat_id: int, limit: int = Query(100, ge=1, le=500)):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT s.*,m.recorded_at,m.purged_at IS NOT NULL AS source_purged
            FROM concern_summaries s JOIN capture_messages m ON m.id=s.message_id
            WHERE m.user_id=%s AND m.chat_id=%s ORDER BY m.recorded_at DESC LIMIT %s''',
            (user_id, chat_id, limit)).fetchall()


@router.get('/jobs')
def jobs(user_id: int, chat_id: int, limit: int = Query(100, ge=1, le=500)):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT j.id,j.message_id,j.operation,j.status,j.attempts,j.error_code,
            j.result FROM capture_jobs j JOIN capture_messages m ON m.id=j.message_id
            WHERE m.user_id=%s AND m.chat_id=%s ORDER BY j.available_at DESC LIMIT %s''',
            (user_id, chat_id, limit)).fetchall()


@router.post('/jobs/{ident}/retry')
def retry_job(ident: uuid.UUID, value: OwnerAction):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '重試需要明確確認')
    with connect() as conn:
        row = conn.execute('''UPDATE capture_jobs j SET status='pending',attempts=0,error_code=NULL,available_at=now()
            FROM capture_messages m WHERE j.message_id=m.id AND j.id=%s AND m.user_id=%s AND m.chat_id=%s
            AND m.content IS NOT NULL AND j.status='failed' RETURNING j.id''',
            (ident, value.user_id, value.chat_id)).fetchone()
        if not row:
            raise HTTPException(409, '僅可重試原文仍存在的失敗工作')
    return {'ok': True}


@router.get('/export')
def export_capture(user_id: int, chat_id: int):
    authorize(user_id, chat_id)
    with connect() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        result = {}
        for table in ('capture_messages', 'capture_settings', 'knowledge_reviews', 'life_experiments',
                      'knowledge_entities', 'review_jobs'):
            result[table] = conn.execute(f'SELECT * FROM {table} WHERE user_id=%s AND chat_id=%s',
                                         (user_id, chat_id)).fetchall()
        for table in ('capture_jobs', 'capture_confirmations', 'knowledge_records', 'concern_summaries'):
            result[table] = conn.execute(f'''SELECT t.* FROM {table} t JOIN capture_messages m ON m.id=t.message_id
                WHERE m.user_id=%s AND m.chat_id=%s''', (user_id, chat_id)).fetchall()
        result['knowledge_revisions'] = conn.execute('''SELECT v.* FROM knowledge_revisions v
            JOIN knowledge_records r ON r.id=v.record_id JOIN capture_messages m ON m.id=r.message_id
            WHERE m.user_id=%s AND m.chat_id=%s''', (user_id, chat_id)).fetchall()
        for table in ('record_embeddings', 'knowledge_relationships'):
            result[table] = conn.execute(f'''SELECT t.* FROM {table} t JOIN knowledge_records r ON r.id=t.record_id
                JOIN capture_messages m ON m.id=r.message_id WHERE m.user_id=%s AND m.chat_id=%s''',
                (user_id, chat_id)).fetchall()
        result['knowledge_evidence'] = conn.execute('''SELECT e.* FROM knowledge_evidence e JOIN knowledge_reviews r
            ON r.id=e.review_id WHERE r.user_id=%s AND r.chat_id=%s''', (user_id, chat_id)).fetchall()
        return result
