"""Synthetic HTTP actions and PostgreSQL crash boundaries. No real provider."""
import os
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app import main
from app.database import store
from app.services import sandbox_ledger as ledger
from app.services.orchestration import Rejected
from test_persistence import auth, count, follow, plan, restart, SESSION, TRIPS


@pytest.fixture(autouse=True)
def setup(monkeypatch, offline_attempts, isolated_database):
    monkeypatch.setenv("WAYFARER_SESSION_SECRET", secrets.token_hex(32))
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: None)
    yield
    assert offline_attempts == []


def call(c, headers, trip, op, data=None, code=200):
    body = {"operation":op}
    if data:
        body["offer_id"] = data["offer_id"]
        if op=="simulate":
            body["approval_id"] = data.get("approval_id")
    response = c.post(TRIPS+"/"+trip["trip_id"]+"/sandbox",json=body,headers=headers)
    assert response.status_code == code, (op,response.status_code,response.text[:120])
    if code==200:
        assert response.json()["sandbox"] is True
    return response.json()


@pytest.fixture
def demo(monkeypatch):
    with restart(monkeypatch) as (client, service, _):
        a = auth(client)
        trip = plan(client,a)
        offer = call(client,a,trip,"offer")
        yield client,service,a,trip,offer


def approve(demo):
    c,_,a,t,o = demo
    result = call(c,a,t,"approve",o)
    assert result["state"]=="APPROVED" and result["approval_id"]
    return result


def test_explicit_decision(demo):
    c,s,a,t,o = demo
    assert o["state"]=="AWAITING_APPROVAL"
    assert o["terms"]["price"]["total"]==115000
    assert c.post(TRIPS+"/"+t["trip_id"]+"/sandbox",headers=a,
                  json={"operation":"approve","message":"yes"}).status_code==422
    approve(demo)
    assert count(s,"sandbox_approvals")==1


def test_missing(demo):
    c,s,a,t,o = demo
    call(c,a,t,"simulate",o,409)
    assert not count(s,"sandbox_attempts")


def test_expiry(demo):
    c,s,a,t,_ = demo
    grant = approve(demo)
    with s.engine.begin() as conn:
        conn.execute(text("UPDATE sandbox_approvals SET created_at=now()-interval '6 minutes', "
                          "expires_at=now()-interval '1 minute'"))
    call(c,a,t,"simulate",grant,409)
    assert call(c,a,t,"status")["state"]=="EXPIRED"


def test_refusal(demo):
    c,s,a,t,o = demo
    assert call(c,a,t,"reject",o)["state"]=="REJECTED"
    call(c,a,t,"approve",o,409)
    assert not count(s,"sandbox_approvals")


@pytest.mark.parametrize("case",["revoked","expired","foreign","foreign_status","conversation","revision"])
def test_scope(demo,case):
    c,s,a,t,o = demo
    grant = approve(demo)
    if case=="revoked":
        assert c.delete(SESSION,headers=a).status_code==200
        call(c,a,t,"simulate",grant,401)
    elif case=="expired":
        s.clock=lambda: 9999999999
        call(c,a,t,"simulate",grant,401)
    elif case.startswith("foreign"):
        call(c,auth(c),t,"status" if case=="foreign_status" else "simulate",grant,404)
    elif case=="conversation":
        other = plan(c,a,"Goa")
        call(c,a,other,"offer")
        call(c,a,other,"simulate",grant,409)
    else:
        assert follow(c,a,t).json()["revision_saved"]
        call(c,a,t,"simulate",grant,409)
        assert call(c,a,t,"offer",o)["revision"]==2
    assert not count(s,"sandbox_attempts")


@pytest.mark.parametrize("change",["provider_offer","price","currency","cancellation"])
def test_material_changes(demo,monkeypatch,change):
    c,s,a,t,o = demo
    grant = approve(demo)
    if change=="provider_offer":
        assert call(c,a,t,"offer",o)["native_id"]!=o["native_id"]
    else:
        fixture = ledger._fixture
        def changed(n):
            terms = fixture(n)
            if change=="cancellation":
                return terms.model_copy(update={"cancellation":"Flexible"})
            fields = {"currency":"USD"} if change=="currency" else {"base":110000,"total":125000}
            return terms.model_copy(update={"price":terms.price.model_copy(update=fields)})
        monkeypatch.setattr(ledger,"_fixture",changed)
    call(c,a,t,"simulate",grant,409)
    assert not count(s,"sandbox_attempts")


@pytest.mark.parametrize("action",["approve","simulate"])
def test_race(demo,action):
    c,s,a,t,o = demo
    data = o if action=="approve" else approve(demo)
    payload = dict(operation=action,offer_id=data["offer_id"],approval_id=data.get("approval_id"))
    def send(_):
        return c.post(TRIPS+"/"+t["trip_id"]+"/sandbox",headers=a,json=payload).status_code
    with ThreadPoolExecutor(6) as pool:
        assert sorted(pool.map(send,range(6)))==[200]+[409]*5
    assert count(s,"sandbox_decisions")==count(s,"sandbox_approvals")==1
    assert count(s,"sandbox_attempts")==count(s,"sandbox_receipts")==int(action=="simulate")


def test_single_use(demo):
    c,s,a,t,_ = demo
    grant = approve(demo)
    result = call(c,a,t,"simulate",grant)
    assert result["reference"].startswith("SIM-")
    call(c,a,t,"simulate",grant,409)
    call(c,a,t,"offer",grant,409)
    assert count(s,"sandbox_attempts")==1


def test_backend_restart(monkeypatch):
    with restart(monkeypatch) as (c,s,_):
        a=auth(c)
        t=plan(c,a)
        grant=call(c,a,t,"approve",call(c,a,t,"offer"))
    with restart(monkeypatch) as (c,s,_):
        assert call(c,a,t,"status")["approval_id"]==grant["approval_id"]
        assert call(c,a,t,"simulate",grant)["state"]=="CONFIRMED"


def test_postgres_restart(demo):
    root = os.getenv("WF_DISPOSABLE_PG")
    if not root:
        pytest.skip("Requires approved dedicated disposable PostgreSQL")
    path=Path(root).resolve()
    allowed={"wayfarer_H_pg17_31bd8f2":55483,"wayfarer_H_pg18_ed17d0f":55484}
    c,s,a,t,_=demo
    assert path.parent==Path(os.environ["TEMP"]).resolve() and allowed[path.name]==s.engine.url.port
    grant=approve(demo)
    with s.engine.connect() as conn:
        assert Path(conn.scalar(text("SHOW data_directory"))).resolve()==path/"data"
        before=conn.scalar(text("select pg_postmaster_start_time()"))
    s.engine.dispose()
    subprocess.run([str(path/"pgsql/bin/pg_ctl.exe"),"-D",str(path/"data"),"-l",str(path/"server.log"),
                    "-m","fast","-w","restart"],check=True,timeout=60)
    with s.engine.connect() as conn:
        assert conn.scalar(text("select pg_postmaster_start_time()"))>before
    assert call(c,a,t,"simulate",grant)["state"]=="CONFIRMED"


@pytest.mark.parametrize("stage",["before_claim","before_dispatch","during","after_success","before_response"])
def test_crash_boundaries(demo,monkeypatch,stage):
    c,s,a,t,o=demo
    grant=approve(demo)
    def stop(*args):
        raise TimeoutError()
    with monkeypatch.context() as m:
        if stage=="before_claim":
            m.setattr(ledger,"_claim",stop)
        elif stage=="before_dispatch":
            m.setattr(ledger,"_simulate",stop)
            m.setattr(ledger,"_finish",stop)
        elif stage=="during":
            m.setattr(ledger,"_simulate",stop)
        elif stage=="after_success":
            m.setattr(ledger,"_finish",stop)
        else:
            original=ledger._finish
            def lost(*args):
                original(*args)
                stop()
            m.setattr(ledger,"_finish",lost)
        call(c,a,t,"simulate",grant,200 if stage=="during" else 504)
    status=call(c,a,t,"status")
    if stage=="before_claim":
        assert status["state"]=="APPROVED" and count(s,"sandbox_attempts")==0
        return
    call(c,a,t,"simulate",grant,409)
    assert count(s,"sandbox_attempts")==1
    if stage!="before_response":
        assert status["state"]=="STATUS_UNKNOWN"
    if stage=="before_response":
        assert status["state"]=="CONFIRMED"
    else:
        expected="CONFIRMED" if stage=="after_success" else "STATUS_UNKNOWN"
        assert call(c,a,t,"reconcile",grant)["state"]==expected


def test_rollback(demo,monkeypatch):
    c,s,a,t,_=demo
    grant=approve(demo)
    with monkeypatch.context() as m:
        m.setattr(ledger,"_event",lambda *args: 1/0)
        call(c,a,t,"simulate",grant,500)
    assert not count(s,"sandbox_attempts")
    assert call(c,a,t,"simulate",grant)["state"]=="CONFIRMED"


def test_invalid_transition(demo):
    c,s,a,t,o=demo
    call(c,a,t,"reconcile",o,409)
    call(c,a,t,"simulate",approve(demo))
    call(c,a,t,"reconcile",o,409)
    with s.engine.connect() as conn:
        assert conn.scalars(text("SELECT state FROM sandbox_events ORDER BY seq")).all()==[
            "AWAITING_APPROVAL","APPROVED","PREPARING","CONFIRMED"]


def test_retention(demo):
    c,s,a,t,o=demo
    call(c,a,t,"simulate",approve(demo))
    assert c.delete(TRIPS+"/"+t["trip_id"],headers=a).status_code==200
    with s.engine.begin() as conn:
        store.cleanup(conn,s.clock()+90000,[])
    assert count(s,"sessions")==0
    assert count(s,"sandbox_receipts")==count(s,"sandbox_offers")==1
    with pytest.raises(RuntimeError):
        command.downgrade(Config("alembic.ini"),"f001")
    assert count(s,"sandbox_receipts")==1


def test_empty_downgrade_upgrade():
    from app.database.engine import engine_for
    cfg=Config("alembic.ini")
    engine=engine_for()
    try:
        for target,expected in [("f001","f001"),("head","l001")]:
            (command.downgrade if target=="f001" else command.upgrade)(cfg,target)
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT version_num FROM alembic_version"))==expected
                assert conn.scalar(text("SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema=current_schema() AND table_name LIKE 'sandbox_%'"))==(0 if target=="f001" else 6)
    finally:
        engine.dispose()


def test_immutable_and_offline(demo,offline_attempts):
    from sqlalchemy.exc import SQLAlchemyError
    c,s,a,t,_=demo
    call(c,a,t,"simulate",approve(demo))
    for table in ("offers","decisions","events","receipts"):
        with pytest.raises(SQLAlchemyError), s.engine.begin() as conn:
            conn.execute(text("DELETE FROM sandbox_"+table))
    assert offline_attempts==[]
