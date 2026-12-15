"""Generate competing rules for dependent facts after a loss. No answer options supplied by the author."""
from pathlib import Path
from collections import defaultdict,deque
from itertools import product
import sys,argparse,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import read
from spec_only import label,keys,digest,require
from premises import Budget,Limit

def compile_model(m,explore):
    keys(m,'source facts actions initial observations','deferred')
    facts=m['facts']
    require(label(m['source']) and isinstance(facts,dict) and facts and
            all(k.isidentifier() and label(v) for k,v in facts.items()),'需保留原话及事实含义')
    def names(xs):
        require(isinstance(xs,list) and len(set(xs))==len(xs) and set(xs)<=set(facts),'事实重复或未知')
        return set(xs)
    initial=names(m['initial'])
    actions={}
    origins={}
    effects=set()
    loss=set()
    for k,row in m['actions'].items():
        keys(row,'say quote needs adds loses','unless')
        require(k.isidentifier() and label(row['say']) and label(row['quote']) and row['quote'] in m['source'],
                '操作及其连续原文依据缺失')
        need,ban,add,remove=(names(row.get(t,[])) for t in ('needs','unless','adds','loses'))
        require(not need&ban and not add&remove,'前提或写入互斥')
        actions[k]=(need,ban,add,remove)
        effects.update(add)
        loss.update(remove)
        for before in need-remove:
            for late in add-need:
                origins.setdefault((before,late),[]).append(k)
    require(actions and isinstance(m['observations'],list),'需要操作与观察')
    ids=set()
    for hold in m.get('deferred',[]):
        keys(hold,'quote before after')
        require(label(hold['quote']) and hold['quote'] in m['source'] and
                (hold['before'],hold['after']) in origins,'暂缓须精确对应原话和一项依赖关系')
    for o in m['observations']:
        keys(o,'id trace present absent quote status','allow')
        require(label(o['id']) and o['id'] not in ids and label(o['quote']) and o['quote'] in m['source']
                and isinstance(o['trace'],list) and o['trace'] and set(o['trace'])<=set(actions)
                and type(o.get('allow',True)) is bool and o['status'] in ('given','assumed')
                and not names(o['present'])&names(o['absent']),'观察须注明原话、正反结果和路径')
        ids.add(o['id'])
    injected={}
    if explore:
        for x in sorted({a for a,b in origins}-loss):
            name='?lose.'+x
            actions[name]=({x},set(),set(),{x})
            injected[name]='假设“'+facts[x]+'”失效'
    return actions,origins,injected,frozenset(initial)

def follow(world,op,state):
    needs,unless,adds,loses=op
    if not needs<=state or unless&state:return False,state
    active=(set(state)|adds)-loses
    expired=(set(state)&loses)
    # Only actual losses propagate. A newly created result is not created by an expiry.
    while expired:
        affected={t for src,t in world if src in expired and t in active}
        active.difference_update(affected)
        expired=affected
    return True,frozenset(active)

def execute(world,actions,start,trace):
    st=start
    steps=[]
    for a in trace:
        ok,nxt=follow(world,actions[a],st)
        steps.append(dict(action=a,allow=ok,added=sorted(nxt-st),removed=sorted(st-nxt),after=sorted(nxt)))
        st=nxt
    return steps

def agrees(world,actions,start,o):
    steps=execute(world,actions,start,o['trace'])
    after=set(steps[-1]['after'])
    return (all(x['allow'] for x in steps[:-1]) and steps[-1]['allow']==o.get('allow',True)
            and set(o['present'])<=after and not set(o['absent'])&after)

def solve(m,budget,explore=False):
    actions,origins,synthetic,initial=compile_model(m,explore)
    links=sorted(origins)
    if len(links)>17 or 2**len(links)>budget.work:raise Limit('隐含关系太多，请按共享动作和结果缩小范围，保留跨域影响')
    worlds={}
    removed={}
    for bits in product((0,1),repeat=len(links)):
        budget.check(1+sum(len(x['trace']) for x in m['observations']))
        w=frozenset(pair for bit,pair in zip(bits,links) if bit)
        token=''.join(map(str,bits)) or '-'
        failures=[o['id'] for o in m['observations'] if not agrees(w,actions,initial,o)]
        if failures:removed[token]=failures
        else:worlds[token]=w
    base=dict(input=digest(m),frozen=False,adopted=False,failed=removed,
            assumptions=[o['id'] for o in m['observations'] if o['status']=='assumed'],
            scope='前提与产物共存时，前提失效会连带撤销或仍保留。只在失效发生的那一步传递。未推断现实中是否能撤销。',
            relations=[dict(before=a,after=b,evidence=origins[a,b]) for a,b in links],
            possible=list(worlds),synthetic=synthetic)
    if not worlds:
        core=set(o['id'] for o in m['observations'])
        for label in sorted(core):
            budget.check(len(removed))
            if all((core-{label})&set(gaps) for gaps in removed.values()):core.remove(label)
        return dict(base,status='revise',conflict=sorted(core))
    # Explore tuples reached by sending the same successful prefix to all surviving explanations.
    # Observed commitments are probed one fact at a time. A preceding unqueried difference is allowed.
    ids=sorted(worlds)
    root=tuple(initial for _ in ids)
    todo=deque([root])
    parent={root:None}
    def prefix(node):
        path=[]
        while parent[node]:
            node,a=parent[node];path.append(a)
        return path[::-1]
    candidates={}
    used=set()
    counted=set()
    def consider(yes,kind,key,node,action):
        if not yes or len(yes)==len(ids):return
        other=set(ids)-yes
        signature=(kind,key,tuple(sorted(yes)))
        if signature in candidates:return
        path=prefix(node)+[action]
        l,r=sorted(yes)[0],sorted(other)[0]
        # Prefer a one-premise contrast and retain the full partition.
        for left in sorted(yes):
            budget.check(len(links)+1)
            alt=next((left[:i]+str(1-int(left[i]))+left[i+1:] for i in range(len(links))
                      if left[:i]+str(1-int(left[i]))+left[i+1:] in other),None)
            if alt is not None:l,r=left,alt;break
        candidates[signature]=dict(trace=path,kind=kind,key=key,yes=sorted(yes),no=sorted(other),
           balanced=min(len(yes),len(other)),hypothetical=any(t in synthetic for t in path),
           changed=[i for i,(a,b) in enumerate(zip(l,r)) if a!=b],
           examples=[dict(world=x,steps=execute(worlds[x],actions,initial,path)) for x in (l,r)])
    while todo:
        node=todo.popleft()
        for a,op in actions.items():
            budget.check(len(ids)*(1+len(m['facts'])))
            results=[follow(worlds[x],op,st) for x,st in zip(ids,node)]
            ok={k for k,(passed,_) in zip(ids,results) if passed}
            if ok:used.add(a)
            consider(ok,'allow',a,node,a)
            if len(ok)!=len(ids):continue
            counted.add(a)
            nxt=tuple(x for _,x in results)
            if nxt!=node:
                for fact in m['facts']:
                    consider({x for x,state in zip(ids,nxt) if fact in state},'fact',fact,node,a)
            if nxt not in parent:
                parent[nxt]=(node,a)
                todo.append(nxt)
    queue=sorted(candidates.values(),key=lambda q:(q['hypothetical'],-q['balanced'],len(q['trace']),len(q['changed']),q['trace'],q['key']))
    groups=defaultdict(list)
    for x in ids:
        budget.check(1+len(queue))
        groups[tuple(x in q['yes'] for q in queue)].append(x)
    # Suppress wording changes which still separate worlds differing only in deferred decisions.
    hold={links.index((x['before'],x['after'])) for x in m.get('deferred',[])}
    def touches_hold(q):
        if not hold:return False
        def rest(token):return tuple(bit for i,bit in enumerate(token) if i not in hold)
        return not set(map(rest,q['yes'])).isdisjoint(map(rest,q['no']))
    held=[q for q in queue if touches_hold(q)]
    return dict(base,status='conditional',tuples=len(parent),scenarios=[q for q in queue if not touches_hold(q)],
                held=held,deferred=m.get('deferred',[]),
                not_exercised=sorted(set(actions)-used),no_common_prefix=sorted(set(actions)-counted),
                same_answers=[xs for xs in groups.values() if len(xs)>1],
                selection='最短性按同一事实、相同回答分组、全体可成功复现的共同前缀计算。先问实际动作，按最差可排除数排序。')

def analyze(m,budget,explore=False):
    raw=solve(m,budget)
    if explore and raw['status']=='conditional':
        extra=solve(m,budget,True)
        raw['extra']=dict(synthetic=extra['synthetic'],scenarios=[
            x for x in extra['scenarios'] if x['hypothetical']],tuples=extra['tuples'],
            same_answers=extra['same_answers'],not_exercised=extra['not_exercised'])
    return raw

def page(m,out):
    if out['status']=='unknown':return '# 范围未核清\n\n'+out['reason']+'\n'
    if out['status']=='revise':return '# 需要修订前提\n\n这些观察无法同时成立。先核对抽象、动作与适用范围。\n\n'+'、'.join(out['conflict'])+'\n'
    if not out['scenarios'] and out['deferred']:return '# 保留暂缓事项\n\n余下的差异涉及暂缓决定或当前无法区分。没有批准或冻结。\n'
    if not out['scenarios']:return '# 当前范围没有可区分的已列操作\n\n另查是否遗漏身份、外部变化、顺序和补救。没有批准或冻结。\n'
    q=out['scenarios'][0]
    actions=m['actions']
    trace=q['trace'] if q['kind']=='fact' else q['trace'][:-1]
    ask='“'+(m['facts'][q['key']]+'”还成立吗？' if q['kind']=='fact' else actions[q['key']]['say']+'”还能办吗？')
    answers=['1. 仍然成立。','2. 不再成立。'] if q['kind']=='fact' else ['1. 能办。','2. 不能办。']
    return '\n'.join(['# 先决定一件事','','假如依次发生了以下变化。','',
        *['- '+actions[x]['say'] for x in trace],'',ask,'',*answers,'','也可以补充另一种处理，或先不决定。',''])

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--try-loss',action='store_true')
    ap.add_argument('--ms',type=int,default=6000)
    ap.add_argument('--work',type=int,default=1500000)
    a=ap.parse_args()
    b=Budget(a.work,a.ms)
    try:
        m=read(a.model)
        try:r=analyze(m,b,a.try_loss)
        except (Limit,RecursionError) as ex:r=dict(status='unknown',reason=str(ex),frozen=False)
        r['stats']=b.stats()
        r['seal']=digest(r)
        a.out.mkdir(parents=True,exist_ok=False)
        for filename,o in [('model',m),('inferred',r)]:
            (a.out/(filename+'.json')).write_text(json.dumps(o,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (a.out/'scene.md').write_text(page(m,r),encoding='utf8')
        print(r['status'],len(r.get('possible',[])),'versions',len(r.get('scenarios',[])),'scenes')
        sys.exit({'conditional':0,'revise':1,'unknown':3}[r['status']])
    except (KeyError,TypeError,ValueError,IndexError,OSError,AttributeError) as e:
        print('材料不完整',e,file=sys.stderr);sys.exit(2)
