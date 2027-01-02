"""Evidence-based, account-scoped analysis of interview records."""
import asyncio
import json
import logging
from collections import Counter
from contextlib import AsyncExitStack
from urllib.parse import quote

import httpx
from fastapi import Depends, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .admin import get_admin_llm_config, get_current_admin
from .kb_parser import _build_chat_completion_urls
from .recording import _dialogue
from .topic_report_store import (
    EXPORT_TYPES, NO_STORE, REPORT_CONSENT_FIELDS, TopicReport, TopicReportAsset, now, save,
)

ANNOTATIONS = {"C04", "C07a", "C07b"}
INPUT_BUDGET = 22_000
PROGRESS_MEDIA_TYPE = "application/x-ndjson"
logger = logging.getLogger(__name__)
PROMPT = """你是直接向业务负责人与研发决策层汇报的首席定性研究总监。请基于给定主题与访谈材料（含受访者原话、交互确认与知识库参考图），输出一份兼具“概念高度、一线细节密度、鲜活引用和明确产品/业务取舍”的通用深度中文研究报告 JSON。

核心方法论（适用于任意调研主题）：
1. 洞察型报告题目：在 report_title 中输出 1 个有穿透力的正式报告标题，点明核心发现或矛盾，不要简单照搬“主题｜访谈分析报告”。
2. 真实分母与样本核验：先识别 1–2 轮测试会话或同一受访者跨多场的重复记录，按独立受访者统计 n/N；并在 limitations 中如实说明。
3. 告别八股填空（自然叙事）：sections[].findings[].text 用流畅的专业汇报口吻写作——先给核心判断，再用具体数值、材质/场景细节与带语气的原话支撑，并保留反例与机制边界。严禁每条都套用“概念命名：…… 机理：……”机械句式；正文、表格与图注中严禁出现 C02–C12、C07m、contract_result 等平台内部代码（溯源仅放 sources 数组）。
4. 表格与图文穿插：
   - tables 提供 1–2 张高价值通用表格（例如《调研样本全景档案》《核心场景/人群对比》）。
   - charts 提供 1–3 张基于真实样本的机制/数据图（type 可选 horizontal_bar、quadrant_map、priority_matrix），每张图通过 `section_index`（0-based 整数）指定插在哪个章节下方实现图文穿插；quadrant_map 可附 `arrows` 展示真实切换流向。
   - image_callouts 为材料中 `has_image=true` 的参考图/圈画图配 1 句基于对话的中文标注说明（用于图片引线 Callout），同样可指定 `section_index`。

仅返回严格 JSON：
{
  "report_title": "有穿透力的研究报告正式标题",
  "executive_summary": ["1-4条管理层核心洞察，每条以核心概念点题并带真实数字/人名锚点与核心取舍"],
  "tables": [
    {"title": "表格标题（如：调研样本全景档案）", "section_index": 0, "headers": ["列1","列2","列3"], "rows": [["值1","值2","值3"]]}
  ],
  "sections": [{"title": "主题小标题", "findings": [{"text": "结论先行的深度叙事段落（纯文本，严禁出现C02等内部代码）", "sources": ["R1-E12"]}]}],
  "charts": [
    {"type": "horizontal_bar", "section_index": 1, "title": "图表标题", "subtitle": "口径说明", "unit": "人", "items": [{"label": "条目", "value": 5, "badge": "关联动作/优先级", "tone": "danger|warn|primary"}]},
    {"type": "quadrant_map", "section_index": 0, "title": "生态定位与切换流向图", "subtitle": "说明", "x_label": "横轴→", "y_label": "纵轴↑", "quadrants": ["左上","右上","左下","右下"], "points": [{"label": "工具/场景", "x": 0.45, "y": 0.78, "tone": "primary|danger|warn|info"}], "arrows": [{"from": "工具A", "to": "工具B", "label": "切换原因"}]},
    {"type": "priority_matrix", "section_index": 2, "title": "改进优先级与底线约束", "subtitle": "说明", "items": [{"priority": "P0", "title": "行动项", "detail": "具体做法", "evidence": "R1-E5"}], "redlines": ["必须保留的现有优势"]}
  ],
  "image_callouts": [{"ref": "R1-E12", "section_index": 0, "text": "结合受访者对话的一句话部位/痛点说明"}],
  "recommendations": [{"priority": "P0", "title": "建议标题", "action": "具体落地动作", "sources": ["R1-E5"]}],
  "limitations": ["样本局限与口径说明"],
  "figures": ["has_image=true 的标注或参考图事件编号"]
}
注意：sections 控制在 2–6 节，每节 1–4 条 finding，每条 finding 必须引用材料中存在的事件编号；小标题直接用自然陈述短语，避免机械使用“短语：长句”的冒号对仗格式。"""
MAP_PROMPT = """你是擅长保留一手现场质感的定性研究资料萃取助手。当前只整理这一批访谈材料，供下一步深度综合。
请无损保留具体数字（如管数、容量、时长、频次、评分）、材料/设备名称、报错或异常现象、受访者鲜活的原话隐喻、交互确认/参考图结论及对应的 [R#-E#] 事件编号。若某场仅为1轮测试或明显与其他场为同一人重复，请在 limitations 中如实注明。
仅返回 JSON：{"sections":[{"title":"小标题","findings":[{"text":"具体事实与证据摘要","sources":["R1-E12"]}]}],"limitations":["本批样本说明"],"figures":["本批有价值的 has_image=true 事件编号"]}。"""


class AnalysisRequest(BaseModel):
    topic: str = Field(min_length=1)
    session_ids: list[str] | None = None


class Finding(BaseModel):
    text: str = Field(min_length=1)
    sources: list[str] = Field(default_factory=list)


class Section(BaseModel):
    title: str = Field(min_length=1)
    findings: list[Finding] = Field(default_factory=list)


class Analysis(BaseModel):
    sections: list[Section] = Field(default_factory=list)
    report_title: str = ""
    limitations: list[str] = Field(default_factory=list)
    figures: list[str] = Field(default_factory=list)
    executive_summary: list[str] | str = Field(default_factory=list)
    tables: list[dict] = Field(default_factory=list)
    charts: list[dict] | dict = Field(default_factory=list)
    image_callouts: list[dict] = Field(default_factory=list)
    recommendations: list[dict] = Field(default_factory=list)


def topic_title(study):
    return (study.get("title") or "").strip() or "未命名主题"


def _has_participant_result(event):
    payload = event["payload"]
    kind = event["event_type"]
    return (
        kind in ("participant.utterance.final", "participant.utterance.corrected") and bool(payload.get("text"))
        or kind == "component.action" and payload.get("status") == "submitted"
        or kind == "card.selected" and bool(payload.get("choice"))
    )


def eligibility(state):
    if not state["consent"]["accepted"]:
        return "缺少有效研究授权"
    if not state["consent"].get("third_party_model"):
        return "未授权第三方模型处理"
    if not any(_has_participant_result(event) for event in state["events"]):
        return "暂无受访者输入或组件结果"
    return None


def _annotation_data(data):
    if "strokes" not in data:
        return data
    # The point stream is kept in L0 and the composite image. The model needs the geometry, not every point.
    bounds = []
    for stroke in data["strokes"]:
        if stroke:
            xs, ys = [point["x"] for point in stroke], [point["y"] for point in stroke]
            bounds.append([round(value, 3) for value in (min(xs), min(ys), max(xs), max(ys))])
    return {
        "source_kind": data.get("source_kind"), "stroke_count": len(bounds),
        "stroke_bounds_x_min_y_min_x_max_y_max": bounds,
    }


def project_session(state, label):
    events = state["events"]
    events_by_id = {event["event_id"]: event for event in events}
    legitimate_images = {image["asset_id"] for image in state["images"] if state["consent"].get("image_upload")}
    legitimate_media = {asset["asset_id"]: asset for asset in state.get("media", [])
                        if state["consent"].get(asset["consent_scope"])}
    replaced_dialogue = {event["payload"]["correction_of"] for event in events
                         if event["event_type"] == "participant.utterance.corrected"}
    replaced_actions = {event["payload"].get("supersedes_event_id") for event in events
                        if event["event_type"] == "component.action"}
    dialogue = {event["event_id"]: event["display_text"] for event in _dialogue(events)}
    components = {c["component_instance_id"]: c for c in state["components"]}
    cards = {c["card_id"]: c for c in state["cards"]}
    inputs, sources, images = [], {}, {}
    for event in events:
        event_id, kind, payload = event["event_id"], event["event_type"], event["payload"]
        ref = f'{label}-E{event["sequence_no"]}'
        component_id, asset_id, media = None, None, None
        if event_id in dialogue and event_id not in replaced_dialogue:
            entry = {"speaker": event["actor"], "text": dialogue[event_id], "corrected": kind.endswith(".corrected")}
        elif kind == "component.action" and payload.get("status") == "submitted" and event_id not in replaced_actions:
            component_id = payload["component_id"]
            component = components.get(payload["component_instance_id"], {})
            data = payload.get("data") or {}
            result_asset = data.get("annotation_asset_id") or data.get("asset_id")
            details = {key: value for key, value in data.items()
                       if key not in {"asset_id", "annotation_asset_id", "source_asset_id"}}
            if component_id in ANNOTATIONS and result_asset:
                details = _annotation_data(details) if result_asset in legitimate_images else {"annotation_unavailable": True}
                if result_asset in legitimate_images:
                    region = details if details.get("shape") in {"box", "point"} else None
                    asset_id = (result_asset, region)
            if component_id == "C07m":
                photo_id = data.get("photo_id")
                if photo_id:
                    asset_id = (f"kb:{photo_id}", None)
                elif data.get("confirm"):
                    asset_id = ("kb:DEFAULT", None)
            if component_id == "C11" and result_asset in legitimate_media and {"start_seconds", "end_seconds"} <= data.keys():
                media = {"asset_id": result_asset, "mime": legitimate_media[result_asset]["content_type"],
                         "start_seconds": data["start_seconds"], "end_seconds": data["end_seconds"]}
            entry = {"component": component_id, "prompt": component.get("config", {}).get("prompt"),
                     "title": component.get("config", {}).get("title"),
                     "result": details, "contract_result": payload.get("input_contract_result"),
                     "source_corrected": bool(replaced_dialogue.intersection(payload.get("source_event_ids", [])))}
            linked = [events_by_id[i] for i in payload.get("source_event_ids", [])
                      if i in events_by_id and i not in replaced_dialogue]
            entry["source_refs"] = [f'{label}-E{item["sequence_no"]}' for item in linked if item["event_id"] in dialogue]
        elif kind == "card.selected" and payload.get("choice"):
            card = cards.get(payload.get("card_id"), {})
            component_id = card.get("component_id") or "C03"
            entry = {"component": component_id, "result": {"choice": payload["choice"]},
                     "context": "受访者从主持提供的话题中选择"}
        else:
            continue
        inputs.append({"id": ref, "session_status": state["status"], **entry, **({"has_image": True} if asset_id else {})})
        sources[ref] = {"session_id": state["session_id"], "event_id": event_id,
                        "sequence_no": event["sequence_no"], "kind": component_id or kind}
        if media:
            sources[ref]["media"] = media
        if asset_id:
            images[ref] = (state["session_id"], *asset_id)
    return inputs, sources, images


def _json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _batches(items):
    batch, size = [], 0
    for item in items:
        encoded = _json(item)
        parts = [encoded]
        if len(encoded) > INPUT_BUDGET // 2:
            width = INPUT_BUDGET // 4
            parts = [_json({"id": item["id"], "part": i // width + 1, "fragment": encoded[i:i + width]})
                     for i in range(0, len(encoded), width)]
        for part in parts:
            if size + len(part) + 1 > INPUT_BUDGET and batch:
                yield "[" + ",".join(batch) + "]"
                batch, size = [], 0
            batch.append(part)
            size += len(part) + 1
    if batch:
        yield "[" + ",".join(batch) + "]"


async def _completion(client, config, system, user, max_tokens):
    return await _completion_with_thinking(client, config, system, user, max_tokens, enable_thinking=False)


def _as_str_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _parse_analysis(content):
    text = (content or "").strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.split("\n", 1)[1][:-3].strip()
    try:
        raw = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        raw = json.loads(text[start:end + 1])
    if not isinstance(raw, dict):
        raise ValueError("Analysis response must be a JSON object")
    sections = []
    for item in raw.get("sections") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip() or "分析发现"
        findings = []
        for entry in item.get("findings") or []:
            if not isinstance(entry, dict):
                continue
            body = str(entry.get("text") or "").strip()
            if not body:
                continue
            findings.append(Finding(text=body, sources=_as_str_list(entry.get("sources"))))
        if findings:
            sections.append(Section(title=title, findings=findings))
    raw_charts = raw.get("charts")
    charts = raw_charts if isinstance(raw_charts, (list, dict)) else []
    return Analysis(
        sections=sections,
        report_title=str(raw.get("report_title") or "").strip(),
        limitations=_as_str_list(raw.get("limitations")),
        figures=_as_str_list(raw.get("figures")),
        executive_summary=_as_str_list(raw.get("executive_summary")),
        charts=charts,
        image_callouts=[c for c in (raw.get("image_callouts") or []) if isinstance(c, dict)],
        recommendations=[r for r in (raw.get("recommendations") or []) if isinstance(r, dict)],
    )


async def _completion_with_thinking(client, config, system, user, max_tokens, *, enable_thinking=False):
    model = config["llm_model"]
    payload = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
               "response_format": {"type": "json_object"}, "max_tokens": max_tokens}
    is_deepseek = model.lower().startswith("deepseek") and "deepseek.com" in config["llm_base_url"]
    if is_deepseek:
        if enable_thinking:
            payload["thinking"] = {"type": "enabled"}
            payload["reasoning_effort"] = "max"
        else:
            payload["thinking"] = {"type": "disabled"}
    urls = _build_chat_completion_urls(config["llm_base_url"])
    response = None
    for url in urls:
        response = await client.post(url, json=payload)
        if response.status_code == 400 and enable_thinking and is_deepseek:
            payload.pop("reasoning_effort", None)
            payload["thinking"] = {"type": "disabled"}
            response = await client.post(url, json=payload)
        if response.status_code not in (404, 405):
            break
    response.raise_for_status()
    body = response.json()
    choice = body["choices"][0]
    if choice.get("finish_reason") == "length" and enable_thinking and is_deepseek:
        logger.warning(
            "Topic analysis thinking response truncated (max_tokens=%s usage=%s); retrying with thinking disabled",
            max_tokens, body.get("usage"),
        )
        payload.pop("reasoning_effort", None)
        payload["thinking"] = {"type": "disabled"}
        payload["max_tokens"] = min(max_tokens, 16000)
        response = await client.post(url, json=payload)
        response.raise_for_status()
        body = response.json()
        choice = body["choices"][0]
    if choice.get("finish_reason") == "length":
        raise ValueError(
            f"Analysis output exceeded the token budget (max_tokens={payload['max_tokens']}, usage={body.get('usage')})"
        )
    return _parse_analysis(choice["message"].get("content") or "")


_DEFAULT_COMPLETION = _completion


def _valid_analysis(analysis, allowed, image_refs):
    sections = []
    for section in analysis.sections:
        findings = []
        for finding in section.findings:
            refs = list(dict.fromkeys(ref for ref in finding.sources if ref in allowed))
            if refs:
                findings.append(finding.model_copy(update={"sources": refs}))
        if findings:
            sections.append(section.model_copy(update={"findings": findings}))
    figures = list(dict.fromkeys(ref for ref in analysis.figures if ref in image_refs and ref in allowed))
    callouts = [c for c in analysis.image_callouts
                if isinstance(c, dict) and c.get("ref") in image_refs and c.get("ref") in allowed and c.get("text")]
    recs = []
    for rec in analysis.recommendations:
        if not isinstance(rec, dict) or not rec.get("title"):
            continue
        refs = list(dict.fromkeys(ref for ref in (rec.get("sources") or []) if ref in allowed))
        recs.append({**rec, "sources": refs})
    return analysis.model_copy(update={
        "sections": sections, "figures": figures, "image_callouts": callouts, "recommendations": recs,
    })


async def analyze(config, topic, records, images, sample_size, on_batch_progress=None):
    batches = list(_batches(records))
    first_pass = True
    if on_batch_progress:
        on_batch_progress(0, len(batches))
    headers = {"Authorization": f'Bearer {config["llm_api_key"]}'}

    async def call_llm(client, system, user, max_tokens, *, enable_thinking=False):
        if _completion is _DEFAULT_COMPLETION:
            return await _completion_with_thinking(client, config, system, user, max_tokens, enable_thinking=enable_thinking)
        return await _completion(client, config, system, user, max_tokens)

    async with httpx.AsyncClient(headers=headers, timeout=420) as client:
        # At each reduction step, a larger pool becomes shorter, evidence-linked summaries.
        while len(batches) > 1:
            notes = []
            map_tokens = 6000 if _completion is _DEFAULT_COMPLETION else 1500
            for i, batch in enumerate(batches, 1):
                note = await call_llm(client, MAP_PROMPT, _json({"topic": topic}) + "\n" + batch, map_tokens, enable_thinking=False)
                allowed = _batch_refs(batch)
                note = _valid_analysis(note, allowed, images)
                findings = [
                    {"title": section.title, "text": finding.text[:700], "sources": finding.sources[:12]}
                    for section in note.sections for finding in section.findings
                ][:6]
                notes.append({"id": f"batch-{i}", "findings": findings,
                              "figures": note.figures[:6], "limitations": [line[:240] for line in note.limitations[:4]]})
                if first_pass and on_batch_progress:
                    on_batch_progress(i, len(batches))
            first_pass = False
            batches = list(_batches(notes))
        result = await call_llm(
            client, PROMPT, _json({"topic": topic, "interviews": sample_size}) + "\n" + batches[0],
            65536, enable_thinking=True,
        )
    result = _valid_analysis(result, _batch_refs(batches[0]), images)
    if not result.sections:
        raise ValueError("Analysis did not cite any usable evidence")
    return result


def _batch_refs(batch):
    refs = set()
    for item in json.loads(batch):
        if "findings" not in item:
            refs.add(item["id"])
        else:
            refs.update(item["figures"])
            refs.update(ref for finding in item["findings"] for ref in finding["sources"])
    return refs


_ACTIVE_JOBS: dict[tuple[str, str], dict] = {}


def register_topic_analysis_routes(app, api):
    def available(admin_id):
        return select(TopicReport).where(TopicReport.admin_id == admin_id, TopicReport.expires_at > now())

    async def _sources_valid(db, report) -> bool:
        if report is None:
            return False
        sample = report.document.get("sample") or []
        sessions = {item["session_id"] for item in sample if item.get("session_id")}
        if not sessions:
            return False
        rows = (await db.scalars(select(api.Interview).where(api.Interview.id.in_(sessions)))).all()
        if len(rows) != len(sessions):
            return False
        for row in rows:
            if await api.get_session_admin_id(db, row) != report.admin_id:
                return False
            state = api.snapshot(row.id, await api.get_events(db, row.id), row.study or api.STUDY)
            consent = state.get("consent") or {}
            if not (consent.get("accepted") and consent.get("third_party_model")):
                return False
        return True

    async def check_sources(db, report):
        if report is None:
            raise HTTPException(404, "报告不存在或已过期", headers=NO_STORE)
        if not await _sources_valid(db, report):
            raise HTTPException(404, "报告来源已不可用", headers=NO_STORE)
        return report

    async def load_report(db, admin, report_id):
        return await check_sources(db, await db.scalar(
            available(admin["admin_id"]).where(TopicReport.id == report_id)))

    @app.get("/api/admin/topic-analysis/reports")
    async def list_reports(admin=Depends(get_current_admin)):
        async with api.Session() as db:
            rows = (await db.scalars(
                available(admin["admin_id"])
                .order_by(TopicReport.created_at.desc(), TopicReport.id.desc())
            )).all()
            items = []
            for report in rows:
                if not await _sources_valid(db, report):
                    continue
                doc = report.document or {}
                session_ids = list(dict.fromkeys(
                    item["session_id"] for item in (doc.get("sample") or []) if item.get("session_id")
                ))
                if not session_ids:
                    continue
                items.append({
                    "report_id": doc.get("report_id") or report.id,
                    "title": doc.get("title") or report.topic,
                    "created_at": doc.get("created_at") or (report.created_at.isoformat() + "Z"),
                    "expires_at": doc.get("expires_at") or (report.expires_at.isoformat() + "Z"),
                    "session_ids": session_ids,
                })
            return JSONResponse({"items": items}, headers=NO_STORE)

    @app.get("/api/admin/topic-analysis/status")
    async def get_status(topic: str, admin=Depends(get_current_admin)):
        job = _ACTIVE_JOBS.get((admin["admin_id"], topic))
        if not job:
            return JSONResponse({"running": False}, headers=NO_STORE)
        return JSONResponse({
            "running": job["status"] == "running",
            "status": job["status"],
            "progress": job.get("progress"),
            "error": job.get("error"),
        }, headers=NO_STORE)

    @app.get("/api/admin/topic-analysis/latest")
    async def latest(topic: str, admin=Depends(get_current_admin)):
        async with api.Session() as db:
            report = await db.scalar(available(admin["admin_id"]).where(TopicReport.topic == topic)
                                     .order_by(TopicReport.created_at.desc(), TopicReport.id.desc()).limit(1))
            return JSONResponse((await check_sources(db, report)).document, headers=NO_STORE)

    @app.get("/api/admin/topic-analysis/reports/{report_id}")
    async def get_report(report_id: str, admin=Depends(get_current_admin)):
        async with api.Session() as db:
            report = await load_report(db, admin, report_id)
            return JSONResponse(report.document, headers=NO_STORE)

    @app.get("/api/admin/topic-analysis/reports/{report_id}/assets/{key}")
    async def get_asset(report_id: str, key: str, admin=Depends(get_current_admin)):
        async with api.Session() as db:
            report = await load_report(db, admin, report_id)
            asset = await db.get(TopicReportAsset, (report_id, key))
            if not asset:
                raise HTTPException(404, "报告附件不存在", headers=NO_STORE)
            headers = dict(NO_STORE)
            if key in EXPORT_TYPES:
                filename = quote(f'{report.document["title"]}.{key}', safe="")
                headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{filename}"
            return Response(asset.content, media_type=asset.mime, headers=headers)

    @app.get("/api/admin/topic-analysis/reports/{report_id}/media/{ref}")
    async def get_media(report_id: str, ref: str, admin=Depends(get_current_admin)):
        async with api.Session() as db:
            report = await load_report(db, admin, report_id)
            source = report.document["references"].get(ref, {})
            media = source.get("media")
            if media:
                sid = source["session_id"]
                state = api.snapshot(sid, await api.get_events(db, sid))
                asset = next((a for a in state["media"] if a["asset_id"] == media["asset_id"]), None)
                path = api.MEDIA / media["asset_id"]
                if (state["consent"].get("accepted") and state["consent"].get("third_party_model")
                        and asset and state["consent"].get(asset["consent_scope"]) and path.is_file()):
                    return FileResponse(path, media_type=asset["content_type"], headers=NO_STORE)
            raise HTTPException(404, "报告引用的媒体已不可用", headers=NO_STORE)

    @app.post("/api/admin/topic-analysis")
    async def generate(req: AnalysisRequest, admin=Depends(get_current_admin), accept: str = Header(""),
                       inline_assets: bool = True):
        admin_id = admin["admin_id"]
        wanted = set(req.session_ids) if req.session_ids is not None else None
        if wanted == set():
            raise HTTPException(422, "请选择至少一场访谈")
        async with api.Session() as db:
            rows = [(row, study) for row, study in await api.owned_interviews(db, admin_id, wanted)
                    if topic_title(study) == req.topic]
            if wanted is not None and {row.id for row, _ in rows} != wanted:
                raise HTTPException(404, "所选记录不属于当前账户或主题")
            sample, records, sources, images, excluded = [], [], {}, {}, Counter()
            consent_at_start = {}
            for row, study in rows:
                state = api.snapshot(row.id, await api.get_events(db, row.id), study)
                reason = eligibility(state)
                if reason:
                    if wanted is not None:
                        raise HTTPException(422, f"所选记录无法分析：{reason}")
                    excluded[reason] += 1
                    continue
                label = f"R{len(sample) + 1}"
                entries, source_index, annotations = project_session(state, label)
                records.extend(entries)
                sources.update(source_index)
                images.update(annotations)
                sample.append({"label": label, "session_id": row.id, "status": state["status"],
                               "through_sequence": state["events"][-1]["sequence_no"]})
                consent_at_start[row.id] = state["consent"]
        if not sample:
            raise HTTPException(422, "该主题暂无获得分析授权且含有效输入的访谈")
        config = await get_admin_llm_config(admin_id)
        if not config:
            raise HTTPException(422, "请先在「API 与模型音色配置」设置账户的 LLM API Key 和模型")

        progress_enabled = PROGRESS_MEDIA_TYPE in accept
        job_key = (admin_id, req.topic)
        updates = asyncio.Queue()

        def progress(phase, **details):
            payload = {"type": "progress", "phase": phase, "sessions": len(sample), **details}
            job = _ACTIVE_JOBS.get(job_key)
            if job and job["status"] == "running":
                job["progress"] = payload
                for q in list(job["subscribers"]):
                    q.put_nowait(payload)
            elif progress_enabled:
                updates.put_nowait(payload)

        selected = {item["session_id"]: item["through_sequence"] for item in sample}

        async def current_states(db):
            current = await api.owned_interviews(db, admin_id, set(selected))
            if {row.id for row, _ in current} != set(selected):
                return None
            states = []
            for row, study in current:
                state = api.snapshot(row.id, await api.get_events(db, row.id), study)
                if eligibility(state):
                    return None
                for event in state["events"]:
                    if event["sequence_no"] <= selected[row.id]:
                        continue
                    kind, data = event["event_type"], event["payload"]
                    if (kind == "media.deleted" or kind == "image.reference" and data.get("deleted")
                            or kind == "consent.recorded" and any(
                                consent_at_start[row.id].get(key) and not data.get(key) for key in REPORT_CONSENT_FIELDS)):
                        return None
                states.append(state)
            return states

        async def build():
            def batch_progress(completed, total):
                progress("analysis", completed=completed, total=total)

            try:
                analysis = await analyze(config, req.topic, records, images, len(sample), batch_progress)
            except httpx.TimeoutException:
                logger.warning("Topic analysis timed out: topic=%s model=%s", req.topic, config.get("llm_model"))
                return {"error": "账户模型响应超时，请重试或缩小访谈范围"}
            except httpx.HTTPStatusError as exc:
                logger.warning(
                    "Topic analysis HTTP error: status=%s topic=%s model=%s",
                    exc.response.status_code, req.topic, config.get("llm_model"),
                )
                return {"error": f"账户模型请求失败（HTTP {exc.response.status_code}），请检查 API 配置或重试"}
            except ValueError as exc:
                reason = str(exc)
                logger.warning(
                    "Topic analysis value error: type=%s reason=%s topic=%s model=%s",
                    type(exc).__name__, reason[:300], req.topic, config.get("llm_model"),
                )
                if "token budget" in reason:
                    return {"error": "账户模型输出超出长度上限被截断，请重试或缩小访谈范围"}
                return {"error": "账户模型未返回可用的分析，请检查 API 配置或重试"}
            except (httpx.HTTPError, TypeError, KeyError, IndexError) as exc:
                logger.warning(
                    "Topic analysis failed: type=%s topic=%s model=%s",
                    type(exc).__name__, req.topic, config.get("llm_model"),
                )
                return {"error": "账户模型未返回可用的分析，请检查 API 配置或重试"}
            progress("rendering")
            from .topic_report_export import build_report

            async with api.Session() as db:
                states = await current_states(db)
            if states is None:
                return {"error": "分析期间访谈记录或访问权限发生变化，请刷新后重试"}
            live_images = {(state["session_id"], image["asset_id"]) for state in states
                           if state["consent"].get("image_upload") for image in state["images"]}
            studies_by_sid = {state["session_id"]: state.get("study") or {} for state in states}
            catalog = getattr(app.state, "knowledge_catalog", None)
            figures = {}
            for ref, (sid, aid, region) in images.items():
                if isinstance(aid, str) and aid.startswith("kb:"):
                    if catalog is None:
                        continue
                    provider = catalog.for_study(studies_by_sid.get(sid))
                    if provider is None or not hasattr(provider, "asset"):
                        continue
                    pid = aid[3:]
                    try:
                        if pid == "DEFAULT" and hasattr(provider, "resource"):
                            fams = [f for f in (provider.resource("families") or []) if f.get("photo_id")]
                            if not fams:
                                continue
                            pid = fams[0]["photo_id"]
                        figures[ref] = (provider.asset(pid)["data"], region)
                    except KeyError:
                        continue
                elif (sid, aid) in live_images:
                    figures[ref] = (api.IMAGES / aid, region)
            rendered = await asyncio.to_thread(build_report, req.topic, wanted is None, config["llm_model"],
                                               api.utc(), sample, records, sources, excluded, analysis, figures)
            async with AsyncExitStack() as stack:
                for sid in sorted(selected):
                    await stack.enter_async_context(api.locks.setdefault(sid, asyncio.Lock()))
                db = await stack.enter_async_context(api.Session())
                owner = await db.get(api.Admin, admin_id)
                if not owner or not owner.is_active or await current_states(db) is None:
                    return {"error": "分析期间访谈记录或访问权限发生变化，请刷新后重试"}
                result = await save(db, admin_id, req.topic, rendered, inline_assets=inline_assets)
                await db.commit()
                return result

        async def publish_result(job):
            try:
                result = await build()
            except Exception as exc:
                logger.error("Topic report generation failed: %s", type(exc).__name__)
                result = {"error": "生成报告文件失败，请重试"}
            job["status"] = "error" if "error" in result else "done"
            job["error"] = result.get("error")
            for q in list(job["subscribers"]):
                q.put_nowait(result)

        existing = _ACTIVE_JOBS.get(job_key)
        if existing and existing["status"] == "running":
            job = existing
            if job.get("progress"):
                updates.put_nowait(job["progress"])
        else:
            job = {"status": "running", "progress": {"type": "progress", "phase": "preparing", "sessions": len(sample)},
                   "subscribers": set(), "error": None}
            _ACTIVE_JOBS[job_key] = job
            job["task"] = asyncio.create_task(publish_result(job))
        job["subscribers"].add(updates)

        async def stream():
            try:
                while True:
                    try:
                        update = await asyncio.wait_for(updates.get(), timeout=15)
                    except TimeoutError:
                        yield "\n" if progress_enabled else " "
                        continue
                    if update.get("type") == "progress":
                        if progress_enabled:
                            yield _json(update) + "\n"
                        continue
                    if progress_enabled:
                        event = ({"type": "error", "message": update["error"]} if "error" in update
                                 else {"type": "report", "report": update})
                        yield _json(event) + "\n"
                    else:
                        yield _json(update)
                    return
            finally:
                job["subscribers"].discard(updates)

        return StreamingResponse(stream(), media_type=PROGRESS_MEDIA_TYPE if progress_enabled else "application/json",
                                 headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})
