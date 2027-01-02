"""Versioned internal types and 01-compatible model-visible context.

Never log a Pydantic ValidationError directly: it can contain private input.
Boundary validation below replaces it with a content-free error.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class ContextError(ValueError):
    """Safe to report without private event content."""


class SafetyError(ContextError):
    pass


class EvidenceUnavailable(ContextError):
    pass


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


def checked(model, value):
    try:
        return model.model_validate(value)
    except ValidationError:
        raise ContextError(f"{model.__name__} schema validation failed") from None


class PlatformEvent(Strict):
    """02 legacy and native-loop field names; payload checked by consumers."""
    schema_version: Literal["0.1", "0.2", "0.3", "0.4", "0.5"]
    event_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    sequence_no: int = Field(ge=1)
    event_type: str = Field(min_length=1)
    actor: Literal["participant", "assistant", "researcher", "system"]
    modality: Literal["text", "voice", "card", "image", "mixed", "system"]
    payload: dict
    study_id: str = ""
    session_kind: str = "internal_test"
    occurred_at: str | None = None
    received_at: str | None = None
    source_ref: str | None = None
    correlation_id: str | None = None
    provider_run_id: str | None = None
    system_version: str | None = None
    prompt_version: str | None = None
    kb_version: str | None = None

    @model_validator(mode="after")
    def payload_shape(self):
        """Validate referenced/displayed fields before deterministic projections.

        Extra 02 payload fields stay intact for compatibility but are never
        automatically serialized to the model. Draft receipt types are local.
        """
        p, t = self.payload, self.event_type
        def string(value):
            return isinstance(value, str) and bool(value)
        def refs(value):
            return isinstance(value, list) and all(string(x) for x in value)
        valid = True
        if t in ("participant.utterance.final", "participant.utterance.corrected"):
            valid = string(p.get("text"))
        if "correction_of" in p:
            valid = valid and string(p["correction_of"])
        if t in ("participant.utterance.corrected", "evidence.corrected"):
            valid = valid and all(refs(p[k]) for k in (
                "target_event_ids", "target_claim_ids", "possible_event_ids") if k in p)
        if t == "claim.proposed":
            c = p.get("claim")
            valid = (isinstance(c, dict) and string(c.get("claim_id"))
                     and string(c.get("session_id")) and isinstance(c.get("text"), str)
                     and refs(c.get("evidence_event_ids")))
        if t == "claim.reviewed":
            valid = (string(p.get("claim_id")) and p.get("status") in ("confirmed", "rejected", "uncertain")
                     and (p.get("text") is None or isinstance(p["text"], str)))
        if t == "decision.requested":
            calls = p.get("requested_tool_calls", [])
            valid = (string(p.get("decision_id")) and refs(p.get("trigger_event_ids", []))
                     and isinstance(calls, list) and all(isinstance(c, dict) and string(c.get("name")) for c in calls))
        if t in ("tool.receipt", "component.action"):
            valid = string(p.get("decision_id")) and p.get("status") in (
                "exposed", "dispatched", "succeeded", "rendered", "not_shown", "skipped", "edited", "submitted", "failed", "interrupted", "denied")
            if self.schema_version in ("0.3", "0.4", "0.5") and t == "tool.receipt":
                valid = valid and string(p.get("tool_call_id")) and string(p.get("name"))
        if t in ("card.shown", "card.selected"):
            valid = (p.get("card_id") is None and t == "card.selected") or string(p.get("card_id"))
            valid = valid and ("choice" not in p or isinstance(p["choice"], str))
            valid = valid and ("choices" not in p or refs(p["choices"]))
        if t in ("image.uploaded", "image.reference"):
            valid = string(p.get("asset_id"))
        if not valid:
            raise ValueError("Event payload schema validation failed")
        return self


class Safety(Strict):
    accepted: bool = False
    active: bool = False
    third_party_model: bool = False
    image_upload: bool = False
    audio_storage: bool = False
    available_tools: tuple[str, ...] = ()


class Snapshot(Strict):
    """Created only from a fresh authorized, committed 02 read; never cached."""
    session_id: str
    events: tuple[PlatformEvent, ...]
    safety: Safety
    study_context: dict[str, str] = Field(default_factory=dict)
    evidence_context: list[dict] = Field(default_factory=list)

    @property
    def head(self):
        return self.events[-1].sequence_no if self.events else 0


def require_access(snapshot, *, external_model=True, tool=None):
    if not snapshot.safety.accepted or not snapshot.safety.active:
        raise SafetyError("Session is not authorized for model processing")
    if external_model and not snapshot.safety.third_party_model:
        raise SafetyError("Third-party model processing is not authorized")
    if tool and tool not in snapshot.safety.available_tools:
        raise SafetyError("Read-only tool is not currently available")


class CurrentInput(Strict):
    event_id: str
    kind: Literal["text", "final_transcript", "corrected_transcript", "correction", "component_action", "session_opening"]
    text: str
    supersedes_event_id: str | None = None


class DialogueTurn(Strict):
    event_id: str
    speaker: Literal["participant", "assistant", "interviewer"]
    text: str
    supersedes_event_id: str | None = None
    superseded: bool = False


class Receipt(Strict):
    event_id: str
    status: Literal["requested", "exposed", "dispatched", "succeeded", "rendered", "not_shown", "skipped", "edited", "submitted", "failed", "interrupted", "denied"]
    tool_call_id: str | None = None
    name: str | None = None


class DecisionRecord(Strict):
    decision_id: str
    trigger_event_ids: list[str] = Field(default_factory=list)
    requested_tool_calls: list[dict] = Field(default_factory=list)
    execution_receipts: list[Receipt]
    user_followup_event_ids: list[str] = Field(default_factory=list)
    outcome: str


class InteractionPolicy(Strict):
    default: Literal["natural_conversation"] = "natural_conversation"
    component_triggers: list[Literal["T1", "T2"]] = Field(default_factory=lambda: ["T1", "T2"])


class EvidenceUnitView(Strict):
    unit_id: str
    incident_id: str | None = None
    claim_ids: list[str]
    qualified_claim_ids: list[str] = Field(default_factory=list)
    candidate_claim_ids: list[str] = Field(default_factory=list)
    excluded_claim_ids: list[str] = Field(default_factory=list)
    source_event_ids: list[str]
    topic_ids: list[str]
    origin: Literal['direct_report', 'participant_confirmed_paraphrase']
    online_status: Literal['candidate', 'provisionally_qualified', 'excluded']
    unresolved_critical_ambiguity: bool
    unresolved_conflict: bool


class ProgressSnapshot(Strict):
    schema_version: Literal['0.1'] = '0.1'
    session_id: str
    through_event_seq: int
    evidence_revision: int
    units: list[EvidenceUnitView]
    candidate_veu_ids: list[str]
    provisional_veu_ids: list[str]
    discovered_topic_ids: list[str]
    current_topic_id: str | None = None
    recent_gain_band: Literal['high', 'medium', 'low', 'unknown']
    unprocessed_event_ids: list[str]
    priority_gaps: list[dict]
    goal_coverage: list[dict]
    basis: str
    offline_veu_validated: None = None


class LocalPolicyContext(Strict):
    current_input: CurrentInput
    study_context: dict[str, str] = Field(default_factory=dict)
    recent_dialogue: list[DialogueTurn] = Field(default_factory=list)
    recent_decisions: list[DecisionRecord] = Field(default_factory=list)
    effective_evidence: list[dict] = Field(default_factory=list)
    covered_summary: list[dict[str, str]] | None = None
    completed_components: list[str] | None = None
    context_warnings: list[str] = Field(default_factory=list)
    derived_context_status: Literal["validated", "quarantined"] | None = None
    strategy: dict | None = None
    progress: dict | None = None
    domain_knowledge: list[dict] = Field(default_factory=list)
    knowledge_profile: dict[str, str] | None = None
    interaction_policy: InteractionPolicy = Field(default_factory=InteractionPolicy)


class ContextMetadata(Strict):
    schema_version: Literal["0.1"] = "0.1"
    session_id: str
    through_event_seq: int
    committed_head_seq: int
    degraded: bool = False
    omitted_dialogue_events: int = 0
    omitted_evidence_claims: int = 0
    omitted_recording_events: int = 0


class ContextEnvelope(Strict):
    model_context: LocalPolicyContext
    metadata: ContextMetadata

    def for_model(self):
        """Only this portion goes to 01; omit absent optional fields for its schema."""
        return self.model_context.model_dump(exclude_none=True)


class StrategyNoteCandidate(Strict):
    schema_version: Literal["0.1"] = "0.1"
    session_id: str = Field(min_length=1)
    based_on_event_seq: int = Field(ge=1)
    depends_on_event_ids: list[str] = Field(min_length=1)
    goals: list[str]
    covered_topics: list[str]
    open_gaps: list[str]
    proposed_next_directions: list[str]
    anti_leading_constraints: list[str] = Field(min_length=1)
    planner_version: str = Field(min_length=1)
    research_focus: str | None = None
    rationale: str | None = None
    deprioritized_directions: list[str] = Field(default_factory=list)
    phase_hint: Literal["OPENING", "EXPLORATION", "FOCUSED", "WRAP_UP"] | None = None
    recommended_move: Literal["OPEN_INVITE", "PROBE", "VERIFY", "PIVOT", "WRAP_UP_INVITE"] | None = None
    one_information_goal: str | None = None
    topic_id: str | None = None
    close_advice: Literal["CONTINUE", "OFFER_WRAP_UP"] = "CONTINUE"
    decision_rationale_event_ids: list[str] = Field(default_factory=list)
    gain_band: Literal["high", "medium", "low", "unknown"] = "unknown"
    burden_band: Literal["high", "medium", "low", "unknown"] = "unknown"
    risk_band: Literal["high", "medium", "low", "unknown"] = "unknown"

    @model_validator(mode="after")
    def references(self):
        if (len(set(self.depends_on_event_ids)) != len(self.depends_on_event_ids)
                or not all(self.depends_on_event_ids)):
            raise ValueError("Invalid strategy references")
        return self


class CandidateClaim(Strict):
    claim_id: str = Field(min_length=1)
    model_claim_id: str | None = None
    text: str = Field(min_length=1)
    level: Literal["L1", "L2", "L1_supported_claim", "L2_hypothesis"] = "L1"
    source_event_ids: list[str] = Field(min_length=1)
    status: Literal["proposed", "confirmed", "uncertain"] = "proposed"
    rationale: str | None = None
    unit_key: str | None = None
    incident_id: str | None = None
    topic_ids: list[str] = Field(default_factory=list)
    unresolved_critical_ambiguity: bool = True
    unresolved_conflict: bool = False
    source_quote: str | None = Field(
        default=None,
        description="来源事件中对应的简短原话片段或组件确认值锚点（如“3-4”“标准台式振荡器”），便于快速核对与去幻觉。",
    )
    ambiguity_reason: str | None = Field(
        default=None,
        description="仅当 unresolved_critical_ambiguity=true 时，用一句简短中文说明模糊点（供人工或后续追问）；清晰无歧义时设为 null。",
    )
    context_note: str | None = Field(
        default=None,
        description="可选：结合前序问句或组件确认消除指代时的简短说明。",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_fields(cls, data):
        if isinstance(data, dict):
            data = dict(data)
            if "source_event_ids" not in data and "evidence_event_ids" in data:
                data["source_event_ids"] = data.pop("evidence_event_ids")
            elif "evidence_event_ids" in data:
                data.pop("evidence_event_ids", None)
            if data.get("level") == "L1_supported_claim":
                data["level"] = "L1"
            elif data.get("level") == "L2_hypothesis":
                data["level"] = "L2"
        return data

    @model_validator(mode="after")
    def validate_references(self):
        if len(set(self.source_event_ids)) != len(self.source_event_ids) or not all(self.source_event_ids):
            raise ValueError("Invalid claim source references")
        return self


class TopicSummary(Strict):
    topic: str = Field(
        min_length=1,
        description="直接展示给受访者看的中文简短话题标签（2–8个汉字，如“机型与痛点”“操作手感”“清洁维护”），严禁使用英文或下划线内部 key。",
    )
    summary: str = Field(min_length=1)
    source_event_ids: list[str] = Field(default_factory=list)


class ConflictRef(Strict):
    description: str = Field(min_length=1)
    source_event_ids: list[str] = Field(min_length=1)
    claim_ids: list[str] = Field(default_factory=list)


class CuratorCandidate(Strict):
    schema_version: Literal["0.1"] = "0.1"
    session_id: str = Field(min_length=1)
    based_on_event_seq: int = Field(ge=1)
    candidate_claims: list[CandidateClaim] = Field(default_factory=list)
    topic_summaries: list[TopicSummary] = Field(default_factory=list)
    conflicts: list[ConflictRef] = Field(default_factory=list)
    curator_version: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_claims(self):
        cids = [c.claim_id for c in self.candidate_claims]
        if len(set(cids)) != len(cids):
            raise ValueError("Duplicate claim IDs in curator candidate")
        return self
