"""Host-side PostgreSQL dump and optional restore verification into a throwaway DB.
Backups contain personal data. Store off-device in encrypted storage separately.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from datetime import datetime, timezone
import uuid

COMPOSE = ['docker', 'compose', '-f', str(Path(__file__).resolve().parent / 'compose.yml'), 'exec', '-T', 'postgres']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    target = args.directory / (datetime.now(timezone.utc).strftime('lifeos-%Y%m%dT%H%M%S.%fZ') + '.dump')
    with target.open('xb') as output:
        subprocess.run(COMPOSE + ['pg_dump', '-U', 'lifeos_owner', '-d', 'lifeos', '-Fc'], stdout=output, check=True)
    photo_count = None
    capture_counts = None
    if args.verify:
        name = 'lifeos_restore_' + uuid.uuid4().hex
        subprocess.run(COMPOSE + ['createdb', '-U', 'lifeos_owner', name], check=True)
        try:
            with target.open('rb') as input_file:
                subprocess.run(COMPOSE + ['pg_restore', '-U', 'lifeos_owner', '-d', name, '--exit-on-error', '--no-owner'], stdin=input_file, check=True)
            query = 'SELECT (SELECT count(*) FROM raw_events),(SELECT count(*) FROM journal_entries);'
            result = subprocess.check_output(COMPOSE + ['psql', '-U', 'lifeos_owner', '-d', name, '-Atc', query], text=True).strip()
            print('Restored event|journal counts:', result)
            has_photos = subprocess.check_output(COMPOSE + ['psql', '-U', 'lifeos_owner', '-d', name, '-Atc',
                "SELECT to_regclass('public.photos') IS NOT NULL;"], text=True).strip() == 't'
            if has_photos:
                check = subprocess.check_output(COMPOSE + ['psql', '-U', 'lifeos_owner', '-d', name, '-Atc',
                    "SELECT count(*),count(*) FILTER (WHERE encode(sha256(original),'hex') <> sha256) FROM photos;"],
                    text=True).strip()
                count, invalid = map(int, check.split('|'))
                if invalid:
                    raise RuntimeError('Restored photo original hash verification failed')
                photo_count = count
                print('Restored photo originals with verified SHA-256:', count)
            has_capture = subprocess.check_output(COMPOSE + ['psql', '-U', 'lifeos_owner', '-d', name, '-Atc',
                "SELECT to_regclass('public.capture_messages') IS NOT NULL;"], text=True).strip() == 't'
            if has_capture:
                tables = ('capture_messages', 'knowledge_records', 'capture_confirmations', 'capture_jobs')
                query = 'SELECT ' + ','.join('(SELECT count(*) FROM ' + table + ')' for table in tables)
                counts = subprocess.check_output(COMPOSE + ['psql', '-U', 'lifeos_owner', '-d', name, '-Atc', query], text=True).strip()
                capture_counts = dict(zip(tables, map(int, counts.split('|'))))
                print('Restored independent capture/knowledge counts:', capture_counts)
        finally:
            subprocess.run(COMPOSE + ['dropdb', '-U', 'lifeos_owner', name], check=True)
    target.with_suffix('.json').write_text(json.dumps({'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
        'restore_verified': args.verify, 'verified_photo_count': photo_count,
        'verified_capture_counts': capture_counts}, indent=2), encoding='utf-8')
    print('Private backup:', target)


if __name__ == '__main__':
    main()
