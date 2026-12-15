"""Infer hidden decisions about residual entitlements from a counted pool.
No user-defined questions. Compare finite neighbouring rules on settled outcomes only."""
import json,sys,argparse
from pathlib import Path
from collections import deque
from itertools import product
sys.path.insert(0,str(Path(__file__).resolve().parent))
from premises import Budget,Limit
from spec_only import label,digest,keys,require
from contrast import read

def analyse(m,b):
    keys(m,'source count unit quantity actions observations','extra')
    text,n,units=m['source'],m['count'],m['unit']
    def anchored(x):return label(x) and x in text
    require(label(text) and type(n)==int and n>1 and label(units) and anchored(m['quantity']),
            '数量、单位和原话依据缺失')
    actions=m['actions']
    require(isinstance(actions,dict) and actions,'写出可以分别使用同一份额度的动作')
    names=list(actions)
    axes=[]
    for k,row in actions.items():
        keys(row,'quote verb granularity','credential')
        require(k.isidentifier() and anchored(row['quote']) and label(row['verb']) and
                row['granularity'] in ('unit','all','open'),'需核对动作与可拆分条件')
        if 'credential' in row:require(anchored(row['credential']),'载体需要原文')
        if row['granularity']=='open':axes.append(('whole',k))
        if row['granularity']!='all':
            for other in actions:
                axes.append(('stop',k,other))
                if 'credential' in actions[other]:axes.append(('replace',k,other))
    if 'extra' in m:
        k=m['extra']
        require(k in actions and actions[k]['granularity']!='all','越过数量须指明可追加的动作')
        axes.append(('extra',k))
    ids=set()
    for o in m['observations']:
        keys(o,'id quote trace allowed')
        require(label(o['id']) and o['id'] not in ids and anchored(o['quote']) and type(o['allowed'])==bool and
                isinstance(o['trace'],list) and o['trace'],'观察须说明一个清楚的结果和依据')
        ids.add(o['id'])
        for k,num in o['trace']:
            require(k in actions and type(num)==int and 1<=num<=n,'无法识别的办理量')
    if len(axes)>15 or n>512:raise Limit('按共享计量拆分，并另查跨片组合')
    initial=(0,)*len(actions)
    def step(w,state,k,q):
        total=sum(state)
        idx=names.index(k)
        if total+q>n:
            if not (('extra',k) in w and total==n==state[idx] and q==1):return None,'limit'
        else:
            if q!=n-total and (actions[k]['granularity']=='all' or ('whole',k) in w):
                return None,'whole'
        for i,num in enumerate(state):
            if num and ('stop',names[i],k) in w:return None,'stop'
        for i,num in enumerate(state):
            if num and ('replace',names[i],k) in w:return None,'original_invalid'
        return state[:idx]+(state[idx]+q,)+state[idx+1:],'ok'
    def replay(w,path):
        state=initial
        for i,(k,q) in enumerate(path):
            b.check()
            nxt,why=step(w,state,k,q)
            if nxt is None:
                if i<len(path)-1:return None
                return False
            state=nxt
        return True
    worlds={}
    rejects={}
    for bits in product((0,1),repeat=len(axes)):
        b.check()
        w=frozenset(a for a,on in zip(axes,bits) if on)
        key=''.join(map(str,bits)) or '-'
        fails=[o['id'] for o in m['observations'] if replay(w,o['trace'])!=o['allowed']]
        if fails:rejects[key]=fails
        else:worlds[key]=w
    result=dict(source=digest(m),adopted=False,frozen=False,axes=axes,
        possible=list(worlds),excluded=rejects,order=names,
        meaning='1 表示整笔办、后续该动作被挡、原凭证不再可用，或容许多一份。所有动作都从同一笔额度扣减。')
    if not worlds:return dict(result,status='revise')
    # Given a successful path, all remaining interpretations agree on actual amounts used.
    root=initial,tuple(worlds)
    todo=deque([root])
    pred={root:None}
    found={}
    other={}
    def path(node):
        p=[]
        while pred[node]:
            node,x=pred[node]
            p.append(x)
        return p[::-1]
    while todo:
        node=todo.popleft()
        state,valid=node
        if len(valid)<2:continue
        remain=n-sum(state)
        if remain<0:continue
        for k in names:
            for num in range(1,max(remain,1)+1):
                b.check(len(valid))
                tag=(k,num)
                responses={token:step(worlds[token],state,k,num) for token in valid}
                passed=tuple(x for x in valid if responses[x][0] is not None)
                if not passed:continue
                nxt=(responses[passed[0]][0],passed)
                if nxt not in pred:
                    pred[nxt]=(node,tag)
                    todo.append(nxt)
                if len(passed)==len(valid):continue
                no={x for x in valid if responses[x][0] is None}
                def item(x,y):
                    return dict(trace=path(node)+[tag],before=state,remaining=remain,
                          if_prefix_succeeds=len(valid),pass_count=len(passed),deny_count=len(no),
                          allow=x,deny=y,reason=responses[y][1],after=responses[x][0],
                          requires_prefix=len(valid)<len(worlds))
                # Each contrast holds every other rule fixed. Record coupled decisions separately.
                edge=False
                for x in passed:
                    b.check(len(axes))
                    for i in range(len(axes)):
                        y=x[:i]+str(1-int(x[i]))+x[i+1:]
                        if y not in no:continue
                        edge=True
                        if i not in found:found[i]=dict(item(x,y),axis=axes[i])
                if not edge:
                    x,y=passed[0],min(no)
                    sig=tuple(i for i in range(len(axes)) if x[i]!=y[i])
                    if sig not in other:other[sig]=dict(item(x,y),different=list(sig))
    inert=[a for i,a in enumerate(axes) if i not in found]
    return dict(result,status='conditional',nodes=len(pred),direct=list(found.values()),
                coupled=list(other.values()),not_isolated=inert)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--work',type=int,default=1800000)
    ap.add_argument('--ms',type=int,default=6000)
    a=ap.parse_args()
    b=Budget(a.work,a.ms)
    try:
        try:
            r=analyse(read(a.model),b)
            status=1 if r['status']=='revise' else 0
        except (Limit,RecursionError) as exc:
            r=dict(status='unknown',frozen=False,reason=str(exc))
            status=3
        r['stats']=b.stats()
        r['seal']=digest(r)
        with a.out.open('x',encoding='utf8') as out:json.dump(r,out,ensure_ascii=False,indent=2)
        print(r['status'],len(r.get('possible',[])),'worlds',len(r.get('direct',[])),'single differences')
        sys.exit(status)
    except (TypeError,ValueError,IndexError,KeyError,OSError,AttributeError) as exc:
        print('材料不完整',exc,file=sys.stderr);sys.exit(2)
