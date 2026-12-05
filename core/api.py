import hmac
import os
from datetime import date, datetime
from uuid import UUID, uuid5, NAMESPACE_URL
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Annotated
from fastapi import FastAPI, Depends, Header, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from storage import connect, save_event, save_journal
from photo_api import router as photo_router
from growth_api import router as growth_router
from capture_api import router as capture_router
from knowledge_api import router as knowledge_router


def authenticate(authorization: Annotated[str | None, Header()] = None):
    expected = os.environ['LIFEOS_API_TOKEN']
    if not authorization or not hmac.compare_digest(authorization, 'Bearer ' + expected):
        raise HTTPException(401, '需要有效的存取憑證')


app = FastAPI(title='Personal LifeOS', dependencies=[Depends(authenticate)])


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Never echo rejected input values (which may contain private content or credentials).
    return JSONResponse(status_code=422, content={'detail': '輸入格式不正確，請檢查欄位與時間格式'})
app.include_router(photo_router)
app.include_router(growth_router)
app.include_router(capture_router)
app.include_router(knowledge_router)


class Event(BaseModel):
    source: str = Field(min_length=1, max_length=100, pattern=r'^(telegram|manual)$')
    external_id: str = Field(min_length=1, max_length=250)
    raw_text: str = Field(min_length=1, max_length=100000)
    occurred_at: datetime
    payload: dict = Field(default_factory=dict)

    @field_validator('occurred_at')
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None:
            raise ValueError('Timezone offset required')
        return value


class Journal(BaseModel):
    source_event_id: UUID
    entry_date: date
    text: str = Field(min_length=1, max_length=100000)


class Revision(BaseModel):
    text: str = Field(min_length=1, max_length=100000)
    expected_text: str = Field(max_length=100000)
    confirm: bool = False


class TimeEntry(BaseModel):
    external_id: str = Field(min_length=1, max_length=250)
    source_event_id: UUID
    kind: str = Field(pattern=r'^(planned|actual)$')
    activity: str = Field(min_length=1, max_length=10000)
    activity_date: date
    timezone: str
    started_at: datetime | None = None
    ended_at: datetime | None = None

    @model_validator(mode='after')
    def validate_interval(self):
        try:
            zone = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError('Valid IANA timezone required') from exc
        if (self.started_at is None) != (self.ended_at is None):
            raise ValueError('Provide both timestamps or neither; never invent duration')
        if self.started_at is not None:
            if self.started_at.utcoffset() is None or self.ended_at.utcoffset() is None:
                raise ValueError('Timezone offsets required')
            if self.ended_at <= self.started_at:
                raise ValueError('End must follow start')
            if self.started_at.astimezone(zone).date() != self.activity_date:
                raise ValueError('Activity date must match local start date')
            for stamp in (self.started_at, self.ended_at):
                if stamp.utcoffset() != stamp.astimezone(zone).utcoffset():
                    raise ValueError('Timestamp offset must match selected timezone')
        return self


class DiscussionSummary(BaseModel):
    external_id: str = Field(min_length=1, max_length=250)
    title: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=100000)
    source_event_ids: list[UUID] = Field(min_length=1, max_length=1000)


@app.post('/time')
def create_time(entry: TimeEntry):
    ident = uuid5(NAMESPACE_URL, 'lifeos:time:' + entry.external_id)
    fields = ('external_id', 'source_event_id', 'kind', 'activity', 'activity_date',
              'timezone', 'started_at', 'ended_at')
    values = tuple(getattr(entry, field) for field in fields)
    with connect() as conn:
        if not conn.execute('SELECT 1 FROM raw_events WHERE id=%s', (entry.source_event_id,)).fetchone():
            raise HTTPException(404, 'Source event not found')
        conn.execute('''INSERT INTO time_entries
            (id,external_id,source_event_id,kind,activity,activity_date,timezone,started_at,ended_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (external_id) DO NOTHING''',
            (ident, *values))
        row = conn.execute('SELECT * FROM time_entries WHERE external_id=%s', (entry.external_id,)).fetchone()
        if any(row[field] != value for field, value in zip(fields, values)):
            raise HTTPException(409, 'Time record ID already exists with different content')
    return {'id': ident}


@app.get('/time')
def list_time(from_: Annotated[date | None, Query(alias='from')] = None,
              to: date | None = None, kind: str | None = Query(None, pattern=r'^(planned|actual)$'),
              limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('''SELECT *, EXTRACT(EPOCH FROM (ended_at-started_at))/60 AS duration_minutes
            FROM time_entries WHERE (%s::date IS NULL OR activity_date >= %s)
            AND (%s::date IS NULL OR activity_date <= %s) AND (%s::text IS NULL OR kind=%s)
            ORDER BY activity_date DESC,started_at,id LIMIT %s OFFSET %s''',
            (from_, from_, to, to, kind, kind, limit, offset)).fetchall()


@app.post('/summaries')
def create_summary(entry: DiscussionSummary):
    ident = uuid5(NAMESPACE_URL, 'lifeos:summary:' + entry.external_id)
    sources = set(entry.source_event_ids)
    with connect() as conn:
        found = conn.execute('SELECT id FROM raw_events WHERE id=ANY(%s)', (list(sources),)).fetchall()
        if len(found) != len(sources):
            raise HTTPException(404, 'Source event not found')
        # Serialize retries without granting runtime UPDATE on immutable summaries.
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (str(ident),))
        conn.execute('''INSERT INTO discussion_summaries(id,external_id,title,text)
            VALUES (%s,%s,%s,%s) ON CONFLICT (external_id) DO NOTHING''',
            (ident, entry.external_id, entry.title, entry.text))
        row = conn.execute('SELECT * FROM discussion_summaries WHERE id=%s', (ident,)).fetchone()
        old_sources = {r['event_id'] for r in conn.execute(
            'SELECT event_id FROM summary_sources WHERE summary_id=%s', (ident,)).fetchall()}
        if row['title'] != entry.title or row['text'] != entry.text or (old_sources and old_sources != sources):
            raise HTTPException(409, 'Summary ID already exists with different content')
        for source in sources:
            conn.execute('INSERT INTO summary_sources(summary_id,event_id) VALUES (%s,%s) ON CONFLICT DO NOTHING',
                         (ident, source))
    return {'id': ident}


@app.get('/summary-pending')
def summary_pending(limit: int = Query(100, ge=1, le=100)):
    with connect() as conn:
        return conn.execute('''SELECT e.* FROM raw_events e WHERE e.source='telegram'
            AND e.payload->>'capture'='persisted_user_text'
            AND NOT EXISTS (SELECT 1 FROM summary_sources l WHERE l.event_id=e.id)
            ORDER BY e.occurred_at,e.id LIMIT %s''', (limit,)).fetchall()


@app.get('/summaries')
def list_summaries(q: str = '', limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('''SELECT s.*, ARRAY(SELECT event_id FROM summary_sources WHERE summary_id=s.id
            ORDER BY event_id) AS source_event_ids,
            (SELECT min(e.occurred_at) FROM summary_sources l JOIN raw_events e ON e.id=l.event_id
             WHERE l.summary_id=s.id) AS source_from,
            (SELECT max(e.occurred_at) FROM summary_sources l JOIN raw_events e ON e.id=l.event_id
             WHERE l.summary_id=s.id) AS source_to
            FROM discussion_summaries s WHERE (s.title || ' ' || s.text) ILIKE %s
            ORDER BY s.created_at DESC,s.id LIMIT %s OFFSET %s''', ('%' + q + '%', limit, offset)).fetchall()


@app.get('/health')
def health():
    with connect() as conn:
        conn.execute('SELECT 1')
    return {'ok': True}


@app.post('/events')
def create_event(event: Event):
    with connect() as conn:
        try:
            ident = save_event(conn, event.source, event.external_id, event.raw_text, event.occurred_at, event.payload)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return {'id': ident}


@app.post('/journal')
def create_journal(entry: Journal):
    with connect() as conn:
        if not conn.execute('SELECT 1 FROM raw_events WHERE id=%s', (entry.source_event_id,)).fetchone():
            raise HTTPException(404, 'Source event not found')
        ident = save_journal(conn, entry.source_event_id, entry.entry_date, entry.text)
    return {'id': ident}


@app.get('/journal')
def list_journal(from_: Annotated[date | None, Query(alias='from')] = None,
                 to: date | None = None, q: str = '',
                 limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('''SELECT * FROM journal_entries
            WHERE (%s::date IS NULL OR entry_date >= %s) AND (%s::date IS NULL OR entry_date <= %s)
            AND text ILIKE %s ORDER BY entry_date DESC,id LIMIT %s OFFSET %s''',
            (from_, from_, to, to, '%' + q + '%', limit, offset)).fetchall()


@app.patch('/journal/{ident}')
def revise(ident: UUID, revision: Revision):
    if not revision.confirm:
        raise HTTPException(400, 'Explicit confirmation required')
    with connect() as conn:
        row = conn.execute('SELECT text FROM journal_entries WHERE id=%s FOR UPDATE', (ident,)).fetchone()
        if not row:
            raise HTTPException(404, 'Journal not found')
        if row['text'] != revision.expected_text:
            raise HTTPException(409, 'Journal changed; reload before editing')
        conn.execute('INSERT INTO journal_revisions(journal_id,previous_text) VALUES (%s,%s)', (ident, row['text']))
        conn.execute('UPDATE journal_entries SET text=%s WHERE id=%s', (revision.text, ident))
    return {'ok': True}


@app.get('/events')
def list_events(source: str | None = None, q: str = '',
                limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('''SELECT * FROM raw_events WHERE (%s::text IS NULL OR source=%s)
             AND raw_text ILIKE %s ORDER BY occurred_at DESC NULLS LAST,id LIMIT %s OFFSET %s''',
             (source, source, '%' + q + '%', limit, offset)).fetchall()


@app.get('/events/{ident}')
def event_detail(ident: UUID):
    with connect() as conn:
        row = conn.execute('SELECT * FROM raw_events WHERE id=%s', (ident,)).fetchone()
    if not row:
        raise HTTPException(404, 'Source event not found')
    return row


@app.get('/export')
def export():
    with connect() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        result = {table: conn.execute(f'SELECT * FROM {table}').fetchall()
                  for table in ('raw_events', 'journal_entries', 'journal_revisions',
                                'time_entries', 'discussion_summaries', 'summary_sources', 'photo_annotations',
                                'skills', 'goals', 'goal_updates', 'growth_links', 'growth_link_states')}
        result['photos'] = conn.execute('''SELECT id,external_id,source_event_id,sha256,mime_type,
            byte_size,width,height,saved_at FROM photos''').fetchall()
        result['photo_binary_notice'] = 'JSON contains photo metadata only; download originals separately or use a PostgreSQL dump.'
        return result
