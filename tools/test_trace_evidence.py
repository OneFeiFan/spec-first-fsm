"""Exercise a two-action teaching object once. No bundler, project or network.
Set TYPESCRIPT_JS to the local, reviewed compiler file used by js_paths.mjs.
--out NEW retains the demo. --existing DIR reuses its archive for focused checks.
"""
from copy import deepcopy
from itertools import product
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'
sys.path.insert(0, str(SCRIPTS))
from compare_calls import report
from contrast import sha
from spec_only import digest
from trace_impact import impact, plan_digest, read

OUT = EXISTING = None
BOX = """import {add} from './step.mjs'
export default class Box {
  constructor() { this.count = 0 }
  put(n) { this.count = add(this.count, n); return this.count }
  read() { return this.count }
}
"""
STEP = 'export function add(a, b) { return a + b }\n'


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


def examples(n, field):
    # Independent expectation: one addition per a, read-only b. b's return is outside the contract.
    rows = []
    for depth in range(3):
        for seq in product('ab', repeat=depth):
            steps = []
            for i, a in enumerate(seq):
                total = n * seq[:i+1].count('a')
                row = dict(action=a, value=total)
                if a == 'a':
                    row['return'] = total
                steps.append(row)
            rows.append({field:list(seq), 'initial':{'value':0}, 'steps':steps})
    return rows


def fixture(folder):
    root = folder / 'local'
    archive = folder / 'archive'
    archive.mkdir()
    plan = dict(export='default', setup=[], depth=2, observations={'value':'count'},
                actions={'a':dict(call='put',args=[1]), 'b':dict(call='read',args=[])})
    save(archive/'plan.json', plan)
    save(archive/'expected.json', examples(1, 'input'))
    # A hand-written teaching manifest linking source and unchanged output copies.
    bundle = dict(format=1, builder='teaching copies', generator='synthetic test fixture',
                  inputs={}, outputs={}, issues=[])
    for sub, group in [('src','inputs'), ('dist','outputs')]:
        (root/sub).mkdir(parents=True)
        for file, code in [('box.mjs', BOX), ('step.mjs', STEP)]:
            name = sub+'/'+file
            (root/name).write_text(code, encoding='utf8')
            node = dict(sha256=sha(root/name), imports=[sub+'/step.mjs'] if file == 'box.mjs' else [])
            if sub == 'dist':
                node['inputs'] = ['src/'+file]
                if file == 'box.mjs':
                    node['entry'] = 'src/box.mjs'
            bundle[group][name] = node
    save(root/'bundle.json', bundle)
    entry = root/'dist/box.mjs'
    env = {k:v for k,v in os.environ.items() if k not in ('NODE_OPTIONS','NODE_PATH')}
    parser = subprocess.run(['node', SCRIPTS/'js_paths.mjs', os.environ['TYPESCRIPT_JS'],
                            archive/'paths.json', root/'src/box.mjs', entry], env=env)
    if parser.returncode not in (0,3):
        parser.check_returncode()
    subprocess.run(['node', SCRIPTS/'observe_calls.mjs', entry, archive/'plan.json',
                    archive/'actual.json', sha(entry)], env=env, check=True)
    result = report(root, archive/'plan.json', archive/'expected.json', archive/'actual.json',
                    archive/'paths.json', ['b'])
    save(archive/'comparison.json', result)
    sample = read(archive/'actual.json')
    identity = result['identity']
    environment = dict(runtime=sample['runtime'], entry=entry.relative_to(root).as_posix(),
                       artifact=sample['sha256'], build=identity['graph'],
                       driver=sample['observer'], collector=identity['static'], comparator=identity['comparer'],
                       oracle='teaching-counter-v1')
    plan['maxSteps'] = plan.pop('depth')
    rules = dict(ignored_returns=['b'], ignore_basis='教学约定只要求读取时计数不变')
    previous = dict(protocol=plan, assertions=dict(rules=rules, cases=examples(1,'sequence')),
                    environment=environment, independent=True)
    current = deepcopy(previous)
    current['protocol']['actions']['a']['args'] = [2]
    current['assertions']['cases'] = examples(2,'sequence')
    receipt = dict(plan=plan_digest(previous), result=result['seal'],
                   passed=[row['sequence'] for row in previous['assertions']['cases']])
    save(folder/'previous.json', previous)
    save(folder/'current.json', current)
    save(folder/'receipt.json', receipt)


class TraceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = EXISTING or OUT
        if not cls.folder:
            temp = tempfile.TemporaryDirectory()
            cls.addClassCleanup(temp.cleanup)
            cls.folder = Path(temp.name)
        elif OUT:
            OUT.mkdir(parents=True, exist_ok=False)
        if not EXISTING:
            fixture(cls.folder)
        cls.archive, cls.root = cls.folder/'archive', cls.folder/'local'
        names = ('previous.json','current.json','receipt.json')
        cls.plans = cls.folder
        cls.previous, cls.current, cls.receipt = [read(cls.folder/f) for f in names]
        if EXISTING and 'entry' not in cls.previous['environment']:
            # Explicitly adapt this teaching fixture only. Keep the original files unchanged.
            temp = tempfile.TemporaryDirectory(dir=cls.folder)
            cls.addClassCleanup(temp.cleanup)
            cls.plans = Path(temp.name)
            sample = read(cls.archive/'actual.json')
            entry = Path(sample['entry']).relative_to(cls.root).as_posix()
            for plan in (cls.previous,cls.current):
                plan['environment']['entry'] = entry
            cls.receipt['plan'] = plan_digest(cls.previous)
            for name, value in zip(names, (cls.previous,cls.current,cls.receipt)):
                save(cls.plans/name, value)

    def check(self, prev=None, curr=None, receipt=None, archive=None):
        return impact(prev or self.previous, curr or self.previous, receipt or self.receipt,
                      archive=archive or self.archive, root=self.root)

    def test_cli_changes(self):
        with tempfile.TemporaryDirectory(dir=self.folder) as temp:
            out = Path(temp)/'changes.json' if EXISTING else self.folder/'changes.json'
            subprocess.run([sys.executable,'-I','-B','-X','utf8', SCRIPTS/'trace_impact.py',
                            self.plans/'previous.json', self.plans/'current.json', self.plans/'receipt.json',
                            '--archive', self.archive, '--root', self.root, '--out', out], check=True)
            r = read(out)
        self.assertEqual([x['sequence'] for x in r['reuse']], [[],['b'],['b','b']])
        self.assertEqual(len(r['run']), 4)
        self.assertTrue(all(set(x['because']) == {'commands','expected'} for x in r['run']))
        self.assertEqual(r['archive']['comparison'], sha(self.archive/'comparison.json'))
        actual = read(self.archive/'actual.json')
        for x in r['reuse']:
            row = actual['rows'][x['evidence']['row']]
            self.assertEqual((row['input'], digest(row)), (x['sequence'], x['evidence']['digest']))
        self.assertEqual(r.pop('seal'), digest(r))

    def test_no_archive_no_reuse(self):
        r = impact(self.previous, self.previous, self.receipt)
        self.assertEqual((len(r['run']),r['reuse'],r['prior']), (7,[],None))
        self.assertTrue(all('unverified' in x['because'] for x in r['run']))
        for bad in ['ab', [['a'], ['a']], ['ab'], [[],'a'], [['missing']]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                impact(self.previous, self.previous, dict(self.receipt,passed=bad))

    def test_passed_only_narrows(self):
        r = self.check(receipt=dict(self.receipt, passed=[[],['a','b']]))
        self.assertEqual([x['sequence'] for x in r['reuse']], [[],['a','b']])
        with self.assertRaisesRegex(ValueError, '摘要'):
            self.check(receipt=dict(self.receipt, result='0'*64))

    def test_isolation_and_environment(self):
        for field, value in [('independent',False), ('environment',dict(self.previous['environment'],oracle='new'))]:
            curr = {**self.previous, field:value}
            self.assertEqual(self.check(curr=curr)['reuse'], [])
        prev = deepcopy(self.previous)
        prev['environment']['artifact'] = '0'*64
        with self.assertRaisesRegex(ValueError, '运行环境|旧计划环境'):
            self.check(prev=prev,curr=prev,receipt=dict(self.receipt,plan=plan_digest(prev)))

    def test_entry_identity_and_legacy(self):
        # Derive a temporary two-entry fixture from the existing teaching sample.
        # No new calls or evidence about the alternate entry are manufactured.
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            local = shutil.copytree(self.root,Path(tmp)/'local')
            archive = shutil.copytree(self.archive,Path(tmp)/'archive')
            shutil.copytree(local/'dist',local/'alt')
            (local/'alt/step.mjs').write_text(STEP.replace('+','-'),encoding='utf8')
            bundle = read(local/'bundle.json')
            outputs = bundle['outputs']
            outputs['alt/box.mjs'] = dict(outputs['dist/box.mjs'],imports=['alt/step.mjs'])
            outputs['alt/step.mjs'] = dict(outputs['dist/step.mjs'],sha256=sha(local/'alt/step.mjs'))
            save(local/'bundle.json',bundle)
            sample = read(archive/'actual.json')
            sample['entry'] = str(local/'dist/box.mjs')
            save(archive/'actual.json',sample)
            static = read(archive/'paths.json')
            for item in static['files']:
                item['file'] = str(local/Path(item['file']).relative_to(self.root))
            save(archive/'paths.json',static)
            comparison = report(local, archive/'plan.json', archive/'expected.json',
                                archive/'actual.json', archive/'paths.json', ['b'])
            save(archive/'comparison.json',comparison)
            prev = deepcopy(self.previous)
            prev['environment'].update(build=sha(local/'bundle.json'),collector=sha(archive/'paths.json'))
            switched = deepcopy(prev)
            switched['environment']['entry'] = 'alt/box.mjs'
            receipt = dict(self.receipt,plan=plan_digest(prev),result=comparison['seal'])
            result = impact(prev,switched,receipt,archive=archive,root=local)
            self.assertEqual((result['reuse'],len(result['run'])), ([],7))
            self.assertTrue(all(r['because'] == ['environment'] for r in result['run']))
            with self.assertRaisesRegex(ValueError, '入口'):
                impact(switched,prev,dict(receipt,plan=plan_digest(switched)),archive=archive,root=local)
        legacy = deepcopy(self.previous)
        legacy['environment'].pop('entry')
        for prev, curr, receipt in [(legacy,self.previous,dict(self.receipt,plan=digest(legacy))),
                                   (self.previous,legacy,self.receipt)]:
            result = self.check(prev=prev,curr=curr,receipt=receipt)
            self.assertTrue(result['missing_entry'])
            self.assertEqual(result['reuse'], [])
            self.assertTrue(all('unverified' in r['because'] for r in result['run']))

    def test_number_tokens(self):
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            archive = Path(folder)/'archive'
            shutil.copytree(self.archive, archive)
            for file in ('plan.json','actual.json','expected.json'):
                src = read(self.archive/file)
                if file == 'plan.json':
                    src['actions']['a']['args'] = ['TOKEN']
                elif file == 'actual.json':
                    src['rows'][1]['steps'][0]['return'] = 'TOKEN'
                else:
                    src[0]['initial']['value'] = 'TOKEN'
                (archive/file).write_text(json.dumps(src).replace('"TOKEN"', '-0'), encoding='utf8')
                with self.subTest(file=file), self.assertRaisesRegex(ValueError, '负零'):
                    self.check(archive=archive)
                shutil.copyfile(self.archive/file, archive/file)
            for token in ('-0.0','-0e3','-1e-900','1e900','-Infinity','NaN'):
                path = Path(folder)/'bad.json'
                path.write_text(token,encoding='utf8')
                with self.subTest(token=token), self.assertRaisesRegex(ValueError, '非有限数'):
                    read(path)

    def test_argument_order(self):
        first, second = deepcopy(self.previous), deepcopy(self.previous)
        first['protocol']['actions']['a']['args'] = [{'x':1,'y':2}]
        second['protocol']['actions']['a']['args'] = [{'y':2,'x':1}]
        self.assertEqual(digest(first),digest(second))
        receipt = dict(self.receipt,plan=plan_digest(first))
        result = impact(first,second,receipt)
        self.assertNotEqual(result['previous'],result['current'])
        self.assertEqual([x['sequence'] for x in result['run'] if 'commands' in x['because']],
                         [['a'],['a','a'],['a','b'],['b','a']])
        with self.assertRaisesRegex(ValueError, '旧计划不匹配'):
            self.check(prev=second,receipt=receipt)
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            archive = Path(folder)/'archive'
            shutil.copytree(self.archive, archive)
            plan = read(archive/'plan.json')
            plan['actions'] = second['protocol']['actions']
            save(archive/'plan.json',plan)
            with self.assertRaisesRegex(ValueError, '调用协议不符'):
                self.check(prev=first,receipt=receipt,archive=archive)

    def test_invalid_path_evidence(self):
        for fault in ('input','step','initial','extra','prefix','return'):
            curr = deepcopy(self.current)
            last = curr['assertions']['cases'][-1]
            if fault == 'input':
                last['sequence'] = 'bb'
            if fault == 'step':
                last['steps'].pop(0)
            if fault == 'initial':
                last['initial']['value'] = 1
            if fault == 'extra':
                last['steps'][1]['unseen'] = 1
            if fault == 'prefix':
                last['steps'][0]['value'] = 1
            if fault == 'return':
                last['steps'][0]['return'] = 1
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                self.check(curr=curr)

    def test_changed_archive(self):
        for file in ('actual.json','comparison.json'):
            with self.subTest(file=file), tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                copy = Path(tmp)/'archive'
                shutil.copytree(self.archive, copy)
                payload = read(copy/file)
                receipt = dict(self.receipt)
                if file == 'actual.json':
                    payload['rows'][-1]['steps'].pop()
                else:
                    payload['counts']['a'] += 1
                    payload.pop('seal')
                    payload['seal'] = receipt['result'] = digest(payload)
                save(copy/file, payload)
                with self.assertRaisesRegex(ValueError,'步骤|重现'):
                    self.check(archive=copy, receipt=receipt)

    def test_dependency_identity(self):
        # No writes to the original evidence. The same entry bytes alone cannot validate its dependencies.
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            local = Path(tmp)/'local'
            shutil.copytree(self.root, local)
            (local/'dist/step.mjs').write_text(STEP.replace('+','-'), encoding='utf8')
            sample = read(self.archive/'actual.json')
            sample['entry'] = str(local/'dist/box.mjs')
            archive = Path(tmp)/'archive'
            shutil.copytree(self.archive, archive)
            save(archive/'actual.json',sample)
            with self.assertRaisesRegex(ValueError, '依赖'):
                impact(self.previous, self.previous, self.receipt, root=local, archive=archive)


if __name__ == '__main__':
    for flag in ('--out','--existing'):
        if flag in sys.argv:
            i = sys.argv.index(flag)
            path = Path(sys.argv.pop(i+1)).resolve()
            sys.argv.pop(i)
            if flag == '--out':
                OUT = path
            else:
                EXISTING = path
    if OUT and EXISTING:
        raise SystemExit('请选择新目录或已有教学记录')
    unittest.main()
