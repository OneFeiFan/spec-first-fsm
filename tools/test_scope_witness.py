"""One-event counting witnesses and limits of their interpretation."""
import json
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from scope_witness import infer


class ScopeWitness(unittest.TestCase):
    def setUp(self):
        example = json.loads((ROOT / 'assets/possibilities/window.json').read_text(encoding='utf-8'))
        self.source, self.spec = example['source'], example['scope']

    def check_scope(self, **changes):
        return infer(self.source, {**self.spec, **changes})

    def test_prefix_without_or_with_one_hidden_event(self):
        r = self.check_scope()
        self.assertEqual(r['status'], 'split')
        self.assertTrue(r['assumed'])
        self.assertFalse(r['adopted'])
        scenes, world = r['scenes'], r['worlds']['W0']
        self.assertEqual(scenes['other_窗口']['change'], {'窗口': '东窗'})
        self.assertEqual(scenes['other_窗口']['reachable'], 'unverified')
        self.assertEqual(scenes['none']['record'], scenes['other_窗口']['record'])
        self.assertNotEqual(scenes['none']['record'], scenes['same']['record'])
        self.assertEqual(world['effects'], {'none': '尚未达到一次上限', 'same': '已达到一次上限',
                                            'other_窗口': '已达到一次上限'})
        self.assertEqual([x['pair'] for x in world['distinctions']['collisions']], [['none', 'other_窗口']])
        self.assertTrue(world['distinctions']['extra_keys'])
        self.assertIn('西窗', r['note'])
        self.assertIn('东窗', r['note'])
        self.assertNotIn('必须', r['note'])
        self.assertNotIn('允许', r['note'])

    def test_local_or_visible_or_no_other_window(self):
        for spec in [dict(by=['人', '天', '窗口']), dict(visible=[]),
                     dict(roles={**self.spec['roles'], '窗口': ['西窗']})]:
            with self.subTest(spec=spec):
                r = self.check_scope(**spec)
                self.assertEqual(r['status'], 'review')
                self.assertFalse(r['worlds']['W0']['distinctions']['collisions'])

    def test_only_matching_previous_event_can_fulfil_a_promise(self):
        source = '每份作品至少签收一次，交接时核对。'
        spec = dict(anchor=source, action='签收', by=['作品'], visible=['班次'],
                    roles={'作品': ['甲', '乙'], '班次': ['晚班', '早班']})
        r = infer(source, dict(spec, promise='at_least_once'))
        effects = r['worlds']['W0']['effects']
        self.assertEqual(effects['other_作品'], '尚未满足至少一次')
        self.assertEqual(effects['other_班次'], '已满足至少一次')
        self.assertNotIn('不能再', r['note'])
        source = '每份作品恰好签收一次。'
        r = infer(source, dict(spec, anchor=source, promise='exactly_once'))
        self.assertEqual(r['worlds']['W0']['effects']['none'], '尚欠一次')
        self.assertIn('不能再增加次数', r['note'])
        self.assertNotIn('立即', r['note'])

    def test_unsettled_dimensions_are_compared_one_at_a_time(self):
        source = '同一人领餐限一次。'
        roles = {**self.spec['roles'], '天': ['今天', '昨天']}
        r = infer(source, dict(self.spec, anchor=source, roles=roles, by=['人'], vary=['窗口', '天']))
        self.assertEqual((r['status'], r['space']['effects']), ('ask', 4))
        for q in r['space']['ranked']:
            self.assertEqual(q['changed'], [q['question']])
            self.assertEqual(q['differences'], ['other_' + q['question']])
        self.assertEqual(len(r['space']['ranked']), 2)
        # No alternate day is present. An undecided day key alone cannot create a new effect.
        r = self.check_scope(by=['人'], vary=['天'], visible=[])
        self.assertEqual((r['status'], r['worlds']), ('unknown', {}))
        self.assertIn('天', r['note'])

    def test_no_invented_evidence_or_oversized_search(self):
        for missing in ['visible', 'by', 'promise']:
            spec = self.spec.copy()
            del spec[missing]
            r = infer(self.source, spec)
            self.assertEqual((r['status'], r['worlds']), ('unknown', {}))
        self.assertEqual(self.check_scope(visible=None)['status'], 'unknown')
        roles = {str(i): ['甲', '乙'] for i in range(7)}
        r = self.check_scope(roles=roles, by=[], visible=[], vary=list(roles))
        self.assertEqual(r['status'], 'unknown')
        for bad in [dict(anchor='白天只能查本窗口'), dict(action='发钱'), dict(promise='always_allow'),
                    dict(visible=['未标注']), dict(vary=['人']), dict(by=['人', '人']),
                    dict(roles={'人': ['甲', '甲']}), dict(adopted=True), dict(result='必须办理')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check_scope(**bad)


if __name__ == '__main__':
    unittest.main()
