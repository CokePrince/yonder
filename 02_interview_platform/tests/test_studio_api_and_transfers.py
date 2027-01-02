"""Targeted tests for Yonder Studio new backend APIs, topic versioning/transfer modes, and billing/campaign quotas."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest


def _login(client, username: str, password: str) -> str:
    res = client.post("/api/admin/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def _create_admin(client, super_headers: dict, username: str, password: str, display_name: str, **extra):
    res = client.post(
        "/api/ops/accounts",
        headers=super_headers,
        json={
            "username": username,
            "password": password,
            "display_name": display_name,
            "organization": extra.get("organization", "测试机构"),
            "title": extra.get("title", "研究员"),
            "role": "admin",
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_topic_versioning_dedup_sync_and_assign_existing(client):
    super_token = _login(client, "admin", "admin123456")
    super_headers = {"Authorization": f"Bearer {super_token}"}

    _create_admin(client, super_headers, "sender_v", "Pass1234", "发起方")
    _create_admin(client, super_headers, "receiver_v", "Pass1234", "接收方")
    h_sender = {"Authorization": f"Bearer {_login(client, 'sender_v', 'Pass1234')}"}
    h_recv = {"Authorization": f"Bearer {_login(client, 'receiver_v', 'Pass1234')}"}

    # 1. Sender creates a topic -> version=1
    r = client.post("/api/admin/topics", headers=h_sender, json={
        "title": "版本测试主题",
        "description": "初版描述",
        "knowledge_base_id": "none",
    })
    assert r.status_code == 200, r.text
    src_topic = r.json()
    assert src_topic["version"] == 1
    initial_hash = src_topic["content_hash"]

    # Toggling is_active or reverting edits must NOT change content_hash or bump version
    r_toggle = client.put(f"/api/admin/topics/{src_topic['id']}", headers=h_sender, json={"is_active": False})
    assert r_toggle.status_code == 200
    assert r_toggle.json()["version"] == 1
    assert r_toggle.json()["content_hash"] == initial_hash

    client.put(f"/api/admin/topics/{src_topic['id']}", headers=h_sender, json={"is_active": True})

    # Generate 5 participants for sender
    p_res = client.post("/api/admin/participants/generate", headers=h_sender, json={
        "count": 5,
        "allowed_topic_mode": "custom",
        "allowed_topics": ["版本测试主题"],
        "default_topic": "版本测试主题",
    })
    assert p_res.status_code == 200
    pids = p_res.json()["codes"]

    # 2. Batch transfer first 2 participants -> receiver gets ONLY 1 topic copy
    tr1 = client.post("/api/admin/transfers", headers=h_sender, json={
        "participant_ids": pids[:2],
        "target_username": "receiver_v",
    }).json()["transfer_id"]
    acc1 = client.post(f"/api/admin/transfers/{tr1}/action", headers=h_recv, json={"action": "accept"})
    assert acc1.status_code == 200, acc1.text

    recv_topics = client.get("/api/admin/topics", headers=h_recv).json()["items"]
    assert len(recv_topics) == 1
    first_copy_id = recv_topics[0]["id"]

    # 3. Sender does NOT change topic content -> transfer 3rd participant -> REUSES existing copy (still 1 topic!)
    tr2 = client.post("/api/admin/transfers", headers=h_sender, json={
        "participant_ids": [pids[2]],
        "target_username": "receiver_v",
    }).json()["transfer_id"]
    assert client.post(f"/api/admin/transfers/{tr2}/action", headers=h_recv, json={"action": "accept"}).status_code == 200

    recv_topics_after_2 = client.get("/api/admin/topics", headers=h_recv).json()["items"]
    assert len(recv_topics_after_2) == 1
    assert recv_topics_after_2[0]["id"] == first_copy_id

    # 4. Sender updates topic description -> version bumps to 2 -> transfer 4th participant in copy mode -> creates new copy
    upd = client.put(f"/api/admin/topics/{src_topic['id']}", headers=h_sender, json={"description": "修订版描述 v2"})
    assert upd.status_code == 200
    assert upd.json()["version"] == 2
    assert upd.json()["content_hash"] != initial_hash

    tr3 = client.post("/api/admin/transfers", headers=h_sender, json={
        "participant_ids": [pids[3]],
        "target_username": "receiver_v",
    }).json()["transfer_id"]
    assert client.post(f"/api/admin/transfers/{tr3}/action", headers=h_recv, json={"action": "accept"}).status_code == 200

    recv_topics_after_3 = client.get("/api/admin/topics", headers=h_recv).json()["items"]
    assert len(recv_topics_after_3) == 2

    # 5. Assign existing topic on receive -> 5th participant assigned to receiver's own existing topic, no new copy
    own_topic = client.post("/api/admin/topics", headers=h_recv, json={
        "title": "接收方自有主题",
        "description": "归并目标",
        "knowledge_base_id": "none",
    }).json()
    tr4 = client.post("/api/admin/transfers", headers=h_sender, json={
        "participant_ids": [pids[4]],
        "target_username": "receiver_v",
    }).json()["transfer_id"]
    acc4 = client.post(f"/api/admin/transfers/{tr4}/action", headers=h_recv, json={
        "action": "accept",
        "topic_mode": "assign_existing",
        "target_topic_id": own_topic["id"],
    })
    assert acc4.status_code == 200, acc4.text

    recv_topics_after_4 = client.get("/api/admin/topics", headers=h_recv).json()["items"]
    assert len(recv_topics_after_4) == 3  # 2 copies + 1 own_topic, no 4th copy created
    recv_p = [p for p in client.get("/api/admin/participants", headers=h_recv).json()["items"] if p["id"] == pids[4]][0]
    assert recv_p["default_topic"] == "接收方自有主题"

    # 6. Bidirectional sync mode
    sync_src = client.post("/api/admin/topics", headers=h_sender, json={
        "title": "双向同步主题",
        "description": "同步初稿",
        "knowledge_base_id": "none",
    }).json()
    p_sync = client.post("/api/admin/participants/generate", headers=h_sender, json={
        "count": 1,
        "allowed_topic_mode": "custom",
        "allowed_topics": ["双向同步主题"],
        "default_topic": "双向同步主题",
    }).json()["codes"][0]

    tr_sync = client.post("/api/admin/transfers", headers=h_sender, json={
        "participant_ids": [p_sync],
        "target_username": "receiver_v",
        "topic_mode": "sync",
    }).json()["transfer_id"]
    assert client.post(f"/api/admin/transfers/{tr_sync}/action", headers=h_recv, json={
        "action": "accept",
        "topic_mode": "sync",
    }).status_code == 200

    recv_sync = [t for t in client.get("/api/admin/topics", headers=h_recv).json()["items"] if t["title"] == "双向同步主题"][0]
    assert recv_sync["sync_group_id"]

    # Sender edits -> receiver automatically synced
    client.put(f"/api/admin/topics/{sync_src['id']}", headers=h_sender, json={"description": "发起方改后的描述"})
    recv_sync_updated = [t for t in client.get("/api/admin/topics", headers=h_recv).json()["items"] if t["id"] == recv_sync["id"]][0]
    assert recv_sync_updated["description"] == "发起方改后的描述"

    # Receiver edits -> sender automatically synced
    client.put(f"/api/admin/topics/{recv_sync['id']}", headers=h_recv, json={"description": "接收方反向更新"})
    sender_sync_updated = [t for t in client.get("/api/admin/topics", headers=h_sender).json()["items"] if t["id"] == sync_src["id"]][0]
    assert sender_sync_updated["description"] == "接收方反向更新"


def test_pricing_beta_campaign_and_byok_quota_boost(client):
    # Public pricing endpoint works without auth
    pr = client.get("/api/public/pricing")
    assert pr.status_code == 200
    body = pr.json()
    assert "byok" in body["prices"] and "platform" in body["prices"]
    assert isinstance(body["public_kb_interviews"], int)

    super_token = _login(client, "admin", "admin123456")
    super_headers = {"Authorization": f"Bearer {super_token}"}
    _create_admin(client, super_headers, "beta_user", "Pass1234", "内测用户")
    h_beta = {"Authorization": f"Bearer {_login(client, 'beta_user', 'Pass1234')}"}

    # Default beta account: 10 interviews, 2 reports
    u1 = client.get("/api/admin/usage", headers=h_beta)
    assert u1.status_code == 200, u1.text
    d1 = u1.json()
    assert d1["plan"]["api_source"] == "platform"
    assert d1["interviews"]["limit"] == 10
    assert d1["reports"]["limit"] == 2
    assert d1["interviews"]["remaining"] == 10
    assert d1["reports"]["remaining"] == 2

    # Providing only one BYOK API key is rejected with 422
    cfg_llm_only = client.put("/api/admin/settings/api-config", headers=h_beta, json={"llm_api_key": "sk-test-byok-1234567890"})
    assert cfg_llm_only.status_code == 422
    cfg_ds_only = client.put("/api/admin/settings/api-config", headers=h_beta, json={"dashscope_api_key": "sk-test-ds-1234567890"})
    assert cfg_ds_only.status_code == 422

    # Configure both BYOK API keys -> automatically boosted to 30 interviews, 5 reports
    cfg = client.put("/api/admin/settings/api-config", headers=h_beta, json={
        "llm_api_key": "sk-test-byok-1234567890",
        "dashscope_api_key": "sk-test-ds-1234567890",
    })
    assert cfg.status_code == 200
    u2 = client.get("/api/admin/usage", headers=h_beta).json()
    assert u2["plan"]["api_source"] == "byok"
    assert u2["interviews"]["limit"] == 30
    assert u2["reports"]["limit"] == 5

    # Super admin can create a new campaign and grant with deduplication
    c_res = client.post("/api/ops/campaigns", headers=super_headers, json={
        "code": "spring_bonus",
        "name": "春季加赠",
        "is_active": True,
        "eligibility": {"auto_apply": False},
        "grant_interviews": 5,
        "grant_reports": 1,
    })
    assert c_res.status_code == 200
    me = client.get("/api/admin/me", headers=h_beta).json()
    g1 = client.post("/api/ops/campaigns/spring_bonus/grant", headers=super_headers, json={
        "admin_id": me["id"],
        "dedupe_key": "once",
    })
    assert g1.status_code == 200
    # Duplicate grant rejected with 409
    g2 = client.post("/api/ops/campaigns/spring_bonus/grant", headers=super_headers, json={
        "admin_id": me["id"],
        "dedupe_key": "once",
    })
    assert g2.status_code == 409
    u3 = client.get("/api/admin/usage", headers=h_beta).json()
    assert u3["interviews"]["limit"] == 35
    assert u3["reports"]["limit"] == 6


def test_registration_and_password_reset_flows(client):
    from backend.app.auth_flows import set_email_sender

    sent_codes: list[tuple[str, str, str]] = []

    async def fake_sender(email: str, purpose: str, code: str):
        sent_codes.append((email, purpose, code))

    set_email_sender(fake_sender)
    try:
        # 1. Registration flow
        r_code = client.post("/api/register/code", json={"email": "newuser@example.com"})
        assert r_code.status_code == 202
        ch_id = r_code.json()["challenge_id"]
        assert len(sent_codes) == 1
        reg_code = sent_codes[-1][2]
        assert len(reg_code) == 6 and reg_code.isdigit()

        # Rate limit on immediate resend
        r_rl = client.post("/api/register/code", json={"email": "newuser@example.com"})
        assert r_rl.status_code == 429
        assert r_rl.json()["code"] == "RATE_LIMITED"

        # Verify code
        r_ver = client.post("/api/register/verify", json={"challenge_id": ch_id, "code": reg_code})
        assert r_ver.status_code == 200
        reg_token = r_ver.json()["registration_token"]

        # Stale pricing version rejected with 409
        r_stale = client.post("/api/register/complete", json={
            "registration_token": reg_token,
            "password": "StrongPassword2026",
            "terms_version": "2026-12",
            "plan": {"api_source": "platform", "billing": "beta", "tier": "experience", "pricing_version": "old-v0"},
            "profile": {"name": "新注册研究者"},
        })
        assert r_stale.status_code == 409

        # BYOK registration with only one key rejected with 422
        r_partial = client.post("/api/register/complete", json={
            "registration_token": reg_token,
            "password": "StrongPassword2026",
            "terms_version": "2026-12",
            "plan": {"api_source": "byok", "billing": "beta", "tier": "experience"},
            "profile": {"name": "新注册研究者"},
            "services": {"llm_api_key": "sk-only-llm"},
        })
        assert r_partial.status_code == 422
        assert r_partial.json()["code"] == "INCOMPLETE_BYOK_KEYS"

        # Complete registration
        r_done = client.post("/api/register/complete", json={
            "registration_token": reg_token,
            "password": "StrongPassword2026",
            "terms_version": "2026-12",
            "plan": {"api_source": "platform", "billing": "beta", "tier": "experience"},
            "profile": {
                "name": "新注册研究者",
                "organization": "创新实验室",
                "contact": "newuser@example.com",
                "show_contact_in_consent": True,
            },
        })
        assert r_done.status_code == 201, r_done.text
        old_token = r_done.json()["token"]
        assert client.get("/api/admin/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200

        # 2. Password reset flow
        # Invalid email -> 422 INVALID_EMAIL
        bad_email = client.post("/api/admin/password-reset/code", json={"email": "not-an-email"})
        assert bad_email.status_code == 422
        assert bad_email.json()["code"] == "INVALID_EMAIL"

        # Unregistered email -> still returns 202 without sending email
        unreg = client.post("/api/admin/password-reset/code", json={"email": "nobody@example.com"})
        assert unreg.status_code == 202
        assert len(sent_codes) == 1

        # Registered email -> 202 and sends 6-digit code
        pr_code = client.post("/api/admin/password-reset/code", json={"email": "newuser@example.com"})
        assert pr_code.status_code == 202
        assert len(sent_codes) == 2
        pr_ch = pr_code.json()["challenge_id"]
        reset_code = sent_codes[-1][2]

        # Wrong code -> 400 INVALID_CODE
        wrong = client.post("/api/admin/password-reset/verify", json={"challenge_id": pr_ch, "code": "000000" if reset_code != "000000" else "999999"})
        assert wrong.status_code == 400
        assert wrong.json()["code"] == "INVALID_CODE"

        # Correct code -> 200 reset_token
        ok_ver = client.post("/api/admin/password-reset/verify", json={"challenge_id": pr_ch, "code": reset_code})
        assert ok_ver.status_code == 200
        reset_token = ok_ver.json()["reset_token"]

        # Weak password -> 422 WEAK_PASSWORD
        weak = client.post("/api/admin/password-reset/confirm", json={"reset_token": reset_token, "new_password": "short"})
        assert weak.status_code == 422
        assert weak.json()["code"] == "WEAK_PASSWORD"

        # Confirm reset -> 204 No Content and revokes old bearer token!
        confirmed = client.post("/api/admin/password-reset/confirm", json={
            "reset_token": reset_token,
            "new_password": "NewStrongPassword2026",
        })
        assert confirmed.status_code == 204
        assert confirmed.content == b""

        # Old token must now be rejected with 401
        assert client.get("/api/admin/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401

        # New password works
        new_token = _login(client, "newuser@example.com", "NewStrongPassword2026")
        assert client.get("/api/admin/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200

        # Reusing reset token -> 410 RESET_EXPIRED
        reused = client.post("/api/admin/password-reset/confirm", json={
            "reset_token": reset_token,
            "new_password": "AnotherPassword2026",
        })
        assert reused.status_code == 410
        assert reused.json()["code"] == "RESET_EXPIRED"
    finally:
        set_email_sender(None)


def test_registration_beta_limit_and_status(client, monkeypatch):
    from backend.app import auth_flows

    base_count = client.get("/api/register/status").json()["registered_count"]
    monkeypatch.setenv("REGISTER_BETA_LIMIT", str(base_count + 1))
    sent_codes: list[tuple[str, str, str]] = []

    async def fake_sender(email: str, purpose: str, code: str):
        sent_codes.append((email, purpose, code))

    auth_flows.set_email_sender(fake_sender)
    try:
        st0 = client.get("/api/register/status")
        assert st0.status_code == 200
        assert st0.json()["open"] is True
        assert st0.json()["limit"] == base_count + 1
        assert st0.json()["registered_count"] == base_count
        assert st0.json()["remaining"] == 1

        # Complete 1 more registration to reach the cap
        r_code = client.post("/api/register/code", json={"email": "beta1@example.com"})
        assert r_code.status_code == 202
        ch_id = r_code.json()["challenge_id"]
        reg_token = client.post("/api/register/verify", json={"challenge_id": ch_id, "code": sent_codes[-1][2]}).json()["registration_token"]
        r_done = client.post("/api/register/complete", json={
            "registration_token": reg_token,
            "password": "StrongPassword2026",
            "terms_version": "2026-12",
            "plan": {"api_source": "platform", "billing": "beta", "tier": "experience"},
            "profile": {"name": "内测一号"},
        })
        assert r_done.status_code == 201

        st1 = client.get("/api/register/status")
        assert st1.status_code == 200
        assert st1.json()["open"] is False
        assert st1.json()["registered_count"] == base_count + 1
        assert st1.json()["remaining"] == 0

        # 2nd registration blocked with 403 BETA_FULL
        r_blocked = client.post("/api/register/code", json={"email": "beta2@example.com"})
        assert r_blocked.status_code == 403
        assert r_blocked.json()["code"] == "BETA_FULL"
        assert "support@example.com" in r_blocked.json()["detail"]
    finally:
        auth_flows.set_email_sender(None)


def test_brevo_email_delivery_uses_api_key(monkeypatch):
    import json
    from unittest.mock import MagicMock
    from backend.app import auth_flows

    monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test-placeholder")
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "no-reply@example.com")
    monkeypatch.setenv("BREVO_SENDER_NAME", "Yonder Test")
    captured = {}

    class DummyResp:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=10):
        captured["url"] = req.full_url
        captured["api_key"] = req.get_header("Api-key")
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return DummyResp()

    monkeypatch.setattr(auth_flows.urllib.request, "urlopen", fake_urlopen)
    html_body = auth_flows._render_verification_email_html("register", "123456")
    assert html_body and "123456" in html_body and "{{code}}" not in html_body
    reset_html = auth_flows._render_verification_email_html("password_reset", "654321")
    assert reset_html and "654321" in reset_html and "重置您的密码" in reset_html

    auth_flows._send_brevo_sync("user@example.com", "测试主题", "验证码：123456", html_body)
    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["api_key"] == "xkeysib-test-placeholder"
    assert captured["body"]["sender"] == {"name": "Yonder Test", "email": "no-reply@example.com"}
    assert captured["body"]["to"] == [{"email": "user@example.com"}]
    assert "123456" in captured["body"]["htmlContent"]


def test_studio_extras_and_report_library_index(client, api_module):
    from unittest.mock import patch
    from backend.app.topic_report_store import TopicReport, now as report_now, save as save_report

    super_token = _login(client, "admin", "admin123456")
    super_headers = {"Authorization": f"Bearer {super_token}"}
    _create_admin(client, super_headers, "studio_a", "Pass1234", "甲研究者", organization="甲机构", title="主任")
    _create_admin(client, super_headers, "studio_b", "Pass1234", "乙研究者", organization="乙机构", title="工程师")
    h_a = {"Authorization": f"Bearer {_login(client, 'studio_a', 'Pass1234')}"}
    h_b = {"Authorization": f"Bearer {_login(client, 'studio_b', 'Pass1234')}"}

    # 1. Transfer recipient lookup
    lk = client.post("/api/admin/transfers/recipient", headers=h_a, json={"username": "studio_b"})
    assert lk.status_code == 200
    assert lk.json() == {"display_name": "乙研究者", "organization": "乙机构", "title": "工程师"}
    assert client.post("/api/admin/transfers/recipient", headers=h_a, json={"username": "nonexistent"}).status_code == 404
    assert client.post("/api/admin/transfers/recipient", headers=h_a, json={"username": "studio_a"}).status_code == 400

    # 2. Tickets
    tk = client.post("/api/admin/tickets", headers=h_a, json={"content": "建议支持批量导出 PDF"})
    assert tk.status_code == 201
    assert tk.json()["id"] and tk.json()["created_at"]

    # 3. Roadmap & voting (pending until ops approves; author sees immediately)
    rm = client.post("/api/admin/roadmap", headers=h_a, json={"name": "移动端适配", "detail": "支持平板审阅"})
    assert rm.status_code == 201
    item = rm.json()
    assert item["votes"] == 1 and item["liked"] is True and item["mine"] is True
    assert item["review_status"] == "pending"
    assert item["important"] is False

    # Author immediately sees it
    rm_list_a = client.get("/api/admin/roadmap", headers=h_a).json()["items"]
    assert any(x["id"] == item["id"] for x in rm_list_a)

    # Other admin cannot see or vote before approval
    rm_list_b = client.get("/api/admin/roadmap", headers=h_b).json()["items"]
    assert not any(x["id"] == item["id"] for x in rm_list_b)
    assert client.put(f"/api/admin/roadmap/{item['id']}/vote", headers=h_b, json={"liked": True}).status_code == 404

    # Super admin approves via ops API
    approved = client.put(f"/api/ops/roadmap/{item['id']}", headers=super_headers, json={"review_status": "approved", "important": True})
    assert approved.status_code == 200
    assert approved.json()["review_status"] == "approved"

    rm_list_b = client.get("/api/admin/roadmap", headers=h_b).json()["items"]
    target = [x for x in rm_list_b if x["id"] == item["id"]][0]
    assert target["liked"] is False and target["mine"] is False and target["review_status"] == "approved"

    voted = client.put(f"/api/admin/roadmap/{item['id']}/vote", headers=h_b, json={"liked": True}).json()
    assert voted["votes"] == 2 and voted["liked"] is True
    assert voted["important"] is True
    unvoted = client.put(f"/api/admin/roadmap/{item['id']}/vote", headers=h_b, json={"liked": False}).json()
    assert unvoted["votes"] == 1 and unvoted["liked"] is False

    # 4. Topic components & preferences & contact in profile/verify
    topic = client.post("/api/admin/topics", headers=h_a, json={"title": "组件配置主题", "description": "", "knowledge_base_id": "none"}).json()
    comp_put = client.put(f"/api/admin/topics/{topic['id']}/components", headers=h_a, json={
        "enabled_ids": ["C03", "C08"],
        "configs": {"C08": {"max_items": 5}},
    })
    assert comp_put.status_code == 200
    for invalid in (["C09"] * 16, ["unknown"]):
        assert client.put(f"/api/admin/topics/{topic['id']}/components", headers=h_a,
                          json={"enabled_ids": invalid}).status_code == 422
    comp_get = client.get(f"/api/admin/topics/{topic['id']}/components", headers=h_a).json()
    assert comp_get["enabled_ids"] == ["C03", "C08"]
    assert comp_get["configs"]["C08"]["max_items"] == 5

    pref = client.put("/api/admin/preferences", headers=h_a, json={"liked": [topic["id"]], "palettes": {topic["id"]: 2}})
    assert pref.status_code == 200
    assert client.get("/api/admin/preferences", headers=h_a).json()["palettes"][topic["id"]] == 2

    prof = client.put("/api/admin/profile", headers=h_a, json={
        "display_name": "甲研究者",
        "organization": "甲机构",
        "title": "主任",
        "contact": "wechat:jia_lab",
        "show_contact_in_consent": True,
    })
    assert prof.status_code == 200
    assert prof.json()["contact"] == "wechat:jia_lab"
    assert prof.json()["show_contact_in_consent"] is True

    p_code = client.post("/api/admin/participants/generate", headers=h_a, json={"count": 1}).json()["codes"][0]
    ver_p = client.get(f"/api/participants/verify/{p_code}").json()
    assert ver_p["admin_info"]["contact"] == "wechat:jia_lab"
    assert ver_p["admin_info"]["show_contact_in_consent"] is True

    # 5. Report library index: empty -> 200 {"items": []} with private, no-store
    empty_rep = client.get("/api/admin/topic-analysis/reports", headers=h_a)
    assert empty_rep.status_code == 200
    assert empty_rep.json() == {"items": []}
    assert "no-store" in empty_rep.headers.get("cache-control", "")

    # Create a consented session for studio_a and save two reports
    s_res = client.post("/api/sessions", json={
        "idempotency_key": "sess-studio-1",
        "participant_id": p_code,
        "topic": "组件配置主题",
    })
    assert s_res.status_code in (200, 201), s_res.text
    sid = s_res.json()["session_id"]
    stoken = s_res.json()["token"]
    c_res = client.post(
        f"/api/sessions/{sid}/consent",
        headers={"Authorization": f"Bearer {stoken}"},
        json={
            "idempotency_key": "consent-1",
            "accepted": True,
            "third_party_model": True,
            "image_upload": False,
            "audio_storage": False,
            "audio_processing": False,
        },
    )
    assert c_res.status_code == 200
    assert c_res.json()["study"]["enabled_components"] == ["C03", "C08"]
    cleared = client.put(f"/api/admin/topics/{topic['id']}/components", headers=h_a, json={"enabled_ids": []})
    assert cleared.json()["enabled_ids"] == []
    frozen = client.get(f"/api/research/sessions/{sid}", headers=h_a).json()
    assert frozen["study"]["enabled_components"] == ["C03", "C08"]

    admin_a_id = client.get("/api/admin/me", headers=h_a).json()["id"]

    async def _seed_reports():
        async with api_module.Session() as db:
            base_content = {
                "title": "报告版本 1",
                "subtitle": "",
                "executive_summary": "摘要",
                "description": "",
                "sections": [],
                "tables": [],
                "recommendations": [],
                "limitations": [],
                "references": {},
                "sample": [{"session_id": sid, "through_sequence": 1}],
                "structured_data": [],
            }
            # Windows clocks can assign the same timestamp to two consecutive saves.
            with patch("backend.app.topic_report_store.now", return_value=report_now() - timedelta(minutes=1)):
                d1 = await save_report(db, admin_a_id, "组件配置主题", (base_content, [], {}), inline_assets=False)
            d2 = await save_report(
                db, admin_a_id, "组件配置主题",
                ({**base_content, "title": "报告版本 2"}, [], {}),
                inline_assets=False,
            )
            # Also insert an expired report to verify it's excluded immediately
            expired = TopicReport(
                id="expired_rep_1",
                admin_id=admin_a_id,
                topic="组件配置主题",
                created_at=report_now() - timedelta(days=31),
                expires_at=report_now() - timedelta(days=1),
                document={**base_content, "report_id": "expired_rep_1", "title": "已过期报告"},
            )
            db.add(expired)
            await db.commit()
            return d1["report_id"], d2["report_id"]

    r1_id, r2_id = asyncio.run(_seed_reports())

    # studio_a sees both active reports in reverse chronological order, excluding expired
    list_a = client.get("/api/admin/topic-analysis/reports", headers=h_a)
    assert list_a.status_code == 200
    items_a = list_a.json()["items"]
    assert [x["report_id"] for x in items_a] == [r2_id, r1_id]
    assert items_a[0]["session_ids"] == [sid]

    # studio_b cannot see studio_a's reports
    assert client.get("/api/admin/topic-analysis/reports", headers=h_b).json()["items"] == []
