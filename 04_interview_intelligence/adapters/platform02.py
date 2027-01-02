"""Read committed 02 events, using its auth, connection factory and session lock.

No import of the platform app, new engine, event writes, HTTP hop or replica.
The caller injects the *actual* 02 dependencies after its commit succeeds.
"""
from contextlib import asynccontextmanager

from sqlalchemy import select

from ..contracts.knowledge import knowledge_identity
from ..contracts.models import ContextError, PlatformEvent, Safety, Snapshot, checked


def committed_snapshot(session_id, rows, *, available_tools=()):
    """Internal normalization after authentication; fixtures may call it explicitly."""
    by_id, by_seq = {}, {}
    for row in rows:
        event = checked(PlatformEvent, row)
        if event.session_id != session_id:
            raise ContextError("Cross-session event in committed read")
        if event.event_id in by_id:
            if by_id[event.event_id] != event:
                raise ContextError("Conflicting duplicate event")
            continue
        if event.sequence_no in by_seq:
            raise ContextError("Conflicting event sequence")
        by_id[event.event_id] = event
        by_seq[event.sequence_no] = event
    events = tuple(by_seq[key] for key in sorted(by_seq))
    # 02 currently assigns contiguous sequence_no. Gaps indicate an incomplete read.
    if [e.sequence_no for e in events] != list(range(1, len(events) + 1)):
        raise ContextError("Committed event range is incomplete")
    consent, status, handoff = {}, "awaiting_consent", False
    for event in events:
        p, t = event.payload, event.event_type
        if t == "consent.recorded":
            consent = p
            if status != "ended":
                if p.get("accepted") is not True:
                    status = "awaiting_consent"
                elif status != "paused":
                    status = "active"
        elif t == "session.ended":
            status = "ended"
        elif t == "session.paused" and status != "ended":
            status = "paused"
        elif t == "session.resumed" and status != "ended":
            status = "active"
        elif t == "session.handoff":
            handoff = p.get("active") is True
    safety = Safety(
        accepted=consent.get("accepted") is True,
        active=status == "active" and not handoff,
        third_party_model=consent.get("third_party_model") is True,
        image_upload=consent.get("image_upload") is True,
        audio_storage=consent.get("audio_storage") is True,
        available_tools=tuple(available_tools),
    )
    return Snapshot(session_id=session_id, events=events, safety=safety)


class Platform02Reader:
    def __init__(self, session_factory, event_model, authenticate, session_lock, *, retrieval_client=None, strategy_store=None, retrieval_resolver=None):
        self.session_factory = session_factory
        self.event_model = event_model
        self.authenticate = authenticate
        self.session_lock = session_lock
        self.retrieval_client = retrieval_client
        self.strategy_store = strategy_store
        self.retrieval_resolver = retrieval_resolver

    async def knowledge_for_session(self, session_id):
        """Resolve the host's frozen session binding; never mutate shared clients."""
        if self.retrieval_resolver is not None:
            return await self.retrieval_resolver(session_id)
        return self.retrieval_client

    async def buildLocalContext(self, session_id, through_event_seq, authorization, *, available_tools=(), **options):
        """Authorized in-process entry point matching the PRD's session/N contract."""
        from ..context_evidence.context_builder import buildLocalContext
        async with self.authorized_transaction(session_id, authorization, available_tools=available_tools) as (snapshot, db):
            provider = await self.knowledge_for_session(session_id)
            if self.strategy_store is not None and "strategy_candidate" not in options:
                identity = knowledge_identity(provider)
                options["strategy_candidate"] = (await self.strategy_store.candidate(
                    db, session_id, knowledge_identity=identity) if identity is not None else None)
            if self.strategy_store is not None and "curator_candidate" not in options:
                options["curator_candidate"] = await self.strategy_store.curator_history(db, session_id)
            return buildLocalContext(snapshot, through_event_seq, retrieval_client=provider, **options)

    async def fetch_evidence_detail(self, session_id, authorization, *, available_tools=(),
                                    event_id=None, claim_id=None, external_model=True):
        """02's tool executor calls this only after its current whitelist check."""
        from ..context_evidence.evidence_query import fetch_evidence_detail
        async with self.authorized_transaction(session_id, authorization, available_tools=available_tools) as (snapshot, db):
            curator_candidate = (await self.strategy_store.curator_history(db, session_id)
                                 if self.strategy_store is not None else None)
            return fetch_evidence_detail(snapshot, event_id=event_id, claim_id=claim_id,
                                         external_model=external_model, curator_candidate=curator_candidate)

    @asynccontextmanager
    async def authorized_snapshot(self, session_id, authorization, *, available_tools=()):
        async with self.authorized_transaction(session_id, authorization, available_tools=available_tools) as (snapshot, _db):
            yield snapshot

    @asynccontextmanager
    async def authorized_transaction(self, session_id, authorization, *, available_tools=()):
        """Keep authorization/read/use within 02's existing single-worker lock.

        Do not acquire this while already holding 02's non-reentrant mutate lock.
        Model dispatch/tool execution still needs 02's own last-moment auth check.
        """
        async with self.session_lock(session_id), self.session_factory() as db:
            authenticated = await self.authenticate(db, session_id, authorization)
            event = self.event_model
            rows = (await db.scalars(select(event).where(
                event.session_id == session_id).order_by(event.sequence_no))).all()
            bodies = []
            for row in rows:
                if (row.body.get("event_id") != row.id
                        or row.body.get("session_id") != row.session_id
                        or row.body.get("sequence_no") != row.sequence_no):
                    raise ContextError("Stored event identity mismatch")
                bodies.append(row.body)
            snapshot = committed_snapshot(session_id, bodies, available_tools=available_tools)
            study = getattr(authenticated, "study", None) or {}
            study_context = {key: value for key, value in {
                "topic": study.get("title"), "purpose": study.get("purpose")}.items() if isinstance(value, str)}
            guide = study.get("interview_guide")
            if isinstance(guide, str) and guide.strip():
                study_context["interview_guide"] = guide
            snapshot = snapshot.model_copy(update={"study_context": study_context})
            yield snapshot, db
