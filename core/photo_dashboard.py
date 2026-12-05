"""Local Streamlit photo UI; tokens stay server-side, never in image URLs."""
from datetime import date, datetime, timezone
import uuid
import requests
import streamlit as st
from photos import MAX_PHOTO_BYTES, prepare_photo


def checked(response):
    response.raise_for_status()
    return response


def reset_upload():
    st.session_state['photo_upload_id'] = uuid.uuid4().hex
    st.session_state['photo_upload_at'] = datetime.now(timezone.utc).isoformat()


def upload_form(base, headers):
    st.subheader('保存照片')
    st.caption('支援 JPEG／PNG／WebP，單張上限 10 MiB、2,500 萬像素；不支援動圖、HEIC 或 SVG。原檔可能含定位資訊，預覽會移除中繼資料。')
    photo = st.file_uploader('選擇照片', type=['jpg', 'jpeg', 'png', 'webp'], key='photo_upload_file', on_change=reset_upload)
    if 'photo_upload_id' not in st.session_state:
        reset_upload()
    with st.form('save_photo_upload'):
        caption = st.text_area('你的照片說明（可留空，不會自動猜測內容）')
        use_date = st.checkbox('我已確認活動日期（未勾選就保持未知）')
        activity_date = st.date_input('活動日期；不是上傳日期（只有勾選確認才會保存）')
        confirm = st.checkbox('確認將收到的照片原檔保存到本機資料庫')
        submit = st.form_submit_button('保存照片')
    if not submit:
        return
    if not photo or not confirm:
        st.warning('請先選照片並確認保存。')
        return
    if photo.size > MAX_PHOTO_BYTES:
        st.error('照片超過 10 MiB；請使用較小的檔案。')
        return
    data = photo.getvalue()
    try:
        prepare_photo(data)
    except ValueError as exc:
        st.error(str(exc))
        return
    key = 'dashboard-photo:' + st.session_state['photo_upload_id']
    event = checked(requests.post(base + '/events', headers=headers, json={
        'source': 'manual', 'external_id': key, 'raw_text': caption or '[照片上傳：未提供文字說明]',
        'occurred_at': st.session_state['photo_upload_at'],
        'payload': {'capture': 'dashboard_photo', 'caption_provided': bool(caption)}}, timeout=30)).json()
    saved = checked(requests.post(base + '/photos', headers=headers, params={
        'source_event_id': event['id'], 'external_id': key}, data=data, timeout=60)).json()
    checked(requests.post(base + '/photos/' + saved['id'] + '/annotations', headers=headers, json={
        'external_id': key + ':initial', 'caption': caption,
        'activity_date': activity_date.isoformat() if use_date else None,
        'confirm': True}, timeout=30))
    st.success('照片及說明已保存。重試請保持相同內容；要上傳另一筆，請重新選擇檔案。')


def render_photos(base, headers, rows, journals, prefix='gallery'):
    options = {'': '不連結日記'} | {r['id']: f"{r['entry_date']} · {r['text'][:45]}" for r in journals}
    journal_dates = {r['id']: r['entry_date'] for r in journals}
    for row in rows:
        ident = row['id']
        key = prefix + ':' + ident
        label = row['activity_date'] or '活動日期未標記'
        wrapper = st.expander(label + ' · ' + (row['caption'] or '照片')) if prefix == 'gallery' else st.container(border=True)
        with wrapper:
            st.caption(label)
            preview = checked(requests.get(base + f'/photos/{ident}/preview', headers=headers, timeout=30))
            st.image(preview.content, caption=row['caption'] or None, use_container_width=True)
            st.caption(f"來源訊息時間：{row['source_occurred_at']}｜保存時間：{row['saved_at']}")
            st.caption(f"{row['width']} × {row['height']}｜{row['byte_size']:,} bytes｜來源 ID：{row['source_event_id']}")
            st.caption('預覽已移除 EXIF／GPS；下載原檔仍可能包含定位資訊，轉傳前請注意。')
            if st.button('準備下載收到的原檔', key=key + ':prepare'):
                original = checked(requests.get(base + f'/photos/{ident}/original', headers=headers, timeout=60))
                extension = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}[row['mime_type']]
                st.download_button('下載原檔', original.content, f'{ident}.{extension}', row['mime_type'], key=key + ':download')
            with st.form(key + ':annotation'):
                caption = st.text_area('照片說明（你的文字，不是 AI 辨識結果）', row['caption'] or '')
                known = st.checkbox('活動日期已確認', value=row['activity_date'] is not None)
                day = st.date_input('活動日期', value=date.fromisoformat(row['activity_date']) if row['activity_date'] else date.today())
                current = row['journal_id'] if row['journal_id'] in options else ''
                journal = st.selectbox('連到日記（列出最近 1,000 筆；連結後採用該日記日期）',
                    list(options), index=list(options).index(current), format_func=options.get)
                if row['journal_id'] and not current:
                    st.caption('原連結不在目前清單，若不選其他日記，仍保留原連結。')
                confirm = st.checkbox('確認更新說明／日期／連結，並保留舊版本')
                submit = st.form_submit_button('更新照片標記')
            if submit and confirm:
                chosen_journal = journal or (row['journal_id'] if not current else None)
                chosen_date = (journal_dates[journal] if journal else
                               (row['activity_date'] if chosen_journal else (day.isoformat() if known else None)))
                checked(requests.post(base + f'/photos/{ident}/annotations', headers=headers, json={
                    'external_id': 'photo-annotation:' + uuid.uuid4().hex,
                    'caption': caption, 'activity_date': chosen_date,
                    'journal_id': chosen_journal, 'expected_annotation_id': row['annotation_id'],
                    'confirm': True}, timeout=30))
                st.rerun()
