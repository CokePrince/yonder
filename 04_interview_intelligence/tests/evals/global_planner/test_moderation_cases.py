import importlib.util
from pathlib import Path

EVAL_PATH = Path(__file__).with_name("run_moderation_eval.py")
SPEC = importlib.util.spec_from_file_location("planner_moderation_eval", EVAL_PATH)
EVAL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EVAL)


def test_moderation_cases_cover_three_dimensions_and_valid_snapshots():
    cases = EVAL.read_cases()
    assert len(cases) == 9
    counts = {}
    for case in cases:
        assert case["origin_type"] == "synthetic"
        counts[case["check_item"]] = counts.get(case["check_item"], 0) + 1
        snapshot = EVAL.build_snapshot(case)
        assert snapshot.head == case["events"][-1]["sequence_no" if "sequence_no" in case["events"][-1] else "seq"]
    assert counts == {"over_probing": 3, "path_flexibility": 3, "participant_autonomy": 3}


def test_fake_moderation_eval_and_blind_review_strip_arm_labels():
    summary, records, blind_md, mappings = EVAL.run_suite(fake=True, compare_prompt=EVAL.PROMPT_PATH)
    assert summary["arms"]["candidate"]["ok"] == 9
    assert summary["arms"]["baseline"]["ok"] == 9
    assert len(records) == 18
    assert len(mappings) == 9
    for forbidden in ("candidate", "baseline", "prompt_sha256"):
        assert forbidden not in blind_md
    for label in ("过度追问率", "会话路径灵活性", "受访者自主性"):
        assert label in blind_md


def test_planner_prompt_delegates_turn_decisions_to_local_policy():
    prompt = EVAL.PROMPT_PATH.read_text(encoding="utf-8")
    assert "01 独立决定本轮" in prompt
    assert "research_focus" in prompt
    assert "允许为空" in prompt
