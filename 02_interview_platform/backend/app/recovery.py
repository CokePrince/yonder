"""Resume a committed local-policy turn without replaying tool side effects."""
import asyncio
import json

from fastapi import Header
from pydantic import BaseModel
from sqlalchemy import select


turn_locks = {}


class RecoveryRequest(BaseModel):
    resume_greeting: bool = False


def is_input(event):
    typ, payload = event['event_type'], event['payload']
    return (typ in ('participant.utterance.final', 'participant.utterance.corrected', 'card.selected')
            or typ == 'component.action' and payload.get('status') in ('submitted', 'skipped'))


async def trace_history(db, sid, trigger, decisions, events):
    """Match native calls to committed decisions and rebuild every tool message from L0."""
    from .api_trace import ApiTrace
    from local_policy.policy import _tool_history
    traces = (await db.scalars(select(ApiTrace).where(
        ApiTrace.session_id == sid, ApiTrace.kind == 'local_policy',
        ApiTrace.trigger_event_id == trigger['event_id'], ApiTrace.status == 'succeeded'))).all()
    decision = decisions[-1]['payload']
    expected = [(c['tool_call_id'], c['name']) for c in decision.get('requested_tool_calls', [])]
    matches = []
    for trace in traces:
        try:
            message = trace.response['choices'][0]['message']
            calls = [(c['id'], c['function']['name']) for c in message.get('tool_calls', [])]
            if calls == expected and calls:
                matches.append((trace, message))
        except (KeyError, TypeError, IndexError):
            continue
    if len(matches) != 1:
        return None


    trace, message = matches[0]
    try:
        prior = trace.request['messages'][2:]
        raw = [*prior, message]
        receipts = {(e['payload']['decision_id'], e['payload']['tool_call_id']): e['payload']
                    for e in events if e['event_type'] == 'tool.receipt'}
        history, pending = [], {}
        for item in raw:
            if item['role'] == 'assistant':
                calls = [(c['id'], c['function']['name']) for c in item['tool_calls']]
                matched = [d['payload'] for d in decisions if calls == [
                    (c['tool_call_id'], c['name']) for c in d['payload'].get('requested_tool_calls', [])]]
                if len(matched) != 1:
                    return None
                pending = {cid: matched[0]['decision_id'] for cid, _ in calls}
                history.append({'role': 'assistant', 'content': item.get('content'), 'tool_calls': item['tool_calls']})
                if item is message:
                    for cid, _ in calls:
                        receipt = receipts[(pending[cid], cid)]
                        history.append({'role': 'tool', 'tool_call_id': cid,
                            'content': json.dumps({'status': receipt['status'], 'result': receipt['result']}, ensure_ascii=False)})
            elif item['role'] == 'tool':
                cid = item['tool_call_id']
                receipt = receipts[(pending[cid], cid)]
                history.append({'role': 'tool', 'tool_call_id': cid,
                    'content': json.dumps({'status': receipt['status'], 'result': receipt['result']}, ensure_ascii=False)})
            else:
                return None
        return _tool_history(history)
    except (KeyError, TypeError, ValueError, IndexError):
        return None



def media_access_changed(events, decisions):
    """An old native transcript cannot be replayed after media access narrows."""
    if not decisions:
        return False
    first = min(e['sequence_no'] for e in decisions)
    for event in events[first:]:
        payload = event['payload']
        if event['event_type'] in ('media.deleted',) or (
                event['event_type'] == 'image.reference' and payload.get('deleted') is True):
            return True
        if event['event_type'] == 'consent.recorded' and (
                not payload.get('accepted') or not payload.get('audio_storage') or not payload.get('image_upload')):
            return True
    return False


def append_resume_greeting(api, sid, events, state, trigger, requested):
    if not requested or any(e['event_type'] == 'assistant.question.approved'
        and e['payload'].get('resume_input_event_id') == trigger['event_id'] for e in events):
        return
    utterance = next((e for e in reversed(events) if e['event_type'] in
                      ('participant.utterance.final', 'participant.utterance.corrected')), None)
    if not utterance:
        return
    text = utterance['payload'].get('text', '').strip()
    if not text:
        return
    excerpt = text if len(text) <= 160 else text[:160] + '…'
    action = api.NextAction(action_type='ask', reason='resume_after_interruption',
        question=f'访谈意外中断，之前我们谈到「{excerpt}」，可以接着讲讲。',
        evidence_gap='受访者可自主继续').model_dump()
    api.append(events, sid, 'assistant.question.approved', {'stage': state['stage'], 'action': action,
        'resume_input_event_id': trigger['event_id'], 'source_event_ids': [utterance['event_id']]}, 'assistant', 'text')


def register_recovery_route(app, api):
    @app.post('/api/sessions/{sid}/recover')
    async def recover(sid: str, request: RecoveryRequest | None = None, authorization: str | None = Header(None)):
        turn_lock = turn_locks.setdefault(sid, asyncio.Lock())
        if turn_lock.locked():
            async with api.Session() as db:
                row = await api.auth(db, sid, authorization)
                events = await api.get_events(db, sid)
                state = await api.evidence_snapshot(db, sid, events, row.study or api.STUDY)
                return {**api.participant_view(state), 'recovery_processing': True}
        async with turn_lock:
            async with api.locks.setdefault(sid, asyncio.Lock()), api.Session() as db:
                row = await api.auth(db, sid, authorization)
                api.current_study.set(row.study or api.STUDY)
                events = await api.get_events(db, sid)
                state = await api.evidence_snapshot(db, sid, events, row.study or api.STUDY)
                adapter = getattr(app.state, 'local_policy_adapter', None)
                trigger = next((event for event in reversed(events) if is_input(event)), None)
                can_use_model = (adapter is not None and state['status'] == 'active' and not state['handoff']
                    and state['consent']['accepted']
                    and (not getattr(adapter, 'external', True) or state['consent'].get('third_party_model')))
                if (trigger and trigger['event_type'] == 'component.action'
                    and trigger['payload'].get('component_id') == 'C12'
                    and state['status'] != 'ended' and not can_use_model):
                    event = api.append(events, sid, 'session.ended', {'reason': 'participant_summary'}, 'participant', 'card')
                    db.add(api.Event(id=event['event_id'], session_id=sid, sequence_no=event['sequence_no'], body=event))
                    await api.sync_participant_on_session_ended(db, sid, events, row.study)
                    await db.commit()
                    return api.participant_view(await api.evidence_snapshot(db, sid, events, row.study or api.STUDY))
                if (getattr(app.state, 'interview_policy', 'legacy') != 'local_policy'
                    or adapter is None or state['status'] != 'active' or state['handoff']
                    or not state['consent']['accepted']
                    or getattr(adapter, 'external', True) and not state['consent'].get('third_party_model')):
                    return api.participant_view(state)
                trigger = next((event for event in reversed(events) if is_input(event)), None)
                if trigger is None:
                    return api.participant_view(state)
                tail = events[trigger['sequence_no']:]
                decisions = [e for e in tail if e['event_type'] == 'decision.requested'
                             and trigger['event_id'] in e['payload'].get('trigger_event_ids', [])]
                if not decisions:
                    # A delivered legacy/neutral response also completes the turn.
                    if any(e['event_type'] == 'assistant.question.approved' for e in tail):
                        start = len(events)
                        append_resume_greeting(api, sid, events, state, trigger, bool(request and request.resume_greeting))
                        for event in events[start:]:
                            db.add(api.Event(id=event['event_id'], session_id=sid,
                                             sequence_no=event['sequence_no'], body=event))
                        if trigger['event_type'] == 'component.action' and trigger['payload'].get('component_id') == 'C12':
                            api.append(events, sid, 'session.ended', {'reason': 'participant_summary'}, 'participant', 'card')
                            event = events[-1]
                            db.add(api.Event(id=event['event_id'], session_id=sid, sequence_no=event['sequence_no'], body=event))
                            await api.sync_participant_on_session_ended(db, sid, events, row.study)
                        if len(events) != start:
                            await db.commit()
                        return api.participant_view(await api.evidence_snapshot(db, sid, events, row.study or api.STUDY))
                    expected_head = len(events)
                else:
                    start = len(events)
                    for decision in decisions:
                        data = decision['payload']
                        received = {e['payload']['tool_call_id'] for e in tail
                                    if e['event_type'] == 'tool.receipt'
                                    and e['payload'].get('decision_id') == data['decision_id']}
                        for call in data.get('requested_tool_calls', []):
                            if call['tool_call_id'] not in received:
                                api.append(events, sid, 'tool.receipt', {
                                    'decision_id': data['decision_id'], 'tool_call_id': call['tool_call_id'],
                                    'name': call['name'], 'status': 'failed',
                                    'result': {'error': 'interrupted_before_receipt'}}, 'system')
                    last_calls = decisions[-1]['payload'].get('requested_tool_calls', [])
                    last_id = decisions[-1]['payload']['decision_id']
                    completed_display = any(e['event_type'] == 'tool.receipt' and
                        e['payload'].get('decision_id') == last_id and e['payload'].get('name') == 'show_component' and
                        e['payload'].get('status') == 'dispatched' for e in events) and any(
                        e['payload'].get('decision_id') == last_id and
                        (e['event_type'] == 'assistant.question.approved' or
                         e['event_type'] == 'component.dispatched' and e['payload'].get('component_id') != 'C06')
                        for e in events)
                    history = (await trace_history(db, sid, trigger, decisions, events)
                        if last_calls and not completed_display and not media_access_changed(events, decisions) else None)
                    if last_calls and history is None and not completed_display:
                        api.append(events, sid, 'system.error', {'component': 'local_policy',
                            'code': 'interrupted_tool_continuation', 'fallback': 'neutral_question'})
                        api.append(events, sid, 'assistant.question.approved', {
                            'stage': state['stage'], 'action': api.fallback_action(state, events)}, 'assistant', 'text')
                    if not last_calls:
                        last = decisions[-1]
                        after_last = events[last['sequence_no']:]
                        fallback = any(e['event_type'] == 'system.error' and
                                       e['payload'].get('component') == 'local_policy' for e in after_last)
                        terminal_reply = any(e['event_type'] == 'assistant.question.approved' and
                            (e['payload'].get('decision_id') == last['payload']['decision_id'] or
                             fallback and not e['payload'].get('decision_id')) for e in after_last)
                        if terminal_reply:
                            append_resume_greeting(api, sid, events, state, trigger, bool(request and request.resume_greeting))
                        else:
                            api.append(events, sid, 'system.error', {'component': 'local_policy',
                                'code': 'empty_terminal_decision', 'fallback': 'neutral_question'})
                            api.append(events, sid, 'assistant.question.approved', {
                                'stage': state['stage'], 'action': api.fallback_action(state, events)}, 'assistant', 'text')
                    for event in events[start:]:
                        db.add(api.Event(id=event['event_id'], session_id=sid,
                                         sequence_no=event['sequence_no'], body=event))
                    if len(events) != start:
                        await db.commit()
                    if history is None:
                        if trigger['event_type'] == 'component.action' and trigger['payload'].get('component_id') == 'C12':
                            event = api.append(events, sid, 'session.ended', {'reason': 'participant_summary'}, 'participant', 'card')
                            db.add(api.Event(id=event['event_id'], session_id=sid, sequence_no=event['sequence_no'], body=event))
                            await api.sync_participant_on_session_ended(db, sid, events, row.study)
                            await db.commit()
                        return api.participant_view(await api.evidence_snapshot(db, sid, events, row.study or api.STUDY))
                    expected_head = len(events)
            from .local_loop import respond
            result = await respond(api, sid, authorization, trigger, expected_head,
                                   recovered_history=history if decisions else None)
            await api.notify_background(sid)
            if trigger['event_type'] == 'component.action' and trigger['payload'].get('component_id') == 'C12':
                async def finish(db, events, state):
                    if state['status'] != 'ended':
                        api.append(events, sid, 'session.ended', {'reason': 'participant_summary'}, 'participant', 'card')
                result = await api.mutate(sid, authorization, api.Request(idempotency_key='finish:' + trigger['event_id']), 'component.finish', finish)
            return result
