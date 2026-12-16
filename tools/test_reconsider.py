"""Small hand-checked changes to hypothetical outcomes."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from distinctions import derive
from reconsider import challenge


def row(name, value, outcome, record='申请'):
    return dict(id=name, record=record, facts=dict(stage=value), result=outcome)


class Reconsider(unittest.TestCase):
    def test_question_only_for_retractable_outcome(self):
        from contrast import read
        from possibilities import brief, explore
        path = Path(__file__).resolve().parents[1] / 'spec-first-fsm/assets/possibilities/instrument.json'
        data = read(path)
        out = explore(data)
        result = out['cases']['counterproposal']['interview']
        self.assertEqual(result['status'], 'ask')
        self.assertEqual([x['question'] for x in result['ranked']], ['B'])
        self.assertIn('先核实现场 B', brief(out))
        data['cases']['protected'].append('B')
        other = explore(data)
        self.assertEqual(other['cases']['counterproposal']['interview']['ranked'], [])
        self.assertIn('受保护', brief(other))
        del data['cases']['protected']
        self.assertNotIn('counterproposal', explore(data)['cases'])

    def test_single_key_tied_answers_and_separate_records(self):
        table = dict(rows=[row('a', '初审', '等待'), row('b', '复审', '发放'),
                           row('c', '初审', '归档', '撤回')])
        result = derive(table)
        original = deepcopy((table, result))
        report = challenge(table, result)
        self.assertEqual((table, result), original)
        self.assertTrue(report['assumed'])
        self.assertEqual(report['status'], 'challenge')
        check, = report['checks']
        self.assertEqual((check['key'], check['drop'], check['remaining']), ([0], 0, []))
        self.assertEqual(check['minimum'], 1)
        self.assertCountEqual(check['alternatives'], [
            dict(changes=[dict(id='a', before='等待', after='发放')]),
            dict(changes=[dict(id='b', before='发放', after='等待')])])

    def test_protected_minority_and_conflict(self):
        table = dict(rows=[row('a', '1', 'no'), row('b', '2', 'yes'), row('c', '2', 'yes'),
                           row('d', '1', 'x', '另案'), row('e', '2', 'y', '另案')])
        result = derive(table)
        check, = challenge(table, result, ['a', 'e'])['checks']
        self.assertEqual(check['minimum'], 3)
        self.assertEqual(check['alternatives'], [dict(changes=[
            dict(id='b', before='yes', after='no'), dict(id='c', before='yes', after='no'),
            dict(id='d', before='x', after='y')])])
        check, = challenge(table, result, ['a', 'c', 'd', 'e'])['checks']
        self.assertIsNone(check['minimum'])
        self.assertEqual(check['alternatives'], [])
        self.assertEqual(check['conflicts'], [dict(pair=['a', 'c'], results=['no', 'yes']),
                                              dict(pair=['d', 'e'], results=['x', 'y'])])

    def test_each_key_and_retained_equality(self):
        rows = [dict(id=str(i), record='r', facts=dict(a=a, b=b, c=c), result=v)
                for i, (a, b, c, v) in enumerate(['xx0n', 'xy0p', 'yx0p', 'yy0n', 'xx1p'])]
        table = dict(rows=rows, domains=dict(a='人', b='人'))
        checks = challenge(table, derive(table))['checks']
        self.assertEqual([(c['key'], c['drop'], c['minimum']) for c in checks], [
            ([2, 3], 2, 1), ([2, 3], 3, 2),
            ([0, 1, 2], 0, 2), ([0, 1, 2], 1, 2), ([0, 1, 2], 2, 1)])
        self.assertEqual(checks[0]['alternatives'], [dict(changes=[dict(id='4', before='p', after='n')])])
        # Dropping a creates two independent ties. Only report two complete witnesses.
        options = checks[2]['alternatives']
        self.assertEqual(len(options), 2)
        self.assertNotEqual(*options)
        for option in options:
            after = {c['id']: c['after'] for c in option['changes']}
            self.assertEqual(len(after), 2)
            outcomes = [after.get(r['id'], r['result']) for r in rows]
            self.assertEqual(outcomes[0], outcomes[2])
            self.assertEqual(outcomes[1], outcomes[3])

    def test_no_key_and_unknown_protection(self):
        for outcome in ('x', 'y'):
            table = dict(rows=[row('a', '1', 'x'), row('b', '1', outcome)])
            result = derive(table)
            report = challenge(table, result)
            self.assertEqual((report['status'], report['checks']), ('review', []))
            with self.assertRaises(ValueError):
                challenge(table, result, ['missing'])


if __name__ == '__main__':
    unittest.main()
