import asyncio
from uuid import uuid4


def _admin_headers(client):
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _create_participant_session(client, admin_headers, *, consent=True):
    code = client.post("/api/admin/participants/generate", json={"count": 1}, headers=admin_headers).json()["codes"][0]
    resp = client.post("/api/sessions", json={"idempotency_key": str(uuid4()), "participant_id": code})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    sid = body["session_id"]
    headers = {"Authorization": f"Bearer {body['token']}"}
    if consent:
        c_resp = client.post(f"/api/sessions/{sid}/consent", headers=headers, json={
            "idempotency_key": str(uuid4()),
            "accepted": True,
            "audio_processing": False,
            "audio_storage": False,
            "image_upload": False,
        })
        assert c_resp.status_code == 200, c_resp.text
    return code, sid, headers


def _get_participant(client, admin_headers, code):
    resp = client.get("/api/admin/participants", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    return next(p for p in resp.json()["items"] if p["id"] == code)


def test_participant_status_completed_on_utterance_end(client):
    admin_headers = _admin_headers(client)
    code, sid, headers = _create_participant_session(client, admin_headers)
    assert _get_participant(client, admin_headers, code)["status"] == "active"

    resp = client.post(f"/api/sessions/{sid}/messages", headers=headers, json={
        "idempotency_key": str(uuid4()),
        "text": "结束访谈",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ended"

    item = _get_participant(client, admin_headers, code)
    assert item["status"] == "completed"
    assert item["used_session_id"] == sid


def test_participant_status_completed_on_control_end(client):
    admin_headers = _admin_headers(client)
    code, sid, headers = _create_participant_session(client, admin_headers)

    resp = client.post(f"/api/sessions/{sid}/control", headers=headers, json={
        "idempotency_key": str(uuid4()),
        "action": "end",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ended"

    item = _get_participant(client, admin_headers, code)
    assert item["status"] == "completed"


def test_participant_status_completed_on_local_loop_persist_events(client, api_module):
    from backend.app.local_loop import _persist_events

    admin_headers = _admin_headers(client)
    code, sid, _ = _create_participant_session(client, admin_headers)

    async def persist_ended():
        async with api_module.Session() as db:
            row = await db.get(api_module.Interview, sid)
            api_module.current_study.set(row.study or api_module.STUDY)
            events = await api_module.get_events(db, sid)
            start = len(events)
            api_module.append(events, sid, "session.ended", {"reason": "participant_accepted_wrap_up"})
            await _persist_events(db, api_module, sid, events, start)

    asyncio.run(persist_ended())

    item = _get_participant(client, admin_headers, code)
    assert item["status"] == "completed"


def test_stale_active_participant_reconciled_on_list_verify_and_delete(client, api_module):
    from backend.app.admin import Participant

    admin_headers = _admin_headers(client)

    # Case 1: list_participants reconciles stale active participant whose session already ended
    code1, sid1, headers1 = _create_participant_session(client, admin_headers)
    client.post(f"/api/sessions/{sid1}/control", headers=headers1, json={
        "idempotency_key": str(uuid4()),
        "action": "end",
    })

    async def revert_to_stale_active(pid):
        async with api_module.Session() as db:
            p = await db.get(Participant, pid)
            p.status = "active"
            await db.commit()

    asyncio.run(revert_to_stale_active(code1))
    assert _get_participant(client, admin_headers, code1)["status"] == "completed"

    # Case 2: verify_participant_code reconciles stale active participant
    code2, sid2, headers2 = _create_participant_session(client, admin_headers)
    client.post(f"/api/sessions/{sid2}/control", headers=headers2, json={
        "idempotency_key": str(uuid4()),
        "action": "end",
    })
    asyncio.run(revert_to_stale_active(code2))
    verify_resp = client.get(f"/api/participants/verify/{code2}")
    assert verify_resp.status_code == 200
    assert verify_resp.json()["status"] == "completed"

    # Case 3: delete_participant reconciles stale active participant and allows deletion
    code3, sid3, headers3 = _create_participant_session(client, admin_headers)
    client.post(f"/api/sessions/{sid3}/control", headers=headers3, json={
        "idempotency_key": str(uuid4()),
        "action": "end",
    })
    asyncio.run(revert_to_stale_active(code3))
    del_resp = client.delete(f"/api/admin/participants/{code3}", headers=admin_headers)
    assert del_resp.status_code == 200, del_resp.text


def test_delete_active_session_releases_participant_code(client):
    admin_headers = _admin_headers(client)
    code, sid, headers = _create_participant_session(client, admin_headers)
    assert _get_participant(client, admin_headers, code)["status"] == "active"

    resp = client.delete(f"/api/sessions/{sid}", headers=headers)
    assert resp.status_code == 200, resp.text

    item = _get_participant(client, admin_headers, code)
    assert item["status"] == "unused"
    assert item["used_session_id"] is None
