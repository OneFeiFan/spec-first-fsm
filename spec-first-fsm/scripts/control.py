"""Reach a recognisable goal safely when others can preempt a command.
Every transition reveals the event name and selected state fields, never the branch index.
There is no stutter. If no command is legal, an enabled external event must fire.
"""
from pathlib import Path
from collections import defaultdict
import argparse,json,sys,heapq
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import read,sha
from spec_only import require,digest
from compose import prepare
import count_network as net

def arena(m,g,owners,b):
    require(set(owners)==set(m['actions']) and all(x in ('self','outside') for x in owners.values()),
            '每个动作需要明确写出 self 或 outside')
    _,_,safe,goal,_,_=net.rules(m,b)
    states,edges=g['states'],g['edges']
    beliefs=[]
    ids={}
    def observe(succ):
        groups=defaultdict(set)
        for i in succ:
            b.tick()
            groups[tuple(states[i][k] for k in m['visible'])].add(i)
        for key in sorted(groups):
            group=tuple(sorted(groups[key]))
            if group not in ids:
                ids[group]=len(beliefs)
                beliefs.append(group)
            yield ids[group]
    roots=list(observe(g['initial']))
    targets=[]
    forbidden={}
    rows=[]
    for i,belief in enumerate(beliefs):
        b.tick()
        options={}
        rows.append(options)
        fails={k:next((x for x in belief if not pred(states[x])),None) for k,pred in safe.items()}
        if any(x is not None for x in fails.values()):
            forbidden[i]={k:x for k,x in fails.items() if x is not None}
            continue
        if all(goal(states[x]) for x in belief):
            targets.append(i)
            continue
        common=None
        env=defaultdict(set)
        forced=True
        for x in belief:
            b.tick()
            local=set()
            for act,results in edges[x].items():
                if owners[act]=='self':local.add(act)
                else:env[act].update(t for _,t in results)
            if local or not edges[x]:forced=False
            common=local if common is None else common & local
        external={a:list(observe(env[a])) for a in sorted(env)} if common or forced else {}
        if forced:options['<wait>']=external
        for act in sorted(common):
            results={t for x in belief for _,t in edges[x][act]}
            options[act]={act:list(observe(results)),**external}
    return dict(sets=beliefs,initial=roots,targets=targets,unsafe=forbidden,choices=rows)

def minimax(a,cost,b):
    # Hyperedge completes when its *last* possible observation has a finite guarantee.
    reverse=defaultdict(list)
    maxima={}
    pending=defaultdict(int)
    for i,choices in enumerate(a['choices']):
        for offer,replies in choices.items():
            for act,ts in replies.items():
                for t in ts:
                    b.tick()
                    reverse[t].append((i,offer,act))
                    pending[i,offer]+=1
    todo=[(0,0,i,'') for i in a['targets']]
    heapq.heapify(todo)
    rank=[None]*len(a['sets'])
    policy={}
    while todo:
        b.tick()
        mins,ticks,i,offer=heapq.heappop(todo)
        if rank[i] is not None:continue
        rank[i]=[mins,ticks]
        if offer:policy[i]=offer
        for j,cmd,act in reverse[i]:
            b.tick()
            tag=(j,cmd)
            pending[tag]-=1
            maxima[tag]=max(maxima.get(tag,(0,0)),(mins+cost[act],ticks+1))
            if pending[tag]==0:heapq.heappush(todo,(*maxima[tag],j,cmd))
    lose={i:{cmd:next([act,t] for act,ts in replies.items() for t in ts if rank[t] is None)
             for cmd,replies in opts.items()} for i,opts in enumerate(a['choices']) if rank[i] is None}
    bounds=[rank[i] for i in a['initial']]
    return dict(worst=max(bounds) if None not in bounds else None,rank=rank,policy=policy,countermoves=lose)

def analyse(bundle,proof,owners,b):
    import compose
    require(proof['seal']==digest({k:x for k,x in proof.items() if k!='seal'}) and
            proof['complete'] and proof['model']==digest(bundle) and
            proof['compiler']==sha(Path(compose.__file__)),'版本、组合模型或封存依据不一致')
    g=proof['graph']
    m,_=prepare(bundle,b)
    rules=net.rules(m,b)[4]
    require(g['complete'] and g['model']==digest(m) and {k:r[0] for k,r in rules.items()}==g['keys'],
            '可达图与当前计算环境不匹配')
    a=arena(m,g,owners,b)
    result=minimax(a,{k:r['duration'] for k,r in m['actions'].items()},b)
    b.tick()
    return dict(complete=True,adopted=False,frozen=False,source=proof['seal'],solver=sha(Path(__file__)),
                owners=owners,arena=a,solution=result,stats=b.stats())

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('model','proof','owners'):ap.add_argument(k,type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--work',type=int,default=2000000)
    ap.add_argument('--ms',type=int,default=15000)
    args=ap.parse_args()
    b=net.Budget(args.ms,args.work)
    try:
        result=analyse(read(args.model),read(args.proof),read(args.owners),b)
        score=result['solution']['worst']
        status=0 if score is not None else 1
        print('guarantee',score,result['stats'])
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,RecursionError,net.Incomplete) as exc:
        result=dict(complete=False,reason=str(exc),stats=b.stats())
        status=3
        print('未决',exc)
    with args.out.open('x',encoding='utf8') as f:json.dump(result,f,separators=(',',':'),ensure_ascii=False)
    sys.exit(status)
