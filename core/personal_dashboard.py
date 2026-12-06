"""Traditional-Chinese management pages for the independent capture core."""
from datetime import date
import os
import requests
import streamlit as st


def render_personal(base, headers):
    st.header('Personal LifeOS 知識管理')
    st.caption('原文、使用者確認內容、AI 萃取與關注主題摘要分開保存。統計僅代表記錄分布，不是真實生活時間分布。')
    owner = st.number_input('已授權的 Telegram 私訊使用者 ID', min_value=1,
                            value=max(1, int(os.environ.get('LIFEOS_TELEGRAM_CHAT_ID', '1'))), step=1)
    identity = {'user_id': owner, 'chat_id': owner}

    def api(method, path, payload=None, params=None):
        response = requests.request(method, base + '/life' + path, headers=headers,
            json=payload, params=params, timeout=240 if path == '/reviews' and method == 'POST' else 30)
        response.raise_for_status()
        return response.json()

    page = st.radio('管理頁面', ['原文時間軸', '萃取檢查／搜尋', '混合搜尋／關聯', '主題', '回顧', '關注主題', '生活實驗', '處理工作', '設定／匯出'], horizontal=True)
    try:
        if page == '原文時間軸':
            journal_only = st.checkbox('只看已授權日記', value=True)
            rows = api('GET', '/messages', params=identity | {'journal_only': journal_only})
            for row in rows:
                with st.expander(str(row['recorded_at']) + '｜' + row['intent'] + '｜' + row['status']):
                    st.text(row['content'] if row['content'] is not None else '原文已依保存政策清除')
                    st.json({k: v for k, v in row.items() if k != 'content'})
                    with st.form('delete:' + row['id']):
                        sure = st.checkbox('確認永久刪除線上原文與衍生資料（既有備份不會立即抹除）')
                        if st.form_submit_button('刪除此筆') and sure:
                            api('DELETE', '/messages/' + row['id'], identity | {'confirm': True})
                            st.rerun()
        elif page == '萃取檢查／搜尋':
            query = st.text_input('文字搜尋（中文支援子字串；另有 PostgreSQL 全文比對）')
            topic = st.text_input('主題名稱（精確比對）')
            dates = st.checkbox('限制日期')
            basis = st.selectbox('日期依據', ['事件日期', '記錄日期'])
            zone = st.text_input('記錄日期查詢時區', 'Asia/Taipei')
            params = identity | {'q': query, 'topic': topic, 'date_basis': 'event' if basis == '事件日期' else 'recorded',
                                 'timezone_name': zone}
            if dates:
                params['start'] = st.date_input('起日（含）').isoformat()
                params['end'] = st.date_input('迄日（不含）').isoformat()
            rows = api('GET', '/records', params=params)
            st.caption(f'顯示 {len(rows)} 筆，最多 100 筆；日期未知的紀錄不會被猜成當天。')
            for row in rows:
                with st.expander(str(row['occurred_date'] or '日期待確認') + '｜' + row['content'][:80]):
                    st.write(row['content'])
                    st.text('逐字來源：' + row['source_excerpt'])
                    st.text('原文：' + row['original'])
                    st.json({k: v for k, v in row.items() if k not in ('content', 'source_excerpt', 'original')})
                    with st.form('edit:' + row['id']):
                        known = st.checkbox('事件日期已知', value=bool(row['occurred_date']))
                        day = st.date_input('事件日期', value=date.fromisoformat(row['occurred_date']) if row['occurred_date'] else date.today())
                        domains = st.text_input('領域（逗號分隔）', ','.join(row['domains']))
                        topics = st.text_input('主題（逗號分隔）', ','.join(row['topics']))
                        sure = st.checkbox('確認修正；保留原文與舊版本，相關回顧標為過期')
                        if st.form_submit_button('儲存修正') and sure:
                            api('PATCH', '/records/' + row['id'], identity | {
                                'expected_revision': row['revision'], 'occurred_date': day.isoformat() if known else None,
                                'domains': [v.strip() for v in domains.split(',') if v.strip()],
                                'topics': [v.strip() for v in topics.split(',') if v.strip()], 'confirm': True})
                            st.rerun()
        elif page == '混合搜尋／關聯':
            query = st.text_input('搜尋主題或相近心得')
            entity_filter = st.text_input('限定關聯實體 ID（可留白）')
            if st.button('混合搜尋') and query:
                params = identity | {'q': query}
                if entity_filter:
                    params['entity_id'] = entity_filter
                result = api('GET', '/hybrid-search', params=params)
                st.caption('語意索引狀態：' + result['semantic_status'])
                if result['candidate_scan_truncated']:
                    st.warning('候選超過 5,000 筆，僅搜尋最新候選；本次不是完整資料集檢索。')
                st.json(result)
            entities = api('GET', '/entities', params=identity)
            st.dataframe(entities)
            with st.form('entity'):
                kind = st.selectbox('關聯類型', ['project', 'person', 'book', 'goal', 'topic'])
                name = st.text_input('名稱')
                sure = st.checkbox('確認建立關聯實體')
                if st.form_submit_button('建立') and sure:
                    api('POST', '/entities', identity | {'kind': kind, 'name': name, 'confirm': True})
                    st.rerun()
            with st.form('relationship'):
                record_id = st.text_input('紀錄 ID')
                entity_id = st.text_input('關聯實體 ID')
                relation = st.text_input('關係名稱', '相關')
                remove = st.checkbox('撤回此關聯（不刪除原始紀錄）')
                sure = st.checkbox('確認調整關聯')
                if st.form_submit_button('儲存關聯') and sure:
                    api('DELETE' if remove else 'POST', '/relationships', identity | {
                        'record_id': record_id, 'entity_id': entity_id, 'relation': relation, 'confirm': True})
                    st.rerun()
        elif page == '主題':
            st.dataframe(api('GET', '/topics', params=identity))
            with st.form('merge-topics'):
                source = st.text_input('原主題')
                target = st.text_input('合併至主題')
                sure = st.checkbox('確認合併；保留修訂歷史並使相關回顧過期')
                if st.form_submit_button('合併') and sure:
                    api('POST', '/topics/merge', identity | {'source': source, 'target': target, 'confirm': True})
                    st.rerun()
        elif page == '回顧':
            st.info('回顧只使用已整理且有事件日期的原始證據；不以 AI 摘要遞迴產生事實。')
            with st.form('generate-review'):
                day = st.date_input('期間內任一天')
                period = st.selectbox('週期', ['day', 'week', 'month', 'quarter'])
                zone = st.text_input('時區', 'Asia/Taipei')
                if st.form_submit_button('使用本地模型產生回顧'):
                    result = api('POST', '/reviews', identity | {'day': day.isoformat(), 'period': period, 'timezone': zone})
                    st.text(result['text'])
            for row in api('GET', '/reviews', params=identity):
                with st.expander(row['starts_on'] + '｜' + row['period'] + ('｜來源已變更，請重新產生' if row['stale'] else '')):
                    st.text(row['text'])
                    st.json(row)
        elif page == '關注主題':
            st.info('這是 AI 產生的簡短關注主題，不是日記、診斷或問題已解決的證明。原文滿 7 天清除後，只能回查來源識別與時間，不能回查逐字證據。摘要仍可能包含敏感資訊，請自行檢查。')
            for row in api('GET', '/concerns', params=identity):
                st.write(row['recorded_at'], row['text'])
                st.caption('原文已清除' if row['source_purged'] else '原文仍在短期暫存')
        elif page == '處理工作':
            st.caption('最多自動嘗試 5 次；模型故障不影響已保存日記原文。')
            st.subheader('排程回顧工作')
            st.dataframe(api('GET', '/review-jobs', params=identity))
            st.subheader('訊息處理工作')
            for row in api('GET', '/jobs', params=identity):
                with st.expander(row['operation'] + '｜' + row['status']):
                    st.json(row)
                    if row['status'] == 'failed' and st.button('重試失敗工作', key=row['id']):
                        api('POST', '/jobs/' + row['id'] + '/retry', identity | {'confirm': True})
                        st.rerun()
        elif page == '生活實驗':
            st.caption('觀察 → 假設 → 自己選擇的小型實驗 → 記錄結果。投入不等於成功，也不自動變成正式目標。')
            with st.form('new-experiment'):
                observation = st.text_area('觀察（使用者陳述）')
                hypothesis = st.text_area('假設（尚未證實）')
                action = st.text_area('想嘗試的小型行動')
                ids = st.text_area('證據紀錄 ID（每行一個，見萃取檢查頁）')
                sure = st.checkbox('這是我選擇的實驗，不是 AI 自動替我決定')
                if st.form_submit_button('建立實驗') and sure:
                    api('POST', '/experiments', identity | {'observation': observation, 'hypothesis': hypothesis,
                        'action': action, 'evidence_ids': ids.split(), 'confirm': True})
                    st.rerun()
            for row in api('GET', '/experiments', params=identity):
                with st.expander(row['action'][:80] + '｜' + row['status']):
                    st.json(row)
                    if row['status'] == 'chosen':
                        with st.form('outcome:' + row['id']):
                            outcome = st.text_area('實際結果（不必一定成功）')
                            status = st.selectbox('結果狀態', ['completed', 'cancelled'])
                            sure = st.checkbox('確認保存我陳述的結果')
                            if st.form_submit_button('記錄結果') and sure:
                                api('PATCH', '/experiments/' + row['id'], identity | {'outcome': outcome, 'status': status, 'confirm': True})
                                st.rerun()
        else:
            pref = api('GET', '/settings', params=identity)
            with st.form('settings'):
                mode = st.selectbox('預設模式', ['auto', 'diary', 'ask'], index=['auto', 'diary', 'ask'].index(pref['mode']))
                zone = st.text_input('IANA 時區（舊紀錄不變）', pref['timezone'])
                if st.form_submit_button('儲存設定'):
                    api('PUT', '/settings', identity | {'mode': mode, 'timezone': zone})
                    st.success('設定已儲存')
            st.info('問答原文暫存 7 天；日記持久保存。關注主題摘要獨立長期保存。刪除整筆來源可一併移除其摘要。既有舊系統資料不會自動清理。')
            if st.button('準備新核心完整 JSON 匯出'):
                import json
                result = api('GET', '/export', params=identity)
                st.download_button('下載私人資料', json.dumps(result, ensure_ascii=False, indent=2),
                                   'personal-lifeos.json', 'application/json')
    except requests.RequestException:
        st.error('操作未完成：請檢查服務、使用者授權、輸入或版本衝突。原始日記不會因模型故障遺失；重試前請重新載入。')
