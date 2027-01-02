import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select


def test_inactivity_timeout_basic(client, api_module):
    # 1. Create a session
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4())})
    assert resp.status_code == 200
    sid = resp.json()["session_id"]
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Verify initially active
    resp = client.get(f"/api/sessions/{sid}", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] in ("awaiting_consent", "active")
    assert data["lifecycle"] != "ENDED"

    # 2. Test inactivity helper directly with simulated future time (3601s later)
    now_future = datetime.now(timezone.utc) + timedelta(seconds=3605)
    async def run_check():
        return await api_module.terminate_inactive_session(sid, timeout_seconds=3600, now_dt=now_future)

    terminated = asyncio.run(run_check())
    assert terminated is True

    # 3. GET session now reflects ended status
    resp = client.get(f"/api/sessions/{sid}", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ended"

    # Verify session.ended event recorded with reason inactivity_timeout
    events_resp = client.get(f"/api/sessions/{sid}/events", headers=headers)
    assert events_resp.status_code == 200
    events = events_resp.json()["events"]
    ended_event = next((e for e in events if e["event_type"] == "session.ended"), None)
    assert ended_event is not None
    assert ended_event["payload"]["reason"] == "inactivity_timeout"
    assert ended_event["payload"]["timeout_seconds"] == 3600

    # 4. Attempting to send message to ended session returns 409
    resp = client.post(f"/api/sessions/{sid}/messages", headers=headers, json={
        "idempotency_key": str(uuid4()),
        "text": "测试超时后发言",
    })
    assert resp.status_code == 409
    assert "Session" in resp.json()["detail"]


def test_inactivity_release_participant_unused(client, api_module):
    # Admin login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    admin_headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # Generate 1 participant code
    resp = client.post("/api/admin/participants/generate", json={"count": 1}, headers=admin_headers)
    code = resp.json()["codes"][0]

    # Participant creates session -> participant status becomes 'active'
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4()), "participant_id": code})
    assert resp.status_code == 200
    sid = resp.json()["session_id"]
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Verify admin sees participant as active (occupied)
    resp = client.get("/api/admin/participants", headers=admin_headers)
    item = next(p for p in resp.json()["items"] if p["id"] == code)
    assert item["status"] == "active"
    assert item["used_session_id"] == sid

    # Attempting to delete active participant fails
    resp = client.delete(f"/api/admin/participants/{code}", headers=admin_headers)
    assert resp.status_code == 400
    assert "正在访谈中" in resp.json()["detail"]

    # Participant is inactive without any utterance for > 3600 seconds
    now_future = datetime.now(timezone.utc) + timedelta(seconds=3610)
    async def run_sweep():
        return await api_module.sweep_inactive_sessions(timeout_seconds=3600, now_dt=now_future)

    terminated_list = asyncio.run(run_sweep())
    assert sid in terminated_list

    # Now check admin list: participant is released back to 'unused', used_session_id is cleared
    resp = client.get("/api/admin/participants", headers=admin_headers)
    item = next(p for p in resp.json()["items"] if p["id"] == code)
    assert item["status"] == "unused"
    assert item["used_session_id"] is None

    # Deletion now succeeds because lock/occupation is released
    resp = client.delete(f"/api/admin/participants/{code}", headers=admin_headers)
    assert resp.status_code == 200


def test_inactivity_release_participant_completed_with_utterance(client, api_module):
    # Admin login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    admin_headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # Generate participant code
    resp = client.post("/api/admin/participants/generate", json={"count": 1}, headers=admin_headers)
    code = resp.json()["codes"][0]

    # Create session with participant
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4()), "participant_id": code})
    sid = resp.json()["session_id"]
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Consent
    client.post(f"/api/sessions/{sid}/consent", headers=headers, json={
        "idempotency_key": str(uuid4()),
        "accepted": True,
        "audio_processing": False,
        "audio_storage": False,
        "image_upload": False,
    })

    # Participant submits an utterance
    resp = client.post(f"/api/sessions/{sid}/messages", headers=headers, json={
        "idempotency_key": str(uuid4()),
        "text": "我对涡旋振荡器的转速调节有体验。",
    })
    assert resp.status_code == 200

    # Inactive > 3600s
    now_future = datetime.now(timezone.utc) + timedelta(seconds=3610)
    async def run_sweep():
        return await api_module.sweep_inactive_sessions(timeout_seconds=3600, now_dt=now_future)

    terminated_list = asyncio.run(run_sweep())
    assert sid in terminated_list

    # Check participant status: should be 'completed' because they had actual dialogue
    resp = client.get("/api/admin/participants", headers=admin_headers)
    item = next(p for p in resp.json()["items"] if p["id"] == code)
    assert item["status"] == "completed"
    assert item["used_session_id"] == sid


def test_active_session_not_timed_out(client, api_module):
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4())})
    sid = resp.json()["session_id"]

    # Check with only 100 seconds elapsed (well under 3600s)
    now_near = datetime.now(timezone.utc) + timedelta(seconds=100)
    async def run_check():
        return await api_module.terminate_inactive_session(sid, timeout_seconds=3600, now_dt=now_near)

    terminated = asyncio.run(run_check())
    assert terminated is False


def test_admin_sweep_inactive_endpoint(client):
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    admin_headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # Trigger admin sweep endpoint
    resp = client.post("/api/admin/sessions/sweep-inactive", json={"timeout_seconds": 3600}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert isinstance(resp.json()["terminated_sessions"], list)


def test_verify_participant_endpoint_triggers_lazy_timeout_release(client, api_module):
    # Admin login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    admin_headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # Generate 1 participant code
    resp = client.post("/api/admin/participants/generate", json={"count": 1}, headers=admin_headers)
    code = resp.json()["codes"][0]

    # Create session
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4()), "participant_id": code})
    sid = resp.json()["session_id"]

    # Before timeout, verify endpoint reports status 'active'
    resp = client.get(f"/api/participants/verify/{code}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "active"

    # Manually terminate with simulated future time
    now_future = datetime.now(timezone.utc) + timedelta(seconds=3610)
    asyncio.run(api_module.terminate_inactive_session(sid, timeout_seconds=3600, now_dt=now_future))

    # Verify endpoint now lazily or directly sees participant restored to 'unused'
    resp = client.get(f"/api/participants/verify/{code}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "unused"


def test_voice_worker_cleanup_on_timeout(client, api_module):
    from unittest.mock import MagicMock
    import backend.app.voice as voice_module

    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4())})
    sid = resp.json()["session_id"]

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None
    voice_module._workers[sid] = mock_proc

    now_future = datetime.now(timezone.utc) + timedelta(seconds=3605)
    asyncio.run(api_module.terminate_inactive_session(sid, timeout_seconds=3600, now_dt=now_future))

    assert sid not in voice_module._workers
    mock_proc.terminate.assert_called_once()


def test_consented_session_lifecycle_becomes_ended(client, api_module):
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4())})
    sid = resp.json()["session_id"]
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Consent
    client.post(f"/api/sessions/{sid}/consent", headers=headers, json={
        "idempotency_key": str(uuid4()),
        "accepted": True,
        "audio_processing": False,
        "audio_storage": False,
        "image_upload": False,
    })

    now_future = datetime.now(timezone.utc) + timedelta(seconds=3605)
    asyncio.run(api_module.terminate_inactive_session(sid, timeout_seconds=3600, now_dt=now_future))

    resp = client.get(f"/api/sessions/{sid}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ended"
    assert resp.json()["lifecycle"] == "ENDED"

