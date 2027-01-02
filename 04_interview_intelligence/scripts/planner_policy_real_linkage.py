"""Real LLM multi-turn linkage test between 04 Global Planner and 01 Local Policy.

Exercises:
1. 02 event recording and 05 context assembly across multiple turns.
2. 01 Local Policy natural conversation using real LLM API (DeepSeek).
3. 04 planning_trigger detection upon 4 completed participant turns.
4. 04 Global Planner real LLM API call with full L0 timeline and 03 knowledge.
5. 05 strategy validation (validate_strategy_candidate) and publication.
6. Strategy-guided 01 turn: 05 packages valid strategy into LocalPolicyContext,
   01 incorporates guidance while maintaining natural conversation.
7. Participant correction/retraction: 05 invalidates dependent strategy and
   warns 01, while 01 gracefully adapts without rigid persistence.
"""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "01_local_policy" / "src"))

from local_policy import NativeChatAdapter, REFERENCE_TOOLS, decide
from local_policy.transport import HttpsTransport, load_config
from domain_knowledge import RetrievalClient
from interview_intelligence.adapters.platform02 import committed_snapshot
from interview_intelligence.context_evidence.context_builder import buildLocalContext
from interview_intelligence.context_evidence.curator.curator import EvidenceCurator, StaleCurator, validate_curator_candidate
from interview_intelligence.context_evidence.strategy import StaleStrategy, validate_strategy_candidate
from interview_intelligence.global_planner import GlobalPlanner, PLANNER_VERSION
from interview_intelligence.scheduler import planning_trigger


def make_event(seq, event_type, payload, *, actor="participant", modality="text", session_id="real-linkage-session"):
    return {
        "schema_version": "0.2",
        "event_id": f"event-{seq}",
        "session_id": session_id,
        "sequence_no": seq,
        "event_type": event_type,
        "payload": payload,
        "actor": actor,
        "modality": modality,
    }


def run_linkage_test(verbose=False):
    config_path = ROOT / "shared" / "api-keys.env"
    if not config_path.exists():
        raise FileNotFoundError(f"Missing API keys configuration: {config_path}")
    config = load_config(config_path)

    print(f"[LINKAGE] Target Model: {config.model} @ {config.base_url}")
    session_id = f"real-linkage-{int(time.time())}"

    # Setup transports
    policy_transport = HttpsTransport(
        config, temperature=0.3, max_tokens=1024, timeout=30, thinking="enabled", reasoning_effort="low")
    policy_adapter = NativeChatAdapter(config.model, policy_transport)
    policy_adapter.external = True

    planner_transport = HttpsTransport(
        config, temperature=0.3, max_tokens=4096, timeout=40, thinking="enabled", reasoning_effort="low")
    retrieval_client = RetrievalClient()
    planner = GlobalPlanner(config.model, planner_transport, retrieval_client=retrieval_client, external_model=True)

    available_tools = REFERENCE_TOOLS

    rows = []
    # Event 1: Consent
    rows.append(make_event(1, "consent.recorded", {
        "accepted": True, "third_party_model": True, "image_upload": False,
    }, session_id=session_id))

    participant_dialogue = [
        "你好，我在生物实验室经常使用涡旋振荡器混匀微量离心管，平时遇到一些操作问题，想聊聊使用体验。",
        "主要是做质粒提取，每次离心前会点动振荡5到10秒。但调速旋钮没有明确的档位阻尼，戴乳胶手套操作容易滑，有时一拧就转速过高导致液体挂壁。",
        "另外高速振荡的时候机器在实验台上有明显位移，我必须用左手一直用力按住底座，右手扶着试管，两只手都被占满了。",
        "而且如果连续做几十个样，手腕和掌心按得很酸，时间久了特别疲惫。",
    ]

    print("\n--- PHASE 1: Multi-turn Natural Dialogue (Turns 1-4) ---")
    seq = 1
    for turn_idx, text in enumerate(participant_dialogue, start=1):
        seq += 1
        rows.append(make_event(seq, "participant.utterance.final", {"text": text}, session_id=session_id))
        user_seq = seq

        snapshot = committed_snapshot(session_id, rows, available_tools=("fetch_evidence_detail",))
        envelope = buildLocalContext(snapshot, user_seq, retrieval_client=retrieval_client, external_model=True)
        assert envelope.model_context.strategy is None, "Strategy should be None before planner runs"

        turn_start = time.monotonic()
        policy_turn = decide(envelope.for_model(), available_tools, policy_adapter)
        elapsed = round((time.monotonic() - turn_start) * 1000)

        reply_text = policy_turn.result.get("user_facing_text", "")
        print(f"[Turn {turn_idx}] User: {text}")
        print(f"[Turn {turn_idx}] Policy Reply ({elapsed}ms): {reply_text}\n")

        assert reply_text, f"Turn {turn_idx} reply must not be empty"

        seq += 1
        rows.append(make_event(seq, "assistant.question.approved", {
            "action": {"question": reply_text},
            "turn_index": turn_idx,
        }, actor="assistant", session_id=session_id))

    print("--- PHASE 2: Triggering 04 Global Planner ---")
    snapshot = committed_snapshot(session_id, rows, available_tools=("fetch_evidence_detail",))
    trigger = planning_trigger(snapshot.events)
    assert trigger is not None, "Planning trigger must fire after 4 completed participant turns"
    trigger_seq, trigger_reason = trigger
    print(f"[Planner Trigger] seq={trigger_seq}, reason={trigger_reason}")
    assert trigger_reason == "four_completed_turns"

    print("[Planner] Invoking GlobalPlanner with real LLM API...")
    planner_start = time.monotonic()
    planner_run = planner.plan_with_metadata(snapshot)
    planner_elapsed = round((time.monotonic() - planner_start) * 1000)
    candidate = planner_run.candidate

    print(f"[Planner] Generated StrategyNoteCandidate in {planner_elapsed}ms:")
    print(f"  - Goals: {candidate.goals}")
    print(f"  - Covered Topics: {candidate.covered_topics}")
    print(f"  - Open Gaps: {candidate.open_gaps}")
    print(f"  - Proposed Directions: {candidate.proposed_next_directions}")
    print(f"  - Anti-leading Constraints: {candidate.anti_leading_constraints}")
    print(f"  - Depends on event IDs: {candidate.depends_on_event_ids}")
    print(f"  - Metadata: {planner_run.metadata}")

    # Validate candidate
    validated_candidate = validate_strategy_candidate(candidate, snapshot, external_model=True)
    assert validated_candidate == candidate, "Validated candidate must match generated candidate"
    print("[Planner] Candidate successfully validated against current snapshot!")

    published_strategy = candidate.model_dump()

    print("\n--- PHASE 3: Turn 5 (Strategy-Guided Dialogue) ---")
    seq += 1
    turn5_input = "差不多就是这些痛点了，平时每天做实验都得重复好几遍。"
    rows.append(make_event(seq, "participant.utterance.final", {"text": turn5_input}, session_id=session_id))
    user_seq5 = seq

    snapshot = committed_snapshot(session_id, rows, available_tools=("fetch_evidence_detail",))
    envelope5 = buildLocalContext(snapshot, user_seq5, strategy_candidate=published_strategy,
                                  retrieval_client=retrieval_client, external_model=True)

    assert envelope5.model_context.strategy is not None, "Turn 5 context must include valid strategy"
    assert envelope5.model_context.strategy["status"] == "valid"
    print("[Turn 5] Valid strategy injected into LocalPolicyContext successfully:")
    print(f"  - Research navigation: {envelope5.model_context.strategy['suggested_directions']}")

    turn_start5 = time.monotonic()
    policy_turn5 = decide(envelope5.for_model(), available_tools, policy_adapter)
    elapsed5 = round((time.monotonic() - turn_start5) * 1000)

    reply_text5 = policy_turn5.result.get("user_facing_text", "")
    print(f"[Turn 5] User: {turn5_input}")
    print(f"[Turn 5] Strategy-Guided Policy Reply ({elapsed5}ms): {reply_text5}\n")

    seq += 1
    rows.append(make_event(seq, "assistant.question.approved", {
        "action": {"question": reply_text5},
        "turn_index": 5,
    }, actor="assistant", session_id=session_id))

    print("--- PHASE 4: Evidence Curator Extraction (Pre-Correction Snapshot) ---")
    curator_transport = HttpsTransport(config, temperature=0.2, max_tokens=1500, timeout=40)
    curator = EvidenceCurator(config.model, curator_transport, retrieval_client=retrieval_client, external_model=True)
    snapshot_clean = committed_snapshot(session_id, rows, available_tools=("fetch_evidence_detail",))

    print("[Curator] Invoking EvidenceCurator on 5-turn snapshot with real LLM API...")
    curator_start = time.monotonic()
    curator_run = curator.curate_with_metadata(snapshot_clean)
    curator_elapsed = round((time.monotonic() - curator_start) * 1000)
    curator_candidate = curator_run.candidate

    print(f"[Curator] Extracted candidate curation in {curator_elapsed}ms:")
    print(f"  - Candidate Claims Count: {len(curator_candidate.candidate_claims)}")
    for claim in curator_candidate.candidate_claims:
        print(f"    * [{claim.level}] {claim.text} (sources: {claim.source_event_ids})")
    print(f"  - Topic Summaries Count: {len(curator_candidate.topic_summaries)}")
    for topic in curator_candidate.topic_summaries:
        print(f"    * {topic.topic}: {topic.summary}")
    print(f"  - Conflicts Count: {len(curator_candidate.conflicts)}")
    for conflict in curator_candidate.conflicts:
        print(f"    * {conflict.description} (sources: {conflict.source_event_ids})")
    print(f"  - Metadata: {curator_run.metadata}")

    # Validate curator candidate on clean snapshot
    validated_curator = validate_curator_candidate(curator_candidate, snapshot_clean, external_model=True)
    assert validated_curator == curator_candidate
    print("[Curator] Candidate successfully validated against clean snapshot!")

    print("\n--- PHASE 5: Turn 6 (Participant Correction / Retraction & Dual Invalidation) ---")
    # Identify an event that the planner candidate explicitly depended on
    target_event_id = candidate.depends_on_event_ids[0]
    seq += 1
    correction_text = "不过我得澄清纠正一下刚才说的情况，关于前面提到的那个细节，其实是另一台旧设备的问题，我这台情况不太一样。我想重点聊聊手酸和夹持问题。"
    rows.append(make_event(seq, "participant.utterance.corrected", {
        "text": correction_text,
        "correction_of": target_event_id,
        "target_event_ids": [target_event_id],
    }, session_id=session_id))
    user_seq6 = seq

    snapshot6 = committed_snapshot(session_id, rows, available_tools=("fetch_evidence_detail",))
    print(f"[Correction] Target event: {target_event_id} (Planner dependencies: {candidate.depends_on_event_ids})")

    # 1. Verify Planner Strategy Invalidation in 05 Context Builder
    envelope6 = buildLocalContext(snapshot6, user_seq6, strategy_candidate=published_strategy,
                                  retrieval_client=retrieval_client, external_model=True)
    assert envelope6.model_context.strategy is None, "Dependent strategy must be invalidated upon correction"
    print("[Correction] Strategy was correctly invalidated in 05 LocalPolicyContext!")
    print(f"[Correction] Context warnings: {envelope6.model_context.context_warnings}")
    print(f"[Correction] Derived context status: {envelope6.model_context.derived_context_status}")

    # 2. Verify Curator Claim Invalidation Gate
    # Check if any previously extracted claim cited the revised target_event_id
    claims_citing_target = [c for c in curator_candidate.candidate_claims if target_event_id in c.source_event_ids]
    if claims_citing_target:
        print(f"[Correction] Found {len(claims_citing_target)} curator claims dependent on revised {target_event_id}.")
        try:
            validate_curator_candidate(curator_candidate, snapshot6, external_model=True)
            assert False, "validate_curator_candidate must reject candidate citing revised event"
        except StaleCurator:
            print("[Correction] StaleCurator successfully caught revised claim dependency!")

    # 3. Policy Natural Adaptation under Correction
    turn_start6 = time.monotonic()
    policy_turn6 = decide(envelope6.for_model(), available_tools, policy_adapter)
    elapsed6 = round((time.monotonic() - turn_start6) * 1000)

    reply_text6 = policy_turn6.result.get("user_facing_text", "")
    print(f"[Turn 6] User (Correction): {correction_text}")
    print(f"[Turn 6] Policy Adaptive Reply ({elapsed6}ms): {reply_text6}\n")

    seq += 1
    rows.append(make_event(seq, "assistant.question.approved", {
        "action": {"question": reply_text6},
        "turn_index": 6,
    }, actor="assistant", session_id=session_id))

    print("\n--- SUMMARY & TOKEN USAGE ---")
    total_policy_calls = len(policy_transport.metadata)
    total_policy_tokens = sum(m.get("usage", {}).get("total_tokens", 0) for m in policy_transport.metadata)
    planner_tokens = planner_run.metadata.get("usage", {}).get("total_tokens", 0)
    curator_tokens = curator_run.metadata.get("usage", {}).get("total_tokens", 0)

    summary = {
        "success": True,
        "session_id": session_id,
        "model": config.model,
        "policy_calls": total_policy_calls,
        "total_policy_tokens": total_policy_tokens,
        "planner_tokens": planner_tokens,
        "curator_tokens": curator_tokens,
        "total_tokens": total_policy_tokens + planner_tokens + curator_tokens,
        "candidate_dependency_count": len(candidate.depends_on_event_ids),
        "candidate_open_gaps": candidate.open_gaps,
        "candidate_proposed_directions": candidate.proposed_next_directions,
        "curator_claims_count": len(curator_candidate.candidate_claims),
        "curator_topics_count": len(curator_candidate.topic_summaries),
        "curator_conflicts_count": len(curator_candidate.conflicts),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


def main():
    parser = argparse.ArgumentParser(description="Multi-turn real LLM linkage test between 04 and 01")
    parser.add_argument("--real", action="store_true", help="Explicitly allow making paid external requests")
    parser.add_argument("--verbose", action="store_true", help="Print verbose logs")
    args = parser.parse_args()

    if not args.real:
        parser.error("Pass --real to execute real external LLM requests.")

    run_linkage_test(verbose=args.verbose)


if __name__ == "__main__":
    main()
