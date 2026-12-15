"""Learn small, typed two-variable queries with existential joins from incomplete examples."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if __name__ == '__main__' and importlib.util.find_spec('z3') is None:
    py = Path.home() / '.codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe'
    if not py.exists() or py.resolve() == Path(sys.executable).resolve():
        sys.exit('需要安装 z3-solver 的 Python 环境')
    sys.exit(subprocess.call([str(py), '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()), *sys.argv[1:]]))

sys.path.insert(0, str(HERE))
import z3 as z
from contrast import read, sha
from join_language import clauses, explain, ground
from join_observations import parse, Sample, expression
from premises import Budget, Limit
from relation_solver import Context, Domain
from spec_only import digest, require


def _status(data):
    values = {x['status'] for x in data}
    if not values:
        return 'no_examples'
    if 'excluded' in values:
        return 'excluded'
    return 'contingent' if 'contingent' in values else 'robust'


def _point(space, results, group, output):
    """Same fresh relation table, subject 0, one live outcome. Outcome may differ from subject."""
    choices = []
    b = space.ctx.b
    base = group[0]
    for y, present in enumerate(space.live[output]):
        b.check(len(group))
        tests = [results[key][y] != results[base][y] for key in group[1:]]
        choices.append(z.And(present,z.Or(*tests)))
    return space.smallest(z.Or(*choices))


def _truth(space, forms, group, world):
    target = space.m['task']['to']
    stats = []
    for y in range(world['counts'][target]):
        yes, no = [], []
        for key in group:
            ok = ground(forms[key]['rule'],world['facts'],0,y,space.ctx.b)
            (yes if ok else no).append(key)
        if yes and no:
            stats.append(dict(world=world,subject=0,object=y,yes=yes,no=no))
    require(stats,'合取或否定的关系分歧未能重放')
    return stats[0]


def _possible(d, query):
    d.s.push()
    try:
        d.s.add(query)
        return d.ctx.sat(d.s)
    finally:
        d.s.pop()


def _partition(d, forms, candidates):
    """One smallest witness per binary split. Proven equivalence over the declared scope at leaves."""
    target = d.m['task']['to']
    bits = {k:[expression(d,forms[k]['rule'],0,y) for y in d.ar] for k in candidates}
    remaining = [candidates]
    groups, probes = [], []
    while remaining:
        group = remaining.pop()
        d.ctx.b.check()
        world = _point(d,bits,group,target) if len(group)>1 else None
        if world is not None:
            witness = _truth(d,forms,group,world)
            probes.append(witness)
            remaining.extend((witness['no'],witness['yes']))
            continue
        values = bits[group[0]]
        possible = []
        for value in [False,True]:
            cond = z.Or(*(z.And(live,flag==value) for live,flag in zip(d.live[target],values)))
            if _possible(d,cond):
                possible.append(value)
        require(possible,'没有合法对象对时不能判断候选是否恒真或恒假')
        groups.append(dict(members=group,possible=possible))
    return groups, probes


def _study(m,base,ctx,scope,hops,reuse,maximum,r):
    d = Domain(base,scope,ctx)
    if not ctx.sat(d.s):
        return 'infeasible_here'
    if not _possible(d,z.Or(*d.live[m['task']['to']])):
        return 'no_pair'
    pool = clauses(base,ctx.b,hops=hops,reuse=reuse,maximum=maximum)
    if len(pool)*len(m['records'])>4096:
        raise Limit('每轮最多保存 4096 份规则与表的对照，请缩小关系范围')
    forms = {digest(rule):dict(rule=rule,observations={}) for rule in pool}
    for key,row in sorted(m['records'].items()):
        d.s.push()
        try:
            s = Sample(d,row)
            if not ctx.sat(d.s):
                r['invalid' if row['basis']=='given' else 'invalid_assumed'].append(key)
                continue
            for form in forms.values():
                ctx.b.check()
                form['observations'][key] = s.test(form['rule'])
        finally:
            d.s.pop()
    if r['invalid']:
        return 'inconsistent_facts'
    if not pool:
        return 'invalid_assumptions' if r['invalid_assumed'] else 'unlinked'
    r['hypotheses'] = forms
    for form in forms.values():
        results = form['observations']
        given = [v for name,v in results.items() if m['records'][name]['basis']=='given']
        form.update(status='invalid_assumptions' if r['invalid_assumed'] else _status(results.values()), given=_status(given))
    given_only, retained = [[k for k,row in forms.items() if row[field]!='excluded'] for field in ('given','status')]
    if r['invalid_assumed']:
        r.update(given_only=given_only)
        return 'invalid_assumptions'
    r.update(given_only=given_only,candidates=retained,
             excluded_by_assumptions=[k for k in given_only if k not in retained])
    if not retained:
        return 'assumption_conflict' if given_only else 'no_fit'
    groups, probes = _partition(d,forms,retained)
    r.update(classes=groups,probes=probes)
    for witness in probes:
        # At the root all candidates vote. Below it the split is local to a subgroup.
        cohort = set(witness['yes']) | set(witness['no'])
        witness['classes'] = {}
        for field in ('yes','no'):
            part = set(witness[field])
            ids = [i for i,g in enumerate(groups) if set(g['members'])<=part]
            require({x for i in ids for x in groups[i]['members']}==part,'等价类不可拆分')
            witness['classes'][field] = ids
        witness['all_candidates'] = cohort==set(retained)
    if probes:
        return 'ask'
    if len(groups[0]['possible'])==1:
        return 'constant'
    return 'same_here'


def solve(m,b,*,scope=2,hops=2,reuse=False,maximum=128,review=None):
    ctx = Context(b)
    require(type(hops) is int and 1<=hops<=6 and type(maximum) is int and 1<=maximum<=2048
            and type(reuse) is bool, '请核对路径长度 1 至 6、候选数 1 至 2048 和复用标记')
    base, gate = parse(m,scope,ctx,review)
    if len({row['anchor'] for row in m['records'].values()})<len(m['records']):
        gate['warnings'].append('不同表引用了同一原话。若描述同一现场，请先合并并共用未知事实。')
    r = dict(input=digest(m),review=gate,scope=scope,hops=hops,reuse=reuse,maximum=maximum,
             invalid=[],invalid_assumed=[],adopted=False,frozen=False)
    r['status'] = _study(m,base,ctx,scope,hops,reuse,maximum,r) if gate['probe'] else 'withheld'
    r['solver'] = ctx.stats()
    b.check()
    return r


def _scene(m, w, x, y):
    def label(k,i):
        return m['types'][k] + '甲乙丙丁'[i]
    a,c = (label(m['task'][k],i) for k,i in (('from',x),('to',y)))
    lines = [f"假如只看{a}和{c}，整张假设关系表只有下面这些记录。",'']
    for k,edges in w['facts'].items():
        r = m['links'][k]
        for i,j in edges:
            lines.append(f"- {label(r['from'],i)}的「{r['name']}」包括{label(r['to'],j)}。")
    return lines + (['没有关系记录。'] if len(lines)==2 else [])


def page(m,r):
    if r['status']=='unknown':
        return '未算完，不能断言没有可行规则或分歧。'+r['reason']+'\n'
    notes = [r['review']['reason'], *r['review']['warnings']]
    if r['status']=='withheld':
        return '\n'.join(notes)+'\n'
    lines = ['# 哪些关系要同时成立', '',
             f"每类至多 {r['scope']} 个对象，每条路径至多 {r['hops']} 步。"
             +('关系允许重复。' if r['reuse'] else '一条路径内的同一关系最多用一次。'), '']
    if 'candidates' in r:
        count = f"尝试 {len(r['hypotheses'])} 条规则，只按给定表保留 {len(r['given_only'])} 条"
        if any(x['basis']=='assumed' for x in m['records'].values()):
            count += f"，再加假设表保留 {len(r['candidates'])} 条"
        lines.append(count+'。')
        contingent = sum(r['hypotheses'][k]['status']=='contingent' for k in r['candidates'])
        if contingent:
            lines.append(f"其中 {contingent} 条仅在某些补全下成立。先找原始依据，不能把补出的记录当作事实。")
        if not any(x['basis']=='given' for x in m['records'].values()):
            lines.append('没有给定标签，候选只供尝试。')
    if 'classes' in r:
        lines.append(f"在这些约束和数量范围内区分出 {len(r['classes'])} 种不等价的行为。")
    if r['status']=='ask':
        w = r['probes'][0]
        lines += ['',*_scene(m,w['world'],w['subject'],w['object']),'',
                  '**'+m['task']['ask'].rstrip('。？?')+'？**','']
        for k,title in [('yes','可以'), ('no','不可以')]:
            text = explain(m,r['hypotheses'][w[k][0]]['rule'])
            lines.append(f"- {title}的一种解释是{text}。")
        lines += ['', '这是在另造的同一张表上比较两套解释。确认场景在实际业务中可能发生，再改成口语提问。']
    else:
        reason = dict(infeasible_here='给定约束下无法在本范围建立起点。',no_pair='没有可比较的对象对，不能从空集推断规则。',
                      invalid_assumptions='假设表中的关系不能同时成立。请先检查额外假设，再比较规则。',
                      inconsistent_facts='已知关系本身没有一致补全。请查记录、类型和数量假设。',
                      unlinked='候选语法内没有连通路径。',no_fit='没有一条候选能同时满足给定表，需核实样例和规则表达范围。',
                      assumption_conflict='额外假设排除了全部剩余解释。请先检查这些假设。',
                      constant='留下的解释在当前范围总给同一答案。请核实范围是否过窄、是否缺少反例。',
                      same_here='范围内保留的解释在所有合法对象对上一致。不能据此认定业务只有一种规定。')
        lines.append(reason[r['status']])
        if r['invalid']:
            lines.append('涉及的记录有 '+'、'.join(r['invalid'])+'。')
        if r['invalid_assumed']:
            lines.append('不能补全的假设表有 '+'、'.join(r['invalid_assumed'])+'。')
            if 'given_only' in r:
                lines.append(f"只考虑给定表时保留 {len(r['given_only'])} 条规则。")
    return '\n'.join([*lines,'',*notes,''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--review',type=Path)
    ap.add_argument('--scope',type=int,default=2)
    ap.add_argument('--hops',type=int,default=2)
    ap.add_argument('--reuse',action='store_true')
    ap.add_argument('--maximum',type=int,default=128)
    ap.add_argument('--ms',type=int,default=6000)
    ap.add_argument('--work',type=int,default=400000)
    args = ap.parse_args()
    try:
        require(args.work>0 and 0<args.ms<=600000,'请使用正工作量和 1 至 600000 毫秒时间预算')
        require(args.input.stat().st_size<=2**20,'输入上限 1 MiB')
        m = read(args.input)
        review = read(args.review) if args.review else None
        b = Budget(args.work,args.ms)
        opts = dict(scope=args.scope,hops=args.hops,reuse=args.reuse,maximum=args.maximum)
        try:
            r = solve(m,b,**opts,review=review)
        except (Limit,RecursionError) as ex:
            r = dict(input=digest(m),status='unknown',reason=str(ex),frozen=False,adopted=False,**opts)
        r.update(format='join-rules-1',z3=z.get_version_string(),stats=b.stats(),modules={k:sha(HERE/(k+'.py')) for k in
                 ('join_rules join_language join_observations relation_language relation_solver premises spec_only '
                  'contrast review_scope reply_review reply_binding learn_rules finite_rules').split()})
        if review:
            r['review_hash'] = digest(review)
        r['seal'] = digest(r)
        human = page(m,r)
        args.out.mkdir(exist_ok=False,parents=True)
        for k,data in [('input',m),('rules',r),('review',review)]:
            if data is not None:
                (args.out/(k+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (args.out/'scene.md').write_text(human,encoding='utf8')
        print(r['status'],len(r.get('candidates',[])),len(r.get('classes',[])))
        if r['status']=='unknown':
            return 3
        return int(r['status'] not in ('ask','same_here','constant','withheld'))
    except (TypeError,ValueError,AttributeError,IndexError,KeyError,OSError) as ex:
        print('需要修订',ex,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
