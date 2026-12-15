"""Exact finite count networks. Count states, shared atomic actions and observation-based policies."""
from pathlib import Path
import sys,heapq,time,json,math,argparse,platform
from collections import defaultdict,deque
sys.path.insert(0,str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require,keys,digest,label
from contrast import sha,read

class Incomplete(Exception):
    pass

class Budget:
    def __init__(self,ms,limit):
        self.start=time.perf_counter()
        self.end=self.start+ms/1000
        self.limit=limit
        self.steps=0
    def tick(self):
        self.steps+=1
        if self.steps>self.limit or time.perf_counter()>self.end:raise Incomplete('未遍历完预算内的组合')
    def stats(self):
        return dict(ms=round((time.perf_counter()-self.start)*1000,3),work=self.steps)

def rules(m,budget,*,with_scope=True):
    keys(m,'name groups starts visible definitions safety goal actions')
    require(label(m['name']) and isinstance(m['groups'],dict) and m['groups'],'需要独立说明、同类计数分组')
    fields=[]
    sizes={}
    space=1
    concrete=1
    for k,row in m['groups'].items():
        keys(row,'total places')
        n=row['total']
        places=row['places']
        require(label(k) and type(n) is int and 0<n<=10000 and isinstance(places,list) and places and
                all(isinstance(x,str) and x.isidentifier() for x in places),'计数域未说明或过大')
        fields.extend(places)
        if with_scope:
            space*=math.comb(n+len(places)-1,len(places)-1)
            concrete*=len(places)**n
        sizes.update(dict.fromkeys(places,n))
    require(len(set(fields))==len(fields) and isinstance(m['visible'],list) and
            set(m['visible'])<=set(fields) and len(set(m['visible']))==len(m['visible']),'重名或观察范围无效')
    require(isinstance(m['starts'],list) and m['starts'],'缺少起点')
    for x in m['starts']:
        require(set(x)==set(fields) and all(type(i) is int and i>=0 for i in x.values()) and all(
            sum(x[k] for k in v['places'])==v['total'] for v in m['groups'].values()),'起点人数或资源不符')
    require(isinstance(m['definitions'],dict) and isinstance(m['safety'],dict) and m['safety'],'缺少组合检查')
    def expand(x,stack=()):
        budget.tick()
        if isinstance(x,list):return [expand(y,stack) for y in x]
        if isinstance(x,str) and x.startswith('?'):
            k=x[1:]
            require(k in m['definitions'],'定义不存在 '+k)
            require(k not in stack,'循环定义 '+' → '.join((*stack,k)))
            return expand(m['definitions'][k],(*stack,k))
        return x
    dom={'$':{k:[0] for k in fields}}
    pred=lambda x:core.compile_pred(expand(x),dom,'$')
    for k in m['definitions']:pred('?'+k)
    safety={k:pred(t) for k,t in m['safety'].items()}
    goal=pred(m['goal'])
    moves={}
    engine=[sha(Path(__file__)),sha(Path(core.__file__)),platform.python_version()]
    require(isinstance(m['actions'],dict) and m['actions'],'需要动作')
    for a,row in m['actions'].items():
        keys(row,'duration branches')
        require(label(a) and type(row['duration']) is int and row['duration']>=0 and
                isinstance(row['branches'],list) and row['branches'],'动作需要非负耗时和可能的回复')
        branches=[]
        for branch in row['branches']:
            keys(branch,'if delta')
            d=branch['delta']
            require(isinstance(d,dict) and set(d)<=set(fields) and all(type(t) is int for t in d.values()),
                    '写入的不是本域整数')
            require(all(sum(d.get(k,0) for k in v['places'])==0 for v in m['groups'].values()),a+' 破坏分组守恒')
            branches.append((pred(branch['if']),d))
        # Reuse transitions only. Visibility, safety, timing and all strategies are computed afresh.
        sig=digest([engine,m['groups'],a,[dict(guard=expand(x['if']),delta=x['delta']) for x in row['branches']]])
        moves[a]=(sig,branches)
    if not with_scope:
        return fields,sizes,safety,goal,moves,None
    return fields,sizes,safety,goal,moves,dict(count_domain=str(space),labelled_bits=concrete.bit_length(),
                                            labelled_domain=str(concrete) if concrete.bit_length()<4000 else None)

def graph(m,budget,old):
    fields,sizes,safety,goal,moves,scope=rules(m,budget)
    ids={}
    states=[]
    parents=[]
    edges=[]
    seen=defaultdict(set)
    violations={}
    usage={a:[0,0] for a in moves}
    def add(st,parent=None):
        key=tuple(st[k] for k in fields)
        if key not in ids:
            ids[key]=len(states)
            states.append(st)
            parents.append(parent)
        return ids[key]
    start=sorted(set(add(st) for st in m['starts']))
    match={}
    if old:
        require(old.get('complete') and old.get('seal')==digest({k:v for k,v in old.items() if k!='seal'}),
                '旧证据不完整或已变')
        match={digest(x):i for i,x in enumerate(old['states'])}
    def witness(i):
        suffix=[]
        while parents[i] is not None:
            before,action,branch=parents[i]
            suffix.append([before,action,branch,i])
            i=before
        return dict(start=i,steps=suffix[::-1])
    for i,st in enumerate(states):
        budget.tick()
        for name,ok in safety.items():
            if not ok(st) and name not in violations:
                violations[name]=dict(state=st,**witness(i))
        prev=match.get(digest(st)) if match else None
        row={}
        for a,(sig,choices) in moves.items():
            budget.tick()
            hits=[]
            if prev is not None and old['keys'].get(a)==sig:
                usage[a][0]+=1
                for b,t in old['edges'][prev].get(a,[]):
                    hits.append([b,add(old['states'][t],(i,a,b))])
            else:
                usage[a][1]+=1
                for b,(guard,writes) in enumerate(choices):
                    budget.tick()
                    if guard(st):
                        nxt={f:st[f]+writes.get(f,0) for f in fields}
                        require(all(0<=nxt[f]<=sizes[f] for f in fields),
                                '允许的写入越界，不能默默过滤 '+str((witness(i),a,b,nxt)))
                        hits.append([b,add(nxt,(i,a,b))])
            if hits:
                row[a]=hits
                seen[a].update(b for b,t in hits)
        edges.append(row)
    goals=[i for i,x in enumerate(states) if goal(x)]
    unhit=[[a,b] for a,(_,cs) in moves.items() for b in range(len(cs)) if b not in seen[a]]
    return dict(scope=scope,states=states,edges=edges,initial=start,targets=goals,violations=violations,
                unused=unhit,keys={a:sig for a,(sig,_) in moves.items()},reused_new=usage,
                example=witness(goals[0]) if goals else None)

def knowledge(m,g,edges,budget):
    def obs(i):return tuple(g['states'][i][k] for k in m['visible'])
    def split(xs):
        bins=defaultdict(set)
        for i in xs:bins[obs(i)].add(i)
        return [tuple(sorted(x)) for x in bins.values()]
    ids={}
    states=[]
    def add(group):
        if group not in ids:
            ids[group]=len(states)
            states.append(group)
        return ids[group]
    initial=[add(group) for group in split(g['initial'])]
    out=[]
    target=set(g['targets'])
    goals=[]
    for i,group in enumerate(states):
        budget.tick()
        row={}
        if target.issuperset(group):
            goals.append(i)
        else:
            for a in m['actions']:
                budget.tick()
                if not all(a in edges[s] for s in group):continue
                dest=set()
                for s in group:
                    budget.tick()
                    dest.update(edges[s][a])
                row[a]=[add(x) for x in split(sorted(dest))]
        out.append(row)
    return dict(sets=states,edges=out,initial=initial,targets=goals)

def solve(edges,targets,cost,mode,budget):
    # Min-max over hyperedges. Every edge adds one step, so settled ranks have strictly smaller successors.
    parents=defaultdict(list)
    remaining=[]
    maximum=[]
    desc=[]
    def register(i,name,replies):
        if not replies:return
        tag=len(desc)
        desc.append((i,name))
        remaining.append(len(replies))
        maximum.append((0,0))
        for t,c in replies:parents[t].append((tag,c))
    for i,row in enumerate(edges):
        budget.tick()
        if mode=='inevitable':
            register(i,'*',[(t,cost[a]) for a,ts in row.items() for t in ts])
        else:
            for a,ts in row.items():
                if mode=='possible':
                    for t in ts:register(i,a,[(t,cost[a])])
                else:register(i,a,[(t,cost[a]) for t in ts])
    heap=[(0,0,i,'') for i in targets]
    heapq.heapify(heap)
    ranks=[None]*len(edges)
    choices={}
    while heap:
        budget.tick()
        elapsed,steps,i,act=heapq.heappop(heap)
        if ranks[i] is not None:continue
        ranks[i]=[elapsed,steps]
        if act:choices[str(i)]=act
        for tag,delay in parents[i]:
            remaining[tag]-=1
            maximum[tag]=max(maximum[tag],(elapsed+delay,steps+1))
            if not remaining[tag]:
                src,name=desc[tag]
                if ranks[src] is None:heapq.heappush(heap,(*maximum[tag],src,name))
    return dict(ranks=ranks,choices=choices)

def bound(result,roots):
    values=[result['ranks'][i] for i in roots]
    return max(values) if None not in values else None

def run(m,budget,old=None):
    g=graph(m,budget,old)
    cost={a:x['duration'] for a,x in m['actions'].items()}
    edges=[{a:sorted({t for _,t in hits}) for a,hits in row.items()} for row in g['edges']]
    games={}
    for mode in ('possible','strategy','inevitable'):
        games[mode]=solve(edges,g['targets'],cost,mode,budget)
    terminal=[i for i,row in enumerate(edges) if not row]
    games['stop']=solve(edges,terminal,dict.fromkeys(cost,1),'inevitable',budget)
    u=knowledge(m,g,edges,budget)
    games['observable']=solve(u['edges'],u['targets'],cost,'strategy',budget)
    bounds={name:bound(x,u['initial'] if name=='observable' else g['initial']) for name,x in games.items()}
    cycle=None
    if bounds['stop'] is None:
        ranks=games['stop']['ranks']
        i=next(x for x in g['initial'] if ranks[x] is None)
        path=[]
        seen={}
        while i not in seen:
            budget.tick()
            seen[i]=len(path)
            a,t=next((a,t) for a,row in edges[i].items() for t in row if ranks[t] is None)
            path.append([i,a,t])
            i=t
        cycle=dict(prefix=path[:seen[i]],cycle=path[seen[i]:])
    budget.tick()
    g.update(complete=True,model=digest(m),bounds=bounds,knowledge=u,games=games,nontermination=cycle,
             stats=budget.stats(),parent=old['seal'] if old else None)
    g['seal']=digest(g)
    return g

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--previous',type=Path)
    ap.add_argument('--ms',type=int,default=15000)
    ap.add_argument('--work',type=int,default=2000000)
    a=ap.parse_args()
    b=Budget(a.ms,a.work)
    try:
        try:
            data=run(read(a.model),b,read(a.previous) if a.previous else None)
            rc=1 if data['violations'] else 0
            print(len(data['states']),'reachable',len(data['knowledge']['sets']),'beliefs',data['bounds'],data['stats'])
        except (Incomplete,RecursionError,KeyError,ValueError,TypeError,AttributeError,IndexError) as e:
            data=dict(complete=False,reason=str(e),stats=b.stats())
            print('未决',e)
            rc=3
        with a.out.open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,separators=(',',':'))
        sys.exit(rc)
    except OSError as e:sys.exit(str(e))
