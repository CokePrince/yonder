"""Isolated local database; no real providers or participant data."""
import importlib
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def api_module(tmp_path_factory):
    directory = tmp_path_factory.mktemp("interview-db")
    values = {
        "DATA_DIR": str(directory),
        "DATABASE_URL": f"sqlite+aiosqlite:///{(directory / 'test.db').as_posix()}",
        "RESEARCHER_TOKEN": "synthetic-researcher-token-for-tests-only",
        "SESSION_SECRET": "synthetic-session-secret-for-tests-only",
        "LLM_PROVIDER": "mock",
        "INTERVIEW_POLICY": "legacy",
    }
    previous = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    module = importlib.import_module("backend.app.main")
    yield module
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture(scope="session")
def client(api_module):
    with TestClient(api_module.app) as value:
        yield value


@pytest.fixture
def researcher():
    return {"Authorization": "Bearer synthetic-researcher-token-for-tests-only"}


@pytest.fixture
def participant(client):
    response = client.post("/api/sessions", json={"idempotency_key": str(uuid4())})
    assert response.status_code == 200, response.text
    body = response.json()
    prefix = f"/api/sessions/{body['session_id']}"
    headers = {"Authorization": f"Bearer {body['token']}"}
    yield prefix, headers
    client.delete(prefix, headers=headers)


@pytest.fixture
def consented(client, participant):
    prefix, headers = participant
    response = client.post(prefix + "/consent", headers=headers, json={
        "idempotency_key": str(uuid4()), "accepted": True,
        "audio_processing": False, "audio_storage": False, "image_upload": True,
    })
    assert response.status_code == 200, response.text
    return participant


@pytest.fixture
def semantic_candidates(monkeypatch):
    """Inject synthetic curator output into the real 05 projection for UI unit tests."""
    from interview_intelligence.adapters.platform02 import Platform02Reader
    original = Platform02Reader.buildLocalContext

    async def build(reader, session_id, through_event_seq, authorization, **options):
        async with reader.authorized_snapshot(session_id, authorization) as snapshot:
            sources = [e for e in snapshot.events if e.sequence_no <= through_event_seq
                       and e.event_type in ('participant.utterance.final', 'participant.utterance.corrected')]
        if sources:
            source = sources[-1]
            options['curator_candidate'] = {'schema_version': '0.1', 'session_id': session_id,
                'based_on_event_seq': source.sequence_no,
                'candidate_claims': [{'claim_id': 'synthetic', 'text': '整理后的理解：' + source.payload['text'],
                    'level': 'L1', 'source_event_ids': [source.event_id], 'status': 'proposed'}],
                'topic_summaries': [], 'conflicts': [], 'curator_version': 'evidence-curator-0.1'}
        return await original(reader, session_id, through_event_seq, authorization, **options)

    monkeypatch.setattr(Platform02Reader, 'buildLocalContext', build)
