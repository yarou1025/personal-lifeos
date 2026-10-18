from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from archive_whatsapp import sync


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'state.db'
        with closing(sqlite3.connect(self.source)) as db, db:
            db.executescript('''
                CREATE TABLE sessions(id TEXT, source TEXT, chat_id TEXT, profile_name TEXT);
                CREATE TABLE messages(id INTEGER,session_id TEXT,role TEXT,timestamp REAL,content TEXT,platform_message_id TEXT);
                INSERT INTO sessions VALUES ('life','whatsapp','self','lifeos');
                INSERT INTO sessions VALUES ('old','whatsapp','self',NULL);
                INSERT INTO sessions VALUES ('other','whatsapp','other','lifeos');
                INSERT INTO sessions VALUES ('work','cli','self','lifeos');
            ''')

    def add(self, ident, session='life', role='user', text='原始日記'):
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute('INSERT INTO messages VALUES (?,?,?,?,?,?)', (ident,session,role,1789428600,text,str(ident)))

    def test_filter_long_text_and_retry(self):
        text = '今天的記錄 "$HOME"\n' * 1000
        self.add(1, text=text)
        self.add(2, text=text)  # repeated text is still a separate message
        self.add(3, role='assistant', text='invented facts')
        self.add(4, session='other')
        self.add(5, session='work')
        self.add(6, session='old')
        result = sync(self.source, self.root / 'lifeos', 'self')
        self.assertEqual(result['total'], 3)
        self.assertEqual(sync(self.source, self.root / 'lifeos', 'self')['inserted'], 0)
        with closing(sqlite3.connect(self.root / 'lifeos/archive/whatsapp/archive.db')) as db, db:
            self.assertEqual(db.execute('SELECT content FROM messages WHERE source_id=1').fetchone()[0], text)
        exported = ''.join(p.read_text(encoding='utf-8') for p in (self.root / 'lifeos/archive').rglob('*.md'))
        self.assertEqual(exported.count(text), 2)
        self.assertNotIn('invented facts', exported)

    def test_export_failure_keeps_original_and_retries(self):
        self.add(1)
        with patch('archive_whatsapp.atomic_write', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                sync(self.source, self.root / 'lifeos', 'self')
        with closing(sqlite3.connect(self.root / 'lifeos/archive/whatsapp/archive.db')) as db, db:
            self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM dirty_days').fetchone()[0], 1)
        result = sync(self.source, self.root / 'lifeos', 'self')
        self.assertEqual(result['inserted'], 0)
        self.assertEqual(result['exported_days'], 1)

    def test_missing_source_does_not_create_empty_history(self):
        with self.assertRaises(FileNotFoundError):
            sync(self.root / 'missing.db', self.root / 'lifeos', 'self')


if __name__ == '__main__':
    unittest.main()
