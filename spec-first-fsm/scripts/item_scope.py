"""Lift one item process to a pair. Derive cross-item preconditions without hand-writing alternatives."""
from collections import deque
from pathlib import Path
import argparse,sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import label,digest,require,keys
from premises import Budget,Limit
from contrast import read

def analyse(m,b):
    keys(m,'source pair initial states actions observations','promises')
    actions=m['actions']
    states=m['states']
    require(label(m['source']) and label(m['pair']) and m['initial'] in states and
        all(k.isidentifier() and label(x) for k,x in states.items()),'说明两个对象同属什么范围、起始阶段与每种状态')
    order=list(actions)
    rules={}
    require(order,'缺少对象动作')
    for a,row in actions.items():
        keys(row,'quote verb changes','local')
        require(a.isidentifier() and label(row['quote']) and row['quote'] in m['source'] and label(row['verb'])
            and type(row.get('local',False)) is bool and isinstance(row['changes'],dict) and row['changes'] and
            set(row['changes'])|set(row['changes'].values())<=set(states),'每个动作要给原话和单个对象的状态变化')
        rules[a]=row['changes']
    root=(m['initial'],)*2
    def effect(pair,a,i):
        mine,other=pair[i],pair[1-i]
        rule=rules[a]
        if mine not in rule:return None,None
        post=list(pair)
        post[i]=rule[mine]
        return tuple(post),a if other not in rule and not actions[a].get('local') else None
    locked={a:{False:[],True:[]} for a in order}
    impossible=[]
    seen=set()
    for obs in m['observations']:
        keys(obs,'id quote trace allow')
        key=obs['id']
        require(label(key) and key not in seen and label(obs['quote']) and obs['quote'] in m['source']
            and isinstance(obs['trace'],list) and obs['trace'] and type(obs['allow']) is bool,'观察缺少结果或来源')
        seen.add(key)
        pair=root
        for idx,(a,i) in enumerate(obs['trace']):
            b.check()
            require(a in rules and type(i) is int and i in (0,1),'对象或动作不存在')
            after,var=effect(pair,a,i)
            wanted=idx<len(obs['trace'])-1 or obs['allow']
            if var:locked[var][not wanted].append(key)
            elif (after is not None)!=wanted:
                impossible.append(dict(id=key,index=idx,at=pair,expected=wanted))
                break
            if wanted:pair=after
    clashes={a:r for a,r in locked.items() if r[True] and r[False]}
    base=dict(input=digest(m),adopted=False,frozen=False,locked=locked,clashes=clashes,impossible=impossible)
    if impossible or clashes:return dict(base,status='revise')
    blocked={a for a,r in locked.items() if r[True]}
    flexible={a for a in rules if not locked[a][True] and not locked[a][False] and not actions[a].get('local')}
    promises=m.get('promises',[])
    for p in promises:
        keys(p,'reason pair')
        require(label(p['reason']) and isinstance(p['pair'],list) and len(p['pair'])==2 and
                set(p['pair'])<=set(states),'需明确要能兑现的组合和假设由来')
    def broken(wide):
        if not promises:return []
        reached={root}
        queue=deque([root])
        while queue:
            pair=queue.popleft()
            for a in order:
                for i in (0,1):
                    b.check()
                    successor,needed=effect(pair,a,i)
                    if successor and needed not in wide and successor not in reached:
                        reached.add(successor)
                        queue.append(successor)
        return [p for p in promises if tuple(p['pair']) not in reached]
    lost=broken(blocked)
    if lost:return dict(base,status='revise',unreachable=lost)
    excluded={}
    for a in sorted(flexible):
        lost=broken(blocked|{a})
        if lost:excluded[a]=lost
    base['blocked_by_promises']=excluded
    flexible-=set(excluded)
    # A successful path in any possible interpretation also works in the least restrictive one.
    # To distinguish a particular action, disallow its cross-item uses throughout the prefix.
    scenes=[]
    for test in sorted(flexible):
        todo=deque([root])
        parent={root:None}
        found=None
        while todo and not found:
            node=todo.popleft()
            for a in order:
                for i in (0,1):
                    b.check()
                    nxt,var=effect(node,a,i)
                    if not nxt or var in blocked:continue
                    if var==test:
                        cur=node
                        prefix=[]
                        while parent[cur]:
                            cur,act,j,needed=parent[cur]
                            prefix.append((act,j,needed))
                        found=dict(axis=test,trace=[[act,j] for act,j,_ in reversed(prefix)]+[[a,i]],
                           depends_on_local=sorted({t for _,_,t in prefix if t in flexible}),
                           before=node,if_local=nxt,if_group=node,final_object=i)
                        break
                    if nxt not in parent:
                        parent[nxt]=node,a,i,var
                        todo.append(nxt)
                if found:break
        if found:scenes.append(found)
    return dict(base,status='conditional',scenes=scenes,unseparated=sorted(flexible-{q['axis'] for q in scenes}),
        meaning='相同初态的两个对象，一次改变一个。其他自由条件取最宽。前置路径两种规则都能走，末步仅改适用范围。')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--work',type=int,default=1000000)
    ap.add_argument('--ms',type=int,default=6000)
    args=ap.parse_args()
    b=Budget(args.work,args.ms)
    try:
        try:
            r=analyse(read(args.input),b)
            status=1 if r['status']=='revise' else 0
        except (Limit,RecursionError) as ex:
            r=dict(status='unknown',reason=str(ex),frozen=False)
            status=3
        r['stats']=b.stats()
        r['seal']=digest(r)
        with args.out.open('x',encoding='utf8') as out:json.dump(r,out,ensure_ascii=False,indent=2)
        print(r['status'],len(r.get('scenes',[])))
        sys.exit(status)
    except (OSError,TypeError,ValueError,KeyError,AttributeError,IndexError) as exc:
        print('输入需要补正',exc,file=sys.stderr)
        sys.exit(2)
