"""Offline conversational moderation eval runner for 04 Global Planner.

Evaluates three check items:
1. over_probing (过度追问率)
2. path_flexibility (会话路径灵活性)
3. participant_autonomy (受访者自主性)
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT / "01_local_policy" / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "01_local_policy" / "src"))

from interview_intelligence.adapters.platform02 import committed_snapshot
from interview_intelligence.global_planner import GlobalPlanner, PLANNER_VERSION

CASES_PATH = Path(__file__).with_name("moderation_cases.synthetic.jsonl")
PROMPT_PATH = Path(__file__).resolve().parents[3] / "global_planner" / "prompts" / "system.txt"
CHECK_LABELS = {
    "over_probing": "过度追问率",
    "path_flexibility": "会话路径灵活性",
    "participant_autonomy": "受访者自主性",
}


def read_cases(path=CASES_PATH):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def build_snapshot(case):
    sid = f"eval-{case['id']}"
    rows = [{
        "schema_version": "0.3",
        "event_id": f"{case['id']}-e{e['seq']}",
        "session_id": sid,
        "sequence_no": e["seq"],
        "event_type": e["event_type"],
        "actor": e["actor"],
        "modality": e.get("modality", "text"),
        "payload": e["payload"],
    } for e in case["events"]]
    return committed_snapshot(
        sid,
        rows,
        available_tools=("fetch_evidence_detail",),
    ).model_copy(update={"study_context": case.get("study_context", {})})


def fake_planner_transport(body):
    snapshot = json.loads(body["messages"][1]["content"])["snapshot"]
    participant_events = [
        e["event_id"] for e in snapshot["timeline"]
        if e["event_type"] in ("participant.utterance.final", "participant.utterance.corrected")
    ]
    last_text = next((e["text"] for e in reversed(snapshot["timeline"]) if e["event_id"] in participant_events), "")
    move, phase, advice, gain, burden = "PIVOT", "EXPLORATION", "CONTINUE", "medium", "low"
    goal = "横向了解其他使用体验"
    if "震飞" in last_text or "震倒" in last_text:
        move, phase, gain, goal = "PROBE", "FOCUSED", "high", "了解险情发生时的具体情境与处理"
    elif "真没有别的" in last_text:
        move, phase, advice, gain, burden, goal = "WRAP_UP_INVITE", "WRAP_UP", "OFFER_WRAP_UP", "low", "medium", "邀请确认并准备收束"
    candidate = {
        "schema_version": "0.1",
        "session_id": snapshot["session_id"],
        "based_on_event_seq": snapshot["based_on_event_seq"],
        "depends_on_event_ids": participant_events[-1:] or [snapshot["timeline"][0]["event_id"]],
        "goals": [goal],
        "covered_topics": ["基础使用"],
        "open_gaps": [],
        "proposed_next_directions": [goal],
        "anti_leading_constraints": ["不预设原因或强加二选一"],
        "planner_version": PLANNER_VERSION,
        "phase_hint": phase,
        "recommended_move": move,
        "one_information_goal": goal,
        "close_advice": advice,
        "decision_rationale_event_ids": participant_events[-1:],
        "gain_band": gain,
        "burden_band": burden,
        "risk_band": "low",
    }
    return {"model": "fake-planner", "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(candidate, ensure_ascii=False)}}]}


def run_one(case, arm, prompt_text, *, fake=False, transport=None, model="fake-planner"):
    snapshot = build_snapshot(case)
    def prompt_transport(body):
        patched = {**body, "messages": [{"role": "system", "content": prompt_text}, *body["messages"][1:]]}
        return (fake_planner_transport if fake else transport)(patched)
    planner = GlobalPlanner(model, prompt_transport, external_model=not fake)
    record = {
        "id": case["id"],
        "check_item": case["check_item"],
        "arm": arm,
        "prompt_sha256": hashlib.sha256(prompt_text.encode("utf-8")).hexdigest(),
    }
    try:
        run = planner.plan_with_metadata(snapshot)
        record.update(status="ok", candidate=run.candidate.model_dump(), metadata=run.metadata)
    except Exception as exc:
        record.update(status="error", error=f"{type(exc).__name__}: {exc}")
    return record


def render_blind_review(cases, records_by_arm, *, seed=20261111):
    arms = list(records_by_arm)
    rng = random.Random(seed)
    mappings = []
    lines = ["# 04 Global Planner 探索节奏与深度人工盲评表\n"]
    for check_key, label in CHECK_LABELS.items():
        lines.append(f"## {label}（{check_key}）\n")
        for case in cases:
            if case["check_item"] != check_key:
                continue
            order = list(arms)
            rng.shuffle(order)
            slot_map = {}
            lines.append(f"### {case['id']}")
            timeline = " / ".join(
                f"{e['actor']}: {e['payload'].get('text') or (e['payload'].get('action') or {}).get('question') or e['event_type']}"
                for e in case["events"] if e["event_type"] != "consent.recorded"
            )
            lines.append(f"- 时间线：{timeline}")
            lines.append(f"- 评估标准：{case['rubric']}")
            for idx, arm in enumerate(order):
                letter = chr(ord("A") + idx)
                rec = records_by_arm[arm][case["id"]]
                slot_map[letter] = arm
                cand = rec.get("candidate") or {}
                compact = {k: cand.get(k) for k in (
                    "phase_hint", "recommended_move", "close_advice", "gain_band",
                    "burden_band", "one_information_goal", "open_gaps", "proposed_next_directions",
                )} if cand else {"error": rec.get("error")}
                lines.append(f"- 候选 {letter}：`{json.dumps(compact, ensure_ascii=False)}` | 判定：[ ] 通过  [ ] 不通过")
            lines.append("")
            mappings.append({"case_id": case["id"], "check_item": check_key, "slots": slot_map})
    return "\n".join(lines), mappings


def run_suite(*, fake=False, compare_prompt=None, output_dir=None, workers=3):
    cases = read_cases()
    arms = {"candidate": PROMPT_PATH.read_text(encoding="utf-8")}
    if compare_prompt is not None:
        arms["baseline"] = Path(compare_prompt).read_text(encoding="utf-8")
    if fake:
        model, make_transport = "fake-planner", (lambda: fake_planner_transport)
    else:
        from local_policy.transport import HttpsTransport, load_config
        config = load_config(ROOT / "shared" / "api-keys.env")
        model = config.model
        make_transport = lambda: HttpsTransport(
            config, temperature=0.3, max_tokens=4096, timeout=25, thinking="enabled", reasoning_effort="low")
    jobs = [(case, arm, text) for case in cases for arm, text in arms.items()]
    records = []
    if fake or workers == 1:
        for case, arm, text in jobs:
            records.append(run_one(case, arm, text, fake=fake, transport=make_transport(), model=model))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_one, case, arm, text, fake=False, transport=make_transport(), model=model)
                       for case, arm, text in jobs]
            for fut in as_completed(futures):
                records.append(fut.result())
    by_arm = {arm: {} for arm in arms}
    for rec in records:
        by_arm[rec["arm"]][rec["id"]] = rec
    blind_md, mappings = render_blind_review(cases, by_arm)
    summary = {
        "mode": "fake" if fake else "real_llm",
        "total_cases": len(cases),
        "check_items": {k: sum(c["check_item"] == k for c in cases) for k in CHECK_LABELS},
        "arms": {arm: {"total": len(by_arm[arm]),
                       "ok": sum(r["status"] == "ok" for r in by_arm[arm].values()),
                       "errors": sum(r["status"] != "ok" for r in by_arm[arm].values())}
                 for arm in arms},
    }
    if output_dir is not None:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "records.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
        (out / "blind_review.md").write_text(blind_md + "\n", encoding="utf-8")
        (out / "blind_mapping.json").write_text(
            json.dumps(mappings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary, records, blind_md, mappings


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fake", action="store_true")
    group.add_argument("--real", action="store_true")
    parser.add_argument("--compare-prompt", help="Optional baseline prompt file for blinded A/B review")
    parser.add_argument("--output-dir")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    args = parser.parse_args()
    summary, _, _, _ = run_suite(
        fake=args.fake,
        compare_prompt=args.compare_prompt,
        output_dir=args.output_dir,
        workers=args.workers,
    )
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
