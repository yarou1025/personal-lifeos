"""Source-linked time records and discussion summaries; additive migration."""
from alembic import op

revision = '0003'
down_revision = '0002'


def upgrade():
    op.execute('''
    CREATE TABLE time_entries (
      id uuid PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      source_event_id uuid NOT NULL REFERENCES raw_events(id),
      kind text NOT NULL CHECK (kind IN ('planned','actual')),
      activity text NOT NULL,
      activity_date date NOT NULL,
      timezone text NOT NULL,
      started_at timestamptz,
      ended_at timestamptz,
      recorded_at timestamptz NOT NULL DEFAULT now(),
      CHECK ((started_at IS NULL AND ended_at IS NULL) OR
             (started_at IS NOT NULL AND ended_at IS NOT NULL AND ended_at > started_at))
    );
    CREATE INDEX time_date_idx ON time_entries(activity_date,kind);
    CREATE TABLE discussion_summaries (
      id uuid PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      title text NOT NULL,
      text text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE summary_sources (
      summary_id uuid NOT NULL REFERENCES discussion_summaries(id),
      event_id uuid NOT NULL REFERENCES raw_events(id),
      PRIMARY KEY(summary_id,event_id)
    );
    GRANT SELECT, INSERT ON time_entries, discussion_summaries, summary_sources TO lifeos_app;
    ''')


def downgrade():
    raise RuntimeError('Destructive downgrade disabled; restore a verified backup instead')
