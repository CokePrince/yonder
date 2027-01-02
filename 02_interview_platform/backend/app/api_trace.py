"""Session-scoped raw API records, stored alongside L0 rather than application logs."""
import asyncio
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
import json
import re
import time
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from sqlalchemy import Integer, JSON, String, delete, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


scope = ContextVar("interview_api_scope", default=None)


def now():
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


class ApiTrace(Base):
    __tablename__ = "api_traces"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String)
    trigger_event_id: Mapped[str | None] = mapped_column(String, nullable=True)
    through_event_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True)
    started_at: Mapped[str] = mapped_column(String)
    completed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request: Mapped[dict] = mapped_column(JSON)
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    provider: Mapped[str] = mapped_column(String)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    endpoint: Mapped[str] = mapped_column(String)


async def initialize(api):
    async with api.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    # The host runs one worker. A started call from a previous process cannot
    # still complete here; retain its request without inventing a provider result.
    async with api.Session() as db:
        await db.execute(update(ApiTrace).where(ApiTrace.status == "started").values(
            status="interrupted", completed_at=now(), duration_ms=None,
            error={"type": "ProcessInterrupted", "code": "process_restarted",
                   "completion_time_source": "recovery_observed"}))
        await db.commit()


async def forget(db, sid):
    await db.execute(delete(ApiTrace).where(ApiTrace.session_id == sid))


class Recorder:
    def __init__(self, api):
        self.api = api
        self.loop = asyncio.get_running_loop()

    async def save(self, values):
        # A request can complete after session deletion. Never resurrect its data.
        async with self.api.locks.setdefault(values["session_id"], asyncio.Lock()), self.api.Session() as db:
            if await db.get(self.api.Interview, values["session_id"]) is None:
                return
            if values["kind"] in ("global_planner", "evidence_curator") and not values.get("task_id"):
                from interview_intelligence.scheduler.store import PlannerTask
                task = await db.scalar(select(PlannerTask).where(
                    PlannerTask.session_id == values["session_id"],
                    PlannerTask.task_type == values["kind"], PlannerTask.status == "running"
                ).order_by(PlannerTask.updated_at.desc()).limit(1))
                if task is not None:
                    values["task_id"] = task.id
            row = await db.get(ApiTrace, values["id"])
            if row is None:
                db.add(ApiTrace(**values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            await db.commit()

    def save_sync(self, values):
        asyncio.run_coroutine_threadsafe(self.save(values), self.loop).result(timeout=15)


def _message_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                return block["text"]
    return ""


def _redact_wire_for_trace(wire):
    """Avoid storing megabytes of inline base64 image bytes in SQLite api_traces."""
    messages = wire.get("messages")
    if not isinstance(messages, list):
        return wire
    for msg in messages:
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "image_url":
                continue
            img = block.get("image_url")
            if isinstance(img, dict) and isinstance(img.get("url"), str) and img["url"].startswith("data:image/"):
                header, sep, b64 = img["url"].partition(";base64,")
                if sep:
                    img["url"] = f"{header};base64,<omitted {len(b64)} base64 chars>"
    return wire


class RecordedTransport:
    """Wrap the exact native transport body including its sampling defaults."""
    def __init__(self, transport, recorder, kind):
        self.wrapped, self.recorder, self.kind = transport, recorder, kind

    def __getattr__(self, name):
        return getattr(self.wrapped, name)

    def __call__(self, body):
        context = scope.get() or {}
        snapshot = {}
        try:
            snapshot = json.loads(_message_text(body["messages"][1]["content"])).get("snapshot", {})
        except (KeyError, IndexError, ValueError, TypeError):
            pass
        sid = context.get("session_id") or snapshot.get("session_id")
        if not sid:
            raise RuntimeError("Model API recording needs a session scope")
        wire = deepcopy(body)
        config = getattr(self.wrapped, "config", None)
        if hasattr(self.wrapped, "wire_body"):
            wire = self.wrapped.wire_body(body)
        elif config:
            wire.update(temperature=self.wrapped.temperature, max_tokens=self.wrapped.max_tokens,
                        thinking={"type": "disabled"})
        wire = _redact_wire_for_trace(wire)
        parsed = urlsplit(config.base_url if config else "mock://synthetic")
        endpoint = urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/") + "/chat/completions", "", ""))
        values = dict(id=str(uuid4()), session_id=sid, kind=self.kind,
            trigger_event_id=context.get("trigger_event_id"),
            through_event_seq=context.get("through_event_seq") or snapshot.get("based_on_event_seq"),
            task_id=None, started_at=now(), completed_at=None, status="started", duration_ms=None,
            request=wire, response=None, error=None,
            provider="openai_compatible" if config else "mock", model=body.get("model"), endpoint=endpoint)
        self.recorder.save_sync(values)
        started = time.monotonic()
        try:
            result = self.wrapped(body)
            values.update(response=deepcopy(result), status="succeeded")
            return result
        except Exception as exc:
            # Exception messages from SDKs may contain private request text or credentials.
            error = {"type": type(exc).__name__}
            known = {"Model transport unavailable or timed out": "transport_unavailable_or_timeout",
                     "Invalid model response JSON": "invalid_response_json",
                     "Invalid model response envelope": "invalid_response_envelope"}
            if type(exc) is ValueError:
                message = str(exc)
                if message in known:
                    error["code"] = known[message]
                elif re.fullmatch(r"Model HTTP [0-9]{3}", message):
                    error.update(code="http_error", status_code=int(message[-3:]))
            values.update(status="failed", error=error)
            raise
        finally:
            values.update(completed_at=now(), duration_ms=round((time.monotonic() - started) * 1000))
            self.recorder.save_sync(values)


class RecordedMockAdapter:
    external = False

    def __init__(self, adapter, recorder):
        self.wrapped, self.recorder = adapter, recorder

    def complete(self, messages, tools):
        from local_policy.policy import ModelTurn
        def call(body):
            turn = self.wrapped.complete(body["messages"], body["tools"])
            return {"model": "mock-local-policy", "choices": [{"message": turn.message}]}
        raw = RecordedTransport(call, self.recorder, "local_policy")({
            "model": "mock-local-policy", "messages": messages, "tools": tools})
        return ModelTurn(raw["choices"][0]["message"])


class PlatformRequestRecorder:
    """Record incoming mutation bodies and HTTP outcomes; tokens/headers are excluded."""
    def __init__(self, app, api):
        self.app, self.api = app, api

    async def __call__(self, request_scope, receive, send):
        path, method = request_scope.get("path", ""), request_scope.get("method", "")
        if (request_scope["type"] != "http" or not path.startswith("/api/sessions")
                or method not in ("POST", "PATCH", "PUT")):
            return await self.app(request_scope, receive, send)
        body, response = bytearray(), bytearray()
        started_at, started, status = now(), time.monotonic(), None
        async def received():
            message = await receive()
            if message["type"] == "http.request":
                body.extend(message.get("body", b""))
            return message
        async def sent(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body" and path == "/api/sessions":
                response.extend(message.get("body", b""))
            await send(message)
        await self.app(request_scope, received, sent)
        # Upload bytes are represented by their L0/media locator; don't duplicate them.
        if not body or b"multipart/form-data" in dict(request_scope.get("headers", [])).get(b"content-type", b""):
            return
        try:
            payload = json.loads(body)
            sid = json.loads(response)["session_id"] if path == "/api/sessions" else path.split("/")[3]
        except (ValueError, KeyError, IndexError):
            return
        await Recorder(self.api).save(dict(id=str(uuid4()), session_id=sid, kind="platform_api",
            trigger_event_id=None, through_event_seq=None, task_id=None, started_at=started_at,
            completed_at=now(), status="succeeded" if status and status < 400 else "failed",
            duration_ms=round((time.monotonic() - started) * 1000), request={"method": method, "body": payload},
            response={"status_code": status}, error=None, provider="platform", model=None, endpoint=path))
