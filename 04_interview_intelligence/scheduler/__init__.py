"""One durable, per-session serial background planner queue for the monolith."""
import asyncio
from copy import copy
from hashlib import sha256
import json

from sqlalchemy import delete, select, update

from ..contracts.knowledge import knowledge_identity
from ..contracts.models import ContextError, SafetyError, require_access
from ..context_evidence.curator import StaleCurator, validate_curator_candidate
from ..context_evidence.strategy import StaleStrategy, validate_strategy_candidate
from .store import Base, PlannerTask, PublishedCurator, CuratorPublication, PublishedStrategy, StrategyStore, now, upgrade_task_type


def stable_curator_ids(candidate, history):
    """Retain published IDs; namespace reused model IDs by exact content and provenance."""
    def identity(claim):
        return json.dumps([claim['level'], claim['text'], sorted(claim['source_event_ids'])],
                          ensure_ascii=False, separators=(',', ':'))

    by_id, by_content = {}, {}
    for publication in history:
        for claim in publication['candidate_claims']:
            key = identity(claim)
            by_id.setdefault(claim['claim_id'], key)
            by_content.setdefault(key, claim['claim_id'])
    data = candidate.model_dump()
    mapped, claims = {}, []
    for claim in data['candidate_claims']:
        raw_id, key = claim['claim_id'], identity(claim)
        resolved = by_content.get(key)
        if resolved is None:
            resolved = raw_id
            if resolved in by_id and by_id[resolved] != key:
                digest = sha256((candidate.session_id + '\0' + key).encode('utf-8')).hexdigest()
                resolved = raw_id + '~' + digest
            by_id[resolved], by_content[key] = key, resolved
        mapped[raw_id] = resolved
        if not any(item['claim_id'] == resolved for item in claims):
            claims.append({**claim, 'claim_id': resolved, 'model_claim_id': raw_id})
    data['candidate_claims'] = claims
    for conflict in data['conflicts']:
        conflict['claim_ids'] = list(dict.fromkeys(mapped.get(cid, cid) for cid in conflict['claim_ids']))
    return type(candidate).model_validate(data)


def planning_trigger(events):
    """Count unique participant inputs with an actual completed assistant reply."""
    latest_input, completed = None, set()
    triggers = []
    initial_consent = None
    for event in events:
        p, t = event.payload, event.event_type
        if initial_consent is None and t == "consent.recorded" and p.get("accepted") is True:
            initial_consent = event.sequence_no
        if event.actor == "participant" and (
            t in ("participant.utterance.final", "participant.utterance.corrected", "card.selected")
            or t == "component.action" and p.get("status") in ("submitted", "skipped")
        ):
            latest_input = event.event_id
        if t == "assistant.question.approved" and latest_input and latest_input not in completed:
            completed.add(latest_input)
            if len(completed) % 4 == 0:
                triggers.append((event.sequence_no, "four_completed_turns"))
        if t in ("participant.utterance.corrected", "evidence.corrected") or t == "component.action" and p.get("supersedes_event_id"):
            triggers.append((event.sequence_no, "correction"))
        if t == "decision.requested" and isinstance(p.get("control"), dict) and p["control"].get("replan_hint"):
            triggers.append((event.sequence_no, "replan_hint"))
    if initial_consent is not None and latest_input is None:
        triggers.append((initial_consent, "initial_plan"))
    if not triggers:
        return None
    seq = max(t[0] for t in triggers)
    return seq, ",".join(sorted({reason for n, reason in triggers if n == seq}))


def curator_trigger(events):
    """Identify incremental evidence, structured card actions, hints, or revisions."""
    triggers = []
    periodic = planning_trigger(events)
    if periodic and "four_completed_turns" in periodic[1].split(","):
        triggers.append((periodic[0], "four_completed_turns"))
    for event in events:
        p, t = event.payload, event.event_type
        if t == "decision.requested" and isinstance(p.get("control"), dict) and p["control"].get("evidence_hint"):
            triggers.append((event.sequence_no, "evidence_hint"))
        if t in ("card.selected",) or (t == "component.action" and p.get("status") in ("submitted", "skipped")):
            triggers.append((event.sequence_no, "structured_input"))
        if t in ("participant.utterance.corrected", "evidence.corrected") or (t == "component.action" and p.get("supersedes_event_id")):
            triggers.append((event.sequence_no, "correction"))
        if (t == "tool.receipt" and p.get("name") == "session_control" and p.get("status") == "succeeded"
                and (p.get("result") or {}).get("action") == "offer_wrap_up"):
            triggers.append((event.sequence_no, "offer_wrap_up"))
        if t == "session.ended":
            triggers.append((event.sequence_no, "session_ended"))
    if not triggers:
        return None
    seq = max(t[0] for t in triggers)
    return seq, ",".join(sorted({reason for n, reason in triggers if n == seq}))


class TaskScheduler:
    def __init__(self, reader, planner=None, *, curator=None, authorization_for_session,
                 timeout_seconds=20, max_attempts=2):
        if timeout_seconds <= 0 or max_attempts < 1:
            raise ValueError("Invalid planner task limits")
        self.reader = reader
        self.planner = planner
        self.curator = curator
        self.authorization_for_session = authorization_for_session
        self.timeout_seconds, self.max_attempts = timeout_seconds, max_attempts
        self.store = StrategyStore()
        reader.strategy_store = self.store
        self._workers, self._closed = {}, False
        self._completion_tasks = set()

    async def initialize(self, engine):
        async with engine.begin() as connection:
            await upgrade_task_type(connection)
            await connection.run_sync(Base.metadata.create_all)
        async with self.reader.session_factory() as db:
            recover = (await db.scalars(select(PlannerTask).where(
                PlannerTask.status.in_(("queued", "running"))))).all()
            sessions = set()
            for task in recover:
                task.status = "queued" if task.attempts < self.max_attempts else "failed"
                task.error_code = "recovered_after_restart"
                task.updated_at = now()
                if task.status == "queued":
                    sessions.add(task.session_id)
            await db.commit()
        for sid in sessions:
            self._start(sid)

    def _start(self, sid):
        if not self._closed and (sid not in self._workers or self._workers[sid].done()):
            self._workers[sid] = asyncio.create_task(self._worker(sid))
            self._workers[sid].add_done_callback(lambda _task: self._schedule_completion_check(sid))

    def _schedule_completion_check(self, sid):
        if not self._closed:
            task = asyncio.create_task(self._kick_if_pending(sid))
            self._completion_tasks.add(task)
            task.add_done_callback(self._completion_tasks.discard)

    async def _kick_if_pending(self, sid):
        async with self.reader.session_factory() as db:
            pending = await db.scalar(select(PlannerTask.id).where(
                PlannerTask.session_id == sid, PlannerTask.status == "queued").limit(1))
        if pending is not None:
            self._start(sid)

    async def notify_committed(self, session_id, authorization=None, *, task_type=None):
        if self._closed:
            return None
        authorization = authorization or self.authorization_for_session(session_id)
        queued_keys = []
        try:
            async with self.reader.authorized_transaction(session_id, authorization) as (snapshot, db):
                for kind, worker, trigger_for in (
                    ("global_planner", self.planner, planning_trigger),
                    ("evidence_curator", self.curator, curator_trigger),
                ):
                    if worker is None or task_type not in (None, kind):
                        continue
                    require_access(snapshot, external_model=worker.external_model)
                    trigger = trigger_for(snapshot.events)
                    if trigger is None:
                        continue
                    seq, reason = trigger
                    key = sha256(f"{session_id}:{kind}:{seq}".encode()).hexdigest()
                    existing = await db.get(PlannerTask, key)
                    if existing is None:
                        db.add(PlannerTask(id=key, session_id=session_id, task_type=kind,
                            through_event_seq=seq, reason=reason, status="queued",
                            attempts=0, run_metadata={}, updated_at=now()))
                    queued_keys.append(key)
                await db.commit()
        except SafetyError:
            # authorized_transaction releases the host's non-reentrant lock first.
            await self._invalidate(session_id)
            return None

        if queued_keys:
            self._start(session_id)
            return queued_keys[0] if len(queued_keys) == 1 else queued_keys
        return None

    async def schedule_curator(self, session_id, authorization=None, *, force=False, reason="manual"):
        """Explicitly enqueue an evidence curation task (e.g. at interview end or admin request)."""
        if self._closed or self.curator is None:
            return None
        authorization = authorization or self.authorization_for_session(session_id)
        try:
            async with self.reader.authorized_transaction(session_id, authorization) as (snapshot, db):
                require_access(snapshot, external_model=self.curator.external_model)
                seq = snapshot.head
                if not force:
                    trigger = curator_trigger(snapshot.events)
                    if trigger is None:
                        return None
                    seq, reason = trigger
                key = sha256(f"{session_id}:evidence_curator:{seq}".encode()).hexdigest()
                existing = await db.get(PlannerTask, key)
                if existing is None:
                    db.add(PlannerTask(id=key, session_id=session_id, task_type="evidence_curator",
                        through_event_seq=seq, reason=reason, status="queued",
                        attempts=0, run_metadata={}, updated_at=now()))
                    await db.commit()
                elif existing.status != "queued":
                    return key
        except SafetyError:
            await self._invalidate(session_id)
            return None
        self._start(session_id)
        return key

    async def _invalidate(self, session_id):
        async with self.reader.session_lock(session_id), self.reader.session_factory() as db:
            # Re-read under the host lock: the session may have ended or paused
            # while a model call was in flight. Those states stop work but do not
            # revoke consent or erase the already published interview evidence.
            from ..adapters.platform02 import committed_snapshot
            event = self.reader.event_model
            rows = (await db.scalars(select(event).where(event.session_id == session_id)
                                     .order_by(event.sequence_no))).all()
            snapshot = committed_snapshot(session_id, [row.body for row in rows])
            third_party_revoked = (not snapshot.safety.third_party_model and any(
                item.event_type == "consent.recorded" and item.payload.get("third_party_model") is True
                for item in snapshot.events))
            preserve = snapshot.safety.accepted and not snapshot.safety.active and not third_party_revoked
            if not preserve:
                row = await db.get(PublishedStrategy, session_id)
                if row is not None:
                    await db.delete(row)
                crow = await db.get(PublishedCurator, session_id)
                if crow is not None:
                    await db.delete(crow)
                await db.execute(delete(CuratorPublication).where(CuratorPublication.session_id == session_id))
            await db.execute(update(PlannerTask).where(PlannerTask.session_id == session_id,
                PlannerTask.status.in_(("queued", "running"))).values(
                    status="cancelled", error_code="authorization_or_session_inactive", updated_at=now()))
            await db.commit()

    async def forget_session(self, session_id):
        """Host calls after deleting L0; no bearer or private strategy survives."""
        worker = self._workers.get(session_id)
        if worker is not None and not worker.done():
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        async with self.reader.session_lock(session_id), self.reader.session_factory() as db:
            await self.store.delete_session(db, session_id)
            await db.commit()

    async def close(self):
        self._closed = True
        for worker in self._workers.values():
            worker.cancel()
        await asyncio.gather(*self._workers.values(), return_exceptions=True)
        # Completion callbacks also open database sessions. Let those sessions
        # finish before the host disposes its engine or deletes test sessions.
        await asyncio.gather(*self._completion_tasks, return_exceptions=True)

    async def wait_idle(self, session_id):
        """Test/admin drain only; the real-time response never awaits this."""
        worker = self._workers.get(session_id)
        if worker is not None:
            await asyncio.shield(worker)

    async def _finish(self, key, status, error_code=None, metadata=None):
        async with self.reader.session_factory() as db:
            task = await db.get(PlannerTask, key)
            if task is not None and task.status not in ("cancelled", "succeeded"):
                task.status, task.error_code, task.updated_at = status, error_code, now()
                if metadata is not None:
                    task.run_metadata = metadata
                await db.commit()

    async def _worker(self, sid):
        try:
            while not self._closed:
                async with self.reader.session_factory() as db:
                    task = await db.scalar(select(PlannerTask).where(
                        PlannerTask.session_id == sid, PlannerTask.status == "queued"
                    ).order_by(PlannerTask.through_event_seq.desc()).limit(1))
                    if task is None:
                        return
                    key = task.id
                    task_type = getattr(task, "task_type", "global_planner")
                    await db.execute(update(PlannerTask).where(
                        PlannerTask.session_id == sid,
                        PlannerTask.task_type == task_type,
                        PlannerTask.status == "queued",
                        PlannerTask.id != key
                    ).values(status="cancelled", error_code="coalesced_newer_trigger", updated_at=now()))
                    await db.commit()
                await self._execute(key, sid)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Internal auth failure (e.g. a deleted host session) cannot leave a
            # usable publication. Never persist private exception strings.
            await self._invalidate(sid)

    async def _execute(self, key, sid):
        auth = self.authorization_for_session(sid)
        for _attempt in range(self.max_attempts):
            try:
                async with self.reader.authorized_transaction(sid, auth) as (snapshot, db):
                    task = await db.get(PlannerTask, key)
                    if task is None or task.status == "cancelled":
                        return
                    task_type = getattr(task, "task_type", "global_planner")
                    is_curator = (task_type == "evidence_curator")
                    worker = self.curator if is_curator else self.planner
                    if worker is None:
                        task.status, task.error_code, task.updated_at = "failed", f"no_{task_type}_worker", now()
                        await db.commit()
                        return
                    # A private worker view keeps simultaneous topics isolated while
                    # sharing the transport and scheduler. No per-turn global switch.
                    worker = copy(worker)
                    worker.retrieval_client = await self.reader.knowledge_for_session(sid)
                    from ..context_evidence.curator.curator import project_curated_claims
                    publications = await self.store.curator_history(db, sid)
                    snapshot = snapshot.model_copy(update={"evidence_context": project_curated_claims(
                        snapshot, publications, external_model=worker.external_model)})
                    require_access(snapshot, external_model=worker.external_model)
                    if task.attempts >= self.max_attempts:
                        task.status, task.error_code, task.updated_at = "failed", "attempt_limit", now()
                        await db.commit()
                        return
                    task.status, task.updated_at = "running", now()
                    task.attempts += 1
                    await db.commit()

                # Lock released during synchronous model network I/O
                if is_curator:
                    run = asyncio.create_task(asyncio.to_thread(
                        worker.curate_with_metadata, snapshot))
                else:
                    run = asyncio.create_task(asyncio.to_thread(
                        worker.plan_with_metadata, snapshot))

                try:
                    result = await asyncio.wait_for(asyncio.shield(run), self.timeout_seconds)
                except TimeoutError:
                    await self._finish(key, "failed", "evidence_curator_timeout" if is_curator else "planner_timeout")
                    # A synchronous HTTP thread cannot be forcibly interrupted.
                    # Discard its result and retain session serialization until
                    # the transport's own bounded timeout releases the call.
                    await asyncio.gather(run, return_exceptions=True)
                    return

                async with self.reader.authorized_transaction(sid, auth) as (latest, db):
                    task = await db.get(PlannerTask, key)
                    if task is None or task.status == "cancelled":
                        return
                    if is_curator:
                        current = await self.store.curator_candidate(db, sid)
                        candidate = validate_curator_candidate(
                            result.candidate, latest, current_candidate=current, external_model=self.curator.external_model)
                        history = await self.store.curator_history(db, sid)
                        candidate = stable_curator_ids(candidate, history)
                        row = await db.get(PublishedCurator, sid)
                        # Backfill the one publication retained by pre-history versions.
                        if row is not None and await db.get(CuratorPublication, row.task_id) is None:
                            db.add(CuratorPublication(task_id=row.task_id, session_id=sid, body=row.body, published_at=row.published_at))
                        db.add(CuratorPublication(task_id=key, session_id=sid, body=candidate.model_dump(), published_at=now()))
                        if row is None:
                            db.add(PublishedCurator(session_id=sid, task_id=key,
                                body=candidate.model_dump(), published_at=now()))
                        else:
                            row.body, row.task_id, row.published_at = candidate.model_dump(), key, now()
                        task.status, task.error_code = "succeeded", None
                        task.run_metadata, task.updated_at = result.metadata, now()
                        await db.commit()
                    else:
                        identity = knowledge_identity(worker.retrieval_client)
                        current = (await self.store.candidate(db, sid, knowledge_identity=identity)
                                   if identity is not None else None)
                        candidate = validate_strategy_candidate(result.candidate, latest,
                            current_candidate=current, external_model=self.planner.external_model)
                        row = await db.get(PublishedStrategy, sid)
                        if row is None:
                            db.add(PublishedStrategy(session_id=sid, task_id=key,
                                body=candidate.model_dump(), published_at=now()))
                        else:
                            row.body, row.task_id, row.published_at = candidate.model_dump(), key, now()
                        task.status, task.error_code = "succeeded", None
                        task.run_metadata, task.updated_at = {**result.metadata, "knowledge_identity": identity}, now()
                        await db.commit()
                return
            except (StaleStrategy, StaleCurator):
                await self._finish(key, "stale", "dependency_revised")
                return
            except SafetyError:
                await self._invalidate(sid)
                return
            except (ContextError, ValueError, OSError, RuntimeError):
                await self._finish(key, "queued", f"{task_type}_or_schema_failure")
        await self._finish(key, "failed", "attempt_limit")
