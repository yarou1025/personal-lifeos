"""Synthetic UI checks: browsing never sends mutations to the service."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import requests
from streamlit.testing.v1 import AppTest


class PersonalDashboardTests(unittest.TestCase):
    def test_all_pages_read_only_until_explicit_submission(self):
        writes = []

        def fake_request(method, url, **kwargs):
            if method != 'GET':
                writes.append((method, url, kwargs))
            data = {'mode': 'auto', 'timezone': 'Asia/Taipei'} if url.endswith('/settings') else []
            response = requests.Response()
            response.status_code = 200
            response._content = json.dumps(data).encode()
            return response

        with patch('requests.request', side_effect=fake_request), patch('requests.get', return_value=fake_request('GET', '/journal')):
            app = AppTest.from_file(str(Path(__file__).with_name('dashboard.py')), default_timeout=10).run()
            app.text_input[0].set_value('fictional-token').run()
            next(r for r in app.radio if r.label == '資料').set_value('Personal LifeOS').run()
            self.assertFalse(app.exception)
            for page in ['萃取檢查／搜尋', '混合搜尋／關聯', '主題', '回顧', '關注主題', '生活實驗', '處理工作', '設定／匯出']:
                next(r for r in app.radio if r.label == '管理頁面').set_value(page).run()
                self.assertFalse(app.exception, page)
            self.assertEqual(writes, [])


if __name__ == '__main__':
    unittest.main()
