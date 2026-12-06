"""Bind Telegram buttons to backend source IDs, not optional reply metadata."""
from alembic import op

revision = '0007'
down_revision = '0006'


def upgrade():
    op.execute('''
    CREATE TABLE telegram_message_links (
      chat_id bigint NOT NULL,
      bot_message_id bigint NOT NULL,
      message_id uuid NOT NULL REFERENCES capture_messages(id) ON DELETE CASCADE,
      purpose text NOT NULL CHECK(purpose IN ('confirm','save')),
      PRIMARY KEY(chat_id,bot_message_id)
    );
    CREATE TABLE telegram_failure_notices (
      job_id uuid PRIMARY KEY REFERENCES capture_jobs(id) ON DELETE CASCADE,
      sent_at timestamptz NOT NULL DEFAULT now()
    );
    GRANT SELECT, INSERT, DELETE ON telegram_message_links,telegram_failure_notices TO lifeos_app;
    ''')


def downgrade():
    raise RuntimeError('禁止破壞性降版；請使用已驗證備份還原')
