"""Regression examples for the boundary between intake and delivery. All synthetic."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]/'spec-first-fsm'
sys.path.insert(0,str(ROOT/'scripts'))
from reply_binding import answers,omitted_notes,previous_pauses,project_scope
from reply_review import make

try:
    import z3
except ImportError:
    z3=None

PAUSE=dict(id='open.file',op='deferred',quote='先不定。')
UNDO=dict(id=PAUSE['id'],op='undo',quote='取消暂缓。')
YES=dict(id=PAUSE['id'],op='picks',choice='yes',quote='同意交存。')


class Reopen(unittest.TestCase):
    def test_no_overwrite_or_negated_release_even_on_import(self):
        for action in [YES,dict(YES,op='other'),PAUSE]+[
                dict(UNDO,quote=q) for q in ('通知用短信','不要撤回暂缓','如果到期就撤销暂缓','撤销上次决定','能撤回暂缓吗')]:
            with self.subTest(action=action),self.assertRaisesRegex(ValueError,'暂缓'):
                project_scope(dict(history=[PAUSE,action]),'我同意使用这份规则')
        for q in ('有问题先核实','没想好','暂缓？','不要暂缓','如果迟到就暂缓','撤销暂缓'):
            with self.subTest(q=q),self.assertRaisesRegex(ValueError,'暂缓'):
                answers([dict(PAUSE,quote=q)])
        for q in ('撤销暂缓。','我取消之前的暂缓。','收回先不定的说法'):
            hist=[PAUSE,dict(UNDO,quote=q),YES]
            self.assertEqual(answers(hist)['picks'][YES['id']]['choice'],'yes')
            project_scope(dict(history=hist),'我同意使用这份规则')

    def test_only_release_a_pause(self):
        for q in ('撤销暂缓','我没说撤回','如果来得及就取消','保持上一条'):
            with self.assertRaises(ValueError):
                answers([YES,dict(UNDO,quote=q)])
        self.assertEqual(answers([YES,dict(UNDO,quote='撤销上一条')]),answers([]))

    def test_archive_can_not_substitute_a_hold_with_a_free_sentence(self):
        held=dict(id='h',turn='opening',quote='暂缓',kind='defer',statement='先放一放',topic='burn')
        for q in ('不要撤回','通知用短信','如果有时间就撤回暂缓'):
            new=dict(id='n',turn='q',quote=q,kind='withdraw',statement='撤回',replaces=['h'],topic='burn')
            with self.assertRaisesRegex(ValueError,'暂缓'):
                make(dict(id='heat',opening='暂缓',turns=[dict(id='q',question='要补充吗？',reply=q)]),
                     dict(claims=[held,new],questions=[]))

    def test_partial_approval_cannot_become_whole(self):
        for q in ('同意吗','我确认收到审阅页','只同意第一条','对方说同意','如果评审通过，再签字',
                  '确认收到','同意这份规则，但周末再定','未批准','批准研发，先不发布','不想采纳'):
            with self.subTest(q=q),self.assertRaisesRegex(ValueError,'整份'):
                project_scope(dict(history=[]),q)
        for q in ('正式采纳这份规则。','我同意按整份方案开发','批准这份审阅材料','确认冻结这版规范'):
            project_scope(dict(history=[]),q)

    def test_old_pending_notes_are_not_just_background(self):
        text='另外需要一份共同签字的记录。'
        m=dict(data=dict(turns=[dict(id='a',reply=text),dict(id='b',reply=text)]),
               claims=[dict(turn='a',kind='context'),dict(turn='b',kind='stated')])
        self.assertEqual(omitted_notes(m,[text]),[text])
        review=dict(history=[],revision=dict(quotes=[text]),reply_bundle=dict(review=m))
        with self.assertRaisesRegex(ValueError,'旧意见'):
            project_scope(review,'同意')
        m['claims'][0]['kind']='stated'
        self.assertEqual(omitted_notes(m,[text]),[])

    def test_legacy_revision_must_carry_unreleased_pauses(self):
        prior=dict(history=[],revision=dict(previous='a',old_decisions_for_review=[PAUSE]))
        with self.assertRaisesRegex(ValueError,'移交'):
            project_scope(prior,'同意')
        prior['history']=[dict(PAUSE,from_round='a')]
        previous_pauses(prior)
        with self.assertRaisesRegex(ValueError,'暂缓'):
            project_scope(prior,'同意')
        prior['history'].append(UNDO)
        project_scope(prior,'同意')


@unittest.skipUnless(z3,'请在 Z3 环境验证问答')
class Revision(unittest.TestCase):
    def test_two_revision_renaming_and_specific_release(self):
        from discover import main,verify
        b=dict(name='演练',version='A',inside='单笔',outside='线下',initial='open',states=dict(open='未交',done='已交'),
               sources=dict(u=dict(kind='user',text='能否交存')),rules=[],obligations=[],effects={},
               events=dict(file=dict(action='交存',question='允许交存吗？',outcomes=dict(
                    yes=dict(text='收件',to='done',at=['open']),deny=dict(text='拒收',to='=')))))
        with TemporaryDirectory() as d:
            root=Path(d)
            def go(k,*cmd):
                p=root/k
                with redirect_stdout(StringIO()),patch.object(sys,'argv',['discover.py',*map(str,cmd),'--out',str(p)]):
                    self.assertEqual(main(),0)
                return verify(p)
            def source():
                f=root/(b['version']+'.json')
                f.write_text(json.dumps(b),'utf8')
                return f
            go('r0',source())
            go('r1','--prev',root/'r0','--defer','open.file','--quote','先不定。')
            b['version']='B'
            a=go('r2',source(),'--revision-of',root/'r1')
            self.assertEqual(a['result']['deferred'],['open.file'])
            b['version']='C'
            b['events']['send']=b['events'].pop('file')
            r=go('r3',source(),'--revision-of',root/'r2')
            self.assertEqual(r['result']['held_outside'],['open.file'])
            self.assertIn('核对暂缓',(root/'r3/next.md').read_text('utf8'))
            with self.assertRaisesRegex(ValueError,'暂缓'):
                go('wrong','--prev',root/'r3','--undo','open.file','--quote','不要撤回暂缓')
            self.assertFalse((root/'wrong').exists())
            t=go('r4','--prev',root/'r3','--undo','open.file','--quote','我撤销暂缓。')
            previous_pauses(t)
            self.assertEqual((t['answers']['deferred'],t['result']['questions'][0]['id']),({},'open.send'))


if __name__=='__main__':
    unittest.main(verbosity=2)
