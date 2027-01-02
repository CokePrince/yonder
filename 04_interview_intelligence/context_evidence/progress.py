"""Replayable online evidence projection. No model calls or lifecycle authority."""
from hashlib import sha256
import re

from .invalidation import revision_state
from ..contracts.models import ProgressSnapshot

_PUNCT_RE = re.compile(r'[\s。！？.!?，,、；;：:]+')


def _norm(text):
    if not isinstance(text, str):
        return ''
    return _PUNCT_RE.sub('', text).casefold()


def _event_grounding_texts(event):
    """Extract participant-expressed grounding values from utterances and submitted components."""
    p, t = event.payload, event.event_type
    if t in ('participant.utterance.final', 'participant.utterance.corrected'):
        txt = p.get('text')
        return [txt] if isinstance(txt, str) and txt.strip() else []
    if t == 'card.selected':
        if p.get('control') or p.get('choice') in ('skip', '跳过', '不确定', '拒答'):
            return []
        choice = p.get('choice')
        return [choice] if isinstance(choice, str) and choice.strip() else []
    if t == 'component.action' and p.get('status') == 'submitted':
        data = p.get('data')
        if not isinstance(data, dict):
            return []
        cid = p.get('component_id')
        vals = []
        if cid == 'C05':
            choice = data.get('choice')
            if isinstance(choice, str) and choice.strip() and choice not in ('other', 'uncertain'):
                vals.append(choice)
            other = data.get('other_text')
            if isinstance(other, str) and other.strip():
                vals.append(other)
        elif cid == 'C06':
            if data.get('review_status') == 'confirmed' and isinstance(data.get('text'), str) and data['text'].strip():
                vals.append(data['text'])
        elif cid == 'C07m':
            if data.get('confirmed') is not False:
                for k in ('type_title', 'model_title', 'machine_type', 'model_id'):
                    v = data.get(k)
                    if isinstance(v, str) and v.strip() and v != 'other':
                        vals.append(v)
        elif cid == 'C09':
            side = data.get('selected_side')
            if side in ('left', 'right') and isinstance(data.get(side), str) and data[side].strip():
                vals.append(data[side])
            exp = data.get('explanation')
            if isinstance(exp, str) and exp.strip():
                vals.append(exp)
        elif cid == 'C02':
            for k in ('title', 'text'):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
        elif cid == 'C08':
            items = data.get('items')
            if isinstance(items, list):
                cleaned = [x for x in items if isinstance(x, str) and x.strip()]
                vals.extend(cleaned)
                if len(cleaned) > 1:
                    vals.append('；'.join(cleaned))
        elif cid == 'C10':
            groups = data.get('groups')
            if isinstance(groups, list):
                for g in groups:
                    if isinstance(g, dict):
                        if isinstance(g.get('name'), str) and g['name'].strip():
                            vals.append(g['name'])
                        items = g.get('items')
                        if isinstance(items, list):
                            cleaned = [x for x in items if isinstance(x, str) and x.strip()]
                            vals.extend(cleaned)
                            if len(cleaned) > 1:
                                vals.append('；'.join(cleaned))
        elif cid == 'C12':
            s = data.get('summary')
            if isinstance(s, str) and s.strip():
                vals.append(s)
        return vals
    return []


_SEGMENT_RE = re.compile(r'(?:……|\.\.\.|[；;])+')


def _matches_grounding(needle, events_by_id, sources):
    if not isinstance(needle, str) or not needle.strip():
        return False
    all_cands = []
    for ref in sources:
        ev = events_by_id.get(ref)
        if not ev:
            continue
        for candidate in _event_grounding_texts(ev):
            norm_cand = _norm(candidate)
            if norm_cand:
                all_cands.append(norm_cand)
    if not all_cands:
        return False
    norm_needle = _norm(needle)
    if norm_needle and any(norm_needle in c for c in all_cands):
        return True
    # Allow Curator multi-clause quotes joined with ellipsis/semicolons when
    # every segment is literally grounded in the cited source events.
    if _SEGMENT_RE.search(needle):
        segments = [_norm(seg) for seg in _SEGMENT_RE.split(needle)]
        segments = [seg for seg in segments if seg]
        if len(segments) >= 2 and all(any(seg in c for c in all_cands) for seg in segments):
            return True
    return False


def _is_component_confirmed(claim, events_by_id, sources):
    """True if claim reflects an explicit confirmation component submission (C06/C07m/C05/C09)."""
    text = claim.get('text', '')
    quote = claim.get('source_quote') or ''
    for ref in sources:
        ev = events_by_id.get(ref)
        if not ev or ev.event_type != 'component.action' or ev.payload.get('status') != 'submitted':
            continue
        cid = ev.payload.get('component_id')
        data = ev.payload.get('data') or {}
        if cid == 'C06' and data.get('review_status') == 'confirmed':
            target = data.get('text', '')
            if target and (_norm(text) == _norm(target) or (quote and _norm(quote) in _norm(target))):
                return True
        elif cid == 'C07m' and data.get('confirmed') is True:
            vals = [data.get(k, '') for k in ('type_title', 'model_title', 'machine_type', 'model_id')]
            if any(v and v != 'other' and (_norm(v) in _norm(text) or (quote and _norm(quote) in _norm(v))) for v in vals):
                return True
        elif cid == 'C05':
            choice = data.get('choice', '')
            other = data.get('other_text', '')
            vals = [v for v in (choice, other) if v and v not in ('other', 'uncertain')]
            if any(_norm(v) in _norm(text) or (quote and _norm(quote) in _norm(v)) for v in vals):
                return True
        elif cid == 'C09' and data.get('selected_side') in ('left', 'right'):
            chosen = data.get(data['selected_side'], '')
            if chosen and (_norm(chosen) in _norm(text) or (quote and _norm(quote) in _norm(chosen))):
                return True
    return False


def project_progress(snapshot, claims=(), *, through_event_seq=None):
    through = snapshot.head if through_event_seq is None else through_event_seq
    events = {e.event_id: e for e in snapshot.events}
    revisions = revision_state(snapshot.events)
    units = []
    # Shared incident, source, or canonical fact joins a conservative evidence
    # group. Transitive joining prevents repeated paraphrases inflating counts.
    groups = []
    for claim in claims:
        refs = claim.get('source_event_ids', claim.get('evidence_event_ids', []))
        if not refs or any(r not in events or events[r].sequence_no > through for r in refs):
            continue
        normalized = re.sub(r'\W+', '', claim.get('text', '')).casefold()
        keys = {'text:' + normalized, *('source:' + r for r in refs)}
        if claim.get('unit_key'):
            keys.add('fact:' + claim['unit_key'])
        if claim.get('incident_id'):
            keys.add('incident:' + claim['incident_id'])
        matching = [g for g in groups if g[0] & keys]
        combined = [claim]
        for group in matching:
            keys |= group[0]
            combined += group[1]
            groups.remove(group)
        groups.append((keys, combined))

    def qualified(c):
        sources = c.get('source_event_ids', c.get('evidence_event_ids', []))
        # Explicit participant confirmation via claim.reviewed or C06/C07m/C05/C09
        # overrides prior ambiguity flags; unresolved conflicts still stay for review.
        reviewed = bool(c.get('review_event_ids')) and c.get('status') == 'confirmed'
        comp_confirmed = _is_component_confirmed(c, events, sources)
        if reviewed or comp_confirmed:
            return not c.get('unresolved_conflict', False)
        literal = _matches_grounding(c.get('text', ''), events, sources)
        quote_grounded = bool(c.get('source_quote')) and _matches_grounding(c['source_quote'], events, sources)
        return (
            (literal or quote_grounded)
            and not c.get('unresolved_critical_ambiguity', True)
            and not c.get('unresolved_conflict', False)
        )

    for keys, group in groups:
        refs = sorted({r for c in group for r in c.get('source_event_ids', c.get('evidence_event_ids', []))},
                      key=lambda r: events[r].sequence_no)
        usable = [c for c in group if c.get('level', c.get('evidence_level')) in ('L1', 'L1_supported_claim')
                  and c.get('status', c.get('claim_status')) not in ('rejected', 'superseded')
                  and str(c.get('source_type', 'SESSION_EVIDENCE')).upper() == 'SESSION_EVIDENCE'
                  and not c.get('quarantined') and not revisions.blocks(c.get('source_event_ids', c.get('evidence_event_ids', [])))
                  and all(events[r].actor == 'participant' for r in c.get('source_event_ids', c.get('evidence_event_ids', [])))]
        usable_ids = {c['claim_id'] for c in usable}
        q_ids = sorted({c['claim_id'] for c in usable if qualified(c)})
        c_ids = sorted({c['claim_id'] for c in usable if c['claim_id'] not in q_ids})
        e_ids = sorted({c['claim_id'] for c in group if c['claim_id'] not in usable_ids})
        # Unit-level status no longer drags down individually qualified claims
        # just because one sibling claim in the same topic/incident is ambiguous.
        status = 'excluded' if not usable else 'provisionally_qualified' if q_ids else 'candidate'
        any_confirmed = any(
            (c.get('review_event_ids') and c.get('status') == 'confirmed')
            or _is_component_confirmed(c, events, c.get('source_event_ids', c.get('evidence_event_ids', [])))
            for c in usable
        )
        first = min(group, key=lambda c: (min(events[r].sequence_no for r in c.get('source_event_ids', c.get('evidence_event_ids', []))), c['claim_id']))
        identity = first['claim_id']
        units.append({'unit_id': 'veu:' + sha256((snapshot.session_id + ':' + identity).encode()).hexdigest()[:24],
                      'incident_id': first.get('incident_id'),
                      'claim_ids': sorted({c['claim_id'] for c in group}),
                      'qualified_claim_ids': q_ids,
                      'candidate_claim_ids': c_ids,
                      'excluded_claim_ids': e_ids,
                      'source_event_ids': refs,
                      'topic_ids': sorted({t for c in group for t in c.get('topic_ids', [])}),
                      'origin': 'participant_confirmed_paraphrase' if any_confirmed else 'direct_report',
                      'online_status': status,
                      'unresolved_critical_ambiguity': any(c.get('unresolved_critical_ambiguity', True) for c in usable if c['claim_id'] in c_ids),
                      'unresolved_conflict': any(c.get('unresolved_conflict', False) for c in usable)})
    visible = [e for e in snapshot.events if e.sequence_no <= through]
    inputs = [e for e in visible if e.actor == 'participant' and e.event_type in ('participant.utterance.final', 'participant.utterance.corrected')]
    covered = {r for u in units for r in u['source_event_ids'] if u['online_status'] != 'excluded'}
    unprocessed = [e.event_id for e in inputs if e.event_id not in covered and e.event_id not in revisions.invalid_event_ids]
    return ProgressSnapshot.model_validate({'schema_version': '0.1', 'session_id': snapshot.session_id, 'through_event_seq': through,
            'evidence_revision': max((events[r].sequence_no for c in claims for r in [*c.get('source_event_ids', c.get('evidence_event_ids', [])), *c.get('review_event_ids', []), *c.get('revision_event_ids', [])] if r in events), default=0),
            'units': units, 'candidate_veu_ids': [u['unit_id'] for u in units if u['online_status'] == 'candidate'],
            'provisional_veu_ids': [u['unit_id'] for u in units if u['online_status'] == 'provisionally_qualified'],
            'discovered_topic_ids': sorted({t for u in units if u['online_status'] != 'excluded' for t in u['topic_ids']}),
            'recent_gain_band': 'unknown', 'unprocessed_event_ids': unprocessed,
            'priority_gaps': [], 'goal_coverage': [],
            'basis': 'L0 references, published claims and reviews; missing semantic assessment stays unknown',
            'offline_veu_validated': None}).model_dump()


def progress_view(progress, strategy=None):
    # Speaking needs evidence availability, not the planner's scores or a second agenda.
    anchors = [r for u in progress['units'] if u['online_status'] != 'excluded' for r in u['source_event_ids']]
    return {'evidence_status': 'pending' if progress['unprocessed_event_ids'] else 'available',
            'evidence_anchors': list(dict.fromkeys(anchors))[-2:]}
