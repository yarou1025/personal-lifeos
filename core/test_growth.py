"""Synthetic growth tests; HTTP checks run only inside the disposable test DB."""
from datetime import datetime, timezone, timedelta
import unittest
from growth_api import covered_minutes
from growth_dashboard import skill_tree_lines


class GrowthTests(unittest.TestCase):
    def test_overlap_union(self):
        at = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
        self.assertEqual(covered_minutes([]), 0)
        self.assertEqual(covered_minutes([(at, at+timedelta(hours=2)),
            (at+timedelta(hours=1), at+timedelta(hours=3)), (at, at+timedelta(hours=2))]), 180)

    def test_tree_handles_missing_parents_without_looping(self):
        rows = [{'id': 'a', 'parent_id': None, 'name': '學習'},
                {'id': 'b', 'parent_id': 'a', 'name': '程式'},
                {'id': 'c', 'parent_id': 'not-on-page', 'name': '法文'}]
        lines = skill_tree_lines(rows)
        self.assertEqual(len(lines), 3)
        self.assertIn('  └─ 程式', lines)
        cycle = [{'id': 'a', 'parent_id': 'b', 'name': 'A'}, {'id': 'b', 'parent_id': 'a', 'name': 'B'}]
        self.assertEqual(len(skill_tree_lines(cycle)), 2)


def check_growth_http(event_id, journal_id, runtime_connect):
    import os
    import socket
    import threading
    import time
    import uuid
    from unittest.mock import patch
    import requests
    import uvicorn
    from api import app
    from storage import connect

    with connect() as conn:
        photo_id = conn.execute('SELECT id FROM photos').fetchone()['id']
        summary_id = conn.execute('SELECT id FROM discussion_summaries').fetchone()['id']
        times = {r['external_id']: str(r['id']) for r in conn.execute('SELECT id,external_id FROM time_entries').fetchall()}
    source = str(event_id)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.listen(128)
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port,
        access_log=False, log_level='error', lifespan='off'))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    base = f'http://127.0.0.1:{port}'
    headers = {'Authorization': 'Bearer ' + os.environ['LIFEOS_API_TOKEN']}

    def post(path, payload, status=200):
        response = requests.post(base + path, json=payload, headers=headers, timeout=15)
        assert response.status_code == status, (path, response.status_code)
        return response.json()

    def get(path, **params):
        response = requests.get(base + path, params=params, headers=headers, timeout=15)
        assert response.status_code == 200, (path, response.status_code)
        return response.json()

    with patch('growth_api.connect', runtime_connect), patch('api.connect', runtime_connect):
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            for path in ('/skills', '/goals', '/growth/links', '/growth/overview'):
                assert requests.get(base + path, timeout=5).status_code == 401
            root_payload = {'external_id': 'test:skill:root', 'name': '學習', 'source_event_id': source, 'confirm': True}
            post('/skills', root_payload | {'confirm': False}, 400)
            post('/skills', root_payload | {'name': ' '}, 422)
            post('/skills', root_payload | {'parent_id': str(uuid.uuid4())}, 404)
            root = post('/skills', root_payload)['id']
            assert post('/skills', root_payload)['id'] == root
            post('/skills', root_payload | {'name': 'Changed'}, 409)
            child = post('/skills', root_payload | {'external_id': 'test:skill:child', 'name': '程式', 'parent_id': root})['id']
            other = post('/skills', root_payload | {'external_id': 'test:skill:other', 'name': '法文', 'parent_id': root})['id']
            goal_payload = {'external_id': 'test:goal:1', 'title': '完成虛構課程', 'description': 'Fictional goal',
                'source_event_id': source, 'skill_id': child, 'due_date': '2026-12-31', 'confirm': True}
            post('/goals', goal_payload | {'confirm': False}, 400)
            goal = post('/goals', goal_payload)['id']
            assert post('/goals', goal_payload)['id'] == goal
            post('/goals', goal_payload | {'title': 'Changed'}, 409)
            assert get('/goals')[0]['status'] == 'active'
            assert get('/growth/overview', skill_id=child)['actual_covered_minutes'] == 0
            overlap = post('/time', {'external_id': 'test:time:overlap', 'source_event_id': source,
                'kind': 'actual', 'activity': '虛構程式練習', 'activity_date': '2026-10-24', 'timezone': 'Europe/Paris',
                'started_at': '2026-10-24T09:00:00+02:00', 'ended_at': '2026-10-24T11:00:00+02:00'})['id']
            index = 0

            def link(kind, target, skill=None, goal_id=None, **extra):
                nonlocal index
                index += 1
                payload = {'external_id': f'test:link:{index}', 'target_type': kind, 'target_id': str(target),
                    'skill_id': skill, 'goal_id': goal_id, 'instruction_event_id': source, 'confirm': True} | extra
                return post('/growth/links', payload)

            first = link('time', times['test:time:1'], child)
            duplicate = link('time', times['test:time:1'], child)
            assert first['id'] == duplicate['id']  # Even a new request ID cannot duplicate association.
            link('time', times['test:time:1'], goal_id=goal)  # Same underlying activity, counted once in skill rollup.
            overlapping_link = link('time', overlap, child)['id']
            link('time', times['test:plan:1'], goal_id=goal)
            link('time', times['test:unknown:1'], child, goal)
            link('journal', journal_id, child, goal)
            link('photo', photo_id, child)
            link('summary', summary_id, root)
            link('event', source, other)
            bad = {'external_id': 'test:bad-link', 'target_type': 'time', 'target_id': overlap,
                   'skill_id': other, 'goal_id': goal, 'instruction_event_id': source, 'confirm': True}
            post('/growth/links', bad, 422)
            post('/growth/links', bad | {'skill_id': child, 'target_id': str(uuid.uuid4())}, 404)
            post('/growth/links', bad | {'skill_id': None, 'goal_id': None}, 422)
            post('/growth/links', bad | {'target_type': 'arbitrary_table'}, 422)
            for scope in (root, child):
                metrics = get('/growth/overview', skill_id=scope)
                assert metrics['actual_covered_minutes'] == 180
                assert metrics['actual_activity_count'] == 3
                assert metrics['planned_activity_count'] == 1
                assert metrics['actual_unknown_duration_count'] == 1
                assert metrics['evidence_counts']['journal'] == 1
            assert get('/growth/overview', goal_id=goal)['actual_covered_minutes'] == 120
            linked = get('/growth/links', goal_id=goal)
            assert all(r['source_event_ids'] == [source] for r in linked)
            assert get('/events/' + source)['raw_text'] == 'Fictional test'
            assert requests.get(base + '/events/' + source, timeout=5).status_code == 401
            assert get('/goals')[0]['status'] == 'active'  # Evidence never auto-completes a goal.
            state = {'external_id': 'test:state:1', 'active': False, 'instruction_event_id': source,
                     'note': 'Incorrect classification', 'confirm': True}
            path = '/growth/links/' + overlapping_link + '/state'
            post(path, state | {'confirm': False}, 400)
            state_id = post(path, state)['id']
            assert post(path, state)['id'] == state_id
            assert get('/growth/overview', skill_id=child)['actual_covered_minutes'] == 120
            inactive = get('/growth/links', skill_id=child, include_inactive=True)
            assert any(r['id'] == overlapping_link and not r['active'] for r in inactive)
            post(path, state | {'external_id': 'test:stale', 'active': True}, 409)
            post(path, state | {'external_id': 'test:restore', 'active': True, 'expected_state_id': state_id})
            assert get('/growth/overview', skill_id=child)['actual_covered_minutes'] == 180
            update = {'external_id': 'test:goal-update:1', 'title': '更新的虛構目標', 'description': '',
                'due_date': None, 'status': 'completed', 'note': '測試使用者明確確認完成',
                'source_event_id': source, 'confirm': True}
            path = '/goals/' + goal + '/updates'
            post(path, update | {'confirm': False}, 400)
            post(path, update | {'note': ' '}, 422)
            post(path, update | {'status': 'guessed'}, 422)
            post(path, update | {'progress_percent': 100}, 422)
            revision = post(path, update)['id']
            assert post(path, update)['id'] == revision
            latest = get('/goals', q='更新')[0]
            assert latest['due_date'] is None and latest['status'] == 'completed' and latest['update_id'] == revision
            history = get('/goals/' + goal + '/updates')
            assert len(history) == 1 and history[0]['source_event_id'] == source
            post(path, update | {'external_id': 'test:stale-update'}, 409)
            post(path, update | {'note': 'Changed'}, 409)
            result = get('/export')
            assert len(result['skills']) == 3 and len(result['goal_updates']) == 1
            assert len(result['growth_link_states']) == 2
            assert len(result['photos']) == 1 and len(result['time_entries']) == 4
            assert result['goals'][0]['due_date'] == '2026-12-31'  # Initial record not overwritten.
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            sock.close()
    print('PASS: growth HTTP auth, runtime writes, hierarchy, source FKs, dedup, parent rollup, overlap/unknown/planned separation, explicit goal state, revisions, unlink/restore, export')


if __name__ == '__main__':
    unittest.main()
