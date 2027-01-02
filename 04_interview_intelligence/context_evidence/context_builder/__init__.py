"""Synchronous P0 assembly over an authorized committed snapshot; no LLM calls."""
from ...contracts.knowledge import knowledge_profile
from .relevance import relevance_scores
import json
import math

from ...contracts.models import (
    ContextEnvelope, ContextError, ContextMetadata, CurrentInput, DialogueTurn,
    LocalPolicyContext, require_access,
)
from ..decision_projection import project_decisions
from ..invalidation import revision_state
from ..ledger import project_ledger
from ..progress import project_progress, progress_view
from ..strategy import StaleStrategy, strategy_view, validate_strategy_candidate

TEXT_TYPES = {"participant.utterance.final", "participant.utterance.corrected"}
MEDIA_TYPES = {"image.uploaded", "image.reference", "media.uploaded"}


def is_recording_chunk(event):
    """Session recording is an audit artifact, not a participant contribution."""
    return event.event_type == "media.uploaded" and event.payload.get("session_recording") is True


def evidence_memory(claims, query="", question=""):
    """Bound the speaking view; keep the complete ledger for progress and lookup.

    Keep two early and six recent anchors; retrieve remaining claims by
    lexical relevance up to 16 total, breaking ties by recency.
    """
    selected = claims
    if len(claims) > 16:
        texts = [claim["text"] for claim in claims]
        scores = relevance_scores(texts, query)
        question_scores = relevance_scores(texts, question)
        anchors = {0, 1, *range(max(2, len(claims) - 6), len(claims))}
        ranked = sorted((i for i in range(len(claims)) if i not in anchors),
                        key=lambda i: (scores[i] + 0.35 * question_scores[i], i), reverse=True)
        selected = [claims[i] for i in sorted(anchors | set(ranked[:16 - len(anchors)]))]
    fields = {"claim_id", "text", "level", "status", "source_event_ids", "locator",
              "source_type", "evidence_role", "confirmation_scope", "unresolved_critical_ambiguity",
              "unresolved_conflict", "source_quote", "ambiguity_reason", "context_note"}
    return [{key: value for key, value in claim.items() if key in fields} for claim in selected]


def media_allowed(event, snapshot, _visited=None):
    """Never expose deleted/unconsented media, including textual descriptions."""
    if event.event_type == "claim.proposed":
        visited = set() if _visited is None else _visited
        if event.event_id in visited:
            return False
        visited = visited | {event.event_id}
        known = {e.event_id: e for e in snapshot.events}
        sources = event.payload["claim"]["evidence_event_ids"]
        return all(ref in known and media_allowed(known[ref], snapshot, visited) for ref in sources)
    if event.event_type == "component.action":
        data = event.payload.get("data")
        asset = data.get("asset_id") if isinstance(data, dict) else None
        if asset is not None:
            return any(e.event_type in MEDIA_TYPES and e.payload.get("asset_id") == asset
                       and media_allowed(e, snapshot) for e in snapshot.events)
    if event.event_type not in MEDIA_TYPES:
        return True
    asset = event.payload.get("asset_id")
    scope = event.payload.get("consent_scope") if event.event_type == "media.uploaded" else "image_upload"
    allowed = {"image_upload": snapshot.safety.image_upload, "audio_storage": snapshot.safety.audio_storage}
    if not allowed.get(scope, False) or not isinstance(asset, str) or not asset:
        return False
    return not any(e.payload.get("asset_id") == asset and
                   (e.event_type == "media.deleted" or
                    e.event_type == "image.reference" and e.payload.get("deleted") is True)
                   for e in snapshot.events)



# Only participant-submitted component fields are model-visible. Paths, arbitrary
# nested payloads and asset references without a live authorized image stay out.
_COMPONENT_DATA = {
    "C02": ("title", "text"), "C04": ("asset_id", "shape", "x", "y", "width", "height", "annotation_asset_id", "source_asset_id", "source_kind", "strokes"),
    "C05": ("choice", "other_text"), "C06": ("review_status", "text"),
    "C07a": ("asset_id", "shape", "x", "y", "width", "height", "annotation_asset_id", "source_asset_id", "source_kind", "strokes"),
    "C07b": ("reference", "dx", "dy", "unknown", "asset_id", "annotation_asset_id", "source_asset_id", "source_kind", "strokes"),
    "C07m": ("machine_type", "type_title", "model_id", "model_title", "photo_id", "confirmed"), "C08": ("items",),
    "C09": ("left", "right", "selected_side", "explanation"), "C10": ("groups", "ungrouped"),
    "C11": ("asset_id", "start_seconds", "end_seconds"), "C12": ("summary",),
}


def component_data(event, snapshot):
    p = event.payload
    data = p.get("data")
    if not isinstance(data, dict):
        return {}
    component = p.get("component_id", "C06")
    fields = _COMPONENT_DATA.get(component, ())
    result = {}
    for key in fields:
        value = data.get(key)
        if key in ("items", "ungrouped") and isinstance(value, list) and all(isinstance(x, str) for x in value):
            result[key] = value
        elif key == "groups" and isinstance(value, list):
            result[key] = [{k: group[k] for k in ("name", "items") if k in group}
                           for group in value if isinstance(group, dict)
                           and isinstance(group.get("name"), str)
                           and isinstance(group.get("items"), list)
                           and all(isinstance(x, str) for x in group["items"])]
        elif key == "strokes" and isinstance(value, list):
            result[key] = value
        elif isinstance(value, (str, int, float, bool)):
            result[key] = value
    if "asset_id" in result:
        asset = result["asset_id"]
        authorized = any(e.event_type in MEDIA_TYPES and e.payload.get("asset_id") == asset
                         and media_allowed(e, snapshot) for e in snapshot.events)
        if not authorized:
            return {}
    return result


def _annotation_summary(data: dict) -> dict | None:
    strokes = data.get("strokes")
    if not isinstance(strokes, list) or not strokes:
        return None
    non_empty = [s for s in strokes if isinstance(s, list) and s]
    if not non_empty:
        return None
    count = len(non_empty)
    regions = []
    for stroke in non_empty:
        pts = [
            (pt["x"], pt["y"])
            for pt in stroke
            if isinstance(pt, dict)
            and type(pt.get("x")) in (int, float)
            and type(pt.get("y")) in (int, float)
            and 0 <= pt["x"] <= 1
            and 0 <= pt["y"] <= 1
        ]
        if not pts:
            continue
        cx = sum(x for x, _ in pts) / len(pts)
        cy = sum(y for _, y in pts) / len(pts)
        col = "左" if cx < 0.33 else ("中" if cx <= 0.67 else "右")
        row = "上" if cy < 0.33 else ("中" if cy <= 0.67 else "下")
        regions.append("正中" if (col == "中" and row == "中") else f"{col}{row}")
    region_text = "、".join(regions) if regions else "未知区域"
    return {
        "stroke_count": count,
        "regions": regions,
        "note": f"受访者共标注了 {count} 处（大致位置：{region_text}）。若本轮附带图片，请结合画面核对对应部位；若未附带图片，请勿臆测具体部件，可按数量请对方简述。",
    }


def render_event(event, snapshot):
    """Explicit payload allowlist: storage paths, raw audio and arbitrary fields stay private."""
    p, t = event.payload, event.event_type
    if t in MEDIA_TYPES and not media_allowed(event, snapshot):
        return "[受限媒体已隔离]"
    if t in TEXT_TYPES:
        if not isinstance(p.get("text"), str) or not p["text"].strip():
            raise ContextError("Participant input has no usable text")
        return p["text"]
    if t == "assistant.question.approved":
        action = p.get("action", {})
        if not isinstance(action, dict) or not isinstance(action.get("question"), str):
            raise ContextError("Malformed assistant question")
        return action["question"]
    allowed = {
        "card.shown": ("card_id", "component_id", "component_version", "choices", "prompt"),
        "card.selected": ("card_id", "choice", "control"),
        "image.reference": ("asset_id", "x", "y", "width", "height", "description"),
        "image.uploaded": ("asset_id",),
        "media.uploaded": ("asset_id", "content_type", "consent_scope", "duration_seconds"),
        "component.dispatched": ("component_instance_id", "decision_id", "component_id", "component_version", "trigger_type", "candidate_text", "candidate_claim_id", "source_event_ids"),
        "component.action": ("component_instance_id", "decision_id", "component_id", "component_version", "status", "data", "input_contract_result", "candidate_claim_id", "source_event_ids", "supersedes_event_id"),
        "tool.receipt": ("decision_id", "status"),
        "evidence.corrected": ("text",),
    }
    if t in allowed:
        fields = {k: p[k] for k in allowed[t] if k in p and p[k] is not None}
        if t == "component.action" and "data" in fields:
            fields["data"] = component_data(event, snapshot)
            if (p.get("component_id") in ("C04", "C07a", "C07b")
                    and p.get("status") == "submitted"
                    and isinstance(fields.get("data"), dict)):
                summary = _annotation_summary(fields["data"])
                if summary is not None:
                    fields["annotation_summary"] = summary
        for key, value in fields.items():
            if key == "choices":
                valid = isinstance(value, list) and all(isinstance(x, str) for x in value)
            elif key == "source_event_ids":
                valid = isinstance(value, list) and all(isinstance(x, str) for x in value)
            elif key in ("data", "annotation_summary"):
                valid = isinstance(value, dict)
            elif key in ("x", "y", "width", "height"):
                valid = type(value) in (int, float) and 0 <= value <= 1
            elif key == "duration_seconds":
                valid = type(value) in (int, float) and math.isfinite(value) and value > 0
            else:
                valid = isinstance(value, str)
            if not valid:
                raise ContextError("Display payload schema validation failed")
        if t == "card.selected" and p.get("control") == "request_aids":
            fields["participant_request"] = "受访者主动请求展示可跳过的话题回顾选项；再次请求表示希望重新展示。"
        return json.dumps({"type": t, **fields}, ensure_ascii=False)
    return "[平台事件已提交]"


def _current(event, snapshot):
    kind = "component_action"
    if event.event_type == "consent.recorded":
        return CurrentInput(
            event_id=event.event_id,
            kind="session_opening",
            text="受访者已完成知情同意，请基于研究主题与目的生成亲切自然、低负担的开场白与首个引导问题。",
        )
    if event.event_type == "participant.utterance.corrected":
        kind = "corrected_transcript" if event.modality == "voice" else "correction"
    elif event.event_type == "participant.utterance.final":
        kind = "final_transcript" if event.modality == "voice" else "text"
    return CurrentInput(event_id=event.event_id, kind=kind, text=render_event(event, snapshot),
                        supersedes_event_id=event.payload.get("correction_of", event.payload.get("supersedes_event_id")))


def _covered_summary(snapshot, curator_candidate, through_event_seq, revisions, *, limit=10):
    """Aggregate valid, non-superseded topic summaries from Curator history."""
    if curator_candidate is None or revisions.quarantine_all:
        return []
    publications = curator_candidate if isinstance(curator_candidate, list) else [curator_candidate]
    events_by_id = {e.event_id: e for e in snapshot.events}
    topics = {}
    for pub in publications:
        data = pub.model_dump() if hasattr(pub, "model_dump") else pub
        if not isinstance(data, dict):
            continue
        if data.get("session_id") != snapshot.session_id or (data.get("based_on_event_seq") or 0) > through_event_seq:
            continue
        for item in data.get("topic_summaries") or []:
            topic = (item.get("topic") or "").strip()
            summary = (item.get("summary") or "").strip()
            refs = item.get("source_event_ids") or []
            if not topic or not summary or not refs:
                continue
            if any(ref not in events_by_id or events_by_id[ref].sequence_no > through_event_seq for ref in refs):
                continue
            if revisions.blocks(refs):
                continue
            if any(not media_allowed(events_by_id[ref], snapshot) for ref in refs):
                continue
            topics.pop(topic, None)
            topics[topic] = {"topic": topic, "summary": summary}
    return list(topics.values())[-limit:]


def _completed_components(snapshot, through_events, revisions):
    """List submitted, non-invalidated components so 01 avoids re-dispatching one-shot aids."""
    labels = {}
    for event in through_events:
        if event.event_type != "component.action" or event.payload.get("status") != "submitted":
            continue
        if event.event_id in revisions.invalid_event_ids or not media_allowed(event, snapshot):
            continue
        cid = event.payload.get("component_id")
        if not isinstance(cid, str) or not cid:
            continue
        data = component_data(event, snapshot)
        if cid == "C07m":
            detail = data.get("type_title") or data.get("model_title") or data.get("machine_type") or ""
            label = f"C07m(已确认: {detail})" if detail else "C07m(已确认)"
        else:
            label = f"{cid}(已提交)"
        labels.pop(cid, None)
        labels[cid] = label
    return list(labels.values())


def buildLocalContext(snapshot, through_event_seq, *, strategy_candidate=None, curator_candidate=None,
                      max_recent_events=48, max_context_chars=24000,
                      external_model=True, force_safe_fallback=False,
                      retrieval_client=None, model_id=None, knowledge_limit=3):
    """02 calls after commit. Only envelope.for_model() is sent to 01.

    A fresh snapshot must include the current committed head, even for historical
    N, so later withdrawals/corrections cannot resurrect obsolete derived state.
    Published candidates are optional and revalidated; no background task is awaited.
    max_context_chars bounds the serialized model view (characters, not tokens).
    """
    require_access(snapshot, external_model=external_model)
    if (type(through_event_seq) is not int or through_event_seq < 1
            or type(max_recent_events) is not int or max_recent_events < 0
            or type(max_context_chars) is not int or max_context_chars < 1):
        raise ContextError("Invalid context range or budget")
    through = [e for e in snapshot.events if e.sequence_no <= through_event_seq]
    if not through or through[-1].sequence_no != through_event_seq:
        raise ContextError("Requested event is not committed")
    current_event = through[-1]
    current = _current(current_event, snapshot)
    revisions = revision_state(snapshot.events)
    warnings = []
    if revisions.invalid_event_ids:
        warnings.append("相关原话或命题已更正/撤销；失效内容仅供追溯，不可继续作为当前事实。")
    if revisions.quarantine_all or revisions.quarantined_event_ids:
        warnings.append("更正的指向尚待明确；相关派生信息已隔离，请以中性方式澄清。")
    history = []
    for event in through[:-1]:
        if is_recording_chunk(event):
            continue
        if event.event_type not in TEXT_TYPES | MEDIA_TYPES | {"assistant.question.approved", "card.selected", "component.action"}:
            continue
        if event.event_type == "component.action" and event.payload.get("status") == "rendered":
            continue  # ACK is in the decision projection, not a spoken user turn.
        if event.event_type in MEDIA_TYPES and not media_allowed(event, snapshot):
            continue
        if event.actor not in ("participant", "assistant"):
            continue
        history.append(DialogueTurn(
            event_id=event.event_id, speaker=event.actor, text=render_event(event, snapshot),
            supersedes_event_id=event.payload.get("correction_of", event.payload.get("supersedes_event_id")),
            superseded=event.event_id in revisions.invalid_event_ids,
        ))
    degraded = force_safe_fallback
    evidence, decisions, strategy, covered_summary, completed_components = [], [], None, [], []
    if not force_safe_fallback:
        try:
            decisions = project_decisions(through, verification_events=snapshot.events)[-2:]
            # All-head projection checks status; only claims/reviews <= N can enter this view.
            claims_at_n = {c["claim_id"]: c for c in project_ledger(through)}
            for claim in project_ledger(snapshot.events):
                if claim["claim_id"] not in claims_at_n:
                    continue
                if claim["status"] not in ("proposed", "confirmed", "uncertain") or claim["quarantined"]:
                    continue
                if any(not media_allowed(next(e for e in snapshot.events if e.event_id == ref), snapshot)
                       for ref in claim["source_event_ids"]):
                    continue
                # Preserve status as of N, while still applying current invalidation.
                evidence.append(claims_at_n[claim["claim_id"]])
            if curator_candidate is not None:
                from ..curator.curator import project_curated_claims
                legacy_ids = {c["claim_id"] for c in project_ledger(snapshot.events)}
                evidence.extend(c for c in project_curated_claims(
                    snapshot, curator_candidate, through_event_seq=through_event_seq,
                    external_model=external_model) if c["claim_id"] not in legacy_ids)
                covered_summary = _covered_summary(snapshot, curator_candidate, through_event_seq, revisions)
            completed_components = _completed_components(snapshot, through[:-1], revisions)
            if strategy_candidate is not None:
                try:
                    candidate = validate_strategy_candidate(strategy_candidate, snapshot, external_model=external_model)
                    if candidate.based_on_event_seq <= through_event_seq:
                        strategy = strategy_view(candidate, through_events=through)
                except StaleStrategy:
                    warnings.append("先前策略已失效；继续根据当前原话自然对谈。")
        except ContextError:
            # Derived-state failure never authorizes reusing previous claims/strategies.
            degraded = True
            evidence, decisions, strategy, covered_summary, completed_components = [], [], None, [], []
    total_history = len(history)
    if max_recent_events and total_history > max_recent_events:
        if max_recent_events >= 8 and not covered_summary:
            # Retain opening anchor turns only before topic summaries are available;
            # once covered_summary exists, avoid locking unclarified early utterances at the top.
            opening_anchors = history[:2]
            recent_window = history[-(max_recent_events - len(opening_anchors)):]
            anchor_ids = {h.event_id for h in opening_anchors}
            history = opening_anchors + [h for h in recent_window if h.event_id not in anchor_ids]
        else:
            history = history[-max_recent_events:]
    elif max_recent_events:
        pass
    else:
        history = []
    if degraded:
        warnings.append("派生信息暂不可用；本轮仅使用已提交原话与当前权限，不引用旧证据或策略。")
    knowledge = []
    if retrieval_client is not None and not degraded and current_event.event_type in (*TEXT_TYPES, "consent.recorded"):
        query = (" ".join(snapshot.study_context.get(k, "") for k in ("topic", "purpose")).strip()
                 if current_event.event_type == "consent.recorded" else current.text)
        if query:
            try:
                hits = retrieval_client.retrieve(query, purpose="local_context",
                                                 model_id=model_id, limit=knowledge_limit)
                for hit in hits:
                    # Explicit public-domain mapping; private session evidence never
                    # enters 03. The same source field is retained for provenance.
                    source_type = {
                        "FIELD_CONTEXT": "FIELD_CONTEXT", "field_context": "FIELD_CONTEXT",
                        "DEVICE_VERIFIED": "DEVICE_VERIFIED", "device_verified": "DEVICE_VERIFIED",
                        "INTERVIEW_METHOD": "INTERVIEW_METHOD", "interview_method": "INTERVIEW_METHOD",
                    }.get(hit.get("source_type"))
                    locator = hit.get("source_locator")
                    if (source_type and locator and hit.get("kb_version")
                            and isinstance(hit.get("text"), str)
                            and (hit.get("model_scope") is None or hit.get("model_scope") == model_id)):
                        knowledge.append({**hit, "source_type": source_type, "locator": locator})
            except Exception:
                # Public KB lookup is optional; never reuse cached hits after failure.
                knowledge = []
    progress = None if degraded or revisions.quarantine_all or revisions.quarantined_event_ids else progress_view(
        project_progress(snapshot, evidence, through_event_seq=through_event_seq))
    # The immediately preceding question supplies context for short answers.
    # Rank only the authorized, currently valid ledger projected above.
    question = (history[-1].text if history and history[-1].speaker == "assistant"
                and not history[-1].superseded and current_event.event_type in TEXT_TYPES else "")
    memory = evidence_memory(evidence, current.text if current_event.event_type in TEXT_TYPES else "", question)
    context = LocalPolicyContext(
        study_context=snapshot.study_context,
        current_input=current, recent_dialogue=history, recent_decisions=decisions,
        effective_evidence=memory,
        covered_summary=covered_summary or None,
        completed_components=completed_components or None,
        context_warnings=warnings, strategy=strategy,
        progress=progress,
        derived_context_status="quarantined" if degraded or revisions.quarantine_all or revisions.quarantined_event_ids else "validated",
        domain_knowledge=knowledge, knowledge_profile=knowledge_profile(retrieval_client),
    )
    def size():
        return len(json.dumps(context.model_dump(exclude_none=True), ensure_ascii=False))
    # Drop derived sections before raw history; the current event is never truncated.
    if size() > max_context_chars:
        context = context.model_copy(update={
            "effective_evidence": [], "covered_summary": None, "completed_components": None,
            "recent_decisions": [], "strategy": None, "progress": None,
            "derived_context_status": "quarantined",
            "domain_knowledge": [], "knowledge_profile": None,
            "context_warnings": [*context.context_warnings, "上下文预算有限；本轮仅保留必要原话，不引用派生结论。"],
        })
        degraded = True
    while size() > max_context_chars and context.recent_dialogue:
        context = context.model_copy(update={"recent_dialogue": context.recent_dialogue[1:]})
    if size() > max_context_chars:
        raise ContextError("Current input exceeds context budget; safe assembly is unavailable")
    return ContextEnvelope(model_context=context, metadata=ContextMetadata(
        session_id=snapshot.session_id, through_event_seq=through_event_seq,
        committed_head_seq=snapshot.head, degraded=degraded,
        omitted_dialogue_events=total_history - len(context.recent_dialogue),
        omitted_evidence_claims=len(evidence) - len(context.effective_evidence),
        omitted_recording_events=sum(is_recording_chunk(e) for e in through[:-1]),
    ))
