"""Synthetic Streamlit smoke test; never connects to the running API."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import requests
from streamlit.testing.v1 import AppTest
from test_photos import sample_photo
from photos import prepare_photo


class PhotoDashboardTests(unittest.TestCase):
    def test_gallery_and_journal_attachment_render(self):
        journal_id = '22222222-2222-2222-2222-222222222222'
        photo_id = '33333333-3333-3333-3333-333333333333'
        preview = prepare_photo(sample_photo())['preview']
        photo = {'id': photo_id, 'activity_date': '2026-10-25', 'caption': 'Fictional photo',
                 'annotation_id': 1, 'journal_id': journal_id, 'source_occurred_at': '2026-10-26T12:00:00Z',
                 'saved_at': '2026-10-26T12:01:00Z', 'width': 12, 'height': 8,
                 'byte_size': 700, 'source_event_id': '11111111-1111-1111-1111-111111111111',
                 'mime_type': 'image/jpeg'}
        journal = {'id': journal_id, 'entry_date': '2026-10-25', 'text': 'Fictional journal'}

        def fake_get(url, **kwargs):
            self.assertEqual(kwargs['headers']['Authorization'], 'Bearer fictional-token')
            response = requests.Response()
            response.status_code = 200
            if url.endswith('/preview'):
                response._content = preview
            else:
                response._content = json.dumps([journal] if url.endswith('/journal') else [photo]).encode()
            return response

        with patch('requests.get', side_effect=fake_get), patch('requests.post') as post:
            app = AppTest.from_file(str(Path(__file__).with_name('dashboard.py')), default_timeout=10).run()
            self.assertFalse(app.exception)
            next(r for r in app.radio if r.label == '資料').set_value('日記')
            app.text_input[0].set_value('fictional-token').run()
            self.assertFalse(app.exception)
            next(c for c in app.checkbox if c.label == '顯示這篇日記的照片附件').check().run()
            self.assertFalse(app.exception)  # No nested expander/form exception.
            app.radio[0].set_value('照片附件').run()
            self.assertFalse(app.exception)
            self.assertTrue(any(s.value == '照片附件' for s in app.subheader))
            post.assert_not_called()  # Viewing is not consent to save or change anything.


if __name__ == '__main__':
    unittest.main()
