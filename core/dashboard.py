import os
import requests
import streamlit as st
from photo_dashboard import upload_form, render_photos
from growth_dashboard import render_growth

st.set_page_config(page_title='LifeOS', layout='wide')
st.title('LifeOS — 日記與時間紀錄')
st.caption('日記、討論摘要、時間規劃與實際紀錄分開保存；未記錄的時間不等於浪費時間。')
token = st.sidebar.text_input('LifeOS API token', type='password')
view = st.sidebar.radio('資料', ['Personal LifeOS', '日記', '技能樹 / 目標表', '照片附件', '討論摘要', '時間紀錄 / 規劃', '原始訊息 / 舊文件'])
if not token:
    st.info('請輸入本機 core/.env 內的 LIFEOS_API_TOKEN。')
    st.stop()
headers = {'Authorization': 'Bearer ' + token}
base = os.environ.get('LIFEOS_API_URL', 'http://127.0.0.1:8010')
if view == 'Personal LifeOS':
    from personal_dashboard import render_personal
    render_personal(base, headers)
    st.stop()
query = st.text_input('搜尋原文／摘要') if view not in ('時間紀錄 / 規劃', '技能樹 / 目標表') else ''
page = st.number_input('頁數', min_value=1, step=1)
paths = {'日記': '/journal', '技能樹 / 目標表': '/skills', '照片附件': '/photos', '討論摘要': '/summaries', '時間紀錄 / 規劃': '/time', '原始訊息 / 舊文件': '/events'}
page_size = 1000 if view == '技能樹 / 目標表' else (20 if view == '照片附件' else 100)
params = {'limit': page_size, 'offset': (page - 1) * page_size}
if view == '時間紀錄 / 規劃':
    kind = st.selectbox('類型', ['全部', '實際紀錄', '時間規劃'])
    if kind != '全部':
        params['kind'] = 'actual' if kind == '實際紀錄' else 'planned'
    use_dates = st.checkbox('依活動日期篩選')
    if use_dates:
        params['from'] = st.date_input('開始日期').isoformat()
        params['to'] = st.date_input('結束日期').isoformat()
    st.info('活動日期與輸入時間分開保存，可辨識事後補記。時間不明時不計時數；跨日活動以開始日歸檔。時段可能重疊，因此本頁不將時數直接相加。')
else:
    params['q'] = query
if view == '原始訊息 / 舊文件':
    source = st.selectbox('來源', ['', 'whatsapp', 'telegram', 'manual', 'legacy_file', 'legacy_sqlite.memories', 'legacy_sqlite.pending_notes'])
    if source:
        params['source'] = source
try:
    if view == '照片附件':
        upload_form(base, headers)
        st.subheader('照片附件')
        st.info('不會從照片猜測活動或完成狀態，也不會自動依拍攝資訊設定日期。照片不送到外部辨識服務。')
    response = requests.get(base + paths[view], headers=headers, params=params, timeout=30)
    response.raise_for_status()
    rows = response.json()
    st.caption(f'本頁 {len(rows)} 筆（每頁最多 {page_size} 筆）')
    if view == '照片附件':
        journal_response = requests.get(base + '/journal', headers=headers, params={'limit': 1000}, timeout=30)
        journal_response.raise_for_status()
        render_photos(base, headers, rows, journal_response.json())
    if view == '技能樹 / 目標表':
        render_growth(base, headers, rows)
    for row in ([] if view in ('照片附件', '技能樹 / 目標表') else rows):
        if view == '時間紀錄 / 規劃':
            kind_label = '規劃' if row['kind'] == 'planned' else '實際'
            title = f"{row['activity_date']} · {kind_label} · {row['activity']}"
        else:
            title = str(row.get('title') or row.get('entry_date') or row.get('occurred_at') or row.get('source'))
        with st.expander(title):
            if view == '時間紀錄 / 規劃':
                st.write('活動：', row['activity'])
                st.write('時區：', row['timezone'])
                if row['started_at']:
                    from datetime import datetime
                    from zoneinfo import ZoneInfo
                    zone = ZoneInfo(row['timezone'])
                    start = datetime.fromisoformat(row['started_at']).astimezone(zone)
                    end = datetime.fromisoformat(row['ended_at']).astimezone(zone)
                    st.write(f"{start:%Y-%m-%d %H:%M} → {end:%Y-%m-%d %H:%M}（{float(row['duration_minutes']):g} 分鐘）")
                else:
                    st.write('時間不詳：不推算時數')
                st.caption('輸入時間：' + row['recorded_at'])
            else:
                st.text(row.get('text', row.get('raw_text', '')))
            st.json({k: v for k, v in row.items() if k not in ('text', 'raw_text')})
            if view == '討論摘要':
                st.caption('摘要是整理稿，不是逐字原文，也不是已完成事項的證明。來源 ID 與時間範圍如上。')
            if view == '日記':
                if st.checkbox('顯示這篇日記的照片附件', key='journal-photos:' + row['id']):
                    attached = requests.get(base + '/photos', headers=headers,
                        params={'journal_id': row['id'], 'limit': 100}, timeout=30)
                    attached.raise_for_status()
                    st.caption('最多顯示 100 張；更多附件可在照片分頁查詢。')
                    render_photos(base, headers, attached.json(), [row], prefix='journal')
                with st.form(row['id']):
                    edited = st.text_area('修正日記（原始事件不會改動）', row['text'])
                    confirmed = st.checkbox('確認修改並保留舊版本')
                    if st.form_submit_button('儲存') and confirmed:
                        result = requests.patch(base + '/journal/' + row['id'], headers=headers,
                            json={'text': edited, 'expected_text': row['text'], 'confirm': True}, timeout=30)
                        result.raise_for_status()
                        st.rerun()
    st.caption('JSON 匯出包含照片中繼資料與標記歷史，不包含照片二進位原檔；完整備份請使用 PostgreSQL dump。')
    if st.button('準備 JSON 匯出（含私人資料，不含照片原檔）'):
        result = requests.get(base + '/export', headers=headers, timeout=60)
        result.raise_for_status()
        st.download_button('下載 JSON', result.content, 'lifeos-export.json', 'application/json')
except requests.RequestException:
    st.error('API 無法存取、認證失敗、輸入不合法或版本衝突。多步保存可能已部分完成，請先查看紀錄，再以原內容重試或重新載入。')
