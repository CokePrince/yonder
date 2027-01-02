"""Stateless PRD v0.7 Local Policy. Only 02 executes native tool calls.

Cross-project ownership and compatibility live in shared/docs/CONTRACTS.md.
No network, persistence, planner, tool executor or parallel context route lives here.
"""
from copy import deepcopy
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Callable, Protocol

from jsonschema import Draft202012Validator, ValidationError


ROOT = Path(__file__).resolve().parent


def _schema(name):
    return json.loads((ROOT / 'resources' / name).read_text(encoding='utf-8'))


CONTEXT_SCHEMA = _schema('local_policy_context.schema.json')
RESULT_SCHEMA = _schema('local_turn_result.schema.json')

# Existing 02 PRD v0.4 component identities; this is not a new component system.
COMPONENT_TRIGGERS = {
    'C02': ['T1', 'T2'], 'C03': ['T1'], 'C04': ['T2'], 'C05': ['T1'],
    'C06': ['T2'], 'C07': ['T2'], 'C07a': ['T2'], 'C07b': ['T2'],
    'C08': ['T2'], 'C09': ['T1'], 'C10': ['T1'], 'C11': ['T2'], 'C12': ['T2'],
}

# Reference definitions only. Callers must explicitly supply 02's current list;
# these constants never grant permission or perform execution.
REFERENCE_TOOLS = [
    {'type': 'function', 'function': {
        'name': 'fetch_evidence_detail',
        'description': 'Read-only authorized evidence detail; executed by 02 via 05.',
        'parameters': {
            'type': 'object', 'additionalProperties': False,
            'properties': {'event_id': {'type': 'string', 'minLength': 1},
                           'claim_id': {'type': 'string', 'minLength': 1}},
            'oneOf': [{'required': ['event_id']}, {'required': ['claim_id']}],
        }}},
    {'type': 'function', 'function': {
        'name': 'show_component',
        'description': 'Suggest optional existing component; 02 verifies and executes.',
        'parameters': {
            'type': 'object', 'additionalProperties': False,
            'required': ['component_id', 'trigger_type', 'reason', 'source_event_ids', 'skippable'],
            'properties': {
                'component_id': {'enum': list(COMPONENT_TRIGGERS)},
                'trigger_type': {'enum': ['T1', 'T2']},
                'reason': {'type': 'string', 'minLength': 1},
                'source_event_ids': {'type': 'array', 'minItems': 1, 'uniqueItems': True,
                                     'items': {'type': 'string', 'minLength': 1}},
                'skippable': {'const': True},
                'config': {'type': 'object'},
            },
        }}},
]


def _validate(value, schema, label):
    try:
        Draft202012Validator(schema).validate(value)
    except ValidationError as exc:
        # Avoid copying private input or raw model content into exception logs.
        raise ValueError(f'{label}: schema validation failed at ' + '.'.join(map(str, exc.path))) from None


def system_prompt():
    """Production moderation guidance; no legacy taxonomy or label targets."""
    return (ROOT / 'resources/system.txt').read_text(encoding='utf-8')


def prepare_context(context):
    """Validate caller-owned context and create a conservative, disposable view.

    No claim state is changed. Legacy warnings quarantine derived context; a
    validated 05 view retains only independently valid derived content.
    """
    _validate(context, CONTEXT_SCHEMA, 'LocalPolicyContext')
    view = deepcopy(context)
    current = view['current_input']
    if not current['text'].strip():
        raise ValueError('current_input needs a textual rendering for the P0 text path')
    history = view.setdefault('recent_dialogue', [])
    seen = {current['event_id']}
    unique = []
    for turn in history:
        if turn['event_id'] == current['event_id']:
            if turn['text'] != current['text'] or turn['speaker'] != 'participant':
                raise ValueError('conflicting current event in recent_dialogue')
            continue
        if turn['event_id'] in seen:
            raise ValueError('duplicate history event ID')
        seen.add(turn['event_id'])
        unique.append(turn)
    superseded = {t['supersedes_event_id'] for t in [*unique, current] if t.get('supersedes_event_id')}
    for turn in unique:
        if turn['event_id'] in superseded:
            turn['superseded'] = True
    view['recent_dialogue'] = unique
    view['recent_decisions'] = view.get('recent_decisions', [])[-2:]
    warnings = view.setdefault('context_warnings', [])
    if superseded:
        warnings.append('输入包含明确更正；被 superseded 标记的原话只能作为历史，不可作为当前事实。')
    evidence = view.get('effective_evidence', [])
    valid = []
    for claim in evidence:
        if (claim.get('level') in ('L1', 'L2')
                and claim.get('status') in ('proposed', 'supported', 'confirmed', 'uncertain')
                and claim.get('locator') and claim.get('source_event_ids')
                and isinstance(claim['source_event_ids'], list)
                and all(isinstance(x, str) and x for x in claim['source_event_ids'])
                and not superseded.intersection(claim['source_event_ids'])
                and _source_type(claim) not in ('MARKET_HYPOTHESIS', 'MARKET_HYPOTHESES')):
            claim['evidence_role'] = ('unverified_hypothesis' if claim['level'] == 'L2' else
                                      'participant_report' if claim['status'] in ('supported', 'confirmed') else
                                      'unconfirmed_candidate')
            valid.append(claim)
    if len(valid) != len(evidence):
        warnings.append('输入中存在缺少有效来源或已失效的派生命题；本轮不引用派生结论。')
    strategy = view.get('strategy')
    status = view.get('derived_context_status')
    if (status == 'quarantined' or len(valid) != len(evidence)
            or (warnings and status != 'validated')):
        valid, strategy = [], None
        view.pop('covered_summary', None)
        view.pop('completed_components', None)
        warnings.append('本轮仅使用安全原话；派生命题及旧策略已从模型视图隔离。')
    elif not isinstance(strategy, dict) or strategy.get('status') not in ('valid', 'effective', 'active'):
        strategy = None
    view['effective_evidence'], view['strategy'] = valid, strategy
    if status == 'quarantined' or len(valid) != len(evidence) or (warnings and status != 'validated'):
        view.pop('progress', None)
    elif isinstance(view.get('progress'), dict):
        # Accept old callers, but keep scoring and agenda fields out of speaking.
        view['progress'] = {k: v for k, v in view['progress'].items()
                            if k in ('evidence_status', 'evidence_anchors')}
    if strategy is not None:
        # Historical strategies stay readable; 01 receives research navigation.
        navigation = {k: strategy[k] for k in ('status', 'freshness', 'phase_hint', 'close_advice',
                      'research_focus', 'rationale', 'suggested_directions', 'deprioritized_directions',
                      'covered_topics', 'evidence_anchors') if k in strategy}
        navigation.setdefault('research_focus', strategy.get('one_information_goal') or next(iter(strategy.get('goals') or []), ''))
        navigation.setdefault('suggested_directions', strategy.get('proposed_next_directions', [])[:2])
        view['strategy'] = navigation
    view['domain_knowledge'] = [x for x in view.get('domain_knowledge', [])
                                if _source_type(x) in ('DEVICE_VERIFIED', 'FIELD_CONTEXT', 'INTERVIEW_METHOD')
                                and x.get('locator')]
    policy = view.setdefault('interaction_policy', {})
    policy.setdefault('default', 'natural_conversation')
    policy.setdefault('component_triggers', ['T1', 'T2'])
    return view


def _source_type(item):
    return str(item.get('source_type', '')).upper()


def _tool_map(available_tools):
    if not isinstance(available_tools, list):
        raise ValueError('available_tools must be the current list from 02')
    result = {}
    for tool in available_tools:
        if not isinstance(tool, dict) or tool.get('type') != 'function':
            raise ValueError('expected native function tool definition')
        fn = tool.get('function', {})
        if not isinstance(fn, dict):
            raise ValueError('expected native function tool definition')
        name = fn.get('name')
        if not isinstance(name, str) or not name or name == 'REQUEST_CONTEXT' or name in result:
            raise ValueError('invalid, duplicate or retired tool name')
        parameters = fn.get('parameters')
        if not isinstance(parameters, dict):
            raise ValueError('tool needs parameters schema')
        Draft202012Validator.check_schema(parameters)
        result[name] = parameters
    return result


def _native_calls(message):
    calls = message.get('tool_calls')
    if calls is None:
        calls = []
    if not isinstance(calls, list):
        raise ValueError('tool_calls must be a native array')
    parsed, ids = [], set()
    for call in calls:
        if not isinstance(call, dict) or call.get('type') != 'function':
            raise ValueError('invalid native tool call')
        cid, fn = call.get('id'), call.get('function')
        if not isinstance(cid, str) or not cid or cid in ids or not isinstance(fn, dict):
            raise ValueError('missing or duplicate native tool call ID')
        if not isinstance(fn.get('name'), str) or fn['name'] == 'REQUEST_CONTEXT':
            raise ValueError('invalid or retired tool call')
        try:
            args = json.loads(fn['arguments'])
        except (KeyError, TypeError, json.JSONDecodeError):
            raise ValueError('native function arguments must be JSON text') from None
        if not isinstance(args, dict):
            raise ValueError('tool arguments must be an object')
        ids.add(cid)
        parsed.append({'id': cid, 'name': fn['name'], 'arguments': args})
    return parsed


def _tool_history(messages):
    """Accept only completed, correlated native exchanges supplied by 02.

    Prior calls can be absent from the current whitelist (e.g. permission revoked).
    02 owns history authenticity, authorization and receipt payload validation.
    """
    pending, used = set(), set()
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError('invalid tool history')
        role = message.get('role')
        if role == 'assistant' and not pending:
            calls = _native_calls(message)
            if not calls:
                raise ValueError('tool history assistant must contain calls')
            pending = {c['id'] for c in calls}
            if used.intersection(pending):
                raise ValueError('duplicate historical tool call ID')
            used.update(pending)
        elif role == 'tool' and message.get('tool_call_id') in pending and isinstance(message.get('content'), str):
            pending.remove(message['tool_call_id'])
        else:
            raise ValueError('uncorrelated native tool history')
    if pending:
        raise ValueError('02 must supply actual tool receipts before resuming')
    return deepcopy(messages)


@dataclass
class ModelTurn:
    """Provider-native assistant message, with optional adapter-owned annotations."""
    message: dict
    control: dict = field(default_factory=dict)
    evidence_hint: dict | None = None


class ModelAdapter(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> ModelTurn: ...


class NativeChatAdapter:
    """Native chat-completions translation; transport is injected by the host.

    The transport owns credentials, consent, timeouts, provider errors and I/O.
    Optional control/evidence annotations can be supplied by other ModelAdapters;
    this minimal text/native-tools adapter emits neither by itself.
    """
    supports_vision = True

    def __init__(self, model: str, transport: Callable[[dict], dict], *, tool_choice='auto'):
        self.model, self.transport = model, transport
        self.tool_choice = tool_choice

    def complete(self, messages, tools):
        body = {'model': self.model, 'messages': messages, 'stream': False}
        if tools:
            body.update(tools=tools, tool_choice=self.tool_choice)
        raw = self.transport(body)
        try:
            choice = raw['choices'][0]
            if choice['finish_reason'] not in ('stop', 'tool_calls'):
                raise ValueError('model output incomplete')
            return ModelTurn(choice['message'])
        except (KeyError, IndexError, TypeError):
            raise ValueError('invalid native model envelope') from None


@dataclass
class PolicyTurn:
    result: dict
    assistant_message: dict
    policy_source: str  # adapter; semantic decisions belong to the LLM
    current_event_id: str  # 02 binds a continuation to this trigger, never another turn


_LEADING_ROLE_TAG_RE = re.compile(
    r'^\s*(?:assistant|system)[ \t]*(?:[（(][^）)\n]{0,16}[）)])?[ \t]*[：:][ \t]*',
    re.IGNORECASE,
)
_LEAKED_ROLE_BLOCK_RE = re.compile(
    r'\r?\n[ \t]*(?:assistant|system)[ \t]*(?:[（(][^）)\n]{0,16}[）)])?[ \t]*[：:]',
    re.IGNORECASE,
)


def _sanitize_user_facing_text(text: str) -> str:
    cleaned = _LEADING_ROLE_TAG_RE.sub('', text, count=1)
    match = _LEAKED_ROLE_BLOCK_RE.search(cleaned)
    if match and cleaned[:match.start()].strip():
        cleaned = cleaned[:match.start()]
    if cleaned != text:
        return cleaned.strip()
    return text


def _result(turn, view, tools, *, validate_tool_arguments=True):
    msg = turn.message
    if not isinstance(msg, dict) or msg.get('role') != 'assistant':
        raise ValueError('adapter must return a native assistant message')
    result = {}
    text = msg.get('content')
    if text is not None:
        if not isinstance(text, str):
            raise ValueError('P0 assistant content must be text')
        result['user_facing_text'] = _sanitize_user_facing_text(text)
    calls = _native_calls(msg)
    event_ids = {view['current_input']['event_id'], *(t['event_id'] for t in view['recent_dialogue'])}
    # 05 can retain a validated candidate after its raw source leaves the short
    # dialogue window. 02 still resolves and validates the actual L0 utterance.
    event_ids.update(source for claim in view['effective_evidence'] for source in claim['source_event_ids'])
    for call in calls:
        name, args = call['name'], call['arguments']
        if name not in tools:
            raise ValueError('model requested a tool outside the current 02 list')
        if not validate_tool_arguments:
            continue  # The host returns actual argument errors as native receipts.
        _validate(args, tools[name], 'tool arguments')
        reference = next((t for t in REFERENCE_TOOLS if t['function']['name'] == name), None)
        if reference:
            _validate(args, reference['function']['parameters'], 'reference tool arguments')
        if name == 'show_component':
            policy = view['interaction_policy']
            if (args['trigger_type'] not in COMPONENT_TRIGGERS[args['component_id']]
                    or args['trigger_type'] not in policy['component_triggers']
                    or policy.get('components_available') is False or policy.get('willing_to_use_aids') is False):
                raise ValueError('component conflicts with trigger or interaction policy')
            if not set(args['source_event_ids']) <= event_ids:
                raise ValueError('component source_event_ids not in supplied context')
    if calls:
        result['tool_calls'] = calls
    if turn.control:
        result['control'] = deepcopy(turn.control)
    if turn.evidence_hint is not None:
        result['evidence_hint'] = deepcopy(turn.evidence_hint)
    _validate(result, RESULT_SCHEMA, 'LocalTurnResult')
    references = (result.get('evidence_hint', {}).get('source_event_ids', [])
                  + result.get('control', {}).get('replan_hint', {}).get('related_event_ids', []))
    if not set(references) <= event_ids:
        raise ValueError('hint references events outside the supplied context')
    return result


def _build_user_content(model_view, image_inputs=None):
    payload_text = json.dumps(model_view, ensure_ascii=False)
    if not image_inputs:
        return payload_text
    blocks = [{'type': 'text', 'text': payload_text}]
    for item in image_inputs:
        if not isinstance(item, dict) or not isinstance(item.get('url'), str) or not item['url']:
            continue
        image_url = {'url': item['url']}
        if item.get('detail') in ('low', 'high', 'auto'):
            image_url['detail'] = item['detail']
        blocks.append({'type': 'image_url', 'image_url': image_url})
    return blocks if len(blocks) > 1 else payload_text


def decide(context, available_tools, adapter: ModelAdapter, *, tool_history=None, continuation_event_id=None, prompt=None, validate_tool_arguments=True, image_inputs=None):
    """One model step; return calls to 02, never execute them.

    02 resumes with the native assistant message and its actual tool receipts in
    tool_history. Pass a fresh safe context and the current whitelist each time.
    """
    view = prepare_context(context)
    tools = _tool_map(available_tools)
    history = _tool_history(tool_history or [])
    if history and continuation_event_id != view['current_input']['event_id']:
        raise ValueError('tool continuation must belong to the same current event')
    # These facts come from 02's actual list, not from participant text or a model guess.
    permissions = ('\n本轮02提供的可请求工具名称：' + json.dumps(list(tools), ensure_ascii=False)
                   + '。实际执行始终由02负责。')
    if 'fetch_evidence_detail' not in tools:
        permissions += '\n本轮历史证据查询不可用，以受访者口述为准。'
    if 'show_component' not in tools:
        permissions += '\n本轮组件展示不可用，采用自然口述。'
    else:
        permissions += '\n若调用 show_component，必须同时在正文输出 1 句简短自然的口语引导提问（约 15–25 字，不可留空），使受访者视听同步。'
    if 'session_control' in tools:
        lifecycle = (view.get('session_control') or {}).get('lifecycle')
        if lifecycle == 'WRAPPING_UP':
            permissions += (
                '\n当前会话处于 WRAPPING_UP（已发出收束小结邀请）：'
                '若受访者补充新经历或更正，调用 session_control(action="resume", trigger_event_id=current_input.event_id, text="恢复探索")；'
                '若受访者明确无补充并同意结束，调用 session_control(action="end", reason="participant_accepted_wrap_up", trigger_event_id=current_input.event_id, wrap_up_event_id=session_control.wrap_up_event_id, acceptance_quote=..., text=...)；'
                '若仅确认小结准确但未明说结束，口头询问是否可结束，不调用 end。'
            )
        elif lifecycle == 'ACTIVE':
            permissions += (
                '\n当前会话处于 ACTIVE（尚未通过工具发出收束邀请）：'
                '若本轮要总结要点并询问能否结束，调用 session_control(action="offer_wrap_up", trigger_event_id=current_input.event_id, text="...")；'
                '若前轮已做过小结且对方同意结束，补调 offer_wrap_up 时 text 仅简短确认，无需重复长清单。'
            )
    if (view['current_input']['kind'] == 'component_action'
            and '"component_id": "C12"' in view['current_input']['text']
            and '"status": "submitted"' in view['current_input']['text']):
        permissions += '\n受访者已确认提交 C12 总结概览，访谈即将结束。本轮仅做简短致谢确认，严禁再提出新的探索性问题。'
    # The newest participant contribution follows the background and navigation.
    model_view = {k: v for k, v in view.items() if k != 'current_input'}
    model_view['current_input'] = view['current_input']
    user_content = _build_user_content(model_view, image_inputs=image_inputs)
    if isinstance(user_content, list):
        permissions += '\n本轮已附带受访者提交的标注图片（image_url），请结合图片中的绿色笔迹/圈选与 annotation_summary.stroke_count 如实核对实际圈选数量和对应部位，切勿脱离画面凭前文臆测。'
    messages = [{'role': 'system', 'content': (system_prompt() if prompt is None else prompt) + permissions},
                {'role': 'user', 'content': user_content}, *history]
    turn = adapter.complete(messages, deepcopy(available_tools))
    if not isinstance(turn, ModelTurn):
        raise ValueError('adapter must return ModelTurn')
    result = _result(turn, view, tools, validate_tool_arguments=validate_tool_arguments)
    prior_ids = {c['id'] for m in history if m['role'] == 'assistant' for c in _native_calls(m)}
    if prior_ids.intersection(c['id'] for c in result.get('tool_calls', [])):
        raise ValueError('model reused a historical native call ID')
    native = {'role': 'assistant', 'content': turn.message.get('content')}
    if turn.message.get('tool_calls'):
        native['tool_calls'] = deepcopy(turn.message['tool_calls'])
    return PolicyTurn(result, native, 'adapter', view['current_input']['event_id'])

