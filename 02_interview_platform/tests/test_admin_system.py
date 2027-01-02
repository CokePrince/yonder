"""Tests for Admin account system, participant code management, topic KB mapping, and frontend verification."""
import base64
import io
import os
import pytest
from PIL import Image


def test_consent_branding_profile_and_participant_projection(client):
    login = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    super_headers = {"Authorization": f"Bearer {login.json()['token']}"}
    identity = {"username": "branding_tester", "password": "branding_pwd", "display_name": "Branding Tester"}
    assert client.post("/api/ops/accounts", headers=super_headers, json=identity).status_code == 200
    login = client.post("/api/admin/login", json={key: identity[key] for key in ("username", "password")})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    generated = client.post("/api/admin/participants/generate", headers=headers, json={"count": 1})
    verify_path = f"/api/participants/verify/{generated.json()['codes'][0]}"
    profile = {"display_name": identity["display_name"]}

    image = io.BytesIO()
    Image.new("RGBA", (640, 320), (12, 108, 70, 150)).save(image, "PNG")
    source = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
    assert client.get(verify_path).json()["admin_info"]["avatar_image"] is None
    saved = client.put("/api/admin/profile", headers=headers, json={
        **profile, "consent_branding": {"avatar_image": source, "organization_logo": source},
    })
    assert saved.status_code == 200
    branding = saved.json()["consent_branding"]
    assert branding["avatar_image"].startswith("data:image/webp;base64,")
    image_bytes = base64.b64decode(branding["organization_logo"].split(",")[1])
    with Image.open(io.BytesIO(image_bytes)) as logo:
        assert logo.size == (256, 128)
        assert logo.getpixel((0, 0))[-1] == 150

    visible = client.get(verify_path).json()["admin_info"]
    assert visible["avatar_image"] == branding["avatar_image"]
    assert visible["logo_watermark"] is None
    assert client.put("/api/admin/profile", headers=headers, json={
        **profile, "consent_branding": {"use_logo_watermark": True},
    }).status_code == 200
    assert client.put("/api/admin/profile", headers=headers, json=profile).status_code == 200
    assert client.get(verify_path).json()["admin_info"]["logo_watermark"] == branding["organization_logo"]

    invalid = client.put("/api/admin/profile", headers=headers, json={
        **profile, "consent_branding": {"avatar_image": "", "organization_logo": "data:image/png;base64,YQ=="},
    })
    assert invalid.status_code == 400
    assert client.get("/api/admin/me", headers=headers).json()["consent_branding"]["avatar_image"] == branding["avatar_image"]

    saved = client.put("/api/admin/profile", headers=headers, json={
        **profile, "consent_branding": {"avatar_image": "", "organization_logo": ""},
    })
    assert saved.status_code == 200
    assert saved.json()["consent_branding"]["use_logo_watermark"] is False
    visible = client.get(verify_path).json()["admin_info"]
    assert visible["avatar_image"] is None and visible["logo_watermark"] is None


def test_admin_login_and_auth(client):
    # 1. Login with wrong password
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "wrongpassword"})
    assert resp.status_code == 400
    assert "错误" in resp.json()["detail"]

    # 2. Login with correct default password
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    assert resp.status_code == 200
    data = resp.json()
    assert "token" in data
    assert data["admin"]["username"] == "admin"
    assert data["admin"]["role"] == "super_admin"
    token = data["token"]

    # 3. Access me endpoint
    resp = client.get("/api/admin/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    me = resp.json()
    assert me["username"] == "admin"
    assert me["role"] == "super_admin"


def test_super_admin_manage_accounts(client):
    # Super admin login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create new normal admin
    new_admin_payload = {
        "username": "researcher_zhang",
        "password": "pwd_zhang_123",
        "display_name": "张工",
        "organization": "先进仪器研究所",
        "title": "高级体验研究员",
        "role": "admin",
    }
    resp = client.post("/api/ops/accounts", json=new_admin_payload, headers=headers)
    assert resp.status_code == 200
    created_id = resp.json()["id"]

    # List admin accounts
    resp = client.get("/api/ops/accounts", headers=headers)
    assert resp.status_code == 200
    usernames = [a["username"] for a in resp.json()["items"]]
    assert "researcher_zhang" in usernames

    # Login with new normal admin
    resp = client.post("/api/admin/login", json={"username": "researcher_zhang", "password": "pwd_zhang_123"})
    assert resp.status_code == 200
    normal_token = resp.json()["token"]
    normal_headers = {"Authorization": f"Bearer {normal_token}"}

    # Normal admin cannot manage admin accounts (403 forbidden)
    resp = client.get("/api/ops/accounts", headers=normal_headers)
    assert resp.status_code == 403

    # Super admin can update normal admin
    resp = client.put(f"/api/ops/accounts/{created_id}", json={"title": "首席科学家"}, headers=headers)
    assert resp.status_code == 200

    # Delete normal admin
    resp = client.delete(f"/api/ops/accounts/{created_id}", headers=headers)
    assert resp.status_code == 200


def test_participant_generation_and_permissions(client):
    # Login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Generate 5 random 8-digit participant codes
    gen_payload = {
        "count": 5,
        "name": "李老师",
        "organization": "精密测量重点实验室",
        "title": "实验主管",
        "allowed_topic_mode": "custom",
        "allowed_topics": ["涡旋振荡器使用体验"],
        "default_topic": "涡旋振荡器使用体验",
        "can_create_topic": False,
    }
    resp = client.post("/api/admin/participants/generate", json=gen_payload, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 5
    codes = data["codes"]
    assert len(codes) == 5
    assert len(set(codes)) == 5
    for code in codes:
        assert len(code) == 8
        assert code.isdigit()

    sample_code = codes[0]

    # Public verification endpoint for frontend
    resp = client.get(f"/api/participants/verify/{sample_code}")
    assert resp.status_code == 200
    verify_data = resp.json()
    assert verify_data["valid"] is True
    assert verify_data["participant_id"] == sample_code
    assert verify_data["allowed_topics"] == ["涡旋振荡器使用体验"]
    assert verify_data["default_topic"] == "涡旋振荡器使用体验"
    assert verify_data["can_create_topic"] is False
    assert "系统超级管理员" in verify_data["administered_by"]

    # Session creation with allowed topic succeeds
    resp = client.post("/api/sessions", json={
        "idempotency_key": f"test-sess-{sample_code}",
        "participant_id": sample_code,
        "topic": "涡旋振荡器使用体验"
    })
    assert resp.status_code == 200
    sess_id = resp.json()["session_id"]
    sess_token = resp.json()["token"]

    # Check session snapshot has administered_by
    resp = client.get(f"/api/sessions/{sess_id}", headers={"Authorization": f"Bearer {sess_token}"})
    assert resp.status_code == 200
    snap = resp.json()
    assert "系统超级管理员" in snap["study"].get("administered_by", "")

    # Session creation with unauthorized topic should be rejected (403)
    resp = client.post("/api/sessions", json={
        "idempotency_key": f"test-sess-unauth-{sample_code}",
        "participant_id": sample_code,
        "topic": "未授权的某个主题"
    })
    assert resp.status_code == 403


def test_topic_kb_management(client):
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # List available KBs
    resp = client.get("/api/admin/knowledge-bases", headers=headers)
    assert resp.status_code == 200
    kb_ids = [k["id"] for k in resp.json()["items"]]
    assert "vortex" in kb_ids
    assert "builtin" in kb_ids

    # Create new topic
    resp = client.post("/api/admin/topics", json={
        "title": "核磁共振仪操作体验",
        "description": "针对结构生物学实验人员日常谱图采集体验",
        "knowledge_base_id": "builtin",
    }, headers=headers)
    assert resp.status_code == 200
    tid = resp.json()["id"]

    # Account topics are available through the verified participant code.
    resp = client.get("/api/interview-topics")
    assert resp.status_code == 200
    titles = [t["title"] for t in resp.json()["items"]]
    assert "核磁共振仪操作体验" not in titles
    issued = client.post("/api/admin/participants/generate", json={"count": 1}, headers=headers)
    code = issued.json()["codes"][0]
    assert "核磁共振仪操作体验" in client.get(f"/api/participants/verify/{code}").json()["allowed_topics"]

    # Delete the created topic
    resp = client.delete(f"/api/admin/topics/{tid}", headers=headers)
    assert resp.status_code == 200


def test_admin_profile_update_and_empty_fields(client):
    # 1. Super admin creates a normal admin
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    super_headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    resp = client.post("/api/ops/accounts", json={
        "username": "profile_tester",
        "password": "pwd_test_123",
        "display_name": "测试员小王",
        "organization": "测试实验室",
        "title": "测试员",
        "role": "admin",
    }, headers=super_headers)
    assert resp.status_code == 200

    # 2. Login as normal admin
    resp = client.post("/api/admin/login", json={"username": "profile_tester", "password": "pwd_test_123"})
    assert resp.status_code == 200
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 3. Normal admin updates profile: empty organization and title, new display_name, show_in_consent
    resp = client.put("/api/admin/profile", json={
        "display_name": "王工",
        "organization": "",
        "title": "",
        "show_in_consent": True
    }, headers=headers)
    assert resp.status_code == 200
    updated_me = resp.json()
    assert updated_me["display_name"] == "王工"
    assert updated_me["organization"] == ""
    assert updated_me["title"] == ""
    assert updated_me["show_in_consent"] is True

    # Check via GET /api/admin/me
    resp = client.get("/api/admin/me", headers=headers)
    assert resp.status_code == 200
    me_data = resp.json()
    assert me_data["display_name"] == "王工"
    assert me_data["organization"] == ""
    assert me_data["title"] == ""
    assert me_data["show_in_consent"] is True

    # 4. display_name cannot be empty or whitespace-only
    resp = client.put("/api/admin/profile", json={
        "display_name": "   ",
        "organization": "某机构",
        "title": "顾问"
    }, headers=headers)
    assert resp.status_code == 400
    assert "姓名不能为空" in resp.json()["detail"]

    # 5. Set show_in_consent to False
    resp = client.put("/api/admin/profile", json={
        "display_name": "王工",
        "show_in_consent": False
    }, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["show_in_consent"] is False


def test_normal_admin_participant_isolation(client):
    # Super admin creates two normal admins: admin_a and admin_b
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    super_token = resp.json()["token"]
    super_headers = {"Authorization": f"Bearer {super_token}"}

    client.post("/api/ops/accounts", json={
        "username": "user_a",
        "password": "pwd_a_123",
        "display_name": "用户A",
        "role": "admin",
    }, headers=super_headers)

    client.post("/api/ops/accounts", json={
        "username": "user_b",
        "password": "pwd_b_123",
        "display_name": "用户B",
        "role": "admin",
    }, headers=super_headers)

    # Login user_a and generate 2 codes
    resp_a = client.post("/api/admin/login", json={"username": "user_a", "password": "pwd_a_123"})
    token_a = resp_a.json()["token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    resp = client.post("/api/admin/participants/generate", json={"count": 2}, headers=headers_a)
    assert resp.status_code == 200
    codes_a = resp.json()["codes"]

    # Login user_b and generate 2 codes
    resp_b = client.post("/api/admin/login", json={"username": "user_b", "password": "pwd_b_123"})
    token_b = resp_b.json()["token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    resp = client.post("/api/admin/participants/generate", json={"count": 2}, headers=headers_b)
    assert resp.status_code == 200
    codes_b = resp.json()["codes"]

    # user_a lists participants -> only sees codes_a
    resp = client.get("/api/admin/participants", headers=headers_a)
    assert resp.status_code == 200
    listed_codes_a = [item["id"] for item in resp.json()["items"]]
    for ca in codes_a:
        assert ca in listed_codes_a
    for cb in codes_b:
        assert cb not in listed_codes_a

    # user_a attempts to update user_b's code -> 403 Forbidden
    resp = client.put(f"/api/admin/participants/{codes_b[0]}", json={"name": "黑客尝试"}, headers=headers_a)
    assert resp.status_code == 403
    assert "自己创建" in resp.json()["detail"]

    # user_a attempts to delete user_b's code -> 403 Forbidden
    resp = client.delete(f"/api/admin/participants/{codes_b[0]}", headers=headers_a)
    assert resp.status_code == 403
    assert "自己创建" in resp.json()["detail"]

    # Super admin lists participants -> sees both codes_a and codes_b
    resp = client.get("/api/admin/participants", headers=super_headers)
    assert resp.status_code == 200
    all_codes = [item["id"] for item in resp.json()["items"]]
    for ca in codes_a:
        assert ca in all_codes
    for cb in codes_b:
        assert cb in all_codes

    # Super admin can update codes_b
    resp = client.put(f"/api/admin/participants/{codes_b[0]}", json={"name": "超管授权"}, headers=super_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    # Verify update persisted
    resp = client.get(f"/api/participants/verify/{codes_b[0]}")
    assert resp.status_code == 200
    assert resp.json()["participant_info"]["name"] == "超管授权"


def test_theme_palette_and_setting(client):
    # 1. Public GET /api/theme
    resp = client.get("/api/theme")
    assert resp.status_code == 200
    theme_data = resp.json()
    assert "current" in theme_data
    assert "primary" in theme_data["current"]
    assert "presets" in theme_data
    assert len(theme_data["presets"]) == 12
    assert "palette" in theme_data["current"]
    palette = theme_data["current"]["palette"]
    assert "primary_hover" in palette
    assert "gradient" in palette
    assert "bg_parchment" in palette
    assert "bg_page" in palette
    assert "primary_surface" in palette
    assert "mountain_filter" in palette
    assert "text_title" in palette
    assert palette["mountain_filter"].startswith("hue-rotate")

    # 2. Super admin or admin updates theme
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # Set to one of preset colors: 远黛蓝 #275270
    resp = client.put("/api/admin/theme", json={"primary": "#275270"}, headers=headers)
    assert resp.status_code == 200
    updated_theme = resp.json()
    assert updated_theme["theme"]["primary"] == "#275270"
    assert updated_theme["theme"]["palette"]["primary_dark"].startswith("#")

    # 3. GET /api/theme confirms persistence
    resp = client.get("/api/theme")
    assert resp.status_code == 200
    assert resp.json()["current"]["primary"] == "#275270"

    # 4. Invalid hex color should return 400
    resp = client.put("/api/admin/theme", json={"primary": "blue"}, headers=headers)
    assert resp.status_code == 400

    # Reset back to default teal #1e594a
    client.put("/api/admin/theme", json={"primary": "#1e594a"}, headers=headers)


def test_verify_participant_structured_info(client):
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    # Generate participant with structured details
    resp = client.post("/api/admin/participants/generate", json={
        "count": 1,
        "name": "张三研究员",
        "organization": "高能所",
        "title": "助理研究员",
    }, headers=headers)
    assert resp.status_code == 200
    code = resp.json()["codes"][0]

    # Verify endpoint
    resp = client.get(f"/api/participants/verify/{code}")
    assert resp.status_code == 200
    data = resp.json()
    assert "participant_info" in data
    assert data["participant_info"]["name"] == "张三研究员"
    assert data["participant_info"]["organization"] == "高能所"
    assert data["participant_info"]["title"] == "助理研究员"

    assert "admin_info" in data
    assert data["admin_info"]["name"] == "系统超级管理员"
    assert data["admin_info"]["show_in_consent"] is True


def test_admin_profile_split_consent_and_theme_binding(client):
    # 1. Super admin creates a normal admin
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    super_headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    client.post("/api/ops/accounts", json={
        "username": "split_tester",
        "password": "pwd_split_123",
        "display_name": "周工",
        "organization": "光学实验室",
        "title": "资深工程师",
        "role": "admin",
    }, headers=super_headers)

    # 2. Login as split_tester
    resp = client.post("/api/admin/login", json={"username": "split_tester", "password": "pwd_split_123"})
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Generate 1 participant code under split_tester
    resp = client.post("/api/admin/participants/generate", json={"count": 1}, headers=headers)
    assert resp.status_code == 200
    code = resp.json()["codes"][0]

    # Verify initial: organization, name, title all present
    resp = client.get(f"/api/participants/verify/{code}")
    assert resp.status_code == 200
    assert "光学实验室 周工 资深工程师" in resp.json()["administered_by"]

    # 3. Update profile: hide organization, keep title, set theme to azure #0284c7
    resp = client.put("/api/admin/profile", json={
        "display_name": "周工",
        "organization": "光学实验室",
        "title": "资深工程师",
        "show_org_in_consent": False,
        "show_title_in_consent": True,
        "theme_primary": "#0284c7",
    }, headers=headers)
    assert resp.status_code == 200
    updated = resp.json()
    assert updated["show_org_in_consent"] is False
    assert updated["show_title_in_consent"] is True
    assert updated["theme_primary"] == "#0284c7"

    # 4. Check participant list: admin_display_text dynamically updated to "周工 资深工程师"
    resp = client.get("/api/admin/participants", headers=headers)
    assert resp.status_code == 200
    item = next(p for p in resp.json()["items"] if p["id"] == code)
    assert item["admin_display_text"] == "周工 资深工程师"

    # 5. Check verify endpoint: theme_primary is #0284c7, organization is empty, title is present
    resp = client.get(f"/api/participants/verify/{code}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["admin_info"]["name"] == "周工"
    assert data["admin_info"]["theme_primary"] == "#0284c7"

    # 6. Participant creates a session using this code -> session's theme_primary must be #0284c7
    resp = client.post("/api/sessions", json={"idempotency_key": "test_sess_binding_001", "participant_id": code, "topic": "涡旋振荡器使用体验"})
    assert resp.status_code == 200
    sess_data = resp.json()
    sid = sess_data["session_id"]
    token = sess_data["token"]
    assert sess_data["theme_primary"] == "#0284c7"

    # 7. GET /api/sessions/{sid} snapshot -> study.theme_primary must be #0284c7
    resp = client.get(f"/api/sessions/{sid}", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    snapshot = resp.json()
    assert snapshot["study"]["theme_primary"] == "#0284c7"
    assert data["admin_info"]["organization"] == ""
    assert data["admin_info"]["title"] == "资深工程师"
    assert data["admin_info"]["theme_primary"] == "#0284c7"
    assert data["administered_by"] == "周工 资深工程师"


def test_admin_interview_records_isolation(client):
    # 1. Login super admin and create two admins: teacher_a and teacher_b
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    super_token = resp.json()["token"]
    super_headers = {"Authorization": f"Bearer {super_token}"}

    client.post("/api/ops/accounts", json={
        "username": "teacher_a",
        "password": "pwd_teacher_a",
        "display_name": "教师A",
        "role": "admin",
    }, headers=super_headers)

    client.post("/api/ops/accounts", json={
        "username": "teacher_b",
        "password": "pwd_teacher_b",
        "display_name": "教师B",
        "role": "admin",
    }, headers=super_headers)

    # 2. Login teacher_a and generate participant code_a
    resp_a = client.post("/api/admin/login", json={"username": "teacher_a", "password": "pwd_teacher_a"})
    headers_a = {"Authorization": f"Bearer {resp_a.json()['token']}"}
    code_a = client.post("/api/admin/participants/generate", json={"count": 1}, headers=headers_a).json()["codes"][0]

    # 3. Login teacher_b and generate participant code_b
    resp_b = client.post("/api/admin/login", json={"username": "teacher_b", "password": "pwd_teacher_b"})
    headers_b = {"Authorization": f"Bearer {resp_b.json()['token']}"}
    code_b = client.post("/api/admin/participants/generate", json={"count": 1}, headers=headers_b).json()["codes"][0]

    # 4. Verify topic creator isolation: each user only gets their own created topics
    t_a = client.post("/api/admin/topics", json={"title": "教师A专属主题", "description": "测试", "knowledge_base_id": "none"}, headers=headers_a).json()
    t_b = client.post("/api/admin/topics", json={"title": "教师B专属主题", "description": "测试", "knowledge_base_id": "none"}, headers=headers_b).json()

    topics_a = client.get("/api/admin/topics", headers=headers_a).json()["items"]
    titles_a = [t["title"] for t in topics_a]
    assert "教师A专属主题" in titles_a
    assert "教师B专属主题" not in titles_a

    topics_b = client.get("/api/admin/topics", headers=headers_b).json()["items"]
    titles_b = [t["title"] for t in topics_b]
    assert "教师B专属主题" in titles_b
    assert "教师A专属主题" not in titles_b

    # Teacher A cannot delete Teacher B's topic
    del_forbidden = client.delete(f"/api/admin/topics/{t_b['id']}", headers=headers_a)
    assert del_forbidden.status_code == 403

    # 5. Create interview session for code_a and code_b
    sess_a = client.post("/api/sessions", json={"idempotency_key": "sess_iso_a", "participant_id": code_a, "topic": "教师A专属主题"}).json()
    sid_a = sess_a["session_id"]
    token_a = sess_a["token"]
    # Participant A accepts consent
    c_resp = client.post(f"/api/sessions/{sid_a}/consent", headers={"Authorization": f"Bearer {token_a}"}, json={
        "idempotency_key": "consent_iso_a",
        "accepted": True,
        "third_party_model": True,
        "audio_processing": True,
    })
    assert c_resp.status_code == 200

    sess_b = client.post("/api/sessions", json={"idempotency_key": "sess_iso_b", "participant_id": code_b, "topic": "教师B专属主题"}).json()
    sid_b = sess_b["session_id"]
    token_b = sess_b["token"]
    c_resp_b = client.post(f"/api/sessions/{sid_b}/consent", headers={"Authorization": f"Bearer {token_b}"}, json={
        "idempotency_key": "consent_iso_b",
        "accepted": True,
        "third_party_model": True,
        "audio_processing": True,
    })
    assert c_resp_b.status_code == 200

    # 6. Verify session isolation: Sessions must remain strictly isolated by admin
    list_a = client.get("/api/research/sessions", headers=headers_a).json()["sessions"]
    sids_a = [s["session_id"] for s in list_a]
    assert sid_a in sids_a
    assert sid_b not in sids_a

    list_b = client.get("/api/research/sessions", headers=headers_b).json()["sessions"]
    sids_b = [s["session_id"] for s in list_b]
    assert sid_b in sids_b
    assert sid_a not in sids_b

    # 8. Teacher A cannot access session_b -> 403 Forbidden
    resp = client.get(f"/api/research/sessions/{sid_b}", headers=headers_a)
    assert resp.status_code == 403
    assert "自己派发" in resp.json()["detail"]

    resp = client.get(f"/api/research/sessions/{sid_b}/report", headers=headers_a)
    assert resp.status_code == 403

    resp = client.get(f"/api/research/sessions/{sid_b}/record", headers=headers_a)
    assert resp.status_code == 403

    # 9. Teacher A can access session_a's endpoints -> 200 OK
    resp = client.get(f"/api/research/sessions/{sid_a}", headers=headers_a)
    assert resp.status_code == 200

    resp = client.get(f"/api/research/sessions/{sid_a}/report", headers=headers_a)
    assert resp.status_code == 200

    resp = client.get(f"/api/research/sessions/{sid_a}/record", headers=headers_a)
    assert resp.status_code == 200

    # 9. Researcher service token can see both
    researcher_token = os.getenv("RESEARCHER_TOKEN", "synthetic-researcher-token-for-tests-only")
    res_headers = {"Authorization": f"Bearer {researcher_token}"}
    all_sessions = client.get("/api/research/sessions", headers=res_headers).json()["sessions"]
    all_sids = [s["session_id"] for s in all_sessions]
    assert sid_a in all_sids
    assert sid_b in all_sids


def test_admin_sync_state_pulse(client):
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    assert resp.status_code == 200
    headers = {"Authorization": f"Bearer {resp.json()['token']}"}

    pulse1 = client.get("/api/admin/sync-state", headers=headers)
    assert pulse1.status_code == 200
    body1 = pulse1.json()
    assert body1["unread_count"] == 0
    assert body1["pending_transfers_count"] == 0
    assert isinstance(body1["inbox_version"], str) and body1["inbox_version"]
    assert isinstance(body1["workspace_version"], str) and body1["workspace_version"]

    # Generating a participant code must advance workspace_version
    gen = client.post("/api/admin/participants/generate", json={"count": 1}, headers=headers)
    assert gen.status_code == 200
    pulse2 = client.get("/api/admin/sync-state", headers=headers)
    assert pulse2.status_code == 200
    body2 = pulse2.json()
    assert body2["workspace_version"] != body1["workspace_version"]




