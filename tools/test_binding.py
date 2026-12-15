"""Offline impact binding checks. Run with Z3's Python. --out NEW_DIR retains the demo."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
SCRIPTS = SKILL / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import build_contract
from handoff import guide, impact_groups, previous_basis, tasks
from discover import read, save, sha
from spec_only import digest

OUT = None


def cli(script, *args):
    subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', SCRIPTS / script, *args], check=True)


def seal(c):
    c.pop('seal', None)
    c['seal'] = digest(c)
    return c


class Binding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if OUT:
            OUT.mkdir(parents=True, exist_ok=False)
            cls.root = OUT
        else:
            scratch = tempfile.TemporaryDirectory()
            cls.addClassCleanup(scratch.cleanup)
            cls.root = Path(scratch.name)
        root = cls.root
        brief = read(SKILL / 'assets/discovery/review.json')
        brief['rules'] += [dict(at='fresh', on='edit', result='reset', source='P'),
                           dict(at='live', on='publish', result='deny', source='P')]
        save(root / 'demo.json', brief)
        cls.owners = {k: dict(actor='教学角色', module='教学/' + k, commit=e['action'], check=e['question'])
                      for k, e in brief['events'].items()}
        save(root / 'owners.json', cls.owners)
        cls.accepted = root / 'accepted'
        review = root / 'review'
        cli('discover.py', root / 'demo.json', '--out', review)
        cli('discover.py', '--prev', review, '--approve', sha(review / 'review.md'),
            '--quote', '仅供教学，按此表演练', '--scope', 'demo', '--out', cls.accepted)
        cls.first, cls.next_build = root / 'first', root / 'next'
        cli('build_contract.py', cls.accepted, '--kind', 'demo', '--out', cls.first)
        cli('build_contract.py', cls.accepted, '--kind', 'demo', '--previous', cls.first, '--out', cls.next_build)
        cls.old = read(cls.first / 'contract.json')
        cls.current = read(cls.next_build / 'contract.json')
        cls.delta = read(cls.next_build / 'impact.json')

    def check_groups(self, c, impact):
        # Rebind malformed test inputs so a passing digest cannot mask a structural failure.
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            raw = json.dumps(impact, ensure_ascii=False).encode()
            (Path(folder) / 'impact.json').write_bytes(raw)
            c = seal(dict(c, impact_sha256=sha256(raw).hexdigest()))
            return impact_groups(Path(folder), c)

    def test_first_and_unchanged(self):
        self.assertTrue(self.current['proof_reused'])
        self.assertEqual(self.current['lock'], self.old['lock'])
        self.assertEqual(self.current['previous']['contract'], self.old['seal'])
        for folder, mode, group in [(self.first, 'first', 'direct'), (self.next_build, 'delta', 'untouched')]:
            result = tasks(folder, self.accepted, self.owners)
            self.assertEqual(result['impact_sha256'], sha(folder / 'impact.json'))
            self.assertEqual(result['impact_mode'], mode)
            self.assertEqual({row['impact'] for row in result['tasks']}, {group})
            save(folder / 'tasks.json', result)

    def test_swapped_missing_or_changed_file(self):
        with self.assertRaisesRegex(ValueError, '摘要'):
            impact_groups(self.first, self.current)  # same lock and approval, different comparison
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            with self.assertRaises(FileNotFoundError):
                impact_groups(Path(folder), self.current)
            raw = (self.next_build / 'impact.json').read_bytes()
            (Path(folder) / 'impact.json').write_bytes(raw + b' ')
            with self.assertRaisesRegex(ValueError, '摘要'):
                impact_groups(Path(folder), self.current)

    def test_source_identity(self):
        for key in ('new_lock', 'new_round', 'old_lock', 'old_contract'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, '本轮|旧合同'):
                self.check_groups(self.current, {**self.delta, key: '0'*64})

    def test_bad_partition(self):
        rest = [key for key in self.delta['untouched'] if key != 'fresh.edit']
        for malformed in (dict(untouched=rest), dict(downstream=['fresh.edit']),
                          dict(untouched=rest+['fresh.edit']*2), dict(direct=['other.edit']),
                          dict(untouched='fresh.edit'), dict(direct=['fresh.edit'], untouched=rest),
                          dict(mode='review_scope', scope_changes=['engine'])):
            with self.subTest(case=malformed), self.assertRaises(ValueError):
                self.check_groups(self.current, {**self.delta, **malformed})
        first = read(self.first / 'impact.json')
        with self.assertRaisesRegex(ValueError, '首次交接'):
            self.check_groups(self.old, dict(first, direct=rest, untouched=['fresh.edit']))

    def test_changes_and_removals(self):
        # Only test the change classifier here. These edits are not approved contracts.
        changed = deepcopy(self.current)
        changed['rows']['fresh.edit']['text'] += '（更新）'
        impact = build_contract.compare(self.old, changed)
        mode, groups, _ = self.check_groups(changed, impact)
        self.assertEqual((mode, groups['fresh.edit'], groups['draft.approve']), ('delta','direct','downstream'))
        impact['changes'][0]['after'] = None
        with self.assertRaisesRegex(ValueError, '明细'):
            self.check_groups(changed, impact)
        changed['events'].pop('edit')
        removed = sorted(key for key in changed['rows'] if key.endswith('.edit'))
        for key in removed:
            changed['rows'].pop(key)
        impact = build_contract.compare(self.old, changed)
        mode, groups, retired = self.check_groups(changed, impact)
        self.assertEqual((mode, retired), ('review_scope', removed))
        self.assertNotIn('untouched', groups.values())
        lost = impact['retired'].pop()
        impact['changes'] = [x for x in impact['changes'] if x['key'] != lost]
        with self.assertRaisesRegex(ValueError, '旧请求范围'):
            self.check_groups(changed, impact)

    def test_rule_remapping(self):
        # Reorder the stages without changing any business decisions.
        changed = deepcopy(self.current)
        changed['states'] = dict(reversed(list(changed['states'].items())))
        for j, event in enumerate(changed['events']):
            for i, state in enumerate(changed['states']):
                changed['rows'][state+'.'+event]['rule'] = f'B{j}_{i}'
        impact = build_contract.compare(self.old, changed)
        mode, groups, _ = self.check_groups(changed, impact)
        self.assertEqual((mode, set(groups.values())), ('delta', {'direct'}))
        details = {x['key']:x for x in impact['changes']}
        self.assertEqual((details['draft.approve']['before']['rule'],
                          details['draft.approve']['after']['rule']), ('B0_0','B0_3'))
        self.assertIn('重新映射', build_contract.guide(changed, impact))
        # Even a rebound table that omits every changed rule must fail.
        with self.assertRaisesRegex(ValueError, '旧请求表'):
            self.check_groups(changed, self.delta)

    def test_old_and_new_downstream(self):
        # Only the version returning to draft can reach fresh again from this change.
        for reverse in (False, True):
            old, new = deepcopy(self.old), deepcopy(self.current)
            (old if reverse else new)['rows']['fresh.edit']['to'] = 'live'
            new['previous'] = previous_basis(seal(old))
            impact = build_contract.compare(old, new)
            mode, groups, _ = self.check_groups(new, impact)
            self.assertEqual((mode, groups['fresh.edit']), ('delta','direct'))
            self.assertEqual(groups['stale.approve'], 'untouched')
            for key in ('draft.approve', 'fresh.publish', 'live.publish'):
                self.assertEqual(groups[key], 'downstream')
                wrong = deepcopy(impact)
                wrong['downstream'].remove(key)
                wrong['untouched'].append(key)
                with self.subTest(reverse=reverse, key=key), self.assertRaisesRegex(ValueError, '下游'):
                    self.check_groups(new, wrong)
            impact['changes'][0]['before']['to'] = 'fresh'
            with self.assertRaisesRegex(ValueError, '旧请求表'):
                self.check_groups(new, impact)

    def test_request_domain_and_scope_basis(self):
        reduced = deepcopy(self.old)
        reduced['events'].pop('edit')
        edited = sorted(key for key in reduced['rows'] if key.endswith('.edit'))
        for key in edited:
            reduced['rows'].pop(key)
        for adding in (True, False):
            old, new = (reduced, deepcopy(self.current)) if adding else (self.old, deepcopy(reduced))
            new['previous'] = previous_basis(seal(old))
            impact = build_contract.compare(old, new)
            mode, groups, retired = self.check_groups(new, impact)
            self.assertEqual((mode, retired), ('review_scope', [] if adding else edited))
            self.assertEqual(impact['direct'], edited if adding else [])
            self.assertNotIn('untouched', groups.values())
            with self.assertRaisesRegex(ValueError, '复核范围'):
                self.check_groups(new, dict(impact, scope_changes=['duties']))
            with self.assertRaises(ValueError):
                self.check_groups(new, dict(impact, mode='delta', scope_changes=[]))
        changed = dict(self.current, inside='扩大核对范围')
        with self.assertRaisesRegex(ValueError, '复核范围'):
            self.check_groups(changed, self.delta)
        incomplete = deepcopy(self.current)
        for key in ('rows', 'scope', 'impact_bound'):
            incomplete['previous'].pop(key)
        mode, groups, _ = self.check_groups(incomplete, self.delta)
        self.assertEqual((mode, set(groups.values())), ('review_all', {'review_all'}))
        # Real unchanged builds must carry the stronger basis through to tasks.
        result = tasks(self.next_build, self.accepted, self.owners)
        self.assertEqual((result['impact_mode'], {x['impact'] for x in result['tasks']}), ('delta',{'untouched'}))

    def test_legacy_full_review(self):
        legacy = seal({k:v for k,v in self.current.items() if k not in ('previous','impact_sha256')})
        folder = self.root / 'legacy'
        (folder / 'proof').mkdir(parents=True)
        for path in ('model.json', 'proof/model.lock.json'):
            (folder / path).write_bytes((self.next_build / path).read_bytes())
        save(folder / 'contract.json', legacy)
        save(folder / 'impact.json', {'untouched': sorted(legacy['rows'])})
        data = tasks(folder, self.accepted, self.owners)
        self.assertEqual(data['impact_mode'], 'review_all')
        self.assertIsNone(data['impact_sha256'])
        self.assertEqual({t['impact'] for t in data['tasks']}, {'review_all'})
        page = guide(data, legacy)
        self.assertIn('全量复核', page)
        (folder / 'tasks.md').write_text(page, encoding='utf8')
        impact = build_contract.compare(legacy, self.current)
        self.assertEqual((impact['mode'], impact['untouched']), ('review_scope', []))
        self.assertIn('previous_impact', impact['scope_changes'])


if __name__ == '__main__':
    if '--out' in sys.argv:
        index = sys.argv.index('--out')
        OUT = Path(sys.argv.pop(index+1)).resolve()
        sys.argv.pop(index)
    unittest.main()
