from datetime import date
from io import BytesIO
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from photos import prepare_photo
from photo_bridge import read_cached_photo


def sample_photo(color='blue'):
    out = BytesIO()
    image = Image.new('RGB', (12, 8), color)
    exif = Image.Exif()
    exif[0x010E] = 'private metadata must not appear in preview'
    exif[0x9003] = '2020:01:01 10:00:00'
    image.save(out, format='JPEG', exif=exif)
    return out.getvalue()


class PhotoTests(unittest.TestCase):
    def test_original_is_preserved_and_preview_metadata_removed(self):
        data = sample_photo()
        photo = prepare_photo(data)
        self.assertEqual(photo['original'], data)
        self.assertEqual(photo['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual((photo['width'], photo['height']), (12, 8))
        with Image.open(BytesIO(photo['preview'])) as preview:
            self.assertFalse(preview.getexif())
            self.assertNotIn('exif', preview.info)
            self.assertNotIn('icc_profile', preview.info)

    def test_invalid_large_and_animated_content_is_rejected(self):
        for data in (b'', b'<svg onload="alert(1)"></svg>', b'<html>not a photo</html>', b'\xff\xd8\xffbroken'):
            with self.assertRaises(ValueError):
                prepare_photo(data)
        with patch('photos.MAX_PHOTO_PIXELS', 10):
            with self.assertRaises(ValueError):
                prepare_photo(sample_photo())
        with patch('photos.MAX_PHOTO_BYTES', 10):
            with self.assertRaises(ValueError):
                prepare_photo(sample_photo())
        out = BytesIO()
        Image.new('RGB', (2, 2), 'red').save(out, format='WEBP', save_all=True,
            append_images=[Image.new('RGB', (2, 2), 'blue')], duration=100, loop=0)
        with self.assertRaises(ValueError):
            prepare_photo(out.getvalue())

    def test_cache_bridge_rejects_outside_paths_and_symlinks(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'
            cache.mkdir()
            inside, outside = cache / 'photo.jpg', Path(root) / 'private.jpg'
            inside.write_bytes(b'photo')
            outside.write_bytes(b'private')
            self.assertEqual(read_cached_photo(inside, (cache,)), b'photo')
            with self.assertRaises(ValueError):
                read_cached_photo(outside, (cache,))
            try:
                (cache / 'link.jpg').symlink_to(outside)
            except OSError:
                pass  # Windows without symlink privilege; Linux CI still checks this.
            else:
                with self.assertRaises(ValueError):
                    read_cached_photo(cache / 'link.jpg', (cache,))


def check_photo_http(event_id, journal_id, runtime_connect):
    """Exercise real HTTP routes, only in test_database.py's disposable DB."""
    import os
    import socket
    import threading
    import time
    import uuid
    import requests
    import uvicorn
    from api import app

    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.listen(128)
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port,
        access_log=False, log_level='error', lifespan='off'))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    base = f'http://127.0.0.1:{port}'
    headers = {'Authorization': 'Bearer ' + os.environ['LIFEOS_API_TOKEN']}
    data = sample_photo()
    params = {'source_event_id': str(event_id), 'external_id': 'test:photo:1'}
    with patch('photo_api.connect', runtime_connect), patch('api.connect', runtime_connect):
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            assert requests.post(base + '/photos', params=params, data=data).status_code == 401
            assert requests.post(base + '/photos', params=params, data=b'not photo', headers=headers).status_code == 422
            with patch('photo_api.MAX_PHOTO_BYTES', 100):
                assert requests.post(base + '/photos', params=params, data=data, headers=headers).status_code == 413
            uploaded = requests.post(base + '/photos', params=params, data=data, headers=headers)
            assert uploaded.status_code == 200, uploaded.status_code
            ident = uploaded.json()['id']
            assert requests.post(base + '/photos', params=params, data=data, headers=headers).json()['id'] == ident
            assert requests.post(base + '/photos', params=params, data=sample_photo('red'), headers=headers).status_code == 409
            assert requests.post(base + '/photos', params=params | {'source_event_id': str(uuid.uuid4())}, data=data, headers=headers).status_code == 404
            assert requests.get(base + f'/photos/{ident}/preview').status_code == 401
            assert requests.get(base + f'/photos/{ident}/original').status_code == 401
            original = requests.get(base + f'/photos/{ident}/original', headers=headers)
            assert original.content == data and original.headers['Cache-Control'] == 'no-store'
            preview = requests.get(base + f'/photos/{ident}/preview', headers=headers)
            with Image.open(BytesIO(preview.content)) as image:
                assert not image.getexif()
            rows = requests.get(base + '/photos', headers=headers).json()
            assert rows[0]['activity_date'] is None  # Never infer date from EXIF.
            assert 'original' not in rows[0] and 'preview' not in rows[0]
            annotation = {'external_id': 'test:photo:annotation:1', 'caption': 'Fictional photo',
                          'activity_date': '2026-10-25', 'journal_id': str(journal_id), 'confirm': True}
            path = base + f'/photos/{ident}/annotations'
            assert requests.post(path, json=annotation | {'confirm': False}, headers=headers).status_code == 400
            assert requests.post(path, json=annotation | {'activity_date': '2026-10-24'}, headers=headers).status_code == 422
            first = requests.post(path, json=annotation, headers=headers)
            assert first.status_code == 200, first.status_code
            assert requests.post(path, json=annotation, headers=headers).json() == first.json()
            assert requests.post(path, json=annotation | {'caption': 'Changed'}, headers=headers).status_code == 409
            assert requests.post(path, json=annotation | {'external_id': 'new-id'}, headers=headers).status_code == 409
            second = annotation | {'external_id': 'test:photo:annotation:2', 'caption': 'Corrected caption',
                                   'expected_annotation_id': first.json()['id']}
            assert requests.post(path, json=second, headers=headers).status_code == 200
            linked = requests.get(base + '/photos', params={'journal_id': str(journal_id)}, headers=headers).json()
            assert len(linked) == 1 and linked[0]['caption'] == 'Corrected caption'
            exported = requests.get(base + '/export', headers=headers)
            assert exported.status_code == 200
            result = exported.json()
            assert len(result['photo_annotations']) == 2 and len(result['photos']) == 1
            assert 'original' not in result['photos'][0]
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            sock.close()
    print('PASS: photo HTTP auth, bounds, binary retention, preview privacy, date/link revisions, runtime permissions, metadata export')


if __name__ == '__main__':
    unittest.main()
