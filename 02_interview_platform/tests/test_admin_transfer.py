"""Tests for admin participant transfer and in-site notification system."""
import pytest


def test_participant_transfer_and_notification_flow(client):
    # 1. Super admin login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    assert resp.status_code == 200
    super_token = resp.json()["token"]
    super_headers = {"Authorization": f"Bearer {super_token}"}

    # 2. Create admin_a and admin_b
    resp = client.post("/api/ops/accounts", json={
        "username": "transfer_admin_a",
        "password": "pwd_admin_a_123",
        "display_name": "张工",
        "organization": "测试实验室A",
        "title": "高级研究员",
        "role": "admin",
    }, headers=super_headers)
    assert resp.status_code == 200
    admin_a_id = resp.json()["id"]

    resp = client.post("/api/ops/accounts", json={
        "username": "transfer_admin_b",
        "password": "pwd_admin_b_123",
        "display_name": "李工",
        "organization": "测试实验室B",
        "title": "项目经理",
        "role": "admin",
    }, headers=super_headers)
    assert resp.status_code == 200
    admin_b_id = resp.json()["id"]

    # Login as admin_a and admin_b
    resp_a = client.post("/api/admin/login", json={"username": "transfer_admin_a", "password": "pwd_admin_a_123"})
    token_a = resp_a.json()["token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    resp_b = client.post("/api/admin/login", json={"username": "transfer_admin_b", "password": "pwd_admin_b_123"})
    token_b = resp_b.json()["token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 3. admin_a generates 3 participants
    resp = client.post("/api/admin/participants/generate", json={
        "count": 3,
        "name": "测试受访者",
        "organization": "某高校",
        "title": "研究生",
    }, headers=headers_a)
    assert resp.status_code == 200
    pids = resp.json()["codes"]
    assert len(pids) == 3
    p1, p2, p3 = pids[0], pids[1], pids[2]

    # Verify admin_a sees 3 participants, admin_b sees 0
    list_a = client.get("/api/admin/participants", headers=headers_a).json()["items"]
    assert len(list_a) == 3
    list_b = client.get("/api/admin/participants", headers=headers_b).json()["items"]
    assert len(list_b) == 0

    # 4. Transfer validation errors
    # 4.1 Target does not exist
    err1 = client.post("/api/admin/transfers", json={
        "participant_ids": [p1],
        "target_username": "non_existent_user",
    }, headers=headers_a)
    assert err1.status_code == 404

    # 4.2 Cannot transfer to self
    err2 = client.post("/api/admin/transfers", json={
        "participant_ids": [p1],
        "target_username": "transfer_admin_a",
    }, headers=headers_a)
    assert err2.status_code == 400

    # 4.3 admin_b cannot transfer admin_a's participant
    err3 = client.post("/api/admin/transfers", json={
        "participant_ids": [p1],
        "target_username": "admin",
    }, headers=headers_b)
    assert err3.status_code == 403

    # 5. admin_a initiates transfer of [p1, p2] to admin_b
    create_resp = client.post("/api/admin/transfers", json={
        "participant_ids": [p1, p2],
        "target_username": "transfer_admin_b",
        "note": "批次A受访者交接跟进",
    }, headers=headers_a)
    assert create_resp.status_code == 200
    t1_data = create_resp.json()
    assert t1_data["status"] == "ok"
    transfer_id_1 = t1_data["transfer_id"]
    assert t1_data["participant_count"] == 2

    # 5.1 Duplicate pending transfer on p1 should be rejected
    dup_resp = client.post("/api/admin/transfers", json={
        "participant_ids": [p1],
        "target_username": "transfer_admin_b",
    }, headers=headers_a)
    assert dup_resp.status_code == 400
    assert "已有待确认的转移申请" in dup_resp.json()["detail"]

    # 6. admin_b checks notifications & pending transfers
    notif_b = client.get("/api/admin/notifications", headers=headers_b).json()
    assert notif_b["unread_count"] == 1
    assert notif_b["pending_transfers_count"] == 1
    assert len(notif_b["items"]) == 1
    assert notif_b["items"][0]["notification_type"] == "transfer_request"
    assert "张工" in notif_b["items"][0]["title"]
    notice_id = notif_b["items"][0]["id"]

    # 7. admin_b checks transfer request list
    transfers_b = client.get("/api/admin/transfers?type=received", headers=headers_b).json()
    assert len(transfers_b["items"]) == 1
    assert transfers_b["items"][0]["id"] == transfer_id_1
    assert transfers_b["items"][0]["status"] == "pending"
    assert transfers_b["items"][0]["participant_count"] == 2
    assert transfers_b["items"][0]["note"] == "批次A受访者交接跟进"

    # 8. Test cancellation flow with p3
    create_p3_resp = client.post("/api/admin/transfers", json={
        "participant_ids": [p3],
        "target_username": "transfer_admin_b",
        "note": "测试稍后撤回",
    }, headers=headers_a)
    transfer_id_p3 = create_p3_resp.json()["transfer_id"]

    # admin_b cannot cancel admin_a's request
    cancel_err = client.post(f"/api/admin/transfers/{transfer_id_p3}/cancel", headers=headers_b)
    assert cancel_err.status_code == 403

    # admin_a cancels p3 request
    cancel_ok = client.post(f"/api/admin/transfers/{transfer_id_p3}/cancel", headers=headers_a)
    assert cancel_ok.status_code == 200

    # admin_b cannot accept cancelled request
    accept_cancelled = client.post(f"/api/admin/transfers/{transfer_id_p3}/action", json={
        "action": "accept",
    }, headers=headers_b)
    assert accept_cancelled.status_code == 400

    # 9. Test rejection flow with p3
    create_p3_again = client.post("/api/admin/transfers", json={
        "participant_ids": [p3],
        "target_username": "transfer_admin_b",
        "note": "重新发起让对方拒绝",
    }, headers=headers_a)
    transfer_id_p3_again = create_p3_again.json()["transfer_id"]

    # admin_b rejects
    reject_resp = client.post(f"/api/admin/transfers/{transfer_id_p3_again}/action", json={
        "action": "reject",
        "handle_note": "目前人手不足",
    }, headers=headers_b)
    assert reject_resp.status_code == 200
    assert reject_resp.json()["action"] == "reject"

    # admin_a receives rejection notification
    notif_a = client.get("/api/admin/notifications", headers=headers_a).json()
    assert notif_a["unread_count"] >= 1
    rejected_notice = next(n for n in notif_a["items"] if n["notification_type"] == "transfer_rejected")
    assert "人手不足" in rejected_notice["content"]

    # 10. Test accept flow for [p1, p2]
    accept_resp = client.post(f"/api/admin/transfers/{transfer_id_1}/action", json={
        "action": "accept",
        "handle_note": "已确认接收",
    }, headers=headers_b)
    assert accept_resp.status_code == 200
    assert accept_resp.json()["action"] == "accept"

    # 11. Verify participant ownership isolation after accept
    # admin_a should now only see p3
    list_a_after = client.get("/api/admin/participants", headers=headers_a).json()["items"]
    assert len(list_a_after) == 1
    assert list_a_after[0]["id"] == p3

    # admin_b should now see p1 and p2!
    list_b_after = client.get("/api/admin/participants", headers=headers_b).json()["items"]
    assert len(list_b_after) == 2
    b_pids = {p["id"] for p in list_b_after}
    assert b_pids == {p1, p2}
    # Check display text updated to admin_b
    assert "李工" in list_b_after[0]["admin_display_text"]

    # admin_a receives accept notification
    notif_a_after = client.get("/api/admin/notifications", headers=headers_a).json()
    accepted_notice = next(n for n in notif_a_after["items"] if n["notification_type"] == "transfer_accepted")
    assert "李工" in accepted_notice["title"]
    assert "2 位受访者" in accepted_notice["content"]

    # 12. Notification read operations
    read_resp = client.post(f"/api/admin/notifications/{notice_id}/read", headers=headers_b)
    assert read_resp.status_code == 200

    read_all_resp = client.post("/api/admin/notifications/read-all", headers=headers_a)
    assert read_all_resp.status_code == 200
    notif_a_clean = client.get("/api/admin/notifications", headers=headers_a).json()
    assert notif_a_clean["unread_count"] == 0


def test_completed_session_records_transfer_isolation(client):
    # 1. Login super admin and create admins C and D
    s_resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"}).json()
    s_headers = {"Authorization": f"Bearer {s_resp['token']}"}

    client.post("/api/ops/accounts", json={
        "username": "transfer_admin_c",
        "password": "pwd_c_123",
        "display_name": "王工",
        "role": "admin",
    }, headers=s_headers)

    client.post("/api/ops/accounts", json={
        "username": "transfer_admin_d",
        "password": "pwd_d_123",
        "display_name": "赵工",
        "role": "admin",
    }, headers=s_headers)

    token_c = client.post("/api/admin/login", json={"username": "transfer_admin_c", "password": "pwd_c_123"}).json()["token"]
    headers_c = {"Authorization": f"Bearer {token_c}"}
    token_d = client.post("/api/admin/login", json={"username": "transfer_admin_d", "password": "pwd_d_123"}).json()["token"]
    headers_d = {"Authorization": f"Bearer {token_d}"}

    # 2. admin C creates a topic and participant
    client.post("/api/admin/topics", json={"title": "转移动态测试主题", "description": ""}, headers=headers_c)
    p_code = client.post("/api/admin/participants/generate", json={"count": 1, "name": "会话受访者"}, headers=headers_c).json()["codes"][0]

    # 3. Create interview session
    sess = client.post("/api/sessions", json={
        "idempotency_key": "sess_transfer_test_01",
        "participant_id": p_code,
        "topic": "转移动态测试主题",
    }).json()
    sid = sess["session_id"]
    stoken = sess["token"]

    # 4. Consent and finish session
    client.post(f"/api/sessions/{sid}/consent", headers={"Authorization": f"Bearer {stoken}"}, json={
        "idempotency_key": "consent_t_01",
        "accepted": True,
        "third_party_model": True,
        "audio_processing": True,
    })

    # While session is active, participant status is active, so transfer must be rejected
    active_err = client.post("/api/admin/transfers", json={
        "participant_ids": [p_code],
        "target_username": "transfer_admin_d",
    }, headers=headers_c)
    assert active_err.status_code == 400
    assert "正在访谈中" in active_err.json()["detail"]

    # End the session to make participant completed
    end_resp = client.post(f"/api/sessions/{sid}/control", headers={"Authorization": f"Bearer {stoken}"}, json={
        "idempotency_key": "end_t_01",
        "action": "end",
    })
    assert end_resp.status_code == 200

    # Verify admin C sees the session in /api/research/sessions, admin D does not
    sessions_c = client.get("/api/research/sessions", headers=headers_c).json()["sessions"]
    assert any(s["session_id"] == sid for s in sessions_c)
    sessions_d = client.get("/api/research/sessions", headers=headers_d).json()["sessions"]
    assert not any(s["session_id"] == sid for s in sessions_d)

    # 5. Now participant is completed, transfer should succeed
    trans_resp = client.post("/api/admin/transfers", json={
        "participant_ids": [p_code],
        "target_username": "transfer_admin_d",
        "note": "会话已完成，移交记录查看权限",
    }, headers=headers_c)
    assert trans_resp.status_code == 200
    tid = trans_resp.json()["transfer_id"]

    # 6. Admin D accepts transfer
    acc = client.post(f"/api/admin/transfers/{tid}/action", json={"action": "accept"}, headers=headers_d)
    assert acc.status_code == 200

    # 7. Check session visibility after transfer:
    # Admin C no longer sees the session!
    sessions_c_after = client.get("/api/research/sessions", headers=headers_c).json()["sessions"]
    assert not any(s["session_id"] == sid for s in sessions_c_after)

    # Admin D now sees the session!
    sessions_d_after = client.get("/api/research/sessions", headers=headers_d).json()["sessions"]
    assert any(s["session_id"] == sid for s in sessions_d_after)

    # Admin D can access session detail
    detail_d = client.get(f"/api/research/sessions/{sid}", headers=headers_d)
    assert detail_d.status_code == 200

    # Admin C cannot access session detail (403 forbidden)
    detail_c = client.get(f"/api/research/sessions/{sid}", headers=headers_c)
    assert detail_c.status_code == 403

