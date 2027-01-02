import base64
import io
import json
from datetime import datetime, timedelta
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest
from PIL import Image, ImageDraw

from test_all_components_flow import display
from test_components_runtime import action
from test_local_loop import native, send
from test_media_duration import upload, videos, wav


def admin_for(client, *, real_config=None):
    super_admin = client.post("/api/admin/login", json={"username": "admin", "password": "admin123456"}).json()
    username, password = "analysis_" + uuid4().hex[:8], "topic_test_password"
    response = client.post("/api/ops/accounts", headers={"Authorization": "Bearer " + super_admin["token"]}, json={
        "username": username, "password": password, "display_name": username, "role": "admin",
        **(real_config or {"llm_api_key": "synthetic-topic-key", "llm_model": "synthetic-topic-model"}),
    })
    assert response.status_code == 200, response.text
    response = client.post("/api/admin/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def make_interview(client, admin, topic, *, external=True):
    topics = client.get("/api/admin/topics", headers=admin).json()["items"]
    if not any(item["title"] == topic for item in topics):
        configured = client.post("/api/admin/topics", headers=admin, json={"title": topic})
        assert configured.status_code == 200, configured.text
    participant = client.post("/api/admin/participants/generate", headers=admin, json={"count": 1}).json()["codes"][0]
    response = client.post("/api/sessions", json={"idempotency_key": uuid4().hex, "participant_id": participant, "topic": topic})
    assert response.status_code == 200, response.text
    session = response.json()
    sid = session["session_id"]
    prefix, headers = f"/api/sessions/{sid}", {"Authorization": "Bearer " + session["token"]}
    response = client.post(prefix + "/consent", headers=headers, json={
        "idempotency_key": uuid4().hex, "accepted": True, "third_party_model": external, "image_upload": True,
    })
    assert response.status_code == 200, response.text
    return sid, (prefix, headers)


def annotate(client, session, native):
    prefix, headers = session
    image = Image.new("RGB", (200, 120), "white")
    ImageDraw.Draw(image).ellipse((20, 24, 140, 72), outline="#17836b", width=4)
    png = io.BytesIO()
    image.save(png, format="PNG")
    response = client.post(prefix + "/images/upload", headers=headers, data={"idempotency_key": uuid4().hex},
                           files={"file": ("overlay.png", png.getvalue(), "image/png")})
    assert response.status_code == 200, response.text
    asset = response.json()["images"][-1]["asset_id"]
    component = display(client, session, native, "C04", "T2", {"title": "找出容易松动的位置"})
    assert action(client, session, component, "rendered").status_code == 200
    data = {"asset_id": asset, "annotation_asset_id": asset, "source_asset_id": asset, "source_kind": "session",
            "strokes": [[{"x": .1, "y": .2}, {"x": .7, "y": .6}]]}
    response = action(client, session, component, "submitted", data=data)
    assert response.status_code == 200, response.text
    return asset


def test_topic_sources_and_downloads(client, native, monkeypatch):
    from backend.app import local_loop, topic_analysis as module

    async def interview_adapter(*_):
        return native

    monkeypatch.setattr(local_loop, "_resolve_turn_adapter", interview_adapter)
    topic = "固定夹与噪音 " + uuid4().hex[:6]
    admin, other_admin = admin_for(client), admin_for(client)
    sid, annotated = make_interview(client, admin, topic)
    asset = annotate(client, annotated, native)
    sid2, second = make_interview(client, admin, topic)
    assert send(client, second, "另一个访谈提到低速模式很安静").status_code == 200
    denied, private = make_interview(client, admin, topic, external=False)
    prefix, headers = private
    response = client.post(prefix + "/messages", headers=headers,
                           json={"idempotency_key": uuid4().hex, "modality": "text", "text": "无需送给模型的文字"})
    assert response.status_code == 200, response.text
    outside, _ = make_interview(client, other_admin, topic)
    unrelated, _ = make_interview(client, admin, "不同主题")
    summaries = {s["session_id"]: s for s in client.get("/api/research/sessions?summary=true", headers=admin).json()["sessions"]}
    assert sid in summaries and outside not in summaries
    assert summaries[sid]["analysis_unavailable_reason"] is None and "events" not in summaries[sid]
    assert summaries[denied]["analysis_unavailable_reason"] == "未授权第三方模型处理"
    requests = []

    async def model(_, config, system, user, maximum):
        assert config["llm_api_key"] == "synthetic-topic-key"
        assert config["llm_model"] == "synthetic-topic-model"
        requests.append(user)
        entries = json.loads(user.split("\n", 1)[1])
        annotation = next(entry for entry in entries if entry.get("component") == "C04")
        assert annotation["session_status"] == "active" and not annotation["source_corrected"]
        assert annotation["has_image"] and annotation["result"]["stroke_count"] == 1
        assert annotation["result"]["stroke_bounds_x_min_y_min_x_max_y_max"] == [[.1, .2, .7, .6]]
        assert asset not in user and "无需送给模型" not in user
        return module.Analysis(sections=[module.Section(title="固定夹的位置", findings=[
            module.Finding(text="受访者提交了固定夹位置的圈画。", sources=[annotation["id"], "不存在的编号"])
        ])], figures=[annotation["id"]])

    monkeypatch.setattr(module, "_completion", model)
    path = "/api/admin/topic-analysis"
    for ids, code in (([], 422), ([sid, outside], 404), ([sid, unrelated], 404), ([denied], 422)):
        assert client.post(path, headers=admin, json={"topic": topic, "session_ids": ids}).status_code == code
    assert not requests
    full = client.post(path, headers=admin, json={"topic": topic}).json()
    assert {item["session_id"] for item in full["sample"]} == {sid, sid2}
    assert "低速模式很安静" in requests[-1]
    assert any("未纳入 1 场" in line for line in full["description"])
    streaming = {**admin, "Accept": "application/x-ndjson"}
    request = {"topic": topic, "session_ids": [sid]}
    with client.stream("POST", path, headers=streaming, json=request) as response:
        assert response.headers["content-type"] == "application/x-ndjson"
        updates = [json.loads(line) for line in response.iter_lines() if line]
    assert updates[:2] == [
        {"type": "progress", "phase": "analysis", "sessions": 1, "completed": 0, "total": 1},
        {"type": "progress", "phase": "rendering", "sessions": 1},
    ]
    assert len(updates) == 3 and updates[2]["type"] == "report"
    selected = updates[2]["report"]
    assert {item["session_id"] for item in selected["sample"]} == {sid}
    assert "低速模式很安静" not in requests[-1]
    assert len(selected["figures"]) == 2
    reference = selected["sections"][0]["findings"][0]["sources"][0]
    assert selected["references"][reference]["kind"] == "C04"
    assert selected["sections"][0]["findings"][0]["sources"] == [reference]
    downloads = {key: base64.b64decode(value) for key, value in selected["downloads"].items()}
    assert downloads["pdf"].startswith(b"%PDF-")
    markdown = downloads["md"].decode()
    assert reference in markdown and markdown.count("](data:image/") == 2
    with ZipFile(io.BytesIO(downloads["docx"])) as word:
        assert reference in word.read("word/document.xml").decode()
        assert len([name for name in word.namelist() if name.startswith("word/media/")]) == 2
    saved = client.get(path + "/latest", params={"topic": topic}, headers=admin)
    assert saved.status_code == 200
    manifest = saved.json()
    assert manifest["schema_version"] == 1 and manifest["report_id"] == selected["report_id"]
    assert manifest["structured_data"][0]["data"]["values"][0]["count"] == 1
    assert "data" not in manifest["figures"][1]
    assert client.get(manifest["figures"][1]["asset_url"], headers=admin).content == base64.b64decode(selected["figures"][1]["data"])
    for key, url in manifest["downloads"].items():
        downloaded = client.get(url, headers=admin)
        assert downloaded.content == downloads[key] and downloaded.headers["cache-control"] == "private, no-store"
        assert client.get(url, headers=other_admin).status_code == 404
    assert client.get(path + "/latest", params={"topic": topic}, headers=other_admin).status_code == 404
    assert client.get(f'{path}/reports/{full["report_id"]}', headers=admin).status_code == 200

    async def timeout(*_):
        raise httpx.ReadTimeout("synthetic provider timeout")

    monkeypatch.setattr(module, "_completion", timeout)
    with client.stream("POST", path, headers=streaming, json=request) as response:
        updates = [json.loads(line) for line in response.iter_lines() if line]
    assert [item["type"] for item in updates] == ["progress", "error"]
    assert "超时" in updates[-1]["message"]
    assert client.get(path + "/latest", params={"topic": topic}, headers=admin).json() == manifest


@pytest.mark.parametrize("mime", ["audio/wav", "video/mp4"])
def test_retention_and_media_provenance(client, api_module, native, monkeypatch, videos, mime):
    from sqlalchemy import func, select
    from backend.app import local_loop, topic_analysis, topic_report_store as store

    async def interview_adapter(*_):
        return native

    async def model(_, config, system, user, maximum):
        entries = json.loads(user.split("\n", 1)[1])
        ref = next(item["id"] for item in entries if item.get("component") == "C11")
        return topic_analysis.Analysis(sections=[topic_analysis.Section(title="媒体证据", findings=[
            topic_analysis.Finding(text="受访者提交了片段。", sources=[ref])
        ])])

    monkeypatch.setattr(local_loop, "_resolve_turn_adapter", interview_adapter)
    monkeypatch.setattr(topic_analysis, "_completion", model)
    created = datetime(2026, 12, 1, 8, 30)
    monkeypatch.setattr(store, "now", lambda: created)
    monkeypatch.setattr(topic_analysis, "now", store.now)
    topic = "媒体留存 " + uuid4().hex[:6]
    admin = admin_for(client)
    sid, session = make_interview(client, admin, topic)
    prefix, headers = session
    consent = {"accepted": True, "third_party_model": True, "audio_processing": True,
               "audio_storage": True, "image_upload": True}
    assert client.post(prefix + "/consent", headers=headers, json={**consent, "idempotency_key": uuid4().hex}).is_success
    content = wav() if mime == "audio/wav" else videos["mp4"]
    uploaded = upload(client, session, content, mime)
    assert uploaded.is_success, uploaded.text
    aid = uploaded.json()["media"][-1]["asset_id"]
    component = display(client, session, native, "C11", "T2", {"asset_id": aid})
    assert action(client, session, component, "rendered").is_success
    result = action(client, session, component, "submitted",
                    data={"asset_id": aid, "start_seconds": .2, "end_seconds": 1.5})
    assert result.is_success, result.text

    path = "/api/admin/topic-analysis"
    req = {"topic": topic, "session_ids": [sid]}
    report = client.post(path + "?inline_assets=false", headers=admin, json=req).json()
    report_url = f'{path}/reports/{report["report_id"]}'
    media = next(iter(report["references"].values()))["media"]
    assert (media["mime"], media["start_seconds"], media["end_seconds"]) == (mime, .2, 1.5)
    ranged = client.get(media["url"], headers={**admin, "Range": "bytes=0-11"})
    assert ranged.status_code == 206 and ranged.content == content[:12]
    assert report["expires_at"] == (created + timedelta(days=30)).isoformat() + "Z"

    # Force new database connections before opening the saved report again.
    client.portal.call(api_module.engine.dispose)
    created += timedelta(days=30) - timedelta(microseconds=1)
    assert client.get(report_url, headers=admin).json() == report
    created += timedelta(microseconds=1)
    for url in (report_url, report["downloads"]["md"], report["figures"][0]["asset_url"], media["url"]):
        assert client.get(url, headers=admin).status_code == 404
    assert client.get(path + "/latest", headers=admin, params={"topic": topic}).status_code == 404

    async def counts(report_id):
        async with api_module.Session() as db:
            return tuple([await db.scalar(select(func.count()).select_from(table).where(column == report_id))
                          for table, column in ((store.TopicReport, store.TopicReport.id),
                                                (store.TopicReportSource, store.TopicReportSource.report_id),
                                                (store.TopicReportAsset, store.TopicReportAsset.report_id))])

    assert client.portal.call(counts, report["report_id"]) == (1, 1, 4)
    usage = client.get("/api/admin/usage", headers=admin).json()["reports"]
    assert usage["period"] == "lifetime" and usage["used"] >= 1
    client.portal.call(store.purge_expired, api_module.Session)
    assert client.get("/api/admin/usage", headers=admin).json()["reports"] == usage
    assert client.portal.call(counts, report["report_id"]) == (0, 0, 0)
    assert client.get(prefix + f"/media/{aid}", headers=headers).content == content

    report = client.post(path + "?inline_assets=false", headers=admin, json=req).json()
    assert client.get(report["downloads"]["md"], headers=admin).is_success
    consent["audio_storage" if mime == "audio/wav" else "image_upload"] = False
    assert client.post(prefix + "/consent", headers=headers, json={**consent, "idempotency_key": uuid4().hex}).is_success
    assert client.get(report["downloads"]["md"], headers=admin).status_code == 404
    assert client.portal.call(counts, report["report_id"]) == (0, 0, 0)


def test_batched_analysis_uses_every_record(monkeypatch):
    import asyncio
    from backend.app import topic_analysis as module

    ids = {f"R{i}-E2" for i in range(1, 7)}
    records = [{"id": ref, "text": "较长的访谈补充" * 800} for ref in sorted(ids)]
    included = set()

    async def model(_, config, system, user, maximum):
        entries = json.loads(user.split("\n", 1)[1])
        refs = module._batch_refs(json.dumps(entries))
        if maximum == 1500:
            included.update(refs)
        return module.Analysis(sections=[module.Section(title="试用经验", findings=[
            module.Finding(text="整理了试用经验。", sources=sorted(refs))
        ])])

    monkeypatch.setattr(module, "_completion", model)
    config = {"llm_api_key": "synthetic"}
    progress = []
    result = asyncio.run(module.analyze(config, "试用", records, {}, 6,
                                        lambda done, total: progress.append((done, total))))
    assert included == ids and set(result.sections[0].findings[0].sources) == ids
    total = progress[0][1]
    assert total > 1 and progress == [(done, total) for done in range(total + 1)]
