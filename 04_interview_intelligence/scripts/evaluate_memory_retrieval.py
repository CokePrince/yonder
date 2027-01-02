"""Export synthetic topic-return contexts, source evidence and fixed-window baseline."""
import argparse
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path

from interview_intelligence import buildLocalContext
from interview_intelligence.adapters.platform02 import committed_snapshot
from interview_intelligence.context_evidence.ledger import project_ledger
from local_policy import prepare_context
from domain_knowledge import RetrievalClient


def evaluate(output):
    rows = []
    def event(kind, payload, actor="participant"):
        seq = len(rows) + 1
        item = dict(schema_version="0.2", event_id=f"synthetic-event-{seq}", session_id="synthetic-session",
                    sequence_no=seq, event_type=kind, payload=payload, actor=actor, modality="text")
        rows.append(item)
        return item["event_id"]

    event("consent.recorded", dict(accepted=True, third_party_model=True))
    for i, text in enumerate(["我在实验室工作。", "每周使用三次。", "购买价格三千元，预算来自课题经费。",
                               "售后维修等了两周。", "运输包装完好。", "清洗用湿布擦拭。",
                               "收纳放在柜子里。", "电源线足够长。", "外观白色。", "按键容易操作。"]):
        source = event("participant.utterance.final", {"text": text})
        event("claim.proposed", {"claim": dict(claim_id=f"memory-{i}", session_id="synthetic-session",
            text=text, evidence_level="L1_supported_claim", claim_origin="participant_report",
            claim_status="proposed", evidence_event_ids=[source])}, "system")
    base = list(rows)
    cases = []
    for name, question, query, corrected in [
        ("topic-return", None, "说回购买价格和预算。", False),
        ("short-answer", "购买价格和预算还有补充吗？", "没有了。", False),
        ("no-match", None, "没有了。", False),
        ("corrected-source", None, "说回购买价格和预算。", True),
        ("bound-knowledge", None, "清洁维护", False),
    ]:
        rows[:] = base
        if question:
            event("assistant.question.approved", {"action": {"question": question}}, "assistant")
        event("participant.utterance.final", {"text": query})
        head = len(rows)
        if corrected:
            event("participant.utterance.corrected", {"text": "价格说错了，是两千元。", "correction_of": "synthetic-event-6"})
        snapshot = committed_snapshot("synthetic-session", rows, available_tools=("fetch_evidence_detail",))
        provider = RetrievalClient() if name == "bound-knowledge" else None
        result = buildLocalContext(snapshot, head, max_recent_events=2, retrieval_client=provider)
        view = prepare_context(result.for_model())
        valid = [claim for claim in project_ledger(snapshot.events)
                 if claim["status"] in ("proposed", "confirmed", "uncertain") and not claim["quarantined"]]
        before = valid if len(valid) <= 6 else [*valid[:2], *valid[-4:]]
        ids = [claim["claim_id"] for claim in view["effective_evidence"]]
        expected = "memory-2" in ids if name in ("topic-return", "short-answer") else "memory-2" not in ids
        if name == "bound-knowledge":
            expected = bool(view["domain_knowledge"])
        cases.append(dict(name=name, passed=expected, events=list(rows), authorized_ledger=valid,
                          baseline_memory=before, candidate_model_context=view,
                          metadata=result.metadata.model_dump(), provider_enabled=provider is not None))
    report = dict(created_at=datetime.now(timezone.utc).isoformat(),
                  scope="Synthetic snapshots through actual 05 buildLocalContext and 01 prepare_context; no LLM calls or real participants.",
                  passed=sum(case["passed"] for case in cases), total=len(cases), cases=cases)
    output.mkdir(parents=True, exist_ok=True)
    content = json.dumps(report, ensure_ascii=False, indent=2)
    (output / "memory.json").write_text(content + "\n", encoding="utf-8")
    (output / "index.html").write_text('<!doctype html><meta charset="utf-8"><title>历史证据检索</title>'
        '<h1>历史证据检索（合成案例）</h1><pre style="white-space:pre-wrap">' + escape(content) + '</pre>', encoding="utf-8")
    print(f"{report['passed']}/{report['total']} cases passed; JSON/HTML: {output}")
    return all(case["passed"] for case in cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if evaluate(args.output) else 1)
