"""Curator worker and background lifecycle tests."""
import asyncio
import json

import pytest
from sqlalchemy import Integer, JSON, String, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.pool import StaticPool

from interview_intelligence.adapters.platform02 import Platform02Reader
from interview_intelligence.context_evidence.curator import CURATOR_VERSION, EvidenceCurator
from interview_intelligence.contracts import SafetyError
from interview_intelligence.scheduler import TaskScheduler, curator_trigger
from interview_intelligence.scheduler.store import Base, PlannerTask, PublishedCurator, PublishedStrategy


def test_reused_model_ids_are_stable_and_keep_existing_identity():
    from interview_intelligence.contracts.models import CuratorCandidate
    from interview_intelligence.scheduler import stable_curator_ids

    def candidate(raw_id, text, sources):
        return CuratorCandidate(session_id='session', based_on_event_seq=2, curator_version='test',
            candidate_claims=[{'claim_id': raw_id, 'text': text, 'level': 'L1', 'source_event_ids': sources}])

    first = stable_curator_ids(candidate('c1', 'first', ['e1']), [])
    second = stable_curator_ids(candidate('c1', 'second', ['e2']), [first.model_dump()])
    history = [first.model_dump(), second.model_dump()]
    repeated = stable_curator_ids(candidate('c1', 'second', ['e2']), history)
    renumbered = stable_curator_ids(candidate('c7', 'first', ['e1']), history)
    assert first.candidate_claims[0].claim_id == 'c1'
    assert second.candidate_claims[0].claim_id.startswith('c1~')
    assert repeated.candidate_claims[0].claim_id == second.candidate_claims[0].claim_id
    assert renumbered.candidate_claims[0].claim_id == 'c1'
    assert renumbered.candidate_claims[0].model_claim_id == 'c7'


class SyntheticEvent(Base):
    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    sequence_no: Mapped[int] = mapped_column(Integer)
    body: Mapped[dict] = mapped_column(JSON)


async def synthetic_auth(db, session_id, authorization):
    if authorization != "Bearer valid-token":
        raise SafetyError("Unauthorized session")


def make_curator_transport(session_id):
    def transport(body):
        snapshot = json.loads(body["messages"][1]["content"])["snapshot"]
        sources = [e["event_id"] for e in snapshot["timeline"] if e["event_type"] == "participant.utterance.final"]
        candidate = {
            "schema_version": "0.1",
            "session_id": snapshot["session_id"],
            "based_on_event_seq": snapshot["based_on_event_seq"],
            "candidate_claims": [
                {
                    "claim_id": "curated-claim-1",
                    "text": "参与者报告旋钮旋转顺畅。",
                    "level": "L1",
                    "source_event_ids": sources[-1:],
                    "status": "proposed",
                }
            ],
            "topic_summaries": [
                {
                    "topic": "旋钮操作",
                    "summary": "受访者讲述了旋钮顺畅的体验",
                    "source_event_ids": sources[-1:],
                }
            ],
            "conflicts": [],
            "curator_version": CURATOR_VERSION,
        }
        return {
            "model": "mock-curator-model",
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(candidate)}}],
        }
    return transport


@pytest.mark.anyio
async def test_curator_worker_lifecycle(tmp_path):
    db_path = tmp_path / "curator_lifecycle.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    locks = {}

    def session_lock(sid):
        return locks.setdefault(sid, asyncio.Lock())

    reader = Platform02Reader(session_factory, SyntheticEvent, synthetic_auth, session_lock)
    curator = EvidenceCurator("mock-curator-model", make_curator_transport("test-session"))
    scheduler = TaskScheduler(
        reader,
        curator=curator,
        authorization_for_session=lambda sid: "Bearer valid-token",
        timeout_seconds=5,
    )

    # 1. Initialize DB tables
    await scheduler.initialize(engine)

    # 2. Seed committed L0 events
    sid = "test-session"
    async with session_factory() as db:
        events = [
            SyntheticEvent(
                id="e1", session_id=sid, sequence_no=1,
                body={"schema_version": "0.2", "event_id": "e1", "session_id": sid, "sequence_no": 1,
                      "event_type": "consent.recorded", "actor": "participant", "modality": "text",
                      "payload": {"accepted": True, "third_party_model": True, "image_upload": True}},
            ),
            SyntheticEvent(
                id="e2", session_id=sid, sequence_no=2,
                body={"schema_version": "0.2", "event_id": "e2", "session_id": sid, "sequence_no": 2,
                      "event_type": "participant.utterance.final", "actor": "participant", "modality": "text",
                      "payload": {"text": "旋钮旋转顺畅。"}},
            ),
            SyntheticEvent(
                id="e3", session_id=sid, sequence_no=3,
                body={"schema_version": "0.2", "event_id": "e3", "session_id": sid, "sequence_no": 3,
                      "event_type": "decision.requested", "actor": "system", "modality": "system",
                      "payload": {"decision_id": "d1", "trigger_event_ids": ["e2"],
                                  "requested_tool_calls": [], "control": {"evidence_hint": True}}},
            ),
        ]
        db.add_all(events)
        await db.commit()

    # 3. Trigger curator notification and await background worker execution
    task_key = await scheduler.notify_committed(sid)
    assert task_key is not None
    await scheduler.wait_idle(sid)

    # 4. Verify task success in DB
    async with session_factory() as db:
        task = await db.get(PlannerTask, task_key)
        assert task is not None
        assert task.status == "succeeded"
        assert task.task_type == "evidence_curator"
        assert task.error_code is None
        assert task.run_metadata["model"] == "mock-curator-model"
        assert task.run_metadata["usage"] == {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}

        curation = await scheduler.store.curator_candidate(db, sid)
        assert curation is not None
        assert curation["session_id"] == sid
        assert curation["candidate_claims"][0]["claim_id"] == "curated-claim-1"
        assert curation["candidate_claims"][0]["level"] == "L1"
        assert curation["candidate_claims"][0]["source_event_ids"] == ["e2"]
        assert curation["topic_summaries"][0]["topic"] == "旋钮操作"

    # 5. Verify restart recovery
    context = await reader.buildLocalContext(sid, 3, "Bearer valid-token")
    assert context.model_context.effective_evidence[0]["claim_id"] == "curator:curated-claim-1"
    assert context.model_context.effective_evidence[0]["status"] == "proposed"
    assert not (await reader.buildLocalContext(sid, 2, "Bearer valid-token")).model_context.effective_evidence
    detail = await reader.fetch_evidence_detail(sid, "Bearer valid-token",
        available_tools=("fetch_evidence_detail",), claim_id="curator:curated-claim-1")
    assert detail["source_event_ids"] == ["e2"] and detail["historical"] is False

    # A real model commonly reuses c1-style IDs for a different later claim.
    # The old ID and review survive, and the next publication still succeeds.
    async with session_factory() as db:
        for seq, eid, typ, actor, payload in [
            (4, 'e4', 'claim.reviewed', 'participant', {'claim_id': 'curator:curated-claim-1', 'status': 'confirmed'}),
            (5, 'e5', 'participant.utterance.final', 'participant', {'text': 'Another experience.'}),
            (6, 'e6', 'decision.requested', 'system', {'decision_id': 'd2', 'trigger_event_ids': ['e5'],
                 'requested_tool_calls': [], 'control': {'evidence_hint': True}}),
        ]:
            db.add(SyntheticEvent(id=eid, session_id=sid, sequence_no=seq,
                body={'schema_version': '0.2', 'event_id': eid, 'session_id': sid, 'sequence_no': seq,
                      'event_type': typ, 'actor': actor, 'modality': 'text', 'payload': payload}))
        await db.commit()
    second_key = await scheduler.notify_committed(sid)
    await scheduler.wait_idle(sid)
    async with session_factory() as db:
        assert (await db.get(PlannerTask, second_key)).status == 'succeeded'
        later = await scheduler.store.curator_candidate(db, sid)
        new_claim = later['candidate_claims'][0]
        assert new_claim['claim_id'].startswith('curated-claim-1~')
        assert new_claim['model_claim_id'] == 'curated-claim-1'
        assert len(await scheduler.store.curator_history(db, sid)) == 2
    context = await reader.buildLocalContext(sid, 6, 'Bearer valid-token')
    evidence = {claim['claim_id']: claim for claim in context.model_context.effective_evidence}
    assert evidence['curator:curated-claim-1']['status'] == 'confirmed'
    assert evidence['curator:' + new_claim['claim_id']]['source_event_ids'] == ['e5']

    # Ending stops model work but preserves current publications and review history.
    async with session_factory() as db:
        db.add(PublishedStrategy(session_id=sid, task_id='strategy-test', body={}, published_at='2026-01-01'))
        db.add(SyntheticEvent(id='e7', session_id=sid, sequence_no=7,
            body={'schema_version': '0.2', 'event_id': 'e7', 'session_id': sid, 'sequence_no': 7,
                  'event_type': 'session.ended', 'actor': 'participant', 'modality': 'text', 'payload': {}}))
        await db.commit()
    assert await scheduler.notify_committed(sid) is None
    # Exercise the same cleanup path for an in-flight worker reaching the ended session.
    await scheduler._invalidate(sid)
    async with session_factory() as db:
        assert await db.get(PublishedCurator, sid) is not None
        assert await db.get(PublishedStrategy, sid) is not None
        history = await scheduler.store.curator_history(db, sid)
        assert len(history) == 2
        from interview_intelligence.adapters.platform02 import committed_snapshot
        from interview_intelligence.context_evidence.curator.curator import project_curator_history
        rows = (await db.scalars(select(SyntheticEvent).where(SyntheticEvent.session_id == sid)
                                 .order_by(SyntheticEvent.sequence_no))).all()
        claims = project_curator_history(committed_snapshot(sid, [row.body for row in rows]), history)
        assert next(c for c in claims if c['claim_id'] == 'curator:curated-claim-1')['status'] == 'confirmed'

    async with session_factory() as db:
        stalled_task = PlannerTask(
            id="stalled-task-key", session_id=sid, task_type="evidence_curator",
            through_event_seq=3, reason="manual", status="running", attempts=0,
            run_metadata={}, updated_at="2026-11-06T00:00:00Z",
        )
        db.add(stalled_task)
        await db.commit()

    await scheduler.initialize(engine)
    async with session_factory() as db:
        recovered = await db.get(PlannerTask, "stalled-task-key")
        assert recovered.status == "queued"
        assert recovered.error_code == "recovered_after_restart"

    # 6. Withdrawal still clears publications even after a normal end.
    async with session_factory() as db:
        db.add(SyntheticEvent(id='e8', session_id=sid, sequence_no=8,
            body={'schema_version': '0.2', 'event_id': 'e8', 'session_id': sid, 'sequence_no': 8,
                  'event_type': 'consent.recorded', 'actor': 'participant', 'modality': 'text',
                  'payload': {'accepted': True, 'third_party_model': False, 'image_upload': False}}))
        await db.commit()
    await scheduler._invalidate(sid)
    async with session_factory() as db:
        assert (await scheduler.store.curator_candidate(db, sid)) is None
        assert (await scheduler.store.curator_history(db, sid)) == []
        assert await db.get(PublishedStrategy, sid) is None
        tasks = (await db.scalars(select(PlannerTask).where(PlannerTask.session_id == sid))).all()
        for t in tasks:
            if t.status in ("queued", "running"):
                assert t.status == "cancelled"

    async with session_factory() as db:
        db.add(SyntheticEvent(id='e9', session_id=sid, sequence_no=9,
            body={'schema_version': '0.2', 'event_id': 'e9', 'session_id': sid, 'sequence_no': 9,
                  'event_type': 'consent.recorded', 'actor': 'participant', 'modality': 'text',
                  'payload': {'accepted': False, 'third_party_model': False, 'image_upload': False}}))
        await db.commit()
    await scheduler._invalidate(sid)

    # 7. Verify forget_session cleanup
    await scheduler.forget_session(sid)
    async with session_factory() as db:
        assert (await db.scalars(select(PlannerTask).where(PlannerTask.session_id == sid))).all() == []
        assert (await db.get(PublishedCurator, sid)) is None

    # Cleanup
    await scheduler.close()
    await engine.dispose()
