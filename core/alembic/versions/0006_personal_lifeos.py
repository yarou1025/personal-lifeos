"""Independent reliable capture and provenance-aware knowledge core."""
from alembic import op

revision = '0006'
down_revision = '0005'


def upgrade():
    op.execute('''
    CREATE TABLE capture_settings (
      user_id bigint NOT NULL, chat_id bigint NOT NULL,
      mode text NOT NULL DEFAULT 'auto' CHECK(mode IN ('auto','diary','ask')),
      timezone text NOT NULL DEFAULT 'Asia/Taipei', language text NOT NULL DEFAULT 'zh-TW',
      PRIMARY KEY(user_id,chat_id)
    );
    CREATE TABLE capture_messages (
      id uuid PRIMARY KEY, source text NOT NULL DEFAULT 'telegram',
      user_id bigint NOT NULL, chat_id bigint NOT NULL, message_id bigint NOT NULL,
      content text, recorded_at timestamptz NOT NULL, received_at timestamptz NOT NULL DEFAULT now(),
      timezone text NOT NULL, mode text NOT NULL,
      intent text NOT NULL CHECK(intent IN ('journal','ask','both','search','uncertain','cancel')),
      status text NOT NULL DEFAULT 'pending', journal_authorized boolean NOT NULL DEFAULT false,
      expires_at timestamptz, purged_at timestamptz,
      UNIQUE(source,chat_id,message_id)
    );
    CREATE INDEX capture_expiry_idx ON capture_messages(expires_at) WHERE content IS NOT NULL;
    CREATE TABLE capture_tombstones (id uuid PRIMARY KEY);
    GRANT SELECT, INSERT ON capture_tombstones TO lifeos_app;
    CREATE TABLE capture_confirmations (
      id uuid PRIMARY KEY, message_id uuid NOT NULL UNIQUE REFERENCES capture_messages(id) ON DELETE CASCADE,
      state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','done','cancelled','expired')),
      choice text, expires_at timestamptz NOT NULL DEFAULT now() + interval '1 day'
    );
    CREATE TABLE capture_jobs (
      id uuid PRIMARY KEY, message_id uuid NOT NULL REFERENCES capture_messages(id) ON DELETE CASCADE,
      operation text NOT NULL CHECK(operation IN ('extract','answer','search','concern')),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','done','failed')),
      attempts integer NOT NULL DEFAULT 0, available_at timestamptz NOT NULL DEFAULT now(),
      lease_until timestamptz, result jsonb, error_code text,
      UNIQUE(message_id,operation)
    );
    CREATE INDEX capture_jobs_ready_idx ON capture_jobs(status,available_at);
    CREATE TABLE knowledge_records (
      id uuid PRIMARY KEY, message_id uuid NOT NULL REFERENCES capture_messages(id) ON DELETE CASCADE,
      ordinal integer NOT NULL, content text NOT NULL, source_excerpt text NOT NULL,
      occurred_date date, temporal_precision text NOT NULL DEFAULT 'unknown',
      information_type text NOT NULL, domains jsonb NOT NULL DEFAULT '[]',
      topics jsonb NOT NULL DEFAULT '[]', extraction_version text NOT NULL,
      confirmed boolean NOT NULL DEFAULT false, revision integer NOT NULL DEFAULT 1,
      UNIQUE(message_id,ordinal)
    );
    CREATE INDEX knowledge_date_idx ON knowledge_records(occurred_date);
    CREATE INDEX knowledge_fts_idx ON knowledge_records USING gin(to_tsvector('simple',content));
    CREATE TABLE knowledge_revisions (
      id uuid PRIMARY KEY, record_id uuid NOT NULL REFERENCES knowledge_records(id) ON DELETE CASCADE,
      previous jsonb NOT NULL, changed_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE concern_summaries (
      message_id uuid PRIMARY KEY REFERENCES capture_messages(id) ON DELETE CASCADE,
      text text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      kind text NOT NULL DEFAULT 'ai_concern_summary', prompt_version text NOT NULL
    );
    CREATE TABLE knowledge_reviews (
      id uuid PRIMARY KEY, user_id bigint NOT NULL, chat_id bigint NOT NULL,
      period text NOT NULL CHECK(period IN ('day','week','month','quarter')),
      starts_on date NOT NULL, ends_before date NOT NULL, timezone text NOT NULL,
      text text NOT NULL, version integer NOT NULL, stale boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL DEFAULT now(),
      CHECK(ends_before > starts_on)
    );
    CREATE TABLE knowledge_evidence (
      review_id uuid NOT NULL REFERENCES knowledge_reviews(id) ON DELETE CASCADE,
      record_id uuid NOT NULL REFERENCES knowledge_records(id) ON DELETE CASCADE,
      PRIMARY KEY(review_id,record_id)
    );
    CREATE TABLE life_experiments (
      id uuid PRIMARY KEY, user_id bigint NOT NULL, chat_id bigint NOT NULL,
      observation text NOT NULL, hypothesis text NOT NULL, action text NOT NULL,
      evidence_ids jsonb NOT NULL DEFAULT '[]', outcome text,
      status text NOT NULL DEFAULT 'chosen' CHECK(status IN ('chosen','completed','cancelled')),
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE record_embeddings (
      record_id uuid PRIMARY KEY REFERENCES knowledge_records(id) ON DELETE CASCADE,
      model text NOT NULL, embedding jsonb NOT NULL
    );
    CREATE TABLE knowledge_entities (
      id uuid PRIMARY KEY, user_id bigint NOT NULL, chat_id bigint NOT NULL,
      kind text NOT NULL CHECK(kind IN ('project','person','book','goal','topic')),
      name text NOT NULL, UNIQUE(user_id,chat_id,kind,name)
    );
    CREATE TABLE knowledge_relationships (
      record_id uuid NOT NULL REFERENCES knowledge_records(id) ON DELETE CASCADE,
      entity_id uuid NOT NULL REFERENCES knowledge_entities(id) ON DELETE CASCADE,
      relation text NOT NULL, PRIMARY KEY(record_id,entity_id,relation)
    );
    CREATE TABLE review_jobs (
      id uuid PRIMARY KEY, user_id bigint NOT NULL, chat_id bigint NOT NULL,
      day date NOT NULL, period text NOT NULL, timezone text NOT NULL,
      status text NOT NULL DEFAULT 'pending', attempts integer NOT NULL DEFAULT 0,
      available_at timestamptz NOT NULL DEFAULT now(), lease_until timestamptz,
      result jsonb, error_code text, notify boolean NOT NULL DEFAULT false,
      UNIQUE(user_id,chat_id,day,period)
    );
    CREATE TABLE review_deliveries (
      job_id uuid PRIMARY KEY REFERENCES review_jobs(id) ON DELETE CASCADE,
      sent_at timestamptz NOT NULL DEFAULT now()
    );
    GRANT SELECT, INSERT, UPDATE, DELETE ON record_embeddings,knowledge_entities,
      knowledge_relationships,review_jobs,review_deliveries TO lifeos_app;
    CREATE TABLE capture_bot_state (name text PRIMARY KEY, value bigint NOT NULL);
    CREATE TABLE capture_deliveries (
      job_id uuid PRIMARY KEY REFERENCES capture_jobs(id) ON DELETE CASCADE,
      sent_at timestamptz NOT NULL DEFAULT now()
    );
    GRANT SELECT, INSERT, UPDATE, DELETE ON capture_bot_state,capture_deliveries TO lifeos_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON capture_settings,capture_messages,capture_confirmations,
      capture_jobs,knowledge_records,knowledge_revisions,concern_summaries,knowledge_reviews,
      knowledge_evidence,life_experiments TO lifeos_app;
    ''')


def downgrade():
    raise RuntimeError('請使用已驗證備份還原；禁止破壞性降版')
