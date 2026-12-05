"""Restricted local CLI bridge, invoked inside the API container.

Example: docker exec -i lifeos-core-api-1 python lifeos_client.py events POST
Pass JSON on stdin, never interpolate chat text into shell commands.
Credentials come from the container environment and are never printed.
"""
import argparse
import json
import os
import sys
from uuid import UUID
import requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('resource', choices=['health', 'events', 'journal', 'time', 'summaries', 'photos', 'photo-annotations',
                         'skills', 'goals', 'goal-updates', 'growth-links', 'growth-link-state', 'growth-overview', 'event-detail'])
    parser.add_argument('method', choices=['GET', 'POST'])
    args = parser.parse_args()
    if args.method == 'POST' and args.resource in ('health', 'photos', 'growth-overview', 'event-detail'):
        parser.error('Resource is read-only here; use photo_bridge.py for binary uploads')
    if args.resource in ('photo-annotations', 'growth-link-state') and args.method != 'POST':
        parser.error('Annotation/update/state bridges accept POST only')
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError('Expected a JSON object')
        path = {'growth-links': '/growth/links', 'growth-overview': '/growth/overview'}.get(args.resource, '/' + args.resource)
        if args.resource == 'photo-annotations':
            path = '/photos/' + str(UUID(str(payload.pop('photo_id')))) + '/annotations'
        elif args.resource == 'goal-updates':
            path = '/goals/' + str(UUID(str(payload.pop('goal_id')))) + '/updates'
        elif args.resource == 'event-detail':
            path = '/events/' + str(UUID(str(payload.pop('event_id'))))
        elif args.resource == 'growth-link-state':
            path = '/growth/links/' + str(UUID(str(payload.pop('link_id')))) + '/state'
        response = requests.request(args.method, 'http://127.0.0.1:8000' + path,
            headers={'Authorization': 'Bearer ' + os.environ['LIFEOS_API_TOKEN']},
            json=payload if args.method == 'POST' else None,
            params=payload if args.method == 'GET' else None, timeout=60)
        if not response.ok:
            print(json.dumps({'ok': False, 'status': response.status_code,
                              'message': 'Request rejected; check dates, source IDs or conflicting retry.'}))
            return 1
        print(json.dumps({'ok': True, 'result': response.json()}, ensure_ascii=False))
        return 0
    except (ValueError, requests.RequestException, KeyError):
        print(json.dumps({'ok': False, 'message': 'Invalid JSON or API unavailable; nothing is confirmed saved.'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
