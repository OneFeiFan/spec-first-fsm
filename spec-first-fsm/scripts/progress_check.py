"""Universal termination and response on a closed finite model.

Find an additive rank or use liveness-to-safety with a nondeterministic
snapshot. No fairness, no controller synthesis and no whole-model lock.
"""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
if __name__=='__main__' and importlib.util.find_spec('z3') is None:
    py=Path.home()/'.codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe'
    if not py.is_file() or py.resolve()==Path(sys.executable).resolve():
        sys.exit('需要已安装 z3-solver 的 Python')
    sys.exit(subprocess.call([str(py),'-I','-B','-X','utf8',str(Path(__file__).resolve()),*sys.argv[1:]]))

sys.path.insert(0,str(HERE))
import z3 as z
import pdr_check as pdr
from proof_base import Budget,Unproved,need
from symbolic import language
import spec_only as core


class StaleRank(Unproved):
    """A well-formed suggested table permits a non-decreasing step."""


def names(m):
    prefix='monitor_'
    while any(k.startswith(prefix) for k in m['state']):
        prefix='_'+prefix
    return prefix+'pending',prefix+'saved',{k:prefix+'v_'+k for k in m['state']}


def monitored(m,goal,snapshot):
    """Generate a product for search. Saved state comparisons need a nonempty loop."""
    pending,saved,origin=names(m)
    fields=dict(m['state'])
    initial=m['initial']['test']
    guards=[]
    writes=[]
    if goal:
        fields[pending]=[False,True]
        writes.append(pending)
        first=goal['kind']=='reach'
        initial=['and',initial,['eq','$'+pending,first]]
        active=['and',['or','$'+pending,False if first else goal['where']],['not',goal['target']]]
        guards.append(['eq','^'+pending,active])
    else:
        active=True
    closed=False
    if snapshot:
        fields[saved]=[False,True]
        fields.update({copy:m['state'][k] for k,copy in origin.items()})
        writes.extend([saved,*origin.values()])
        initial=['and',initial,['not','$'+saved]]
        keep=['and',active,'$'+saved]
        # If active and unsaved either successor flag is allowed. Once
        # saved, keep exactly that copy until the obligation is discharged.
        guards.extend([['implies',keep,'^'+saved],['implies','^'+saved,active]])
        for k,copy in origin.items():
            guards.extend([['implies',keep,['eq','^'+copy,'$'+copy]],
                           ['implies',['not',keep],['eq','^'+copy,'$'+k]]])
        closed=['and',active,'$'+saved,*[['eq','$'+k,'$'+v] for k,v in origin.items()]]
    ops={}
    for op,rows in m['operations'].items():
        ops[op]=[dict(r,writes=r['writes']+writes,post=['and',r['post'],*guards])
                 if r['decision']=='allow' else r for r in rows]
    return dict(m,state=fields,initial=dict(test=initial),operations=ops),active,closed


def no_move(m,x,u,domain,expr):
    # Contract check already establishes at least one raw outcome on every
    # allowed branch of every invariant-respecting source.
    enabled=z.Or(*[expr(r['when'],x,u) for rows in m['operations'].values()
                   for r in rows if r['decision']=='allow'])
    return z.Not(z.Exists(list(u.values()),z.And(domain(u,m['context']),enabled)) if u else enabled)


def search(m,goal,snapshot,budget,stats):
    product,active,closed=monitored(m,goal,snapshot)
    first=core.compile_pred(product['initial']['test'],{'$':product['state']},'$')
    engine=pdr.PDR(product,dict(kind='avoid',target=closed),first,budget,stats)
    if goal:
        # Keep the same code for each string as the engine's translation.
        domain,expr=engine.domain,engine.expr
        dead=z.And(expr(active,engine.x),no_move(m,engine.x,engine.u,domain,expr))
        engine.bad=z.Or(engine.bad,dead)
    r=engine.run()
    if 'trace' in r:
        trace=r['trace']
        for row in [trace['initial'],*(v['after'] for v in trace['steps'])]:
            for k in list(row):
                if k not in m['state']:
                    del row[k]
    return r


def propose(m,goal,compiled,budget,rounds):
    from rank_synthesis import synthesize
    # Search on the stronger set of *all* legal non-goal edges. Inability
    # to decrease here says nothing about actual cycles reachable from Init.
    p=pdr.PDR(m,dict(kind='avoid',target=False),compiled[0],budget,{})
    expr=p.expr
    tests=[expr(r['test'],p.x) for r in m['invariants'].values()]
    if goal:
        tests.append(z.Not(expr(goal['target'],p.x)))
    return synthesize(m['state'],p.x,p.y,z.And(p.trans,*tests),budget,lit=p.lit,rounds=rounds)

def rank_cost(x,dom,rank,lit):
    """Validate each declared cost. Compress linear tables only after checking every entry."""
    terms=[]
    for k,vals in dom.items():
        costs=rank[k]
        need(isinstance(costs,list) and len(costs)==len(vals) and min(costs)==0
             and all(type(v) is int and 0<=v<=10**12 for v in costs),'下降量须逐值给出有限非负整数并以零为最低值')
        if not any(costs):
            continue
        if type(vals[0]) is int and len(vals)>1:
            slope=(costs[1]-costs[0])//(vals[1]-vals[0])
            if all(c==costs[0]+slope*(v-vals[0]) for c,v in zip(costs,vals)):
                terms.append(costs[0]+slope*(x[k]-vals[0]))
                continue
        terms.extend(z.If(x[k]==lit(v),c,0) for v,c in zip(vals,costs) if c)
    return z.Sum(terms) if terms else z.IntVal(0)


def certification(m,goal,evidence,budget):
    """Rebuild a branch at a time, without the generated product or its rule selector."""
    core.keys(evidence,'exclude','rank trigger')
    snapshot='rank' not in evidence
    pending,saved,origin=names(m)
    raw=m['state']
    fields=dict(raw)
    if goal:
        fields[pending]=[False,True]
    if snapshot:
        fields[saved]=[False,True]
        fields.update({v:raw[k] for k,v in origin.items()})
    cubes=evidence['exclude']
    need(isinstance(cubes,list),'缺少归纳子句')
    for item in cubes:
        pdr.valid(item,fields,partial=True)
    _,lit,var,domain,expr=language(z)
    x=var('current_',fields)
    y=var('next_',raw)
    u=var('env_',m['context'])
    coin=z.Bool('take_snapshot')

    def ind(values):
        return z.And(*[z.Or(*[values[k]!=lit(v) for k,v in c.items()]) for c in cubes])

    active=z.BoolVal(True)
    trigger=z.BoolVal(True)
    init=[domain(x,fields),expr(m['initial']['test'],x)]
    if goal:
        first=goal['kind']=='reach'
        init.append(x[pending]==first)
        trigger=z.BoolVal(False) if first else expr(goal['where'],x)
        active=z.And(z.Not(expr(goal['target'],x)),z.Or(x[pending],trigger))
    if snapshot:
        init.append(z.Not(x[saved]))
    budget.exclude(z.And(*init,z.Not(ind(x))),'有初态未被证书覆盖')
    region=z.And(domain(x,fields),ind(x))
    bad=[z.Not(expr(r['test'],x)) for r in m['invariants'].values()]
    if goal:
        bad.append(z.And(active,no_move(m,x,u,domain,expr)))
    if snapshot:
        bad.append(z.And(active,x[saved],*[x[k]==x[o] for k,o in origin.items()]))
    budget.exclude(z.And(region,z.Or(*bad)),'归纳式仍允许不变量失效、未办结卡死或闭环')
    checks=dict(branches=0,clauses=len(cubes),method='snapshot' if snapshot else 'rank')
    if not snapshot:
        rank=evidence['rank']
        need(isinstance(rank,dict) and set(rank)==set(raw),'下降量表的字段与原模型不符')
        before=rank_cost(x,raw,rank,lit)
        checks['upper']=sum(max(v) for v in rank.values())
    if goal and goal['kind']=='progress':
        waiting=z.And(trigger,z.Not(expr(goal['target'],x)))
        can=pdr.get_model(budget,region,waiting)
        initial=pdr.get_model(budget,*init,waiting)
        checks['trigger']='excluded' if can is None else 'at_start' if initial is not None else 'not_established'
    for rows in m['operations'].values():
        for rule in rows:
            if rule['decision']!='allow':
                continue
            checks['branches']+=1
            nxt={k:y[k] if k in rule['writes'] else x[k] for k in raw}
            rel=z.And(region,domain(u,m['context']),domain(nxt,raw),
                      expr(rule['when'],x,u),expr(rule['post'],x,u,nxt))
            if goal:
                nxt[pending]=active
            if snapshot:
                nxt[saved]=z.And(active,z.Or(x[saved],coin))
                for k,o in origin.items():
                    nxt[o]=z.If(z.And(x[saved],active),x[o],x[k])
            else:
                after=rank_cost(nxt,raw,rank,lit)
                if pdr.get_model(budget,rel,active,before<=after) is not None:
                    raise StaleRank(rule['id']+' 存在不下降的一步')
            budget.exclude(z.And(rel,z.Not(ind(nxt))),rule['id']+' 未保持归纳式')
    return checks


def replay(m,goal_id,compiled,trace,budget,*,generated=False):
    """Ignore ghost state. Recompute the actual obligation and the first loop in the raw run."""
    core.keys(trace,'initial steps')
    state=trace['initial']
    initial,inv,actions,goals,_=compiled
    pdr.valid(state,m['state'])
    need(initial(state) and isinstance(trace['steps'],list),'反例没有从原始初态开始')
    if goal_id is not None:
        g,target,where=goals[goal_id]
    seen={}
    start=0 if goal_id is None or g['kind']=='reach' else None
    n=len(trace['steps'])
    for i in range(n+1):
        budget.left()
        failed=[k for k,pred in inv.items() if not pred(state)]
        if failed:
            if generated:
                del trace['steps'][i:]
            else:
                need(i==n,'不变量已经失效，应截断后续轨迹')
            return dict(reason='invariant',violated=failed,steps=i)
        if goal_id is not None:
            if target(state):
                start=None
                seen.clear()
            elif g['kind']=='progress' and start is None and where(state):
                start=i
        if start is not None:
            key=tuple(state[k] for k in m['state'])
            if key in seen and i==n:
                return dict(reason='cycle',start=start,loop=seen[key],steps=i)
            seen.setdefault(key,i)
        if i==n:
            break
        step=trace['steps'][i]
        core.keys(step,'op rule context after')
        ctx,nxt=step['context'],step['after']
        pdr.valid(ctx,m['context'])
        pdr.valid(nxt,m['state'])
        hits=[(r,post) for r,when,post in actions[step['op']] if when(state,ctx)]
        need(len(hits)==1,'反例的分支不唯一')
        r,post=hits[0]
        need(r['id']==step['rule'] and r['decision']=='allow' and post(state,ctx,nxt)
             and all(state[k]==nxt[k] for k in state if k not in r['writes']),'反例不符合原始操作')
        state=nxt
    need(goal_id is not None and start is not None,'没有得到无限循环或仍待完成的义务')
    _,lit,var,domain,expr=language(z)
    x={k:lit(v) for k,v in state.items()}
    budget.exclude(z.Not(no_move(m,x,var('dead_',m['context']),domain,expr)),'仍有可进行的操作')
    return dict(reason='stuck',start=start,steps=n)

def trigger_check(m,goal_id,compiled,evidence,v,budget,generate):
    """Require a reachable *nontrivial* response request, not just satisfiable syntax."""
    if v.get('trigger')!='not_established':
        need('trigger' not in evidence,'当前结论无需额外的触发证明')
        return
    g=m['goals'][goal_id]
    request=['and',g['where'],['not',g['target']]]
    goal=dict(kind='avoid',target=request)
    if generate:
        evidence['trigger']=pdr.PDR(m,goal,compiled[0],budget,{}).run()
    if 'trigger' not in evidence:
        return
    pred=core.compile_pred(request,{'$':m['state']},'$')
    programs=(*compiled[:3],{goal_id:(goal,pred,None)},compiled[4])
    scope=dict(m,goals={goal_id:goal})
    verdict,details=pdr.adjudicate(scope,goal_id,programs,evidence['trigger'],budget,generate)
    if verdict=='counterexample':
        need(goal_id in details['violated'],'没有走到一次尚未完成的触发')
        v.update(trigger='witnessed',trigger_steps=details['steps'])
    else:
        v['trigger']='excluded'


def initial_violation(m,compiled,evidence):
    """Only an actual invariant failure is independent of all transition choices."""
    trace=evidence.get('trace') if isinstance(evidence,dict) else None
    if not isinstance(trace,dict) or trace.get('steps')!=[]:
        return False
    state=trace.get('initial')
    pdr.valid(state,m['state'])
    return compiled[0](state) and any(not test(state) for test in compiled[1].values())


def analyze(m,goal_id=None,*,ms=30000,rounds=48,certificate=None,hint=None):
    budget=Budget(ms)
    compiled=core.prepare(m)
    if goal_id is not None:
        core.require(goal_id in m['goals'] and m['goals'][goal_id]['kind'] in ('reach','progress'),
                     '请指定 reach 的目标状态或 progress 的触发条件和目标')
    goal=m['goals'][goal_id] if goal_id is not None else None
    mode='halt' if not goal else 'from_initial' if goal['kind']=='reach' else 'response'
    warnings=m['questions']+core.grounding(m)
    states=math.prod(len(v) for v in m['state'].values())
    out=dict(format='progress-1',goal=goal_id,mode=mode,version=m['version'],name=m['name'],scope=m['scope'],
             query=goal,raw_states=states,limit_ms=ms,rank_rounds=rounds,search={},coverage={'contract':'not_checked'},warnings=warnings,
             frozen=False,status='unknown',z3=z.get_version_string())
    try:
        core.require(0<ms<=600000 and 0<=rounds<=500,'时限或候选轮数超出范围')
        evidence=certificate
        if evidence is None and m['invariants']:
            evidence=pdr.initial_error(m,dict(kind='avoid',target=False),budget)
        if initial_violation(m,compiled,evidence):
            warnings.append('仅核对原始初态，未检查操作或后续进度。')
            pending=[r['id'] for rows in m['operations'].values() for r in rows if r['decision']=='open']
            if pending:
                warnings.append('仍未决定的操作分支有 '+'、'.join(pending)+'。')
        else:
            # Even a zero-step dead end needs the complete transition contract.
            # An empty target can be a genuine failure, so test the contract alone.
            pdr.check_contract(m,dict(kind='avoid',target=True),budget,out['coverage'])
        if evidence is None:
            rank=hint if rounds else None
            if not rounds and hint is not None:
                out['rank_search']=dict(status='disabled',reason='设置了零轮，跳过外部提示')
            elif hint is not None:
                out['rank_search']=dict(status='supplied_hint')
            elif rounds:
                rank,out['rank_search']=propose(m,goal,compiled,budget,rounds)
            evidence=search(m,goal,rank is None,budget,out['search'])
            if 'exclude' in evidence and rank is not None:
                evidence['rank']=rank
        need(isinstance(evidence,dict),'证据须为对象')
        if 'trace' not in evidence:
            try:
                info=certification(m,goal,evidence,budget)
            except StaleRank as ex:
                if certificate is not None or hint is None:
                    raise
                # A stale hint does not witness a real loop. Keep the same
                # time budget. Verification never searches for new evidence.
                out['rank_search']=dict(status='rejected_hint',reason=str(ex),search=out['search'])
                budget.left()
                out['search']={}
                evidence=search(m,goal,True,budget,out['search'])
                if 'trace' not in evidence:
                    info=certification(m,goal,evidence,budget)
        if 'trace' in evidence:
            core.keys(evidence,'trace')
            info=replay(m,goal_id,compiled,evidence['trace'],budget,generated=certificate is None)
            status='invalid_model' if info['reason']=='invariant' else 'counterexample'
        else:
            trigger_check(m,goal_id,compiled,evidence,info,budget,certificate is None)
            if info.get('trigger') in ('excluded','not_established'):
                warnings.append('没有可达的、触发时仍未满足的义务。请核对适用范围。' if info['trigger']=='excluded' else
                                '只验证了响应，尚无走到一次待满足义务的实例。')
            status='conditional' if warnings else 'proved'
        budget.left()
        out.update(status=status,evidence=evidence,verification=info)
    except Unproved as ex:
        out.update(reason=str(ex))
    out['stats']=budget.stats()
    return out


def report(m,out):
    title={'halt':'所有获准执行都会停止吗','from_initial':'从起点出发一定能到达吗',
           'response':'每次触发后都能到达目标吗'}[out['mode']]
    status=out['status']
    v=out.get('verification',{})
    if status in ('conditional','proved'):
        result='在给定前提下证明成立，仍需核实范围。' if status=='conditional' else '在本次模型内成立。'
        if v['method']=='rank':
            bound={'halt':'从起点到停止','from_initial':'从起点到首次达到目标',
                   'response':'每次从尚未办完的触发点到下次达标'}[out['mode']]
            result+=f"各字段有非负整数分数，每走一步相关的操作，总分至少减一。{bound}最多 {v['upper']} 步。这个上界可能较宽。"
            if out['mode']!='halt':
                result+='此上界不限制达标以后还能操作多少步。'
        else:
            result+='保留任意一个尚未结束时的状态，证明后续义务尚在时不可能回到该状态。'
    elif status=='invalid_model':
        result=f"第 {v['steps']} 步违反模型不变量 {'、'.join(v['violated'])}，先复核模型，当前不作进度判断。"
    elif status=='unknown':
        result='本轮未得到结论。'+out['reason']
    elif v['reason']=='stuck':
        result=f"走了 {v['steps']} 步，义务仍在，已无获准操作。"
    else:
        result=f"前 {v['loop']} 步后进入循环。第 {v['loop']+1} 至 {v['steps']} 步可以一直重复。"
    lines=['# '+title,'',result,'',out['name']+' · '+out['version'],'',
           '覆盖　'+m['scope']['inside'],'','范围外　'+m['scope']['outside'],'']
    if out['query']:
        lines+=['取用的目标状态　'+core.canonical(out['query']['target']),'']
        if out['mode']=='response':
            lines+=['从每个可达的触发状态开始　'+core.canonical(out['query']['where']),'']
        lines+=['当前已经到达就算履行。没有到达且没有下一步时算失败。所有允许的操作、上下文和结果都参与判断。'
                '取用目标谓词不改变原目标的量词，也没有证明谁能控制结果。','']
    else:
        lines+=['没有下一步就算停止，即使卡在失败状态。此项不判断是否办成。','']
    if 'steps' in v:
        trace=out['evidence']['trace']
        lines+=['## 实际走法','','起点　'+core.canonical(trace['initial']),'']
        for i,r in enumerate(trace['steps'][:12],1):
            lines.append(f"{i}. {r['op']}（{r['rule']}）　"+core.canonical(r['context'])+' → '+core.canonical(r['after']))
        if len(trace['steps'])>12:
            lines.append('完整路径见 analysis.json。')
    lines+=['',*out['warnings'],'',
            '只数获准的原子步骤，拒绝和外部等待不算一步。没有假定公平调度。未证明真实耗时，也没有冻结完整规范。','']
    return '\n'.join(lines)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    what=ap.add_mutually_exclusive_group(required=True)
    what.add_argument('--halt',action='store_true')
    what.add_argument('--eventually',metavar='GOAL')
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out',type=Path)
    mode.add_argument('--verify',type=Path)
    ap.add_argument('--ms',type=int,default=30000)
    ap.add_argument('--rounds',type=int,default=48)
    ap.add_argument('--rank-from',type=Path,help='只借用已知下降量，仍按当前转移逐条核对')
    args=ap.parse_args()
    m,sha=pdr.read(args.model)
    evidence=None
    if args.verify:
        saved,_=pdr.read(args.verify)
        core.require(saved['format']=='progress-1' and saved['model_sha256']==sha and
                     saved['goal']==args.eventually and isinstance(saved['evidence'],dict),
                     '原模型、查询或证据格式不符')
        evidence=saved['evidence']
    hint=None
    if args.rank_from:
        core.require(not args.verify,'复核证书时不读取其他下降量')
        old,origin=pdr.read(args.rank_from)
        hint=old['evidence']['rank']
        core.require(old['format']=='progress-1' and isinstance(hint,dict),'缺少下降量表')
    r=analyze(m,args.eventually,ms=args.ms,rounds=args.rounds,certificate=evidence,hint=hint)
    if args.rank_from:
        r['hint_sha256']=origin
    r['model_sha256']=sha
    r['modules']=pdr.module_hashes(m)
    for key in ('rank_synthesis','progress_check'):
        r['modules'][key]=hashlib.sha256((HERE/(key+'.py')).read_bytes()).hexdigest()
    page=report(m,r)
    if args.out:
        args.out.mkdir(parents=True,exist_ok=False)
        (args.out/'analysis.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (args.out/'report.md').write_text(page,encoding='utf8')
    print(page if args.verify else page.splitlines()[2])
    return {'proved':0,'counterexample':1,'invalid_model':1,'unknown':3,'conditional':3}[r['status']]


if __name__=='__main__':
    try:
        sys.exit(main())
    except (TypeError,KeyError,IndexError,ValueError,OSError,AttributeError,RecursionError,z.Z3Exception) as ex:
        print('输入或证据有误',ex,file=sys.stderr)
        sys.exit(2)
