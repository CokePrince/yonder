"""Real sibling FastAPI + temporary SQLite; every utterance/image is synthetic.

This tests the adapter against actual 02 code, not a mock implementation of 02.
It does not wire 02's live interview loop, call 01's model or claim a real interview.
"""
import asyncio
import importlib
import io
import json
from pathlib import Path
import sys
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from PIL import Image
import pytest

from interview_intelligence import buildLocalContext
from interview_intelligence.adapters.platform02 import Platform02Reader
from interview_intelligence.context_evidence.evidence_query import fetch_evidence_detail
from interview_intelligence.contracts import EvidenceUnavailable, SafetyError


@pytest.fixture(scope="module")
def platform(tmp_path_factory):
    root = Path(__file__).resolve().parents[3] / "02_interview_platform"
    if not (root / "backend/app/main.py").exists():
        pytest.skip("Actual sibling 02 backend is unavailable")
    if "backend.app.main" in sys.modules:
        pytest.fail("Run 04 integration tests separately from the 02 suite for database isolation")
    directory = tmp_path_factory.mktemp("synthetic-02-integration")
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(root))
        for key, value in {
            "DATA_DIR": str(directory),
            "DATABASE_URL": "sqlite+aiosqlite:///" + (directory / "synthetic.db").as_posix(),
            "SESSION_SECRET": "synthetic-04-integration-secret",
            "RESEARCHER_TOKEN": "synthetic-04-researcher-token",
            "LLM_PROVIDER": "mock",
            "INTERVIEW_POLICY": "legacy",
        }.items():
            patch.setenv(key, value)
        api = importlib.import_module("backend.app.main")
        reader = Platform02Reader(api.Session, api.Event, api.auth,
                                  lambda sid: api.locks.setdefault(sid, asyncio.Lock()))
        with TestClient(api.app) as client:
            yield api, client, reader


@pytest.fixture
def session(platform):
    api, client, reader = platform
    created = client.post("/api/sessions", json={"idempotency_key": str(uuid4())})
    assert created.status_code == 200, created.text
    body = created.json()
    sid = body["session_id"]
    prefix, token = f"/api/sessions/{sid}", "Bearer " + body["token"]
    headers = {"Authorization": token}
    consent = client.post(prefix + "/consent", headers=headers, json={
        "idempotency_key": str(uuid4()), "accepted": True,
        "third_party_model": True, "image_upload": True,
    })
    assert consent.status_code == 200, consent.text
    yield sid, prefix, token, headers
    assert client.delete(prefix, headers=headers).status_code == 200


def post(client, session, suffix, **kwargs):
    response = client.post(session[1] + suffix, headers=session[3],
                           json={"idempotency_key": str(uuid4()), **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def read_context(platform, session, through):
    _, client, reader = platform
    async def work():
        return await reader.buildLocalContext(session[0], through, session[2], available_tools=("fetch_evidence_detail",))
    return client.portal.call(work)


def test_it01_actual_committed_read_and_01_schema(platform, session, local_policy_schema):
    _, client, _ = platform
    state = post(client, session, "/messages", text="合成数据：机器似乎移了一下。")
    current = next(e for e in state["events"] if e["event_type"] == "participant.utterance.final")
    through = current["sequence_no"]
    result = read_context(platform, session, through)
    assert result.model_context.current_input.event_id == current["event_id"]
    assert current["event_id"] not in [t.event_id for t in result.model_context.recent_dialogue]
    assert result.metadata.committed_head_seq >= through
    Draft202012Validator(local_policy_schema).validate(result.for_model())
    before = client.get(session[1] + "/events", headers=session[3]).json()
    assert read_context(platform, session, through) == result
    assert client.get(session[1] + "/events", headers=session[3]).json() == before


def test_actual_local_policy_accepts_generated_context(platform, session):
    _, client, _ = platform
    root = Path(__file__).resolve().parents[3] / "01_local_policy/src"
    if not (root / "local_policy/policy.py").exists():
        pytest.skip("Actual sibling 01 policy is unavailable")
    state = post(client, session, "/messages", text="合成数据：我喜欢这个按钮。")
    current = next(e for e in state["events"] if e["event_type"] == "participant.utterance.final")
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(root))
        policy = importlib.import_module("local_policy.policy")
        result = policy.prepare_context(read_context(platform, session, current["sequence_no"]).for_model())
    assert result["current_input"]["text"] == current["payload"]["text"]
    assert not result["domain_knowledge"]


def test_it03_actual_02_correction_cannot_resurrect_old_claim(platform, session):
    _, client, _ = platform
    state = post(client, session, "/messages", text="合成数据：机器移动了。")
    original = next(e for e in state["events"] if e["event_type"] == "participant.utterance.final")
    head = state["events"][-1]["sequence_no"]
    assert read_context(platform, session, head).model_context.effective_evidence
    corrected = post(client, session, "/messages", text="合成更正：是试管架移动，机器没动。", correction_of=original["event_id"])
    current = next(e for e in corrected["events"] if e["event_type"] == "participant.utterance.corrected")
    result = read_context(platform, session, current["sequence_no"])
    assert not result.model_context.effective_evidence
    assert result.model_context.current_input.supersedes_event_id == original["event_id"]
    assert not read_context(platform, session, head).model_context.effective_evidence


def test_actual_02_card_exposure_then_skip_is_not_submission(platform, session):
    _, client, _ = platform
    post(client, session, "/messages", text="合成数据：按钮容易操作。")
    post(client, session, "/control", action="request_aids")
    state = post(client, session, "/control", action="skip")
    result = read_context(platform, session, state["events"][-1]["sequence_no"])
    assert result.model_context.recent_decisions[-1].outcome == "skipped"
    assert [r.status for r in result.model_context.recent_decisions[-1].execution_receipts] == ["exposed", "skipped"]


def test_it06_actual_02_upload_rejected_after_withdrawal_and_05_hides_media(platform, session):
    _, client, reader = platform
    output = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(output, format="PNG")
    def upload():
        return client.post(session[1] + "/images/upload", headers=session[3],
                           data={"idempotency_key": str(uuid4())},
                           files={"file": ("synthetic.png", output.getvalue(), "image/png")})
    response = upload()
    assert response.status_code == 200, response.text
    state = response.json()
    media = next(e for e in state["events"] if e["event_type"] == "image.uploaded")
    post(client, session, "/consent", accepted=True, third_party_model=True, image_upload=False)
    assert upload().status_code == 403
    view = read_context(platform, session, media["sequence_no"]).for_model()
    assert media["payload"]["asset_id"] not in json.dumps(view)
    async def query():
        return await reader.fetch_evidence_detail(session[0], session[2], available_tools=("fetch_evidence_detail",),
                                                 event_id=media["event_id"])
    with pytest.raises(EvidenceUnavailable):
        client.portal.call(query)


def test_it07_actual_authentication_and_cross_session_query(platform, session):
    _, client, reader = platform
    async def invalid_auth():
        async with reader.authorized_snapshot(session[0], "Bearer synthetic-wrong-token"):
            pytest.fail("Authentication unexpectedly succeeded")
    with pytest.raises(HTTPException) as error:
        client.portal.call(invalid_auth)
    assert error.value.status_code == 404
    state = post(client, session, "/messages", text="合成会话隔离测试。")
    async def query():
        async with reader.authorized_snapshot(session[0], session[2], available_tools=("fetch_evidence_detail",)) as snapshot:
            return fetch_evidence_detail(snapshot, event_id="synthetic-other-session-event")
    with pytest.raises(EvidenceUnavailable):
        client.portal.call(query)
    post(client, session, "/consent", accepted=False)
    with pytest.raises(SafetyError):
        read_context(platform, session, state["events"][-1]["sequence_no"])
