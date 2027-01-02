"""Targeted tests for KB ZIP parser, interview_guide persistence/APIs, and session runtime wiring."""
from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest

from backend.app.kb_parser import (
    parse_kb_zip_deterministic,
    parse_kb_zip_with_fallback,
    resolve_extracted_root,
)
from backend.app.knowledge_provider import KnowledgeCatalog
from backend.app.resources.build_template import build_template_zip


COFFEE_DIR = Path(__file__).resolve().parents[2] / "03_domain_knowledge" / "examples" / "coffee_knowledge"


@pytest.fixture
def admin_headers(client):
    """Return super_admin and two normal admin auth headers."""
    super_resp = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"})
    assert super_resp.status_code == 200, super_resp.text
    super_h = {"Authorization": f"Bearer {super_resp.json()['token']}"}

    def ensure_admin(username: str, password: str, display_name: str):
        client.post(
            "/api/ops/accounts",
            json={
                "username": username,
                "password": password,
                "display_name": display_name,
                "role": "admin",
                "allocated_system_keys": False,
            },
            headers=super_h,
        )
        login = client.post("/api/admin/login", json={"username": username, "password": password})
        assert login.status_code == 200, login.text
        data = login.json()
        return {"Authorization": f"Bearer {data['token']}"}, data["admin"]["id"]

    u1_h, u1_id = ensure_admin("kb_tester_one", "Pass123456!", "知识库测试员一")
    u2_h, u2_id = ensure_admin("kb_tester_two", "Pass123456!", "知识库测试员二")
    return {
        "super": super_h,
        "u1": u1_h,
        "u1_id": u1_id,
        "u2": u2_h,
        "u2_id": u2_id,
    }


def make_zip(entries: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in entries.items():
            zf.writestr(path, content)
    return buf.getvalue()


def zip_directory(root: Path, prefix: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(root.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(root).as_posix()
                zf.writestr(f"{prefix}{rel}", file_path.read_bytes())
    return buf.getvalue()


def test_transfer_merges_configured_topic_before_first_interview(client, admin_headers):
    sender, receiver = admin_headers["u1"], admin_headers["u2"]
    title = f"配置主题-{uuid4().hex[:6]}"
    configuration = {"title": title, "description": "相同的访谈说明"}
    source = client.post("/api/admin/topics", headers=sender, json=configuration)
    target = client.post("/api/admin/topics", headers=receiver, json=configuration)
    assert source.status_code == target.status_code == 200
    issued = client.post("/api/admin/participants/generate", headers=sender, json={
        "count": 1, "allowed_topic_mode": "custom", "allowed_topics": [title], "default_topic": title,
    })
    code = issued.json()["codes"][0]
    transfer = client.post("/api/admin/transfers", headers=sender, json={
        "participant_ids": [code], "target_username": "kb_tester_two",
    })
    route = f"/api/admin/transfers/{transfer.json()['transfer_id']}"
    preview = client.get(f"{route}/merge-preview", headers=receiver).json()
    assert preview["topics"] == [{"id": target.json()["id"], "name": title}]
    assert preview["knowledge_bases"] == []
    accepted = client.post(f"{route}/action", headers=receiver, json={
        "action": "accept", "merge_token": preview["merge_token"],
    })
    assert accepted.status_code == 200, accepted.text
    verified = client.get(f"/api/participants/verify/{code}").json()
    assert verified["allowed_topics"] == [title]
    assert verified["default_topic"] == title
    receiver_topics = client.get("/api/admin/topics", headers=receiver).json()["items"]
    assert [topic["id"] for topic in receiver_topics if topic["title"].startswith(title)] == [target.json()["id"]]


# ---------------------------------------------------------------------------
# 1. Deterministic Parser Tests
# ---------------------------------------------------------------------------

def test_deterministic_parse_standard_template_zip(tmp_path):
    zip_path = tmp_path / "template.zip"
    zip_bytes = build_template_zip(zip_path)

    res = parse_kb_zip_with_fallback(zip_bytes, filename="knowledge_base_template.zip")
    assert res["parse_method"] == "deterministic"
    assert res["llm_used"] is False
    assert res["llm_notice"] == ""
    assert res["name"] == "实验室混匀仪领域知识库（标准模板）"
    assert res["domain"] == "实验室混匀仪"
    assert "标准领域知识库模板" in res["description"]
    assert "迷你点动型" in res["interview_guide"]
    assert "去预设诱导" in res["interview_guide"]
    assert res["suggested_topic_title"] == "实验室混匀仪使用体验"
    assert res["stats"]["has_manifest"] is True
    assert res["stats"]["has_interview_guide_file"] is True
    assert res["stats"]["families_count"] == 2
    assert res["stats"]["concepts_count"] == 3
    assert res["stats"]["models_count"] == 2
    assert res["stats"]["usage_count"] == 2
    assert res["stats"]["photos_count"] == 0
    assert res["stats"]["files_count"] >= 14


def test_deterministic_parse_nested_root_and_macosx_ignored():
    nested_zip = make_zip({
        "__MACOSX/._my_kb": b"junk",
        "__MACOSX/my_kb/._manifest.json": b"junk",
        "my_kb/.DS_Store": b"junk",
        "my_kb/manifest.json": json.dumps({
            "schema_version": 1,
            "kb_id": "centrifuge-kb",
            "name": "离心机领域知识库",
            "domain": "台式离心机",
            "description": "涵盖高速微量离心机与低速大容量离心机的术语与背景。",
            "topic_aliases": ["离心机使用体验"],
        }, ensure_ascii=False),
        "my_kb/knowledge/interview_guide.md": "# 离心机访谈指引\n优先了解转子类型与离心管规格。",
        "my_kb/knowledge/families.jsonl": '{"id":"F1","label":"高速微量型"}\n',
        "my_kb/stimuli/photos/p1.jpg": b"\xff\xd8\xff\xe0fakejpg",
    })
    res = parse_kb_zip_with_fallback(nested_zip, filename="nested.zip")
    assert res["parse_method"] == "deterministic"
    assert res["name"] == "离心机领域知识库"
    assert res["domain"] == "台式离心机"
    assert "转子类型" in res["interview_guide"]
    assert res["stats"]["families_count"] == 1
    assert res["stats"]["photos_count"] == 1
    assert res["stats"]["has_manifest"] is True
    assert res["stats"]["has_interview_guide_file"] is True
    # __MACOSX and .DS_Store excluded
    assert res["stats"]["files_count"] == 4


def test_parser_rejects_path_traversal_and_bad_zip():
    with pytest.raises(ValueError, match="非法路径"):
        parse_kb_zip_deterministic(make_zip({"../escape.txt": "bad"}))

    with pytest.raises(ValueError, match="非法路径"):
        parse_kb_zip_deterministic(make_zip({"/abs/path.txt": "bad"}))

    with pytest.raises(ValueError, match="无法解析"):
        parse_kb_zip_deterministic(b"not-a-zip")


# ---------------------------------------------------------------------------
# 2. LLM Fallback & Graceful Basic Fallback Tests
# ---------------------------------------------------------------------------

def test_llm_fallback_and_hybrid_preservation(monkeypatch):
    # Minimal zip with families & concepts, missing manifest, description, and guide
    incomplete_zip = make_zip({
        "knowledge/families.jsonl": (
            '{"id":"FAM-DRIP","label":"滴滤咖啡机","aliases":["美式机"],"description":"滤纸滴滤冲煮"}\n'
            '{"id":"FAM-ESPRESSO","label":"半自动意式机","aliases":["意式咖啡机"],"description":"高压萃取浓缩"}\n'
        ),
        "knowledge/concepts.jsonl": '{"id":"C1","category":"device","canonical":"咖啡机","aliases":["coffee maker"]}\n',
    })

    # Case A: No LLM config -> graceful fallback_basic
    basic_res = parse_kb_zip_with_fallback(incomplete_zip, filename="coffee_raw.zip", llm_config=None)
    assert basic_res["parse_method"] == "fallback_basic"
    assert basic_res["llm_used"] is False
    assert "未检测到可用 LLM API 配置" in basic_res["llm_notice"]
    assert "滴滤咖啡机" in basic_res["interview_guide"]
    assert "半自动意式机" in basic_res["interview_guide"]
    assert "咖啡机" in basic_res["domain"]

    # Case B: Valid LLM config with 404 on first URL then success with markdown-fenced JSON
    called_urls = []

    class FakeResp:
        def __init__(self, payload: dict):
            self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._data

    def fake_urlopen(req, timeout=25):
        called_urls.append(req.full_url)
        if req.full_url.endswith("/chat/completions") and "/v1/" not in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        llm_json = {
            "name": "家用咖啡机领域知识库",
            "domain": "家用咖啡机",
            "description": "面向家用咖啡机用户体验访谈的知识库，涵盖滴滤式与半自动意式机型分类。",
            "interview_guide": "## 咖啡机访谈指引\n1. 先了解受访者使用滴滤咖啡机还是半自动意式机。\n2. 不预设清洗困难等痛点。",
            "suggested_topic_title": "家用咖啡机使用体验",
        }
        return FakeResp({
            "choices": [
                {"message": {"content": f"```json\n{json.dumps(llm_json, ensure_ascii=False)}\n```"}}
            ]
        })

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    llm_cfg = {
        "llm_api_key": "sk-test-admin-key",
        "llm_base_url": "https://mock-llm.example.com",
        "llm_model": "deepseek-chat",
    }
    llm_res = parse_kb_zip_with_fallback(incomplete_zip, filename="coffee_raw.zip", llm_config=llm_cfg)
    assert llm_res["parse_method"] == "llm_fallback"
    assert llm_res["llm_used"] is True
    assert llm_res["llm_notice"] == ""
    assert llm_res["name"] == "家用咖啡机领域知识库"
    assert llm_res["domain"] == "家用咖啡机"
    assert "半自动意式机" in llm_res["interview_guide"]
    assert len(called_urls) == 2
    assert called_urls[1].endswith("/v1/chat/completions")

    # Case C: Hybrid - zip already has explicit interview_guide.md, LLM should NOT overwrite it
    hybrid_zip = make_zip({
        "knowledge/interview_guide.md": "# 用户手写指引\n保留此显式访谈指引不可被覆盖。",
        "knowledge/families.jsonl": '{"id":"FAM-DRIP","label":"滴滤咖啡机"}\n',
    })
    hybrid_res = parse_kb_zip_with_fallback(hybrid_zip, filename="hybrid.zip", llm_config=llm_cfg)
    assert hybrid_res["parse_method"] == "hybrid"
    assert hybrid_res["llm_used"] is True
    assert "保留此显式访谈指引不可被覆盖" in hybrid_res["interview_guide"]
    assert hybrid_res["domain"] == "家用咖啡机"

    # Case D: LLM failure -> graceful fallback_basic with notice
    def fail_urlopen(req, timeout=25):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", fail_urlopen)
    err_res = parse_kb_zip_with_fallback(incomplete_zip, filename="coffee_raw.zip", llm_config=llm_cfg)
    assert err_res["parse_method"] == "fallback_basic"
    assert err_res["llm_used"] is False
    assert "connection refused" in err_res["llm_notice"]


# ---------------------------------------------------------------------------
# 3. Admin API End-to-End Tests (template, parse-preview, upload, PUT, DELETE)
# ---------------------------------------------------------------------------

def test_admin_kb_template_and_default_vortex_guide(client, admin_headers):
    # Template contains manifest.json and knowledge/interview_guide.md
    resp = client.get("/api/admin/knowledge-bases/template")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert "manifest.json" in names
    assert "knowledge/interview_guide.md" in names
    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["interview_guide_file"] == "knowledge/interview_guide.md"

    # Default vortex KB has domain and non-empty interview_guide
    kbs = client.get("/api/admin/knowledge-bases", headers=admin_headers["super"]).json()["items"]
    vortex = next(k for k in kbs if k["id"] == "vortex")
    assert vortex["domain"] == "涡旋振荡器"
    assert len(vortex["interview_guide"]) > 30


def test_admin_parse_preview_upload_edit_and_delete(client, admin_headers, tmp_path):
    u1 = admin_headers["u1"]
    u2 = admin_headers["u2"]
    super_h = admin_headers["super"]

    template_bytes = build_template_zip(tmp_path / "tpl.zip")

    # 1. parse-preview on standard template -> deterministic
    prev = client.post(
        "/api/admin/knowledge-bases/parse-preview",
        files={"file": ("knowledge_base_template.zip", template_bytes, "application/zip")},
        headers=u1,
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["parse_method"] == "deterministic"
    assert pdata["llm_used"] is False
    assert pdata["stats"]["has_interview_guide_file"] is True

    # 2. upload without passing name/description/guide -> auto-populated from zip
    up = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": ("auto_kb.zip", template_bytes, "application/zip")},
        data={"is_shared": "true"},
        headers=u1,
    )
    assert up.status_code == 200, up.text
    kb = up.json()
    kb_id = kb["id"]
    assert kb["name"] == "实验室混匀仪领域知识库（标准模板）"
    assert kb["domain"] == "实验室混匀仪"
    assert "迷你点动型" in kb["interview_guide"]
    assert kb["suggested_topic_title"] == "实验室混匀仪使用体验"

    # Disk sync check
    guide_on_disk = resolve_extracted_root(Path(kb["file_path"])) / "knowledge" / "interview_guide.md"
    assert guide_on_disk.is_file()
    assert "迷你点动型" in guide_on_disk.read_text(encoding="utf-8")

    # 3. PUT edit by non-owner normal admin -> 403
    forbid = client.put(
        f"/api/admin/knowledge-bases/{kb_id}",
        json={"interview_guide": "非法篡改"},
        headers=u2,
    )
    assert forbid.status_code == 403

    # 4. PUT edit by owner -> 200 + updates DB and disk
    edited_guide = "# 更新后的混匀仪访谈指引\n重点了解不同转速档位切换体验。"
    edit = client.put(
        f"/api/admin/knowledge-bases/{kb_id}",
        json={
            "name": "混匀仪专研库v2",
            "domain": "混匀设备",
            "description": "更新后的描述",
            "interview_guide": edited_guide,
            "suggested_topic_title": "混匀设备使用体验",
            "is_shared": False,
        },
        headers=u1,
    )
    assert edit.status_code == 200, edit.text
    updated = edit.json()
    assert updated["name"] == "混匀仪专研库v2"
    assert updated["domain"] == "混匀设备"
    assert updated["interview_guide"] == edited_guide
    assert updated["is_shared"] is False
    assert guide_on_disk.read_text(encoding="utf-8") == edited_guide

    # 5. System KB edit rules: normal admin blocked; super_admin allowed on vortex, blocked on 'none' and is_shared=False
    assert client.put("/api/admin/knowledge-bases/vortex", json={"domain": "改名"}, headers=u1).status_code == 403
    assert client.put("/api/admin/knowledge-bases/none", json={"name": "改名"}, headers=super_h).status_code == 400
    assert client.put("/api/admin/knowledge-bases/vortex", json={"is_shared": False}, headers=super_h).status_code == 400

    # 6. Link topic to custom KB, then delete KB -> topic knowledge_base_id resets to "none"
    topic_resp = client.post(
        "/api/admin/topics",
        json={
            "title": f"待解绑主题-{uuid4().hex[:6]}",
            "description": "测试删除知识库自动解绑",
            "knowledge_base_id": kb_id,
        },
        headers=u1,
    )
    assert topic_resp.status_code == 200, topic_resp.text
    tid = topic_resp.json()["id"]

    del_resp = client.delete(f"/api/admin/knowledge-bases/{kb_id}", headers=u1)
    assert del_resp.status_code == 200, del_resp.text

    topics = client.get("/api/admin/topics", headers=u1).json()["items"]
    linked = next(t for t in topics if t["id"] == tid)
    assert linked["knowledge_base_id"] == "none"
    client.delete(f"/api/admin/topics/{tid}", headers=u1)


# ---------------------------------------------------------------------------
# 4. Runtime Wiring Tests (POST /api/sessions -> study.purpose, study.interview_guide, custom KB binding)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("merge_case", ["both", "knowledge_only", "separate", "different_package"])
def test_session_creation_wires_topic_purpose_guide_and_custom_kb(client, api_module, admin_headers, monkeypatch, merge_case):
    pytest.importorskip("domain_knowledge")
    u1 = admin_headers["u1"]
    super_h = admin_headers["super"]

    # 1. Default vortex topic freezes description -> purpose and vortex interview_guide -> study.interview_guide
    vortex_sess = client.post(
        "/api/sessions",
        json={"idempotency_key": str(uuid4()), "topic": "涡旋振荡器使用体验"},
    )
    assert vortex_sess.status_code == 200, vortex_sess.text
    vs = vortex_sess.json()
    v_headers = {"Authorization": f"Bearer {vs['token']}"}
    try:
        state = client.get(f"/api/sessions/{vs['session_id']}", headers=v_headers).json()
        assert "涡旋振荡器" in state["study"]["purpose"]
        assert len(state["study"].get("interview_guide", "")) > 20
        assert state["study"]["knowledge_binding"]["status"] == "bound"
        assert state["study"]["knowledge_binding"]["admin_kb_id"] == "vortex"
    finally:
        client.delete(f"/api/sessions/{vs['session_id']}", headers=v_headers)

    # 2. Custom uploaded KB (coffee_knowledge packaged with nested root folder) + custom topic
    coffee_zip = zip_directory(COFFEE_DIR, prefix="coffee_pkg/")
    custom_guide = "# 咖啡机专属访谈指引\n1. 先了解磨豆与萃取流程。\n2. 严禁预设温度不稳定。"
    metadata = {
        "name": f"自定义咖啡机知识库-{uuid4().hex[:6]}",
        "domain": "家用咖啡机",
        "description": "自定义上传的咖啡机领域包",
        "interview_guide": custom_guide,
    }
    up = client.post(
        "/api/admin/knowledge-bases/upload",
        files={"file": ("coffee_custom.zip", coffee_zip, "application/zip")},
        data={**metadata, "is_shared": "true"},
        headers=u1,
    )
    assert up.status_code == 200, up.text
    custom_kb_id = up.json()["id"]

    topic_title = f"咖啡机深度访谈-{uuid4().hex[:6]}"
    topic_purpose = "深入了解家庭用户从选豆、研磨到萃取清洗的真实操作习惯与困扰。"
    t_resp = client.post(
        "/api/admin/topics",
        json={
            "title": topic_title,
            "description": topic_purpose,
            "knowledge_base_id": custom_kb_id,
        },
        headers=u1,
    )
    assert t_resp.status_code == 200, t_resp.text
    tid = t_resp.json()["id"]
    p_resp = client.post("/api/admin/participants/generate", headers=u1, json={"count": 1})
    code = p_resp.json()["codes"][0]

    sess_resp = client.post(
        "/api/sessions",
        json={"idempotency_key": str(uuid4()), "topic": topic_title, "participant_id": code},
    )
    assert sess_resp.status_code == 200, sess_resp.text
    sd = sess_resp.json()
    s_headers = {"Authorization": f"Bearer {sd['token']}"}
    try:
        state = client.get(f"/api/sessions/{sd['session_id']}", headers=s_headers).json()
        assert state["study"]["title"] == topic_title
        assert state["study"]["purpose"] == topic_purpose
        assert state["study"]["interview_guide"] == custom_guide
        binding = state["study"]["knowledge_binding"]
        assert binding["status"] == "bound"
        assert binding["kb_id"] == "coffee-demo"
        assert binding["admin_kb_id"] == custom_kb_id
        assert binding.get("file_path")

        kb_info = client.get(f"/api/sessions/{sd['session_id']}/knowledge", headers=s_headers).json()
        assert kb_info["available"] is True
        assert kb_info["description"]["kb_id"] == "coffee-demo"

        u2 = admin_headers["u2"]
        if merge_case == "knowledge_only":
            shared_config = client.post("/api/admin/topics", headers=u2, json={
                "title": f"{topic_title}（共享库配置）", "knowledge_base_id": custom_kb_id,
            })
            assert shared_config.status_code == 200, shared_config.text
            private_kb_id = shared_config.json()["knowledge_base_id"]
        else:
            receiver_upload = client.post("/api/admin/knowledge-bases/upload", headers=u2, data=metadata,
                                          files={"file": ("coffee_custom.zip", coffee_zip, "application/zip")})
            assert receiver_upload.status_code == 200, receiver_upload.text
            private_kb_id = receiver_upload.json()["id"]
            if merge_case == "different_package":
                (Path(receiver_upload.json()["file_path"]) / "extra-asset.txt").write_text("changed asset", encoding="utf-8")
        target_topic = client.post("/api/admin/topics", headers=u2, json={
            "title": topic_title, "description": topic_purpose,
            "knowledge_base_id": "none" if merge_case == "knowledge_only" else private_kb_id,
        }).json()
        assert target_topic["id"] != tid
        assert private_kb_id != custom_kb_id
        assert client.put(f"/api/admin/participants/{code}", headers=u1, json={
            "allowed_topic_mode": "custom", "allowed_topics": [],
        }).status_code == 200
        assert client.put(f"/api/admin/knowledge-bases/{custom_kb_id}", headers=u1, json={
            "interview_guide": "来源方后来修改的指引",
        }).status_code == 200
        assert client.post(f"/api/sessions/{sd['session_id']}/consent", headers=s_headers, json={
            "idempotency_key": str(uuid4()), "accepted": True,
        }).status_code == 200
        assert client.post(f"/api/sessions/{sd['session_id']}/control", headers=s_headers, json={
            "idempotency_key": str(uuid4()), "action": "end",
        }).status_code == 200
        transfer = client.post("/api/admin/transfers", headers=u1, json={
            "participant_ids": [code], "target_username": "kb_tester_two",
        })
        assert transfer.status_code == 200, transfer.text
        transfer_id = transfer.json()["transfer_id"]
        preview_path = f"/api/admin/transfers/{transfer_id}/merge-preview"
        action_path = f"/api/admin/transfers/{transfer_id}/action"
        assert client.get(preview_path, headers=u1).status_code == 403
        preview = client.get(preview_path, headers=u2).json()
        assert [item["id"] for item in preview["topics"]] == (
            [target_topic["id"]] if merge_case in {"both", "separate"} else [])
        assert [item["id"] for item in preview["knowledge_bases"]] == (
            [] if merge_case == "different_package" else [private_kb_id])
        assert bool(preview["merge_token"]) == (merge_case != "different_package")
        payload = {"action": "accept"}
        if merge_case in {"both", "knowledge_only"}:
            payload["merge_token"] = preview["merge_token"]
        if merge_case == "both":
            topic_url = f"/api/admin/topics/{target_topic['id']}"
            assert client.put(topic_url, headers=u2, json={"description": "接收方更新后的说明"}).status_code == 200
            assert client.post(action_path, headers=u2, json=payload).status_code == 409
            assert client.get(f"/api/research/sessions/{sd['session_id']}", headers=u1).status_code == 200
            assert client.put(topic_url, headers=u2, json={"description": topic_purpose}).status_code == 200
        accepted = client.post(action_path, headers=u2, json=payload)
        assert accepted.status_code == 200, accepted.text

        expected_title = topic_title if merge_case == "both" else f"{topic_title}（转入）"
        copied_topic = next(t for t in client.get("/api/admin/topics", headers=u2).json()["items"]
                            if t["title"] == expected_title)
        assert (copied_topic["id"] == target_topic["id"]) == (merge_case == "both")
        assert (copied_topic["knowledge_base_id"] == private_kb_id) == (merge_case in {"both", "knowledge_only"})
        copied_kb = next(k for k in client.get("/api/admin/knowledge-bases", headers=u2).json()["items"]
                         if k["id"] == copied_topic["knowledge_base_id"])
        assert copied_kb["is_owner"] and not copied_kb["is_shared"]
        assert copied_kb["file_path"] != up.json()["file_path"]
        verified = client.get(f"/api/participants/verify/{code}").json()
        assert verified["allowed_topics"] == [copied_topic["title"]]
        moved = client.get(f"/api/sessions/{sd['session_id']}", headers=s_headers).json()["study"]
        assert moved["title"] == topic_title
        assert moved["topic_id"] == copied_topic["id"]
        assert moved["knowledge_binding"]["admin_kb_id"] == copied_kb["id"]
        assert moved["knowledge_binding"]["kb_version"] == binding["kb_version"]
        assert moved["interview_guide"] == custom_guide
        assert client.delete(f"/api/admin/topics/{copied_topic['id']}", headers=u2).status_code == 409
        assert client.delete(f"/api/admin/knowledge-bases/{copied_kb['id']}", headers=u2).status_code == 409
        assert client.put(f"/api/admin/knowledge-bases/{copied_kb['id']}", headers=u2, json={
            "interview_guide": "接收方修改的指引",
        }).status_code == 200
        original_guide_file = resolve_extracted_root(Path(up.json()["file_path"])) / "knowledge" / "interview_guide.md"
        assert original_guide_file.read_text(encoding="utf-8") == "来源方后来修改的指引"
        assert client.delete(f"/api/admin/knowledge-bases/{custom_kb_id}", headers=u1).status_code == 200

        # Simulate server restart with fresh KnowledgeCatalog -> lazy loads from binding.file_path!
        fresh_catalog = KnowledgeCatalog()
        monkeypatch.setitem(api_module.app.state._state, "knowledge_catalog", fresh_catalog)
        kb_info_after_restart = client.get(f"/api/sessions/{sd['session_id']}/knowledge", headers=s_headers).json()
        assert kb_info_after_restart["available"] is True
        assert kb_info_after_restart["description"]["kb_id"] == "coffee-demo"
        assert kb_info_after_restart["description"]["interview_guide"].splitlines() == custom_guide.splitlines()

        retake = client.post("/api/sessions", json={
            "idempotency_key": str(uuid4()), "participant_id": code, "topic": copied_topic["title"],
        })
        assert retake.status_code == 200, retake.text
        renewed = retake.json()
        renewed_headers = {"Authorization": f"Bearer {renewed['token']}"}
        renewed_path = f"/api/sessions/{renewed['session_id']}"
        renewed_study = client.get(renewed_path, headers=renewed_headers).json()["study"]
        assert renewed_study["knowledge_binding"]["admin_kb_id"] == copied_kb["id"]
        assert renewed_study["interview_guide"] == "接收方修改的指引"
        client.delete(renewed_path, headers=renewed_headers)
    finally:
        client.delete(f"/api/sessions/{sd['session_id']}", headers=s_headers)
        client.delete(f"/api/admin/topics/{tid}", headers=super_h)
        client.delete(f"/api/admin/knowledge-bases/{custom_kb_id}", headers=super_h)
