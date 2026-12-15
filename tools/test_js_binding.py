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


if __name__ == '__main__':
    unittest.main()
