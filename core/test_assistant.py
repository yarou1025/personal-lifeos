import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock
from datetime import datetime, timezone, timedelta
from assistant_worker import Worker, source_rows, text_content


class CaptureTests(unittest.TestCase):
    def test_content(self):
        self.assertEqual(text_content('一般聊天'), '一般聊天')
        self.assertEqual(text_content('[{"type":"text","text":"轉錄文字"},{"type":"image","url":"private"}]'), '轉錄文字')
        self.assertEqual(text_content(None), '')

    def test_source_isolation_and_read_only(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'state.db'
            conn = sqlite3.connect(path)
            conn.executescript('''
                CREATE TABLE sessions(id text,source text,profile_name text,chat_id text);
                CREATE TABLE messages(id integer,session_id text,content text,timestamp real,
                    platform_message_id text,role text);
                INSERT INTO sessions VALUES ('a','telegram','lifeos','123'),
                    ('b','telegram','lifeos','456'),('c','whatsapp','lifeos','123'),
                    ('d','telegram','default','123');
                INSERT INTO messages VALUES (1,'a','yes',100,'1','user'),
                    (2,'a','assistant',101,'2','assistant'),(3,'b','no',102,'3','user'),
                    (4,'c','no',103,'4','user'),(5,'d','no',104,'5','user');
            ''')
            conn.commit()
            conn.close()
            before = path.read_bytes()
            rows = source_rows(path, '123')
            self.assertEqual([r['content'] for r in rows], ['yes'])
            self.assertEqual(before, path.read_bytes())
            worker = Worker.__new__(Worker)
            worker.chat_id, worker.source = '123', path
            calls = []
            worker.api = lambda *args, **kwargs: calls.append(kwargs['json'])
            self.assertEqual(worker.capture(), 1)
            worker.capture()
            self.assertEqual(calls[0], calls[1])
            self.assertEqual(calls[0]['external_id'], 'chat:123:message:1')
            self.assertEqual(calls[0]['payload']['capture'], 'persisted_user_text')

    def test_summary_links_sources_and_has_no_tools(self):
        worker = Worker.__new__(Worker)
        worker.chat_id, worker.source = '123', 'unused'
        now = datetime.now(timezone.utc)
        events = [{'id': 'fictional-source', 'occurred_at': (now - timedelta(hours=1)).isoformat(),
                   'raw_text': '討論時間規劃', 'payload': {'session_id': 's', 'capture': 'persisted_user_text'}}]
        saved = []

        def api(method, path, **kwargs):
            if path == '/summary-pending':
                return events
            if method == 'GET':
                return []
            saved.append(kwargs['json'])
            return {'id': 'summary'}

        worker.api = api
        response = Mock()
        response.json.return_value = {'message': {'content': json.dumps({'title': '規劃討論', 'text': '僅討論，尚未確認執行。'})}}
        with patch.dict('os.environ', {'LIFEOS_AUTO_SUMMARIES': 'true'}), \
             patch('assistant_worker.source_rows', return_value=[{'session_id': 's', 'timestamp': (now - timedelta(hours=1)).timestamp()}]), \
             patch('assistant_worker.requests.post', return_value=response) as model:
            self.assertEqual(worker.summarize(), 1)
            self.assertEqual(saved[0]['source_event_ids'], ['fictional-source'])
            self.assertNotIn('tools', model.call_args.kwargs['json'])
            self.assertNotIn('headers', model.call_args.kwargs)
            # Inference failure must not mark any source as summarized.
            saved.clear()
            model.side_effect = RuntimeError('offline')
            with self.assertRaises(RuntimeError):
                worker.summarize()
            self.assertEqual(saved, [])

    def test_active_conversation_is_not_summarized(self):
        worker = Worker.__new__(Worker)
        worker.chat_id, worker.source = '123', 'unused'
        now = datetime.now(timezone.utc)
        worker.api = lambda *a, **kw: [{'id': 's1', 'occurred_at': now.isoformat(), 'raw_text': 'hi',
            'payload': {'session_id': 's', 'capture': 'persisted_user_text'}}]
        with patch.dict('os.environ', {'LIFEOS_AUTO_SUMMARIES': 'true'}), \
             patch('assistant_worker.source_rows', return_value=[{'session_id': 's', 'timestamp': now.timestamp()}]), \
             patch('assistant_worker.requests.post') as model:
            self.assertEqual(worker.summarize(), 0)
            model.assert_not_called()

    def test_disabled_summary_does_not_call_model(self):
        worker = Worker.__new__(Worker)
        with patch.dict('os.environ', {'LIFEOS_AUTO_SUMMARIES': 'false'}), patch('requests.post') as post:
            self.assertEqual(worker.summarize(), 0)
            post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
