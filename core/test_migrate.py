from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from migrate import snapshot, records


class MigrationTests(unittest.TestCase):
    def test_snapshot_preserves_source_and_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, legacy, target = root / 'old', root / 'legacy', root / 'snapshot'
            (old / 'db').mkdir(parents=True)
            (old / 'archive/whatsapp').mkdir(parents=True)
            legacy.mkdir()
            (legacy / 'plan.md').write_text('Tomorrow run 10km', encoding='utf-8')
            with closing(sqlite3.connect(old / 'db/lifeos.db')) as conn, conn:
                conn.execute('CREATE TABLE journal_entries(id,timestamp,date,raw_text,meta_json)')
                conn.execute("INSERT INTO journal_entries VALUES ('j1','2026-10-25T12:00:00+02:00','2026-10-25','Fictional journal','{}')")
            with closing(sqlite3.connect(old / 'archive/whatsapp/archive.db')) as conn, conn:
                conn.execute('CREATE TABLE messages(source_id, timestamp,content)')
                conn.executemany('INSERT INTO messages VALUES (?, ?, ?)', [(1, 1792922400, 'Same'), (2, 1792922400, 'Same')])
            before = (old / 'db/lifeos.db').read_bytes()
            snapshot(old, legacy, target)
            result = list(records(target))
            self.assertEqual(before, (old / 'db/lifeos.db').read_bytes())
            self.assertEqual(len(result), 4)
            self.assertEqual(sum(bool(r['journal_date']) for r in result), 1)
            self.assertEqual(len({r['external_id'] for r in result if r['source'] == 'whatsapp'}), 2)
            document = next(r for r in result if r['source'] == 'legacy_file')
            self.assertIsNone(document['journal_date'])
            self.assertEqual(document['payload']['classification'], 'unreviewed_source_document')
            self.assertTrue((target / 'manifest.json').is_file())
            with self.assertRaises(FileExistsError):
                snapshot(old, legacy, target)


if __name__ == '__main__':
    unittest.main()
