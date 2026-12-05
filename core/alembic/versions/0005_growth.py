"""User-confirmed skills/goals with source-linked evidence, no invented levels."""
from alembic import op

revision = '0005'
down_revision = '0004'


def upgrade():
    op.execute('''
    CREATE TABLE skills (
      id uuid PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      parent_id uuid REFERENCES skills(id),
      name text NOT NULL,
      description text NOT NULL,
      source_event_id uuid NOT NULL REFERENCES raw_events(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      CHECK (parent_id IS DISTINCT FROM id)
    );
    CREATE TABLE goals (
      id uuid PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      skill_id uuid REFERENCES skills(id),
      title text NOT NULL,
      description text NOT NULL,
      due_date date,
      source_event_id uuid NOT NULL REFERENCES raw_events(id),
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE goal_updates (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      goal_id uuid NOT NULL REFERENCES goals(id),
      title text NOT NULL,
      description text NOT NULL,
      due_date date,
      status text NOT NULL CHECK (status IN ('active','paused','completed','cancelled')),
      note text NOT NULL,
      source_event_id uuid NOT NULL REFERENCES raw_events(id),
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX goal_updates_idx ON goal_updates(goal_id,id DESC);
    CREATE TABLE growth_links (
      id uuid PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      skill_id uuid REFERENCES skills(id),
      goal_id uuid REFERENCES goals(id),
      event_id uuid REFERENCES raw_events(id),
      journal_id uuid REFERENCES journal_entries(id),
      time_entry_id uuid REFERENCES time_entries(id),
      photo_id uuid REFERENCES photos(id),
      summary_id uuid REFERENCES discussion_summaries(id),
      instruction_event_id uuid NOT NULL REFERENCES raw_events(id),
      note text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      CHECK (num_nonnulls(skill_id,goal_id) >= 1),
      CHECK (num_nonnulls(event_id,journal_id,time_entry_id,photo_id,summary_id) = 1),
      UNIQUE NULLS NOT DISTINCT (skill_id,goal_id,event_id,journal_id,time_entry_id,photo_id,summary_id)
    );
    CREATE TABLE growth_link_states (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      link_id uuid NOT NULL REFERENCES growth_links(id),
      active boolean NOT NULL,
      note text NOT NULL,
      instruction_event_id uuid NOT NULL REFERENCES raw_events(id),
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX growth_link_states_idx ON growth_link_states(link_id,id DESC);
    CREATE INDEX growth_skill_idx ON growth_links(skill_id);
    CREATE INDEX growth_goal_idx ON growth_links(goal_id);
    GRANT SELECT, INSERT ON skills, goals, goal_updates, growth_links, growth_link_states TO lifeos_app;
    GRANT USAGE, SELECT ON SEQUENCE goal_updates_id_seq, growth_link_states_id_seq TO lifeos_app;
    ''')


def downgrade():
    raise RuntimeError('Destructive downgrade disabled; restore a verified backup instead')
