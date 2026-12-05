"""Optional local semantic retrieval. SQL filters remain authoritative.

Small personal datasets use JSON vectors + cosine, avoiding a forced pgvector
extension migration. The API reports disabled/unavailable rather than pretending
keyword matches are semantic results. No automatic model downloads.
"""
import math
import os
import requests
from psycopg.types.json import Jsonb
from knowledge_worker import local_url
from storage import connect


def embedding(text):
    name = os.environ.get('LIFEOS_EMBED_MODEL', '')
    if not name:
        return None
    response = requests.post(local_url() + '/api/embed', json={'model': name, 'input': text},
                             timeout=60, allow_redirects=False)
    response.raise_for_status()
    vector = response.json()['embeddings'][0]
    if not vector or len(vector) > 16384 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in vector):
        raise ValueError('invalid_embedding')
    return vector


def cosine(left, right):
    if len(left) != len(right):
        return 0
    norm = math.sqrt(sum(v*v for v in left) * sum(v*v for v in right))
    return sum(a*b for a, b in zip(left, right)) / norm if norm else 0


def index_one():
    name = os.environ.get('LIFEOS_EMBED_MODEL', '')
    if not name:
        return False
    with connect() as conn:
        row = conn.execute('''SELECT r.id,r.content,r.revision FROM knowledge_records r
            LEFT JOIN record_embeddings e ON e.record_id=r.id
            WHERE e.record_id IS NULL OR e.model<>%s ORDER BY r.id LIMIT 1''', (name,)).fetchone()
    if not row:
        return False
    vector = embedding(row['content'])
    with connect() as conn:
        current = conn.execute('SELECT revision FROM knowledge_records WHERE id=%s FOR SHARE', (row['id'],)).fetchone()
        if current and current['revision'] == row['revision']:
            conn.execute('''INSERT INTO record_embeddings(record_id,model,embedding) VALUES (%s,%s,%s)
                ON CONFLICT(record_id) DO UPDATE SET model=excluded.model,embedding=excluded.embedding''',
                (row['id'], name, Jsonb(vector)))
    return True


def hybrid(user_id, chat_id, query, entity_id=None, limit=30):
    with connect() as conn:
        # Bounded scan is explicit; never claim full coverage when there are more candidates.
        rows = conn.execute('''SELECT r.id,r.content,r.source_excerpt,r.occurred_date,r.message_id,
            e.embedding,e.model,(r.content ILIKE %s OR to_tsvector('simple',r.content)
                @@ plainto_tsquery('simple',%s)) AS keyword_match
            FROM knowledge_records r JOIN capture_messages m ON m.id=r.message_id
            LEFT JOIN record_embeddings e ON e.record_id=r.id
            WHERE m.user_id=%s AND m.chat_id=%s AND m.journal_authorized
            AND (%s::uuid IS NULL OR EXISTS(SELECT 1 FROM knowledge_relationships l
                 WHERE l.record_id=r.id AND l.entity_id=%s))
            ORDER BY r.occurred_date DESC NULLS LAST,r.id LIMIT 5001''',
            ('%' + query + '%', query, user_id, chat_id, entity_id, entity_id)).fetchall()
    truncated = len(rows) > 5000
    rows = rows[:5000]
    status = 'disabled'
    vector = None
    if os.environ.get('LIFEOS_EMBED_MODEL'):
        try:
            vector = embedding(query)
            status = 'ready'
        except Exception:
            status = 'unavailable'
    scored = []
    for row in rows:
        semantic = (cosine(vector, row['embedding']) if vector and row['embedding']
                    and row['model'] == os.environ.get('LIFEOS_EMBED_MODEL') else 0)
        keyword = bool(row.pop('keyword_match'))
        row.pop('embedding')
        row.pop('model')
        if keyword or semantic > 0.3:
            row['score'] = (1 if keyword else 0) + semantic
            row['keyword_match'] = keyword
            row['semantic_similarity'] = semantic if vector else None
            scored.append(row)
    scored.sort(key=lambda r: r['score'], reverse=True)
    return {'records': scored[:limit], 'semantic_status': status, 'candidate_scan_truncated': truncated,
            'notice': '相似度不是事實信心；中文全文以子字串與 simple 詞彙比對補充。'}
