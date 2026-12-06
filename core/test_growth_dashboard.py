"""Synthetic UI only; never opens the live API or changes real goals."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import requests
from streamlit.testing.v1 import AppTest


class GrowthDashboardTests(unittest.TestCase):
    def test_views_do_not_write_and_skill_creation_requires_consent(self):
        skill_id = '11111111-1111-1111-1111-111111111111'
        goal_id = '22222222-2222-2222-2222-222222222222'
        skills = [{'id': skill_id, 'name': '法文', 'parent_id': None, 'description': 'Fictional category'}]
        goals = [{'id': goal_id, 'title': '虛構學習目標', 'description': '', 'skill_id': skill_id,
                  'status': 'active', 'due_date': None, 'update_id': None}]
        writes = []

        def response(data):
            r = requests.Response()
            r.status_code = 200
            r._content = json.dumps(data).encode()
            return r

        def fake_get(url, **kwargs):
            if url.endswith('/skills'):
                return response(skills)
            if url.endswith('/goals'):
                return response(goals)
            if url.endswith('/growth/overview'):
                return response({'actual_activity_count': 0, 'planned_activity_count': 0,
                    'actual_covered_minutes': 0, 'actual_unknown_duration_count': 0,
                    'evidence_counts': {'journal': 0, 'time': 0, 'photo': 0, 'summary': 0, 'event': 0},
                    'notice': 'Fictional test: no inferred progress'})
            return response([])

        def fake_post(url, **kwargs):
            writes.append((url, kwargs['json']))
            if url.endswith('/events'):
                return response({'id': '33333333-3333-3333-3333-333333333333'})
            self.assertTrue(url.endswith('/skills'))
            if len(skills) == 1:
                skills.append({'id': '44444444-4444-4444-4444-444444444444',
                    'name': kwargs['json']['name'], 'parent_id': None, 'description': ''})
            return response({'id': skills[-1]['id']})

        with patch('requests.get', side_effect=fake_get), patch('requests.post', side_effect=fake_post):
            app = AppTest.from_file(str(Path(__file__).with_name('dashboard.py')), default_timeout=10).run()
            next(r for r in app.radio if r.label == '資料').set_value('技能樹 / 目標表')
            app.text_input[0].set_value('fictional-token').run()
            self.assertFalse(app.exception)
            self.assertEqual(writes, [])
            self.assertTrue(any('法文' in t.value for t in app.text))
            next(x for x in app.text_input if x.label == '技能／分類名稱，例如程式或法文').set_value('程式')
            next(x for x in app.button if x.label == '建立技能分類').click().run()
            self.assertEqual(writes, [])  # Submit without consent does not write.
            next(x for x in app.checkbox if x.label == '確認建立這項技能分類，不代表已精通').check()
            next(x for x in app.button if x.label == '建立技能分類').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(writes), 2)
            self.assertEqual(writes[1][1]['name'], '程式')
            self.assertTrue(writes[1][1]['confirm'])
            self.assertEqual(writes[0][1]['payload']['capture'], 'growth_form')
            self.assertEqual(goals[0]['status'], 'active')
            skills.clear()
            goals.clear()
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(writes), 2)  # Empty first-use view does not seed fictional data.


if __name__ == '__main__':
    unittest.main()
