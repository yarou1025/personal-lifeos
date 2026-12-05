"""Separate runtime credentials from the schema/migration owner."""
import os
import re
from alembic import op
revision = '0002'
down_revision = '0001'


def upgrade():
    password = os.environ['LIFEOS_RUNTIME_PASSWORD']
    # Deliberately accept only generated hex secrets; never interpolate arbitrary SQL.
    if not re.fullmatch(r'[0-9a-f]{64}', password):
        raise ValueError('LIFEOS_RUNTIME_PASSWORD must be 64 random hexadecimal characters')
    op.execute(f"CREATE ROLE lifeos_app LOGIN PASSWORD '{password}'")
    op.execute('''
      GRANT CONNECT ON DATABASE lifeos TO lifeos_app;
      GRANT USAGE ON SCHEMA public TO lifeos_app;
      GRANT SELECT, INSERT ON raw_events, journal_entries, journal_revisions TO lifeos_app;
      GRANT UPDATE(text) ON journal_entries TO lifeos_app;
      GRANT USAGE, SELECT ON SEQUENCE journal_revisions_id_seq TO lifeos_app;
    ''')


def downgrade():
    raise RuntimeError('Destructive downgrade disabled')
