"""User-confirmed growth views. Evidence is not proficiency or goal completion."""
from datetime import date
from typing import Literal
from uuid import UUID, uuid5, NAMESPACE_URL
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from storage import connect

router = APIRouter()
TARGETS = {'event': ('event_id', 'raw_events'), 'journal': ('journal_id', 'journal_entries'),
           'time': ('time_entry_id', 'time_entries'), 'photo': ('photo_id', 'photos'),
           'summary': ('summary_id', 'discussion_summaries')}
TARGET_COLUMNS = tuple(column for column, _ in TARGETS.values())
Status = Literal['active', 'paused', 'completed', 'cancelled']


class Confirmed(BaseModel):
    model_config = ConfigDict(extra='forbid')
    external_id: str = Field(min_length=1, max_length=250)
    confirm: bool = False


class Skill(Confirmed):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default='', max_length=10000)
    parent_id: UUID | None = None
    source_event_id: UUID

    @field_validator('name')
    @classmethod
    def name_required(cls, value):
        if not value.strip():
            raise ValueError('Name required')
        return value.strip()


class Goal(Confirmed):
    title: str = Field(min_length=1, max_length=500)
    description: str = Field(default='', max_length=10000)
    due_date: date | None = None
    skill_id: UUID | None = None
    source_event_id: UUID

    @field_validator('title')
    @classmethod
    def title_required(cls, value):
        if not value.strip():
            raise ValueError('Title required')
        return value.strip()


class GoalUpdate(Goal):
    # Skill association is immutable in this version; avoid silently accepting it.
    skill_id: None = None
    status: Status
    note: str = Field(min_length=1, max_length=10000)
    expected_update_id: int | None = None

    @field_validator('note')
    @classmethod
    def note_required(cls, value):
        if not value.strip():
            raise ValueError('Explicit user statement required')
        return value


class Evidence(Confirmed):
    skill_id: UUID | None = None
    goal_id: UUID | None = None
    target_type: Literal['event', 'journal', 'time', 'photo', 'summary']
    target_id: UUID
    instruction_event_id: UUID
    note: str = Field(default='', max_length=10000)


class LinkState(Confirmed):
    active: bool
    instruction_event_id: UUID
    note: str = Field(default='', max_length=10000)
    expected_state_id: int | None = None


def confirmed(value):
    if not value.confirm:
        raise HTTPException(400, 'Explicit user confirmation required')


def exists(conn, table, ident):
    # table is always a developer-defined constant, never request text.
    columns = 'id,skill_id' if table == 'goals' else 'id'
    row = conn.execute(f'SELECT {columns} FROM {table} WHERE id=%s', (ident,)).fetchone()
    if not row:
        raise HTTPException(404, 'Referenced record not found')
    return row


def same(row, fields, values):
    if any(row[field] != value for field, value in zip(fields, values)):
        raise HTTPException(409, 'Operation ID already exists with different content')


def lock(conn, key):
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (key,))


@router.post('/skills')
def create_skill(entry: Skill):
    confirmed(entry)
    ident = uuid5(NAMESPACE_URL, 'lifeos:skill:' + entry.external_id)
    fields = ('parent_id', 'name', 'description', 'source_event_id')
    values = tuple(getattr(entry, k) for k in fields)
    with connect() as conn:
        exists(conn, 'raw_events', entry.source_event_id)
        if entry.parent_id:
            exists(conn, 'skills', entry.parent_id)
        conn.execute('''INSERT INTO skills(id,external_id,parent_id,name,description,source_event_id)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (external_id) DO NOTHING''',
            (ident, entry.external_id, *values))
        row = conn.execute('SELECT * FROM skills WHERE external_id=%s', (entry.external_id,)).fetchone()
        same(row, fields, values)
    return {'id': row['id']}


@router.get('/skills')
def list_skills(q: str = '', limit: int = Query(1000, ge=1, le=1000), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('''SELECT * FROM skills WHERE (name || ' ' || description) ILIKE %s
            ORDER BY created_at,id LIMIT %s OFFSET %s''', ('%' + q + '%', limit, offset)).fetchall()


GOAL_SELECT = '''SELECT g.id,g.external_id,g.skill_id,g.source_event_id,g.created_at,
    coalesce(u.title,g.title) AS title,coalesce(u.description,g.description) AS description,
    CASE WHEN u.id IS NULL THEN g.due_date ELSE u.due_date END AS due_date,
    coalesce(u.status,'active') AS status,u.id AS update_id,u.note AS latest_note
    FROM goals g LEFT JOIN LATERAL
    (SELECT * FROM goal_updates WHERE goal_id=g.id ORDER BY id DESC LIMIT 1) u ON true'''


@router.post('/goals')
def create_goal(entry: Goal):
    confirmed(entry)
    ident = uuid5(NAMESPACE_URL, 'lifeos:goal:' + entry.external_id)
    fields = ('skill_id', 'title', 'description', 'due_date', 'source_event_id')
    values = tuple(getattr(entry, k) for k in fields)
    with connect() as conn:
        exists(conn, 'raw_events', entry.source_event_id)
        if entry.skill_id:
            exists(conn, 'skills', entry.skill_id)
        conn.execute('''INSERT INTO goals(id,external_id,skill_id,title,description,due_date,source_event_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (external_id) DO NOTHING''',
            (ident, entry.external_id, *values))
        row = conn.execute('SELECT * FROM goals WHERE external_id=%s', (entry.external_id,)).fetchone()
        same(row, fields, values)
    return {'id': row['id']}


@router.get('/goals')
def list_goals(q: str = '', skill_id: UUID | None = None, status: Status | None = None,
               limit: int = Query(1000, ge=1, le=1000), offset: int = Query(0, ge=0)):
    with connect() as conn:
        return conn.execute('SELECT * FROM (' + GOAL_SELECT + ''') v
            WHERE (title || ' ' || description) ILIKE %s
            AND (%s::uuid IS NULL OR skill_id=%s) AND (%s::text IS NULL OR status=%s)
            ORDER BY created_at DESC,id LIMIT %s OFFSET %s''',
            ('%' + q + '%', skill_id, skill_id, status, status, limit, offset)).fetchall()


@router.get('/goals/{ident}/updates')
def goal_history(ident: UUID, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    with connect() as conn:
        exists(conn, 'goals', ident)
        return conn.execute('SELECT * FROM goal_updates WHERE goal_id=%s ORDER BY id DESC LIMIT %s OFFSET %s',
                            (ident, limit, offset)).fetchall()


@router.post('/goals/{ident}/updates')
def update_goal(ident: UUID, entry: GoalUpdate):
    confirmed(entry)
    fields = ('goal_id', 'title', 'description', 'due_date', 'status', 'note', 'source_event_id')
    values = (ident, entry.title, entry.description, entry.due_date, entry.status, entry.note, entry.source_event_id)
    with connect() as conn:
        lock(conn, 'goal:' + str(ident))
        lock(conn, 'goal-update:' + entry.external_id)
        exists(conn, 'goals', ident)
        exists(conn, 'raw_events', entry.source_event_id)
        previous = conn.execute('SELECT * FROM goal_updates WHERE external_id=%s', (entry.external_id,)).fetchone()
        if previous:
            same(previous, fields, values)
            return {'id': previous['id']}
        current = conn.execute('SELECT id FROM goal_updates WHERE goal_id=%s ORDER BY id DESC LIMIT 1', (ident,)).fetchone()
        if (current['id'] if current else None) != entry.expected_update_id:
            raise HTTPException(409, 'Goal changed; reload before editing')
        row = conn.execute('''INSERT INTO goal_updates
            (external_id,goal_id,title,description,due_date,status,note,source_event_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''', (entry.external_id, *values)).fetchone()
    return {'id': row['id']}


@router.post('/growth/links')
def create_link(entry: Evidence):
    confirmed(entry)
    if not entry.skill_id and not entry.goal_id:
        raise HTTPException(422, 'Choose a skill or a goal')
    target_column, target_table = TARGETS[entry.target_type]
    association_fields = ('skill_id', 'goal_id', *TARGET_COLUMNS)
    values = (entry.skill_id, entry.goal_id, *(entry.target_id if c == target_column else None for c in TARGET_COLUMNS))
    ident = uuid5(NAMESPACE_URL, 'lifeos:growth-link:' + entry.external_id)
    with connect() as conn:
        exists(conn, 'raw_events', entry.instruction_event_id)
        exists(conn, target_table, entry.target_id)
        if entry.skill_id:
            exists(conn, 'skills', entry.skill_id)
        if entry.goal_id:
            goal = exists(conn, 'goals', entry.goal_id)
            if entry.skill_id and goal['skill_id'] and entry.skill_id != goal['skill_id']:
                raise HTTPException(422, 'Goal belongs to another skill; link separately')
        conn.execute('''INSERT INTO growth_links
            (id,external_id,skill_id,goal_id,event_id,journal_id,time_entry_id,photo_id,summary_id,instruction_event_id,note)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
            (ident, entry.external_id, *values, entry.instruction_event_id, entry.note))
        row = conn.execute('SELECT * FROM growth_links WHERE external_id=%s', (entry.external_id,)).fetchone()
        if row:
            same(row, (*association_fields, 'instruction_event_id', 'note'), (*values, entry.instruction_event_id, entry.note))
        else:
            condition = ' AND '.join(f'{column} IS NOT DISTINCT FROM %s' for column in association_fields)
            row = conn.execute('SELECT * FROM growth_links WHERE ' + condition, values).fetchone()
        state = conn.execute('SELECT active FROM growth_link_states WHERE link_id=%s ORDER BY id DESC LIMIT 1', (row['id'],)).fetchone()
    return {'id': row['id'], 'active': state['active'] if state else True}


@router.post('/growth/links/{ident}/state')
def change_link_state(ident: UUID, entry: LinkState):
    confirmed(entry)
    fields = ('link_id', 'active', 'note', 'instruction_event_id')
    values = (ident, entry.active, entry.note, entry.instruction_event_id)
    with connect() as conn:
        lock(conn, 'growth-link:' + str(ident))
        lock(conn, 'growth-state:' + entry.external_id)
        exists(conn, 'growth_links', ident)
        exists(conn, 'raw_events', entry.instruction_event_id)
        old = conn.execute('SELECT * FROM growth_link_states WHERE external_id=%s', (entry.external_id,)).fetchone()
        if old:
            same(old, fields, values)
            return {'id': old['id']}
        current = conn.execute('SELECT id FROM growth_link_states WHERE link_id=%s ORDER BY id DESC LIMIT 1', (ident,)).fetchone()
        if (current['id'] if current else None) != entry.expected_state_id:
            raise HTTPException(409, 'Link changed; reload before editing')
        row = conn.execute('''INSERT INTO growth_link_states
            (external_id,link_id,active,note,instruction_event_id) VALUES (%s,%s,%s,%s,%s) RETURNING id''',
            (entry.external_id, *values)).fetchone()
    return {'id': row['id']}


LINK_QUERY = '''WITH RECURSIVE scope(id) AS (
    SELECT id FROM skills WHERE id=%(skill_id)s
    UNION SELECT s.id FROM skills s JOIN scope p ON s.parent_id=p.id)
    SELECT l.*,coalesce(l.skill_id,g.skill_id) AS effective_skill_id,
    coalesce(state.active,true) AS active,state.id AS state_id,
    CASE WHEN l.event_id IS NOT NULL THEN 'event' WHEN l.journal_id IS NOT NULL THEN 'journal'
         WHEN l.time_entry_id IS NOT NULL THEN 'time' WHEN l.photo_id IS NOT NULL THEN 'photo'
         ELSE 'summary' END AS target_type,
    coalesce(l.event_id,l.journal_id,l.time_entry_id,l.photo_id,l.summary_id) AS target_id,
    t.kind AS time_kind,t.started_at,t.ended_at {detail}
    FROM growth_links l LEFT JOIN goals g ON g.id=l.goal_id
    LEFT JOIN time_entries t ON t.id=l.time_entry_id
    LEFT JOIN LATERAL (SELECT id,active FROM growth_link_states WHERE link_id=l.id ORDER BY id DESC LIMIT 1) state ON true
    {joins}
    WHERE (%(skill_id)s::uuid IS NULL OR coalesce(l.skill_id,g.skill_id) IN (SELECT id FROM scope))
    AND (%(goal_id)s::uuid IS NULL OR l.goal_id=%(goal_id)s)
    AND (%(include_inactive)s OR coalesce(state.active,true))
    ORDER BY l.created_at DESC,l.id'''
DETAIL = ''', coalesce(j.text,t.activity,a.caption,s.text,e.raw_text,'') AS text,
    CASE WHEN l.summary_id IS NOT NULL THEN ARRAY(SELECT event_id FROM summary_sources WHERE summary_id=l.summary_id ORDER BY event_id)
         ELSE array_remove(ARRAY[coalesce(l.event_id,j.source_event_id,t.source_event_id,p.source_event_id)],NULL)
         END AS source_event_ids,
    j.entry_date AS journal_date,t.activity_date AS time_date,a.activity_date AS photo_date,
    e.occurred_at AS event_time'''
JOINS = '''LEFT JOIN journal_entries j ON j.id=l.journal_id
    LEFT JOIN photos p ON p.id=l.photo_id
    LEFT JOIN raw_events e ON e.id=l.event_id
    LEFT JOIN discussion_summaries s ON s.id=l.summary_id
    LEFT JOIN LATERAL (SELECT caption,activity_date FROM photo_annotations
        WHERE photo_id=l.photo_id ORDER BY id DESC LIMIT 1) a ON true'''


def scoped(conn, skill_id, goal_id):
    if skill_id:
        exists(conn, 'skills', skill_id)
    if goal_id:
        exists(conn, 'goals', goal_id)


@router.get('/growth/links')
def list_links(skill_id: UUID | None = None, goal_id: UUID | None = None,
               include_inactive: bool = False, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    with connect() as conn:
        scoped(conn, skill_id, goal_id)
        return conn.execute(LINK_QUERY.format(detail=DETAIL, joins=JOINS) + ' LIMIT %(limit)s OFFSET %(offset)s',
            dict(skill_id=skill_id, goal_id=goal_id, include_inactive=include_inactive, limit=limit, offset=offset)).fetchall()


def covered_minutes(intervals):
    """Union of known actual intervals; do not double count overlaps."""
    merged = []
    for start, end in sorted(intervals):
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        elif end > merged[-1][1]:
            merged[-1][1] = end
    return sum((end-start).total_seconds() for start, end in merged) / 60


@router.get('/growth/overview')
def overview(skill_id: UUID | None = None, goal_id: UUID | None = None):
    if (skill_id is None) == (goal_id is None):
        raise HTTPException(422, 'Choose exactly one skill or goal')
    with connect() as conn:
        scoped(conn, skill_id, goal_id)
        rows = conn.execute(LINK_QUERY.format(detail='', joins=''),
            dict(skill_id=skill_id, goal_id=goal_id, include_inactive=False)).fetchall()
    unique = {(r['target_type'], r['target_id']): r for r in rows}
    counts = {kind: sum(r['target_type'] == kind for r in unique.values()) for kind in TARGETS}
    actual = [r for r in unique.values() if r['target_type'] == 'time' and r['time_kind'] == 'actual']
    planned = [r for r in unique.values() if r['target_type'] == 'time' and r['time_kind'] == 'planned']
    intervals = [(r['started_at'], r['ended_at']) for r in actual if r['started_at'] is not None]
    return {'evidence_counts': counts, 'actual_activity_count': len(actual),
            'planned_activity_count': len(planned), 'actual_unknown_duration_count': len(actual)-len(intervals),
            'actual_covered_minutes': covered_minutes(intervals),
            'notice': '只計算已連結紀錄；時段排除重疊。投入不等於精通，沒有紀錄不等於沒有努力。'}
