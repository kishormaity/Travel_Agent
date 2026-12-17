"""Initial PostgreSQL application schema."""
from alembic import op

revision = "f001"
down_revision = None


def upgrade():
    op.execute("""
    CREATE TABLE sessions (
        owner varchar(48) PRIMARY KEY CHECK(length(owner)=48),
        issued_at timestamptz NOT NULL,
        expires_at timestamptz NOT NULL CHECK(expires_at > issued_at),
        revoked_at timestamptz
    );
    CREATE INDEX session_expiry ON sessions(expires_at);
    CREATE INDEX session_revoked ON sessions(revoked_at) WHERE revoked_at IS NOT NULL;
    CREATE TABLE conversations (
        id uuid PRIMARY KEY,
        owner varchar(48) NOT NULL REFERENCES sessions ON DELETE CASCADE,
        updated_at timestamptz NOT NULL,
        summary varchar(6000) NOT NULL DEFAULT '',
        boundary smallint NOT NULL DEFAULT 0 CHECK(boundary BETWEEN 0 AND 24),
        last_request uuid NOT NULL
    );
    CREATE INDEX conversation_recent ON conversations(owner, updated_at DESC, id);
    CREATE TABLE messages (
        id uuid PRIMARY KEY,
        conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
        position smallint NOT NULL CHECK(position BETWEEN 0 AND 23),
        role varchar(12) NOT NULL CHECK(role IN ('human','ai','system')),
        content text NOT NULL CHECK(octet_length(content)<=65536),
        created_at timestamptz NOT NULL,
        UNIQUE(conversation_id, position)
    );
    CREATE TABLE trips (
        id varchar(37) PRIMARY KEY CHECK(id ~ '^trip-[a-f0-9]{32}$'),
        conversation_id uuid NOT NULL UNIQUE REFERENCES conversations ON DELETE CASCADE,
        created_at timestamptz NOT NULL
    );
    CREATE TABLE trip_revisions (
        trip_id varchar(37) NOT NULL REFERENCES trips ON DELETE CASCADE,
        revision integer NOT NULL CHECK(revision>0),
        request_id uuid UNIQUE NOT NULL,
        created_at timestamptz NOT NULL,
        snapshot jsonb NOT NULL CHECK(jsonb_typeof(snapshot)='object'
            AND snapshot->>'trip_id'=trip_id AND octet_length(snapshot::text)<=1200000),
        PRIMARY KEY(trip_id, revision)
    )
    """)


def downgrade():
    op.execute("DROP TABLE trip_revisions, trips, messages, conversations, sessions")
