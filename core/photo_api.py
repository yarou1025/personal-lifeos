"""Authenticated by the parent app; no static/public photo directory."""
import asyncio
from datetime import date
from uuid import UUID, uuid5, NAMESPACE_URL
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from photos import prepare_photo, MAX_PHOTO_BYTES
from storage import connect

router = APIRouter()
PHOTO_COLUMNS = '''p.id,p.external_id,p.source_event_id,p.sha256,p.mime_type,p.byte_size,
    p.width,p.height,p.saved_at,e.occurred_at AS source_occurred_at,
    a.id AS annotation_id,a.activity_date,a.caption,a.journal_id'''
PHOTO_JOIN = '''FROM photos p JOIN raw_events e ON e.id=p.source_event_id
    LEFT JOIN LATERAL (SELECT * FROM photo_annotations WHERE photo_id=p.id ORDER BY id DESC LIMIT 1) a ON true'''


def save_photo(data, source_event_id, external_id):
    try:
        photo = prepare_photo(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    ident = uuid5(NAMESPACE_URL, 'lifeos:photo:' + external_id)
    with connect() as conn:
        if not conn.execute('SELECT 1 FROM raw_events WHERE id=%s', (source_event_id,)).fetchone():
            raise HTTPException(404, 'Source event not found')
        conn.execute('''INSERT INTO photos(id,external_id,source_event_id,sha256,mime_type,
            byte_size,width,height,original,preview) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (external_id) DO NOTHING''',
            (ident, external_id, source_event_id, photo['sha256'], photo['mime_type'],
             photo['byte_size'], photo['width'], photo['height'], photo['original'], photo['preview']))
        row = conn.execute('SELECT id,source_event_id,sha256 FROM photos WHERE external_id=%s', (external_id,)).fetchone()
        if row['source_event_id'] != source_event_id or row['sha256'] != photo['sha256']:
            raise HTTPException(409, 'Photo ID already exists with different source or bytes')
    return {'id': ident, 'sha256': photo['sha256']}


@router.post('/photos')
async def upload_photo(request: Request, source_event_id: UUID,
                       external_id: str = Query(min_length=1, max_length=250)):
    # Enforce actual streamed size too: Content-Length can be missing or forged.
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > MAX_PHOTO_BYTES:
            raise HTTPException(413, 'Photo exceeds 10 MiB')
        chunks.extend(chunk)
    return await asyncio.to_thread(save_photo, bytes(chunks), source_event_id, external_id)


@router.get('/photos')
def list_photos(source_event_id: UUID | None = None, journal_id: UUID | None = None,
                q: str = '', limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('SELECT ' + PHOTO_COLUMNS + ' ' + PHOTO_JOIN + '''
            WHERE (%s::uuid IS NULL OR p.source_event_id=%s)
            AND (%s::uuid IS NULL OR a.journal_id=%s)
            AND coalesce(a.caption,'') ILIKE %s
            ORDER BY p.saved_at DESC,p.id LIMIT %s OFFSET %s''',
            (source_event_id, source_event_id, journal_id, journal_id, '%' + q + '%', limit, offset)).fetchall()


@router.get('/photos/{ident}/preview')
def photo_preview(ident: UUID):
    with connect() as conn:
        row = conn.execute('SELECT preview FROM photos WHERE id=%s', (ident,)).fetchone()
    if not row:
        raise HTTPException(404, 'Photo not found')
    return Response(bytes(row['preview']), media_type='image/jpeg', headers={
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


@router.get('/photos/{ident}/original')
def photo_original(ident: UUID):
    with connect() as conn:
        row = conn.execute('SELECT original,mime_type FROM photos WHERE id=%s', (ident,)).fetchone()
    if not row:
        raise HTTPException(404, 'Photo not found')
    extension = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}[row['mime_type']]
    return Response(bytes(row['original']), media_type=row['mime_type'], headers={
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Disposition': f'attachment; filename="{ident}.{extension}"'})


class PhotoAnnotation(BaseModel):
    external_id: str = Field(min_length=1, max_length=250)
    caption: str = Field(default='', max_length=10000)
    activity_date: date | None = None
    journal_id: UUID | None = None
    expected_annotation_id: int | None = None
    confirm: bool = False


@router.post('/photos/{ident}/annotations')
def annotate_photo(ident: UUID, annotation: PhotoAnnotation):
    if not annotation.confirm:
        raise HTTPException(400, 'Explicit confirmation required')
    fields = ('photo_id', 'caption', 'activity_date', 'journal_id')
    values = (ident, annotation.caption, annotation.activity_date, annotation.journal_id)
    with connect() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('photo:' + str(ident),))
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('photo-annotation:' + annotation.external_id,))
        if not conn.execute('SELECT 1 FROM photos WHERE id=%s', (ident,)).fetchone():
            raise HTTPException(404, 'Photo not found')
        existing = conn.execute('SELECT * FROM photo_annotations WHERE external_id=%s', (annotation.external_id,)).fetchone()
        if existing:
            if any(existing[k] != v for k, v in zip(fields, values)):
                raise HTTPException(409, 'Annotation retry changed content')
            return {'id': existing['id']}
        current = conn.execute('SELECT id FROM photo_annotations WHERE photo_id=%s ORDER BY id DESC LIMIT 1', (ident,)).fetchone()
        if (current['id'] if current else None) != annotation.expected_annotation_id:
            raise HTTPException(409, 'Photo annotation changed; reload before editing')
        if annotation.journal_id:
            journal = conn.execute('SELECT entry_date FROM journal_entries WHERE id=%s', (annotation.journal_id,)).fetchone()
            if not journal:
                raise HTTPException(404, 'Journal not found')
            if annotation.activity_date != journal['entry_date']:
                raise HTTPException(422, 'Use the linked journal date explicitly')
        row = conn.execute('''INSERT INTO photo_annotations
            (external_id,photo_id,caption,activity_date,journal_id) VALUES (%s,%s,%s,%s,%s) RETURNING id''',
            (annotation.external_id, *values)).fetchone()
    return {'id': row['id']}
