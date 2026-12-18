"""Durable demonstration only. No planner registration or provider transport."""
import hashlib
import json
from datetime import date, timedelta
from uuid import uuid4

from app.database.engine import transaction
from app.database.store import run
from app.schemas.booking import Stay, Terms, Total
from app.services.orchestration import Rejected


def _require(value, code=409):
    if not value:
        raise Rejected(code)


def _hash(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def _fixture(guests):
    return Terms(
        product=Stay(property_key="DEMO-INN", city="Example City", country="ZZ",
                     latitude_e6=0, longitude_e6=0, check_in=date(2035, 6, 1),
                     check_out=date(2035, 6, 2), category="Demo suite", meals="None",
                     rooms=1, available_rooms=1, guests_per_room=9),
        adults=guests, children=0, infants=0, cancellation="Non-refundable simulation",
        conditions="Fictional one-night stay. No charge or actual reservation.",
        price=Total(currency="INR", base=100000, taxes=12000, mandatory_fees=3000,
                    total=115000, scope="whole_party_stay"))


def _lock(conn, owner, trip):
    _require(run(conn, """SELECT owner FROM sessions WHERE owner=:owner AND revoked_at IS NULL
        AND issued_at<=clock_timestamp() AND expires_at>clock_timestamp() FOR UPDATE""",
                 owner=owner).first(), 401)
    cid = run(conn, """SELECT c.id FROM conversations c JOIN trips t ON t.conversation_id=c.id
        WHERE c.owner=:owner AND t.id=:trip FOR UPDATE OF c,t""", owner=owner, trip=trip).scalar()
    _require(cid, 404)
    revision = run(conn, """SELECT revision,snapshot->>'travelers' AS guests FROM trip_revisions
        WHERE trip_id=:trip ORDER BY revision DESC LIMIT 1""", trip=trip).one()
    latest = run(conn, """SELECT o.*, d.approved, a.id AS grant_id, a.expires_at AS deadline,
            a.consumed_at, b.id AS attempt, b.state, r.reference, r.digest AS evidence
        FROM sandbox_offers o
        LEFT JOIN sandbox_decisions d ON d.offer_id=o.id
        LEFT JOIN sandbox_approvals a ON a.decision_id=d.id
        LEFT JOIN sandbox_attempts b ON b.approval_id=a.id
        LEFT JOIN sandbox_receipts r ON r.attempt_id=b.id
        WHERE o.owner=:owner AND o.conversation_id=:cid AND o.trip_id=:trip AND o.component='demo'
        ORDER BY o.version DESC LIMIT 1""", owner=owner, cid=cid, trip=trip).first()
    _require(run(conn, """SELECT 1 FROM sessions WHERE owner=:owner
        AND revoked_at IS NULL AND expires_at>clock_timestamp()""",owner=owner).scalar(),401)
    return cid, revision, latest


def _event(conn, offer, state, attempt=None):
    run(conn, """INSERT INTO sandbox_events(offer_id,attempt_id,state)
        VALUES (:offer,:attempt,:state)""", offer=offer, attempt=attempt, state=state)


def _snapshot(owner, cid, trip, revision, version):
    terms = _fixture(int(revision.guests)).model_dump(mode="json")
    party = _hash(owner, cid, trip, revision.revision, terms["adults"], "synthetic adults")
    native = f"DEMO-INN-{version}"
    return terms, party, native


def _digest(owner, cid, trip, revision, version, terms, party, native, expires):
    return _hash(owner, cid, trip, revision, "demo", version, "sandbox", native, terms,
                 party, "CREATE", int(expires.timestamp()*1000000))


def _valid(conn, row, revision):
    if row.revision != revision.revision:
        return False
    terms, party, native = _snapshot(row.owner, row.conversation_id, row.trip_id, revision, row.version)
    p = terms["price"]
    now = run(conn, "SELECT clock_timestamp()").scalar()
    return (now < (row.deadline or row.expires_at) and now < row.expires_at
            and row.amount == p["total"] and row.currency == p["currency"]
            and row.taxes == p["taxes"] and row.mandatory_fees == p["mandatory_fees"]
            and row.digest == _digest(row.owner, row.conversation_id, row.trip_id, row.revision,
                                      row.version, terms, party, native, row.expires_at))


def _issue(conn, owner, cid, trip, revision, previous):
    _require(not previous or not previous.attempt)
    version = previous.version+1 if previous else 1
    if previous and previous.approved is not False:
        _event(conn, previous.id, "EXPIRED")
    terms, party, native = _snapshot(owner, cid, trip, revision, version)
    expires = run(conn, "SELECT clock_timestamp()").scalar()+timedelta(minutes=10)
    digest = _digest(owner, cid, trip, revision.revision, version, terms, party, native, expires)
    oid = uuid4()
    p = terms["price"]
    run(conn, """INSERT INTO sandbox_offers(id,owner,conversation_id,trip_id,revision,component,
        version,provider,native_id,party_digest,amount,currency,mandatory_fees,taxes,terms,digest,expires_at)
        VALUES (:oid,:owner,:cid,:trip,:rev,'demo',:version,'sandbox',:native,:party,:total,:currency,
                :mandatory_fees,:taxes,CAST(:terms AS jsonb),:digest,:expires)""",
        oid=oid,owner=owner,cid=cid,trip=trip,rev=revision.revision,version=version,native=native,
        party=party,terms=json.dumps(terms),digest=digest,expires=expires,**p)
    _event(conn, oid, "AWAITING_APPROVAL")


def _view(conn, row, revision):
    if not row:
        return {"sandbox": True, "state": "DRAFT"}
    state = row.state
    if not state:
        if row.approved is False:
            state = "REJECTED"
        elif not _valid(conn, row, revision):
            state = "EXPIRED"
        else:
            state = "APPROVED" if row.approved else "AWAITING_APPROVAL"
    return dict(sandbox=True, state=state, offer_id=row.id, revision=row.revision,
                provider=row.provider, native_id=row.native_id, terms=row.terms,
                expires_at=row.deadline or row.expires_at,
                approval_id=row.grant_id if state=="APPROVED" else None,
                attempt_id=row.attempt, reference=row.reference if state=="CONFIRMED" else None)


def _decide(conn, row, yes):
    _require(row.approved is None)
    decision = uuid4()
    run(conn, """INSERT INTO sandbox_decisions(id,offer_id,action,approved)
        VALUES (:id,:oid,'CREATE',:yes)""", id=decision,oid=row.id,yes=yes)
    if yes:
        run(conn, """INSERT INTO sandbox_approvals(id,decision_id,expires_at)
            VALUES (:id,:decision,LEAST(:expiry,clock_timestamp()+interval '5 minutes'))""",
            id=uuid4(), decision=decision, expiry=row.expires_at)
    _event(conn, row.id, "APPROVED" if yes else "REJECTED")


def _claim(conn, row, grant):
    _require(grant and row.approved and row.grant_id==grant and not row.consumed_at)
    _require(run(conn, """UPDATE sandbox_approvals SET consumed_at=clock_timestamp()
        WHERE id=:id AND consumed_at IS NULL AND expires_at>clock_timestamp()
        AND EXISTS(SELECT 1 FROM sessions WHERE owner=:owner AND revoked_at IS NULL
        AND expires_at>clock_timestamp())""", id=grant,owner=row.owner).rowcount==1)
    attempt = uuid4()
    run(conn, """INSERT INTO sandbox_attempts(id,approval_id,state)
        VALUES (:id,:grant,'PREPARING')""", id=attempt, grant=grant)
    _event(conn, row.id, "PREPARING", attempt)
    return attempt

def _transition(conn, row, state):
    _require(row.state in ("PREPARING", "STATUS_UNKNOWN"))
    _require(state in ("STATUS_UNKNOWN", "CONFIRMED"))
    if state == "CONFIRMED":
        _require(row.evidence == row.digest and row.reference == "SIM-"+row.attempt.hex)
    if state != row.state:
        _require(run(conn, """UPDATE sandbox_attempts SET state=:state
            WHERE id=:aid AND state=:old""", state=state, aid=row.attempt, old=row.state).rowcount==1)
        _event(conn, row.id, state, row.attempt)


def _simulate(attempt, digest):
    # Pure synthetic supplier. No transaction, adapter choice, network or user input.
    return "SIM-"+attempt.hex, digest


def _record(engine, attempt, receipt):
    with transaction(engine) as conn:
        run(conn, """INSERT INTO sandbox_receipts(attempt_id,reference,digest)
            VALUES (:aid,:ref,:digest)""",aid=attempt,ref=receipt[0],digest=receipt[1])


def _finish(engine, owner, trip, attempt, ambiguous):
    with transaction(engine) as conn:
        _, revision, row = _lock(conn, owner, trip)
        _require(row and row.attempt==attempt)
        if row.state != "CONFIRMED":
            _transition(conn,row,"STATUS_UNKNOWN" if ambiguous else "CONFIRMED")
        return _view(conn, _lock(conn,owner,trip)[2], revision)


def handle(engine, owner, trip, operation, offer_id=None, approval_id=None):
    """Authenticated API only. A retry can inspect or reconcile but cannot re-send."""
    with transaction(engine) as conn:
        cid, revision, row = _lock(conn,owner,trip)
        if operation == "status":
            # A committed claim alone cannot prove dispatch. Never resend it.
            if row and row.state == "PREPARING":
                _transition(conn,row,"STATUS_UNKNOWN")
                row = _lock(conn,owner,trip)[2]
            return _view(conn,row,revision)
        if operation == "offer":
            _require((row.id if row else None)==offer_id)
            _issue(conn,owner,cid,trip,revision,row)
        else:
            _require(row and row.id==offer_id)
            if operation == "reconcile":
                _transition(conn,row,"CONFIRMED" if row.evidence else "STATUS_UNKNOWN")
            else:
                _require(_valid(conn,row,revision))
                if operation in ("approve","reject"):
                    _decide(conn,row,operation=="approve")
                else:
                    _require(operation=="simulate")
                    attempt = _claim(conn,row,approval_id)
        if operation != "simulate":
            return _view(conn,_lock(conn,owner,trip)[2],revision)

    try:
        receipt = _simulate(attempt,row.digest)
        _record(engine,attempt,receipt)
    except Exception:
        return _finish(engine,owner,trip,attempt,True)
    return _finish(engine,owner,trip,attempt,False)
