"""Synthetic fixtures only. No participant data, real providers or network calls."""
import json
from pathlib import Path

import pytest

from interview_intelligence.adapters.platform02 import committed_snapshot

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def event_factory():
    def make(seq, event_type, payload, *, actor="participant", modality="text", session_id="synthetic-session"):
        return {
            "schema_version": "0.2", "event_id": f"synthetic-event-{seq}",
            "session_id": session_id, "sequence_no": seq, "event_type": event_type,
            "payload": payload, "actor": actor, "modality": modality,
        }
    return make


@pytest.fixture
def events(event_factory):
    return [event_factory(1, "consent.recorded", {
        "accepted": True, "third_party_model": True, "image_upload": True,
    })]


@pytest.fixture
def make_snapshot():
    def make(rows, **kwargs):
        return committed_snapshot("synthetic-session", rows,
                                  available_tools=("fetch_evidence_detail",), **kwargs)
    return make


@pytest.fixture
def candidate():
    return {
        "schema_version": "0.1", "session_id": "synthetic-session",
        "based_on_event_seq": 2, "depends_on_event_ids": ["synthetic-event-2"],
        "goals": ["了解自主报告的使用情境"], "covered_topics": [], "open_gaps": [],
        "proposed_next_directions": ["顺着用户自述探索"],
        "anti_leading_constraints": ["不引入市场先验痛点"],
        "planner_version": "synthetic-planner-fixture-not-an-LLM",
    }


def synthetic_claim(event_id="synthetic-event-2", **overrides):
    return {
        "claim_id": "synthetic-claim", "session_id": "synthetic-session",
        "text": "机器移动了。", "evidence_level": "L1_supported_claim",
        "claim_origin": "participant_report", "claim_status": "proposed",
        "evidence_event_ids": [event_id], **overrides,
    }


@pytest.fixture
def claim_events(events, event_factory):
    events.append(event_factory(2, "participant.utterance.final", {"text": "机器移动了。"}))
    events.append(event_factory(3, "claim.proposed", {"claim": synthetic_claim()}, actor="system"))
    return events


@pytest.fixture
def local_policy_schema():
    path = ROOT.parent / "01_local_policy/src/local_policy/resources/local_policy_context.schema.json"
    if not path.exists():
        pytest.skip("01 package is absent; sibling schema compatibility cannot be verified")
    return json.loads(path.read_text(encoding="utf-8"))
