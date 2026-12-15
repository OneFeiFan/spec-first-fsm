"""A versioned one-question review over a fixed finite candidate report. No policy adoption."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read, sha
from premises import Budget, Limit
from question_cost import select
from question_sources import translate, scene, page
from reply_review import CUES, _explicit_hold, normalize, tentative_quote
from scoped_rules import load_report
from spec_only import digest, keys, label, require


def version(work=None):
    here = Path(__file__).resolve().parent
    names = ('interview', 'question_sources', 'question_cost', 'scoped_rules',
             'attribute_explore', 'learn_rules', 'reply_review', 'finite_rules', 'premises',
             'spec_only', 'contrast')
    if work and work['target'] == 'memory_behavior':
        from memory_questions import LEARNER
        names += ('memory_questions', *LEARNER)
    if work and work['target'] == 'balance':
        names += ('balance_rules',)
    if work and work['target'] == 'permissions':
        from permission_session import SOURCES
        names += ('permission_session',*SOURCES)
        if work.get('general'):
            names += ('permission_families',)
    if work and 'lookups' in work:
        names += ('missing_strategy',)
    return {k: sha(here / (k + '.py')) for k in names}


def _write_seal(record):
    record['seal'] = digest(record)
    return record


def _remaining(work, identifiers, parked):
    table = work['model']
    require(set(identifiers) <= table['worlds'].keys(), '候选超出原范围')
    require(parked <= table['questions'].keys(), '暂缓的问题无去向')
    selected = set(identifiers)
    questions = {}
    for q, row in table['questions'].items():
        item = dict(row, replies={w: row['replies'][w] for w in identifiers})
        if 'one_per' in item:
            item['one_per'] = {w: row['one_per'][w] for w in identifiers}
        if q in parked:
            item['deferred'] = True
        if 'domains' in item:
            item['domains'] = [sorted(left) for group in item['domains'] if (left := selected.intersection(group))]
        questions[q] = item
    return dict(table, worlds={k: table['worlds'][k] for k in identifiers}, questions=questions)


def _skip_filler(plan, model, work, report, room, b):
    """A cheap check can halve the fillings but leave every relevant possibility alive."""
    if plan['mode'] != 'greedy' or not plan['next'] or work['target'] != 'current_case':
        return
    origins = work['origins']
    plan['uninformative'] = []
    for rank in plan['ranking']:
        if not rank['cut'] or (room is not None and rank['cost'] > room):
            continue
        q = rank['id']
        item = work['scenes'][q]
        if item['kind'] in ('record', 'fact'):
            groups, whole = {}, set()
            row = model['questions'][q]
            for w, decision in model['worlds'].items():
                data = origins[w]
                facts = report['contexts'][data['case']]
                b.check(1 + len(facts) + len(data['historical']))
                # Keep other replies jointly correlated. Remove only this bit.
                key = (data['behavior'], decision,
                       tuple(k for k in facts if item['kind'] != 'fact' or k != item['field']),
                       tuple(sorted((k, v) for k, v in data['historical'].items() if k != q)))
                whole.add(key)
                groups.setdefault(row['replies'][w][0], set()).add(key)
            if all(v == whole for v in groups.values()):
                plan['uninformative'].append(q)
                continue
        plan['next'] = q
        return
    plan.update(next=None, status='blocked', reason='剩余问题的所有回复都只会减少无关填法')


def _prepare(m, report, dossier, b, *, reuse=None):
    try:
        return _plan(m, report, dossier, b, reuse=reuse)
    except (Limit, RecursionError) as ex:
        dossier.pop('result', None)
        dossier.update(status='unknown', shown=None,
                       plan=dict(next=None, status='unknown', reason=str(ex) or '选题超限'))
        return _write_seal(dossier)


def repeats(prompt,history):
    """A new ID or a simulation banner cannot distinguish two identical requests."""
    def wording(p):
        return normalize(p['situation']+p['ask']).casefold()
    return any(wording(e['prompt'])==wording(prompt) for e in history)


def _plan(m, report, dossier, b, *, reuse=None):
    """An exact answer follows an existing branch. Replan only when the task changes."""
    if dossier['work']['target']=='permissions':
        if dossier['work'].get('general'):
            from permission_families import plan as joint_plan
        else:
            from permission_session import plan as joint_plan
        joint_plan(report,dossier,b,repeats)
        return _write_seal(dossier)
    model = _remaining(dossier['work'], dossier['left'], set(dossier['deferred']))
    budget = dossier['max_cost']
    room = None if budget is None else budget - dossier['spent']
    lookups = dossier['work'].get('lookups')
    missed = {e['question'] for e in dossier['history'] if e['effect']=='missing'}
    if lookups:
        for q in missed:
            del model['questions'][q]
    if reuse:
        policy, here = reuse
        node = policy[here]
        require(node['worlds'] == sorted(dossier['left']) and
                (room is None or node['worst_cost'] <= room), '先前策略与实际剩余范围或预算不符')
        status = 'same' if node['next'] is None else 'ask'
        plan = dict(mode='exact', policy=policy, at=here, status=status,
                    next=node['next'], worst_cost=node['worst_cost'])
    else:
        if lookups:
            import missing_strategy
            plan = missing_strategy.select(model,b,fallible=sorted(set(lookups['fallible'])-missed),
                                           failures=lookups['failures']-len(missed),max_cost=room)
        else:
            plan = select(model, b, mode=dossier['mode'], max_cost=room)
        _skip_filler(plan, model, dossier['work'], report, room, b)
        plan.update(at='0' if plan['policy'] else None)
    dossier.update(plan=plan, status=plan['status'], shown=None)
    if lookups:
        plan.update(missed=sorted(missed),remaining_failures=lookups['failures']-len(missed))
    if plan['next']:
        require(plan['next'] not in missed,'不能重复查问已确认无法核实的记录')
        s = scene(m, report, dossier['work'], dossier['left'], plan['next'], b,
                  deferred=dossier['deferred'])
        if s['prompt']['kind'] == 'policy':
            for e in dossier['history']:
                if e['kind'] == 'fact' and e['effect'] == 'filter':
                    lead = '演练中假设' if e['origin'] == 'exercise' else '本轮已核实'
                    s['prompt']['situation'] += lead + '“' + e['label'] + '”。'
        if repeats(s['prompt'], dossier['history']):
            dossier.update(status='blocked',shown=None)
            plan.update(status='blocked',next=None,reason='与前一个问题的场景和问句相同，请核实实际区别')
            return _write_seal(dossier)
        if any(e['origin'] == 'exercise' for e in dossier['history']):
            s['prefix'] = '本轮含模拟答复，结论仅作演练。\n\n'
        if missed:
            s['prefix'] = s.get('prefix','')+'上次未能查到的项目仍保留为未知。\n\n'
        s['text'] = page(s)
        s['cost'] = model['questions'][plan['next']].get('cost', 1)
        dossier['shown'] = s
    if dossier['status'] == 'same':
        outcomes = sorted(set(model['worlds'].values()))
        require(len(outcomes) == 1, '尚未形成一致结论')
        dossier['result'] = outcomes[0]
    b.check()
    return _write_seal(dossier)


def start(m, report, b, *, terms=None, mode='exact', max_cost=None, capacity=2048):
    if report.get('format')=='permission-text-1':
        from permission_session import begin
        work,left=begin(m,report,b,mode,terms,max_cost,capacity)
        parked=[]
    else:
        work=translate(m, report, b, terms=terms, capacity=capacity)
        parked=sorted(k for k,x in work['model']['questions'].items() if x.get('deferred'))
        left=sorted(work['model']['worlds'])
    require('lookups' not in work or mode=='exact','缺档规划只支持 exact 模式')
    data = dict(format='interview-1', report=digest(report), modules=version(work),
                mode=mode, max_cost=max_cost, capacity=capacity, spent=0, work=work,
                deferred=parked,history=[],left=left,parent=None,adopted=False,frozen=False)
    return _prepare(m, report, data, b)


def answer_card(prev):
    require(prev['status'] == 'ask' and prev.get('shown'), '没有待回答的问题')
    return dict(previous=prev['seal'], question=prev['shown']['prompt']['id'],
                shown=prev['shown']['text'], quote='', origin='', meaning='', why='')


def _effect(reply, s):
    """The caller labels meaning after reviewing the full reply. Never infer acceptance."""
    text = reply['quote']
    value = reply['meaning']
    require(reply['origin'] in ('user', 'record', 'exercise', 'reported', 'uncertain'),
            '来源须区分当事人、记录、演练、转述和未确定')
    require(value in ('yes', 'no', 'defer', 'other', 'revise', 'unknown','general'), '答复含义不明')
    require(all(label(reply[k]) for k in ('quote', 'why', 'shown')),
            '请记录实际展示的提问、完整答复和对应理由')
    kind = s['prompt']['kind']
    if ' '.join(reply['shown'].split()) != ' '.join(s['text'].split()):
        return 'review'
    if value=='unknown' and kind in ('fact','record') and reply['origin'] in ('user','record','exercise'):
        if text.strip(' ，,！!。.\t\n') in ('未查到','没查到','查不到','查无记录','无法查证','没有查到','查不到记录'):
            return 'missing'
    if reply['origin'] in ('reported', 'uncertain') or value in ('other', 'revise', 'unknown'):
        return 'review'
    if reply['origin'] == 'record' and kind not in ('fact', 'record'):
        return 'review'
    if value=='general':
        return 'offered' if kind=='policy' and reply['shown']==s['text'] else 'review'
    if (kind=='policy' and ('column' in s['prompt'] or 'scope' in s['prompt']) and value in ('yes','no')
            and reply['shown']==s['text'] and text.strip(' ，,！!。.\t\n')==s['prompt'][value]):
        return 'filter'
    if s['prompt'].get('scope')=='general' and value=='no' and text.strip(' ，,！!。.\t\n')=='有例外':
        return 'filter'
    if re.search(CUES['可能改口'], text) or re.search(
            r'改[成为选用]|换成|重新选|如果|只要|只有|除非|要是|前提|不过|但是|条件是|除外|例外|另[有外]'
            r'|(?<!\d)[12](?!\d).*?(?<!\d)[12](?!\d)', text, re.S):
        return 'review'
    if value == 'defer':
        ref = [dict(turn='turn', quote=text)]
        ok = _explicit_hold({'turn': dict(original=text)}, ref)
        return 'defer' if ok and reply['origin'] != 'record' else 'review'
    if tentative_quote(text, text) or re.search(
            r'(?i)\b(?:unknown|unsure|not sure|n/?a|no record|not found|undecided)\b|'
            r'没(?:有)?(?:相关)?记录|缺少?记录|不记得|忘了|不方便(?:说|答)|无从判断|说不准|'
            r'暂时?不说|先不说|稍后再答|不想(?:回答|选|决定)|资料不全|还没查', text):
        return 'review'
    # Single-digit answers are meaningful only for the numbered options shown.
    plain = text.strip(' ，,！!。.\t\n')
    # A missing record and a recorded negative are different. In a fact
    # lookup, preserve free paraphrases for review instead of guessing.
    if kind in ('fact','record') and plain != s['prompt'][value].strip(' ，,！!。.\t\n'):
        return 'review'
    if plain in (s['prompt']['yes'], s['prompt']['no']) and plain != s['prompt'][value]:
        return 'review'
    if plain.isdecimal():
        if kind in ('fact', 'record') or reply['shown'] != s['text']:
            return 'review'
        if {'1': 'yes', '2': 'no'}.get(plain) != value:
            return 'review'
    if re.search(r'除非|但[是有]|另[有外]|例外|没记|没查|查不到|不知道|不清楚|记不清|没想过', text):
        return 'review'
    return 'filter'


def continue_with(m, report, prev, reply, b):
    require(prev['seal'] == digest({k: v for k, v in prev.items() if k != 'seal'}) and
            prev['modules'] == version(prev['work']) and prev['format'] == 'interview-1' and
            prev['report'] == digest(report) and prev['work']['input'] == digest(m),
            '记录、输入或程序已变化，请保留旧记录并另作修订')
    expected = answer_card(prev)
    keys(reply, 'previous question shown quote origin meaning why')
    require(reply['previous'] == expected['previous'] and reply['question'] == expected['question'] and
            prev['plan']['next'] == expected['question'], '这条答复与上一问或版本不对应')
    s = prev['shown']
    effect = _effect(reply, s)
    mode, plan, key, work = prev['mode'], prev['plan'], reply['question'], prev['work']
    missing_child=None
    if effect=='missing':
        if key in work.get('lookups',{}).get('fallible',[]):
            node=plan['policy'][plan['at']]
            require(node['next']==key,'缺档记录不对应当前提问')
            missing_child=node['missing']
        if missing_child is None:
            effect='review'
    require(not prev['adopted'] and not prev['frozen'] and key not in prev['deferred'],
            '项目结论或暂缓内容不能混入试算')
    joint=work['target']=='permissions'
    if joint:
        import permission_session
        if effect=='filter' and not permission_session.plain(reply,s['prompt']):
            effect='review'
    question = {} if joint else work['model']['questions'][key]
    spent = prev['spent'] + question.get('cost', 1)
    require(prev['max_cost'] is None or spent <= prev['max_cost'], '累计提问代价超出本次限额')
    data = {k: v for k, v in prev.items() if k not in ('seal', 'shown', 'plan')}
    data.update(parent=prev['seal'], spent=spent, history=[*prev['history']])
    event = dict(reply, effect=effect, kind=s['prompt']['kind'], cost=spent - prev['spent'],
                 witnesses=s['witnesses'], prompt=s['prompt'])
    data['history'].append(event)
    if effect=='offered':
        try:
            updated=permission_session.offered(report,prev,event,b) if joint else None
        except (Limit,RecursionError):
            event['effect']='unknown'
            data.update(status='unknown',shown=None,plan=dict(status='unknown',next=None,
                        reason='未能在预算内核对此条通则。已保留原文和所有候选。'))
            return _write_seal(data)
        if updated is not None:
            data['left']=updated
            return _prepare(m,report,data,b)
        effect=event['effect']='review'
    if effect == 'review':
        data.update(status='review', shown=None, plan=None)
        return _write_seal(data)
    reuse = None
    if effect == 'defer':
        data['deferred'] = sorted([*data['deferred'], key])
    elif effect == 'missing':
        # Record the attempt, but do not learn a negative, nor any other fact.
        reuse = (plan['policy'],missing_child)
    elif joint:
        if work.get('general'):
            from permission_families import condition
            condition(data,event,plan)
        else:
            permission_session.condition(report,data,event)
    else:
        value = reply['meaning']
        event['label'] = s['prompt'][value]
        data['left'] = [k for k in prev['left'] if value in question['replies'][k]]
        require(0 < len(data['left']) < len(prev['left']), '当前答复不能安全缩小范围')
        if mode == 'exact':
            node = plan['policy'][plan['at']]
            require(node['next'] == key and value in node['after'], '原策略无法接续')
            reuse = (plan['policy'], node['after'][value])
    return _prepare(m, report, data, b, reuse=reuse)


def render(m, dossier):
    status = dossier['status']
    if status == 'ask':
        return dossier['shown']['text']
    if status == 'review':
        return ('本次没有根据这条答复删去任何解释。请核对提问、原句、例外或改口范围。'
                '此前的问题和答复都已保留。\n')
    if status == 'unknown':
        return '比较尚未完成。' + dossier['plan']['reason'] + '\n'
    if status == 'blocked':
        if dossier['plan'].get('reason') and dossier['work']['target']=='permissions':
            return dossier['plan']['reason']+'\n'
        return ('按现有材料和可问范围，无法保证把重要的分歧问清。'
                '请核对是否缺少可查记录、共同经过或办理方式，保留暂缓内容。\n')
    prefix = ('这轮包含模拟答复。' if any(e['origin'] == 'exercise' for e in dossier['history']) else '')
    if any(e['effect']=='missing' for e in dossier['history']):
        prefix += '此前缺少的记录仍未查到。'
    if dossier['work']['target']=='permissions':
        line='按这次的字面假设，所有列出的现场都只剩一套许可。还没有判断先后、等待或动作结果。'
    elif 'attributes' in m:
        line = '关于这一次，各候选给出的结果一致。' + m['ask'][dossier['result']] + '。'
    elif dossier['work']['target'] == 'balance':
        line = '只按所列字段相等分组、按阶段统一计入，组内一份抵一份时，剩余办法给出的总缺口相同。未判断明细、先后或额度。'
    elif dossier['work']['target'] == 'memory_behavior':
        size = dossier['work']['examined_size']
        line = f'按当前起点、动作和可读字段，记忆状态最多为 {size} 个时，剩余解释的可见办理结果一致。'
    else:
        line = '在当前样例、动作和字段范围内，剩余解释对能走到的办理结果没有分歧。'
    return prefix + line + '还需核实范围和原话，尚未采纳。' + (
        '暂缓项仍保留。' if dossier['deferred'] else '') + '\n'


def reword(prev, revised):
    """Prepare the exact question before showing it. Keep model IDs and calculation fixed."""
    keys(revised, 'previous question situation ask yes no why')
    expected = answer_card(prev)
    require(revised['previous'] == expected['previous'] and revised['question'] == expected['question']
            and all(label(v) for v in revised.values()) and revised['yes'] != revised['no'],
            '需要同一问的两种后果、完整提问和改写理由')
    require(all(revised[k] == prev['shown']['prompt'][k] for k in ('yes', 'no')),
            '润色只能改场景和问句，不能改动或交换两种后果')
    require(prev['seal'] == digest({k: v for k, v in prev.items() if k != 'seal'}) and
            prev['modules'] == version(prev['work']), '原问或程序已变')
    s = prev['shown']
    require(not prev['work'].get('general'),'整组规定与例外须保留原有范围，不可替换通则措辞')
    require(s['prompt']['kind'] in ('policy', 'permission'), '核实记录时保留原句和两个对应字段')
    require(len(re.findall('[？?]', revised['ask'])) == 1 and not any(
        re.search('[？?\n]', revised[k]) for k in ('situation', 'yes', 'no')), '请只展示一件事')
    p = dict(s['prompt'], **{k: revised[k] for k in ['situation', 'ask', 'yes', 'no']})
    require(not repeats(p,prev['history']),'润色后与先前问题相同，请保留两种情境的区别')
    visible = dict(s, prompt=p, reworded=dict(why=revised['why'], prior=s['text']))
    visible['text'] = page(visible)
    record = {k: v for k, v in prev.items() if k != 'seal'}
    record.update(parent=prev['seal'], shown=visible)
    return _write_seal(record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--prev', type=Path)
    parser.add_argument('--answer', type=Path)
    parser.add_argument('--wording', type=Path)
    parser.add_argument('--terms', type=Path)
    parser.add_argument('--mode', choices=['greedy', 'exact', 'rules'])
    parser.add_argument('--max-cost', type=int)
    parser.add_argument('--capacity', type=int)
    parser.add_argument('--ms', type=int, default=6000)
    parser.add_argument('--work', type=int, default=600000)
    args = parser.parse_args()
    try:
        m, r = load_report(args.folder)
        b = Budget(args.work, args.ms)
        if args.prev:
            require(bool(args.answer) != bool(args.wording) and all(x is None for x in (
                args.mode, args.terms, args.max_cost, args.capacity)), '接续时沿用旧约定，只登记一次改写或答复')
            old = read(args.prev / 'session.json')
            require(old['report'] == digest(r) and
                    (args.prev / 'next.md').read_text(encoding='utf8') == render(m, old),
                    '上一问、输入或学习结果已经变化')
            current = (continue_with(m, r, old, read(args.answer), b) if args.answer
                       else reword(old, read(args.wording)))
        else:
            require(not args.answer and not args.wording, '请先指定实际问过的上一轮材料')
            current = start(m, r, b, mode=args.mode or 'exact', max_cost=args.max_cost,
                            terms=read(args.terms) if args.terms else None,
                            capacity=2048 if args.capacity is None else args.capacity)
        items = [('session', current)]
        if not args.prev and current['work']['target']!='permissions':
            items.append(('catalog', current['work']['scenes']))
        if current['status'] == 'ask':
            items.append(('reply', answer_card(current)))
        args.out.mkdir(parents=True, exist_ok=False)
        for name, value in items:
            path = args.out / (name + '.json')
            path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
        (args.out / 'next.md').write_text(render(m, current), encoding='utf8')
        if current['work']['target']=='permissions':
            if current['work'].get('general'):
                from permission_families import size
            else:
                from permission_session import size
            remaining=size(current['left'])
        else:
            remaining=len(current['left'])
        print(current['status'], remaining, 'remaining,', current['spent'], 'spent', b.stats())
        return dict(ask=0, same=0, review=1, blocked=1, unknown=3)[current['status']]
    except (Limit, RecursionError) as e:
        print('推演未完，保留材料与答复', e, file=sys.stderr)
        return 3
    except (ValueError, TypeError, AttributeError, KeyError, OSError, IndexError) as e:
        print('材料不完整或范围已变', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
