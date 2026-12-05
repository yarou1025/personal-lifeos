"""Evidence-backed reviews, topic management and opt-in life experiments."""
import uuid
from datetime import date
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb
from storage import connect
from capture_api import authorize, OwnerAction
from capture_logic import period_bounds, PROMPT_VERSION
from knowledge_worker import model

router = APIRouter(prefix='/life', tags=['知識與回顧'])


class ReviewRequest(OwnerAction):
    day: date
    period: str = Field(pattern=r'^(day|week|month|quarter)$')
    timezone: str = 'Asia/Taipei'


@router.post('/reviews')
def create_review(value: ReviewRequest):
    authorize(value.user_id, value.chat_id)
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(value.timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, '時區不合法') from exc
    start, end = period_bounds(value.day, value.period)
    with connect() as conn:
        sources = conn.execute('''SELECT r.* FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            WHERE m.user_id=%s AND m.chat_id=%s AND m.journal_authorized
            AND r.occurred_date>=%s AND r.occurred_date<%s ORDER BY r.occurred_date,r.id LIMIT 501''',
            (value.user_id, value.chat_id, start, end)).fetchall()
    if len(sources) > 500:
        raise HTTPException(422, '來源超過單次回顧上限，請縮小期間；未產生不完整回顧')
    if not sources:
        return {'text': '這段期間沒有足夠的已整理事件日期資料。日期未知或尚待整理的原文不代表沒有活動。', 'sources': []}
    import json
    facts = [{'id': str(r['id']), 'date': str(r['occurred_date']), 'excerpt': r['source_excerpt']} for r in sources]
    try:
        text = model('以繁體中文產生回顧，分開列出使用者陳述、AI 摘要、可能假設及可選的小型生活實驗。'
                     '只依逐字來源，不將先前 AI 摘要當成證據。每項觀察附來源 ID 與日期，'
                     '說明資料涵蓋有限；不得將未提及當成未發生，不只追求效率。\n'
                     + json.dumps({'start': str(start), 'end_exclusive': str(end), 'sources': facts}, ensure_ascii=False))
    except Exception as exc:
        raise HTTPException(503, '本地模型暫時無法產生回顧，原文不受影響') from exc
    ident = uuid.uuid4()
    with connect() as conn:
        # Lock sources and verify versions after the slow model call. Deleted/corrected evidence is never resurrected.
        current = conn.execute('SELECT id,revision FROM knowledge_records WHERE id=ANY(%s) ORDER BY id FOR SHARE',
                               ([r['id'] for r in sources],)).fetchall()
        if {r['id']: r['revision'] for r in current} != {r['id']: r['revision'] for r in sources}:
            raise HTTPException(409, '來源已變更，請重新產生回顧')
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                     (f"review:{value.user_id}:{value.chat_id}:{value.period}:{start}",))
        version = conn.execute('''SELECT coalesce(max(version),0)+1 AS n FROM knowledge_reviews
            WHERE user_id=%s AND chat_id=%s AND period=%s AND starts_on=%s''',
            (value.user_id, value.chat_id, value.period, start)).fetchone()['n']
        conn.execute('''INSERT INTO knowledge_reviews
            (id,user_id,chat_id,period,starts_on,ends_before,timezone,text,version)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            (ident, value.user_id, value.chat_id, value.period, start, end, value.timezone, text, version))
        for source in sources:
            conn.execute('INSERT INTO knowledge_evidence(review_id,record_id) VALUES (%s,%s)', (ident, source['id']))
    return {'id': ident, 'text': text, 'sources': facts, 'version': version}


@router.get('/reviews')
def reviews(user_id: int, chat_id: int, limit: int = Query(100, ge=1, le=500)):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT r.*,ARRAY(SELECT record_id FROM knowledge_evidence WHERE review_id=r.id)
            AS source_record_ids FROM knowledge_reviews r WHERE user_id=%s AND chat_id=%s
            ORDER BY created_at DESC LIMIT %s''', (user_id, chat_id, limit)).fetchall()


class MergeTopics(OwnerAction):
    source: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=100)


@router.get('/topics')
def topics(user_id: int, chat_id: int):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT t.topic,count(DISTINCT r.id) AS record_count
            FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            CROSS JOIN LATERAL jsonb_array_elements_text(r.topics) t(topic)
            WHERE m.user_id=%s AND m.chat_id=%s GROUP BY t.topic ORDER BY record_count DESC,t.topic''',
            (user_id, chat_id)).fetchall()


@router.post('/topics/merge')
def merge_topics(value: MergeTopics):
    authorize(value.user_id, value.chat_id)
    if not value.confirm or value.source == value.target:
        raise HTTPException(400, '請確認合併不同的主題')
    from capture_api import edit_record, RecordEdit
    # One transaction and revisions, including stale review invalidation.
    with connect() as conn:
        rows = conn.execute('''SELECT r.* FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            WHERE m.user_id=%s AND m.chat_id=%s AND r.topics ? %s FOR UPDATE OF r''',
            (value.user_id, value.chat_id, value.source)).fetchall()
        for row in rows:
            previous = {k: str(v) if isinstance(v, (uuid.UUID, date)) else v for k, v in row.items()}
            conn.execute('INSERT INTO knowledge_revisions(id,record_id,previous) VALUES (%s,%s,%s)',
                         (uuid.uuid4(), row['id'], Jsonb(previous)))
            merged = list(dict.fromkeys(value.target if t == value.source else t for t in row['topics']))
            conn.execute('UPDATE knowledge_records SET topics=%s,revision=revision+1 WHERE id=%s',
                         (Jsonb(merged), row['id']))
            conn.execute('''UPDATE knowledge_reviews SET stale=true WHERE id IN
                (SELECT review_id FROM knowledge_evidence WHERE record_id=%s)''', (row['id'],))
    return {'updated': len(rows)}


class Experiment(OwnerAction):
    observation: str = Field(min_length=1, max_length=3000)
    hypothesis: str = Field(min_length=1, max_length=3000)
    action: str = Field(min_length=1, max_length=3000)
    evidence_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


@router.post('/experiments')
def create_experiment(value: Experiment):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '生活實驗必須由使用者明確選擇')
    with connect() as conn:
        found = conn.execute('''SELECT r.id FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            WHERE r.id=ANY(%s) AND m.user_id=%s AND m.chat_id=%s FOR SHARE OF r''',
            (value.evidence_ids, value.user_id, value.chat_id)).fetchall()
        if {r['id'] for r in found} != set(value.evidence_ids):
            raise HTTPException(404, '來源不存在或未獲授權')
        ident = uuid.uuid4()
        conn.execute('''INSERT INTO life_experiments(id,user_id,chat_id,observation,hypothesis,action,evidence_ids)
            VALUES (%s,%s,%s,%s,%s,%s,%s)''',
            (ident, value.user_id, value.chat_id, value.observation, value.hypothesis,
             value.action, Jsonb([str(i) for i in value.evidence_ids])))
    return {'id': ident}


class Outcome(OwnerAction):
    outcome: str = Field(min_length=1, max_length=5000)
    status: str = Field(pattern=r'^(completed|cancelled)$')


@router.patch('/experiments/{ident}')
def experiment_outcome(ident: uuid.UUID, value: Outcome):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '結果需由使用者確認')
    with connect() as conn:
        row = conn.execute('''UPDATE life_experiments SET outcome=%s,status=%s WHERE id=%s AND user_id=%s
            AND chat_id=%s AND status='chosen' RETURNING id''',
            (value.outcome, value.status, ident, value.user_id, value.chat_id)).fetchone()
        if not row:
            raise HTTPException(409, '實驗不存在或已結束')
    return {'ok': True}


@router.get('/experiments')
def experiments(user_id: int, chat_id: int):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('SELECT * FROM life_experiments WHERE user_id=%s AND chat_id=%s ORDER BY created_at DESC',
                            (user_id, chat_id)).fetchall()


@router.get('/hybrid-search')
def hybrid_search(user_id: int, chat_id: int, q: str = Query(min_length=1, max_length=4000),
                  entity_id: uuid.UUID | None = None):
    authorize(user_id, chat_id)
    from semantic_search import hybrid
    return hybrid(user_id, chat_id, q, entity_id)


class Entity(OwnerAction):
    kind: str = Field(pattern=r'^(project|person|book|goal|topic)$')
    name: str = Field(min_length=1, max_length=200)


@router.post('/entities')
def create_entity(value: Entity):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '建立關聯實體需要確認')
    with connect() as conn:
        ident = uuid.uuid4()
        conn.execute('''INSERT INTO knowledge_entities(id,user_id,chat_id,kind,name) VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT(user_id,chat_id,kind,name) DO NOTHING''',
            (ident, value.user_id, value.chat_id, value.kind, value.name))
        return conn.execute('SELECT * FROM knowledge_entities WHERE user_id=%s AND chat_id=%s AND kind=%s AND name=%s',
                            (value.user_id, value.chat_id, value.kind, value.name)).fetchone()


@router.get('/entities')
def entities(user_id: int, chat_id: int):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT e.*,ARRAY(SELECT record_id FROM knowledge_relationships WHERE entity_id=e.id)
            AS record_ids FROM knowledge_entities e WHERE user_id=%s AND chat_id=%s ORDER BY kind,name''',
            (user_id, chat_id)).fetchall()


class Relationship(OwnerAction):
    record_id: uuid.UUID
    entity_id: uuid.UUID
    relation: str = Field(min_length=1, max_length=100)


@router.post('/relationships')
def relate(value: Relationship):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '關聯需要明確確認')
    with connect() as conn:
        found = conn.execute('''SELECT r.id FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            JOIN knowledge_entities e ON e.id=%s WHERE r.id=%s AND m.user_id=%s AND m.chat_id=%s
            AND e.user_id=m.user_id AND e.chat_id=m.chat_id FOR SHARE OF r,e''',
            (value.entity_id, value.record_id, value.user_id, value.chat_id)).fetchone()
        if not found:
            raise HTTPException(404, '紀錄或關聯實體不存在')
        conn.execute('INSERT INTO knowledge_relationships(record_id,entity_id,relation) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                     (value.record_id, value.entity_id, value.relation))
    return {'ok': True}


@router.delete('/relationships')
def unrelate(value: Relationship):
    authorize(value.user_id, value.chat_id)
    if not value.confirm:
        raise HTTPException(400, '撤回關聯需要確認')
    with connect() as conn:
        conn.execute('''DELETE FROM knowledge_relationships l USING knowledge_entities e
            WHERE l.entity_id=e.id AND e.user_id=%s AND e.chat_id=%s
            AND l.record_id=%s AND l.entity_id=%s AND l.relation=%s''',
            (value.user_id, value.chat_id, value.record_id, value.entity_id, value.relation))
    return {'ok': True}


@router.post('/review-jobs')
def queue_review(value: ReviewRequest):
    authorize(value.user_id, value.chat_id)
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(value.timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, '時區不合法') from exc
    from review_scheduler import enqueue_review
    return enqueue_review(value.user_id, value.chat_id, value.day, value.period, value.timezone, notify=True)


@router.get('/review-jobs')
def review_jobs(user_id: int, chat_id: int):
    authorize(user_id, chat_id)
    with connect() as conn:
        return conn.execute('''SELECT * FROM review_jobs WHERE user_id=%s AND chat_id=%s
            ORDER BY available_at DESC LIMIT 100''', (user_id, chat_id)).fetchall()
