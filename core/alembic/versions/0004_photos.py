"""Immutable local photo originals and append-only user annotations."""
from alembic import op

revision = '0004'
down_revision = '0003'


def upgrade():
    op.execute('''
    CREATE TABLE photos (
      id uuid PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      source_event_id uuid NOT NULL REFERENCES raw_events(id),
      sha256 text NOT NULL,
      mime_type text NOT NULL CHECK (mime_type IN ('image/jpeg','image/png','image/webp')),
      byte_size integer NOT NULL CHECK (byte_size > 0 AND byte_size <= 10485760),
      width integer NOT NULL CHECK (width > 0),
      height integer NOT NULL CHECK (height > 0),
      original bytea NOT NULL,
      preview bytea NOT NULL,
      saved_at timestamptz NOT NULL DEFAULT now(),
      CHECK (octet_length(original)=byte_size),
      CHECK (width::bigint * height <= 25000000)
    );
    CREATE TABLE photo_annotations (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      external_id text NOT NULL UNIQUE,
      photo_id uuid NOT NULL REFERENCES photos(id),
      activity_date date,
      caption text NOT NULL,
      journal_id uuid REFERENCES journal_entries(id),
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX photo_source_idx ON photos(source_event_id);
    CREATE INDEX photo_annotation_idx ON photo_annotations(photo_id,id DESC);
    GRANT SELECT, INSERT ON photos, photo_annotations TO lifeos_app;
    GRANT USAGE, SELECT ON SEQUENCE photo_annotations_id_seq TO lifeos_app;
    ''')


def downgrade():
    raise RuntimeError('Destructive downgrade disabled; restore a verified backup instead')
