"""02 owns commit, dispatch and receipts; 05 assembles, 01 decides.

The model runs outside the session lock. Every result is checked against the
committed event head before publication. This remains a single-worker runtime.
"""
import asyncio
import base64
from copy import copy, deepcopy
from io import BytesIO
import json
import os

from fastapi import HTTPException
from jsonschema import Draft202012Validator

from . import component_input


def _user_content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                return block["text"]
    return "{}"


class MockAdapter:
    external = False
    supports_vision = False

    def complete(self, messages, tools):
        from local_policy.policy import ModelTurn
        context = json.loads(_user_content_text(messages[1]["content"]))
        current = context["current_input"]
        if current["kind"] == "session_opening":
            topic = context["study_context"]["topic"]
            return ModelTurn({"role": "assistant", "content": f"您好！今天想轻松聊聊「{topic}」，没有对错，按您平时习惯说就行。您平时一般会在什么情况或场合接触到它？"})
        if not any(message["role"] == "tool" for message in messages):
            component = "C06" if current["kind"] in ("text", "correction") and any(word in current["text"] for word in ("请核对", "帮我核对")) else "C03" if '"request_aids"' in current["text"] else None
            if component:
                sources = [item for item in context["recent_dialogue"] if item["speaker"] == "participant" and not item["text"].startswith('{')]
                source = sources[-1]["event_id"] if sources else current["event_id"]
                claims = [c for c in context.get("effective_evidence", []) if c.get("claim_id", "").startswith("curator:") and c.get("level") == "L1" and c.get("status") in ("proposed", "uncertain")]
                args = {"component_id": component, "trigger_type": "T2" if component == "C06" else "T1",
                    "reason": "合成模型演示受访者主动请求", "source_event_ids": [source], "skippable": True}
                if component == "C06" and claims:
                    args.update(claim_id=claims[-1]["claim_id"], source_event_ids=claims[-1]["source_event_ids"])
                return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "mock-" + current["event_id"], "type": "function", "function": {"name": "show_component", "arguments": json.dumps(args, ensure_ascii=False)}}]})
        return ModelTurn({"role": "assistant", "content": "您还想补充哪些使用体验？也可以换个话题或跳过。"})


async def configure(app, api):
    # Missing sibling packages fail at startup, not silently switch policy.
    from local_policy.policy import NativeChatAdapter
    from interview_intelligence.adapters.platform02 import Platform02Reader  # noqa: F401
    if os.getenv("LLM_PROVIDER", "mock") == "mock":
        adapter = MockAdapter()
    else:
        from local_policy.transport import HttpsTransport, ModelConfig
        adapter = NativeChatAdapter(os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")),
            HttpsTransport(ModelConfig(os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
                os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")),
                os.environ.get("LLM_API_KEY") or os.environ["DEEPSEEK_API_KEY"]),
                timeout=20, max_tokens=2560, thinking="enabled", reasoning_effort="low"))
        adapter.external = True
    app.state.local_policy_adapter = adapter
    reader = make_reader(api, app.state.knowledge_provider, session_knowledge=True)
    from interview_intelligence.global_planner import GlobalPlanner
    from interview_intelligence.context_evidence.curator import EvidenceCurator
    from interview_intelligence.scheduler import TaskScheduler
    if getattr(adapter, "external", True):
        planner_transport = HttpsTransport(adapter.transport.config, timeout=25, max_tokens=2560,
            thinking="enabled", reasoning_effort="low")
        planner = GlobalPlanner(adapter.model, planner_transport, retrieval_client=reader.retrieval_client, external_model=True)
        curator_transport = HttpsTransport(adapter.transport.config, timeout=20, max_tokens=2048, thinking="disabled")
        curator = EvidenceCurator(adapter.model, curator_transport, retrieval_client=reader.retrieval_client, external_model=True)
    else:
        planner = GlobalPlanner("mock-global-planner", mock_planner_transport, retrieval_client=reader.retrieval_client, external_model=False)
        curator = EvidenceCurator("mock-evidence-curator", mock_curator_transport, retrieval_client=reader.retrieval_client, external_model=False)
    scheduler = TaskScheduler(reader, planner, curator=curator, timeout_seconds=30,
        authorization_for_session=lambda sid: "Bearer " + api.token_for(sid))
    await scheduler.initialize(api.engine)
    app.state.context_reader, app.state.planner_scheduler = reader, scheduler
    from .api_trace import Recorder, RecordedTransport, RecordedMockAdapter
    recorder = Recorder(api)
    if isinstance(adapter, NativeChatAdapter):
        adapter.transport = RecordedTransport(adapter.transport, recorder, "local_policy")
    else:
        app.state.local_policy_adapter = RecordedMockAdapter(adapter, recorder)
    planner.transport = RecordedTransport(planner.transport, recorder, "global_planner")
    curator.transport = RecordedTransport(curator.transport, recorder, "evidence_curator")


def mock_planner_transport(body):
    """Synthetic JSON model response; the real planner parser/publisher still runs."""
    source = json.loads(body["messages"][1]["content"])["snapshot"]
    timeline = source["timeline"]
    current = next((e for e in reversed(timeline) if e["actor"] == "participant"), timeline[-1])
    candidate = {"schema_version": "0.1", "session_id": source["session_id"],
        "based_on_event_seq": source["based_on_event_seq"], "depends_on_event_ids": [current["event_id"]],
        "goals": ["继续理解受访者自行提出的体验"], "covered_topics": [], "open_gaps": [],
        "proposed_next_directions": ["按受访者意愿继续或换话题"],
        "anti_leading_constraints": ["不得将领域先验视为本会话事实"], "planner_version": source["planner_version"]}
    return {"model": "mock-global-planner", "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(candidate, ensure_ascii=False)}}]}


def mock_curator_transport(body):
    """Synthetic candidate cites only a participant's committed utterance."""
    source = json.loads(body["messages"][1]["content"])["snapshot"]
    utterance = next((e for e in reversed(source["timeline"]) if e["event_type"] in
        ("participant.utterance.final", "participant.utterance.corrected") and e.get("text") and not e.get("superseded")), None)
    claims = ([{"claim_id": "mock-" + utterance["event_id"], "text": utterance["text"],
        "level": "L1", "source_event_ids": [utterance["event_id"]], "status": "proposed"}]
        if utterance else [])
    candidate = {"schema_version": "0.1", "session_id": source["session_id"],
        "based_on_event_seq": source["based_on_event_seq"], "candidate_claims": claims,
        "topic_summaries": [], "conflicts": [], "curator_version": source["curator_version"]}
    return {"model": "mock-evidence-curator", "choices": [{"finish_reason": "stop",
        "message": {"content": json.dumps(candidate, ensure_ascii=False)}}]}


def make_reader(api, provider=None, *, session_knowledge=False):
    from interview_intelligence.adapters.platform02 import Platform02Reader
    from .knowledge_provider import session_provider
    return Platform02Reader(api.Session, api.Event, api.auth,
        lambda value: api.locks.setdefault(value, asyncio.Lock()), retrieval_client=provider,
        retrieval_resolver=(lambda sid: session_provider(api, sid)) if session_knowledge else None)


def _has_families(api, state):
    provider = api.app.state.knowledge_catalog.for_study(state.get("study") or {})
    if provider is None:
        return False
    try:
        families = provider.resource("families")
        return isinstance(families, list) and len(families) > 0
    except Exception:
        return False


def _confirmed_family_photo_id(api, state, events) -> str | None:
    for event in reversed(events):
        if event.get("event_type") != "component.action":
            continue
        payload = event.get("payload") or {}
        if payload.get("component_id") != "C07m" or payload.get("status") != "submitted":
            continue
        data = payload.get("data") or {}
        if data.get("confirmed") is False:
            return None
        photo_id = data.get("photo_id")
        if isinstance(photo_id, str) and photo_id.strip():
            return photo_id.strip()
        family_id = data.get("machine_type") or data.get("model_id")
        if not family_id:
            return None
        catalog = getattr(api.app.state, "knowledge_catalog", None)
        provider = catalog.for_study(state.get("study") or {}) if catalog is not None else None
        if provider is None:
            return None
        try:
            families = provider.resource("families")
        except Exception:
            return None
        if isinstance(families, list):
            for item in families:
                if isinstance(item, dict) and item.get("id") == family_id:
                    pid = item.get("photo_id")
                    if isinstance(pid, str) and pid.strip():
                        return pid.strip()
        return None
    return None


def tools_for(state, *, curated=(), review_available=True, families_available=None):
    from local_policy.policy import REFERENCE_TOOLS
    tools = deepcopy(REFERENCE_TOOLS)
    from .component_contracts import TRIGGERS, COMPONENT_USES, display_branches
    consent = state.get("consent", {})
    image_ids = [a["asset_id"] for a in state.get("images", []) if consent.get("image_upload")]
    media_ids = [a["asset_id"] for a in state.get("media", []) if not a.get("session_recording")
                 and consent.get(a.get("consent_scope", "image_upload"))]
    is_kb_bound = state.get("study", {}).get("knowledge_binding", {}).get("status") == "bound"
    has_families = is_kb_bound if families_available is None else bool(families_available)
    c07m_confirmed = any(
        c.get("component_id") == "C07m" and c.get("status") == "submitted"
        and any(a.get("status") == "submitted" and (a.get("data") or {}).get("confirmed") is not False
                for a in c.get("actions", []))
        for c in state.get("components", [])
    )
    ids = [cid for cid in TRIGGERS if not (
        (cid in ("C04", "C07a") and not image_ids and not is_kb_bound)
        or (cid == "C11" and not media_ids and not is_kb_bound)
        or (cid == "C07m" and (not has_families or c07m_confirmed))
        or (cid == "C03" and not review_available))]
    mounted = state.get("study", {}).get("enabled_components")
    if mounted is not None:
        ids = [cid for cid in ids if cid in mounted]
    if not ids:
        return [tool for tool in tools if tool["function"]["name"] != "show_component"]
    display = tools[1]["function"]
    parameters = display["parameters"]
    parameters["properties"]["component_id"] = {"enum": ids}
    parameters["oneOf"] = display_branches(ids, image_ids=image_ids, media_ids=media_ids)
    display["description"] = (
        "积极主动发起交互组件辅助受访者选型、对比、排序、归类、指认部位或整理经历（支持屏幕交互，也可直接口述代操作或跳过）。"
        "发起组件展示时，必须为组件动态生成贴近当前话题的具体大标题（config.title）和引导副标题（config.prompt），初值取自原话事实；文字组件无需03知识库。\n"
        + "\n".join(f"{cid} ({'/'.join(TRIGGERS[cid])}): {COMPONENT_USES[cid]}" for cid in ids)
        + ("" if "C06" not in ids else "\nC06候选已就绪，选择effective_evidence中的claim_id。" if curated else
           "\nC06候选尚未就绪：明确要求核对时可请求后台整理。"))
    parameters["properties"]["claim_id"] = ({"type": "string", "enum": [c["claim_id"] for c in curated]}
        if curated else {"type": "string", "minLength": 1})
    return tools


def _is_transient_transport_error(exc):
    return isinstance(exc, TimeoutError) or (
        type(exc) is ValueError and str(exc) == "Model transport unavailable or timed out"
    )


def _is_vision_rejected_error(exc):
    return type(exc) is ValueError and str(exc) in ("Model HTTP 400", "Model HTTP 422")


def _encode_image_data_url(path, *, max_side=1024, max_png_bytes=400_000):
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        normalized = ImageOps.exif_transpose(im)
        if max(normalized.size) > max_side:
            normalized = normalized.copy()
            normalized.thumbnail((max_side, max_side))
        png_buf = BytesIO()
        normalized.save(png_buf, format="PNG")
        png_bytes = png_buf.getvalue()
        if len(png_bytes) <= max_png_bytes:
            return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
        rgb = normalized.convert("RGB")
        jpg_buf = BytesIO()
        rgb.save(jpg_buf, format="JPEG", quality=88)
        return "data:image/jpeg;base64," + base64.b64encode(jpg_buf.getvalue()).decode("ascii")


def _turn_image_inputs(api, state, trigger, *, external, turn_adapter):
    if not getattr(turn_adapter, "supports_vision", False):
        return []
    consent = state.get("consent") or {}
    if not consent.get("image_upload") or (external and not consent.get("third_party_model")):
        return []
    asset_ids = []
    et, payload = trigger.get("event_type"), trigger.get("payload") or {}
    if et == "component.action" and payload.get("component_id") in ("C04", "C07a", "C07b") and payload.get("status") == "submitted":
        data = payload.get("data") or {}
        aid = data.get("annotation_asset_id") or data.get("asset_id")
        if isinstance(aid, str) and aid:
            asset_ids.append(aid)
    elif et == "image.uploaded":
        aid = payload.get("asset_id")
        if isinstance(aid, str) and aid:
            asset_ids.append(aid)
    if not asset_ids:
        return []
    live_ids = {img["asset_id"] for img in state.get("images", []) if isinstance(img, dict) and img.get("asset_id")}
    images = []
    for aid in dict.fromkeys(asset_ids):
        if aid not in live_ids:
            continue
        path = api.IMAGES / aid
        if not path.is_file():
            continue
        try:
            images.append({"url": _encode_image_data_url(path), "detail": "high"})
        except Exception:
            continue
    return images


async def _run_decide(sid, trigger, context, tools, turn_adapter, history=None, image_inputs=None):
    """Run 01 decide under API trace scope with transient retry and vision-400 text fallback."""
    from local_policy.policy import decide
    from .api_trace import scope
    scope_token = scope.set({"session_id": sid, "trigger_event_id": trigger["event_id"],
                             "through_event_seq": trigger["sequence_no"]})
    current_images = list(image_inputs or [])
    try:
        for attempt in range(2):
            try:
                return await asyncio.to_thread(decide, context, tools, turn_adapter,
                    tool_history=history or [],
                    continuation_event_id=trigger["event_id"] if history else None,
                    validate_tool_arguments=False,
                    image_inputs=current_images or None)
            except Exception as exc:
                if current_images and _is_vision_rejected_error(exc):
                    # Admin-bound or third-party model may be text-only; retry once without images.
                    current_images = []
                    continue
                if attempt == 0 and not history and _is_transient_transport_error(exc):
                    await asyncio.sleep(0.3)
                    continue
                raise
    finally:
        scope.reset(scope_token)


async def _persist_events(db, api, sid, events, start):
    new_events = events[start:]
    for event in new_events:
        db.add(api.Event(id=event["event_id"], session_id=sid, sequence_no=event["sequence_no"], body=event))
    if any(event.get("event_type") == "session.ended" for event in new_events):
        await api.sync_participant_on_session_ended(db, sid, events)
    await db.commit()


async def _resolve_turn_adapter(api, sid):
    default_adapter = api.app.state.local_policy_adapter
    try:
        from .admin import get_effective_api_config
        eff = await get_effective_api_config(session_id=sid)
        if eff.get("source") == "admin_bound" and eff.get("llm_api_key"):
            from local_policy.policy import NativeChatAdapter
            from local_policy.transport import HttpsTransport, ModelConfig
            transport = HttpsTransport(
                ModelConfig(eff["llm_base_url"], eff["llm_model"], eff["llm_api_key"]),
                timeout=20, max_tokens=2560, thinking="enabled", reasoning_effort="low"
            )
            return NativeChatAdapter(eff["llm_model"], transport)
    except Exception:
        pass
    return default_adapter


async def respond(api, sid, authorization, trigger, expected_head, *, recovered_history=None):
    adapter = await _resolve_turn_adapter(api, sid)
    external = getattr(adapter, "external", True)
    reader = getattr(api.app.state, "context_reader", None) or make_reader(api, getattr(api.app.state, "knowledge_provider", None))
    lock = api.locks.setdefault(sid, asyncio.Lock())
    history = list(recovered_history or [])

    async def current(db):
        nonlocal expected_head
        row = await api.auth(db, sid, authorization)
        api.current_study.set(row.study or api.STUDY)
        state = api.snapshot(sid, await api.get_events(db, sid), row.study or api.STUDY)
        allowed = (state["status"] == "active" and state["consent"]["accepted"]
            and not state["handoff"] and (not external or state["consent"].get("third_party_model")))
        appended = state["events"][expected_head:]
        if appended and all(
            (event["event_type"] == "component.action" and event["payload"].get("status") == "rendered")
            or event["event_type"] == "assistant.speech.completed"
            or (event["event_type"] == "media.uploaded" and event["payload"].get("session_recording") is True)
            for event in appended
        ):
            # Audit recording and playout/render acknowledgements do not change
            # the participant turn. Consent/lifecycle are still checked above.
            expected_head = len(state["events"])
        return state, allowed and len(state["events"]) == expected_head

    async def persist(db, events, start):
        await _persist_events(db, api, sid, events, start)

    async def fallback(code):
        nonlocal expected_head
        async with lock, api.Session() as db:
            state, valid = await current(db)
            if valid:
                events = state["events"]
                start = len(events)
                api.append(events, sid, "system.error", {"component": "local_policy", "code": code, "fallback": "neutral_question"})
                api.append(events, sid, "assistant.question.approved", {"stage": state["stage"], "action": api.fallback_action(state, events)}, "assistant", "text")
                await persist(db, events, start)
                expected_head = len(events)
            return api.participant_view(api.snapshot(sid, state["events"], state["study"]))

    for step in range(3):
        async with lock, api.Session() as db:
            state, valid = await current(db)
            if not valid:
                return api.participant_view(state)
            active_component = component_input.active_before(api, sid, state, trigger)
            families_available = _has_families(api, state)
            review_available = bool(api.review_topics(state["events"]))
            tools = tools_for(state, families_available=families_available, review_available=review_available)
            if active_component:
                tools.append(component_input.tool_for(active_component))
            from . import session_control
            if os.getenv('ADAPTIVE_CLOSURE_ENABLED', 'true').lower() == 'true':
                tools.append(session_control.tool(trigger['event_id']))
            if recovered_history or (trigger["event_type"] == "component.action" and trigger["payload"].get("component_id") == "C12"):
                # Recovery and closing summaries must not dispatch another UI effect.
                tools = [tool for tool in tools if tool['function']['name'] not in ('show_component', 'submit_component')]
        try:
            envelope = await reader.buildLocalContext(sid, trigger["sequence_no"], authorization,
                available_tools=[t["function"]["name"] for t in tools], external_model=external)
            context = envelope.for_model()
            if trigger.get("payload", {}).get("control") == "skip":
                context["current_input"]["text"] = "（受访者点击了跳过本轮 skip，对当前话题不感兴趣或不想多说。请主动换一个全新的具体生活/实验场景或话题向受访者提问）"
            if trigger.get("payload", {}).get("correction_of"):
                corr_target = trigger["payload"]["correction_of"]
                ev_list = state.get("events", [])
                target_idx = next((i for i, ev in enumerate(ev_list) if ev["event_id"] == corr_target), None)
                trigger_idx = next((i for i, ev in enumerate(ev_list) if ev["event_id"] == trigger["event_id"]), None)
                if target_idx is not None and trigger_idx is not None:
                    superseded_ids = {ev["event_id"] for ev in ev_list[target_idx+1:trigger_idx] if ev["event_type"] in ("assistant.question.approved", "decision.requested")}
                    context["recent_dialogue"] = [d for d in context.get("recent_dialogue", []) if d.get("event_id") not in superseded_ids and d.get("event_id") != corr_target]
        except Exception:
            # Deterministic safe context, no old claims, strategies or media.
            payload = trigger["payload"]
            fields = {k: payload[k] for k in ("card_id", "control", "choice", "component_id", "status", "input_contract_result", "source_event_ids", "supersedes_event_id") if k in payload}
            # Without 05's fresh authorization projection, never replay media
            # locators or coordinates from a prior component submission.
            data = payload.get("data")
            if isinstance(data, dict) and "asset_id" not in data:
                fields["data"] = data
            text = payload.get("text") or json.dumps(fields, ensure_ascii=False)
            study_ctx = {"topic": state["study"]["title"], "purpose": state["study"]["purpose"]}
            if (state["study"].get("interview_guide") or "").strip():
                study_ctx["interview_guide"] = state["study"]["interview_guide"].strip()
            context = {"current_input": {"event_id": trigger["event_id"], "kind": "correction" if trigger["payload"].get("correction_of") else "component_action" if trigger["event_type"] in ("card.selected", "component.action") else "text", "text": text},
                "study_context": study_ctx,
                "recent_dialogue": [], "recent_decisions": [], "effective_evidence": [],
                "context_warnings": ["上下文装配不可用；本轮只使用当前原话。"], "strategy": None,
                "domain_knowledge": [], "interaction_policy": {"default": "natural_conversation", "component_triggers": ["T1", "T2"]}}
        if active_component:
            context["active_component"] = component_input.model_view(active_component)
        lifecycle = session_control.view(state['events'], accepted=state['consent']['accepted'], ended=state['status'] == 'ended')
        context['session_control'] = {key: lifecycle[key] for key in ('lifecycle', 'wrap_up_event_id')}
        # The display tool quotes actual utterances. Make that finite set part
        # of its native schema so a card click cannot be mistaken for a quote.
        visible_ids = {context["current_input"]["event_id"],
                       *(item["event_id"] for item in context.get("recent_dialogue", [])),
                       *(source for claim in context.get("effective_evidence", []) for source in claim.get("source_event_ids", []))}
        corrected_ids = {event["payload"]["correction_of"] for event in state["events"]
                         if event["event_type"] == "participant.utterance.corrected"}
        quote_ids = [event["event_id"] for event in state["events"]
                     if event["event_type"] in ("participant.utterance.final", "participant.utterance.corrected")
                     and event["event_id"] in visible_ids and event["event_id"] not in corrected_ids][-8:]
        curated = [c for c in context.get("effective_evidence", [])
                   if c.get("claim_id", "").startswith("curator:") and c.get("level") == "L1"
                   and c.get("status") in ("proposed", "uncertain") and c.get("source_event_ids")]
        candidate_source_ids = {ref for claim in curated for ref in claim["source_event_ids"]}
        for tool in tools:
            if tool["function"]["name"] == "show_component":
                tool["function"] = tools_for(state, curated=curated,
                    review_available=review_available,
                    families_available=families_available)[1]["function"]
                tool["function"]["parameters"]["properties"]["source_event_ids"]["items"] = {"type": "string", "enum": list(dict.fromkeys([*quote_ids, *candidate_source_ids]))}
        if not quote_ids:
            tools = [tool for tool in tools if tool["function"]["name"] != "show_component"]
        turn_adapter = adapter
        if (not history and trigger["event_type"] == "card.selected"
                and trigger["payload"].get("control") == "request_aids" and quote_ids
                and any(t["function"]["name"] == "show_component"
                        and "C03" in t["function"]["parameters"]["properties"]["component_id"]["enum"]
                        for t in tools)):
            # This button already names the participant's requested action.
            # Keep semantic conversation on auto; only this explicit UI command
            # uses the provider's native function selection for its first step.
            from local_policy.policy import NativeChatAdapter
            if isinstance(adapter, NativeChatAdapter):
                turn_adapter = copy(adapter)
                turn_adapter.tool_choice = {"type": "function", "function": {"name": "show_component"}}
            display = next(tool["function"] for tool in tools if tool["function"]["name"] == "show_component")
            display["parameters"]["properties"]["component_id"] = {"const": "C03"}
            display["parameters"]["properties"]["trigger_type"] = {"const": "T1"}
        async with lock, api.Session() as db:
            state, valid = await current(db)
            if not valid:
                return api.participant_view(state)
        image_inputs = await asyncio.to_thread(
            _turn_image_inputs, api, state, trigger, external=external, turn_adapter=turn_adapter
        )
        try:
            turn = await _run_decide(sid, trigger, context, tools, turn_adapter,
                history=history, image_inputs=image_inputs)
        except Exception:
            return await fallback("model_or_schema_failure")
        result = turn.result
        calls = result.get("tool_calls", [])
        if len(calls) > 4:
            return await fallback("tool_limit")
        async with lock, api.Session() as db:
            state, valid = await current(db)
            if not valid:
                return api.participant_view(state)
            events, decision_id = state["events"], api.uid()
            start = len(events)
            requested = [{"tool_call_id": c["id"], "name": c["name"],
                **({"component_id": c["arguments"]["component_id"], "component_version": "0.1"}
                   if c["name"] == "show_component" and c["arguments"].get("component_id") else {})} for c in calls]
            api.append(events, sid, "decision.requested", {"decision_id": decision_id,
                "trigger_event_ids": [trigger["event_id"]], "local_decision_ref": decision_id,
                "requested_tool_calls": requested, "control": result.get("control", {}),
                "context_degraded": bool(context.get("context_warnings")),
                "model_version": getattr(adapter, "model", "mock-local-policy"),
                "policy_version": "local-policy-0.1"}, "assistant")
            # A proposed display has not yet been executed. Its model text may
            # describe content that the platform will not actually display.
            if result.get("user_facing_text", "").strip() and not any(c["name"] in ("show_component", "session_control") for c in calls):
                user_text = result["user_facing_text"].strip()
                action = api.NextAction(action_type="ask", reason="Local Policy", question=user_text, evidence_gap="受访者自主表达").model_dump()
                api.append(events, sid, "assistant.question.approved", {"stage": state["stage"], "action": action,
                    "decision_id": decision_id, "policy": "local_policy"}, "assistant", "text")
                # Auto-end fallback: if assistant explicitly says goodbye/thank you closing remarks
                closing_signals = ("今天就聊到这", "今天就到这里", "今天先聊到这", "访谈就到这里", "访谈到这里结束",
                                   "谢谢你把这些真实", "感谢你的参与", "谢谢你的参与", "谢谢你聊这么细", "那就先到这儿",
                                   "祝你生活愉快", "祝你用得舒坦", "祝你和舍友们用得都舒服")
                if any(sig in user_text for sig in closing_signals) and not any(e["event_type"] == "session.ended" for e in events):
                    api.append(events, sid, "session.ended", {"reason": "assistant_closing_statement",
                        "trigger_event_id": trigger["event_id"], "decision_id": decision_id}, "system", "text")
            control = result.get("control", {})
            if control.get("handoff_request"):
                api.append(events, sid, "session.handoff", {"active": True, "reason": "local_policy_request"})
            await persist(db, events, start)
            expected_head = len(events)
        if not calls:
            return await api.get_session(sid, authorization)
        history.append(turn.assistant_message)
        displayed = False
        curation_needed = False
        structured_proxy = None
        for call in calls:
            name, args = call["name"], call["arguments"]
            tool_result, status = {}, "succeeded"
            definition = next((t for t in tools if t["function"]["name"] == name), None)
            try:
                if not definition:
                    raise ValueError("Tool unavailable")
                Draft202012Validator(definition["function"]["parameters"]).validate(args)
                if name == 'session_control' and len(calls) != 1:
                    raise ValueError('Session control requires a separate tool step')
                if name == "fetch_evidence_detail":
                    tool_result = await reader.fetch_evidence_detail(sid, authorization,
                        available_tools=[name], external_model=external, **args)
                    if hasattr(tool_result, "model_dump"):
                        tool_result = tool_result.model_dump(mode="json")
                elif name not in ("show_component", "submit_component", "session_control"):
                    raise ValueError("Unknown tool")
            except Exception:
                if name == "show_component" and definition:
                    from .component_contracts import argument_feedback
                    tool_result = argument_feedback(args.get("component_id"), quote_ids,
                        schema=definition["function"]["parameters"])
                elif name == "session_control":
                    tool_result = {
                        "error": "invalid_control_arguments",
                        "expected_trigger_event_id": trigger["event_id"],
                        **({"expected_wrap_up_event_id": lifecycle["wrap_up_event_id"]} if lifecycle.get("wrap_up_event_id") else {}),
                        "instruction": "必须单独调用 session_control 并补全必填参数（trigger_event_id 必须等于 expected_trigger_event_id；end 需含 reason/acceptance_quote/text，participant_accepted_wrap_up 需附 wrap_up_event_id），勿仅发纯文本替代。",
                    }
                else:
                    tool_result = {"error": "tool_unavailable"}
                status = "denied"
            async with lock, api.Session() as db:
                state, valid = await current(db)
                if not valid:
                    return api.participant_view(state)
                events, start = state["events"], len(state["events"])
                if name == 'session_control' and status == 'succeeded':
                    tool_result, status = session_control.execute(api, events, state, trigger, args, decision_id)
                if name == "submit_component" and status == "succeeded":
                    try:
                        component = component_input.active_before(api, sid, state, trigger)
                        tool_result = await asyncio.to_thread(component_input.execute, api, sid, events, component, trigger, args)
                        if component["component_id"] not in ("C03", "C06"):
                            structured_proxy = next(e for e in events if e["event_id"] == tool_result["event_id"])
                    except (KeyError, ValueError):
                        tool_result, status = {"error": "component_unavailable"}, "denied"
                if name == "show_component" and status == "succeeded" and (displayed or structured_proxy):
                    tool_result, status = {"error": "component_already_dispatched"}, "denied"
                if name == "show_component" and status == "succeeded":
                    corrected = {e["payload"]["correction_of"] for e in events if e["event_type"] == "participant.utterance.corrected"}
                    sources = [e for e in events if e["event_id"] in args["source_event_ids"] and e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected") and e["event_id"] not in corrected]
                    source_ids = {e["event_id"] for e in sources}
                    matches = [c for c in curated if c["claim_id"] == args.get("claim_id")]
                    if args["component_id"] not in ("C03", "C06") and (set(args["source_event_ids"]) != source_ids or not source_ids):
                        tool_result, status = {"error": "component_source_unavailable"}, "denied"
                    if args["component_id"] == "C06" and not args.get("claim_id"):
                        matches = [c for c in curated if set(c["source_event_ids"]) == set(args["source_event_ids"])]
                    if status != "succeeded":
                        pass
                    elif args["component_id"] == "C06" and len(matches) != 1:
                        tool_result, status = {"error": "curator_candidate_unavailable"}, "denied"
                        curation_needed = True
                    elif args["component_id"] == "C03" and (set(args["source_event_ids"]) != source_ids or len("\n".join(e["payload"]["text"] for e in sources)) > 10000):
                        tool_result, status = {"error": "component_unavailable"}, "denied"
                    elif args["component_id"] == "C03" and api.offer_topics(events, sid, "T1_PLATEAU", "local_policy"):
                        card = events[-1]["payload"]
                        events[-2]["payload"].update(decision_id=decision_id, policy="local_policy")
                        card.update(component_id="C03", component_version="0.1", decision_id=decision_id,
                            source_event_ids=[item["event_id"] for item in card["choice_sources"]])
                        tool_result, status = {"card_id": card["card_id"], "component_id": "C03", "component_version": "0.1", "rendered": False}, "dispatched"
                    elif args["component_id"] == "C06":
                        candidate = matches[0]
                        instance_id = api.uid()
                        payload = {"component_instance_id": instance_id, "decision_id": decision_id,
                            "component_id": "C06", "component_version": "0.1", "trigger_type": "T2",
                            "source_event_ids": candidate["source_event_ids"], "candidate_claim_id": candidate["claim_id"],
                            "candidate_text": candidate["text"],
                            "input_contract": {"id": "semantic_review.v0.1", "required_fields": ["source_event_ids", "text", "review_status"], "requires_confirmation": True},
                            "skippable": True}
                        api.append(events, sid, "component.dispatched", payload, "assistant", "card")
                        tool_result, status = {"component_instance_id": instance_id, "component_id": "C06", "component_version": "0.1", "rendered": False}, "dispatched"
                    elif args["component_id"] != "C03":
                        from .component_contracts import validate_config, DATA
                        config = dict(args.get("config") or {})
                        if args["component_id"] == "C07a" and not config.get("asset_id"):
                            photo_id = _confirmed_family_photo_id(api, state, events)
                            if photo_id:
                                config["asset_id"] = photo_id
                        try:
                            validate_config(args["component_id"], config, state)
                            instance_id = api.uid()
                            payload = {"component_instance_id": instance_id, "decision_id": decision_id,
                                "component_id": args["component_id"], "component_version": "0.1", "trigger_type": args["trigger_type"],
                                "source_event_ids": args["source_event_ids"], "config": config,
                                "input_contract": {"id": args["component_id"] + ".v0.1", "required_fields": DATA[args["component_id"]]["required"], "requires_confirmation": True}, "skippable": True}
                            api.append(events, sid, "component.dispatched", payload, "assistant", "card")
                            tool_result, status = {"component_instance_id": instance_id, "component_id": args["component_id"], "component_version": "0.1", "rendered": False}, "dispatched"
                        except Exception:
                            tool_result, status = {"error": "invalid_component_config"}, "denied"
                    else:
                        tool_result, status = {"error": "component_unavailable"}, "denied"
                api.append(events, sid, "tool.receipt", {"decision_id": decision_id,
                    "tool_call_id": call["id"], "name": name, "status": status, "result": tool_result})
                if name == 'session_control' and status == 'succeeded':
                    session_control.finish(api, events, sid, tool_result)
                if name == "show_component" and status == "dispatched":
                    displayed = True
                    companion_text = (result.get("user_facing_text") or "").strip()
                    # C03's offer_topics already writes its grounded invitation.
                    if args["component_id"] == "C06":
                        action = api.NextAction(action_type="ask", reason="组件已下发",
                            question="这是我根据您的描述整理的理解，您可以修改、确认或跳过。",
                            evidence_gap="受访者自主表达").model_dump()
                        api.append(events, sid, "assistant.question.approved", {"stage": state["stage"], "action": action,
                            "decision_id": decision_id, "policy": "local_policy"}, "assistant", "text")
                    elif args["component_id"] != "C03":
                        fallback_text = companion_text or (args.get("config", {}).get("prompt") or "").strip()
                        if fallback_text:
                            action = api.NextAction(action_type="ask", reason="组件已下发",
                                question=fallback_text,
                                evidence_gap="受访者自主表达").model_dump()
                            api.append(events, sid, "assistant.question.approved", {"stage": state["stage"], "action": action,
                                "decision_id": decision_id, "policy": "local_policy"}, "assistant", "text")
                await persist(db, events, start)
                expected_head = len(events)
            if name == 'session_control' and status == 'succeeded' and args['action'] in ('offer_wrap_up', 'end'):
                return await api.get_session(sid, authorization)
            history.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps({"status": status, "result": tool_result}, ensure_ascii=False)})
        if structured_proxy:
            scheduler = getattr(api.app.state, "planner_scheduler", None)
            if scheduler is not None:
                try:
                    await scheduler.notify_committed(sid, authorization, task_type="evidence_curator")
                except Exception:
                    pass
            result = await respond(api, sid, authorization, structured_proxy, expected_head)
            if structured_proxy["payload"]["component_id"] == "C12":
                async def finish(db, events, state):
                    if state["status"] != "ended":
                        api.append(events, sid, "session.ended", {"reason": "participant_summary"}, "participant", "card")
                result = await api.mutate(sid, authorization, api.Request(idempotency_key="finish:" + structured_proxy["event_id"]), "component.finish", finish)
            return result
        if displayed:
            # The component is now the participant's next action. Do not ask
            # the model to describe or reissue it in another tool round.
            return await api.get_session(sid, authorization)
        if curation_needed:
            scheduler = getattr(api.app.state, "planner_scheduler", None)
            scheduled = False
            if scheduler is not None:
                try:
                    scheduled = bool(await scheduler.schedule_curator(sid, authorization, force=True, reason="semantic_review_requested"))
                except Exception:
                    pass  # Background unavailability must not block this answer.
            async with lock, api.Session() as db:
                state, valid = await current(db)
                if valid:
                    events, start = state["events"], len(state["events"])
                    action = api.NextAction(action_type="ask", reason="等待语义候选",
                        question=("我先整理您刚才说的内容，您可以继续说，稍后也可以再核对。" if scheduled else
                                  "暂时无法整理成可核对的表述，您可以继续说。"),
                        evidence_gap="语义候选尚未就绪").model_dump()
                    api.append(events, sid, "assistant.question.approved", {"stage": state["stage"], "action": action,
                        "policy": "local_policy"}, "assistant", "text")
                    await persist(db, events, start)
            return await api.get_session(sid, authorization)
    return await fallback("tool_round_limit")


async def respond_opening(api, sid, authorization, trigger):
    """Generate the initial interview greeting and opening invite via 05 -> 01."""
    adapter = await _resolve_turn_adapter(api, sid)
    external = getattr(adapter, "external", True)
    reader = getattr(api.app.state, "context_reader", None) or make_reader(api, getattr(api.app.state, "knowledge_provider", None))
    lock = api.locks.setdefault(sid, asyncio.Lock())

    async def current_opening(db):
        row = await api.auth(db, sid, authorization)
        api.current_study.set(row.study or api.STUDY)
        state = api.snapshot(sid, await api.get_events(db, sid), row.study or api.STUDY)
        allowed = (state["status"] == "active" and state["consent"]["accepted"]
            and not state["handoff"] and (not external or state["consent"].get("third_party_model"))
            and not any(event["event_type"] == "assistant.question.approved" for event in state["events"]))
        return state, allowed

    async with lock, api.Session() as db:
        state, valid = await current_opening(db)
        if not valid:
            return api.participant_view(state)
    try:
        envelope = await reader.buildLocalContext(sid, trigger["sequence_no"], authorization,
            available_tools=[], external_model=external)
        context = envelope.for_model()
    except Exception:
        study_ctx = {"topic": state["study"]["title"], "purpose": state["study"]["purpose"]}
        if (state["study"].get("interview_guide") or "").strip():
            study_ctx["interview_guide"] = state["study"]["interview_guide"].strip()
        context = {
            "current_input": {"event_id": trigger["event_id"], "kind": "session_opening", "text": ""},
            "study_context": study_ctx,
            "recent_dialogue": [], "recent_decisions": [], "effective_evidence": [],
            "context_warnings": ["上下文装配不可用；本轮仅基于研究主题开场。"],
            "strategy": None, "domain_knowledge": [],
            "interaction_policy": {"default": "natural_conversation", "component_triggers": ["T1", "T2"]},
        }
    context["session_control"] = {"lifecycle": "ACTIVE", "wrap_up_event_id": None}

    turn = None
    try:
        candidate = await _run_decide(sid, trigger, context, [], adapter)
        result = candidate.result
        if not result.get("tool_calls") and (result.get("user_facing_text") or "").strip():
            turn = result
    except Exception:
        turn = None

    async with lock, api.Session() as db:
        state, valid = await current_opening(db)
        if not valid:
            return api.participant_view(state)
        events = state["events"]
        start = len(events)
        if turn is None:
            api.append(events, sid, "system.error", {"component": "local_policy", "code": "opening_fallback", "fallback": "neutral_question"})
            api.append(events, sid, "assistant.question.approved", {"stage": api.STAGES[0], "action": api.neutral(api.STAGES[0])}, "assistant", "text")
            await _persist_events(db, api, sid, events, start)
            return api.participant_view(api.snapshot(sid, events, state["study"]))
        decision_id = api.uid()
        api.append(events, sid, "decision.requested", {"decision_id": decision_id,
            "trigger_event_ids": [trigger["event_id"]], "local_decision_ref": decision_id,
            "requested_tool_calls": [], "control": turn.get("control", {}),
            "context_degraded": bool(context.get("context_warnings")),
            "model_version": getattr(adapter, "model", "mock-local-policy"),
            "policy_version": "local-policy-0.1"}, "assistant")
        action = api.NextAction(action_type="ask", reason="Local Policy",
            question=turn["user_facing_text"].strip(), evidence_gap="受访者日常背景与典型情境").model_dump()
        api.append(events, sid, "assistant.question.approved", {"stage": state["stage"], "action": action,
            "decision_id": decision_id, "policy": "local_policy"}, "assistant", "text")
        await _persist_events(db, api, sid, events, start)
    return await api.get_session(sid, authorization)
