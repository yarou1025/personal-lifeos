"""Synthetic pure tests and isolated database checks; never touches real user records."""
import os
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from capture_logic import route, relative_date, utc_day_bounds, period_bounds, command


class CaptureLogicTests(unittest.TestCase):
    def test_explicit_overrides_persistent_mode(self):
        self.assertEqual(route('/log 昨天跑步', 'ask'), ('journal', '昨天跑步'))
        self.assertEqual(route('/q 什麼是 SQL', 'diary')[0], 'ask')
        self.assertEqual(command('/log@my_bot 今天讀書'), ('log', '今天讀書'))

    def test_auto_is_conservative(self):
        self.assertEqual(route('今天寫論文效率很差，有什麼改善方法？', 'auto')[0], 'uncertain')
        self.assertEqual(route('什麼是 PostgreSQL？', 'auto')[0], 'ask')
        self.assertEqual(route('请解释这个概念', 'auto')[0], 'uncertain')

    def test_relative_dates_use_platform_time(self):
        stamp = datetime(2026, 12, 5, 20, tzinfo=timezone.utc)
        self.assertEqual(relative_date('昨天跑步', stamp, 'Europe/Paris'), date(2026, 12, 4))
        self.assertIsNone(relative_date('昨天跑步今天讀書', stamp, 'Europe/Paris'))
        self.assertIsNone(relative_date('跑步', stamp, 'Europe/Paris'))
        self.assertEqual(relative_date('2026/12/01 跑步', stamp, 'Asia/Taipei'), date(2026, 12, 1))

    def test_dst_half_open_intervals(self):
        start, end = utc_day_bounds(date(2026, 3, 29), 'Europe/Paris')
        self.assertEqual(end - start, timedelta(hours=23))
        start, end = utc_day_bounds(date(2026, 10, 25), 'Europe/Paris')
        self.assertEqual(end - start, timedelta(hours=25))

    def test_periods(self):
        self.assertEqual(period_bounds(date(2026, 12, 5), 'month'), (date(2026, 12, 1), date(2027, 1, 1)))
        self.assertEqual(period_bounds(date(2026, 12, 5), 'quarter'), (date(2026, 10, 1), date(2027, 1, 1)))

    def test_extraction_rejects_invented_source(self):
        from knowledge_worker import validate_extraction
        item = {'content': '閱讀', 'source_excerpt': '讀了書', 'information_type': '事件', 'domains': [], 'topics': []}
        validate_extraction({'records': [item]}, '昨天讀了書')
        with self.assertRaises(ValueError):
            validate_extraction({'records': [item | {'source_excerpt': '賺了一百萬'}]}, '昨天讀了書')

    def test_generated_language_preserves_raw_fragments(self):
        from language import generated_prose
        text = '这个数据库适合研究。 `print("数据")` https://example.test/数据 「原始数据」'
        converted = generated_prose(text)
        self.assertIn('這個資料庫適合研究', converted)
        self.assertIn('`print("数据")`', converted)
        self.assertIn('https://example.test/数据', converted)
        self.assertIn('「原始数据」', converted)

    def test_no_cloud_fallback(self):
        from knowledge_worker import local_url
        with patch.dict(os.environ, {'LIFEOS_OLLAMA_URL': 'https://external.example'}):
            with self.assertRaises(ValueError):
                local_url()


def check_capture_database(runtime_connect):
    from fastapi import HTTPException
    import capture_api as api
    import knowledge_worker as worker
    from knowledge_api import create_review, ReviewRequest
    owner = 987654321
    with patch.dict(os.environ, {'LIFEOS_TELEGRAM_CHAT_ID': str(owner)}), \
         patch('capture_api.connect', runtime_connect), patch('knowledge_worker.connect', runtime_connect), \
         patch('knowledge_api.connect', runtime_connect):
        def incoming(mid, content):
            return api.Capture(user_id=owner, chat_id=owner, message_id=mid, content=content,
                               recorded_at=datetime(2026, 12, 5, 12, tzinfo=timezone.utc))
        pref = api.get_settings(owner, owner)
        api.put_settings(api.Settings(user_id=owner, chat_id=owner, mode='ask', timezone='Europe/Paris'))
        raw = api.capture(incoming(1, '/log 昨天跑步'))
        ident = raw['message']['id']
        assert raw['message']['journal_authorized'] and raw['message']['expires_at'] is None
        assert api.capture(incoming(1, '/log 昨天跑步'))['message']['id'] == ident
        assert api.get_settings(owner, owner)['mode'] == 'ask'
        # LLM failure never rolls back the separately committed raw journal.
        job, msg = worker.claim()
        assert msg['id'] == ident
        with patch('knowledge_worker.model', side_effect=RuntimeError('offline')):
            try:
                worker.run_job(job, msg)
            except RuntimeError:
                pass
        assert api.messages(owner, owner, True, 100)[0]['content'] == '/log 昨天跑步'
        result = {'records': [{'content': '跑步', 'source_excerpt': '昨天跑步', 'information_type': '事件',
                               'domains': ['健康與運動'], 'topics': ['跑步']}]}
        assert worker.finish(job, msg, result)
        assert not worker.finish(job, msg, result)
        rec = api.records(owner, owner, '', '', None, None, 'event', 'Europe/Paris', 100)[0]
        assert rec['occurred_date'] == date(2026, 12, 4)
        with patch('knowledge_api.model', return_value='使用者記錄跑步。'):
            review = create_review(ReviewRequest(user_id=owner, chat_id=owner, day=date(2026, 12, 4), period='day'))
        api.edit_record(rec['id'], api.RecordEdit(user_id=owner, chat_id=owner, expected_revision=1,
            occurred_date=date(2026, 12, 3), domains=['健康'], topics=['跑步'], confirm=True))
        with runtime_connect() as conn:
            assert conn.execute('SELECT stale FROM knowledge_reviews WHERE id=%s', (review['id'],)).fetchone()['stale']
        api.put_settings(api.Settings(user_id=owner, chat_id=owner, mode='auto', timezone='Asia/Taipei'))
        mixed = api.capture(incoming(2, '今天論文寫得不順，可以怎麼辦？'))
        assert not mixed['message']['journal_authorized']
        key = mixed['confirmation']['id']
        choice = api.Choice(user_id=owner, chat_id=owner, choice='both')
        assert api.confirm(key, choice) == api.confirm(key, choice)
        with runtime_connect() as conn:
            assert conn.execute('SELECT count(*) AS n FROM capture_jobs WHERE message_id=%s',
                                (mixed['message']['id'],)).fetchone()['n'] == 2
        for mid, text in [(3, '/q 什么是数据库？'), (4, '取消的內容'), (5, '逾期待確認')]:
            row = api.capture(incoming(mid, text))
            if mid == 4:
                api.confirm(row['confirmation']['id'], api.Choice(user_id=owner, chat_id=owner, choice='cancel'))
            if mid == 5:
                with runtime_connect() as conn:
                    conn.execute("UPDATE capture_confirmations SET expires_at=now()-interval '1 second' WHERE id=%s",
                                 (row['confirmation']['id'],))
                assert api.confirm(row['confirmation']['id'], choice)['state'] == 'expired'
        with runtime_connect() as conn:
            ask = conn.execute('SELECT id FROM capture_messages WHERE message_id=3').fetchone()['id']
            conn.execute("INSERT INTO concern_summaries(message_id,text,prompt_version) VALUES (%s,'曾詢問資料庫概念','test')", (ask,))
            conn.execute("UPDATE capture_messages SET expires_at=now()-interval '1 second' WHERE NOT journal_authorized")
        assert worker.purge() == 3
        assert len(api.concerns(owner, owner, 100)) == 1
        assert api.concerns(owner, owner, 100)[0]['source_purged']
        assert api.get_settings(owner, owner)['timezone'] == 'Asia/Taipei'
        assert next(r for r in api.messages(owner, owner, True, 100) if r['id'] == ident)['timezone'] == 'Europe/Paris'
        try:
            api.get_settings(owner + 1, owner)
            raise AssertionError('Unauthorized user accepted')
        except HTTPException as exc:
            assert exc.status_code == 403
        from knowledge_api import (create_entity, Entity, relate, Relationship, hybrid_search,
                                   merge_topics, MergeTopics, create_experiment, Experiment,
                                   experiment_outcome, Outcome)
        entity = create_entity(Entity(user_id=owner, chat_id=owner, kind='project', name='虛構訓練', confirm=True))
        link = Relationship(user_id=owner, chat_id=owner, record_id=rec['id'], entity_id=entity['id'], relation='相關', confirm=True)
        relate(link)
        relate(link)
        with patch.dict(os.environ, {'LIFEOS_EMBED_MODEL': ''}), patch('semantic_search.connect', runtime_connect):
            search = hybrid_search(owner, owner, '跑步', entity['id'])
            assert len(search['records']) == 1 and search['semantic_status'] == 'disabled'
        assert merge_topics(MergeTopics(user_id=owner, chat_id=owner, source='跑步', target='運動', confirm=True))['updated'] == 1
        experiment = create_experiment(Experiment(user_id=owner, chat_id=owner, observation='已記錄跑步',
            hypothesis='提早準備可能有幫助', action='下次事先準備鞋子', evidence_ids=[rec['id']], confirm=True))
        experiment_outcome(experiment['id'], Outcome(user_id=owner, chat_id=owner, outcome='虛構結果：沒有明顯差異',
            status='completed', confirm=True))
        with patch('review_scheduler.connect', runtime_connect), patch('knowledge_api.model', return_value='來源整理稿。'):
            from review_scheduler import enqueue_review, tick_review
            first = enqueue_review(owner, owner, date(2026, 12, 3), 'day', 'Europe/Paris')
            assert enqueue_review(owner, owner, date(2026, 12, 3), 'day', 'Europe/Paris')['id'] == first['id']
            assert tick_review()
            with runtime_connect() as conn:
                assert conn.execute('SELECT status FROM review_jobs WHERE id=%s', (first['id'],)).fetchone()['status'] == 'done'
        exported = api.export_capture(owner, owner)
        assert exported['knowledge_records'] and exported['concern_summaries']
        api.delete_message(ident, api.OwnerAction(user_id=owner, chat_id=owner, confirm=True))
        try:
            api.capture(incoming(1, '/log 昨天跑步'))
            raise AssertionError('Deleted source resurrected by replay')
        except HTTPException as exc:
            assert exc.status_code == 410
        with runtime_connect() as conn:
            assert not conn.execute('SELECT 1 FROM knowledge_records WHERE message_id=%s', (ident,)).fetchone()
            assert not conn.execute('SELECT 1 FROM knowledge_reviews WHERE id=%s', (review['id'],)).fetchone()
        check_capture_http(owner)
        from test_telegram import check_telegram_database
        check_telegram_database(runtime_connect, owner)
        print('PASS: capture persistence, mode override, dedup, local dates, evidence invalidation, confirmation idempotency, expiry, purge, ownership, export, deletion, HTTP auth/validation')


def check_capture_http(owner):
    import socket
    import threading
    import time
    import requests
    import uvicorn
    from api import app
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.listen(128)
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='error', lifespan='off'))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    base = f'http://127.0.0.1:{port}/life'
    headers = {'Authorization': 'Bearer ' + os.environ['LIFEOS_API_TOKEN']}
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.02)
        response = requests.get(base + '/settings', params={'user_id': owner, 'chat_id': owner}, timeout=5)
        assert response.status_code == 401
        response = requests.get(base + '/settings', headers=headers,
            params={'user_id': owner + 1, 'chat_id': owner}, timeout=5)
        assert response.status_code == 403
        response = requests.post(base + '/capture', headers=headers, json={'user_id': owner,
            'chat_id': owner, 'message_id': 100, 'content': '/log 測試', 'recorded_at': '2026-12-05T12:00:00'}, timeout=5)
        assert response.status_code == 422 and response.json()['detail'].startswith('輸入格式')
        payload = {'user_id': owner, 'chat_id': owner, 'message_id': 100,
                   'content': '/log 今天讀書', 'recorded_at': '2026-12-05T12:00:00Z'}
        one = requests.post(base + '/capture', headers=headers, json=payload, timeout=5)
        two = requests.post(base + '/capture', headers=headers, json=payload, timeout=5)
        assert one.status_code == two.status_code == 200 and one.json()['message']['id'] == two.json()['message']['id']
        assert one.json()['message']['journal_authorized']
        response = requests.get(base + '/export', headers=headers, params={'user_id': owner, 'chat_id': owner}, timeout=5)
        assert response.status_code == 200 and response.json()['capture_messages']
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


if __name__ == '__main__':
    unittest.main()
