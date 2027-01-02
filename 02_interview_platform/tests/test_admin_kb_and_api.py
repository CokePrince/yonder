"""Tests for Knowledge Base templates, upload & isolation, and Admin API config & quota isolation."""
import io
import os
import zipfile
import pytest


@pytest.fixture
def auth_tokens(client):
    """Fixture providing super_admin token and two normal admin tokens."""
    # 1. Super admin login
    resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    assert resp.status_code == 200, resp.text
    super_token = resp.json()["token"]
    super_headers = {"Authorization": f"Bearer {super_token}"}

    # 2. Create normal admin 1: researcher_alice
    resp = client.post("/api/ops/accounts", json={
        "username": "researcher_alice",
        "password": "pwd_alice_123",
        "display_name": "爱丽丝研究员",
        "organization": "实验室A",
        "title": "研究员",
        "role": "admin",
    }, headers=super_headers)
    assert resp.status_code in (200, 400)
    alice_login = client.post("/api/admin/login", json={"username": "researcher_alice", "password": "pwd_alice_123"})
    assert alice_login.status_code == 200
    alice_data = alice_login.json()
    alice_token = alice_data["token"]
    alice_id = alice_data["admin"]["id"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}

    # 3. Create normal admin 2: researcher_bob
    resp = client.post("/api/ops/accounts", json={
        "username": "researcher_bob",
        "password": "pwd_bob_123",
        "display_name": "鲍勃研究员",
        "organization": "实验室B",
        "title": "分析师",
        "role": "admin",
    }, headers=super_headers)
    assert resp.status_code in (200, 400)
    bob_login = client.post("/api/admin/login", json={"username": "researcher_bob", "password": "pwd_bob_123"})
    assert bob_login.status_code == 200
    bob_data = bob_login.json()
    bob_token = bob_data["token"]
    bob_id = bob_data["admin"]["id"]
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    return {
        "super_headers": super_headers,
        "alice_headers": alice_headers,
        "alice_id": alice_id,
        "bob_headers": bob_headers,
        "bob_id": bob_id,
    }


def create_dummy_kb_zip(include_path_traversal: bool = False) -> bytes:
    """Helper to create dummy knowledge base zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if include_path_traversal:
            zf.writestr("../evil_file.txt", "malicious payload")
        else:
            zf.writestr("AGENTS.md", "# Test KB Agents doc")
            zf.writestr("README.md", "# Test KB Readme")
            zf.writestr("knowledge/sources.jsonl", '{"id":"SRC-1","type":"manual"}\n')
            zf.writestr("asr/hotwords.txt", "测试热词\n")
            zf.writestr("stimuli/manifest.jsonl", '{"id":"VIS-1","interview_default":"hidden"}\n')
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Test 1: Knowledge Base Template Download
# ---------------------------------------------------------------------------

def test_kb_template_download(client):
    resp = client.get("/api/admin/knowledge-bases/template")
    assert resp.status_code == 200
    assert "zip" in resp.headers.get("content-type", "")

    # Verify zip content structure
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    filenames = zf.namelist()
    assert "AGENTS.md" in filenames
    assert "README.md" in filenames
    assert "knowledge/sources.jsonl" in filenames
    assert "knowledge/models.jsonl" in filenames
    assert "knowledge/concepts.jsonl" in filenames
    assert "knowledge/hypotheses_NOT_RESPONDENT_FACTS.jsonl" in filenames
    assert "asr/hotwords.csv" in filenames
    assert "asr/hotwords.txt" in filenames
    assert "stimuli/manifest.jsonl" in filenames

    # Verify AGENTS.md has prompt template guidance
    agents_content = zf.read("AGENTS.md").decode("utf-8")
    assert "AI Agent" in agents_content
    assert "priming_allowed" in agents_content
    assert "interview_default" in agents_content


# ---------------------------------------------------------------------------
# Test 2: Knowledge Base Upload (Validation, Security & Storage)
# ---------------------------------------------------------------------------

def test_kb_upload_and_validation(client, auth_tokens):
    alice = auth_tokens["alice_headers"]

    # 1. Reject non-zip file
    bad_file = ("test.txt", b"plain text", "text/plain")
    resp = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": bad_file},
        data={"name": "Bad File KB", "description": "Invalid"},
        headers=alice,
    )
    assert resp.status_code == 400
    assert "zip" in resp.json()["detail"]

    # 2. Reject path traversal zip
    traversal_zip = create_dummy_kb_zip(include_path_traversal=True)
    resp = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": ("traversal.zip", traversal_zip, "application/zip")},
        data={"name": "Traversal KB"},
        headers=alice,
    )
    assert resp.status_code == 400
    assert "非法路径" in resp.json()["detail"] or "路径穿越" in resp.json()["detail"]

    # 3. Successful upload of private KB
    valid_zip = create_dummy_kb_zip(include_path_traversal=False)
    resp = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": ("alice_kb.zip", valid_zip, "application/zip")},
        data={"name": "Alice私有知识库", "description": "仅Alice可用", "is_shared": "false"},
        headers=alice,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Alice私有知识库"
    assert data["is_shared"] is False
    assert data["is_owner"] is True
    assert data["owner_id"] == auth_tokens["alice_id"]


# ---------------------------------------------------------------------------
# Test 3: Knowledge Base Isolation & Deletion Permissions
# ---------------------------------------------------------------------------

def test_kb_isolation_and_permissions(client, auth_tokens):
    alice = auth_tokens["alice_headers"]
    bob = auth_tokens["bob_headers"]

    valid_zip = create_dummy_kb_zip()

    # 1. Alice creates one private KB and one shared KB
    resp_private = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": ("alice_priv.zip", valid_zip, "application/zip")},
        data={"name": "Alice独占机密库", "description": "私密", "is_shared": "false"},
        headers=alice,
    )
    assert resp_private.status_code == 200
    alice_private_id = resp_private.json()["id"]

    resp_shared = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": ("alice_pub.zip", valid_zip, "application/zip")},
        data={"name": "Alice公用共享库", "description": "全员可见", "is_shared": "true"},
        headers=alice,
    )
    assert resp_shared.status_code == 200
    alice_shared_id = resp_shared.json()["id"]

    # 2. Alice lists knowledge bases: can see builtins + her private KB + her shared KB
    resp = client.get("/api/admin/knowledge-bases", headers=alice)
    assert resp.status_code == 200
    alice_kb_ids = [k["id"] for k in resp.json()["items"]]
    assert "vortex" in alice_kb_ids
    assert "builtin" in alice_kb_ids
    assert "none" in alice_kb_ids
    assert alice_private_id in alice_kb_ids
    assert alice_shared_id in alice_kb_ids

    # 3. Bob lists knowledge bases:
    # Rule: "私有库只有本账号才能访问。返回 (is_shared == True) 或 (owner_id == current_admin['admin_id'])"
    resp = client.get("/api/admin/knowledge-bases", headers=bob)
    assert resp.status_code == 200
    bob_kb_ids = [k["id"] for k in resp.json()["items"]]
    assert "vortex" in bob_kb_ids
    assert alice_shared_id in bob_kb_ids  # Shared KB is visible to Bob
    assert alice_private_id not in bob_kb_ids  # Private KB is STRICTLY HIDDEN from Bob!

    # Check is_owner flag
    shared_kb_view = next(k for k in resp.json()["items"] if k["id"] == alice_shared_id)
    assert shared_kb_view["is_owner"] is False  # For Bob, he is not owner

    # 4. Deletion Permissions:
    # 4a. Bob attempts to delete Alice's shared KB -> 403 Forbidden
    resp = client.delete(f"/api/admin/knowledge-bases/{alice_shared_id}", headers=bob)
    assert resp.status_code == 403
    assert "只能删除自己创建" in resp.json()["detail"]

    # 4b. Bob attempts to delete system built-in KB -> 403 Forbidden
    resp = client.delete("/api/admin/knowledge-bases/vortex", headers=bob)
    assert resp.status_code == 403
    assert "系统内置" in resp.json()["detail"]

    # 4c. Alice successfully deletes her own private KB
    resp = client.delete(f"/api/admin/knowledge-bases/{alice_private_id}", headers=alice)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    # Verify it is gone
    resp = client.get("/api/admin/knowledge-bases", headers=alice)
    assert alice_private_id not in [k["id"] for k in resp.json()["items"]]


# ---------------------------------------------------------------------------
# Test 4: Admin API Configuration, Leak Prevention & Quota Isolation
# ---------------------------------------------------------------------------

def test_admin_api_config_and_leak_prevention(client, auth_tokens, monkeypatch):
    super_admin = auth_tokens["super_headers"]
    bob = auth_tokens["bob_headers"]
    bob_id = auth_tokens["bob_id"]

    # Set system-level mock defaults
    monkeypatch.setenv("LLM_API_KEY", "sk-global-system-secret-key-999")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-global-dashscope-secret-888")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("LLM_MODEL", "deepseek-flash")
    monkeypatch.setenv("DASHSCOPE_TTS_VOICE", "cosyvoice-default")

    # 1. Normal Admin (Bob) accesses API config:
    # Rule: "普通管理员无法自主获取系统默认 KEY 明文！"
    resp = client.get("/api/admin/settings/api-config", headers=bob)
    assert resp.status_code == 200
    data = resp.json()
    assert data["can_view_defaults"] is False
    assert data["llm_api_key_has_default"] is True
    assert data["llm_api_key_is_custom"] is False
    # CRITICAL: Plain secret key MUST NOT be returned!
    assert data["llm_api_key"] == ""
    assert "sk-global-system-secret-key-999" not in str(data)

    assert data["dashscope_api_key_has_default"] is True
    assert data["dashscope_api_key_is_custom"] is False
    assert data["dashscope_api_key"] == ""
    assert "sk-global-dashscope-secret-888" not in str(data)
    assert data["llm_status"] == "none"
    assert data["dashscope_status"] == "none"
    assert data["has_effective_llm"] is False
    assert data["has_effective_dashscope"] is False

    # 2. Bob configures his own custom API settings
    resp = client.put("/api/admin/settings/api-config", json={
        "llm_base_url": "https://custom.openai.azure.com",
        "llm_api_key": "sk-bob-personal-custom-key-12345",
        "llm_model": "gpt-4o-mini",
        "dashscope_api_key": "sk-bob-dashscope-voice-key-54321",
        "ai_voice": "cosyvoice-female-warm",
    }, headers=bob)
    assert resp.status_code == 200

    # 3. Bob reads back his config:
    resp = client.get("/api/admin/settings/api-config", headers=bob)
    assert resp.status_code == 200
    data = resp.json()
    assert data["llm_base_url"] == "https://custom.openai.azure.com"
    assert data["llm_model"] == "gpt-4o-mini"
    assert data["ai_voice"] == "cosyvoice-female-warm"
    assert data["llm_api_key_is_custom"] is True
    # Masked presentation for security (sk- followed by front 6 and last 6 with ******):
    assert "******" in data["llm_api_key"]
    assert data["llm_api_key"].startswith("sk-")
    assert data["llm_api_key"] != "sk-bob-personal-custom-key-12345"
    assert data["dashscope_api_key_is_custom"] is True
    assert "******" in data["dashscope_api_key"]
    assert data["llm_status"] == "personal"
    assert data["dashscope_status"] == "personal"
    assert data["has_effective_llm"] is True
    assert data["has_effective_dashscope"] is True
    assert data["is_using_personal_llm"] is True
    assert data["is_using_personal_dashscope"] is True

    # Submitting masked keys containing * or ... leaves DB keys intact
    resp = client.put("/api/admin/settings/api-config", json={
        "llm_api_key": data["llm_api_key"],
        "dashscope_api_key": data["dashscope_api_key"],
    }, headers=bob)
    assert resp.status_code == 200
    read_back = client.get("/api/admin/settings/api-config", headers=bob).json()
    assert read_back["llm_api_key"] == data["llm_api_key"]

    # 4. Super Admin can view defaults and allocate API keys to normal admin accounts,
    # but platform API key values/previews must never be exposed in api-config.
    resp = client.get("/api/admin/settings/api-config", headers=super_admin)
    assert resp.status_code == 200
    super_data = resp.json()
    assert super_data["can_view_defaults"] is True
    assert super_data["llm_status"] == "system"
    assert super_data["dashscope_status"] == "system"
    assert super_data["llm_api_key"] == ""
    assert super_data["masked_llm_key"] == ""
    assert super_data["dashscope_api_key"] == ""
    assert super_data["masked_dashscope_key"] == ""
    assert super_data["defaults"]["llm_api_key_preview"] == ""
    assert super_data["defaults"]["dashscope_api_key_preview"] == ""
    assert "sk-global-system-secret-key-999" not in str(super_data)
    assert "sk-global-dashscope-secret-888" not in str(super_data)

    # Super admin allocates quota/keys to Bob via /api/ops/accounts/{aid}
    resp = client.put(f"/api/ops/accounts/{bob_id}", json={
        "llm_model": "deepseek-reasoner",
        "llm_api_key": "sk-super-assigned-key-for-bob-777",
    }, headers=super_admin)
    assert resp.status_code == 200

    # Verify Bob's updated allocated key
    from backend.app.admin import get_effective_api_config
    import asyncio

    effective = asyncio.run(get_effective_api_config(admin_id=bob_id))
    assert effective["llm_model"] == "deepseek-reasoner"
    assert effective["llm_api_key"] == "sk-super-assigned-key-for-bob-777"
    assert effective["source"] == "admin_bound"


# ---------------------------------------------------------------------------
# Test 5: Normal Admin Initial Keys Empty and Super Admin Allocation Checkbox
# ---------------------------------------------------------------------------

def test_normal_admin_initial_keys_empty_and_super_allocation(client, auth_tokens, monkeypatch):
    super_admin = auth_tokens["super_headers"]
    monkeypatch.setenv("LLM_API_KEY", "sk-global-system-secret-key-999")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-global-dashscope-secret-888")

    # 1. Super admin creates a new normal admin without checking allocated_system_keys
    resp = client.post("/api/ops/accounts", json={
        "username": "charlie_researcher",
        "password": "Password123!",
        "display_name": "查理研究员",
        "role": "admin",
        "allocated_system_keys": False,
    }, headers=super_admin)
    assert resp.status_code == 200
    charlie = resp.json()
    charlie_id = charlie["id"]
    assert charlie["allocated_system_keys"] is False
    assert charlie["has_custom_llm_key"] is False
    assert charlie["has_custom_dashscope_key"] is False

    # Check effective API config: Charlie does NOT inherit system default keys!
    from backend.app.admin import get_effective_api_config
    import asyncio

    eff = asyncio.run(get_effective_api_config(admin_id=charlie_id))
    assert eff["llm_api_key"] == ""
    assert eff["dashscope_api_key"] == ""
    assert eff["source"] == "unconfigured"

    # 2. Super admin updates Charlie's account checking allocated_system_keys = True
    resp = client.put(f"/api/ops/accounts/{charlie_id}", json={
        "allocated_system_keys": True,
    }, headers=super_admin)
    assert resp.status_code == 200
    assert resp.json()["admin"]["allocated_system_keys"] is True

    # Now Charlie inherits system default keys
    eff_allocated = asyncio.run(get_effective_api_config(admin_id=charlie_id))
    assert eff_allocated["llm_api_key"] == "sk-global-system-secret-key-999"
    assert eff_allocated["dashscope_api_key"] == "sk-global-dashscope-secret-888"
    assert eff_allocated["source"] == "allocated_default"


# ---------------------------------------------------------------------------
# Test 6: Fetch Models and Voice Preview Endpoints
# ---------------------------------------------------------------------------

def test_admin_fetch_llm_models(client, auth_tokens, monkeypatch):
    super_admin = auth_tokens["super_headers"]

    # 1. Without key -> 400
    resp = client.post("/api/admin/llm/models", json={"base_url": "https://api.deepseek.com", "api_key": ""}, headers=super_admin)
    assert resp.status_code == 400
    assert "未配置有效 API Key" in resp.json()["detail"]

    # 2. Mock urllib.request.urlopen to return model list
    class MockResponse:
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc_val, exc_tb):
            pass
        def read(self):
            return b'{"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]}'

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=8: MockResponse())

    resp = client.post("/api/admin/llm/models", json={
        "base_url": "https://api.deepseek.com",
        "api_key": "sk-test-key",
    }, headers=super_admin)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "deepseek-chat" in data["models"]
    assert "deepseek-reasoner" in data["models"]


def test_admin_preview_voice_validation(client, auth_tokens):
    super_admin = auth_tokens["super_headers"]

    # Key missing -> 400
    resp = client.post("/api/admin/voice/preview", json={
        "voice": "cosyvoice-v3.5-flash-vd-bailian-00c6be813c0c42a9816d734b5a2e97ff",
        "dashscope_api_key": "",
    }, headers=super_admin)
    assert resp.status_code == 400
    assert "未配置有效百炼 API Key" in resp.json()["detail"]


def test_admin_voice_voices_list(client, auth_tokens):
    super_admin = auth_tokens["super_headers"]

    resp = client.post("/api/admin/voice/voices", json={}, headers=super_admin)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert isinstance(data["voices"], list)
    voice_ids = [v["id"] for v in data["voices"]]
    assert "cosyvoice-v3.5-flash-vd-bailian-00c6be813c0c42a9816d734b5a2e97ff" in voice_ids
    # Verify legacy and invalid system voices are excluded
    assert "cosyvoice-v1" not in voice_ids
    assert "longanyang" not in voice_ids
    assert "longanhuan" not in voice_ids
    assert "longxiaochun" not in voice_ids
    assert "longwanwan" not in voice_ids


def test_researcher_authorization_with_admin_and_researcher_token(client, auth_tokens):
    super_admin = auth_tokens["super_headers"]
    alice = auth_tokens["alice_headers"]

    # 1. Admin Bearer token can access researcher endpoint (/api/research/sessions)
    resp = client.get("/api/research/sessions", headers=alice)
    assert resp.status_code == 200

    resp = client.get("/api/research/sessions", headers=super_admin)
    assert resp.status_code == 200

    # 2. RESEARCHER_TOKEN Bearer token works
    researcher_token = os.getenv("RESEARCHER_TOKEN", "synthetic-researcher-token-for-tests-only")
    resp = client.get("/api/research/sessions", headers={"Authorization": f"Bearer {researcher_token}"})
    assert resp.status_code == 200

    # 3. Invalid token fails with 401
    resp = client.get("/api/research/sessions", headers={"Authorization": "Bearer invalid-token-xyz"})
    assert resp.status_code == 401


def test_mask_api_key_variations():
    from backend.app.admin import mask_api_key

    # sk- long
    assert mask_api_key("sk-123456abcdef789012") == "sk-123456******789012"
    # sk- short (<= 12)
    assert mask_api_key("sk-abcdef1234") == "sk-abc***234"
    # non-sk long
    assert mask_api_key("123456abcdef789012") == "123456******789012"
    # non-sk short
    assert mask_api_key("abcdef1234") == "abc***234"
    # empty or None
    assert mask_api_key("") == ""
    assert mask_api_key(None) == ""
