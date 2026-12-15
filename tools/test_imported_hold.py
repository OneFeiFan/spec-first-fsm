"""Exercise imported deferrals through the public CLIs. All inputs are synthetic."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'spec-first-fsm' / 'scripts'
HELD = '允许到馆取件吗？'
OTHER = '允许邮寄取件吗？'


def cli(name, *args):
    return subprocess.run(
        [sys.executable, '-I', '-B', '-X', 'utf8', str(SCRIPTS / name), *map(str, args)],
        capture_output=True, encoding='utf-8', check=False)


def save(folder, filename, data):
    path = folder / filename
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def event(action, question):
    return dict(action=action, question=question, outcomes=dict(
        yes=dict(text='交付档案副本', to='done', at=['open']),
        deny=dict(text='不予办理', to='=')))


class ImportedHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)

    def ok(self, name, *args):
        result = cli(name, *args)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def begin(self, topic='open.file', *, must_finish=False):
        root = self.root / self._testMethodName
        root.mkdir()
        opening = '讨论同一笔档案副本申请。'
        pause = '到馆取件这件事先不定。'
        raw = save(root, 'raw.json', dict(
            id='copy', opening=opening, turns=[dict(id='t', question=HELD, reply=pause)]))
        notes = save(root, 'notes.json', dict(questions=[], claims=[
            dict(id='base', turn='opening', quote=opening, kind='context',
                 topic='background', statement=opening),
            dict(id='hold', turn='t', quote=pause, kind='defer', topic=topic, statement=pause)]))
        self.ok('reply_review.py', raw, '--annotate', notes, '--out', root / 'answers')
        review = root / 'answers' / 'review.json'
        sources = dict(base=dict(kind='user', text=opening))
        obligations = []
        if must_finish:
            sources['deliver'] = dict(kind='contract', text='必须至少有一种方式能完成交付。')
            obligations.append(dict(kind='reach', value='done', source='deliver'))
        brief = save(root, 'brief.json', dict(
            name='档案副本演练', version='1', inside='单笔申请', outside='重试',
            initial='open', states=dict(open='尚未交付', done='已交付'),
            events=dict(file=event('到馆取件', HELD), send=event('邮寄取件', OTHER)),
            effects={}, rules=[], sources=sources, obligations=obligations))
        links = root / 'links.json'
        self.ok('reply_binding.py', brief, review, links)
        initial = [brief, '--replies', review, '--bindings', links]
        self.ok('discover.py', *initial, '--out', root / 'first')
        return root, initial

    def blocked(self, root, output, *args):
        target = root / output
        result = cli('discover.py', *args, '--out', target)
        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        self.assertFalse((target / 'round.json').exists(), '不能据被拦下的指令生成可接续的决定')

    def paused(self, folder):
        text = (folder / 'next.md').read_text(encoding='utf-8')
        self.assertNotIn(HELD, text)
        self.assertNotIn(OTHER, text)
        self.assertRegex(text, '暂缓|暂时保留|稍后决定|暂停')

    def test_ask_only_independent_question_then_stop(self):
        root, initial = self.begin()
        text = (root / 'first' / 'next.md').read_text(encoding='utf-8')
        self.assertIn(OTHER, text)
        self.assertNotIn(HELD, text)
        self.blocked(root, 'focus', *initial, '--focus', 'open.file')
        self.blocked(root, 'pick', '--prev', root / 'first', '--choose', 'open.file=yes',
                     '--quote', '允许到馆取件。')
        self.ok('discover.py', '--prev', root / 'first', '--choose', 'open.send=deny',
                '--quote', '不允许邮寄取件。', '--out', root / 'next')
        self.paused(root / 'next')

    def test_unlinked_topic_needs_review_before_asking(self):
        root, initial = self.begin(topic='collection-policy')
        self.paused(root / 'first')
        self.blocked(root, 'focus', *initial, '--focus', 'open.file')
        self.blocked(root, 'pick', '--prev', root / 'first', '--choose', 'open.file=yes',
                     '--quote', '允许到馆取件。')

    def test_reachability_would_force_the_held_choice(self):
        # Without the extra requirement, all four permission pairs are possible.
        # With it, rejecting delivery by mail entails permission for in-person pickup.
        root, initial = self.begin(must_finish=True)
        self.paused(root / 'first')
        self.blocked(root, 'focus', *initial, '--focus', 'open.send')
        self.blocked(root, 'pick', '--prev', root / 'first', '--choose', 'open.send=deny',
                     '--quote', '不允许邮寄取件。')


if __name__ == '__main__':
    unittest.main(verbosity=2)
