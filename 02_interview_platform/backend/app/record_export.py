"""Deterministic (zero-LLM) immersive session record export in Markdown, PDF, and Word."""
from __future__ import annotations

import base64
import io
import os
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

CST = timezone(timedelta(hours=8))
FONT_PATHS = (
    Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/simhei.ttf",
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
)

COMPONENT_NAMES = {
    "C02": "经历记录确认",
    "C03": "话题方向选择",
    "C04": "图片区域标注",
    "C05": "候选项点选",
    "C06": "语义核对",
    "C07a": "部位圈画",
    "C07b": "方向标注",
    "C07m": "机型图谱确认",
    "C08": "优先级排序",
    "C09": "观点对比选择",
    "C10": "体验归类",
    "C11": "媒体片段选择",
    "C12": "全场印象总览",
}

END_REASONS = {
    "participant_accepted_wrap_up": "受访者明确同意结束（自然收束闭环）",
    "participant_summary": "受访者在总结总览卡片确认结束",
    "assistant_closing_statement": "主持人致告别词后完成收束闭环",
    "inactivity_timeout": "会话超时自动结束",
}

EXTRA_TOPIC_LABELS = {
    "operation_mode": "操作模式",
    "operation_method": "操作方式",
    "operation_flow": "操作流程",
    "operation_handfeel": "操作手感",
    "handfeel": "操作手感",
    "physical_sensation": "身体感受",
    "usage_scene": "使用场景",
    "sample_context": "样品场景",
    "usage_frequency": "使用频次",
    "placement_cleaning": "摆放与清洁",
    "cleaning": "清洁维护",
    "placement": "摆放位置",
    "container_type": "容器规格",
    "container_usage": "容器使用",
    "usability": "易用性",
    "ease_of_use": "易用性",
    "satisfaction": "满意度",
    "judgment_basis": "混匀判断依据",
    "mixing_judgement": "混匀判断",
    "mixing_effect": "混匀效果",
    "concern": "顾虑与影响",
    "first_use": "初次使用体验",
    "machine_stability": "设备稳定性",
    "speed_adjust": "调速体验",
    "power_satisfaction": "动力表现",
    "accessory_swap": "配件更换",
    "switch_pain_point": "开关痛点",
    "improvement": "改进期待",
}


def _fmt_cst(iso_str: Any) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso_str)


def _fmt_time_only(iso_str: Any) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(CST).strftime("%H:%M:%S")
    except (ValueError, TypeError):
        return str(iso_str)


def _localize_topics(topics: list[str] | None) -> str:
    if not topics:
        return "综合体验"
    from .main import _PARTICIPANT_TOPIC_LABELS, _localize_participant_topic

    result = []
    for raw in topics:
        key = "_".join((raw or "").strip().lower().replace("-", "_").split())
        label = _PARTICIPANT_TOPIC_LABELS.get(key) or EXTRA_TOPIC_LABELS.get(key) or _localize_participant_topic(raw) or raw
        if label and label not in result:
            result.append(label)
    return "、".join(result) or "综合体验"


def _render_image_figure(raw_bytes: bytes, region: dict[str, Any] | None = None) -> bytes:
    with Image.open(io.BytesIO(raw_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1280, 1000))
        if region and region.get("shape") in ("point", "box"):
            x = float(region["x"]) * image.width
            y = float(region["y"]) * image.height
            draw = ImageDraw.Draw(image)
            width = max(2, image.width // 160)
            if region["shape"] == "point":
                radius = 3 * width
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline="#1E594A", width=width)
            else:
                right = x + float(region["width"]) * image.width
                bottom = y + float(region["height"]) * image.height
                draw.rectangle((x, y, right, bottom), outline="#1E594A", width=width)
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=90, optimize=True)
        return buf.getvalue()


def _build_component_cards(record: dict[str, Any], images: dict[str, bytes]) -> dict[int, dict[str, Any]]:
    events = record.get("events") or []
    dispatched: dict[str, dict[str, Any]] = {}
    actions_by_inst: dict[str, list[dict[str, Any]]] = {}
    submit_tools_by_inst: dict[str, dict[str, Any]] = {}

    for ev in events:
        et = ev.get("event_type")
        pl = ev.get("payload") or {}
        if et == "component.dispatched":
            dispatched[pl["component_instance_id"]] = ev
        elif et == "component.action":
            actions_by_inst.setdefault(pl["component_instance_id"], []).append(ev)
        elif et == "tool.receipt" and pl.get("name") == "submit_component":
            inst = (pl.get("result") or {}).get("component_instance_id")
            if inst:
                submit_tools_by_inst[inst] = ev

    cards_by_anchor_seq: dict[int, dict[str, Any]] = {}
    for inst, disp_ev in dispatched.items():
        pl = disp_ev.get("payload") or {}
        cid = pl.get("component_id") or ""
        cname = COMPONENT_NAMES.get(cid, cid)
        cfg = pl.get("config") or {}
        acts = actions_by_inst.get(inst, [])
        final_acts = [a for a in acts if (a.get("payload") or {}).get("status") in ("submitted", "skipped")]
        final_ev = final_acts[-1] if final_acts else None
        proxy_tool = submit_tools_by_inst.get(inst)

        t_start = _fmt_time_only(disp_ev.get("occurred_at"))
        t_end = _fmt_time_only(final_ev.get("occurred_at")) if final_ev else t_start
        time_range = t_start if t_start == t_end else f"{t_start} → {t_end}"

        title = cfg.get("title") or ""
        paras: list[str] = []
        if cid == "C07m":
            paras.append(
                f"系统弹出「{title or '机型确认'}」卡片，加载知识库中预置的设备形态参考图，供受访者切换对比并确认常用机型。"
            )
        elif cid == "C09":
            paras.append(
                f"系统弹出对比卡片「{title}」，在左右两侧分别呈现观点「{cfg.get('left', '')}」与「{cfg.get('right', '')}」，邀请受访者点选或补充。"
            )
        elif cid == "C02":
            paras.append(
                f"系统弹出经历核对卡片「{title}」，将刚讲述的经历整理为：「{cfg.get('text', '')}」，供受访者审阅修改。"
            )
        elif cid == "C05":
            opts = cfg.get("options") or []
            paras.append(
                f"系统弹出单选卡片「{title}」，列出「{'」「'.join(opts)}」共 {len(opts)} 个选项，辅助受访者聚焦最关切的问题。"
            )
        elif cid == "C08":
            its = cfg.get("items") or []
            paras.append(
                f"系统弹出排序卡片「{title}」，将条目（{'、'.join(its)}）列为可拖拽列表，供受访者按优先级排序。"
            )
        elif cid == "C10":
            its = cfg.get("items") or []
            paras.append(
                f"系统弹出归类卡片「{title}」，将条目（{'、'.join(its)}）呈现给受访者进行分组整理。"
            )
        elif cid in ("C04", "C07a", "C07b"):
            paras.append(f"系统弹出可视化标注卡片「{title or cname}」，邀请受访者在参考图上标注位置或方向。")
        elif cid == "C11":
            paras.append(f"系统弹出媒体选段卡片「{title or cname}」，供受访者截取关键时间片段。")
        elif cid == "C12":
            paras.append(
                f"访谈进入收尾阶段，系统生成「{title or '全场印象总览'}」卡片，汇总本场对话核心要点供受访者最后核对。"
            )
        else:
            paras.append(f"系统向界面下发了「{title or cname}」交互卡片。")

        figure_bytes: bytes | None = None
        figure_caption = ""
        if final_ev:
            fpl = final_ev.get("payload") or {}
            status = fpl.get("status")
            data = fpl.get("data") or {}
            if status == "skipped":
                paras.append("结果：受访者选择跳过该卡片，未提交结构化数据。")
            else:
                via = "通过口头/文字回复并由访谈助手代为提交" if proxy_tool else "直接在界面点击操作并确认提交"
                if cid == "C07m":
                    if data.get("machine_type") or data.get("type_title"):
                        mt = data.get("type_title") or data.get("model_title") or data.get("machine_type")
                        paras.append(f"结果：受访者{via}，确认常用机型为「{mt}」。")
                        pid_photo = data.get("photo_id")
                        if pid_photo and f"kb:{pid_photo}" in images:
                            figure_bytes = _render_image_figure(images[f"kb:{pid_photo}"])
                            figure_caption = f"参考图：{mt}（{pid_photo}，仅用于形态指认）"
                    elif data.get("confirm"):
                        paras.append(f"结果：受访者{via}，确认默认展示的知识库首图符合其常用设备。")
                        if "kb:DEFAULT" in images:
                            figure_bytes = _render_image_figure(images["kb:DEFAULT"])
                            figure_caption = "参考图：知识库默认首图机型（仅用于形态指认）"
                elif cid == "C09":
                    side = data.get("selected_side")
                    if side in ("left", "right"):
                        paras.append(
                            f"结果：受访者{via}，选中「{'左侧' if side == 'left' else '右侧'}」——“{data.get(side, '')}”"
                            + (f"（补充：{data['explanation']}）" if data.get("explanation") else "")
                            + "。"
                        )
                    else:
                        paras.append(f"结果：受访者{via}，整体确认了上述对照描述。")
                elif cid == "C02":
                    paras.append(f"结果：受访者{via}，最终留存的经历描述为：“{data.get('text', '')}”。")
                elif cid == "C05":
                    ch = data.get("choice", "")
                    ot = data.get("other_text", "")
                    paras.append(f"结果：受访者{via}，选中了「{ch}」" + (f"（补充：{ot}）" if ot else "") + "。")
                elif cid == "C08":
                    ordered = data.get("items") or []
                    paras.append("结果：受访者确认的优先级排序为：" + " ＞ ".join(f"{i+1}. {x}" for i, x in enumerate(ordered)) + "。")
                elif cid == "C10":
                    grps = [f"{g.get('name')}（{'、'.join(g.get('items', []))}）" for g in data.get("groups") or []]
                    ungrp = data.get("ungrouped") or []
                    extra = f"；未归类：{'、'.join(ungrp)}" if ungrp else ""
                    paras.append(f"结果：受访者确认分组：{'；'.join(grps)}{extra}。")
                elif cid in ("C04", "C07a", "C07b"):
                    aid = data.get("annotation_asset_id") or data.get("asset_id")
                    if "strokes" in data:
                        paras.append(f"结果：受访者{via}，完成 {len(data['strokes'])} 笔自由圈画标注。")
                        if aid and f"img:{aid}" in images:
                            figure_bytes = _render_image_figure(images[f"img:{aid}"])
                            figure_caption = f"受访者提交的 {cname} 标注图"
                    elif cid == "C07b":
                        if data.get("unknown"):
                            paras.append(f"结果：受访者{via}，标记方向为“不确定”。")
                        else:
                            paras.append(f"结果：受访者{via}，基于参照「{data.get('reference', '')}」标注方向分量 ({data.get('dx')}, {data.get('dy')})。")
                    else:
                        paras.append(f"结果：受访者{via}，在图片上提交了 {data.get('shape', 'region')} 位置标注。")
                        if aid and f"img:{aid}" in images:
                            figure_bytes = _render_image_figure(images[f"img:{aid}"], data)
                            figure_caption = f"受访者提交的 {cname} 标注图"
                elif cid == "C11":
                    paras.append(f"结果：受访者{via}，选取片段 {data.get('start_seconds')}s ～ {data.get('end_seconds')}s。")
                elif cid == "C12":
                    summary_lines = "；".join(line.strip() for line in (data.get("summary") or "").splitlines() if line.strip())
                    paras.append(f"结果：受访者在界面核对无误后点击保存并结束访谈，固化总览要点：{summary_lines}。")

        anchor_seq = final_ev["sequence_no"] if final_ev else disp_ev["sequence_no"]
        cards_by_anchor_seq[anchor_seq] = {
            "badge": f"{cname} · {cid}",
            "time_range": time_range,
            "paragraphs": paras,
            "figure_bytes": figure_bytes,
            "figure_caption": figure_caption,
        }
    return cards_by_anchor_seq


def _build_highlights(record: dict[str, Any], cards: dict[int, dict[str, Any]]) -> list[str]:
    highlights: list[str] = []
    events = record.get("events") or []
    for ev in reversed(events):
        pl = ev.get("payload") or {}
        if ev.get("event_type") == "component.action" and pl.get("component_id") == "C12" and pl.get("status") == "submitted":
            for line in (pl.get("data") or {}).get("summary", "").splitlines():
                if line.strip():
                    highlights.append(line.strip())
            break

    history = record.get("intelligence_curation_history") or record.get("intelligence_curations") or []
    if history:
        last_body = history[-1].get("body") or history[-1]
        for ts in last_body.get("topic_summaries") or []:
            topic = _localize_topics([ts.get("topic", "")])
            summary = (ts.get("summary") or "").strip()
            if summary:
                highlights.append(f"【{topic}】{summary}")

    if not highlights:
        for seq in sorted(cards):
            card = cards[seq]
            res = next((p for p in card["paragraphs"] if p.startswith("结果：")), None)
            if res:
                highlights.append(f"【{card['badge']}】{res[3:]}")

    if len(highlights) < 3:
        units = (record.get("progress") or {}).get("units") or []
        claims_by_id = {c["claim_id"]: c for c in (record.get("evidence") or [])}
        for unit in sorted(units, key=lambda u: 0 if u.get("online_status") == "provisionally_qualified" else 1):
            for cid in unit.get("claim_ids") or []:
                claim = claims_by_id.get(cid)
                if claim and claim.get("text"):
                    line = f"【{_localize_topics(unit.get('topic_ids'))}】{claim['text']}"
                    if line not in highlights:
                        highlights.append(line)
                if len(highlights) >= 4:
                    break
            if len(highlights) >= 4:
                break

    return highlights[:5] or ["本场访谈处于早期阶段或暂无提炼摘要，请直接查阅下方完整对话实录。"]


def _prepare_model(
    record: dict[str, Any],
    participant_meta: dict[str, Any] | None,
    admin_meta: dict[str, Any] | None,
    images: dict[str, bytes] | None,
) -> dict[str, Any]:
    session = record.get("session") or {}
    study = session.get("study") or {}
    events = record.get("events") or []
    dialogue = record.get("dialogue") or []
    ev_by_id = {e["event_id"]: e for e in events if "event_id" in e}

    p_meta = participant_meta or {}
    a_meta = admin_meta or {}
    name = (p_meta.get("name") or study.get("participant_name") or "").strip() or "受访者"
    pid = p_meta.get("id") or study.get("participant_id") or ""
    org = (p_meta.get("organization") or "").strip()
    role = (p_meta.get("title") or study.get("participant_title") or "").strip()
    topic = (study.get("title") or "").strip() or "未命名主题"

    admin_parts = [a_meta.get("organization", ""), a_meta.get("display_name", ""), a_meta.get("title", "")]
    admin_display = " ".join(part.strip() for part in admin_parts if part and part.strip()) or study.get("admin_display_text") or "平台管理员"

    media_cnt = sum(1 for e in events if e.get("event_type") == "media.uploaded")
    tts_cnt = sum(1 for e in events if e.get("event_type") == "assistant.speech.completed")
    int_cnt = sum(1 for e in events if e.get("event_type") == "assistant.speech.interrupted")
    has_voice = media_cnt > 0 or tts_cnt > 0
    mode_short = "AI 语音通话访谈" if has_voice else "AI 文字对谈访谈"

    start_t = _fmt_cst(events[0].get("occurred_at") if events else session.get("created_at"))
    end_t = _fmt_cst(events[-1].get("occurred_at") if events else "")
    utt_cnt = sum(1 for d in dialogue if d.get("actor") == "participant")

    cards_by_seq = _build_component_cards(record, images or {})
    stream = []
    for d in dialogue:
        stream.append((d["sequence_no"], 0, "dialogue", d))
    for ev in events:
        if ev.get("event_type") == "card.selected" and (ev.get("payload") or {}).get("control") == "skip":
            stream.append((ev["sequence_no"], 1, "skip", ev))
    for seq, card in cards_by_seq.items():
        stream.append((seq, 2, "card", card))
    stream.sort(key=lambda x: (x[0], x[1]))

    seq_to_turn: dict[int, int] = {}
    turn_idx = 0
    for seq, _, kind, obj in stream:
        if kind == "dialogue":
            turn_idx += 1
            seq_to_turn[seq] = turn_idx
            obj["_turn"] = turn_idx

    def format_anchors(event_ids: list[str]) -> str:
        anchors = []
        for eid in event_ids:
            ev = ev_by_id.get(eid)
            if not ev:
                continue
            seq = ev["sequence_no"]
            anchors.append(f"第 {seq_to_turn[seq]} 轮" if seq in seq_to_turn else f"事件 #{seq}")
        return "、".join(dict.fromkeys(anchors)) or "—"

    claims_by_id = {c["claim_id"]: c for c in (record.get("evidence") or [])}
    progress = record.get("progress") or {}
    units = progress.get("units") or []
    pq_rows, cand_rows = [], []

    def _candidate_reason(claim_obj: dict[str, Any], unit_obj: dict[str, Any]) -> str:
        if claim_obj.get("unresolved_conflict"):
            return "存在跨轮陈述冲突"
        amb_reason = (claim_obj.get("ambiguity_reason") or "").strip()
        if amb_reason:
            return amb_reason
        if claim_obj.get("unresolved_critical_ambiguity", unit_obj.get("unresolved_critical_ambiguity", True)):
            return "语义存在歧义或待补充语境"
        src_evs = [ev_by_id[eid] for eid in (claim_obj.get("source_event_ids") or unit_obj.get("source_event_ids") or []) if eid in ev_by_id]
        if src_evs and all(e.get("event_type") == "component.action" for e in src_evs):
            cids = {(e.get("payload") or {}).get("component_id") for e in src_evs}
            if "C09" in cids and any(not ((e.get("payload") or {}).get("data") or {}).get("selected_side") for e in src_evs):
                return "观点对比组件未明确选边"
            return "组件提交未通过自动核验"
        if not claim_obj.get("source_quote"):
            return "摘要改写，未附原话锚点"
        return "待结合语境复核"

    for u in units:
        topics = _localize_topics(u.get("topic_ids"))
        all_cids = u.get("claim_ids") or []
        if "qualified_claim_ids" in u or "candidate_claim_ids" in u:
            q_cids = u.get("qualified_claim_ids") or []
            c_cids = u.get("candidate_claim_ids") or []
        else:
            # Backward compatibility with older snapshots lacking per-claim splits.
            q_cids = all_cids if u.get("online_status") == "provisionally_qualified" else []
            c_cids = [] if u.get("online_status") == "provisionally_qualified" else all_cids
        q_claims = [claims_by_id[cid] for cid in q_cids if cid in claims_by_id and claims_by_id[cid].get("text")]
        if q_claims:
            q_ev_ids = list(dict.fromkeys(eid for c in q_claims for eid in (c.get("source_event_ids") or u.get("source_event_ids") or [])))
            pq_rows.append((topics, [c["text"] for c in q_claims], format_anchors(q_ev_ids)))
        for cid in c_cids:
            cobj = claims_by_id.get(cid)
            if not cobj or not cobj.get("text"):
                continue
            c_anchors = format_anchors(cobj.get("source_event_ids") or u.get("source_event_ids") or [])
            reason = _candidate_reason(cobj, u)
            cand_rows.append((topics, [cobj["text"]], f"{reason}（{c_anchors}）"))

    history = record.get("intelligence_curation_history") or record.get("intelligence_curations") or []
    topic_summaries = []
    if history:
        last_body = history[-1].get("body") or history[-1]
        for ts in last_body.get("topic_summaries") or []:
            topic_summaries.append({
                "topic": _localize_topics([ts.get("topic", "")]),
                "summary": ts.get("summary", ""),
                "anchors": format_anchors(ts.get("source_event_ids") or []),
            })

    all_consents = [e for e in events if e.get("event_type") == "consent.recorded"]
    last_c = (all_consents[-1].get("payload") or {}) if all_consents else {}
    consent_str = (
        f"主研究授权：{'已同意' if last_c.get('accepted') else '未同意'}；"
        f"第三方模型：{'已授权' if last_c.get('third_party_model') else '未授权'}；"
        f"图片上传：{'已授权' if last_c.get('image_upload') else '未授权'}；"
        f"语音采集与存储：{'已授权' if last_c.get('audio_processing') else '未启用'} / {'已授权' if last_c.get('audio_storage') else '未保存'}。"
        f"派发管理员：{admin_display}。"
    )
    kb = study.get("knowledge_binding") or {}
    kb_str = f"知识包：{kb.get('kb_id') or '未绑定'}（状态：{kb.get('status', 'none')}）。"

    strats = record.get("intelligence_strategies") or []
    if strats:
        sb = strats[-1].get("body") or strats[-1]
        covered = _localize_topics(sb.get("covered_topics") or [])
        goals = "；".join(sb.get("goals") or []) or "—"
        gaps = "；".join(sb.get("open_gaps") or []) or "无显著未尽缺口"
        strat_str = f"已覆盖维度：{covered}。\n末轮规划目标：{goals}。\n待补充方向：{gaps}。"
    else:
        strat_str = "本场会话暂无后台规划记录。"

    end_ev = next((e for e in reversed(events) if e.get("event_type") == "session.ended"), None)
    end_reason = ((end_ev.get("payload") or {}).get("reason") if end_ev else None) or session.get("status")
    fetch_cnt = sum(1 for e in events if e.get("event_type") == "tool.receipt" and (e.get("payload") or {}).get("name") == "fetch_evidence_detail")
    traces = record.get("api_traces") or []
    sys_str = (
        f"交互模态：{mode_short}"
        + (f"（录音分片 {media_cnt} 段，语音播报完成 {tts_cnt} 次 / 打断 {int_cnt} 次）" if has_voice else "")
        + f"；证据细节回溯调用 {fetch_cnt} 次；结束方式：{END_REASONS.get(end_reason, str(end_reason or '—'))}；"
        + f"底层 L0 事件 {len(events)} 条、模型/平台审计记录 {len(traces)} 条。"
    )

    identity_line = name + (f"（编号 {pid}）" if pid else "")
    if org or role:
        identity_line += " · " + " · ".join(x for x in (org, role) if x)
    title_line = name + (f"（{' · '.join(x for x in (org, role) if x)}）" if (org or role) else "")
    sid = session.get("session_id") or ""

    return {
        "sid": sid,
        "topic": topic,
        "name": name,
        "title_line": title_line,
        "subtitle": f"{start_t[:10]} · {mode_short} · 归属：{admin_display}",
        "meta_rows": [
            ("受访者", identity_line),
            ("时间与方式", f"{start_t} ～ {end_t}（CST） · {mode_short}"),
            ("互动概况", f"有效对话 {len(dialogue)} 轮（受访者发言 {utt_cnt} 次），交互卡片 {len(cards_by_seq)} 项，L0 事件 {len(events)} 条"),
            ("会话标识", f"{sid}（状态：{session.get('status', '—')}）"),
        ],
        "highlights": _build_highlights(record, cards_by_seq),
        "stream": stream,
        "pq_rows": pq_rows,
        "cand_rows": cand_rows,
        "topic_summaries": topic_summaries,
        "offline_veu_validated": progress.get("offline_veu_validated"),
        "appendix_b": [
            ("知情同意与归属", consent_str),
            ("03 领域知识支撑", kb_str),
            ("04 全局研究规划", strat_str),
            ("多模态与闭环审计", sys_str),
        ],
    }


def _render_markdown(model: dict[str, Any]) -> bytes:
    lines = [
        f"# {model['topic']} · 访谈实录 — {model['title_line']}",
        "",
        f"*{model['subtitle']}*",
        "",
        "| 访谈档案 | 详情 |",
        "|---|---|",
        *[f"| {k} | {v.replace(chr(10), ' ')} |" for k, v in model["meta_rows"]],
        "",
        "## 核心发现速览",
        "",
        *[f"- {h}" for h in model["highlights"]],
        "",
        "## 一、访谈实录还原",
        "",
    ]
    for _, _, kind, obj in model["stream"]:
        if kind == "dialogue":
            tm = _fmt_time_only(obj.get("occurred_at"))
            turn = obj["_turn"]
            text = obj["display_text"]
            if obj.get("actor") == "participant":
                lines.extend([f"> **{model['name']}（第 {turn} 轮） · {tm}**", ">"])
                for ln in text.splitlines() or [""]:
                    lines.append(f"> {ln}")
                lines.append("")
            else:
                lines.extend([f"**访谈助手（第 {turn} 轮） · {tm}**", "", text, ""])
        elif kind == "skip":
            lines.extend([f"*↳ [界面动作 · {_fmt_time_only(obj.get('occurred_at'))}] 受访者点击「跳过本轮」，请求切换提问方向。*", ""])
        elif kind == "card":
            lines.extend([f"> **【界面交互卡片 · {obj['badge']}】 {obj['time_range']}**", ">"])
            for p in obj["paragraphs"]:
                lines.append(f"> {p}")
            if obj.get("figure_bytes"):
                b64 = base64.b64encode(obj["figure_bytes"]).decode("ascii")
                lines.extend([">", f"> ![{obj['figure_caption']}](data:image/jpeg;base64,{b64})", f"> *{obj['figure_caption']}*"])
            lines.append("")

    lines.extend(["---", "", "## 二、附录：已验证证据与系统运行摘要", "", "### 附录 A：已验证的访谈证据清单（05 在线 VEU 投影）", ""])
    lines.append(f"说明：以下证据来自系统 05 在线投影（`offline_veu_validated={model['offline_veu_validated']}`）。")
    lines.append("")
    if model["pq_rows"]:
        lines.extend(["#### 已核验有效证据（暂定有效）", "", "| 话题维度 | L1 证据命题 | 对话锚点 |", "|---|---|---|"])
        for topics, texts, anchors in model["pq_rows"]:
            joined = "<br>".join(f"• {t}" for t in texts)
            lines.append(f"| {topics} | {joined} | {anchors} |")
        lines.append("")
    if model["cand_rows"]:
        lines.extend(["#### 待人工复核 / 需追问的候选陈述", "", "| 话题维度 | 候选 L1 命题 | 原因与锚点 |", "|---|---|---|"])
        for topics, texts, note in model["cand_rows"]:
            joined = "<br>".join(f"• {t}" for t in texts)
            lines.append(f"| {topics} | {joined} | {note} |")
        lines.append("")
    if not model["pq_rows"] and not model["cand_rows"]:
        lines.extend(["本场会话暂未生成结构化证据单元。", ""])
    if model["topic_summaries"]:
        lines.append("#### Curator 话题阶段总结")
        lines.append("")
        for ts in model["topic_summaries"]:
            lines.append(f"- **【{ts['topic']}】** {ts['summary']}（锚点：{ts['anchors']}）")
        lines.append("")

    lines.extend(["### 附录 B：平台智能交互与研究辅助摘要", "", "| 机制维度 | 本场运行实况 |", "|---|---|"])
    for k, v in model["appendix_b"]:
        lines.append(f"| {k} | {v.replace(chr(10), ' ')} |")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _render_docx(model: dict[str, Any]) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import nsdecls, qn
    from docx.shared import Cm, Pt, RGBColor

    TEAL = RGBColor(0x1E, 0x59, 0x4A)
    TEAL_DARK = RGBColor(0x14, 0x3D, 0x32)
    DARK_TEXT = RGBColor(0x22, 0x2E, 0x29)
    MUTED_TEXT = RGBColor(0x63, 0x73, 0x6C)

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(2.1)
        sec.right_margin = Cm(2.1)
    for st_name in ("Normal", "Title", "Heading 1", "Heading 2", "Caption", "List Bullet"):
        if st_name in doc.styles:
            st = doc.styles[st_name]
            st.font.name = "Microsoft YaHei"
            st.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.styles["Normal"].font.color.rgb = DARK_TEXT

    def style_quote(p):
        pPr = p._p.get_or_add_pPr()
        pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="18" w:space="10" w:color="278272"/></w:pBdr>'))
        pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F5F9F7"/>'))
        p.paragraph_format.left_indent = Cm(0.35)
        p.paragraph_format.right_indent = Cm(0.25)

    def add_table(headers, rows, widths):
        table = doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        table._tbl.tblPr.append(parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            '<w:top w:val="single" w:sz="4" w:space="0" w:color="DCE6E2"/>'
            '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="DCE6E2"/>'
            '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="DCE6E2"/>'
            '<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
            '</w:tblBorders>'
        ))
        hdr = table.rows[0]
        hdr._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
        hdr._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, h in enumerate(headers):
            c = hdr.cells[j]
            c.width = Cm(widths[j])
            c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            c._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="EAF2EE"/>'))
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            r = p.add_run(h)
            r.bold = True
            r.font.size = Pt(9.5)
            r.font.color.rgb = TEAL
        for i, rdata in enumerate(rows):
            row = table.rows[i + 1]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            bg = "FAFCFB" if i % 2 == 1 else "FFFFFF"
            for j, val in enumerate(rdata):
                c = row.cells[j]
                c.width = Cm(widths[j])
                c.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                c._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{bg}"/>'))
                p = c.paragraphs[0]
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(2)
                p.paragraph_format.line_spacing = 1.25
                r = p.add_run(str(val))
                r.font.size = Pt(9.2)
                r.font.color.rgb = DARK_TEXT

    def add_h1(txt):
        p = doc.add_heading(txt, level=1)
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.keep_with_next = True
        for r in p.runs:
            r.font.size = Pt(13.5)
            r.font.bold = True
            r.font.color.rgb = TEAL

    def add_h2(txt):
        p = doc.add_heading(txt, level=2)
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.keep_with_next = True
        for r in p.runs:
            r.font.size = Pt(11)
            r.font.bold = True
            r.font.color.rgb = TEAL_DARK

    ep = doc.add_paragraph()
    ep.paragraph_format.space_after = Pt(2)
    er = ep.add_run(f"{model['topic']} · 深度访谈实录")
    er.bold = True
    er.font.size = Pt(9.5)
    er.font.color.rgb = TEAL

    tp = doc.add_paragraph()
    tp.paragraph_format.space_after = Pt(2)
    tr = tp.add_run(model["title_line"])
    tr.bold = True
    tr.font.size = Pt(19)
    tr.font.color.rgb = TEAL_DARK

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(8)
    sr = sp.add_run(model["subtitle"])
    sr.font.size = Pt(9.5)
    sr.font.color.rgb = MUTED_TEXT

    add_table(["访谈档案", "详情"], model["meta_rows"], [3.4, 13.4])
    add_h2("核心发现速览")
    for h in model["highlights"]:
        hp = doc.add_paragraph(style="List Bullet")
        hp.paragraph_format.space_after = Pt(3)
        hp.paragraph_format.line_spacing = 1.32
        r = hp.add_run(h)
        r.font.size = Pt(10)

    add_h1("一、访谈实录还原")
    for _, _, kind, obj in model["stream"]:
        if kind == "dialogue":
            tm = _fmt_time_only(obj.get("occurred_at"))
            turn = obj["_turn"]
            if obj.get("actor") == "participant":
                lp = doc.add_paragraph()
                style_quote(lp)
                lp.paragraph_format.space_before = Pt(5)
                lp.paragraph_format.space_after = Pt(1.5)
                lp.paragraph_format.keep_with_next = True
                r1 = lp.add_run(f"{model['name']}（第 {turn} 轮）")
                r1.bold = True
                r1.font.size = Pt(9.2)
                r1.font.color.rgb = TEAL_DARK
                r2 = lp.add_run(f"  ·  {tm}")
                r2.font.size = Pt(8.5)
                r2.font.color.rgb = MUTED_TEXT
                bp = doc.add_paragraph()
                style_quote(bp)
                bp.paragraph_format.space_after = Pt(6)
                bp.paragraph_format.line_spacing = 1.4
                br = bp.add_run(obj["display_text"])
                br.font.size = Pt(10.5)
            else:
                lp = doc.add_paragraph()
                lp.paragraph_format.space_before = Pt(7)
                lp.paragraph_format.space_after = Pt(1.5)
                lp.paragraph_format.keep_with_next = True
                r1 = lp.add_run(f"访谈助手（第 {turn} 轮）")
                r1.bold = True
                r1.font.size = Pt(9.2)
                r1.font.color.rgb = TEAL
                r2 = lp.add_run(f"  ·  {tm}")
                r2.font.size = Pt(8.5)
                r2.font.color.rgb = MUTED_TEXT
                bp = doc.add_paragraph()
                bp.paragraph_format.space_after = Pt(4)
                bp.paragraph_format.line_spacing = 1.38
                bp.add_run(obj["display_text"]).font.size = Pt(10.5)
        elif kind == "skip":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.35)
            p.paragraph_format.space_after = Pt(4)
            r = p.add_run(f"↳ [界面动作 · {_fmt_time_only(obj.get('occurred_at'))}] 受访者点击「跳过本轮」，请求切换提问方向。")
            r.italic = True
            r.font.size = Pt(9.0)
            r.font.color.rgb = MUTED_TEXT
        elif kind == "card":
            tbl = doc.add_table(rows=1, cols=1)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            tbl.autofit = False
            tbl._tbl.tblPr.append(parse_xml(
                f'<w:tblBorders {nsdecls("w")}>'
                '<w:left w:val="single" w:sz="24" w:space="0" w:color="1E594A"/>'
                '<w:top w:val="single" w:sz="4" w:space="0" w:color="D0E0DA"/>'
                '<w:right w:val="single" w:sz="4" w:space="0" w:color="D0E0DA"/>'
                '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="D0E0DA"/>'
                '</w:tblBorders>'
            ))
            row = tbl.rows[0]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            cell = row.cells[0]
            cell.width = Cm(16.4)
            cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="EEF5F2"/>'))
            hp = cell.paragraphs[0]
            hp.paragraph_format.space_after = Pt(3)
            hr = hp.add_run(f"【界面交互卡片 · {obj['badge']}】  {obj['time_range']}")
            hr.bold = True
            hr.font.size = Pt(9.5)
            hr.font.color.rgb = TEAL
            for line in obj["paragraphs"]:
                p = cell.add_paragraph()
                p.paragraph_format.space_after = Pt(2)
                p.paragraph_format.line_spacing = 1.3
                if line.startswith("结果："):
                    r0 = p.add_run("交互结果：")
                    r0.bold = True
                    r0.font.size = Pt(9.5)
                    r0.font.color.rgb = TEAL_DARK
                    p.add_run(line[3:]).font.size = Pt(9.5)
                else:
                    p.add_run(line).font.size = Pt(9.5)
            if obj.get("figure_bytes"):
                bio = io.BytesIO(obj["figure_bytes"])
                with Image.open(bio) as im:
                    w, h = im.size
                bio.seek(0)
                pp = cell.add_paragraph()
                pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pp.add_run().add_picture(bio, width=Cm(min(5.5, 5.5 * w / max(w, h))))
                cp = cell.add_paragraph()
                cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cr = cp.add_run(obj["figure_caption"])
                cr.font.size = Pt(8.5)
                cr.font.color.rgb = MUTED_TEXT
            doc.add_paragraph().paragraph_format.space_after = Pt(3)

    doc.add_page_break()
    add_h1("二、附录：已验证证据与系统运行摘要")
    add_h2("附录 A：已验证的访谈证据清单（05 在线 VEU 投影）")
    note = doc.add_paragraph(f"说明：以下证据来自系统 05 在线投影（offline_veu_validated={model['offline_veu_validated']}）。")
    note.paragraph_format.space_after = Pt(5)
    for r in note.runs:
        r.font.size = Pt(9.2)
        r.font.color.rgb = MUTED_TEXT

    if model["pq_rows"]:
        rows = [(t, "\n".join(f"• {x}" for x in txts), a) for t, txts, a in model["pq_rows"]]
        add_table(["话题维度", f"已核验有效证据（暂定有效 · {len(rows)} 项）", "对话锚点"], rows, [3.0, 11.4, 2.4])
    if model["cand_rows"]:
        sp2 = doc.add_paragraph()
        sp2.paragraph_format.space_before = Pt(6)
        sp2.paragraph_format.space_after = Pt(3)
        sr2 = sp2.add_run(f"待人工复核 / 需追问的候选陈述（共 {len(model['cand_rows'])} 项）")
        sr2.bold = True
        sr2.font.size = Pt(9.8)
        sr2.font.color.rgb = TEAL_DARK
        rows = [(t, "\n".join(f"• {x}" for x in txts), n) for t, txts, n in model["cand_rows"]]
        add_table(["话题维度", "候选 L1 命题", "原因与锚点"], rows, [3.0, 10.2, 3.6])
    if not model["pq_rows"] and not model["cand_rows"]:
        doc.add_paragraph("本场会话暂未生成结构化证据单元。")
    if model["topic_summaries"]:
        tsp = doc.add_paragraph()
        tsp.paragraph_format.space_before = Pt(6)
        for ts in model["topic_summaries"]:
            r0 = tsp.add_run(f"Curator 阶段总结【{ts['topic']}】：")
            r0.bold = True
            r0.font.size = Pt(9.5)
            r0.font.color.rgb = TEAL_DARK
            r1 = tsp.add_run(f"{ts['summary']}（锚点：{ts['anchors']}）\n")
            r1.font.size = Pt(9.5)

    add_h2("附录 B：平台智能交互与研究辅助摘要")
    add_table(["机制维度", "本场运行实况"], model["appendix_b"], [3.6, 13.2])

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _render_pdf(model: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image as PdfImage, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font_path = next((path for path in FONT_PATHS if path.is_file()), None)
    font_name = "InterviewRecordCJK" if font_path else "STSong-Light"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)) if font_path else UnicodeCIDFont(font_name))

    TEAL_HEX = colors.HexColor("#1E594A")
    DARK_HEX = colors.HexColor("#222E29")
    MUTED_HEX = colors.HexColor("#63736C")

    body = ParagraphStyle("rec_body", fontName=font_name, fontSize=10.2, leading=16, spaceAfter=4, textColor=DARK_HEX, wordWrap="CJK")
    muted = ParagraphStyle("rec_muted", parent=body, fontSize=8.8, leading=13, textColor=MUTED_HEX)
    eyebrow = ParagraphStyle("rec_eye", parent=body, fontSize=9.5, leading=13, textColor=TEAL_HEX, spaceAfter=2)
    title_st = ParagraphStyle("rec_title", parent=body, fontSize=18, leading=24, textColor=TEAL_HEX, spaceAfter=3)
    h1_st = ParagraphStyle("rec_h1", parent=body, fontSize=13, leading=19, textColor=TEAL_HEX, spaceBefore=12, spaceAfter=5, keepWithNext=True)
    h2_st = ParagraphStyle("rec_h2", parent=body, fontSize=11, leading=16, textColor=colors.HexColor("#143D32"), spaceBefore=9, spaceAfter=4, keepWithNext=True)
    label_st = ParagraphStyle("rec_lbl", parent=body, fontSize=9.0, leading=13, textColor=TEAL_HEX, spaceBefore=6, spaceAfter=1, keepWithNext=True)
    cap_st = ParagraphStyle("rec_cap", parent=muted, alignment=TA_CENTER, spaceAfter=2)

    def p(text: str, style=body):
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    def make_table(headers, rows, widths):
        data = [[p(h, ParagraphStyle("th", parent=body, fontSize=9.2, leading=13, textColor=TEAL_HEX)) for h in headers]]
        for r in rows:
            data.append([p(str(cell), ParagraphStyle("td", parent=body, fontSize=9.0, leading=13.5)) for cell in r])
        tbl = Table(data, colWidths=widths, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF2EE")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFCFB")]),
            ("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.HexColor("#DCE6E2")),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#DCE6E2")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        return tbl

    story: list[Any] = [
        p(f"{model['topic']} · 深度访谈实录", eyebrow),
        p(model["title_line"], title_st),
        p(model["subtitle"], muted),
        Spacer(1, 6),
        make_table(["访谈档案", "详情"], model["meta_rows"], [95, 400]),
        p("核心发现速览", h2_st),
        *[p(f"• {h}") for h in model["highlights"]],
        p("一、访谈实录还原", h1_st),
    ]

    for _, _, kind, obj in model["stream"]:
        if kind == "dialogue":
            tm = _fmt_time_only(obj.get("occurred_at"))
            turn = obj["_turn"]
            if obj.get("actor") == "participant":
                q_tbl = Table(
                    [[p(f"{model['name']}（第 {turn} 轮） · {tm}", ParagraphStyle("ql", parent=muted, textColor=colors.HexColor("#143D32")))],
                     [p(obj["display_text"], ParagraphStyle("qt", parent=body, spaceAfter=0))]],
                    colWidths=[485],
                )
                q_tbl.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F9F7")),
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, colors.HexColor("#278272")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, 0), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
                    ("TOPPADDING", (0, 1), (-1, 1), 1),
                    ("BOTTOMPADDING", (0, 1), (-1, 1), 6),
                ]))
                story.extend([Spacer(1, 3), q_tbl, Spacer(1, 3)])
            else:
                story.extend([p(f"访谈助手（第 {turn} 轮） · {tm}", label_st), p(obj["display_text"])])
        elif kind == "skip":
            story.append(p(f"↳ [界面动作 · {_fmt_time_only(obj.get('occurred_at'))}] 受访者点击「跳过本轮」，请求切换提问方向。", muted))
        elif kind == "card":
            card_rows: list[list[Any]] = [
                [p(f"【界面交互卡片 · {obj['badge']}】 {obj['time_range']}", ParagraphStyle("ch", parent=body, fontSize=9.5, textColor=TEAL_HEX))],
                *[[p(line, ParagraphStyle("cb", parent=body, fontSize=9.4, leading=14))] for line in obj["paragraphs"]],
            ]
            if obj.get("figure_bytes"):
                img = PdfImage(io.BytesIO(obj["figure_bytes"]))
                scale = min(160 / img.imageWidth, 140 / img.imageHeight)
                img.drawWidth, img.drawHeight = img.imageWidth * scale, img.imageHeight * scale
                img.hAlign = "CENTER"
                card_rows.append([img])
                card_rows.append([p(obj["figure_caption"], cap_st)])
            c_tbl = Table(card_rows, colWidths=[485])
            c_tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF5F2")),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, TEAL_HEX),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D0E0DA")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.extend([Spacer(1, 4), c_tbl, Spacer(1, 4)])

    story.extend([
        PageBreak(),
        p("二、附录：已验证证据与系统运行摘要", h1_st),
        p("附录 A：已验证的访谈证据清单（05 在线 VEU 投影）", h2_st),
        p(f"说明：以下证据来自系统 05 在线投影（offline_veu_validated={model['offline_veu_validated']}）。", muted),
    ])
    if model["pq_rows"]:
        rows = [(t, "\n".join(f"• {x}" for x in txts), a) for t, txts, a in model["pq_rows"]]
        story.extend([Spacer(1, 4), make_table(["话题维度", f"已核验有效证据（暂定有效 · {len(rows)} 项）", "对话锚点"], rows, [85, 330, 80])])
    if model["cand_rows"]:
        rows = [(t, "\n".join(f"• {x}" for x in txts), n) for t, txts, n in model["cand_rows"]]
        story.extend([Spacer(1, 6), p(f"待人工复核 / 需追问的候选陈述（共 {len(rows)} 项）", h2_st),
                      make_table(["话题维度", "候选 L1 命题", "原因与锚点"], rows, [85, 295, 115])])
    if not model["pq_rows"] and not model["cand_rows"]:
        story.append(p("本场会话暂未生成结构化证据单元。"))
    if model["topic_summaries"]:
        story.append(Spacer(1, 4))
        for ts in model["topic_summaries"]:
            story.append(p(f"Curator 阶段总结【{ts['topic']}】：{ts['summary']}（锚点：{ts['anchors']}）"))

    story.extend([
        p("附录 B：平台智能交互与研究辅助摘要", h2_st),
        make_table(["机制维度", "本场运行实况"], model["appendix_b"], [105, 390]),
    ])

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=f"{model['topic']}｜{model['name']}",
                      leftMargin=48, rightMargin=48, topMargin=45, bottomMargin=45).build(story)
    return buf.getvalue()


def export_session_record(
    record: dict[str, Any],
    fmt: str,
    *,
    participant_meta: dict[str, Any] | None = None,
    admin_meta: dict[str, Any] | None = None,
    images: dict[str, bytes] | None = None,
) -> tuple[bytes, str, str]:
    model = _prepare_model(record, participant_meta, admin_meta, images)
    safe_name = "".join(ch if ch not in '\\/:*?"<>|' else "_" for ch in f"{model['name']}_访谈实录_{model['sid'][:8]}")
    if fmt == "md":
        return _render_markdown(model), "text/markdown; charset=utf-8", f"{safe_name}.md"
    if fmt == "docx":
        return _render_docx(model), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", f"{safe_name}.docx"
    if fmt == "pdf":
        return _render_pdf(model), "application/pdf", f"{safe_name}.pdf"
    raise ValueError(f"Unsupported format: {fmt}")
