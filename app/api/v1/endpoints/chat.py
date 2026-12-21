from app.core import operations as ops
import asyncio
import time
import json
from threading import BoundedSemaphore, Event
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.security import failure, visitor
from app.services.orchestration import Rejected
from app.services.trip_extractor import extract_structured_trip_data

router = APIRouter(tags=["Chat"])


class ChatApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    save_revision: bool = Field(default=False, strict=True)
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
    )


class ChatApiResponse(BaseModel):
    conversation_id: str
    response: str
    revision_saved: bool = False
    status: str = "estimated"
    structured_data: dict | None = None


def start_chat(payload, request, session, progress=None):
    def finish(result, cid):
        text = result.get("final_response")
        if not text:
            raise Rejected(502)
        from app.api.v1.endpoints.trips import CreateTripRequest
        facts = result.get("_validated")
        form = CreateTripRequest(**facts) if facts else None
        data = extract_structured_trip_data(
            user_goal=payload.message, final_response=text, execution_plan=result.get("execution_plan"),
            trip_id="trip-" + uuid4().hex, form=form,
            qualified_destinations=getattr(result.get("planner_context"),"qualified_destinations",()),
        )
        return {"_save_revision": payload.save_revision and bool(form) and result.get("_source") != "conflict", "conversation_id": cid, "response": text, "structured_data": data, "status": data.get("status", "estimated")}

    return request.app.state.service.submit(
        session, payload.conversation_id, payload.message, request.state.request_id, finish, progress
    )


@router.post("/chat", response_model=ChatApiResponse)
async def chat_endpoint(payload: ChatApiRequest, request: Request, session=Depends(visitor)):
    _, job = await asyncio.to_thread(start_chat, payload, request, session)
    return await ops.await_job(job)


class ProgressBridge:
    """Bound both queued messages and callbacks waiting on the event loop."""
    def __init__(self, capacity=32):
        self.loop = asyncio.get_running_loop()
        self.slots = BoundedSemaphore(capacity)
        self.queue = asyncio.Queue(maxsize=capacity + 1)
        self.closed = Event()

    def _deliver(self, item):
        if not self.closed.is_set():
            self.queue.put_nowait(item)

    def send(self, item):
        if not self.closed.is_set():
            try:
                self.loop.call_soon_threadsafe(self._deliver, item)
            except RuntimeError:
                self.closed.set()

    def progress(self, event):
        if self.closed.is_set() or not self.slots.acquire(blocking=False):
            return
        self.send({"type": "progress", "task_id": event.task_id, "status": event.status.value,
                   "worker_id": event.worker_id, "execution_time": event.execution_time,
                   "retry_count": event.retry_count, "description": f"Task {event.task_id}"})

    def complete(self, job):
        try:
            result = job.result()
            terminal = {"type": "final_response", "content": result["response"],
                        "status": result.get("status", "estimated"), "structured_data": result["structured_data"],
                        "revision_saved": result.get("revision_saved", False)}
        except Exception as exc:
            details = failure(exc.status, None, exc.reason) if isinstance(exc, Rejected) else failure(500, None)
            terminal = {"type": "error", **details}
        self.send(terminal)

    async def events(self, cid, request_id):
        def encode(event):
            data = {**event, "conversation_id": cid, "request_id": request_id}
            return "data: " + json.dumps(data, default=str) + "\n\n"

        try:
            yield encode({"type": "start"})
            while True:
                end = getattr(self,"expires",None)
                try:
                    left = None if end is None else max(0,end-time.monotonic())
                    event = await asyncio.wait_for(self.queue.get(),left)
                except TimeoutError:
                    ops.record("stream_timeout")
                    event = {"type":"error",**failure(504,request_id)}
                if event["type"] != "progress":
                    yield encode(event)
                    yield "data: [DONE]\n\n"
                    return
                self.slots.release()
                yield encode(event)
        except (asyncio.CancelledError, GeneratorExit):
            ops.record("sse_disconnect")
            raise
        finally:
            self.closed.set()


@router.post("/chat/stream")
async def chat_stream_endpoint(payload: ChatApiRequest, request: Request, session=Depends(visitor)):
    bridge = ProgressBridge()
    cid, job = await asyncio.to_thread(start_chat, payload, request, session, bridge.progress)
    bridge.expires = job.expires
    job.add_done_callback(bridge.complete)
    return StreamingResponse(bridge.events(cid, request.state.request_id),
                             media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
