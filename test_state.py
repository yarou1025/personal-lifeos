"""Tests of the reference state helper; all writes go to temporary directories."""
from contextlib import closing
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


class StateTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('lifeos_state', os.environ.get(
            'LIFEOS_STATE_SCRIPT', str(Path(__file__).with_name('lifeos_state.py'))))
        self.state = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.state)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {'LIFEOS_ROOT': self.temp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.conn = self.state.connect()
        self.addCleanup(self.conn.close)
        self.state.init_db(self.conn)

    def test_journal_keeps_original_in_database_and_file(self):
        text = '今天很累。\n明天再試，不確定結果。'
        result = self.state.append_journal(self.conn, text)
        self.assertTrue(result['ok'])
        self.assertEqual(self.conn.execute('SELECT raw_text FROM journal_entries').fetchone()[0], text)
        self.assertIn(text, Path(result['path']).read_text(encoding='utf-8'))

    def test_file_failure_still_retains_journal_in_database(self):
        with patch.object(self.state, 'journal_path', side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):
                self.state.append_journal(self.conn, '原文仍在')
        self.assertEqual(self.conn.execute('SELECT raw_text FROM journal_entries').fetchone()[0], '原文仍在')

    def test_expired_proposal_cannot_be_approved(self):
        pending = self.state.propose_notes(self.conn, '原文', [{'type':'moment', 'title':'片段', 'body':'原文'}])
        self.conn.execute("UPDATE pending_notes SET expires_at='2000-01-01T00:00:00+01:00'")
        self.conn.commit()
        self.assertFalse(self.state.confirm_notes(self.conn, pending['id'])['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM memories').fetchone()[0], 0)

    def test_archive_reply_suppresses_nudge(self):
        self.state.mark_morning_sent(self.conn)
        self.assertTrue(self.state.should_nudge(self.conn)['should_nudge'])
        archive = Path(self.temp.name) / 'archive/whatsapp/archive.db'
        archive.parent.mkdir(parents=True)
        import sqlite3
        with closing(sqlite3.connect(archive)) as db, db:
            db.execute('CREATE TABLE messages (day TEXT)')
            db.execute('INSERT INTO messages VALUES (?)', (self.state.today_str(),))
        self.assertFalse(self.state.should_nudge(self.conn)['should_nudge'])


if __name__ == '__main__':
    unittest.main()
