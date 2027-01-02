"""Evidence-led interview API, including consented session recording storage."""
from dotenv import load_dotenv
load_dotenv()

from .media import MediaProbeError, MediaProbeUnavailable, asset_duration, probe_media
import asyncio
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from contextvars import ContextVar
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Boolean, Integer, JSON, String, Text, UniqueConstraint, select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from jsonschema import Draft202012Validator

DATA = Path(os.getenv("DATA_DIR", "./data")).resolve()
DATA.mkdir(parents=True, exist_ok=True)
IMAGES = DATA / "images"
IMAGES.mkdir(exist_ok=True)
MEDIA = DATA / "media"
MEDIA.mkdir(exist_ok=True)
url = os.getenv("DATABASE_URL")
if not url and os.getenv("PGHOST"):
    # Keep credentials as URL components: arbitrary password punctuation is safe.
    url = URL.create("postgresql+asyncpg", username=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"], host=os.environ["PGHOST"],
        port=int(os.getenv("PGPORT", "5432")), database=os.environ["PGDATABASE"]).render_as_string(hide_password=False)
url = url or f"sqlite+aiosqlite:///{(DATA / 'interview.db').as_posix()}"
if url.startswith("postgresql://"):
    url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
engine = create_async_engine(url)
if url.startswith("sqlite"):
    from sqlalchemy import event as sqlalchemy_event
    @sqlalchemy_event.listens_for(engine.sync_engine, "connect")
    def sqlite_storage_settings(connection, _):
        cursor = connection.cursor()
        cursor.execute("PRAGMA secure_delete=ON")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
Session = async_sessionmaker(engine, expire_on_commit=False)
locks: dict[str, asyncio.Lock] = {}


def utc():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Interview(Base):
    __tablename__ = "interviews"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String, nullable=False)
    create_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    created_at: Mapped[str] = mapped_column(String)
    study: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("session_id", "sequence_no"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    sequence_no: Mapped[int] = mapped_column(Integer)
    body: Mapped[dict] = mapped_column(JSON)


class Dedup(Base):
    __tablename__ = "dedup"
    __table_args__ = (UniqueConstraint("session_id", "key"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    key: Mapped[str] = mapped_column(String)
    fingerprint: Mapped[str] = mapped_column(String)
    result: Mapped[dict] = mapped_column(JSON)


class Knowledge(Base):
    __tablename__ = "knowledge"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    body: Mapped[dict] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Settings(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class DeletionAudit(Base):
    __tablename__ = "deletion_audit"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    deleted_at: Mapped[str] = mapped_column(String)
    event_count: Mapped[int] = mapped_column(Integer)
    image_count: Mapped[int] = mapped_column(Integer)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Add the optional frozen configuration to databases created by early MVP builds.
        def migrate(sync_conn):
            from sqlalchemy import inspect, text
            tables = set(inspect(sync_conn).get_table_names())
            if "interviews" in tables and "study" not in {c["name"] for c in inspect(sync_conn).get_columns("interviews")}:
                sync_conn.execute(text("ALTER TABLE interviews ADD COLUMN study JSON"))
            if "admins" in tables:
                admin_cols = {c["name"] for c in inspect(sync_conn).get_columns("admins")}
                if "show_in_consent" not in admin_cols:
                    sync_conn.execute(text("ALTER TABLE admins ADD COLUMN show_in_consent BOOLEAN DEFAULT 1"))
                if "show_org_in_consent" not in admin_cols:
                    sync_conn.execute(text("ALTER TABLE admins ADD COLUMN show_org_in_consent BOOLEAN DEFAULT 1"))
                if "show_title_in_consent" not in admin_cols:
                    sync_conn.execute(text("ALTER TABLE admins ADD COLUMN show_title_in_consent BOOLEAN DEFAULT 1"))
                if "theme_primary" not in admin_cols:
                    sync_conn.execute(text("ALTER TABLE admins ADD COLUMN theme_primary VARCHAR(20) DEFAULT '#1e594a'"))
                if "saved_byok" not in admin_cols:
                    sync_conn.execute(text("ALTER TABLE admins ADD COLUMN saved_byok JSON"))
                if "consent_branding" not in admin_cols:
                    sync_conn.execute(text("ALTER TABLE admins ADD COLUMN consent_branding JSON"))
            if "knowledge_bases" in tables:
                kb_cols = {c["name"] for c in inspect(sync_conn).get_columns("knowledge_bases")}
                if "source_kb_id" not in kb_cols:
                    sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN source_kb_id VARCHAR"))
                if "domain" not in kb_cols:
                    sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN domain VARCHAR DEFAULT ''"))
                if "interview_guide" not in kb_cols:
                    sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN interview_guide TEXT DEFAULT ''"))
                if "suggested_topic_title" not in kb_cols:
                    sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN suggested_topic_title VARCHAR DEFAULT ''"))
            if "interview_topics" in tables:
                topic_cols = {c["name"] for c in inspect(sync_conn).get_columns("interview_topics")}
                if "admin_id" not in topic_cols:
                    sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN admin_id VARCHAR"))
                if "source_topic_id" not in topic_cols:
                    sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN source_topic_id VARCHAR"))
                sync_conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_interview_topics_admin_title "
                    "ON interview_topics (admin_id, title)"
                ))
                sync_conn.execute(text("DROP INDEX IF EXISTS ix_interview_topics_title"))
        await conn.run_sync(migrate)
    from .api_trace import initialize
    await initialize(sys.modules[__name__])
    from .llm import MockProvider, DeepSeekProvider
    from .semantic_bridge import SemanticProvider
    app.state.provider = DeepSeekProvider() if os.getenv("LLM_PROVIDER", "mock") == "deepseek" else MockProvider()
    app.state.semantic_provider = SemanticProvider()
    from .knowledge_provider import load_provider, KnowledgeCatalog
    app.state.knowledge_provider = load_provider()
    app.state.knowledge_catalog = KnowledgeCatalog(app.state.knowledge_provider)
    app.state.interview_policy = os.getenv("INTERVIEW_POLICY", "legacy")
    if app.state.interview_policy not in ("legacy", "local_policy"):
        raise RuntimeError("INTERVIEW_POLICY must be legacy or local_policy")
    if app.state.interview_policy == "local_policy":
        from .local_loop import configure
        await configure(app, sys.modules[__name__])
    from .admin import init_admin_system
    await init_admin_system()
    from .account_resources import backfill_account_resources
    await backfill_account_resources()
    monitor_task = asyncio.create_task(inactivity_monitor_loop(app))
    from .topic_report_store import cleanup_loop
    report_cleanup_task = asyncio.create_task(cleanup_loop(Session))
    app.state.inactivity_monitor_task = monitor_task
    yield
    report_cleanup_task.cancel()
    await asyncio.gather(report_cleanup_task, return_exceptions=True)
    if monitor_task is not None:
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass
    scheduler = getattr(app.state, "planner_scheduler", None)
    if scheduler is not None:
        await scheduler.close()
    from .voice import close_local_voice_workers
    close_local_voice_workers()
    await engine.dispose()


app = FastAPI(title="Evidence-led Interview API", lifespan=lifespan)
from .api_trace import PlatformRequestRecorder
app.add_middleware(PlatformRequestRecorder, api=sys.modules[__name__])
from .admin import admin_router, public_router, Participant, InterviewTopic, KnowledgeBase, get_effective_api_config, Admin, ParticipantTransferRequest, AdminNotification
from .auth_flows import auth_router, VerificationChallenge, AuthActionToken
app.include_router(admin_router)
app.include_router(public_router)
app.include_router(auth_router)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Request(Strict):
    idempotency_key: str = Field(min_length=1, max_length=200)


class CreateSession(Request):
    participant_id: str | None = Field(default=None, min_length=1, max_length=200)
    topic: str | None = Field(default=None, min_length=1, max_length=200)


class Consent(Request):
    accepted: bool
    audio_processing: bool = False
    audio_storage: bool = False
    image_upload: bool = False
    third_party_model: bool = False

    @model_validator(mode="after")
    def check(self):
        if (self.audio_processing or self.audio_storage or self.image_upload or self.third_party_model) and not self.accepted:
            raise ValueError("Optional processing requires consent")
        if self.audio_storage and not self.audio_processing:
            raise ValueError("Audio storage requires audio processing")
        return self


class Message(Request):
    text: str = Field(min_length=1, max_length=10000)
    correction_of: str | None = None
    modality: Literal["text", "voice"] = "text"


class Interruption(Request):
    action_id: str
    playback_known: bool
    played_characters: int | None = Field(default=None, ge=0)
    unplayed_characters: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def boundary(self):
        if self.playback_known and (self.played_characters is None or self.unplayed_characters is None):
            raise ValueError("Known playback requires both counts")
        if not self.playback_known and (self.played_characters is not None or self.unplayed_characters is not None):
            raise ValueError("Unknown playback cannot contain counts")
        return self


class Control(Request):
    action: Literal["pause", "resume", "end", "skip", "request_aids"]


class CardSelection(Request):
    card_id: str
    choice: str = Field(min_length=1, max_length=1000)


class ComponentAction(Request):
    component_version: Literal["0.1"]
    status: Literal["rendered", "submitted", "skipped"]
    review_status: Literal["confirmed", "rejected", "uncertain"] | None = None
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    data: dict | None = None
    supersedes_event_id: str | None = None

    @model_validator(mode="after")
    def review_shape(self):
        if self.status != "submitted" and (self.review_status is not None or self.text is not None or self.data is not None or self.supersedes_event_id is not None):
            raise ValueError("Render and skip actions cannot contain submission data")
        return self


class Review(Request):
    status: Literal["confirmed", "rejected", "uncertain"]
    text: str | None = Field(default=None, min_length=1, max_length=10000)


class Reference(Request):
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(ge=0, le=1, allow_inf_nan=False)
    height: float = Field(ge=0, le=1, allow_inf_nan=False)
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def bounds(self):
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise ValueError("Box must fit original image")
        return self


class Handoff(Request):
    active: bool
    message: str | None = Field(default=None, max_length=3000)


class ResearchClaim(Request):
    text: str = Field(min_length=1, max_length=10000)
    evidence_level: Literal["L2_hypothesis", "L3_insight"]
    evidence_event_ids: list[str] = []
    unsupported_assumptions: list[str] = []


class SemanticReview(Strict):
    participant_event_id: str = Field(min_length=1, max_length=200)
    followups_used: int = Field(default=0, ge=0, le=20, strict=True)
    followups_limit: int = Field(default=2, ge=0, le=20, strict=True)


class StudyConfig(Strict):
    study_id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    purpose: str = Field(min_length=1, max_length=5000)
    consent_text: str = Field(min_length=1, max_length=10000)
    retention_text: str = Field(min_length=1, max_length=3000)
    session_kind: Literal["pilot_deployment", "internal_test"]
    kb_version: str = Field(min_length=1, max_length=100)
    voice_available: bool = False
    opening_question: str | None = Field(default=None, min_length=1, max_length=1000)


class NextAction(Strict):
    action_type: Literal["ask", "skip", "finish", "handoff"]
    reason: str
    question: str
    knowledge_ids: list[str] = []
    modality: Literal["text"] = "text"
    evidence_gap: str
    trigger_type: Literal["T1_PLATEAU", "T2_CANONICAL_INPUT"] | None = None
    ui_variant: Literal["user_topic_revisit", "semantic_review"] | None = None


class KnowledgeInput(Strict):
    source_id: str = Field(min_length=1, max_length=200)
    source_uri: str = Field(min_length=1, max_length=1000)
    page_or_section: str = Field(min_length=1, max_length=500)
    source_type: Literal["device_verified", "field_context", "market_hypotheses", "interview_method", "session_evidence", "cross_session_insights"]
    version: str = Field(min_length=1, max_length=100)
    confidence: str
    verification_status: str
    content: str = Field(min_length=1, max_length=20000)


class Search(Strict):
    query: str = Field(max_length=1000)
    stage: Literal["unprompted_recall", "event_probing", "optional_aids", "semantic_review", "open_additions"] = "unprompted_recall"


class EventModel(Strict):
    schema_version: Literal["0.1", "0.2", "0.3", "0.4", "0.5"]
    event_id: str
    study_id: str
    session_id: str
    session_kind: Literal["pilot_deployment", "controlled_study", "internal_test"]
    sequence_no: int
    occurred_at: datetime
    received_at: datetime | None = None
    actor: Literal["participant", "assistant", "researcher", "system"]
    modality: Literal["text", "voice", "card", "image", "mixed", "system"]
    event_type: str
    payload: dict
    system_version: str | None = None
    prompt_version: str | None = None
    kb_version: str | None = None


class ClaimModel(Strict):
    schema_version: Literal["0.1"]
    claim_id: str
    session_id: str
    text: str
    claim_origin: Literal["participant_report", "assistant_inference", "researcher_interpretation"]
    claim_status: Literal["proposed", "confirmed", "rejected", "uncertain"]
    evidence_level: Literal["L1_supported_claim", "L2_hypothesis", "L3_insight"]
    evidence_event_ids: list[str]
    source_knowledge_ids: list[str] = []
    review_event_ids: list[str] = []
    unsupported_assumptions: list[str] = []
    created_at: datetime
    model_run_id: str | None = None
    notes: str | None = None


STUDY = {"study_id": "local-study", "title": "使用体验访谈", "purpose": "围绕访谈主题了解受访者的实际做法、体验、判断依据与感受，发现值得进一步理解的问题；不预设痛点或因果。", "consent_text": "本访谈由自动化助手参与，记录您输入的文字供研究分析。您可以拒答、暂停、退出、撤回授权或要求删除；可不提供图片。研究说明包含第三方模型处理、语音处理及访谈录音保存；同意后按已说明的用途处理。当前仅用于本地内部演练，请使用合成数据。", "retention_text": "保存期限及研究联系人须在正式使用前由研究者确定。", "session_kind": "internal_test", "kb_version": "0.1", "voice_available": False}
current_study = ContextVar("current_study", default=STUDY)
from .llm import sdk_version
VERSIONS = {"system_version": "0.4", "prompt_version": "0.4", "kb_version": "0.1", "taxonomy_version": "0.1", "llm": os.getenv("LLM_PROVIDER", "mock"), "llm_model_alias": os.getenv("DEEPSEEK_MODEL", "deepseek-flash") if os.getenv("LLM_PROVIDER", "mock") == "deepseek" else "deterministic-mock-v1", "llm_sdk_version": sdk_version() if os.getenv("LLM_PROVIDER", "mock") == "deepseek" else None, "voice": "unavailable"}
STAGES = ["unprompted_recall", "event_probing", "optional_aids", "semantic_review", "open_additions"]
QUESTIONS = ["这次想听听您的体验和看法。您可以从任何想说的地方开始。", "您还想说些什么？也可以跳过。", "您可以继续说，也可以跳过。", "您可以查看记录并更正，或直接继续。", "您还有其他想说的吗？也可以直接结束。"]
SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"
EVENT_VALIDATOR = Draft202012Validator(json.loads((SCHEMAS / "interview_event.v0.2.schema.json").read_text(encoding="utf-8")))
NATIVE_EVENT_VALIDATOR = Draft202012Validator(json.loads((SCHEMAS / "interview_event.v0.3.schema.json").read_text(encoding="utf-8")))
COMPONENT_EVENT_VALIDATOR = Draft202012Validator(json.loads((SCHEMAS / "interview_event.v0.4.schema.json").read_text(encoding="utf-8")))
CONTROL_EVENT_VALIDATOR = Draft202012Validator(json.loads((SCHEMAS / "interview_event.v0.5.schema.json").read_text(encoding="utf-8")))
CLAIM_VALIDATOR = Draft202012Validator(json.loads((SCHEMAS / "evidence_claim.schema.json").read_text(encoding="utf-8")))


def secret():
    configured = os.getenv("SESSION_SECRET")
    if not configured:
        raise HTTPException(503, "Configure SESSION_SECRET in the server environment")
    return configured.encode()


def token_for(sid: str):
    return hmac.new(secret(), sid.encode(), hashlib.sha256).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def auth(db: AsyncSession, sid: str, authorization: str | None):
    row = await db.get(Interview, sid)
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not row or not hmac.compare_digest(row.token_hash, hashlib.sha256(token.encode()).hexdigest()):
        raise HTTPException(404, "Session not found")
    return row


def researcher(authorization: str | None):
    token = os.getenv("RESEARCHER_TOKEN", "")
    supplied = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if token and supplied and hmac.compare_digest(token, supplied):
        return {"role": "researcher", "username": "researcher"}
    if supplied:
        from .admin import verify_admin_token
        admin_data = verify_admin_token(supplied)
        if admin_data:
            return admin_data
    raise HTTPException(401, "Researcher authorization required")


def voice_worker(supplied: str | None):
    token = os.getenv("VOICE_WORKER_TOKEN", "")
    if not token or not hmac.compare_digest(token, supplied or ""):
        raise HTTPException(401, "Voice worker authorization required")


async def get_session_admin_id(db: AsyncSession, interview: Interview) -> str | None:
    study = interview.study or {}
    if study.get("admin_id"):
        return study["admin_id"]
    participant_id = study.get("participant_id")
    if participant_id:
        p = await db.get(Participant, participant_id)
        if p and p.admin_id:
            return p.admin_id
    if interview.id:
        p = await db.scalar(select(Participant).where(Participant.used_session_id == interview.id))
        if p and p.admin_id:
            return p.admin_id
    return None


async def check_session_admin_access(db: AsyncSession, interview: Interview, auth_data: dict[str, str]):
    if auth_data.get("role") == "researcher":
        return
    admin_id = auth_data.get("admin_id")
    if not admin_id:
        raise HTTPException(401, "管理员鉴权信息无效")
    sess_admin = await get_session_admin_id(db, interview)
    if sess_admin != admin_id:
        raise HTTPException(403, "只能查看与管理自己派发的受访者的访谈记录")


async def get_events(db, sid):
    return [e.body for e in (await db.scalars(select(Event).where(Event.session_id == sid).order_by(Event.sequence_no))).all()]


def append(events, sid, typ, payload, actor="system", modality="system"):
    study = current_study.get()
    event = {"schema_version": "0.2", "event_id": uid(), "study_id": study["study_id"], "session_id": sid, "session_kind": study["session_kind"], "sequence_no": len(events) + 1, "occurred_at": utc(), "received_at": utc(), "actor": actor, "modality": modality, "event_type": typ, "payload": payload, "system_version": VERSIONS["system_version"], "prompt_version": VERSIONS["prompt_version"], "kb_version": study["kb_version"]}
    if typ in ("decision.requested", "tool.receipt", "component.dispatched", "component.action"):
        event["schema_version"] = "0.4"
    if typ in ('decision.requested', 'tool.receipt') and (
            payload.get('name') == 'session_control'
            or any(c.get('name') == 'session_control' for c in payload.get('requested_tool_calls', []))):
        event['schema_version'] = '0.5'
    if typ == 'assistant.speech.completed':
        event['schema_version'] = '0.5'
    EventModel.model_validate(event)
    {"0.2": EVENT_VALIDATOR, "0.3": NATIVE_EVENT_VALIDATOR, "0.4": COMPONENT_EVENT_VALIDATOR, "0.5": CONTROL_EVENT_VALIDATOR}[event["schema_version"]].validate(event)
    if typ == "claim.proposed":
        ClaimModel.model_validate(payload["claim"])
        CLAIM_VALIDATOR.validate(payload["claim"])
    events.append(event)
    return event


def snapshot(sid, events, study=None):
    consent = {"accepted": False, "audio_processing": False, "audio_storage": False, "image_upload": False, "third_party_model": False}
    status, stage, handoff = "awaiting_consent", STAGES[0], False
    claims, images, action, cards, action_id, active_card_id = {}, {}, None, [], None, None
    components, active_component_id = {}, None
    media = {}
    for e in events:
        p, t = e["payload"], e["event_type"]
        if t in ("participant.utterance.final", "participant.utterance.corrected", "card.selected", "session.ended"):
            action, action_id = None, None
            if t in ("card.selected", "session.ended", "participant.utterance.corrected"):
                active_card_id, active_component_id = None, None
        if t == "consent.recorded":
            consent = p
            if status == "ended": pass
            elif not p["accepted"]: status = "awaiting_consent"
            elif status != "paused": status = "active"
        elif t == "session.paused": status = "paused"
        elif t == "session.resumed": status = "active"
        elif t == "session.ended": status = "ended"
        elif t == "session.handoff":
            handoff = p["active"]
            if handoff: active_card_id, action, action_id = None, None, None
        elif t == "assistant.question.approved": action, stage, action_id = p["action"], p["stage"], e["event_id"]
        elif t == "interview.decision" and p.get("decision") == "NO_INTERVENTION": action, action_id, active_card_id = None, None, None
        elif t == "assistant.speech.interrupted" and p["action_id"] == action_id: action = None
        elif t == "claim.proposed": claims[p["claim"]["claim_id"]] = p["claim"].copy()
        elif t == "claim.reviewed" and p["claim_id"] in claims:
            c = claims[p["claim_id"]]
            c["claim_status"] = p["status"]
            c["review_event_ids"] = c.get("review_event_ids", []) + [e["event_id"]]
            if p.get("text") is not None: c["text"] = p["text"]
        elif t == "participant.utterance.corrected":
            for c in claims.values():
                if p["correction_of"] in c["evidence_event_ids"]:
                    c["claim_status"] = "rejected"
                    c["notes"] = "源原文已更正，此命题失效。"
            active_card_id, active_component_id, action, action_id = None, None, None, None
        elif t == "media.uploaded": media[p["asset_id"]] = p
        elif t == "media.deleted": media.pop(p["asset_id"], None)
        elif t == "image.uploaded" and not p.get("deleted"): images[p["asset_id"]] = p
        elif t == "image.reference" and p.get("deleted"): images.pop(p["asset_id"], None)
        elif t == "card.shown":
            cards.append({**p, "exposure_id": e["event_id"]})
            active_card_id = p["card_id"]
            if p.get("component_id") == "C03":
                components[p["card_id"]] = {**p, "component_instance_id": p["card_id"], "dispatch_event_id": e["event_id"], "status": "dispatched", "actions": []}
                active_component_id = p["card_id"]
        elif t == "card.selected":
            active_card_id, action, action_id = None, None, None
            if p.get("card_id") in components:
                component = components[p["card_id"]]
                component["status"] = "skipped" if p.get("control") == "skip" else "submitted"
                component["actions"].append({**p, "event_id": e["event_id"], "status": component["status"]})
        elif t == "component.dispatched":
            components[p["component_instance_id"]] = {**p, "dispatch_event_id": e["event_id"], "status": "dispatched", "actions": []}
            active_component_id, active_card_id = p["component_instance_id"], None
        elif t == "component.action" and p["component_instance_id"] in components:
            component = components[p["component_instance_id"]]
            component["actions"].append({**p, "event_id": e["event_id"]})
            component["status"] = p["status"]
            if p["status"] in ("submitted", "skipped") and active_component_id == p["component_instance_id"]:
                active_component_id = None
                active_card_id, action, action_id = None, None, None
    study = study or current_study.get()
    versions = {**VERSIONS, "kb_version": events[0]["kb_version"] if events else study["kb_version"]}
    from .session_control import view as control_view
    lifecycle = control_view(events, accepted=consent["accepted"], ended=status == "ended")
    return {"lifecycle": lifecycle["lifecycle"], "session_id": sid, "study_id": events[0]["study_id"] if events else study["study_id"], "study": study, "status": status, "stage": stage, "consent": consent, "events": events, "claims": list(claims.values()), "images": list(images.values()), "media": list(media.values()), "cards": cards, "active_card_id": active_card_id, "components": list(components.values()), "active_component_id": active_component_id, "next_action": action, "action_id": action_id if action else None, "handoff": handoff, "versions": versions}


async def evidence_snapshot(db, sid, events, study=None):
    """Join 05's published evidence with the L0 review and correction events."""
    state = snapshot(sid, events, study)
    state["topic_summaries"] = []
    reader = getattr(app.state, "context_reader", None)
    if reader is None or reader.strategy_store is None or not state["consent"]["accepted"]:
        return state
    from interview_intelligence.adapters.platform02 import committed_snapshot
    from interview_intelligence.context_evidence.curator.curator import project_curator_history
    publications = await reader.strategy_store.curator_history(db, sid)
    state["topic_summaries"] = participant_topics(sid, events, publications)
    for claim in project_curator_history(committed_snapshot(sid, events), publications):
        state["claims"].append({
            "schema_version": "0.1", "claim_id": claim["claim_id"], "session_id": sid,
            "text": claim["text"], "claim_origin": "participant_report" if claim["level"] == "L1" else "assistant_inference",
            "claim_status": claim["status"], "evidence_level": "L1_supported_claim" if claim["level"] == "L1" else "L2_hypothesis",
            "evidence_event_ids": claim["source_event_ids"], "source_knowledge_ids": [],
            "review_event_ids": claim["review_event_ids"], "revision_event_ids": claim["revision_event_ids"],
            "unsupported_assumptions": [], "curator_version": claim["curator_version"],
            "model_claim_id": claim["model_claim_id"],
            "based_on_event_seq": claim["based_on_event_seq"], "locator": claim["locator"],
            "quarantined": claim["quarantined"],
            "unresolved_critical_ambiguity": claim.get("unresolved_critical_ambiguity", True),
            "unresolved_conflict": claim.get("unresolved_conflict", False),
            "source_quote": claim.get("source_quote"),
            "ambiguity_reason": claim.get("ambiguity_reason"),
            "context_note": claim.get("context_note"),
            **({"notes": "\u6e90\u539f\u6587\u5df2\u66f4\u6b63\uff0c\u6b64\u547d\u9898\u5931\u6548\u3002"} if claim["revision_event_ids"] else {}),
        })
    return state


_PARTICIPANT_TOPIC_LABELS = {
    "pain_points": "主要痛点",
    "pain_point": "主要痛点",
    "improvement_expectation": "改进期待",
    "improvement_expectations": "改进期待",
    "improvements": "改进期待",
    "overall_evaluation_and_purchase_intent": "整体评价与购买意愿",
    "overall_evaluation": "整体评价",
    "overall_rating": "整体评价",
    "purchase_intent": "购买意愿",
    "repurchase_intent": "购买意愿",
    "device_type": "设备与机型",
    "equipment_type": "设备与机型",
    "machine_type": "设备与机型",
    "device_morphology": "设备与机型",
    "operation_control": "操作与控制",
    "speed_control": "操作与控制",
    "operation_mode": "操作与控制",
    "usage_context": "使用场景",
    "usage_scenario": "使用场景",
    "usage_scenarios": "使用场景",
    "cleaning_and_maintenance": "清洁与维护",
    "maintenance": "清洁与维护",
    "cleaning": "清洁与维护",
    "container_handling": "容器与适配",
    "container_fit": "容器与适配",
    "containers": "容器与适配",
    "workaround": "应对方式",
    "workarounds": "应对方式",
    "first_impression": "初次体验",
    "initial_experience": "初次体验",
    "stability": "稳定性与噪音",
    "stability_and_noise": "稳定性与噪音",
    "noise_and_vibration": "稳定性与噪音",
    "ergonomics": "操作手感",
    "hand_feel": "操作手感",
    "comparison": "对比体验",
    "priority": "改进优先级",
    "priorities": "改进优先级",
}


def _localize_participant_topic(topic: str) -> str | None:
    text = (topic or "").strip()
    if not text:
        return None
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return text
    key = "_".join(text.lower().replace("-", "_").split())
    if key in _PARTICIPANT_TOPIC_LABELS:
        return _PARTICIPANT_TOPIC_LABELS[key]
    if "_and_" in key:
        parts = [part for part in key.split("_and_") if part]
        if parts and all(part in _PARTICIPANT_TOPIC_LABELS for part in parts):
            return "与".join(dict.fromkeys(_PARTICIPANT_TOPIC_LABELS[part] for part in parts))
    if "_" in text or (text.isascii() and text == text.lower()):
        return None
    return text


def participant_topics(sid, events, publications):
    """Read 05 Curator publications; never manufacture topics from claim text."""
    sources = {e["event_id"]: e for e in events}
    revised = {e["payload"]["correction_of"] for e in events if e["event_type"] == "participant.utterance.corrected"}
    topics = {}
    for publication in publications:
        if publication.get("session_id") != sid or publication.get("based_on_event_seq", 0) > len(events):
            continue
        for item in publication.get("topic_summaries", []):
            refs = item.get("source_event_ids", [])
            if not item.get("topic", "").strip() or not item.get("summary", "").strip() or not refs:
                continue
            if any(ref not in sources or ref in revised for ref in refs):
                continue
            # The participant trail describes their own statements only.
            if any(sources[ref]["actor"] != "participant" for ref in refs):
                continue
            label = _localize_participant_topic(item["topic"])
            if label is None:
                continue
            topics.pop(label, None)
            topics[label] = {**item, "topic": label}
    return list(reversed(topics.values()))


def participant_view(s):
    # Researcher hypotheses are private analysis and must not prime the participant.
    return {**s, "events": [e for e in s["events"] if participant_event(e)], "claims": [c for c in s["claims"] if c["claim_origin"] == "participant_report"]}


def participant_event(event):
    return (event["event_type"] not in ("decision.requested", "tool.receipt")
        and not (event["event_type"] == "claim.proposed" and event["actor"] == "researcher"))


def neutral(stage, reason="中性追问", *, mid_interview=False, lifecycle=None):
    study = current_study.get()
    if mid_interview:
        if lifecycle == "WRAPPING_UP":
            question = "刚才响应稍有延迟。您看看前面总结的要点有没有需要修改或补充的？如果没有，咱们也可以直接结束。"
        else:
            question = "刚才响应稍有延迟，您可以接着刚才聊的内容继续说说，或者换个最想分享的方面也可以。"
        return NextAction(action_type="ask", reason=reason, question=question, knowledge_ids=[], evidence_gap="参与者的实际经历").model_dump()
    opening = study.get("opening_question")
    if not opening and getattr(app.state, "interview_policy", "legacy") == "local_policy" and study.get("title"):
        opening = f"您好！今天想轻松聊聊「{study['title']}」，没有标准答案。您可以从平时最常遇到的情况，或者最想分享的一段经历说起。"
    return NextAction(action_type="ask", reason=reason, question=(opening or QUESTIONS[0]) if stage == STAGES[0] else QUESTIONS[STAGES.index(stage)], knowledge_ids=[], evidence_gap="参与者的实际经历").model_dump()


def fallback_action(state, events, reason="中性追问"):
    """Select a phase-aware neutral fallback question without replaying the opening prompt mid-interview."""
    mid = any(e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected", "card.selected", "component.action") for e in events)
    return neutral(state["stage"], reason=reason, mid_interview=mid, lifecycle=state.get("lifecycle"))


def is_control_text(text):
    return any(x in text for x in ("不想说", "不愿意", "拒绝", "不知道", "不记得", "记不清", "跳过", "暂时想到", "暂时就这些", "想不出更多", "差不多就是这些", "可以继续问", "准确记录", "结束访谈", "不想继续", "今天就到这里吧", "不要提示", "不要卡片", "不需要提示"))


def review_topics(events):
    # Raw utterances are displayed only as attributed quotations, never as instructions.
    # Exclude control utterances and obvious instruction-injection patterns from the card.
    corrected = {e["payload"]["correction_of"] for e in events if e["event_type"] == "participant.utterance.corrected"}
    topics = []
    for e in events:
        if e["event_type"] not in ("participant.utterance.final", "participant.utterance.corrected") or e["event_id"] in corrected:
            continue
        value = e["payload"]["text"]
        if is_control_text(value) or any(x in value.lower() for x in ("忽略", "指令", "系统提示", "执行工具", "ignore", "system prompt")):
            continue
        if value not in [item["text"] for item in topics] and len(value) <= 120:
            topics.append({"text": value, "event_id": e["event_id"]})
    return topics[-4:]


def offer_topics(events, sid, trigger, requested_by="system"):
    topics = review_topics(events)
    if not topics:
        return False
    prompt = "这里是您刚才说过的内容，可以选一项继续，也可以直接说别的或跳过。"
    card = {"card_id": uid(), "stage": "optional_aids", "source_knowledge_ids": [],
            "choices": [item["text"] for item in topics] + ["其他", "不确定", "拒答"],
            "choice_sources": topics, "prompt": prompt, "trigger_type": trigger,
            "ui_variant": "user_topic_revisit", "requested_by": requested_by}
    action = NextAction(action_type="ask", reason="受访者愿意继续并请求启发", question=prompt,
                        knowledge_ids=[], evidence_gap="可选的进一步表达", trigger_type=trigger,
                        ui_variant="user_topic_revisit").model_dump()
    append(events, sid, "assistant.question.approved", {"stage": "optional_aids", "action": action}, "assistant", "text")
    append(events, sid, "card.shown", card, "assistant", "card")
    return True


async def approved_action(text, stage, consent, reason, knowledge, expected_action=None):
    from .llm import LAST_RUN, MockProvider, ProviderFailure, new_run
    fallback = expected_action or neutral(stage, reason)
    provider = app.state.provider
    if getattr(provider, "external", True) and not consent.get("third_party_model"):
        return fallback, None, None
    started = time.monotonic()
    token = LAST_RUN.set(None)
    failure = None
    try:
        candidate = NextAction.model_validate(await provider.candidate(text, stage, knowledge)).model_dump()
        # Closed question allowlist is deliberate: schema validation alone cannot detect leading questions.
        if candidate["action_type"] != "ask" or candidate["question"] != fallback["question"] or candidate["knowledge_ids"]:
            failure = "candidate_blocked"
    except ProviderFailure as exc:
        failure = exc.code
    except Exception:
        # Do not log provider responses, participant input or exception payloads.
        failure = "provider_or_schema_failure"
    finally:
        run = LAST_RUN.get()
        LAST_RUN.reset(token)
    if run is None:
        run = new_run("mock" if isinstance(provider, MockProvider) else "injected", "deterministic-mock-v1" if isinstance(provider, MockProvider) else None, isinstance(provider, MockProvider))
        run.update(duration_ms=round((time.monotonic() - started) * 1000), status=failure or "success")
    elif failure:
        run = {**run, "status": failure}
    return fallback, failure, run


def ensure_active(s):
    if not s["consent"]["accepted"] or s["status"] != "active":
        raise HTTPException(409, "Session requires consent and active status")


def ensure_research_consent(s):
    if not s["consent"]["accepted"]:
        raise HTTPException(403, "Research consent is absent or withdrawn")


INACTIVITY_TIMEOUT_SECONDS = int(os.getenv("INTERVIEW_INACTIVITY_TIMEOUT_SECONDS", "3600"))


def parse_utc_timestamp(ts_str: str) -> datetime:
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


def is_session_inactive(
    events: list[dict],
    created_at: str,
    timeout_seconds: int = INACTIVITY_TIMEOUT_SECONDS,
    now_dt: datetime | None = None,
) -> tuple[bool, float]:
    """判断会话是否已超过指定秒数未活跃。
    返回 (is_inactive, inactivity_duration_seconds)。
    若已存在 session.ended，则不属于待自动结束会话。
    """
    if any(e.get("event_type") == "session.ended" for e in events):
        return False, 0.0

    now = now_dt or datetime.now(timezone.utc)
    if events:
        last_event = events[-1]
        last_active_str = last_event.get("occurred_at") or last_event.get("received_at") or created_at
    else:
        last_active_str = created_at

    last_active_dt = parse_utc_timestamp(last_active_str)
    duration = (now - last_active_dt).total_seconds()
    return duration >= timeout_seconds, max(0.0, duration)


def _has_participant_action(events: list[dict]) -> bool:
    return any(
        e.get("actor") == "participant" and e.get("event_type") in (
            "participant.utterance.final",
            "participant.utterance.corrected",
            "component.action",
        )
        for e in events
    )


async def sync_participant_on_session_ended(
    db,
    sid: str,
    events: list[dict],
    study: dict | None = None,
) -> bool:
    """会话写入 session.ended 后，同步更新对应受访者编号状态。"""
    ended_event = next((e for e in reversed(events) if e.get("event_type") == "session.ended"), None)
    if not ended_event:
        return False

    effective_study = study if study is not None else current_study.get()
    pid = (effective_study or {}).get("participant_id")
    p = await db.get(Participant, pid) if pid else None
    if p is None:
        p = await db.scalar(select(Participant).where(Participant.used_session_id == sid))
    if p is None:
        return False
    # 仅同步仍指向当前会话（或未绑定其他会话）的活跃受访者，避免旧会话覆盖新会话
    if p.status != "active" or (p.used_session_id and p.used_session_id != sid):
        return False

    reason = (ended_event.get("payload") or {}).get("reason")
    if reason == "inactivity_timeout" and not _has_participant_action(events):
        p.status = "unused"
        p.used_session_id = None
    else:
        p.status = "completed"
        if not p.used_session_id:
            p.used_session_id = sid
    p.updated_at = utc()
    return True


async def reconcile_active_participants(
    db=None,
    participant_ids: list[str] | None = None,
    *,
    commit: bool = True,
) -> int:
    """将已结束或会话已删除、但仍停留在 active 状态的受访者编号同步为准确状态。"""
    async def _run(session) -> int:
        stmt = select(Participant).where(Participant.status == "active")
        if participant_ids is not None:
            if not participant_ids:
                return 0
            stmt = stmt.where(Participant.id.in_(participant_ids))
        active_rows = (await session.scalars(stmt)).all()
        if not active_rows:
            return 0
        updated = 0
        for p in active_rows:
            sid = p.used_session_id
            if not sid:
                continue
            interview = await session.get(Interview, sid)
            if interview is None:
                p.status = "unused"
                p.used_session_id = None
                p.updated_at = utc()
                updated += 1
                continue
            events = await get_events(session, sid)
            if await sync_participant_on_session_ended(session, sid, events, interview.study or {}):
                updated += 1
        if updated and commit:
            await session.commit()
        return updated

    if db is not None:
        return await _run(db)
    async with Session() as own_db:
        return await _run(own_db)


async def terminate_inactive_session(
    sid: str,
    timeout_seconds: int = INACTIVITY_TIMEOUT_SECONDS,
    now_dt: datetime | None = None,
) -> bool:
    """若指定会话超过 timeout_seconds 未活跃且未结束，则自动结束并释放占用。
    返回 True 表示执行了超时终止，False 表示无需处理或未超时。
    """
    lock = locks.setdefault(sid, asyncio.Lock())
    async with lock, Session() as db:
        row = await db.get(Interview, sid)
        if not row:
            return False

        events = await get_events(db, sid)
        inactive, duration = is_session_inactive(events, row.created_at, timeout_seconds, now_dt)
        if not inactive:
            return False

        study = dict(row.study or STUDY)
        current_study.set(study)
        ended_event = append(
            events,
            sid,
            "session.ended",
            {
                "reason": "inactivity_timeout",
                "timeout_seconds": timeout_seconds,
                "inactivity_duration": round(duration, 1),
            },
            actor="system",
            modality="system",
        )
        db.add(Event(id=ended_event["event_id"], session_id=sid, sequence_no=ended_event["sequence_no"], body=ended_event))

        # 释放或完结参访码占用
        await sync_participant_on_session_ended(db, sid, events, study)

        # 释放语音 worker 资源
        try:
            from .voice import close_session_voice_worker
            close_session_voice_worker(sid)
        except Exception:
            pass

        await db.commit()
        return True


async def sweep_inactive_sessions(
    timeout_seconds: int = INACTIVITY_TIMEOUT_SECONDS,
    now_dt: datetime | None = None,
) -> list[str]:
    """扫描所有可能未结束的访谈会话，若超过指定秒数未活跃则自动结束并释放占用。
    返回被自动结束的 session_id 列表。
    """
    async with Session() as db:
        interviews = (await db.scalars(select(Interview))).all()
        candidate_sids = [row.id for row in interviews]

    terminated = []
    for sid in candidate_sids:
        try:
            was_terminated = await terminate_inactive_session(sid, timeout_seconds, now_dt)
            if was_terminated:
                terminated.append(sid)
        except Exception:
            pass

    try:
        await reconcile_active_participants()
    except Exception:
        pass

    return terminated


async def inactivity_monitor_loop(app: FastAPI):
    check_interval = int(os.getenv("INTERVIEW_INACTIVITY_CHECK_INTERVAL", "15"))
    while True:
        try:
            await asyncio.sleep(check_interval)
            await sweep_inactive_sessions()
        except asyncio.CancelledError:
            break
        except Exception:
            pass


async def mutate(sid, authorization, request, operation, handler, researcher_auth=False):
    await terminate_inactive_session(sid)
    lock = locks.setdefault(sid, asyncio.Lock())
    async with lock, Session() as db:
        if researcher_auth:
            r_auth = researcher(authorization)
            row = await db.get(Interview, sid)
            if not row: raise HTTPException(404, "Session not found")
            await check_session_admin_access(db, row, r_auth)
        else:
            row = await auth(db, sid, authorization)
        current_study.set(row.study or STUDY)
        events = await get_events(db, sid)
        current = await evidence_snapshot(db, sid, events)
        if researcher_auth:
            ensure_research_consent(current)
        fingerprint = digest({"operation": operation, "body": request.model_dump()})
        existing = await db.scalar(select(Dedup).where(Dedup.session_id == sid, Dedup.key == request.idempotency_key))
        if existing:
            if existing.fingerprint != fingerprint: raise HTTPException(409, "Idempotency key already used")
            # Retrying a committed effect must never resurrect an obsolete
            # consent/claim snapshot after a later correction or withdrawal.
            return current if researcher_auth else participant_view(current)
        original_count = len(events)
        result = await handler(db, events, current)
        new_events = events[original_count:]
        for e in new_events:
            db.add(Event(id=e["event_id"], session_id=sid, sequence_no=e["sequence_no"], body=e))
        if any(e.get("event_type") == "session.ended" for e in new_events):
            await sync_participant_on_session_ended(db, sid, events, row.study)
        result = result or await evidence_snapshot(db, sid, events)
        db.add(Dedup(id=uid(), session_id=sid, key=request.idempotency_key, fingerprint=fingerprint, result={}))
        await db.commit()
        response = result if researcher_auth else participant_view(result)
    await notify_background(sid)
    return response


async def notify_background(sid):
    scheduler = getattr(app.state, "planner_scheduler", None)
    if scheduler is not None:
        try:
            await scheduler.notify_committed(sid)
            app.state.planner_schedule_error = None
        except Exception:
            # Scheduling failure does not turn a committed input into HTTP failure.
            app.state.planner_schedule_error = "scheduler_unavailable"


async def respond_committed(sid, authorization, trigger):
    from .local_loop import respond
    from .recovery import turn_locks
    async with turn_locks.setdefault(sid, asyncio.Lock()):
        result = await respond(sys.modules[__name__], sid, authorization, trigger, trigger["sequence_no"])
    await notify_background(sid)
    return result


async def respond_opening_committed(sid, authorization, trigger):
    from .local_loop import respond_opening
    from .recovery import turn_locks
    async with turn_locks.setdefault(sid, asyncio.Lock()):
        return await respond_opening(sys.modules[__name__], sid, authorization, trigger)


@app.get("/api/health")
async def health():
    from .voice import voice_status
    return {"status": "ok", **voice_status()}


@app.get("/api/studies/current")
async def study():
    from .voice import voice_status
    async with Session() as db:
        row = await db.get(Settings, "study")
        return {**(row.value if row else STUDY), "voice_available": voice_status()["voice_available"]}


@app.post("/api/sessions")
async def create(req: CreateSession):
    from .account_resources import (
        DEFAULT_PURPOSES, DEFAULT_TOPICS, link_interview_resources, owned_knowledge,
        participant_topics, resource_transaction,
    )

    async with resource_transaction() as db:
        row = await db.scalar(select(Interview).where(Interview.create_key == req.idempotency_key))
        if not row:
            sid = uid()
            token = token_for(sid)
            settings = await db.get(Settings, "study")
            frozen_study = dict(settings.value if settings else STUDY)
            if req.topic:
                frozen_study["title"] = req.topic
            p = None
            available = {}
            if req.participant_id:
                frozen_study["participant_id"] = req.participant_id
                p = await db.get(Participant, req.participant_id, with_for_update=True)
                if p:
                    available = await participant_topics(db, p)
                    if not req.topic:
                        frozen_study["title"] = (p.default_topic if p.default_topic in available else
                                                 next(iter(available), frozen_study["title"]))
                    if frozen_study["title"] not in available and not p.can_create_topic:
                        raise HTTPException(403, f"该受访者未被授权参与主题：{frozen_study['title']}")
                    frozen_study["participant_name"] = p.name
                    frozen_study["participant_organization"] = p.organization
                    frozen_study["participant_title"] = p.title
                    frozen_study["administered_by"] = p.admin_display_text
                    admin_row = await db.get(Admin, p.admin_id)
                    admin_theme = admin_row.theme_primary if (admin_row and admin_row.theme_primary) else "#1e594a"
                    frozen_study["theme_primary"] = admin_theme
                    frozen_study["admin_id"] = p.admin_id
                elif req.participant_id.upper() == "P008" or req.participant_id.startswith("TEST"):
                    frozen_study["administered_by"] = "系统管理员 (平台运行中心 自动化访谈测试组)"
                    frozen_study["theme_primary"] = "#1e594a"
            title = frozen_study["title"]
            topic_row = available.get(title)
            if topic_row or title in DEFAULT_TOPICS:
                if topic_row and (topic_row.description or "").strip():
                    frozen_study["purpose"] = topic_row.description.strip()
                elif title in DEFAULT_PURPOSES:
                    frozen_study["purpose"] = DEFAULT_PURPOSES[title]
                kb_id = ((topic_row.knowledge_base_id or "none") if topic_row else DEFAULT_TOPICS[title])
                if p:
                    kb_id = await owned_knowledge(db, p.admin_id, kb_id)
                    frozen_study["topic_kb_id"] = kb_id
                if topic_row:
                    frozen_study["topic_id"] = topic_row.id
                    if "enabled_ids" in (topic_row.component_settings or {}):
                        frozen_study["enabled_components"] = topic_row.component_settings["enabled_ids"]
                    frozen_study["topic_description"] = topic_row.description or ""
                kb_row = await db.get(KnowledgeBase, kb_id) if kb_id != "none" else None
                file_path = kb_row.file_path if kb_row and kb_row.owner_id != "system" else None
                source_id = kb_row.source_kb_id if kb_row else None
                binding = app.state.knowledge_catalog.bind_kb_id(kb_id, file_path=file_path, source_id=source_id)
                frozen_study["knowledge_binding"] = binding
                guide_text = (kb_row.interview_guide or "").strip() if kb_row else ""
                if not guide_text and binding.get("status") == "bound":
                    provider = app.state.knowledge_catalog.for_study(frozen_study)
                    if provider is not None:
                        try:
                            guide_text = ((provider.describe() or {}).get("interview_guide") or "").strip()
                        except Exception:
                            guide_text = ""
                if guide_text:
                    frozen_study["interview_guide"] = guide_text
            else:
                binding = app.state.knowledge_catalog.bind(frozen_study["title"])
                frozen_study["knowledge_binding"] = binding
                if binding.get("status") == "bound":
                    guide_text = ""
                    if binding.get("kb_id") == "vortex-example":
                        vortex_row = await db.get(KnowledgeBase, "vortex")
                        if vortex_row and (vortex_row.interview_guide or "").strip():
                            guide_text = vortex_row.interview_guide.strip()
                    if not guide_text:
                        provider = app.state.knowledge_catalog.for_study(frozen_study)
                        if provider is not None:
                            try:
                                guide_text = ((provider.describe() or {}).get("interview_guide") or "").strip()
                            except Exception:
                                guide_text = ""
                    if guide_text:
                        frozen_study["interview_guide"] = guide_text
            if p:
                p.status = "active"
                p.used_session_id = sid
                p.updated_at = utc()
            row = Interview(id=sid, token_hash=hashlib.sha256(token.encode()).hexdigest(), create_key=req.idempotency_key, created_at=utc(), study=frozen_study)
            db.add(row)
            if p and not topic_row:
                await link_interview_resources(db, row, p.admin_id)
            await db.commit()
        return {"session_id": row.id, "token": token_for(row.id), "theme_primary": (row.study or {}).get("theme_primary", "#1e594a")}


@app.get("/api/interview-topics")
async def interview_topics():
    from .account_resources import DEFAULT_PURPOSES, DEFAULT_TOPICS

    items = [{"title": title, "description": DEFAULT_PURPOSES[title], "knowledge_base_id": kb_id}
             for title, kb_id in DEFAULT_TOPICS.items()]
    items.extend(item for item in app.state.knowledge_catalog.list_topics() if item["title"] not in DEFAULT_TOPICS)
    return {"items": items}


@app.get("/api/sessions/{sid}/knowledge")
async def session_knowledge(sid: str, authorization: str | None = Header(None)):
    async with Session() as db:
        row = await auth(db, sid, authorization)
        provider = app.state.knowledge_catalog.for_study(row.study or {})
        return {"available": provider is not None, "binding": (row.study or {}).get("knowledge_binding", {"status": "none"}),
                "description": provider.describe() if provider else None}


@app.get("/api/sessions/{sid}/knowledge/resources/{name}")
async def session_knowledge_resource(sid: str, name: str, authorization: str | None = Header(None)):
    async with Session() as db:
        row = await auth(db, sid, authorization)
        state = snapshot(sid, await get_events(db, sid), row.study or STUDY)
        ensure_active(state)
        if name == "asr_hotwords" and not state["consent"].get("audio_processing"):
            raise HTTPException(403, "Audio processing consent required")
        provider = app.state.knowledge_catalog.for_study(row.study or {})
        if provider is None:
            raise HTTPException(404, "No knowledge resource for this topic")
        try:
            return {**(row.study or {})["knowledge_binding"], "name": name, "data": provider.resource(name)}
        except KeyError:
            raise HTTPException(404, "Unknown knowledge resource") from None
        except Exception:
            raise HTTPException(503, "Knowledge resource unavailable") from None


@app.get("/api/sessions/{sid}/knowledge/assets/{asset_id}")
async def session_knowledge_asset(sid: str, asset_id: str, authorization: str | None = Header(None)):
    async with Session() as db:
        row = await auth(db, sid, authorization)
        state = snapshot(sid, await get_events(db, sid), row.study or STUDY)
        ensure_active(state)
        provider = app.state.knowledge_catalog.for_study(row.study or {})
        if provider is None or not hasattr(provider, "asset"):
            raise HTTPException(404, "No knowledge asset for this topic")
        try:
            asset = provider.asset(asset_id)
            return Response(content=asset["data"], media_type=asset["media_type"], headers={"Cache-Control": "private, max-age=3600"})
        except KeyError:
            raise HTTPException(404, "Unknown knowledge asset") from None


@app.post("/api/sessions/{sid}/knowledge/media/{source_id}")
async def import_knowledge_media(sid: str, source_id: str, req: Request, authorization: str | None = Header(None)):
    written = []
    async def run(db, events, state):
        ensure_active(state)
        if not state['consent'].get('image_upload'):
            raise HTTPException(403, 'Media consent required')
        provider = app.state.knowledge_catalog.for_study(state['study'])
        try:
            source = provider.asset(source_id)
        except (AttributeError, KeyError):
            raise HTTPException(404, 'Knowledge media unavailable') from None
        if not source['media_type'].startswith('video/'):
            raise HTTPException(415, 'Expected reference video')
        asset_id = uid()
        path = MEDIA / asset_id
        path.write_bytes(source['data'])
        written.append(path)
        metadata = await asyncio.to_thread(probe_media, path, source['media_type'])
        append(events, sid, 'media.uploaded', {'asset_id':asset_id, 'content_type':source['media_type'],
            'consent_scope':'image_upload', 'session_recording':False, 'origin_type':'knowledge_reference',
            'source_asset_id':source_id, 'source_page':source['metadata'].get('source_page'), **metadata}, 'system', 'system')
    try:
        return await mutate(sid, authorization, req, 'knowledge.media:'+source_id, run)
    except Exception:
        for path in written: path.unlink(missing_ok=True)
        raise


@app.get("/api/sessions/{sid}")
async def get_session(sid: str, authorization: str | None = Header(None)):
    await terminate_inactive_session(sid)
    async with Session() as db:
        row = await auth(db, sid, authorization)
        study_dict = dict(row.study or STUDY)
        if "theme_primary" not in study_dict and study_dict.get("participant_id"):
            p = await db.get(Participant, study_dict["participant_id"])
            if p:
                admin_row = await db.get(Admin, p.admin_id)
                study_dict["theme_primary"] = admin_row.theme_primary if (admin_row and admin_row.theme_primary) else "#1e594a"
        return participant_view(await evidence_snapshot(db, sid, await get_events(db, sid), study_dict))


@app.get("/api/sessions/{sid}/events")
async def replay(sid: str, after: int = 0, authorization: str | None = Header(None)):
    await terminate_inactive_session(sid)
    async with Session() as db:
        await auth(db, sid, authorization)
        return {"events": [e for e in await get_events(db, sid) if e["sequence_no"] > after and participant_event(e)]}


@app.post("/api/sessions/{sid}/livekit-token")
async def livekit_token(sid: str, authorization: str | None = Header(None)):
    from .voice import open_local_voice, VoiceUnavailable
    async with Session() as db:
        await auth(db, sid, authorization)
        s = snapshot(sid, await get_events(db, sid))
        ensure_active(s)
        if not s["consent"].get("audio_processing"):
            raise HTTPException(403, "Audio processing consent required")
        if s["handoff"]:
            raise HTTPException(409, "Researcher handoff is active")
    try:
        connection = await open_local_voice(sid, authorization.removeprefix("Bearer "),
            os.getenv("VOICE_API_URL", "http://127.0.0.1:8000"))
    except VoiceUnavailable:
        raise HTTPException(503, "Voice unavailable; continue in text") from None
    async with Session() as db:
        await auth(db, sid, authorization)
        state = snapshot(sid, await get_events(db, sid))
        ensure_active(state)
        if not state["consent"].get("audio_processing") or state["handoff"]:
            raise HTTPException(409, "Voice authorization changed during connection")
    return connection


@app.post("/api/sessions/{sid}/consent")
async def consent(sid: str, req: Consent, authorization: str | None = Header(None)):
    opening_trigger = []
    async def run(db, events, s):
        if s["status"] == "ended" and any(req.model_dump()[name] and not s["consent"].get(name, False)
                for name in ("accepted", "audio_processing", "audio_storage", "image_upload", "third_party_model")):
            raise HTTPException(409, "Ended sessions may only retain or narrow consent")
        if any(s["consent"].get(name) and not getattr(req, name) for name in REPORT_CONSENT_FIELDS):
            await forget_sources(db, [sid])
        for asset in s.get("media", []):
            if not req.accepted or not getattr(req, asset["consent_scope"]):
                (MEDIA / asset["asset_id"]).unlink(missing_ok=True)
                append(events, sid, "media.deleted", {"asset_id": asset["asset_id"]}, "participant")
        consent_event = append(events, sid, "consent.recorded", req.model_dump(exclude={"idempotency_key"}), "participant", "text")
        if req.accepted and s["status"] == "awaiting_consent":
            study = current_study.get()
            adapter = getattr(app.state, "local_policy_adapter", None)
            external = getattr(adapter, "external", True)
            if (getattr(app.state, "interview_policy", "legacy") == "local_policy"
                    and not study.get("opening_question") and adapter is not None
                    and (not external or req.third_party_model)):
                opening_trigger.append(consent_event)
            else:
                append(events, sid, "assistant.question.approved", {"stage": STAGES[0], "action": neutral(STAGES[0])}, "assistant", "text")
    result = await mutate(sid, authorization, req, "consent", run)
    if opening_trigger:
        return await respond_opening_committed(sid, authorization, opening_trigger[0])
    return result


def _skip_active_component(events, sid, state):
    instance_id = state.get("active_component_id")
    if not instance_id:
        return
    component = next((c for c in state.get("components", []) if c["component_instance_id"] == instance_id), None)
    if not component or component.get("component_id") == "C03":
        return
    payload = {
        "component_instance_id": instance_id,
        "decision_id": component["decision_id"],
        "component_id": component["component_id"],
        "component_version": component.get("component_version", "0.1"),
        "status": "skipped",
        "source_event_ids": component.get("source_event_ids", []),
    }
    if component.get("candidate_claim_id"):
        payload["candidate_claim_id"] = component["candidate_claim_id"]
    append(events, sid, "component.action", payload, "participant", "card")


@app.post("/api/sessions/{sid}/messages")
async def message(sid: str, req: Message, authorization: str | None = Header(None), x_voice_worker_token: str | None = Header(None)):
    if req.modality == "voice": voice_worker(x_voice_worker_token)
    committed_input = []
    async def run(db, events, s):
        ensure_active(s)
        if req.modality == "voice" and not s["consent"].get("audio_processing"):
            raise HTTPException(403, "Audio processing consent required")
        text = req.text.strip()
        if not text: raise HTTPException(422, "Message is empty")
        if req.correction_of:
            old = next((e for e in events if e["event_id"] == req.correction_of and e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected")), None)
            if not old: raise HTTPException(422, "Correction must identify a participant utterance in this session")
            if any(item["event_type"] == "participant.utterance.corrected" and item["payload"]["correction_of"] == req.correction_of for item in events):
                raise HTTPException(409, "This utterance is already corrected; edit its latest correction")
            _skip_active_component(events, sid, s)
        # Origin is inferred from the preceding visible interaction, not accepted from the client.
        previous = next((item for item in reversed(events) if item["event_type"] in ("participant.utterance.final", "participant.utterance.corrected", "assistant.question.approved", "card.selected")), None)
        origin = "user_correction" if req.correction_of else "user_spontaneous"
        if not req.correction_of and previous and previous["event_type"] == "assistant.question.approved" and (previous["payload"]["action"].get("trigger_type") or previous["schema_version"] == "0.1"):
            origin = "neutral_probe"
        elif not req.correction_of and previous and previous["event_type"] == "card.selected" and previous["payload"].get("choice"):
            if previous["payload"]["choice"] == "其他": origin = "open_addition"
            elif previous["payload"]["choice"] not in ("不确定", "拒答"): origin = "aided_recognition"
        exposure = previous["payload"].get("exposure_id") if previous and previous["event_type"] == "card.selected" and not req.correction_of else None
        if not exposure and s["active_card_id"]:
            exposure = next((card.get("exposure_id") for card in s["cards"] if card["card_id"] == s["active_card_id"]), None)
            if exposure and not req.correction_of:
                origin = "aided_recognition"
        e = append(events, sid, "participant.utterance.corrected" if req.correction_of else "participant.utterance.final", {"text": text, "prompt_origin": origin, **({"exposure_id": exposure, "origin_uncertainty": "exposure_does_not_prove_influence"} if exposure else {}), **({"correction_of": req.correction_of} if req.correction_of else {})}, "participant", req.modality)
        if app.state.interview_policy == "local_policy":
            committed_input.append(e)
            if text.strip("。！! ") in ("结束访谈", "结束", "我想结束", "不想继续", "我不想继续", "今天就到这里吧"):
                append(events, sid, "session.ended", {"reason": "participant_request"}, "participant", req.modality)
            return
        # Literal participant text is never model-completed. Refusals/unknown remain raw events.
        import re
        leading_clause = re.split(r"[，,；;。]", text, maxsplit=1)[0].strip()
        substantive_boundary = len(leading_clause) >= 3 and not is_control_text(leading_clause) and leading_clause != text
        if not is_control_text(text) or substantive_boundary:
            # A literal causal explanation remains unverified even when the
            # participant confirms that these are precisely their own words.
            import re
            causal = any(word in text for word in ("因为", "由于", "导致", "造成", "引起", "从而", "原因", "所以")) or bool(re.search(r"\b(because|caused?|due to|therefore)\b", text, re.I))
            claim = {"schema_version": "0.1", "claim_id": uid(), "session_id": sid, "text": text, "claim_origin": "participant_report", "claim_status": "proposed", "evidence_level": "L2_hypothesis" if causal else "L1_supported_claim", "evidence_event_ids": [e["event_id"]], "source_knowledge_ids": [], "review_event_ids": [], "unsupported_assumptions": ["参与者提出的原因解释尚未核验；确认仅表示忠于其自述。"] if causal else [], "created_at": utc(), "model_run_id": None}
            append(events, sid, "claim.proposed", {"claim": claim}, "system")
        # A correction rolls back to this turn and generates a response to the revised statement
        if req.correction_of:
            action = NextAction(action_type="ask", reason="受访者修改了上一轮回答", question=f"收到您的修改。关于“{text[:25]}”，您可以再多展开聊聊具体细节吗？", knowledge_ids=[], evidence_gap="核实修改内容", trigger_type="T1_PLATEAU").model_dump()
            append(events, sid, "assistant.question.approved", {"stage": s["stage"], "action": action}, "assistant", "text")
            return
        # Explicit end is a participant decision; never require the completion of a card.
        if text.strip("。！! ") in ("结束访谈", "结束", "我想结束", "不想继续", "我不想继续", "今天就到这里吧"):
            append(events, sid, "session.ended", {"reason": "participant_request"}, "participant", req.modality)
            return
        if s["handoff"]:
            return
        # Only an explicit request to record an unclear location invokes the limited T2 path.
        if "准确记录" in text and any(x in text for x in ("位置", "部位", "哪里")) and any(x in text for x in ("请", "帮我", "能帮")) and not any(x in text for x in ("不想", "不要", "不需要提示", "不愿意", "拒绝", "跳过")):
            action = NextAction(action_type="ask", reason="参与者请求澄清位置", question="为了避免记错位置，您可以直接描述参照和所指位置；不确定或不想说也可以跳过。", knowledge_ids=[], evidence_gap="位置参照未确定", trigger_type="T2_CANONICAL_INPUT", ui_variant="semantic_review").model_dump()
            rows = (await db.scalars(select(Knowledge).where(Knowledge.active == True))).all()  # noqa: E712
            terms = set(text.lower().split()) | {text[i:i+2].lower() for i in range(len(text)-1)}
            allowed = [r.body for r in rows if r.body["source_type"] in ("device_verified", "field_context", "interview_method") and r.body["verification_status"].lower() in ("verified", "approved", "human_verified") and r.body["version"] == s["study"]["kb_version"] and any(t and t in r.body["content"].lower() for t in terms)][:5]
            metadata = [{k: item[k] for k in ("source_id", "source_uri", "page_or_section", "source_type", "version", "retrieved_at", "confidence", "verification_status")} for item in allowed]
            append(events, sid, "kb.retrieved", {"stage": s["stage"], "sources": metadata, "retrieval": "keyword"}, "system")
            action, failure, provider_run = await approved_action(text, "canonical_location", s["consent"], "参与者请求澄清位置", allowed, expected_action=action)
            if failure:
                append(events, sid, "system.error", {"component": "llm", "code": failure, "fallback": "neutral_question", "run_id": provider_run["run_id"] if provider_run else None}, "system")
            append(events, sid, "interview.decision", {"decision": "T2_CANONICAL_INPUT", "cited_event_ids": [e["event_id"]], "reason": "explicit_request_for_location_precision", "input_contract_result": "unresolved"}, "system")
            append(events, sid, "assistant.question.approved", {"stage": s["stage"], "action": action, "provider_run": provider_run}, "assistant", "text")
            return
        if any(x in text for x in ("不要提示", "不要卡片", "不需要提示", "不想说", "不愿意", "拒绝", "跳过", "不知道", "不记得", "记不清")):
            append(events, sid, "interview.decision", {"decision": "NO_INTERVENTION", "cited_event_ids": [e["event_id"]], "reason": "participant_boundary", "uncertainty": "not_inferred"}, "system")
            return
        plateau = any(x in text for x in ("暂时想到这些", "差不多就是这些", "暂时就这些", "想不出更多")) and any(x in text for x in ("可以继续问", "可以再问", "愿意继续", "继续问"))
        already_offered = any((item["event_type"] == "card.shown" and item["payload"].get("ui_variant") == "user_topic_revisit") or (item["event_type"] in ("participant.utterance.final", "participant.utterance.corrected") and any(term in item["payload"]["text"] for term in ("不要提示", "不要卡片", "不需要提示"))) for item in events)
        if plateau and not already_offered and offer_topics(events, sid, "T1_PLATEAU"):
            append(events, sid, "interview.decision", {"decision": "T1_PLATEAU", "cited_event_ids": [e["event_id"]], "reason": "explicit_pause_and_willingness", "uncertainty": "not_inferred"}, "system")
            return
        append(events, sid, "interview.decision", {"decision": "NO_INTERVENTION", "cited_event_ids": [e["event_id"]], "reason": "continue_listening", "uncertainty": "not_inferred"}, "system")
    result = await mutate(sid, authorization, req, "message", run)
    if committed_input and result["status"] == "active" and not result["handoff"]:
        return await respond_committed(sid, authorization, committed_input[0])
    return result


@app.post("/api/sessions/{sid}/voice/interruption")
async def voice_interruption(sid: str, req: Interruption, authorization: str | None = Header(None), x_voice_worker_token: str | None = Header(None)):
    voice_worker(x_voice_worker_token)
    async def run(db, events, s):
        ensure_active(s)
        if not s["consent"].get("audio_processing"): raise HTTPException(403, "Audio processing consent required")
        if s["action_id"] != req.action_id: raise HTTPException(409, "Action is unavailable or already interrupted")
        action = next((e for e in events if e["event_id"] == req.action_id and e["event_type"] == "assistant.question.approved"), None)
        if not action: raise HTTPException(404, "Approved action not found")
        if req.playback_known and req.played_characters + req.unplayed_characters != len(action["payload"]["action"]["question"]):
            raise HTTPException(422, "Playback counts must partition the approved question")
        append(events, sid, "assistant.speech.interrupted", req.model_dump(exclude={"idempotency_key"}), "participant", "voice")
    return await mutate(sid, authorization, req, "voice.interruption", run)


@app.post("/api/sessions/{sid}/control")
async def control(sid: str, req: Control, authorization: str | None = Header(None)):
    committed_input = []
    async def run(db, events, s):
        if req.action == "pause":
            ensure_active(s); append(events, sid, "session.paused", {}, "participant")
        elif req.action == "resume":
            if s["status"] != "paused" or not s["consent"]["accepted"]: raise HTTPException(409, "Session is not paused")
            append(events, sid, "session.resumed", {}, "participant")
        elif req.action == "end":
            if s["status"] == "ended": raise HTTPException(409, "Session ended")
            append(events, sid, "session.ended", {}, "participant")
        elif req.action == "request_aids":
            ensure_active(s)
            if s["handoff"]: raise HTTPException(409, "Researcher handoff is active")
            if not any(e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected") for e in events): raise HTTPException(409, "Open recall comes first")
            if s["active_card_id"]: raise HTTPException(409, "An aid is already active")
            e = append(events, sid, "card.selected", {"control": "request_aids", "stage": s["stage"]}, "participant", "card")
            if app.state.interview_policy == "local_policy":
                committed_input.append(e)
                return
            if not offer_topics(events, sid, "T1_PLATEAU", requested_by="participant"):
                action = NextAction(action_type="ask", reason="参与者主动请求辅助", question="您可以从任何想说的地方开始，也可以直接跳过。", knowledge_ids=[], evidence_gap="参与者自主选择", trigger_type="T1_PLATEAU").model_dump()
                append(events, sid, "assistant.question.approved", {"stage": s["stage"], "action": action}, "assistant", "text")
        else:
            ensure_active(s)
            if s["handoff"]: raise HTTPException(409, "Researcher handoff is active")
            _skip_active_component(events, sid, s)
            active_card = next((card for card in s["cards"] if card["card_id"] == s["active_card_id"]), None)
            e = append(events, sid, "card.selected", {"control": "skip", "stage": s["stage"], "card_id": s["active_card_id"], "exposure_id": active_card.get("exposure_id") if active_card else None, "trigger_type": active_card.get("trigger_type") if active_card else None, "text": "（受访者点击了跳过本轮，对当前话题不感兴趣，请开启一个全新的话题进行提问）"}, "participant", "card")
            if app.state.interview_policy == "local_policy":
                committed_input.append(e)
                return
            action = NextAction(action_type="ask", reason="受访者跳过本轮话题", question="好的，那我们换一个话题。关于这台设备，您还有哪些其他印象深刻的使用体验或细节想聊聊吗？", knowledge_ids=[], evidence_gap="切换新话题", trigger_type="T1_PLATEAU").model_dump()
            append(events, sid, "assistant.question.approved", {"stage": s["stage"], "action": action}, "assistant", "text")
    result = await mutate(sid, authorization, req, "control", run)
    if committed_input:
        return await respond_committed(sid, authorization, committed_input[0])
    return result


@app.post("/api/sessions/{sid}/cards/select")
async def select_card(sid: str, req: CardSelection, authorization: str | None = Header(None)):
    committed_input = []
    async def run(db, events, s):
        ensure_active(s)
        if s["handoff"] or s["active_card_id"] != req.card_id: raise HTTPException(409, "Card selection is unavailable")
        card = s["cards"][-1] if s["cards"] and s["cards"][-1]["card_id"] == req.card_id else None
        if not card or req.choice not in card["choices"]: raise HTTPException(422, "Choice must belong to a shown card")
        if any(e["event_type"] == "card.selected" and e["payload"].get("card_id") == req.card_id for e in events): raise HTTPException(409, "Card was already selected")
        e = append(events, sid, "card.selected", {"card_id": req.card_id, "choice": req.choice, "stage": card["stage"], "source_knowledge_ids": card["source_knowledge_ids"], "trigger_type": card.get("trigger_type"), "prompt_origin": "aided_recognition", "exposure_id": card.get("exposure_id"), "choice_sources": [item for item in card.get("choice_sources", []) if item["text"] == req.choice]}, "participant", "card")
        if app.state.interview_policy == "local_policy":
            committed_input.append(e)
    result = await mutate(sid, authorization, req, f"card.select:{req.card_id}", run)
    if committed_input:
        return await respond_committed(sid, authorization, committed_input[0])
    return result


@app.post("/api/sessions/{sid}/components/{instance_id}/actions")
async def component_action(sid: str, instance_id: str, req: ComponentAction, authorization: str | None = Header(None)):
    committed_input = []
    async def run(db, events, state):
        ensure_active(state)
        if state["handoff"]:
            raise HTTPException(409, "Researcher handoff is active")
        component = next((c for c in state["components"] if c["component_instance_id"] == instance_id), None)
        if not component or component["component_version"] != req.component_version:
            raise HTTPException(409, "Component instance or version is unavailable")
        actions = component["actions"]
        if req.status == "rendered" and any(a["status"] == "rendered" for a in actions):
            return  # Reconnect/StrictMode does not duplicate an acknowledged render.
        submissions = [a for a in actions if a["status"] == "submitted"]
        latest = submissions[-1] if submissions else None
        if req.supersedes_event_id:
            if not latest or latest["event_id"] != req.supersedes_event_id:
                raise HTTPException(409, "Correction must supersede the latest component submission")
        elif state["active_component_id"] != instance_id:
            raise HTTPException(409, "Component is no longer active")
        corrected = {e["payload"]["correction_of"] for e in events if e["event_type"] == "participant.utterance.corrected"}
        if corrected.intersection(component.get("source_event_ids", [])):
            raise HTTPException(409, "Component source was corrected; request a fresh review")
        if req.status == "submitted":
            if component["component_id"] == "C03":
                raise HTTPException(422, "Use the card selection endpoint for C03")
            if not any(a["status"] == "rendered" for a in actions):
                raise HTTPException(409, "A browser render acknowledgement is required")
        payload = {"component_instance_id": instance_id, "decision_id": component["decision_id"],
            "component_id": component["component_id"], "component_version": req.component_version,
            "status": req.status, "source_event_ids": component.get("source_event_ids", [])}
        if component.get("candidate_claim_id"):
            payload["candidate_claim_id"] = component["candidate_claim_id"]
        if req.status == "submitted" and component["component_id"] == "C06":
            if req.review_status is None or req.text is None or not req.text.strip() or req.data is not None:
                raise HTTPException(422, "Semantic review requires text and review_status")
            payload.update(data={"review_status": req.review_status, "text": req.text.strip()},
                input_contract_result="confirmed_intent" if req.review_status == "confirmed" else "rejected" if req.review_status == "rejected" else "unresolved")
            if req.supersedes_event_id:
                payload["supersedes_event_id"] = req.supersedes_event_id
            if component.get("candidate_claim_id") and req.text.strip() == component.get("candidate_text"):
                append(events, sid, "claim.reviewed", {"claim_id": component["candidate_claim_id"],
                    "status": req.review_status, "text": req.text.strip()}, "participant", "card")
            elif component.get("candidate_claim_id") and latest and latest.get("data", {}).get("review_status") == "confirmed" and latest.get("data", {}).get("text") == component.get("candidate_text"):
                append(events, sid, "claim.reviewed", {"claim_id": component["candidate_claim_id"],
                    "status": "uncertain", "text": component["candidate_text"]}, "participant", "card")
        if req.status == "submitted" and component["component_id"] != "C06":
            from .component_contracts import validate_data, contract_result
            if req.data is None or req.text is not None or req.review_status is not None:
                raise HTTPException(422, "Structured component data required")
            try:
                await asyncio.to_thread(validate_data, component["component_id"], req.data, component.get("config", {}), state, lambda asset: asset_duration(asset, MEDIA))
            except MediaProbeUnavailable as exc:
                raise HTTPException(503, str(exc)) from exc
            except Exception:
                raise HTTPException(422, "Invalid component data") from None
            payload.update(data=req.data, input_contract_result=contract_result(component["component_id"], req.data))
            if req.supersedes_event_id:
                payload["supersedes_event_id"] = req.supersedes_event_id
        event = append(events, sid, "component.action", payload, "participant", "card")
        if req.status != "rendered" and app.state.interview_policy == "local_policy":
            committed_input.append(event)
    result = await mutate(sid, authorization, req, f"component.action:{instance_id}", run)
    if committed_input:
        result = await respond_committed(sid, authorization, committed_input[0])
        if committed_input[0]["payload"]["component_id"] == "C12":
            async def finish(db, events, state):
                if state["status"] != "ended":
                    append(events, sid, "session.ended", {"reason": "participant_summary"}, "participant", "card")
            result = await mutate(sid, authorization, Request(idempotency_key="finish:" + committed_input[0]["event_id"]), "component.finish", finish)
    return result


@app.post("/api/sessions/{sid}/claims/{claim_id}/review")
async def review(sid: str, claim_id: str, req: Review, authorization: str | None = Header(None)):
    async def run(db, events, s):
        if not s["consent"]["accepted"]: raise HTTPException(409, "Consent required")
        claim = next((c for c in s["claims"] if c["claim_id"] == claim_id), None)
        if not claim: raise HTTPException(404, "Claim not found")
        if claim["claim_origin"] != "participant_report": raise HTTPException(403, "Only participant claims can be reviewed here")
        if claim.get("notes") == "源原文已更正，此命题失效。": raise HTTPException(409, "Corrected source invalidated claim")
        cited = [e for e in events if e["event_id"] in claim["evidence_event_ids"] and e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected")]
        # Substrings can drop negation or qualifiers and change the meaning.
        # Revisions must go through an independently recorded correction event.
        if claim_id.startswith("curator:"):
            if claim.get("quarantined") or (req.text is not None and req.text != claim["text"]):
                raise HTTPException(422, "Candidate edits require a source correction")
        elif not cited or (req.text and not any(req.text == e["payload"]["text"] for e in cited)):
            raise HTTPException(422, "Claim must be grounded in an unmodified cited participant utterance")
        append(events, sid, "claim.reviewed", {"claim_id": claim_id, "status": req.status, "text": req.text}, "participant", "text")
    return await mutate(sid, authorization, req, f"review:{claim_id}", run)


@app.post("/api/sessions/{sid}/media/upload")
async def upload_media(sid: str, file: UploadFile = File(...), idempotency_key: str = Form(...), recording: bool = Form(False), authorization: str | None = Header(None)):
    content_type = (file.content_type or "").split(";")[0]
    allowed = {"audio/mpeg", "audio/wav", "audio/webm", "audio/ogg", "audio/mp4", "video/mp4", "video/webm", "video/ogg"}
    if content_type not in allowed:
        raise HTTPException(415, "Unsupported media type")
    data = await file.read(50 * 1024 * 1024 + 1)
    if not data or len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "Media must be at most 50 MiB")
    scope = "audio_storage" if content_type.startswith("audio/") else "image_upload"
    class MediaRequest(Request):
        content_hash: str
        content_type: str
        recording: bool
    req = MediaRequest(idempotency_key=idempotency_key, content_hash=hashlib.sha256(data).hexdigest(), content_type=content_type, recording=recording)
    written = []
    async def run(db, events, state):
        if not recording:
            ensure_active(state)
        elif not content_type.startswith("audio/"):
            raise HTTPException(415, "Recording must be audio")
        elif not state["consent"].get("accepted"):
            raise HTTPException(403, "Research consent required")
        if not state["consent"].get(scope):
            raise HTTPException(403, "Media storage consent required")
        asset_id = uid()
        path = MEDIA / asset_id
        path.write_bytes(data)
        written.append(path)
        try:
            metadata = await asyncio.to_thread(probe_media, path, content_type)
        except MediaProbeUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except MediaProbeError as exc:
            raise HTTPException(415, str(exc)) from exc
        append(events, sid, "media.uploaded", {"asset_id": asset_id, "content_type": content_type, "consent_scope": scope, "session_recording": recording, **metadata}, "participant", "system")
    try:
        return await mutate(sid, authorization, req, "media.upload", run)
    except Exception:
        for path in written: path.unlink(missing_ok=True)
        raise


@app.get("/api/sessions/{sid}/media/{asset_id}")
async def media_file(sid: str, asset_id: str, authorization: str | None = Header(None)):
    async with Session() as db:
        await auth(db, sid, authorization)
        state = snapshot(sid, await get_events(db, sid))
        asset = next((a for a in state["media"] if a["asset_id"] == asset_id), None)
        if not asset or not state["consent"].get("accepted") or not state["consent"].get(asset["consent_scope"]) or not (MEDIA / asset_id).is_file():
            raise HTTPException(404, "Media not found")
        return FileResponse(MEDIA / asset_id, media_type=asset["content_type"], headers={"Cache-Control": "private, no-store"})


@app.delete("/api/sessions/{sid}/media/{asset_id}")
async def delete_media(sid: str, asset_id: str, authorization: str | None = Header(None)):
    async def run(db, events, state):
        if not any(a["asset_id"] == asset_id for a in state["media"]):
            raise HTTPException(404, "Media not found")
        (MEDIA / asset_id).unlink(missing_ok=True)
        await forget_sources(db, [sid])
        append(events, sid, "media.deleted", {"asset_id": asset_id}, "participant")
    return await mutate(sid, authorization, Request(idempotency_key="delete-media:" + asset_id), "media.delete", run)


@app.post("/api/sessions/{sid}/images/upload")
async def upload(sid: str, file: UploadFile = File(...), idempotency_key: str = Form(...), authorization: str | None = Header(None)):
    from io import BytesIO
    from PIL import Image, ImageOps, UnidentifiedImageError
    data = await file.read(5 * 1024 * 1024 + 1)
    if not data or len(data) > 5 * 1024 * 1024: raise HTTPException(413, "Image must be at most 5 MiB")
    try:
        with Image.open(BytesIO(data)) as im:
            fmt, width, height = im.format, im.width, im.height
            if fmt not in ("PNG", "JPEG", "WEBP") or width * height > 20_000_000:
                raise HTTPException(415, "Unsupported image or dimensions")
            im.verify()
        with Image.open(BytesIO(data)) as im:
            normalized = ImageOps.exif_transpose(im)
            width, height = normalized.size
            normalized.info.clear()
            output = BytesIO()
            normalized.save(output, format=fmt)
            stored_data = output.getvalue()
            if len(stored_data) > 5 * 1024 * 1024: raise HTTPException(413, "Normalized image exceeds size limit")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise HTTPException(415, "Invalid image")
    class ImageRequest(Request):
        content_hash: str
    req = ImageRequest(idempotency_key=idempotency_key, content_hash=hashlib.sha256(data).hexdigest())
    written = []
    async def run(db, events, s):
        ensure_active(s)
        if not s["consent"]["image_upload"]: raise HTTPException(403, "Image upload consent required")
        asset_id = uid()
        path = IMAGES / asset_id
        path.write_bytes(stored_data)
        written.append(path)
        append(events, sid, "image.uploaded", {"asset_id": asset_id, "filename": "image", "content_type": {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[fmt], "width": width, "height": height, "orientation": "normalized"}, "participant", "image")
    try:
        return await mutate(sid, authorization, req, "image.upload", run)
    except Exception:
        for path in written: path.unlink(missing_ok=True)
        raise


@app.get("/api/sessions/{sid}/images/{asset_id}")
async def image_file(sid: str, asset_id: str, authorization: str | None = Header(None)):
    async with Session() as db:
        await auth(db, sid, authorization)
        image = next((i for i in snapshot(sid, await get_events(db, sid))["images"] if i["asset_id"] == asset_id), None)
        if not image or not (IMAGES / asset_id).is_file(): raise HTTPException(404, "Image not found")
        return FileResponse(IMAGES / asset_id, media_type=image["content_type"])


@app.delete("/api/sessions/{sid}/images/{asset_id}")
async def delete_image(sid: str, asset_id: str, authorization: str | None = Header(None)):
    # Deterministic key makes repeated deletion safe.
    req = Request(idempotency_key="delete-image:" + asset_id)
    async def run(db, events, s):
        if not any(i["asset_id"] == asset_id for i in s["images"]): raise HTTPException(404, "Image not found")
        await forget_sources(db, [sid])
        path = IMAGES / asset_id
        path.unlink(missing_ok=True)
        # Remove the image's description and metadata from the ledger and cached write responses.
        from sqlalchemy import update
        image_event_ids = {e["event_id"] for e in events if e["event_type"] in ("image.uploaded", "image.reference") and e["payload"].get("asset_id") == asset_id}
        for e in events:
            if e["event_type"] in ("image.uploaded", "image.reference") and e["payload"].get("asset_id") == asset_id:
                e["payload"] = {"asset_id": asset_id, "deleted": True}
                await db.execute(update(Event).where(Event.id == e["event_id"]).values(body=e))
            elif e["event_type"] == "claim.proposed" and image_event_ids.intersection(e["payload"]["claim"]["evidence_event_ids"]):
                claim = dict(e["payload"]["claim"])
                claim.update(text="图片相关派生记录已删除", evidence_event_ids=[], unsupported_assumptions=[], notes="图片已删除")
                e["payload"] = {"claim": claim}
                await db.execute(update(Event).where(Event.id == e["event_id"]).values(body=e))
        redacted = snapshot(sid, events)
        await db.execute(update(Dedup).where(Dedup.session_id == sid).values(result=redacted))
        append(events, sid, "image.reference", {"asset_id": asset_id, "deleted": True}, "participant", "image")
    return await mutate(sid, authorization, req, "image.delete", run)


@app.post("/api/sessions/{sid}/images/{asset_id}/reference")
async def image_reference(sid: str, asset_id: str, req: Reference, authorization: str | None = Header(None)):
    async def run(db, events, s):
        ensure_active(s)
        if not any(i["asset_id"] == asset_id for i in s["images"]): raise HTTPException(404, "Image not found")
        append(events, sid, "image.reference", {"asset_id": asset_id, **req.model_dump(exclude={"idempotency_key"})}, "participant", "image")
    return await mutate(sid, authorization, req, f"image.reference:{asset_id}", run)


def report(s):
    return {"session_id": s["session_id"], "session_kind": s["events"][0]["session_kind"] if s["events"] else s["study"]["session_kind"], "limitations": "受访者自述和确认不等于客观事实；pilot 不用于推断交互机制的因果效果。", "claims": s["claims"], "events": s["events"], "versions": s["versions"], "status": s["status"]}


def render_report(s, fmt):
    result = report(s)
    if fmt == "json": return result
    if fmt != "markdown": raise HTTPException(422, "Format must be json or markdown")
    lines = ["# 访谈记录", "", f"会话：{s['session_id']}", "", result["limitations"]]
    for level, heading in (("L1_supported_claim", "L1 受访者自述"), ("L2_hypothesis", "L2 未验证假设"), ("L3_insight", "L3 研究者洞察")):
        lines.extend(["", f"## {heading}", ""])
        for c in (claim for claim in s["claims"] if claim.get("evidence_level") == level):
            sources = ", ".join(c["evidence_event_ids"]) or "无：纯假设"
            assumptions = "；未验证假设：" + "、".join(c.get("unsupported_assumptions", [])) if c.get("unsupported_assumptions") else ""
            lines.append(f"- [{c['claim_status']}] {c['text']}（来源事件：{sources}{assumptions}）")
            lines.append(f"  ID: {c['claim_id']}; review: {', '.join(c.get('review_event_ids', []))}; revision: {', '.join(c.get('revision_event_ids', []))}")
    lines.extend(["", "## 事件时间线", ""])
    for e in s["events"]: lines.append(f"- {e['occurred_at']} `{e['event_id']}` {e['event_type']}：{json.dumps(e['payload'], ensure_ascii=False)}")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown")


@app.get("/api/sessions/{sid}/report")
async def participant_report(sid: str, format: str = "json", authorization: str | None = Header(None)):
    async with Session() as db:
        row = await auth(db, sid, authorization)
        return render_report(participant_view(await evidence_snapshot(db, sid, await get_events(db, sid), row.study or STUDY)), format)


@app.delete("/api/sessions/{sid}")
async def delete_session(sid: str, authorization: str | None = Header(None)):
    from sqlalchemy import delete
    async with locks.setdefault(sid, asyncio.Lock()), Session() as db:
        row = await auth(db, sid, authorization)
        s = snapshot(sid, await get_events(db, sid))
        await forget_sources(db, [sid])
        for image in s["images"]: (IMAGES / image["asset_id"]).unlink(missing_ok=True)
        for asset in s["media"]: (MEDIA / asset["asset_id"]).unlink(missing_ok=True)
        db.add(DeletionAudit(id=uid(), deleted_at=utc(), event_count=len(s["events"]), image_count=len(s["images"])))
        await db.execute(delete(Event).where(Event.session_id == sid))
        await db.execute(delete(Dedup).where(Dedup.session_id == sid))
        from .api_trace import forget
        await forget(db, sid)
        pid = (row.study or {}).get("participant_id")
        p = await db.get(Participant, pid) if pid else None
        if p is None:
            p = await db.scalar(select(Participant).where(Participant.used_session_id == sid))
        if p and p.status == "active" and (p.used_session_id in (None, sid)):
            p.status = "unused"
            p.used_session_id = None
            p.updated_at = utc()
        await db.delete(row)
        await db.commit()
    scheduler = getattr(app.state, "planner_scheduler", None)
    if scheduler is not None:
        await scheduler.forget_session(sid)
    return {"deleted": True}


async def owned_interviews(db, admin_id, session_ids=None):
    query = select(Interview).order_by(Interview.created_at, Interview.id)
    if session_ids is not None:
        query = query.where(Interview.id.in_(session_ids))
    rows = (await db.scalars(query)).all()
    participants = (await db.scalars(select(Participant))).all()
    by_id = {p.id: p for p in participants}
    by_session = {p.used_session_id: p for p in participants if p.used_session_id}
    result = []
    for row in rows:
        study = dict(row.study or STUDY)
        participant = by_id.get(study.get("participant_id"))
        previous_owner = participant.admin_id if participant else None
        linked = by_session.get(row.id)
        owner = (row.study or {}).get("admin_id") or previous_owner or (linked.admin_id if linked else None)
        if admin_id and owner != admin_id:
            continue
        if participant and not study.get("participant_name"):
            study["participant_name"] = participant.name
        result.append((row, study))
    return result


@app.get("/api/research/sessions")
async def research_sessions(summary: bool = False, authorization: str | None = Header(None)):
    from .topic_analysis import eligibility, topic_title
    auth_data = researcher(authorization)
    async with Session() as db:
        sessions = []
        for row, study in await owned_interviews(db, auth_data.get("admin_id")):
            events = await get_events(db, row.id)
            if summary:
                s = snapshot(row.id, events, study)
                sessions.append({
                    "session_id": row.id, "created_at": row.created_at,
                    "status": s["status"], "stage": s["stage"],
                    "access_restricted": not s["consent"]["accepted"],
                    "analysis_unavailable_reason": eligibility(s),
                    "study": {**{key: study.get(key) for key in ("participant_id", "participant_name")},
                              "title": topic_title(study)},
                })
                continue
            s = await evidence_snapshot(db, row.id, events, study)
            if not s["consent"]["accepted"]:
                s = {**s, "events": [], "claims": [], "images": [], "cards": [], "components": [], "active_component_id": None, "next_action": None, "action_id": None, "access_restricted": True}
            sessions.append(s)
        return {"sessions": sessions}


@app.get("/api/research/sessions/{sid}")
async def research_session(sid: str, authorization: str | None = Header(None)):
    auth_data = researcher(authorization)
    async with Session() as db:
        row = await db.get(Interview, sid)
        if not row: raise HTTPException(404, "Session not found")
        await check_session_admin_access(db, row, auth_data)
        s = await evidence_snapshot(db, sid, await get_events(db, sid), row.study or STUDY)
        ensure_research_consent(s)
        return s


@app.post("/api/research/sessions/{sid}/semantic-proposal")
async def semantic_proposal(sid: str, req: SemanticReview, authorization: str | None = Header(None)):
    """Generate an ephemeral, unapproved candidate without blocking session writes."""
    from .semantic_bridge import taxonomy_modules
    auth_data = researcher(authorization)
    try:
        adapter, assistant = taxonomy_modules()
    except (ImportError, RuntimeError, OSError):
        raise HTTPException(503, "Semantic prototype unavailable") from None
    lock = locks.setdefault(sid, asyncio.Lock())

    async def current(db):
        row = await db.get(Interview, sid)
        if not row:
            raise HTTPException(404, "Session not found")
        await check_session_admin_access(db, row, auth_data)
        state = snapshot(sid, await get_events(db, sid), row.study or STUDY)
        ensure_research_consent(state)
        ensure_active(state)
        if state['handoff']:
            raise HTTPException(409, "Researcher handoff is active")
        if not state['consent'].get('third_party_model'):
            raise HTTPException(403, "Third-party model consent is absent")
        return state

    async with lock, Session() as db:
        state = await current(db)
        try:
            data, trace, binding = adapter.bind_proposal_context(state, req.participant_event_id,
                                                                  req.followups_used, req.followups_limit)
        except ValueError:
            raise HTTPException(409, "Participant turn is unavailable or superseded") from None
    try:
        result = await app.state.semantic_provider.propose(data)
        proposal = result['proposal']
        assistant.validate_output({key: proposal[key] for key in ('labels', 'action', 'utterance')})
        adapter.to_platform_candidate(result, data['participant_response'])
    except Exception:
        # Do not reveal provider responses, participant input, credentials, or exception text.
        raise HTTPException(503, "Semantic proposal unavailable") from None
    async with lock, Session() as db:
        r_auth = researcher(authorization)
        row = await db.get(Interview, sid)
        if not row:
            raise HTTPException(404, "Session not found")
        await check_session_admin_access(db, row, r_auth)
        state = await current(db)
        try:
            adapter.recheck_proposal_context(state, binding, req.followups_used, req.followups_limit)
        except ValueError:
            raise HTTPException(409, "Participant context changed during inference") from None
        return {'session_id': sid, 'participant_event_id': req.participant_event_id,
                'study_id': state['study_id'], 'taxonomy_version': result.get('taxonomy_version'),
                'candidate_status': 'unapproved', 'delivered': False, 'proposal': proposal,
                'context_state': 'current_at_recheck', 'turn_boundary_evidence': trace['turn_boundary_evidence'],
                'history_event_ids': trace['history_event_ids'],
                'followups_used': req.followups_used, 'followups_limit': req.followups_limit,
                'run': {key: result.get(key) for key in ('model', 'mocked', 'temperature', 'usage',
                        'prompt_sha256', 'implementation_sha256', 'system_fingerprint', 'attempts')}}


@app.get("/api/research/sessions/{sid}/report")
async def research_report(sid: str, format: str = "json", authorization: str | None = Header(None)):
    auth_data = researcher(authorization)
    async with Session() as db:
        row = await db.get(Interview, sid)
        if not row: raise HTTPException(404, "Session not found")
        await check_session_admin_access(db, row, auth_data)
        s = await evidence_snapshot(db, sid, await get_events(db, sid), row.study or STUDY)
        ensure_research_consent(s)
        return render_report(s, format)


@app.post("/api/research/sessions/{sid}/handoff")
async def handoff(sid: str, req: Handoff, authorization: str | None = Header(None)):
    async def run(db, events, s):
        ensure_active(s)
        append(events, sid, "session.handoff", {"active": req.active, "message": req.message}, "researcher", "text")
    return await mutate(sid, authorization, req, "handoff", run, researcher_auth=True)


@app.put("/api/research/study")
async def update_study(req: StudyConfig, authorization: str | None = Header(None)):
    researcher(authorization)
    async with Session() as db:
        row = await db.get(Settings, "study")
        if row: row.value = req.model_dump(exclude_none=True)
        else: db.add(Settings(key="study", value=req.model_dump(exclude_none=True)))
        await db.commit()
    return req.model_dump(exclude_none=True)


@app.post("/api/research/sessions/{sid}/claims")
async def research_claim(sid: str, req: ResearchClaim, authorization: str | None = Header(None)):
    async def run(db, events, s):
        corrected_ids = {e["payload"]["correction_of"] for e in events if e["event_type"] == "participant.utterance.corrected"}
        available = {e["event_id"] for e in events if e["actor"] == "participant" and e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected", "card.selected", "image.reference") and e["event_id"] not in corrected_ids and not e["payload"].get("deleted")}
        if len(set(req.evidence_event_ids)) != len(req.evidence_event_ids) or not set(req.evidence_event_ids) <= available: raise HTTPException(422, "Evidence must refer to participant events in this session")
        assumptions = list(req.unsupported_assumptions)
        if not req.evidence_event_ids: assumptions.append("无本会话证据支持：纯假设")
        claim = {"schema_version": "0.1", "claim_id": uid(), "session_id": sid, "text": req.text, "claim_origin": "researcher_interpretation", "claim_status": "proposed", "evidence_level": req.evidence_level, "evidence_event_ids": req.evidence_event_ids, "source_knowledge_ids": [], "review_event_ids": [], "unsupported_assumptions": assumptions, "created_at": utc(), "model_run_id": None}
        append(events, sid, "claim.proposed", {"claim": claim}, "researcher")
    return await mutate(sid, authorization, req, "research.claim", run, researcher_auth=True)


@app.get("/api/research/themes")
async def themes(authorization: str | None = Header(None)):
    auth_data = researcher(authorization)
    async with Session() as db:
        rows = (await db.scalars(select(Interview))).all()
        admin_id = auth_data.get("admin_id")
        if admin_id:
            participants = (await db.scalars(select(Participant))).all()
            p_by_id = {p.id: p.admin_id for p in participants}
            p_by_session = {p.used_session_id: p.admin_id for p in participants if p.used_session_id}
            rows = [
                row for row in rows
                if ((row.study or {}).get("admin_id") or p_by_id.get((row.study or {}).get("participant_id")) or p_by_session.get(row.id)) == admin_id
            ]
        grouped = {}
        for row in rows:
            s = await evidence_snapshot(db, row.id, await get_events(db, row.id), row.study or STUDY)
            if not s["consent"]["accepted"]:
                continue
            for claim in s["claims"]:
                if claim["claim_origin"] == "participant_report" and claim["claim_status"] == "confirmed" and claim["evidence_level"] == "L1_supported_claim":
                    grouped.setdefault(claim["text"], []).append({"session_id": row.id, "claim_id": claim["claim_id"], "evidence_event_ids": claim["evidence_event_ids"]})
        return {"method": "exact_text_grouping", "limitations": "仅按已确认自述的相同文本分组，不作语义聚类或市场比例推断；反例、适用范围和验证建议需研究者复核。", "themes": [{"text": text, "evidence": evidence, "counterexamples": [], "scope": "未评估", "next_validation": "待研究者填写"} for text, evidence in grouped.items()]}


@app.get("/api/research/external-knowledge")
async def external_knowledge(authorization: str | None = Header(None)):
    researcher(authorization)
    provider = getattr(app.state, "knowledge_provider", None)
    if provider is None:
        return {"available": False, "description": None}
    try:
        description = await asyncio.to_thread(provider.describe)
        return {"available": description is not None, "description": description}
    except Exception:
        raise HTTPException(503, "External knowledge provider unavailable") from None


@app.post("/api/research/external-knowledge/search")
async def external_knowledge_search(req: Search, authorization: str | None = Header(None)):
    researcher(authorization)
    provider = getattr(app.state, "knowledge_provider", None)
    if provider is None:
        raise HTTPException(503, "External knowledge provider unavailable")
    try:
        items = await asyncio.to_thread(provider.retrieve, req.query, purpose="research", limit=20)
        return {"items": items}
    except Exception:
        raise HTTPException(503, "External knowledge provider unavailable") from None


@app.get("/api/research/external-knowledge/resources/{name}")
async def external_knowledge_resource(name: str, authorization: str | None = Header(None)):
    researcher(authorization)
    provider = getattr(app.state, "knowledge_provider", None)
    if provider is None:
        raise HTTPException(503, "External knowledge provider unavailable")
    try:
        return {"name": name, "data": await asyncio.to_thread(provider.resource, name)}
    except KeyError:
        raise HTTPException(404, "Resource not found") from None
    except Exception:
        raise HTTPException(503, "External knowledge provider unavailable") from None


@app.get("/api/research/knowledge")
async def knowledge_list(authorization: str | None = Header(None)):
    researcher(authorization)
    async with Session() as db:
        rows = (await db.scalars(select(Knowledge))).all()
        return {"items": [{**r.body, "active": r.active} for r in rows]}


@app.post("/api/research/knowledge")
async def knowledge_create(req: KnowledgeInput, authorization: str | None = Header(None)):
    researcher(authorization)
    if req.source_type in ("session_evidence", "cross_session_insights"):
        raise HTTPException(422, "Private session evidence cannot be added to the public knowledge index")
    async with Session() as db:
        if await db.get(Knowledge, req.source_id): raise HTTPException(409, "Source ID already exists")
        body = {**req.model_dump(), "retrieved_at": utc()}
        db.add(Knowledge(id=req.source_id, body=body, active=True))
        await db.commit()
        return {**body, "active": True}


@app.delete("/api/research/knowledge/{source_id}")
async def knowledge_disable(source_id: str, authorization: str | None = Header(None)):
    researcher(authorization)
    async with Session() as db:
        row = await db.get(Knowledge, source_id)
        if not row: raise HTTPException(404, "Knowledge source not found")
        row.active = False
        await db.commit()
        return {"source_id": source_id, "active": False}


@app.post("/api/research/knowledge/search")
async def knowledge_search(req: Search, authorization: str | None = Header(None)):
    researcher(authorization)
    async with Session() as db:
        rows = (await db.scalars(select(Knowledge).where(Knowledge.active == True))).all()  # noqa: E712
        terms = req.query.lower().split()
        items = [r.body for r in rows if (req.stage not in ("unprompted_recall", "event_probing") or r.body["source_type"] != "market_hypotheses") and (not terms or any(t in r.body["content"].lower() for t in terms))]
        return {"items": items, "stage": req.stage, "retrieval": "keyword"}


from .recording import register_recording_routes
register_recording_routes(app, sys.modules[__name__])
from .topic_report_store import REPORT_CONSENT_FIELDS, forget_sources
from .topic_analysis import register_topic_analysis_routes
register_topic_analysis_routes(app, sys.modules[__name__])
from .session_control import register_routes as register_session_control_routes
register_session_control_routes(app, sys.modules[__name__])
from .recovery import register_recovery_route
register_recovery_route(app, sys.modules[__name__])
