"""Integration checks in a throwaway PostgreSQL database, never the live DB."""
import os
import subprocess
import uuid
from unittest.mock import patch
from datetime import datetime, timezone, date
import psycopg
from psycopg import sql


def main():
    os.environ.setdefault('LIFEOS_API_TOKEN', uuid.uuid4().hex)
    original = os.environ['DATABASE_URL']
    name = 'lifeos_test_' + uuid.uuid4().hex
    admin = psycopg.connect(original, autocommit=True)
    admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    try:
        os.environ['DATABASE_URL'] = original.rsplit('/', 1)[0] + '/' + name
        # Runtime role is cluster-global; test schema in the isolated DB only.
        subprocess.run(['alembic', 'upgrade', '0001'], check=True)
        # 0002 provisions an existing cluster-global role; do not recreate or rotate it.
        subprocess.run(['alembic', 'stamp', '0002'], check=True)
        # Reproduce 0002's per-database grants without changing cluster credentials.
        with psycopg.connect(os.environ['DATABASE_URL']) as test_conn:
            test_conn.execute('''
                GRANT USAGE ON SCHEMA public TO lifeos_app;
                GRANT SELECT, INSERT ON raw_events, journal_entries, journal_revisions TO lifeos_app;
                GRANT UPDATE(text) ON journal_entries TO lifeos_app;
                GRANT USAGE, SELECT ON SEQUENCE journal_revisions_id_seq TO lifeos_app;
            ''')
        subprocess.run(['alembic', 'upgrade', 'head'], check=True)
        from storage import connect, save_event, save_journal
        from api import create_event, Event, list_journal, revise, Revision, authenticate
        from fastapi import HTTPException
        try:
            authenticate(None)
            raise AssertionError('Unauthenticated request accepted')
        except HTTPException as exc:
            assert exc.status_code == 401
        event = Event(source='telegram', external_id='fictional:1', raw_text='Fictional test', occurred_at=datetime.now(timezone.utc))
        ident = create_event(event)['id']
        assert ident == create_event(event)['id']
        with connect() as conn:
            journal = save_journal(conn, ident, date(2026, 10, 25), event.raw_text)
            assert journal == save_journal(conn, ident, date(2026, 10, 25), event.raw_text)
        try:
            create_event(event.model_copy(update={'raw_text': 'Changed'}))
            raise AssertionError('Conflicting raw event accepted')
        except HTTPException as exc:
            assert exc.status_code == 409
        revise(journal, Revision(text='Corrected', expected_text=event.raw_text, confirm=True))
        with connect() as conn:
            assert conn.execute('SELECT raw_text FROM raw_events').fetchone()['raw_text'] == event.raw_text
            assert conn.execute('SELECT text FROM journal_entries').fetchone()['text'] == 'Corrected'
            assert conn.execute('SELECT count(*) AS n FROM journal_revisions').fetchone()['n'] == 1
        try:
            revise(journal, Revision(text='Stale', expected_text=event.raw_text, confirm=True))
            raise AssertionError('Stale update accepted')
        except HTTPException as exc:
            assert exc.status_code == 409
        from api import (TimeEntry, DiscussionSummary, create_time, list_time,
                         create_summary, list_summaries, export)
        from pydantic import ValidationError
        sample = dict(external_id='test:time:1', source_event_id=ident, kind='actual',
                      activity='跑步', activity_date='2026-10-24', timezone='Europe/Paris',
                      started_at='2026-10-24T08:00:00+02:00', ended_at='2026-10-24T10:00:00+02:00')
        activity = TimeEntry(**sample)

        def runtime_connect():
            conn = connect()
            conn.execute('SET ROLE lifeos_app')
            return conn

        with patch('api.connect', runtime_connect):
            assert create_time(activity) == create_time(activity)
        for changes in ({'kind': 'done'}, {'ended_at': None},
                        {'ended_at': '2026-10-24T07:00:00+02:00'},
                        {'activity_date': '2026-10-25'}, {'timezone': 'not/a/timezone'},
                        {'started_at': '2026-10-24T08:00:00'},
                        {'started_at': '2026-10-24T08:00:00+08:00'}):
            try:
                TimeEntry(**(sample | changes))
                raise AssertionError('Invalid time accepted')
            except ValidationError:
                pass
        try:
            create_time(TimeEntry(**(sample | {'activity': 'Changed'})))
            raise AssertionError('Conflicting time retry accepted')
        except HTTPException as exc:
            assert exc.status_code == 409
        create_time(TimeEntry(**(sample | {'external_id': 'test:plan:1', 'kind': 'planned'})))
        create_time(TimeEntry(**(sample | {'external_id': 'test:unknown:1',
                                         'started_at': None, 'ended_at': None})))
        rows = list_time(None, None, 'actual', 100, 0)
        assert len(rows) == 2 and {r['duration_minutes'] for r in rows} == {120, None}
        assert all(r['recorded_at'].date() != r['activity_date'] for r in rows)
        summary = DiscussionSummary(external_id='test:summary:1', title='時間規劃討論',
                                    text='使用者討論了跑步時間，非完成證明。', source_event_ids=[ident])
        with patch('api.connect', runtime_connect):
            assert create_summary(summary) == create_summary(summary)
        assert list_summaries('', 100, 0)[0]['source_event_ids'] == [ident]
        try:
            create_summary(summary.model_copy(update={'text': 'Changed'}))
            raise AssertionError('Conflicting summary accepted')
        except HTTPException as exc:
            assert exc.status_code == 409
        try:
            create_summary(summary.model_copy(update={'source_event_ids': [uuid.uuid4()]}))
            raise AssertionError('Missing source accepted')
        except HTTPException as exc:
            assert exc.status_code == 404
        from test_photos import check_photo_http
        check_photo_http(ident, journal, runtime_connect)
        for table in ('time_entries', 'discussion_summaries', 'summary_sources', 'photos', 'photo_annotations',
                      'skills', 'goals', 'goal_updates', 'growth_links', 'growth_link_states'):
            try:
                with connect() as conn:
                    conn.execute('SET ROLE lifeos_app')
                    conn.execute('DELETE FROM ' + table)
                raise AssertionError('Runtime deletion allowed')
            except psycopg.errors.InsufficientPrivilege:
                pass
        result = export()
        assert len(result['time_entries']) == 3 and len(result['summary_sources']) == 1
        assert result['raw_events'][0]['raw_text'] == event.raw_text
        from test_growth import check_growth_http
        check_growth_http(ident, journal, runtime_connect)
        from test_capture import check_capture_database
        check_capture_database(runtime_connect)
        print('PASS: migrations, auth, dedup/conflicts, revisions, time validation, planned/actual separation, summary sources, export')
    finally:
        os.environ['DATABASE_URL'] = original
        admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        admin.close()


if __name__ == '__main__':
    main()
