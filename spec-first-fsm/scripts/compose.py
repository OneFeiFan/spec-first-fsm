"""Compose synchronous business events from independently owned handlers.
Effects are atomic. Each interleaving is checked on the product, not accepted from the local modules."""
from pathlib import Path
from itertools import product
from collections import defaultdict,deque
import sys,json,argparse
sys.path.insert(0,str(Path(__file__).resolve().parent))
import count_network as net
from spec_only import require,keys,digest,label,compile_pred
from contrast import read,sha

def reads(x,defs,stack=()):
    if isinstance(x,list):return set().union(*(reads(t,defs,stack) for t in x))
    if isinstance(x,str) and x.startswith('$'):return {x[1:]}
    if isinstance(x,str) and x.startswith('?'):
        k=x[1:]
        require(k in defs and k not in stack,'定义未列或循环 '+' → '.join((*stack,k)))
        return reads(defs[k],defs,(*stack,k))
    return set()

def prepare(bundle,budget):
    keys(bundle,'name groups starts visible definitions safety goal channels handlers pairs')
    groups=bundle['groups']
    actors=bundle['handlers']
    require(set(groups)==set(actors) and groups,'每组必须有负责的模块')
    who={}
    for actor,g in groups.items():
        for field in g['places']:
            require(field not in who,'同一状态不能被多个模块写入')
            who[field]=actor
    defs=bundle['definitions']
    channels=bundle['channels']
    matrix={}
    deps={}
    for actor,methods in actors.items():
        require(set(methods)<=set(channels),'存在未声明的入口 '+actor)
        for event,options in methods.items():
            require(isinstance(options,list) and options,'缺动作的候选结果')
            for row in options:
                keys(row,'if delta')
                require(all(who.get(k)==actor for k in row['delta']),'越界写入 '+actor+'.'+event)
    for name,event in channels.items():
        keys(event,'participants duration')
        parties=event['participants']
        actual=[k for k in actors if name in actors[k]]
        require(isinstance(parties,list) and parties and len(set(parties))==len(parties)
                and set(parties)==set(actual),name+' 协同处理方不齐或多出模块')
        involved=set(actual)
        options=[]
        for owner in parties:
            options.append(actors[owner][name])
            for row in options[-1]:
                involved.update(who[k] for k in reads(row['if'],defs))
        compiled=[]
        for joint in product(*options):
            budget.tick()
            guards=[x['if'] for x in joint]
            delta={k:v for part in joint for k,v in part['delta'].items()}
            compiled.append({'if':['and',*guards] if len(guards)>1 else guards[0],'delta':delta})
        matrix[name]=dict(duration=event['duration'],branches=compiled)
        deps[name]=sorted(involved)
    for a,b in bundle['pairs']:require(a in channels and b in channels and a!=b,'无效的交错动作')
    model={k:bundle[k] for k in ('name','groups','starts','visible','definitions','safety','goal')}
    model['actions']=matrix
    return model,deps

def audit(bundle,model,g,budget):
    dom={'$':{k:[0] for k in model['starts'][0]}}
    def inline(x):
        budget.tick()
        if isinstance(x,list):return [inline(z) for z in x]
        return inline(model['definitions'][x[1:]]) if isinstance(x,str) and x.startswith('?') else x
    handlers={(k,a):[compile_pred(inline(row['if']),dom,'$') for row in alternatives]
              for k,table in bundle['handlers'].items() for a,alternatives in table.items()}
    goal=compile_pred(inline(model['goal']),dom,'$')
    first_block={}
    split=[]
    states=g['states']
    edges=g['edges']
    parent={i:None for i in g['initial']}
    queue=deque(parent)
    while queue:
        i=queue.popleft()
        budget.tick()
        for a,dests in edges[i].items():
            for b,t in dests:
                if t not in parent:
                    parent[t]=(i,a,b)
                    queue.append(t)
    def path(i):
        suffix=[]
        while parent[i] is not None:
            s,a,b=parent[i]
            suffix.append([s,a,b,i])
            i=s
        return dict(initial=i,prefix=suffix[::-1])
    def outcomes(i,a,b):
        reply={}
        for _,state in edges[i][a]:
            for end in [q[1] for q in edges[state].get(b,[])] or [None]:
                key=(state if end is None else end,end is not None)
                reply[key]=[i,a,state,b,end]
        return reply
    races={}
    for i in parent:
        state=states[i]
        budget.tick()
        if not edges[i] and not goal(state):split.append(i)
        for a,channel in bundle['channels'].items():
            budget.tick()
            if a in edges[i] or a in first_block:continue
            can=[x for x in channel['participants'] if any(f(state) for f in handlers[x,a])]
            if can:first_block[a]=dict(**path(i),at=i,ready=can,refuse=sorted(set(channel['participants'])-set(can)))
        for a,b in bundle['pairs']:
            budget.tick()
            key=a+' → '+b
            if key in races or a not in edges[i] or b not in edges[i]:continue
            left,right=outcomes(i,a,b),outcomes(i,b,a)
            if set(left)!=set(right) or any(not ok for _,ok in (*left.keys(),*right.keys())):
                races[key]=dict(**path(i),at=i,forward=list(left.values()),reverse=list(right.values()))
    return dict(partial_enable=first_block,unfinished_terminal=split,races=races,
               first_dead_end=path(split[0]) if split else None)

def study(m,budget,old=None):
    model,deps=prepare(m,budget)
    cache=None
    if old:
        require(old.get('seal')==digest({k:x for k,x in old.items() if k!='seal'}) and old.get('complete')
                and old['compiler']==sha(Path(__file__)),'组合依据或转换程序失效')
        cache=old['graph']
    g=net.run(model,budget,cache)
    report=audit(m,model,g,budget)
    budget.tick()
    result=dict(complete=True,adopted=False,frozen=False,model=digest(m),compiler=sha(Path(__file__)),
                graph=g,depends=deps,analysis=report,stats=budget.stats())
    result['seal']=digest(result)
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--previous',type=Path)
    ap.add_argument('--work',type=int,default=2000000)
    ap.add_argument('--ms',type=int,default=15000)
    a=ap.parse_args()
    b=net.Budget(a.ms,a.work)
    try:
        try:
            r=study(read(a.model),b,read(a.previous) if a.previous else None)
            g=r['graph']
            print(len(g['states']),g['bounds'],r['stats'])
            status=1 if g['violations'] or r['analysis']['unfinished_terminal'] else 0
        except (ValueError,KeyError,IndexError,TypeError,RecursionError,AttributeError,net.Incomplete) as exc:
            r=dict(complete=False,reason=str(exc),stats=b.stats())
            print('未决',exc)
            status=3
        with a.out.open('x',encoding='utf8') as out:json.dump(r,out,ensure_ascii=False,separators=(',',':'))
        sys.exit(status)
    except OSError as e:sys.exit(str(e))
