"""Infer alternative prerequisite conjunctions from finite positive/negative traces.
No project authorization. Rejections leave the state unchanged. Only the last step may be denied."""
from pathlib import Path
from collections import deque,defaultdict
import argparse,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import keys,require,label,digest,canonical
from contrast import read
from reply_review import tentative_quote

class Limit(Exception):pass

class Budget:
    def __init__(self,work=150000,ms=6000):
        self.work=work
        self.used=0
        self.start=time.perf_counter()
        self.until=self.start+ms/1000
    def check(self,n=1):
        self.used+=n
        if self.used>self.work or time.perf_counter()>self.until:raise Limit('候选推演没有算完')
    def stats(self):
        return dict(work=self.used,ms=round(1000*(time.perf_counter()-self.start),3))

def validate(m):
    keys(m,'source facts initial actions examples')
    require(label(m['source']) and isinstance(m['facts'],dict) and m['facts'] and
            isinstance(m['actions'],dict) and m['actions'] and isinstance(m['examples'],list) and m['examples'],
            '需要原话、有限事实、操作和样例')
    names=set(m['facts'])
    require(all(k.isidentifier() and label(v) for k,v in m['facts'].items()),'事实需要唯一编号和含义')
    def fields(a):
        require(isinstance(a,list) and len(set(a))==len(a) and set(a)<=names,'事实列表有重复或越界')
        return frozenset(a)
    fields(m['initial'])
    for k,row in m['actions'].items():
        keys(row,'text anchor set clear','test requires fixed risk')
        require(k.isidentifier() and label(row['text']) and label(row['anchor']) and row['anchor'] in m['source'],
                '操作必须注明引出它的连续原话。新增动作也只是试探')
        require(not fields(row['set'])&fields(row['clear']),'同一事实不能同时建立和撤销')
        fields(row.get('test',[]))
        req=row.get('requires',[])
        require(isinstance(req,list) and all(type(x) is str and x.removeprefix('!') in names for x in req)
                and len(req)==len({x.removeprefix('!') for x in req}),'硬前提错误或自相矛盾')
        require(type(row.get('fixed',False)) is bool and type(row.get('risk',1)) is int and 1<=row.get('risk',1)<=3,'固定标记或损失级别无效')
    ids=set()
    for e in m['examples']:
        keys(e,'id quote trace allow status')
        require(label(e['id']) and e['id'] not in ids and label(e['quote']) and e['quote'] in m['source']
                and type(e['allow']) is bool and isinstance(e['trace'],list) and e['trace'] and
                set(e['trace'])<=set(m['actions']) and e['status'] in ('given','assumed'),'样例须有独立编号、原句、操作序列和最后一步结果')
        ids.add(e['id'])

def after(row,state):
    return (state-set(row['clear']))|frozenset(row['set'])

def literals(state,names):
    return frozenset(x if x in state else '!'+x for x in names)

def compile_examples(m,budget):
    evidence={a:[[],[]] for a in m['actions']}
    for e in m['examples']:
        st=frozenset(m['initial'])
        for i,a in enumerate(e['trace']):
            budget.check()
            ok=i<len(e['trace'])-1 or e['allow']
            evidence[a][ok].append((st,e['id'],e['trace'][:i]))
            if ok:st=after(m['actions'][a],st)
    return evidence

def summarize(observations):
    return [dict(facts=sorted(st),example=key,prefix=p) for st,key,p in observations]

def repairs(positives,negative):
    """Extra Boolean features that separate a rejected prefix from all accepted prefixes."""
    path=negative[2]
    if any(p==path for _,_,p in positives):return ['同一段历史有相反回答，核对情境、来源版本和非确定性']
    events=sorted({e for _,_,p in [*positives,negative] for e in p})
    ans=[]
    for a in events:
        values=[p.count(a) for _,_,p in positives]
        if path.count(a)>max(values):ans.append(dict(event=a,at_most=max(values)))
        elif path.count(a)<min(values):ans.append(dict(event=a,at_least=min(values)))
        if all(bool(p and p[-1]==a)!=bool(path and path[-1]==a) for _,_,p in positives):
            ans.append(dict(last=a,required=not bool(path and path[-1]==a)))
    return ans or ['考虑拆分身份、数值或历史，或改用多个条件分支。当前合取语言表达不了']

def _given(m,budget):
    validate(m)
    examples=[e for e in m['examples'] if e['status']=='given']
    for quote in sorted({e['quote'] for e in examples}):
        budget.check(1+len(m['source'])//512)
        require(not tentative_quote(m['source'],quote),'引文所在分句含问题或未定措辞，不能当作已知结果')
    return dict(m,examples=examples)

def learn(m,budget):
    return _learn(_given(m,budget),budget)

def _learn(m,budget):
    ev=compile_examples(m,budget)
    fixed={}
    upper={}
    clauses={}
    issues=[]
    active=[]
    for a,row in m['actions'].items():
        failures,success=ev[a]
        fixed[a]=frozenset(row.get('requires',[]))
        for st,key,p in success:
            if not fixed[a]<=literals(st,m['facts']):
                issues.append(dict(action=a,reason='声明的必要前提与成功例冲突',example=key,prefix=p))
        if not success and not row.get('fixed'):
            issues.append(dict(action=a,reason='没有正例，无法区分禁止、没见过与前提遗漏。请补条件性正例或指定封闭规则'))
            upper[a]=frozenset()
            clauses[a]=[]
            continue
        names=row.get('test',list(m['facts']))
        allowed=set()
        if success and not row.get('fixed'):
            allowed=set.intersection(*(set(literals(st,names)) for st,_,_ in success))-fixed[a]
        upper[a]=frozenset(allowed)
        clauses[a]=[]
        for bad in failures:
            st,key,p=bad
            sat=literals(st,m['facts'])
            if not fixed[a]<=sat:continue
            hit=upper[a]-sat
            if not hit:
                issues.append(dict(action=a,reason='成功与拒绝不能由当前前提区分',positive=summarize(success),
                        negative=summarize([bad]),possible_split=repairs(success,bad) if success and not row.get('fixed') else []))
            else:clauses[a].append(hit)
        if allowed:active.append(a)
    return fixed,upper,clauses,issues,ev

def least(pool,clauses,budget):
    """One inclusion-minimal hitting set. No claim of minimum cardinality."""
    selected=set(pool)
    for lit in sorted(pool):
        budget.check()
        selected.remove(lit)
        if not all(block&selected for block in clauses):selected.add(lit)
    return sorted(selected)

def replay(m,world,trace):
    st=frozenset(m['initial'])
    seen=[]
    for a in trace:
        ok=set(world[a])<=literals(st,m['facts'])
        if ok:st=after(m['actions'][a],st)
        seen.append(dict(action=a,allow=ok,after=sorted(st)))
    return seen

def confirm(m,world,budget):
    for e in m['examples']:
        budget.check(len(e['trace']))
        replayed=replay(m,world,e['trace'])
        require(all(x['allow'] for x in replayed[:-1]) and replayed[-1]['allow']==e['allow'],'候选不能重放给定例子')

def solve(m,budget):
    given=_given(m,budget)
    ans=dict(_solve(given,budget),frozen=False,adopted=False,input=digest(m),language='固定布尔写入和文字合取前提，拒绝无变化',
        given=[e['id'] for e in given['examples']],
        assumptions=[e['id'] for e in m['examples'] if e['status']=='assumed'],
        premises='事实选择、缺省初值、前提语言、动作集合与写入均为建模假说')
    if ans['assumptions']:
        try:ans['with_assumptions']=_solve(m,budget)
        except (Limit,RecursionError) as ex:
            ans['with_assumptions']=dict(status='unknown',reason=str(ex))
    return ans

def _solve(m,budget):
    # Learning and replay must use exactly the same examples in each comparison.
    fixed,upper,clauses,issues,ev=_learn(m,budget)
    ans=dict(issues=issues)
    if issues:return dict(ans,status='needs_revision')
    actions=list(m['actions'])
    pos={a:i for i,a in enumerate(actions)}
    desc={}
    for a in actions:
        must=set().union(*(c for c in clauses[a] if len(c)==1))
        desc[a]=dict(required_by_model=sorted(fixed[a]),forced_by_examples=sorted(must),
             optional=sorted(upper[a]-must),one_or_more=[sorted(c) for c in clauses[a] if len(c)>1],
             yes=summarize(ev[a][1]),no=summarize(ev[a][0]))
    start=(frozenset(m['initial']),tuple(upper[a] for a in actions))
    todo=deque([start])
    previous={start:None}
    def path(node):
        p=[]
        while previous[node]:
            node,a=previous[node]
            p.append(a)
        return p[::-1]
    def guard(node):
        return {a:sorted(fixed[a]|set(least(node[1][i],clauses[a],budget))) for i,a in enumerate(actions)}
    questions={}
    seen=defaultdict(set)
    success=set()
    while todo:
        budget.check()
        current=todo.popleft()
        st,pools=current
        holds=literals(st,m['facts'])
        for i,a in enumerate(actions):
            budget.check()
            row=m['actions'][a]
            pool=pools[i]
            remain=pool&holds
            possible=fixed[a]<=holds and all(x&remain for x in clauses[a])
            reject=not fixed[a]<=holds or bool(pool-holds)
            if possible:seen[st,a].add(True)
            if reject:seen[st,a].add(False)
            if not possible:continue
            success.add(a)
            nxt=(after(row,st),pools[:i]+(remain,)+pools[i+1:])
            if nxt not in previous:
                previous[nxt]=(current,a)
                todo.append(nxt)
            if not reject:continue
            # The two worlds share every prerequisite except one candidate literal.
            for lit in sorted(pool-holds):
                if (a,lit) in questions:continue
                steps=path(current)+[a]
                yes=guard(nxt)
                no=dict(yes)
                no[a]=sorted([*yes[a],lit])
                confirm(m,yes,budget)
                confirm(m,no,budget)
                left=replay(m,yes,steps)
                right=replay(m,no,steps)
                require(left[:-1]==right[:-1] and left[-1]['allow'] and not right[-1]['allow'],'无法重放同一起点反例')
                key=lit.removeprefix('!')
                changed=[x for x in actions if key in m['actions'][x]['set']+m['actions'][x]['clear']]
                dependent=[k for k in actions if k!=a and any(
                    f.removeprefix('!') in row['set']+row['clear'] for f in fixed[k]|upper[k])]
                questions[a,lit]=dict(action=a,condition=lit,risk=row.get('risk',1),prefix=steps,
                    before=sorted(st),condition_changers=changed,potential_followers=dependent,
                    anchor=row['anchor'],allow_guard=yes,deny_guard=no,allow_trace=left,deny_trace=right)
    groups=defaultdict(list)
    for (a,lit),w in questions.items():
        groups[tuple(w['prefix'])].append(w)
    candidates=[]
    for steps,rows in groups.items():
        w=rows[0]
        candidates.append(dict(id=digest(steps)[:14],steps=list(steps),action=w['action'],
                risk=w['risk'],possible_followers=w['potential_followers'],differences=rows))
    candidates.sort(key=lambda w:(-w['risk'],-len(w['possible_followers']),len(w['steps']),w['steps']))
    unresolved=[dict(action=a,before=sorted(st)) for (st,a),options in seen.items() if len(options)>1]
    return dict(ans,status='conditional',guards=desc,states=len({x[0] for x in previous}),
            histories=len(previous),queries=candidates,uncertain_states=unresolved,
            unreachable_actions=sorted(set(actions)-success),
            caveat='最短性限定在单独增删对应必要条件、成功前缀和当前写入假设内。多条件同场出现时一次回答不能确定是哪一条条件。')

def page(m,result):
    extra=result.get('with_assumptions')
    note=''
    if extra:
        if extra['status']=='unknown':
            note='以下只看已知样例。加入假设后的比较尚未算完。'
        elif result['status']=='conditional':
            note='以下只看已知样例。'
            if extra['status']=='needs_revision':
                note+='加入假设后，现有规则无法同时解释所有样例。请核对假设。'
            elif result['queries'] and not extra['queries']:
                note+='加入假设后分歧才消失，仍需核对假设。'
        elif extra['status']=='conditional':
            note='有操作缺少已知正例。以下比较仅在假设样例成立时有效。'
            result=extra
        else:
            note='加入假设后也无法完成比较。请分别核对两组依据。'
    intro=note+'\n\n' if note else ''
    if result['status']!='conditional':
        return '# 暂不能给出候选决定\n\n'+intro+result.get('reason',result.get('issues',[{'reason':'依据不足'}])[0]['reason'])+'\n'
    if not result['queries']:
        title='假设成立时没有可区分的前提' if result is extra else '当前表达范围没有可区分的前提'
        return '# '+title+'\n\n'+intro+'另查遗漏的操作、替代写入、错误初态与被合并的身份。尚未确认。\n'
    q=result['queries'][0]
    e=m['actions'][q['action']]
    say=' → '.join(m['actions'][a]['text'] for a in q['steps'][:-1])
    labels=[]
    for alt in q['differences']:
        lit=alt['condition']
        labels.append(('已满足' if lit.startswith('!') else '尚未满足')+'“'+m['facts'][lit.removeprefix('!')]+'”')
    return '\n'.join(['# 一项待核对的假设','',intro+('假如先发生了 '+say+'。' if say else '假如从约定的起点直接办理。')+'此时'+'、'.join(labels)+'。',
                 '','这时，“'+e['text']+'”还能办吗？','','1. 可以，按约定产生结果。','2. 不可以，保留当前情况。','',
                 '可以补充另一种后果或暂缓。具体条件还没有定案。',''])

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--work',type=int,default=150000)
    ap.add_argument('--ms',type=int,default=6000)
    a=ap.parse_args()
    b=Budget(a.work,a.ms)
    try:
        m=read(a.model)
        try:result=solve(m,b)
        except (Limit,RecursionError) as ex:result=dict(status='unknown',reason=str(ex),frozen=False)
        result['stats']=b.stats()
        result['seal']=digest(result)
        human=page(m,result)
        a.out.mkdir(exist_ok=False,parents=True)
        (a.out/'candidates.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        (a.out/'scene.md').write_text(human,encoding='utf8')
        (a.out/'model.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        print(result['status'],len(result.get('queries',[])),'questions',b.stats())
        if 'with_assumptions' in result:
            extra=result['with_assumptions']
            print('with_assumptions',extra['status'],len(extra.get('queries',[])),'questions')
        sys.exit({'conditional':0,'needs_revision':1,'unknown':3}[result['status']])
    except (KeyError,TypeError,ValueError,OSError,AttributeError,IndexError) as ex:
        print('依据或模型不完整',ex,file=sys.stderr)
        sys.exit(2)
