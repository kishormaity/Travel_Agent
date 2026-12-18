"""Isolated sandbox ledger, independent of trip retention."""
from alembic import op

revision = "l001"
down_revision = "f001"

IMMUTABLE = ("sandbox_offers", "sandbox_decisions", "sandbox_receipts", "sandbox_events")


def upgrade():
    op.execute("""
    CREATE TABLE sandbox_offers (
        id uuid PRIMARY KEY,
        owner varchar(48) NOT NULL CHECK(length(owner)=48),
        conversation_id uuid NOT NULL,
        trip_id varchar(37) NOT NULL,
        revision integer NOT NULL CHECK(revision>0),
        component text NOT NULL CHECK(component='demo'),
        version integer NOT NULL CHECK(version>0),
        provider text NOT NULL CHECK(provider='sandbox'),
        native_id text NOT NULL,
        party_digest char(64) NOT NULL,
        amount bigint NOT NULL CHECK(amount>=0),
        currency varchar(3) NOT NULL CHECK(currency ~ '^[A-Z]{3}$'),
        mandatory_fees bigint NOT NULL CHECK(mandatory_fees>=0),
        taxes bigint NOT NULL CHECK(taxes>=0),
        terms jsonb NOT NULL CHECK(jsonb_typeof(terms)='object'),
        digest char(64) UNIQUE NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        expires_at timestamptz NOT NULL CHECK(expires_at>created_at),
        UNIQUE(owner,conversation_id,trip_id,component,version)
    );
    CREATE TABLE sandbox_decisions (
        id uuid PRIMARY KEY,
        offer_id uuid NOT NULL UNIQUE REFERENCES sandbox_offers ON DELETE RESTRICT,
        action text NOT NULL CHECK(action='CREATE'),
        approved boolean NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    CREATE TABLE sandbox_approvals (
        id uuid PRIMARY KEY,
        decision_id uuid NOT NULL UNIQUE REFERENCES sandbox_decisions ON DELETE RESTRICT,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        expires_at timestamptz NOT NULL CHECK(expires_at>created_at),
        consumed_at timestamptz CHECK(consumed_at IS NULL OR
            (consumed_at>=created_at AND consumed_at<expires_at))
    );
    CREATE TABLE sandbox_attempts (
        id uuid PRIMARY KEY,
        approval_id uuid NOT NULL UNIQUE REFERENCES sandbox_approvals ON DELETE RESTRICT,
        state text NOT NULL CHECK(state IN ('PREPARING','STATUS_UNKNOWN','CONFIRMED','FAILED')),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    CREATE TABLE sandbox_receipts (
        attempt_id uuid PRIMARY KEY REFERENCES sandbox_attempts ON DELETE RESTRICT,
        reference text NOT NULL UNIQUE CHECK(reference LIKE 'SIM-%'),
        digest char(64) NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    CREATE TABLE sandbox_events (
        seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        offer_id uuid NOT NULL REFERENCES sandbox_offers ON DELETE RESTRICT,
        attempt_id uuid REFERENCES sandbox_attempts ON DELETE RESTRICT,
        state text NOT NULL CHECK(state IN ('AWAITING_APPROVAL','APPROVED','REJECTED',
            'PREPARING','STATUS_UNKNOWN','CONFIRMED','FAILED','EXPIRED')),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    CREATE INDEX sandbox_events_offer ON sandbox_events(offer_id,seq);
    CREATE FUNCTION sandbox_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'Immutable sandbox record';
    END $$;
    """)
    for table in IMMUTABLE:
        op.execute(f"CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION sandbox_immutable()")


def downgrade():
    op.execute("""
    LOCK TABLE sandbox_offers IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM sandbox_offers) THEN
            RAISE EXCEPTION 'Refusing to discard sandbox history';
        END IF;
    END $$;
    DROP TABLE sandbox_events, sandbox_receipts, sandbox_attempts,
               sandbox_approvals, sandbox_decisions, sandbox_offers;
    DROP FUNCTION sandbox_immutable();
    """)
