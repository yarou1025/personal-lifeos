"""Leased, bounded local-model jobs. Never polls Telegram or logs private text."""
import json
import logging
import os
import time
import uuid
from datetime import date, datetime, timedelta, timezone
import requests
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb
from storage import connect
from capture_logic import SYSTEM_PROMPT, PROMPT_VERSION, command, relative_date
from language import generated_prose

log = logging.getLogger('lifeos.knowledge')
INFORMATION_TYPES = {'事件', '觀察', '心得', '想法', '問題', '決策', '任務', '目標', '量化數據', '反思'}


def local_url():
    url = os.environ.get('LIFEOS_OLLAMA_URL', 'http://host.docker.internal:11434')
    from urllib.parse import urlparse
    parsed = urlparse(url)
    # Do not silently send data to a public/cloud provider via this adapter.
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', 'host.docker.internal', 'ollama'):
        raise ValueError('僅允許明確的本機 Ollama 位址')
    return url.rstrip('/')


def model(prompt, structured=False, model_name=None, schema=None):
    payload = {'model': model_name or os.environ.get('LIFEOS_PROCESS_MODEL', 'qwen3:4b'),
               'messages': [{'role': 'system', 'content': SYSTEM_PROMPT}, {'role': 'user', 'content': prompt}],
               'stream': False, 'think': False,
               'options': {'temperature': 0, 'num_ctx': 16384, 'num_predict': 2500}}
    if structured:
        payload['format'] = schema or 'json'
    response = requests.post(local_url() + '/api/chat', json=payload, timeout=180, allow_redirects=False)
    response.raise_for_status()
    text = response.json()['message']['content']
    if not isinstance(text, str) or not text.strip():
        raise ValueError('模型回覆空白')
    return json.loads(text) if structured else generated_prose(text)


class Extracted(BaseModel):
    model_config = ConfigDict(extra='forbid')
    content: str = Field(min_length=1, max_length=4000)
    source_excerpt: str = Field(min_length=1, max_length=4000)
    information_type: str
    domains: list[str] = Field(default_factory=list, max_length=20)
    topics: list[str] = Field(default_factory=list, max_length=30)


class Extraction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    records: list[Extracted] = Field(max_length=30)


# Keep the sampling grammar small. Large Pydantic maxLength expansions can exceed
# llama.cpp grammar limits; strict size/content validation still runs afterwards.
EXTRACTION_SCHEMA = {
    'type': 'object', 'properties': {'records': {'type': 'array', 'items': {
        'type': 'object', 'properties': {
            'content': {'type': 'string'}, 'source_excerpt': {'type': 'string'},
            'information_type': {'type': 'string', 'enum': sorted(INFORMATION_TYPES)},
            'domains': {'type': 'array', 'items': {'type': 'string'}},
            'topics': {'type': 'array', 'items': {'type': 'string'}}},
        'required': ['content', 'source_excerpt', 'information_type', 'domains', 'topics'],
        'additionalProperties': False}}},
    'required': ['records'], 'additionalProperties': False}


def validate_extraction(result, original):
    result = Extraction.model_validate(result)
    for record in result.records:
        record.content = generated_prose(record.content)
        record.information_type = generated_prose(record.information_type)
        record.domains = [generated_prose(v) for v in record.domains]
        record.topics = [generated_prose(v) for v in record.topics]
        if record.source_excerpt not in original:
            raise ValueError('來源片段不是原文')
        if record.information_type not in INFORMATION_TYPES:
            raise ValueError('資訊性質不合法')
        if any(not value.strip() or len(value) > 100 for value in record.domains + record.topics):
            raise ValueError('分類不合法')
    return result


def claim():
    with connect() as conn:
        # Expired leases recover after a crash. A fifth interrupted attempt becomes a visible failure.
        conn.execute("""UPDATE capture_jobs SET status='failed',error_code='lease_exhausted'
            WHERE status='running' AND lease_until < now() AND attempts >= 5""")
        row = conn.execute("""SELECT j.* FROM capture_jobs j JOIN capture_messages m ON m.id=j.message_id
            WHERE m.content IS NOT NULL AND
            ((j.status='pending' AND j.available_at<=now()) OR (j.status='running' AND j.lease_until<now()))
            AND j.attempts<5 ORDER BY j.available_at,j.id FOR UPDATE OF j SKIP LOCKED LIMIT 1""").fetchone()
        if not row:
            return None
        row = conn.execute("""UPDATE capture_jobs SET status='running',attempts=attempts+1,
            lease_until=now()+interval '10 minutes' WHERE id=%s RETURNING *""", (row['id'],)).fetchone()
        message = conn.execute('SELECT * FROM capture_messages WHERE id=%s', (row['message_id'],)).fetchone()
        return row, message


def retrieve(conn, message, query, limit=30):
    # Search only authorized original-backed records, never concern summaries or other AI replies.
    return conn.execute('''SELECT r.id,r.content,r.occurred_date,r.source_excerpt,r.message_id,
        m.recorded_at FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
        WHERE m.user_id=%s AND m.chat_id=%s AND m.journal_authorized
        AND (r.content ILIKE %s OR to_tsvector('simple',r.content) @@ plainto_tsquery('simple',%s))
        ORDER BY r.occurred_date DESC NULLS LAST,r.id LIMIT %s''',
        (message['user_id'], message['chat_id'], '%' + query + '%', query, limit)).fetchall()


def run_job(job, message):
    _, body = command(message['content'])
    # Do not silently truncate input and imply complete extraction.
    if len(body) > 18000:
        raise ValueError('input_too_large')
    op = job['operation']
    if op == 'extract':
        prompt = ('將使用者原文拆成零至多筆紀錄，不補造未陳述的思想或因果。'
                  '輸出 JSON：{"records":[{"content":"繁體中文摘要","source_excerpt":"逐字原文片段",'
                  '"information_type":"事件／觀察／心得／想法／問題／決策／任務／目標／量化數據／反思其中之一",'
                  '"domains":["研究與工作等領域"],"topics":["具體主題"]}]}。'
                  '日期由程式處理，不輸出日期。原文如下：\n' + json.dumps(body, ensure_ascii=False))
        return {'records': [r.model_dump() for r in validate_extraction(
            model(prompt, True, schema=EXTRACTION_SCHEMA), body).records]}
    if op == 'concern':
        result = model('只用一句繁體中文描述使用者正在詢問或關心的主題，最長 120 字。'
                       '不要保存姓名、地址、帳密、逐字引文或敏感細節；不可診斷或推測心理狀態、生活事實。'
                       '範例：「這段時間曾詢問論文寫作與專注方法。」只輸出 JSON {"text":"..."}。\n'
                       + json.dumps(body, ensure_ascii=False), True, schema={
                           'type': 'object', 'properties': {'text': {'type': 'string'}},
                           'required': ['text'], 'additionalProperties': False})
        if not isinstance(result.get('text'), str) or not 1 <= len(result['text']) <= 160:
            raise ValueError('invalid_concern')
        return {'text': generated_prose(result['text'])}
    from semantic_search import hybrid
    retrieval = hybrid(message['user_id'], message['chat_id'], body)
    evidence = retrieval['records']
    sources = [{k: str(v) if isinstance(v, (uuid.UUID, date, datetime)) else v for k, v in r.items()}
               for r in evidence]
    if op == 'search':
        return {'text': '找到以下紀錄。' if sources else '沒有找到符合的紀錄，不能據此判斷是否發生過。',
                'sources': sources, 'semantic_status': retrieval['semantic_status']}
    # General questions may be answered, but personal historical claims require the supplied evidence.
    answer = model('回答使用者問題。若涉及個人歷史，只依下列來源，並附來源 ID 與日期；'
                   '查無資料時明確說「沒有足夠的已記錄資料」，不要捏造。'
                   '一般知識可回答，但不能當成使用者事實。不得宣稱已替使用者寫入日記或執行工具。\n'
                   + json.dumps({'question': body, 'sources': sources}, ensure_ascii=False),
                   model_name=os.environ.get('LIFEOS_CHAT_MODEL', os.environ.get('LIFEOS_PROCESS_MODEL', 'qwen3:4b')))
    return {'text': answer, 'sources': sources, 'semantic_status': retrieval['semantic_status']}


def finish(job, message, result):
    with connect() as conn:
        # Lock message first: cancellation/purge and workers serialize on the same row.
        current = conn.execute('SELECT * FROM capture_messages WHERE id=%s FOR UPDATE', (message['id'],)).fetchone()
        row = conn.execute('SELECT * FROM capture_jobs WHERE id=%s FOR UPDATE', (job['id'],)).fetchone()
        if not current or not row or current['content'] is None:
            return False
        if row['status'] != 'running' or row['attempts'] != job['attempts']:
            return False
        if job['operation'] == 'extract':
            if not current['journal_authorized']:
                return False
            for n, record in enumerate(result['records']):
                # Resolve dates from each exact source span, referenced to platform time, not worker time.
                day = relative_date(record['source_excerpt'], current['recorded_at'], current['timezone'])
                if day is None:
                    day = relative_date(command(current['content'])[1], current['recorded_at'], current['timezone'])
                conn.execute('''INSERT INTO knowledge_records
                    (id,message_id,ordinal,content,source_excerpt,occurred_date,temporal_precision,
                     information_type,domains,topics,extraction_version)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(message_id,ordinal) DO NOTHING''',
                    (uuid.uuid5(message['id'], str(n)), message['id'], n, record['content'], record['source_excerpt'],
                     day, 'date' if day else 'unknown', record['information_type'], Jsonb(record['domains']),
                     Jsonb(record['topics']), PROMPT_VERSION))
            conn.execute("UPDATE capture_messages SET status='organized' WHERE id=%s", (message['id'],))
        if job['operation'] == 'concern':
            conn.execute('''INSERT INTO concern_summaries(message_id,text,prompt_version) VALUES (%s,%s,%s)
                ON CONFLICT(message_id) DO NOTHING''', (message['id'], result['text'], PROMPT_VERSION))
        conn.execute("UPDATE capture_jobs SET status='done',result=%s,lease_until=NULL,error_code=NULL WHERE id=%s",
                     (Jsonb(result), job['id']))
        return True


def purge():
    with connect() as conn:
        # Skip journal rows even if a stale expires_at was accidentally left on them.
        rows = conn.execute('''SELECT id FROM capture_messages WHERE NOT journal_authorized
            AND expires_at<=now() AND content IS NOT NULL FOR UPDATE SKIP LOCKED''').fetchall()
        for row in rows:
            conn.execute('''UPDATE capture_messages SET content=NULL,purged_at=now(),status='purged'
                WHERE id=%s''', (row['id'],))
            # Replies/source excerpts may contain raw personal text: remove all job results too.
            conn.execute('DELETE FROM capture_jobs WHERE message_id=%s', (row['id'],))
            conn.execute("UPDATE capture_confirmations SET state='expired' WHERE message_id=%s AND state='pending'",
                         (row['id'],))
        conn.execute("UPDATE capture_confirmations SET state='expired' WHERE state='pending' AND expires_at<=now()")
        return len(rows)


def tick():
    claimed = claim()
    if not claimed:
        return False
    job, message = claimed
    try:
        finish(job, message, run_job(job, message))
    except Exception as exc:
        # Only class names, never request URLs (Bot/API secrets), payloads or model text.
        with connect() as conn:
            conn.execute('''UPDATE capture_jobs SET status=%s,error_code=%s,
                available_at=now()+(%s * interval '1 second'),lease_until=NULL
                WHERE id=%s AND status='running' AND attempts=%s''',
                ('failed' if job['attempts'] >= 5 else 'pending', type(exc).__name__,
                 min(3600, 30 * 2 ** job['attempts']), job['id'], job['attempts']))
        log.warning('背景工作失敗：%s', type(exc).__name__)
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            purge()
            busy = tick()
            if not busy:
                from review_scheduler import schedule_due, tick_review
                schedule_due()
                busy = tick_review()
            if not busy:
                from semantic_search import index_one
                busy = index_one()
        except Exception as exc:
            log.warning('工作服務暫時失敗：%s', type(exc).__name__)
            busy = False
        time.sleep(1 if busy else 10)


if __name__ == '__main__':
    main()
