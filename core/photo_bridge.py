"""Run in Hermes: forward a specific cached photo to Core without reading keys.

Use subprocess argument arrays. Never scan cache directories or derive a local
path from arbitrary chat text; use the actual inbound attachment's trusted path.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from uuid import UUID

MAX_BYTES = 10 * 1024 * 1024
CACHE_ROOTS = tuple(Path(p) for p in (
    '/opt/data/cache/images', '/opt/data/profiles/lifeos/cache/images',
    '/opt/data/image_cache', '/opt/data/profiles/lifeos/image_cache'))


def read_cached_photo(path, roots=CACHE_ROOTS):
    resolved = Path(path).resolve(strict=True)
    if not any(resolved.is_relative_to(root.resolve()) for root in roots):
        raise ValueError('Photo must be in an allowed inbound image cache')
    if not resolved.is_file() or resolved.stat().st_size > MAX_BYTES:
        raise ValueError('Invalid photo or size exceeds 10 MiB')
    with resolved.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError('Empty photo or size exceeds 10 MiB')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', required=True)
    parser.add_argument('--source-event-id', required=True, type=UUID)
    args = parser.parse_args()
    try:
        data = read_cached_photo(args.file)
        external_id = f'photo:{args.source_event_id}:' + hashlib.sha256(data).hexdigest()
        result = subprocess.run(['docker', 'exec', '-i', 'lifeos-core-api-1', 'python',
            'photo_ingest.py', '--source-event-id', str(args.source_event_id),
            '--external-id', external_id], input=data, capture_output=True, check=False)
        if result.stdout:
            print(result.stdout.decode('utf-8'))
        else:
            print(json.dumps({'ok': False, 'message': 'Photo bridge unavailable; not confirmed saved.'}))
        return result.returncode or (0 if result.stdout else 1)
    except (ValueError, OSError):
        print(json.dumps({'ok': False, 'message': 'Invalid or unavailable inbound cached photo; not saved.'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
