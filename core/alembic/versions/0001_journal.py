from alembic import op
revision = '0001'
down_revision = None

def upgrade():
    op.execute('''
    CREATE TABLE raw_events (
      id uuid PRIMARY KEY,
      source text NOT NULL,
      external_id text NOT NULL,
      occurred_at timestamptz,
      received_at timestamptz NOT NULL DEFAULT now(),
      raw_text text NOT NULL,
      payload jsonb NOT NULL DEFAULT '{}',
      UNIQUE(source, external_id)
    );
    CREATE TABLE journal_entries (
      id uuid PRIMARY KEY,
      source_event_id uuid NOT NULL REFERENCES raw_events(id),
      entry_date date NOT NULL,
      text text NOT NULL,
      tags jsonb NOT NULL DEFAULT '[]',
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(source_event_id)
    );
    CREATE INDEX journal_date_idx ON journal_entries(entry_date);
    CREATE TABLE journal_revisions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      journal_id uuid NOT NULL REFERENCES journal_entries(id),
      previous_text text NOT NULL,
      changed_at timestamptz NOT NULL DEFAULT now()
    );
    ''')

def downgrade():
    raise RuntimeError('Destructive downgrade disabled; restore a verified backup instead')
