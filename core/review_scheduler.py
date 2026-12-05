"""SQL-backed local-calendar review jobs; no LLM date arithmetic."""
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from psycopg.types.json import Jsonb
from storage import connect
from capture_logic import period_bounds


def enqueue_review(user_id, chat_id, day, period, zone, notify=False):
    start, _ = period_bounds(day, period)
    with connect() as conn:
        conn.execute('''INSERT INTO review_jobs(id,user_id,chat_id,day,period,timezone)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(user_id,chat_id,day,period) DO NOTHING''',
            (uuid.uuid4(), user_id, chat_id, start, period, zone))
        if notify:
            conn.execute('''UPDATE review_jobs SET notify=true WHERE user_id=%s AND chat_id=%s AND day=%s AND period=%s''',
                         (user_id, chat_id, start, period))
        return conn.execute('''SELECT id,status FROM review_jobs WHERE user_id=%s AND chat_id=%s
            AND day=%s AND period=%s''', (user_id, chat_id, start, period)).fetchone()


def schedule_due(now=None):
    with connect() as conn:
        prefs = conn.execute('SELECT * FROM capture_settings').fetchall()
    for pref in prefs:
        today = (now.astimezone(ZoneInfo(pref['timezone'])) if now else datetime.now(ZoneInfo(pref['timezone']))).date()
        for period in ('day', 'week', 'month'):
            start, _ = period_bounds(today, period)
            enqueue_review(pref['user_id'], pref['chat_id'], start - timedelta(days=1), period, pref['timezone'])


def tick_review():
    with connect() as conn:
        conn.execute("""UPDATE review_jobs SET status='failed',error_code='lease_exhausted'
            WHERE status='running' AND lease_until<now() AND attempts>=5""")
        job = conn.execute("""SELECT * FROM review_jobs WHERE attempts<5 AND
            ((status='pending' AND available_at<=now()) OR (status='running' AND lease_until<now()))
            ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1""").fetchone()
        if not job:
            return False
        job = conn.execute("""UPDATE review_jobs SET status='running',attempts=attempts+1,
            lease_until=now()+interval '10 minutes' WHERE id=%s RETURNING *""", (job['id'],)).fetchone()
    try:
        from knowledge_api import create_review, ReviewRequest
        from fastapi.encoders import jsonable_encoder
        result = create_review(ReviewRequest(user_id=job['user_id'], chat_id=job['chat_id'],
            day=job['day'], period=job['period'], timezone=job['timezone']))
        with connect() as conn:
            conn.execute("""UPDATE review_jobs SET status='done',result=%s,lease_until=NULL,error_code=NULL
                WHERE id=%s AND status='running' AND attempts=%s""",
                (Jsonb(jsonable_encoder(result)), job['id'], job['attempts']))
    except Exception as exc:
        with connect() as conn:
            conn.execute("""UPDATE review_jobs SET status=%s,error_code=%s,lease_until=NULL,
                available_at=now()+(%s*interval '1 second') WHERE id=%s AND attempts=%s""",
                ('failed' if job['attempts'] >= 5 else 'pending', type(exc).__name__,
                 min(3600, 60 * 2 ** job['attempts']), job['id'], job['attempts']))
    return True
