import unittest

from local_policy import ModelTurn, decide, prepare_context


class ProgressContextTests(unittest.TestCase):
    def context(self):
        return {'current_input': {'event_id': 'synthetic-input', 'kind': 'text', 'text': '新的经历'},
                'progress': {'marginal_gain': 'unknown', 'evidence_status': 'pending',
                    'phase_hint': 'FOCUSED', 'priority_gap': '具体情境', 'evidence_anchors': ['synthetic-input']},
                'session_control': {'lifecycle': 'WRAPPING_UP', 'wrap_up_event_id': 'synthetic-invitation'}}

    def test_progress_and_runtime_control_survive_valid_projection(self):
        view = prepare_context(self.context())
        self.assertEqual(view['progress']['evidence_status'], 'pending')
        self.assertNotIn('phase_hint', view['progress'])
        self.assertEqual(view['session_control']['lifecycle'], 'WRAPPING_UP')

    def test_quarantine_removes_progress_but_preserves_runtime_authority(self):
        context = self.context()
        context['derived_context_status'] = 'quarantined'
        view = prepare_context(context)
        self.assertNotIn('progress', view)
        self.assertEqual(view['session_control'], context['session_control'])

    def test_wrapping_up_runtime_guidance_tracks_lifecycle(self):
        captured = []

        class FakeAdapter:
            def complete(self, messages, tools):
                captured.append(messages[0]['content'])
                return ModelTurn({'role': 'assistant', 'content': '继续说'})

        sc_tool = {'type': 'function', 'function': {'name': 'session_control', 'parameters': {'type': 'object', 'properties': {}}}}
        decide(self.context(), [sc_tool], FakeAdapter())
        self.assertIn('WRAPPING_UP', captured[-1])
        self.assertIn('resume', captured[-1])

        active = self.context()
        active['session_control']['lifecycle'] = 'ACTIVE'
        decide(active, [sc_tool], FakeAdapter())
        self.assertNotIn('当前会话处于 WRAPPING_UP', captured[-1])
        self.assertIn('当前会话处于 ACTIVE', captured[-1])
        self.assertIn('offer_wrap_up', captured[-1])

    def test_prepare_context_clears_redundant_or_stale_priority_gap(self):
        data = {
            'current_input': {'event_id': 'e2', 'kind': 'text', 'text': '挪回去呗'},
            'strategy': {'status': 'valid', 'freshness': 'predates_recent_turns',
                         'recommended_move': 'PROBE', 'one_information_goal': '了解位移转速范围'},
            'progress': {'marginal_gain': 'medium', 'evidence_status': 'available',
                         'priority_gap': '了解位移转速范围', 'phase_hint': 'FOCUSED', 'evidence_anchors': ['e1']},
        }
        view = prepare_context(data)
        self.assertNotIn('priority_gap', view['progress'])
        self.assertNotIn('recommended_move', view['strategy'])
        self.assertEqual(view['strategy']['research_focus'], '了解位移转速范围')

    def test_current_input_follows_background_in_actual_model_request(self):
        import json
        captured = []

        class Adapter:
            def complete(self, messages, tools):
                captured.append(json.loads(messages[1]['content']))
                return ModelTurn({'role': 'assistant', 'content': '用下来感觉怎么样？'})

        context = self.context()
        context['strategy'] = {'status': 'valid', 'research_focus': '理解使用价值',
                               'rationale': '受访者主动提到方便', 'deprioritized_directions': ['使用频率已回答']}
        original = json.loads(json.dumps(context))
        decide(context, [], Adapter())
        self.assertEqual(list(captured[0])[-1], 'current_input')
        self.assertEqual(captured[0]['strategy'], {**context['strategy'], 'suggested_directions': []})
        self.assertEqual(context, original)
