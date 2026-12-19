"""Durable demonstration only. No planner registration or provider transport."""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

from app.database.engine import transaction
from app.database.store import run
from app.schemas.booking import Flight, Leg, Stay, Terms, Total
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


def _flight(guests):
    departure = datetime(2035, 6, 1, 8, tzinfo=timezone.utc)
    leg = Leg(origin="AAA", destination="BBB", number="DEMO-01", journey=1,
              departure=departure, arrival=departure+timedelta(hours=2),
              cabin="Demo economy", baggage="One fictional cabin bag")
    return Terms(product=Flight(legs=(leg,)), adults=guests, children=0, infants=0,
                 cancellation="Non-refundable simulation",
                 conditions="Fictional route and airports. No ticket or actual flight.",
                 price=Total(currency="INR",base=200000,taxes=18000,mandatory_fees=2000,
                             total=220000,scope="whole_party_journey"))


def _prefix(component):
    _require(component in ("flight","hotel"),422)
    return "DEMO-AIR-" if component=="flight" else "DEMO-INN-"


def _kind(row):
    return "flight" if row.native_id.startswith("DEMO-AIR-") else "hotel"


_ROWS = """SELECT o.*, d.approved, a.id AS grant_id, a.expires_at AS deadline,
            a.consumed_at, b.id AS attempt, b.state, r.reference, r.digest AS evidence
        FROM sandbox_offers o
        LEFT JOIN sandbox_decisions d ON d.offer_id=o.id
        LEFT JOIN sandbox_approvals a ON a.decision_id=d.id
        LEFT JOIN sandbox_attempts b ON b.approval_id=a.id
        LEFT JOIN sandbox_receipts r ON r.attempt_id=b.id
        WHERE o.owner=:owner AND o.conversation_id=:cid AND o.trip_id=:trip AND o.component='demo'
"""


def _lock(conn, owner, trip, component="hotel"):
    _require(run(conn, """SELECT owner FROM sessions WHERE owner=:owner AND revoked_at IS NULL
        AND issued_at<=clock_timestamp() AND expires_at>clock_timestamp() FOR UPDATE""",
                 owner=owner).first(), 401)
    cid = run(conn, """SELECT c.id FROM conversations c JOIN trips t ON t.conversation_id=c.id
        WHERE c.owner=:owner AND t.id=:trip FOR UPDATE OF c,t""", owner=owner, trip=trip).scalar()
    _require(cid, 404)
    revision = run(conn, """SELECT revision,snapshot->>'travelers' AS guests FROM trip_revisions
        WHERE trip_id=:trip ORDER BY revision DESC LIMIT 1""", trip=trip).one()
    latest = run(conn, _ROWS + """
        AND o.native_id LIKE :prefix ORDER BY o.version DESC LIMIT 1""",
        owner=owner, cid=cid, trip=trip, prefix=_prefix(component)+"%").first()
    _require(run(conn, """SELECT 1 FROM sessions WHERE owner=:owner
        AND revoked_at IS NULL AND expires_at>clock_timestamp()""",owner=owner).scalar(),401)
    return cid, revision, latest


def _event(conn, offer, state, attempt=None):
    run(conn, """INSERT INTO sandbox_events(offer_id,attempt_id,state)
        VALUES (:offer,:attempt,:state)""", offer=offer, attempt=attempt, state=state)


def _snapshot(owner, cid, trip, revision, version, component):
    fixture = _flight if component=="flight" else _fixture
    terms = fixture(int(revision.guests)).model_dump(mode="json")
    party = _hash(owner, cid, trip, revision.revision, terms["adults"], "synthetic adults")
    native = _prefix(component)+str(version)
    return terms, party, native


def _digest(owner, cid, trip, revision, version, terms, party, native, expires):
    return _hash(owner, cid, trip, revision, "demo", version, "sandbox", native, terms,
                 party, "CREATE", int(expires.timestamp()*1000000))


def _valid(conn, row, revision):
    if row.revision != revision.revision:
        return False
    terms, party, native = _snapshot(row.owner, row.conversation_id, row.trip_id, revision, row.version, _kind(row))
    p = terms["price"]
    now = run(conn, "SELECT clock_timestamp()").scalar()
    return (now < (row.deadline or row.expires_at) and now < row.expires_at
            and row.native_id == native and row.party_digest == party and row.terms == terms
            and row.amount == p["total"] and row.currency == p["currency"]
            and row.taxes == p["taxes"] and row.mandatory_fees == p["mandatory_fees"]
            and row.digest == _digest(row.owner, row.conversation_id, row.trip_id, row.revision,
                                      row.version, terms, party, native, row.expires_at))


def _issue(conn, owner, cid, trip, revision, previous, component):
    _require(not previous or not previous.attempt)
    # l001 allocates versions across the trip. Native ID namespaces isolate products.
    version = run(conn, """SELECT coalesce(max(version),0)+1 FROM sandbox_offers
        WHERE owner=:owner AND conversation_id=:cid AND trip_id=:trip AND component='demo'""",
        owner=owner,cid=cid,trip=trip).scalar_one()
    if previous and previous.approved is not False:
        _event(conn, previous.id, "EXPIRED")
    terms, party, native = _snapshot(owner, cid, trip, revision, version, component)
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


def _view(conn, row, revision, *, superseded=False):
    if not row:
        return {"sandbox": True, "state": "DRAFT"}
    state = row.state
    if not state:
        if row.approved is False:
            state = "REJECTED"
        elif superseded or not _valid(conn, row, revision):
            state = "EXPIRED"
        else:
            state = "APPROVED" if row.approved else "AWAITING_APPROVAL"
    approval = ("CONSUMED" if row.consumed_at else "REJECTED" if row.approved is False
                else "EXPIRED" if state=="EXPIRED" else "APPROVED" if row.approved else "NOT_GRANTED")
    return dict(sandbox=True, state=state, offer_id=row.id, revision=row.revision,
                component=_kind(row), trip_id=row.trip_id, approval=approval,
                payment="NOT_APPLICABLE", offer_expires_at=row.expires_at,
                approval_expires_at=row.deadline, created_at=row.created_at,
                preparation_expired=state=="FAILED" and row.reference=="SIM-EXPIRED-"+row.attempt.hex,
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
    _require(state in ("STATUS_UNKNOWN", "CONFIRMED", "FAILED"))
    if state != "STATUS_UNKNOWN":
        _require(state == _outcome(row))
    if state != row.state:
        _require(run(conn, """UPDATE sandbox_attempts SET state=:state
            WHERE id=:aid AND state=:old""", state=state, aid=row.attempt, old=row.state).rowcount==1)
        _event(conn, row.id, state, row.attempt)


def _outcome(row):
    if not row.attempt or row.evidence != row.digest:
        return "STATUS_UNKNOWN"
    if row.reference == "SIM-"+row.attempt.hex:
        return "CONFIRMED"
    if row.reference in ("SIM-FAILED-"+row.attempt.hex, "SIM-EXPIRED-"+row.attempt.hex):
        return "FAILED"
    return "STATUS_UNKNOWN"


def _simulate(attempt, digest):
    # Pure synthetic supplier. No transaction, adapter choice, network or user input.
    return "SIM-"+attempt.hex, digest


def _record(engine, attempt, receipt):
    with transaction(engine) as conn:
        run(conn, """INSERT INTO sandbox_receipts(attempt_id,reference,digest)
            VALUES (:aid,:ref,:digest)""",aid=attempt,ref=receipt[0],digest=receipt[1])


def _finish(engine, owner, trip, attempt, ambiguous, component):
    with transaction(engine) as conn:
        _, revision, row = _lock(conn, owner, trip, component)
        _require(row and row.attempt==attempt)
        if row.state not in ("CONFIRMED","FAILED"):
            _transition(conn,row,"STATUS_UNKNOWN" if ambiguous else _outcome(row))
        return _view(conn, _lock(conn,owner,trip,component)[2], revision)


def handle(engine, owner, trip, operation, offer_id=None, approval_id=None, component="hotel"):
    """Authenticated API only. A retry can inspect or reconcile but cannot re-send."""
    with transaction(engine) as conn:
        cid, revision, row = _lock(conn,owner,trip,component)
        if operation == "status":
            # A committed claim alone cannot prove dispatch. Never resend it.
            if row and row.state == "PREPARING":
                _transition(conn,row,"STATUS_UNKNOWN")
                row = _lock(conn,owner,trip,component)[2]
            return _view(conn,row,revision)
        if operation == "offer":
            _require((row.id if row else None)==offer_id)
            _issue(conn,owner,cid,trip,revision,row,component)
        else:
            _require(row and row.id==offer_id)
            if operation == "reconcile":
                _transition(conn,row,_outcome(row))
            else:
                _require(_valid(conn,row,revision))
                if operation in ("approve","reject"):
                    _decide(conn,row,operation=="approve")
                else:
                    _require(operation=="simulate")
                    attempt = _claim(conn,row,approval_id)
        if operation != "simulate":
            return _view(conn,_lock(conn,owner,trip,component)[2],revision)

    try:
        # Expiry before synthetic dispatch is a known refusal. Never infer failure after dispatch.
        if _prepared_at() >= row.expires_at:
            receipt = ("SIM-EXPIRED-"+attempt.hex,row.digest)
        else:
            receipt = _simulate(attempt,row.digest)
        if receipt is not None:
            _record(engine,attempt,receipt)
    except Exception:
        return _finish(engine,owner,trip,attempt,True,component)
    return _finish(engine,owner,trip,attempt,False,component)

def _prepared_at():
    return datetime.now(timezone.utc)


def history(engine, owner, trip, *, offer_id=None, before=None):
    """Read-only snapshots. Never disclose a reusable grant through the history API."""
    with transaction(engine) as conn:
        cid, revision, _ = _lock(conn,owner,trip)
        params = dict(owner=owner,cid=cid,trip=trip)
        condition = ""
        if offer_id:
            condition = " AND o.id=:oid"
            params["oid"] = offer_id
        elif before:
            condition = " AND o.version<:before"
            params["before"] = before
        rows = run(conn,_ROWS+condition+" ORDER BY o.version DESC LIMIT 21",**params).all()
        if offer_id:
            _require(rows,404)
        latest = {}
        for component in ("hotel","flight"):
            latest[component] = run(conn, """SELECT max(version) FROM sandbox_offers
                WHERE owner=:owner AND conversation_id=:cid AND trip_id=:trip
                AND component='demo' AND native_id LIKE :prefix""",owner=owner,cid=cid,
                trip=trip,prefix=_prefix(component)+"%").scalar()
        items = []
        for row in rows[:20]:
            current = row.version == latest[_kind(row)]
            result = _view(conn,row,revision,superseded=not current)
            result.pop("approval_id")
            result["current"] = current
            if offer_id:
                events = run(conn, """SELECT state,created_at FROM sandbox_events
                    WHERE offer_id=:oid ORDER BY seq""",oid=row.id)
                result["events"] = [dict(e._mapping) for e in events]
                return result
            items.append(result)
        return dict(sandbox=True,items=items,before=rows[19].version if len(rows)>20 else None)
