from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import manage


class ManageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.home = self.root / 'home'
        self.home.mkdir()
        for name, rel in manage.FILES.items():
            target = self.home / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('synthetic configuration', encoding='utf-8')
        (self.repo / 'docker-compose.yml').write_text('services: {}', encoding='utf-8')
        self.patcher = patch.object(manage, 'REPO', self.repo)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_capture_excludes_credentials_and_refuses_overwrite(self):
        (self.home / '.env').write_text('SYNTHETIC_SECRET=do-not-copy', encoding='utf-8')
        manage.capture(self.home)
        self.assertFalse((self.repo / 'local/.env').exists())
        with self.assertRaises(FileExistsError):
            manage.capture(self.home)

    def test_consistent_sqlite_backup(self):
        manage.capture(self.home)
        source = self.home / 'profiles/lifeos/lifeos/db/lifeos.db'
        source.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(source)) as db, db:
            db.execute('CREATE TABLE example(text TEXT)')
            db.execute("INSERT INTO example VALUES ('synthetic')")
        dest = manage.backup(self.home)
        copied = dest / source.relative_to(self.home)
        with closing(sqlite3.connect(copied)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(db.execute('SELECT text FROM example').fetchone()[0], 'synthetic')

    def test_apply_refuses_running_gateway(self):
        with patch.object(manage.subprocess, 'check_output', return_value='hermes\n'):
            with self.assertRaises(RuntimeError):
                manage.apply(self.home)


if __name__ == '__main__':
    unittest.main()
