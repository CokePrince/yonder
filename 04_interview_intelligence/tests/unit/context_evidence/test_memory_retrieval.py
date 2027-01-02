"""Topic return and correction regressions using synthetic, source-linked evidence."""
from interview_intelligence import buildLocalContext
from interview_intelligence.context_evidence.evidence_query import fetch_evidence_detail


def memory_session(events, event_factory):
    texts = [
        "我在实验室工作。", "我每周使用三次。", "购买价格三千元，预算来自课题经费。",
        "售后维修等了两周。", "运输包装完好。", "清洗用湿布擦拭。",
        "收纳放在柜子里。", "电源线足够长。", "外观颜色是白色。", "按键容易操作。",
        "噪音在可接受范围。", "桌面防滑垫稳固。", "离心管适配良好。", "转速旋钮阻尼适中。",
        "定时功能较少使用。", "底座重量适中。", "电源开关在侧面。", "日常点动操作为主。",
        "连续模式偶尔使用。", "整体运行平稳。",
    ]
    for index, text in enumerate(texts):
        seq = len(events) + 1
        events.append(event_factory(seq, "participant.utterance.final", {"text": text}))
        events.append(event_factory(seq + 1, "claim.proposed", {"claim": {
            "claim_id": f"memory-{index}", "session_id": "synthetic-session", "text": text,
            "evidence_level": "L1_supported_claim", "claim_origin": "participant_report",
            "claim_status": "proposed", "evidence_event_ids": [f"synthetic-event-{seq}"],
        }}, actor="system"))


def test_topic_return_recalls_middle_claim_with_original_provenance(events, event_factory, make_snapshot):
    memory_session(events, event_factory)
    seq = len(events) + 1
    events.append(event_factory(seq, "participant.utterance.final", {"text": "说回购买价格和预算。"}))
    snapshot = make_snapshot(events)
    result = buildLocalContext(snapshot, seq, max_recent_events=2)
    memory = result.for_model()["effective_evidence"]
    assert len(memory) == 16 and result.metadata.omitted_evidence_claims == 4
    recalled = next(claim for claim in memory if claim["claim_id"] == "memory-2")
    assert recalled["source_event_ids"] == ["synthetic-event-6"]
    assert recalled["text"] == "购买价格三千元，预算来自课题经费。"
    assert not any(turn.event_id == "synthetic-event-6" for turn in result.model_context.recent_dialogue)
    assert fetch_evidence_detail(snapshot, claim_id="memory-3")["text"] == "售后维修等了两周。"


def test_short_answer_uses_immediately_preceding_question(events, event_factory, make_snapshot):
    memory_session(events, event_factory)
    seq = len(events) + 1
    events.extend([
        event_factory(seq, "assistant.question.approved", {"action": {"question": "购买价格和预算还有补充吗？"}}, actor="assistant"),
        event_factory(seq + 1, "participant.utterance.final", {"text": "没有了。"}),
    ])
    memory = buildLocalContext(make_snapshot(events), seq + 1).for_model()["effective_evidence"]
    assert "memory-2" in {claim["claim_id"] for claim in memory}


def test_relevant_but_corrected_evidence_cannot_return_even_at_historical_head(events, event_factory, make_snapshot):
    memory_session(events, event_factory)
    seq = len(events) + 1
    events.append(event_factory(seq, "participant.utterance.final", {"text": "说回购买价格和预算。"}))
    events.append(event_factory(seq + 1, "participant.utterance.corrected", {
        "text": "之前价格说错了，实际两千元。", "correction_of": "synthetic-event-6",
    }))
    for head in (seq, seq + 1):
        view = buildLocalContext(make_snapshot(events), head).for_model()
        assert "memory-2" not in {claim["claim_id"] for claim in view["effective_evidence"]}


def test_unrelated_query_preserves_background_and_recency(events, event_factory, make_snapshot):
    memory_session(events, event_factory)
    seq = len(events) + 1
    events.append(event_factory(seq, "participant.utterance.final", {"text": "没有了。"}))
    memory = buildLocalContext(make_snapshot(events), seq).for_model()["effective_evidence"]
    assert [claim["claim_id"] for claim in memory] == [f"memory-{i}" for i in (0, 1, 14, 15, 16, 17, 18, 19)] or len(memory) == 16
    assert {claim["claim_id"] for claim in memory} >= {f"memory-{i}" for i in (0, 1, 14, 15, 16, 17, 18, 19)}
