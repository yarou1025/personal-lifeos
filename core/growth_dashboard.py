"""Lightweight growth UI: explicit user actions, no automatic scoring."""
from datetime import date, datetime, timezone
import hashlib
import json
import uuid
import requests
import streamlit as st

STATUS = {'active': '進行中', 'paused': '暫停', 'completed': '使用者確認完成', 'cancelled': '取消'}
TYPES = {'journal': '日記', 'time': '時間紀錄／規劃', 'photo': '照片', 'summary': '討論摘要（整理稿）', 'event': '原始事件'}


def get(base, headers, path, **params):
    response = requests.get(base + path, headers=headers, params=params, timeout=30)
    response.raise_for_status()
    return response.json()


def action(base, headers, path, payload, source_field='source_event_id'):
    """Retry unchanged form actions with stable IDs, retaining structured consent."""
    serialized = json.dumps({'path': path, 'fields': payload}, ensure_ascii=False, sort_keys=True)
    key = 'growth-action:' + hashlib.sha256(serialized.encode()).hexdigest()
    if key not in st.session_state:
        st.session_state[key] = (uuid.uuid4().hex, datetime.now(timezone.utc).isoformat())
    ident, occurred_at = st.session_state[key]
    event = requests.post(base + '/events', headers=headers, json={
        'source': 'manual', 'external_id': 'growth-ui:' + ident, 'raw_text': serialized,
        'occurred_at': occurred_at, 'payload': {'capture': 'growth_form', 'structured_user_action': True}}, timeout=30)
    event.raise_for_status()
    response = requests.post(base + path, headers=headers, json=payload | {
        'external_id': 'growth-ui:' + ident, source_field: event.json()['id'], 'confirm': True}, timeout=30)
    response.raise_for_status()
    return response.json()


def skill_tree_lines(skills):
    by_id = {r['id']: r for r in skills}
    children = {}
    for row in skills:
        parent = row['parent_id'] if row['parent_id'] in by_id else None
        children.setdefault(parent, []).append(row)
    visited, lines = set(), []
    stack = [(row, 0) for row in reversed(children.get(None, []))]
    while stack:
        row, depth = stack.pop()
        if row['id'] in visited:
            continue
        visited.add(row['id'])
        lines.append('  ' * depth + '└─ ' + row['name'])
        stack.extend((child, depth + 1) for child in reversed(children.get(row['id'], [])))
    lines.extend('（階層未完整列出）' + r['name'] for r in skills if r['id'] not in visited)
    return lines


def render_evidence(base, headers, scope, prefix):
    metrics = get(base, headers, '/growth/overview', **scope)
    a, b, c = st.columns(3)
    a.metric('實際活動紀錄', metrics['actual_activity_count'])
    b.metric('規劃紀錄（不算完成）', metrics['planned_activity_count'])
    c.metric('已知實際時段聯集（分鐘）', f"{metrics['actual_covered_minutes']:g}")
    st.caption(metrics['notice'])
    st.caption(f"其中 {metrics['actual_unknown_duration_count']} 筆實際活動的時長未知；不推算。來源分類筆數如下，不能直接相加當成活動次數。")
    st.write({TYPES[k]: v for k, v in metrics['evidence_counts'].items()})
    inactive = st.checkbox('包含已撤回的關聯', key=prefix + ':inactive')
    page = st.number_input('關聯紀錄頁數', min_value=1, step=1, key=prefix + ':page')
    rows = get(base, headers, '/growth/links', **scope, include_inactive=inactive, limit=20, offset=(page-1)*20)
    if not rows:
        st.info('尚無符合條件的關聯紀錄。這不代表沒有努力；可到「連結紀錄」加入已有資料。')
    for row in rows:
        label = TYPES[row['target_type']] + (' · 已撤回' if not row['active'] else '')
        with st.expander(label + ' · ' + (row['text'][:65] or str(row['target_id']))):
            st.text(row['text'])
            st.caption('這是相關來源，不是能力評級或目標完成證明。')
            st.json({k: v for k, v in row.items() if k != 'text'})
            key = prefix + ':' + row['id']
            if st.button('查看原始來源文字', key=key + ':sources'):
                for event_id in row['source_event_ids'][:20]:
                    source = get(base, headers, '/events/' + event_id)
                    st.caption('來源訊息時間：' + str(source['occurred_at']))
                    st.text(source['raw_text'])
                if len(row['source_event_ids']) > 20:
                    st.caption('本次最多顯示 20 筆來源；其餘可依 ID 查詢或從 JSON 匯出查看。')
            if row['target_type'] == 'photo' and st.button('查看照片預覽', key=key + ':photo'):
                response = requests.get(base + '/photos/' + row['target_id'] + '/preview', headers=headers, timeout=30)
                response.raise_for_status()
                st.image(response.content, use_container_width=True)
            with st.form(key + ':state'):
                note = st.text_input('關聯調整說明', key=key + ':note')
                consent = st.checkbox('確認只調整關聯，不刪除原始紀錄', key=key + ':confirm')
                submit = st.form_submit_button('撤回關聯' if row['active'] else '恢復關聯')
            if submit and consent:
                action(base, headers, '/growth/links/' + row['id'] + '/state', {
                    'active': not row['active'], 'expected_state_id': row['state_id'], 'note': note}, 'instruction_event_id')
                st.rerun()


def render_growth(base, headers, skills):
    st.subheader('成長總覽：技能樹與目標表')
    st.info('只整理你明確建立、連結的資料。投入不等於精通；一般聊天與 AI 建議不會自行變成目標，也不會依照片推定完成。')
    if len(skills) >= 1000:
        st.warning('技能已達本頁 1,000 筆上限；階層可能不完整，請使用主頁分頁。')
    skill_names = {r['id']: r['name'] + ' · ' + r['id'][:8] for r in skills}
    skill_options = [''] + list(skill_names)
    skill_label = lambda ident: skill_names.get(ident, '不指定／最上層')
    goals = get(base, headers, '/goals', limit=1000)
    goal_names = {r['id']: r['title'] + ' · ' + STATUS[r['status']] for r in goals}
    if len(goals) >= 1000:
        st.warning('目前只列出最近 1,000 筆目標；更多資料可透過 API 分頁。')
    tree_tab, goal_tab, link_tab = st.tabs(['技能樹', '目標表', '連結紀錄'])
    with tree_tab:
        st.caption('技能是整理分類，不是已精通的宣告。第一版不評等級／經驗值，建立後暫不提供改名或移動階層。')
        st.text('\n'.join(skill_tree_lines(skills)) or '尚未建立技能；不會替你捏造技能與程度。')
        with st.form('growth-create-skill'):
            name = st.text_input('技能／分類名稱，例如程式或法文')
            description = st.text_area('分類說明（可留空）')
            parent = st.selectbox('上層分類', skill_options, format_func=skill_label)
            consent = st.checkbox('確認建立這項技能分類，不代表已精通')
            submit = st.form_submit_button('建立技能分類')
        if submit and consent:
            if not name.strip():
                st.warning('請填寫分類名稱。')
            else:
                action(base, headers, '/skills', {'name': name.strip(), 'description': description, 'parent_id': parent or None})
                st.rerun()
        if skills:
            selected = st.selectbox('查看技能累積（包含子分類）', list(skill_names), format_func=skill_names.get)
            render_evidence(base, headers, {'skill_id': selected}, 'skill-scope')
    with goal_tab:
        st.caption('目標完成狀態只由你的明確回報／確認更新，不依時數、照片或日記自動推定百分比。')
        st.dataframe([{'目標': r['title'], '狀態': STATUS[r['status']], '期限': r['due_date'],
                       '技能': skill_names.get(r['skill_id'], '未指定／未列出'), '說明': r['description']} for r in goals], hide_index=True)
        with st.form('growth-create-goal'):
            title = st.text_input('目標名稱')
            description = st.text_area('目標說明（只寫你確實想做的事情）')
            skill = st.selectbox('關聯技能（可不指定）', skill_options, format_func=skill_label)
            known = st.checkbox('我已確認期限；不勾選就不設期限')
            due = st.date_input('目標期限；只有勾選才保存')
            consent = st.checkbox('確認建立為正式目標，不只是聊天想法')
            submit = st.form_submit_button('建立目標')
        if submit and consent:
            if not title.strip():
                st.warning('請填寫目標名稱。')
            else:
                action(base, headers, '/goals', {'title': title.strip(), 'description': description,
                    'skill_id': skill or None, 'due_date': due.isoformat() if known else None})
                st.rerun()
        if goals:
            selected = st.selectbox('查看／更新目標', list(goal_names), format_func=goal_names.get)
            goal = next(r for r in goals if r['id'] == selected)
            with st.form('growth-edit-goal:' + selected):
                title = st.text_input('更新目標名稱', goal['title'])
                description = st.text_area('更新目標說明', goal['description'])
                status = st.selectbox('目標狀態', list(STATUS), index=list(STATUS).index(goal['status']), format_func=STATUS.get)
                known = st.checkbox('保留／設定明確期限', value=goal['due_date'] is not None)
                due = st.date_input('更新期限', value=date.fromisoformat(goal['due_date']) if goal['due_date'] else date.today())
                note = st.text_area('我的更新說明（必填；完成狀態需由我明確確認）')
                consent = st.checkbox('我確認以上狀態與內容；保留舊版本，不更改原始紀錄')
                submit = st.form_submit_button('更新目標')
            if submit and consent:
                if not title.strip() or not note.strip():
                    st.warning('請填寫目標名稱與你的更新說明。')
                else:
                    action(base, headers, '/goals/' + selected + '/updates', {
                        'title': title.strip(), 'description': description, 'status': status,
                        'due_date': due.isoformat() if known else None, 'note': note,
                        'expected_update_id': goal['update_id']})
                    st.rerun()
            if st.checkbox('查看目標更新歷史', key='goal-history:' + selected):
                history = get(base, headers, '/goals/' + selected + '/updates', limit=100)
                st.caption('最近 100 次更新；初始建立資料與完整歷史亦保留在 JSON 匯出。')
                st.dataframe(history, hide_index=True)
            render_evidence(base, headers, {'goal_id': selected}, 'goal-scope')
    with link_tab:
        st.caption('選擇已保存的紀錄，確認它與哪項技能／目標相關。連結不改寫來源；分類錯了可以撤回。')
        skill = st.selectbox('連到技能（可不選，但必須選目標）', skill_options, format_func=skill_label)
        goal = st.selectbox('連到目標（可不選，但必須選技能）', [''] + list(goal_names),
                            format_func=lambda ident: goal_names.get(ident, '不指定'))
        kind = st.selectbox('來源類型', list(TYPES), format_func=TYPES.get)
        query = st.text_input('搜尋來源文字／照片說明（時間紀錄請用分頁查找）')
        page = st.number_input('來源頁數', min_value=1, step=1)
        paths = {'journal': '/journal', 'time': '/time', 'photo': '/photos', 'summary': '/summaries', 'event': '/events'}
        params = {'limit': 50, 'offset': (page-1)*50}
        if kind != 'time':
            params['q'] = query
        records = get(base, headers, paths[kind], **params)
        if records:
            labels = {r['id']: str(r.get('entry_date') or r.get('activity_date') or r.get('occurred_at') or '') + ' · ' +
                      str(r.get('title') or r.get('activity') or r.get('caption') or r.get('text') or r.get('raw_text') or r['id'])[:100] +
                      (' · 規劃' if r.get('kind') == 'planned' else '') for r in records}
            with st.form('growth-add-link'):
                target = st.selectbox('選擇來源紀錄', list(labels), format_func=labels.get)
                note = st.text_area('關聯說明（可留空，不用重新寫日記）')
                consent = st.checkbox('確認建立關聯；不代表已完成目標或精通技能')
                submit = st.form_submit_button('連結這筆紀錄')
            if submit and consent:
                if not skill and not goal:
                    st.warning('請至少選擇一項技能或目標。')
                else:
                    result = action(base, headers, '/growth/links', {
                        'skill_id': skill or None, 'goal_id': goal or None,
                        'target_type': kind, 'target_id': target, 'note': note}, 'instruction_event_id')
                    if not result['active']:
                        st.warning('這項關聯先前已撤回；請在對應技能／目標內勾選包含已撤回，再明確恢復。')
                    else:
                        st.success('已連結；同一來源與同一組技能／目標不會重複新增。')
        else:
            st.info('沒有符合的來源。請改搜尋或翻頁；不會建立虛構日記來填滿列表。')
