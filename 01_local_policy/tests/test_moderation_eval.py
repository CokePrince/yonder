import importlib.util
import json
from pathlib import Path
import unittest

from local_policy import prepare_context, system_prompt

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('moderation_probes', ROOT / 'evaluation/run_moderation_probes.py')
MODERATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODERATION)


class ModerationEvalTests(unittest.TestCase):
    def test_probes_cover_all_three_check_items_and_valid_contexts(self):
        cases = MODERATION.read_probes()
        self.assertEqual(len(cases), 12)
        counts = {}
        for case in cases:
            self.assertEqual(case['origin_type'], 'synthetic')
            counts[case['check_item']] = counts.get(case['check_item'], 0) + 1
            view = prepare_context(case['context'])
            self.assertNotIn('rubric', json.dumps(view, ensure_ascii=False))
        self.assertEqual(counts, {'over_probing': 4, 'path_flexibility': 4, 'participant_autonomy': 4})

    def test_fake_suite_and_blind_review_strip_arm_labels(self):
        summary, records, blind_md, mappings = MODERATION.run_suite(
            fake=True, compare_prompt=ROOT / 'src/local_policy/resources/system.txt')
        self.assertEqual(summary['arms']['candidate']['ok'], 12)
        self.assertEqual(summary['arms']['baseline']['ok'], 12)
        self.assertEqual(len(records), 24)
        self.assertEqual(len(mappings), 12)
        for forbidden in ('candidate', 'baseline', 'prompt_sha256'):
            self.assertNotIn(forbidden, blind_md)
        for label in ('过度追问率', '会话路径灵活性', '受访者自主性'):
            self.assertIn(label, blind_md)

    def test_prompt_uses_dynamic_facilitation_patch(self):
        prompt = system_prompt()
        self.assertIn('动态会话引导', prompt)
        self.assertIn('不要把每个回答都视为待纠正或补全的信息', prompt)
        self.assertNotIn('用真实行为校验泛泛表态', prompt)


if __name__ == '__main__':
    unittest.main()
