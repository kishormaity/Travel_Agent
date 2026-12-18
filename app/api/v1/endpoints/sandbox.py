"""Dedicated human action boundary. No generic tool or chat dispatch."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.api.security import visitor
from app.services.sandbox_ledger import handle, history

router = APIRouter()


class SandboxCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component: Literal["hotel","flight"] = "hotel"
    operation: Literal["status", "offer", "approve", "reject", "simulate", "reconcile"]
    offer_id: UUID | None = None
    approval_id: UUID | None = None


@router.post("/trips/{trip_id}/sandbox")
def sandbox(trip_id: str, payload: SandboxCommand, request: Request, session=Depends(visitor)):
    return handle(request.app.state.service.engine, session.owner, trip_id, **payload.model_dump())

@router.get("/trips/{trip_id}/sandbox/history")
def reservations(trip_id: str, request: Request, before: int | None = None, session=Depends(visitor)):
    return history(request.app.state.service.engine, session.owner, trip_id, before=before)


@router.get("/trips/{trip_id}/sandbox/history/{offer_id}")
def reservation_detail(trip_id: str, offer_id: UUID, request: Request, session=Depends(visitor)):
    return history(request.app.state.service.engine, session.owner, trip_id, offer_id=offer_id)
