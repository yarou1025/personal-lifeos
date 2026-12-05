"""Run only inside API container: receive bounded photo bytes over stdin."""
import argparse
import json
import os
import sys
from uuid import UUID
import requests
from photos import MAX_PHOTO_BYTES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-event-id', required=True, type=UUID)
    parser.add_argument('--external-id', required=True)
    args = parser.parse_args()
    data = sys.stdin.buffer.read(MAX_PHOTO_BYTES + 1)
    if not data or len(data) > MAX_PHOTO_BYTES:
        print(json.dumps({'ok': False, 'message': 'Photo is empty or larger than 10 MiB.'}))
        return 1
    try:
        result = requests.post('http://127.0.0.1:8000/photos', params={
            'source_event_id': str(args.source_event_id), 'external_id': args.external_id},
            headers={'Authorization': 'Bearer ' + os.environ['LIFEOS_API_TOKEN']}, data=data, timeout=90)
        if not result.ok:
            print(json.dumps({'ok': False, 'status': result.status_code,
                              'message': 'Photo rejected; check source, format, size or retry conflict.'}))
            return 1
        print(json.dumps({'ok': True, 'result': result.json()}))
        return 0
    except (requests.RequestException, KeyError):
        print(json.dumps({'ok': False, 'message': 'Photo API unavailable; retry with the same source and file.'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
