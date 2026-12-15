"""Offline teaching fixtures. Set TYPESCRIPT_JS to a reviewed local typescript.js for the mapper test."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / 'spec-first-fsm/scripts'
sys.path.insert(0, str(SCRIPTS))
from contrast import sha
from runtime_link import bind


class TeachingFiles(unittest.TestCase):
    def setUp(self):
        work = REPO / 'work/study13/js-binding'
        work.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'demo'

    def write(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf8')
        return path


class CoveragePathTests(TeachingFiles):
    """Synthetic build and empty checkpoints isolate file selection from range matching."""

    def setUp(self):
        super().setUp()
        self.record = dict(issues=[], inputs={}, outputs={})
        self.static = dict(mapper=sha(SCRIPTS / 'source_flow.mjs'), files={}, nodes={})
        code = "import {pick} from './item.mjs'; export function run(){return pick()}"
        for directory in ('a', 'b'):
            entry = directory + '/app.mjs'
            item = directory + '/item.mjs'
            src = directory + '/source.mjs'
            for name, body in [(src, code), (entry, code), (item, f"export function pick(){{return '{directory}'}}")]:
                file_hash = sha(self.write(name, body))
                self.static['files'][name] = dict(hash=file_hash, exports={})
                table = self.record['inputs' if name == src else 'outputs']
                table[name] = dict(sha256=file_hash)
            self.record['outputs'][entry].update(entry=src, imports=[item])
        self.outside = self.write('../copy.mjs', code).resolve()
        self.sample = dict(collector=sha(SCRIPTS / 'local_coverage.mjs'), records=[],
                           file=str(self.root / 'b/app.mjs'), sha256=sha(self.outside))

    def check_binding(self):
        return bind(self.root, self.record, self.static, self.sample)

    def test_identical_bytes_have_distinct_relative_imports(self):
        result = self.check_binding()
        self.assertEqual((result['output'], result['source']), ('b/app.mjs', 'b/source.mjs'))

    def test_no_fallback_to_identical_bytes(self):
        del self.record['outputs']['b/app.mjs']['entry']
        for path in (self.sample['file'], str(self.outside), 'a/app.mjs', '', None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.sample['file'] = path
                self.check_binding()
        del self.sample['file']
        with self.assertRaises(ValueError):
            self.check_binding()

    def test_digest_checks_still_apply(self):
        self.sample['sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            self.check_binding()
        self.sample['sha256'] = sha(self.outside)
        self.write('b/app.mjs', 'export function changed(){}')
        with self.assertRaises(ValueError):
            self.check_binding()


@unittest.skipUnless(os.environ.get('TYPESCRIPT_JS'), 'set TYPESCRIPT_JS to a local typescript.js')
class CallbackTests(TeachingFiles):
    def test_replaceable_defaults_and_fixed_references(self):
        self.write('helpers.ts', 'export const helper = () => 2')
        self.write('callbacks.ts', """
            import * as helpers from './helpers'
            const fallback = () => 1
            export function param(cb = fallback) { return cb() }
            export function arrow(cb = () => 1) { return cb() }
            export function destructured({cb = fallback} = {}) { return cb() }
            export function alias(cb = fallback) { const fn = cb; return fn() }
            const box = {cb: fallback}
            export function property() { const fn = box.cb; return fn() }
            const fixed = fallback
            export function direct() { return fixed() }
            const imported = helpers.helper
            export function throughModule() { return imported() }
        """)
        out = self.root / 'map.json'
        result = subprocess.run(['node', SCRIPTS / 'source_flow.mjs', os.environ['TYPESCRIPT_JS'],
                                 self.root, out, 'callbacks.ts', 'helpers.ts'], capture_output=True)
        self.assertTrue(out.is_file(), result.stderr)
        data = json.loads(out.read_bytes())
        exports = data['files']['callbacks.ts']['exports']
        for name in ('param', 'arrow', 'destructured', 'alias', 'property'):
            with self.subTest(name=name):
                point = exports[name]
                node = data['nodes'][point['target']]
                self.assertEqual(point['status'], 'partial')
                self.assertIsNone(node['calls'][0]['target'])
                self.assertEqual(node['calls'][0]['resolution'], 'unresolved')
                self.assertIn('unresolved-call', [item['why'] for item in node['issues']])
        for name, target in [('direct', 'fallback'), ('throughModule', 'helper')]:
            with self.subTest(name=name):
                fixed = exports[name]
                call = data['nodes'][fixed['target']]['calls'][0]
                self.assertEqual(fixed['status'], 'static-only')
                self.assertEqual(call['resolution'], 'symbol')
                self.assertEqual(data['nodes'][call['target']]['name'], target)
        self.assertEqual(result.returncode, 3, result.stderr)


@unittest.skipUnless(os.environ.get('TYPESCRIPT_JS'), 'set TYPESCRIPT_JS to a local typescript.js')
class BindingReviewTests(TeachingFiles):
    def analyse(self, names, code):
        out = self.root / 'review.json'
        result = subprocess.run(['node', SCRIPTS / 'source_flow.mjs', os.environ['TYPESCRIPT_JS'],
                                 self.root, out, *names], capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(out.read_bytes())

    def test_reassigned_declaration(self):
        demo = self.write('replace.mjs', """
            function first() { return 1 }
            function second() { return 2 }
            export function run() { return first() }
            export function replace() { first = second }
            export function untouched() { function first() { return 3 }; return first() }
        """)
        driver = """const m = await import(process.argv[1])
                    const before = m.run()
                    m.replace()
                    console.log(JSON.stringify([before, m.run(), m.untouched()]))"""
        result = subprocess.check_output(['node', '--input-type=module', '-e', driver, demo.as_uri()])
        self.assertEqual(json.loads(result), [1, 2, 3])
        data = self.analyse([demo.name], 3)
        exports = data['files'][demo.name]['exports']
        run = exports['run']
        call = data['nodes'][run['target']]['calls'][0]
        self.assertEqual(run['status'], 'partial')
        self.assertEqual((call['target'], call['resolution']), (None, 'unresolved'))
        changed = [n for n in data['nodes'].values() if n.get('reassignments')]
        self.assertEqual([(n['name'], n['reassignments'][0]['line']) for n in changed], [('first', 5)])
        self.assertEqual(exports['untouched']['status'], 'static-only')

    def test_initialization_and_invocation_are_separate(self):
        self.write('init.mjs', """
            const state = {}
            function init(cb = () => 1) { state.value = cb() }
            init()
            export function run() { return state.value }
        """)
        self.write('consumer.mjs', "import './init.mjs'; export function idle() { return 0 }")
        self.write('clean.mjs', 'function ready() {} ready(); export function safe() { return 0 }')
        data = self.analyse(['init.mjs', 'consumer.mjs', 'clean.mjs'], 3)
        init = next(k for k, n in data['nodes'].items() if n['name'] == 'init')
        self.assertEqual(data['nodes'][init]['issues'][0]['why'], 'unresolved-call')
        for file, name in [('init.mjs', 'run'), ('consumer.mjs', 'idle')]:
            point = data['files'][file]['exports'][name]
            self.assertEqual(point['status'], 'partial')
            self.assertEqual(point['initialization'], dict(functions=[init], review=[init]))
            self.assertEqual(point['functions'], [point['target']])
            self.assertEqual(point['review'], [])
        self.assertEqual(data['files']['clean.mjs']['exports']['safe']['status'], 'static-only')

    def test_reexport_requires_verified_modules_on_each_side(self):
        record = dict(issues=[], inputs={}, outputs={})
        for side, directory in [('inputs', 'src'), ('outputs', 'dist')]:
            for name, code in [
                ('index', "export {run} from './inner.mjs'"),
                ('inner', "import {pick} from './item.mjs'; export function run() { return pick() }"),
                ('item', 'export function pick() { return 1 }'),
            ]:
                path = f'{directory}/{name}.mjs'
                record[side][path] = dict(sha256=sha(self.write(path, code)))
        artifact = 'dist/index.mjs'
        record['outputs'][artifact]['entry'] = 'src/index.mjs'
        self.write('extra.mjs', 'export function unrelated() {}')
        static = self.analyse([*record['inputs'], *record['outputs'], 'extra.mjs'], 0)
        sample = dict(collector=sha(SCRIPTS / 'local_coverage.mjs'), file=str(self.root / artifact),
                      sha256=sha(self.root / artifact), records=[])
        result = bind(self.root, record, static, sample)['public']['run']
        self.assertEqual((result['source']['file'], result['bundle']['file']), ('src/inner.mjs', 'dist/inner.mjs'))
        for side, other, directory in [('inputs', 'outputs', 'src'), ('outputs', 'inputs', 'dist')]:
            for name in ('inner', 'item'):
                path = f'{directory}/{name}.mjs'
                row = record[side].pop(path)
                with self.subTest(missing=path), self.assertRaisesRegex(ValueError, side):
                    bind(self.root, record, static, sample)
                record[other][path] = row
                with self.subTest(wrong_side=path), self.assertRaisesRegex(ValueError, side):
                    bind(self.root, record, static, sample)
                record[side][path] = record[other].pop(path)
            point = static['files'][f'{directory}/index.mjs']['exports']['run']
            point['modules'].remove(f'{directory}/inner.mjs')
            with self.assertRaisesRegex(ValueError, '重导出'):
                bind(self.root, record, static, sample)
            point['modules'].append(f'{directory}/inner.mjs')


if __name__ == '__main__':
    unittest.main()
