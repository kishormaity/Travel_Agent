"""Parameterized PostgreSQL operations. No connection survives a method call."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from sqlalchemy import text

from app.database.engine import transaction
from app.memory import ConversationMemory


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc)


def run(conn, sql, **values):
    return conn.execute(text(sql), values)


def owned(conn, owner, now):
    return run(conn, """SELECT expires_at FROM sessions WHERE owner=:owner AND revoked_at IS NULL
                         AND issued_at<=:now AND expires_at>:now""", owner=owner, now=utc(now)).scalar()


def create_session(engine, owner, now, expires, limit, active):
    with transaction(engine) as conn:
        cleanup(conn, now, active)
        if run(conn, "SELECT count(*) FROM (SELECT 1 FROM sessions LIMIT :cap) s", cap=limit).scalar() >= limit:
            return False
        run(conn, "INSERT INTO sessions(owner, issued_at, expires_at) VALUES (:owner,:now,:expires)",
            owner=owner, now=utc(now), expires=utc(expires))
        return True


def cleanup(conn, now, active):
    # Call under the admission lock. Never sweep a reserved owner's rows.
    for clause in ("revoked_at IS NOT NULL ORDER BY revoked_at", "expires_at<=:now ORDER BY expires_at"):
        run(conn, """DELETE FROM sessions WHERE owner IN (
            SELECT owner FROM sessions WHERE owner <> ALL(CAST(:active AS varchar[])) AND """
            + clause + " LIMIT 16)", active=list(active), now=utc(now))


def load(conn, owner, cid):
    row = run(conn, "SELECT summary,boundary FROM conversations WHERE owner=:owner AND id=:cid",
              owner=owner, cid=cid).first()
    if row is None:
        return None
    memory = ConversationMemory()
    previous = run(conn, LATEST + "AND c.id=:cid", owner=owner, cid=cid).first()
    if previous:
        memory.requirements = previous.snapshot.get("validated_request", {})
    memory.summary, memory.summarized_up_to = row
    types = {"human": HumanMessage, "ai": AIMessage, "system": SystemMessage}
    for item in run(conn, """SELECT * FROM messages WHERE conversation_id=:cid ORDER BY position""", cid=cid):
        memory.add_message(types[item.role](content=item.content, id=str(item.id)))
    if memory.summarized_up_to > len(memory.messages):
        raise ValueError("Invalid memory boundary")
    return memory


def saved(engine,owner):
    with transaction(engine) as conn:
        return set(run(conn,"SELECT c.id::text FROM conversations c JOIN trips t ON t.conversation_id=c.id "
                            "WHERE c.owner=:owner",owner=owner).scalars())


def reserve(engine, owner, cid, now, new, evict):
    with transaction(engine) as conn:
        if not owned(conn, owner, now):
            return None
        if new:
            if evict:
                removed = run(conn, "DELETE FROM conversations WHERE owner=:owner AND id=:cid AND NOT EXISTS "
                              "(SELECT 1 FROM trips WHERE conversation_id=:cid)",owner=owner,cid=evict)
                if removed.rowcount!=1:
                    return None
            run(conn, """INSERT INTO conversations(id,owner,updated_at,last_request)
                         VALUES (:cid,:owner,:now,:cid)""",
                cid=cid, owner=owner, now=utc(now))
        return load(conn, owner, cid)


def save_memory(conn, cid, memory, now, clean):
    memory.trim()
    if not 0 <= memory.summarized_up_to <= len(memory.messages):
        raise ValueError("Invalid boundary")
    # Keep IDs and timestamps through window shifts. Replace at most 24 rows atomically.
    original = {str(r.id):r.created_at for r in run(conn,
        "DELETE FROM messages WHERE conversation_id=:cid RETURNING id,created_at", cid=cid)}
    for position, msg in enumerate(memory.messages):
        if not isinstance(msg.content, str):
            raise ValueError("Invalid message")
        mid = msg.id if msg.id in original else str(uuid4())
        run(conn, """INSERT INTO messages(id,conversation_id,position,role,content,created_at)
                     VALUES (:mid,:cid,:pos,:role,:body,:created)""",
            mid=mid, cid=cid, pos=position, role=msg.type, body=clean(msg.content),
            created=original.get(mid, now))


LATEST = """SELECT r.snapshot,r.revision,r.created_at FROM conversations c JOIN trips t ON t.conversation_id=c.id
            JOIN LATERAL (SELECT snapshot,revision,created_at FROM trip_revisions WHERE trip_id=t.id
                          ORDER BY revision DESC LIMIT 1) r ON TRUE WHERE c.owner=:owner """


def save_trip(conn, owner, cid, response, request, now, facts):
    if "trip_id" in response:
        snapshot = dict(response, original_request=facts, validated_request=facts)
        number = 1
        run(conn, "INSERT INTO trips(id,conversation_id,created_at) VALUES (:tid,:cid,:now)",
            tid=snapshot["trip_id"], cid=cid, now=now)
    else:
        if not response.pop("_save_revision", False):
            return
        data = response.get("structured_data")
        if not data or response.get("status") not in {"complete", "partial"} or not data.get("itinerary"):
            return
        previous = run(conn, LATEST + "AND c.id=:cid", owner=owner, cid=cid).first()
        if not previous:
            return
        snapshot, number = previous.snapshot, previous.revision + 1
        if facts:
            snapshot["validated_request"] = facts
            for key in ("destination","origin","days","travelers","currency","budget"):
                snapshot[key] = facts[key]
        response["revision_saved"] = True
        snapshot.update(status=response["status"], itinerary_markdown=response["response"], latency={},
                        structured_data={**data, "trip_id":snapshot["trip_id"]})
    data = snapshot["structured_data"]
    if (snapshot["conversation_id"] != cid or data["trip_id"] != snapshot["trip_id"]
            or data["status"] != snapshot["status"] or not isinstance(data.get("budget"), dict)
            or not all(isinstance(data.get(k), list) for k in ("flights","hotels","itinerary","weather","attractions"))):
        raise ValueError("Invalid snapshot")
    encoded = json.dumps(snapshot, allow_nan=False)
    if len(encoded.encode()) > 1_000_000:
        raise ValueError("Snapshot too large")
    run(conn, """INSERT INTO trip_revisions(trip_id,revision,request_id,created_at,snapshot)
                 VALUES (:tid,:number,:request,:now,CAST(:body AS jsonb))""",
        tid=snapshot["trip_id"], number=number, request=request, now=now, body=encoded)
    run(conn, "DELETE FROM trip_revisions WHERE trip_id=:tid AND revision<=:cut",
        tid=snapshot["trip_id"], cut=number-5)


def commit(engine, owner, cid, request, memory, response, now, clean):
    with transaction(engine) as conn:
        if not owned(conn, owner, now):
            return False
        updated = run(conn, """UPDATE conversations SET updated_at=:now,summary=:summary,boundary=:boundary,
                            last_request=:request WHERE id=:cid AND owner=:owner AND last_request IS DISTINCT FROM :request""",
                      now=utc(now), summary=clean(memory.summary), boundary=memory.summarized_up_to,
                      request=request, cid=cid, owner=owner)
        if not updated.rowcount:
            return False
        save_memory(conn, cid, memory, utc(now), clean)
        save_trip(conn, owner, cid, response, request, utc(now), clean(memory.requirements))
        return True
