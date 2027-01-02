"""Deterministic execution history. Requests never imply successful rendering.

02 persists legacy cards plus native decision.requested/tool.receipt events.
card.shown proves platform exposure, never a browser rendering acknowledgement.
A proxy action uses its committed participant input and actual tool receipt.
"""
from ...contracts.models import ContextError, DecisionRecord, Receipt


def _verified_proxy(action, events):
    p = action.payload
    source = next((e for e in events if e.event_id == p.get("source_event_id")), None)
    if (action.actor != "participant" or source is None or source.actor != "participant"
            or source.event_type not in ("participant.utterance.final", "participant.utterance.corrected")
            or source.modality not in ("text", "voice") or source.modality != p.get("input_modality")
            or source.sequence_no >= action.sequence_no):
        return False
    decisions = {e.payload.get("decision_id"): e for e in events
                 if e.event_type == "decision.requested" and source.event_id in e.payload.get("trigger_event_ids", [])
                 and source.sequence_no < e.sequence_no < action.sequence_no}
    for event in events:
        if event.event_type != "tool.receipt" or event.sequence_no <= action.sequence_no:
            continue
        receipt = event.payload
        result = receipt.get("result")
        decision = decisions.get(receipt.get("decision_id"))
        if (decision and receipt.get("name") == "submit_component" and receipt.get("status") == "succeeded"
                and isinstance(result, dict) and result.get("event_id") == action.event_id
                and result.get("component_instance_id") == p.get("component_instance_id")
                and any(call.get("name") == "submit_component" and call.get("tool_call_id") == receipt.get("tool_call_id")
                        for call in decision.payload.get("requested_tool_calls", []))):
            return True
    return False


def project_decisions(events, *, verification_events=None):
    verification_events = events if verification_events is None else verification_events
    records = {}
    card_decisions = {}
    known = {e.event_id for e in events}
    for event in events:
        p, t = event.payload, event.event_type
        if t == "decision.requested":
            did = p.get("decision_id")
            if not isinstance(did, str) or not did or did in records:
                raise ContextError("Invalid decision identity")
            triggers = p.get("trigger_event_ids", [])
            if not isinstance(triggers, list) or not all(isinstance(x, str) and x in known for x in triggers):
                raise ContextError("Invalid decision trigger references")
            # Tool parameters are untrusted and deliberately reduced to identities.
            calls = []
            for call in p.get("requested_tool_calls", []):
                if not isinstance(call, dict) or not isinstance(call.get("name"), str):
                    raise ContextError("Malformed requested tool call")
                calls.append({key: call[key] for key in ("tool_call_id", "name", "component_id", "component_version")
                              if isinstance(call.get(key), str)})
            records[did] = {
                "decision_id": did, "trigger_event_ids": list(dict.fromkeys(triggers)),
                "requested_tool_calls": calls,
                "execution_receipts": [Receipt(event_id=event.event_id, status="requested")],
                "user_followup_event_ids": [], "outcome": "requested",
            }
        elif t == "card.shown":
            # Legacy event is a platform-reported exposure; no invented Cxx mapping.
            did = p.get("card_id")
            if not isinstance(did, str) or not did or did in records:
                raise ContextError("Invalid card exposure identity")
            records[did] = {
                "decision_id": did, "trigger_event_ids": [],
                "requested_tool_calls": [],
                "execution_receipts": [Receipt(event_id=event.event_id, status="exposed")],
                "user_followup_event_ids": [], "outcome": "exposed",
            }
        elif t in ("tool.receipt", "component.action", "card.selected", "assistant.speech.interrupted"):
            did = p.get("decision_id") if t != "card.selected" else p.get("card_id")
            if t == "card.selected":
                did = card_decisions.get(did, did)
            if t == "assistant.speech.interrupted":
                did = p.get("decision_id", p.get("action_id"))
                if did not in records:
                    # An interrupted question is not evidence of a component.
                    continue
            if did not in records:
                if t == "card.selected" and p.get("control") in ("request_aids", "skip"):
                    continue  # Explicit control without a corresponding exposed card.
                raise ContextError("Orphan execution receipt or component action")
            record = records[did]
            if t == "tool.receipt":
                call_id = p.get("tool_call_id")
                if call_id is not None and not any(
                    c.get("tool_call_id") == call_id and c.get("name") == p.get("name")
                    for c in record["requested_tool_calls"]
                ):
                    raise ContextError("Tool receipt has no matching requested call")
                # C03 currently uses an existing legacy exposure, emitted before
                # its native dispatch receipt. Merge that identity deterministically.
                result = p.get("result", {})
                card_id = result.get("card_id") if isinstance(result, dict) else None
                if isinstance(card_id, str) and card_id in records and card_id != did:
                    legacy = records.pop(card_id)
                    record["execution_receipts"].extend(legacy["execution_receipts"])
                    record["user_followup_event_ids"].extend(legacy["user_followup_event_ids"])
                    card_decisions[card_id] = did
            if t == "card.selected":
                status = "skipped" if p.get("control") == "skip" else "submitted"
            elif t == "assistant.speech.interrupted":
                status = "interrupted"
            else:
                status = p.get("status")
            if status not in ("exposed", "dispatched", "succeeded", "rendered", "not_shown", "skipped", "edited", "submitted", "failed", "interrupted", "denied"):
                raise ContextError("Unknown execution status")
            prior = {r.status for r in record["execution_receipts"]}
            legacy_selection = t == "card.selected" and "exposed" in prior
            replacement = (t == "component.action" and status == "submitted"
                           and p.get("supersedes_event_id") in record["user_followup_event_ids"])
            proxy = t == "component.action" and status == "submitted" and _verified_proxy(event, verification_events)
            if status in ("edited", "submitted") and not legacy_selection and not replacement and not proxy and ("rendered" not in prior or record["outcome"] not in ("rendered", "edited")):
                raise ContextError("User completion has no rendered component receipt")
            record["execution_receipts"].append(Receipt(
                event_id=event.event_id, status=status,
                tool_call_id=p.get("tool_call_id"), name=p.get("name"),
            ))
            if t in ("card.selected", "component.action"):
                record["user_followup_event_ids"].append(event.event_id)
            record["outcome"] = "user_edited_then_submitted" if status == "submitted" and "edited" in prior else status
    return [DecisionRecord(**record) for record in records.values()]
