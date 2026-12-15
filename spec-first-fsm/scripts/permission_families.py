"""Propose generalizations of forced permissions, with exact exception semantics.

A box contains independently selectable joint outputs for each input. Boxes
are pairwise disjoint by construction. Saying that a rule has an exception
is an existential constraint on the whole function, not a pointwise denial.
"""
from itertools import combinations,product
from math import prod
from operator import or_
from functools import reduce

from permission_table import cells,holds
from permission_support import strategy
from permissions import state
from question_sources import page
from spec_only import require,digest


def size(boxes):
    return sum(prod(v.bit_count() for v in box) for box in boxes)


def partition(boxes,rows,flag,budget,*,capacity=None):
    """Partition 'all selected rows match' vs the location of their FIRST failure."""
    yes,no=[],[]
    require(rows and len(set(rows))==len(rows) and type(flag) is int and flag>=0,'按不重复的行比较同一许可')
    for box in boxes:
        budget.check(2*len(rows)+len(box))
        require(all(type(i) is int and 0<=i<len(box) for i in rows)
                and all(type(v) is int and v>0 for v in box),'许可表的行号或取值有误')
        current=list(box)
        if any(not (current[i]&flag) for i in rows):
            no.append(current)
            continue
        for i in rows:
            counter=current[i] & ~flag
            if counter:
                if capacity is not None and len(no)>=capacity:
                    return None
                budget.check(len(box))
                rejected=current.copy()
                rejected[i]=counter
                no.append(rejected)
                current[i]&=flag
        yes.append(current)
    if capacity is not None and max(len(yes),len(no))>capacity:
        return None
    budget.check(sum(map(len,yes))+sum(map(len,no)))
    require(size(yes)+size(no)==size(boxes),'两种答复没有恰好分割全部政策')
    return yes,no


def permitted(boxes):
    return [reduce(or_,column) for column in zip(*boxes)]


def weight(boxes,weights,rows,flag,b):
    total=0
    for box,w in zip(boxes,weights):
        b.check(len(rows))
        for i in rows:
            w=w//box[i].bit_count()*(box[i]&flag).bit_count()
            if not w:
                break
        total+=w
    return total


def restrictions(n,width):
    all_rows=range(1<<n)
    for indices in combinations(range(n),width):
        mask=sum(1<<i for i in indices)
        for values in product((True,False),repeat=width):
            wanted=sum(1<<i for i,v in zip(indices,values) if v)
            yield mask,wanted,[i for i in all_rows if i&mask==wanted]


def select(r,boxes,b,capacity,*,room=None):
    facts,ops=r['facts'],r['actions']
    n,k=len(facts),len(ops)
    joint=1<<k
    full=(1<<joint)-1
    flags=[sum(1<<v for v in range(joint) if (1<<j)&v) for j in range(k)]
    b.check(sum(map(len,boxes))+joint*k)
    can=permitted(boxes)
    amounts=[size([box]) for box in boxes]
    total=sum(amounts)
    if total==1:
        return None
    # For each row project away correlations to get a safe upper bound.
    # This counts only point questions; it may overestimate what is needed.
    cost=strategy(flags,b)
    safe=sum(cost(opts)[0] for opts in can)
    if room is not None:
        require(room>=safe,'未保留回到具体现场所需的题数')
    # Shorter conditions first. Only suggest a larger scope when the same
    # answer is already forced somewhere in it. A denied proposal must
    # leave room for an actual exception in at least one remaining policy.
    for width in range(n if room is None or room>safe else 0):
        best=None
        for mask,wanted,rows in restrictions(n,width):
            b.check(len(can)+2*len(rows)*k)
            if len(rows)<3:
                continue
            for j,pos in enumerate(flags):
                for truth,flag in ((True,pos),(False,full^pos)):
                    if not all(can[i]&flag for i in rows):
                        continue
                    fixed=[i for i in rows if not (can[i]&~flag)]
                    open_count=len(rows)-len(fixed)
                    if not fixed or open_count<2:
                        continue
                    v=weight(boxes,amounts,rows,flag,b)
                    if not 0<v<total:
                        continue
                    rank=(-open_count,-min(v,total-v),-len(fixed),not truth,
                          width-wanted.bit_count(),j,mask,wanted)
                    if best is None or rank<best[0]:
                        best=rank,dict(mask=mask,wanted=wanted,rows=rows,column=j,flag=flag,allow=truth,
                                       anchors=fixed,new=open_count)
        if best:
            candidate=dict(best[1],point_bound=safe)
            pair=partition(boxes,candidate['rows'],candidate['flag'],b,capacity=capacity)
            if pair is not None:
                return candidate,pair
            break
    # Preserve all correlations while splitting a remaining point.
    best=None
    for i,opts in enumerate(can):
        for j in cost(opts)[1]:
            flag=flags[j]
            if not opts & flag or not opts & ~flag:
                continue
            v=weight(boxes,amounts,[i],flag,b)
            rank=(-min(v,total-v),i.bit_count(),i,j)
            if best is None or rank<best[0]:
                best=rank,dict(mask=len(can)-1,wanted=i,rows=[i],column=j,flag=flag,allow=True,anchors=[],new=1)
    require(best is not None,'还有不同许可表却无法定位差异')
    candidate=dict(best[1],point_bound=safe)
    pair=partition(boxes,candidate['rows'],candidate['flag'],b,capacity=capacity)
    require(pair is not None,'单行问题不能增加任何一边的分段数')
    return candidate,pair


def values(facts,i):
    return {k:bool(i & (1<<j)) for j,k in enumerate(facts)}


def evidence(r,boxes,q,truth,b):
    """Choose a whole table and check every sentence, not just the highlighted fields."""
    table=[next(cells(v)) for v in boxes[0]]
    misses=[i for i in q['rows'] if not ((1<<table[i])&q['flag'])]
    require((not misses)==truth,'通则或其反例不成立')
    for i,v in enumerate(table):
        b.check(len(r['rules'])+len(r['facts'])+len(r['actions']))
        ctx=values(r['facts'],i)
        decision=values(r['actions'],v)
        require(all(holds(rule,ctx,decision) for rule in r['rules']),'整套许可不能重放原句')
    return dict(count=size(boxes),example=table,possible_exception=None if truth else dict(
        row=misses[0],when=values(r['facts'],misses[0]),choices=values(r['actions'],table[misses[0]])))


def wording(r,q):
    facts=r['facts']
    selected=values(facts,q['wanted'])
    fixed={k:selected[k] for j,k in enumerate(facts) if (1<<j)&q['mask']}
    free=[k for k in facts if k not in fixed]
    op=r['actions'][q['column']]
    ident='rule:'+digest([q['mask'],q['wanted'],op,q['allow']])[:24]
    if len(q['rows'])==1:
        return dict(id=ident,kind='policy',scope='point',situation=state(fixed)+'。',
                    ask='在这种情况下，允许'+op+'吗？',yes='允许'+op,no='不允许'+op)
    how=('允许' if q['allow'] else '不允许')+op
    other=('不允许' if q['allow'] else '允许')+op
    context=('只看“'+state(fixed)+'”的情况。' if fixed else '只看本次讨论的情况。')
    if all(len(term)>1 and term.startswith('有') for term in free):
        context+='这里把'+'、'.join('有没有'+term[1:] for term in free)+'的各种组合都算上。'
    else:
        context+='“'+'”、“'.join(free)+'”各自可能成立，也可能不成立。'
    return dict(id=ident,kind='policy',scope='general',situation=context,
                ask='这些情况都'+how+'吗？',yes='全都'+how,no='至少有一种情况'+other)


def plan(r,d,b,repeats):
    boxes=d['left']
    remaining=size(boxes)
    ceiling=r['support']['worst_questions']+1
    if d['max_cost'] is not None and d['max_cost']>=r['support']['worst_questions']:
        ceiling=min(ceiling,d['max_cost'])
    out=dict(mode='rules',next=None,worst_cost=None,remaining=remaining,metric='questions',
             clear_answer_bound=ceiling,initial_bound_fits=d['max_cost'] is None or d['max_cost']>=ceiling)
    d.update(plan=out,shown=None)
    if d['deferred']:
        out.update(status='blocked',reason='保留整组暂缓，不再用其他问题反推。')
    elif remaining==1:
        d['result']=[next(cells(v)) for v in boxes[0]]
        out.update(status='same')
    elif d['max_cost'] is not None and d['spent']>=d['max_cost']:
        out.update(status='unknown',reason='达到实际提问上限，仍有多种做法。')
    else:
        q,pair=select(r,boxes,b,d['capacity'],room=ceiling-d['spent'])
        require(all(pair),'通则必须同时有支持和反对的完整解释')
        p=wording(r,q)
        if repeats(p,d['history']):
            out.update(status='blocked',reason='无法用不同的问句表达新范围，先复核。')
        else:
            yes,no=pair
            witnesses=dict(yes=evidence(r,yes,q,True,b),no=evidence(r,no,q,False,b))
            s=dict(prompt=p,witnesses=witnesses,cost=1)
            if any(e['origin']=='exercise' for e in d['history']):
                s['prefix']='本轮含模拟答复，结论仅作演练。\n\n'
            s['text']=page(s)
            out.update(status='ask',next=p['id'],constraint=q,after=dict(yes=yes,no=no))
            d['shown']=s
    d['status']=out['status']
    b.check()


def condition(d,event,old):
    value=event['meaning']
    require(event['question']==old['next'] and value in old['after'],'答复不对应当前通则')
    updated=old['after'][value]
    original=size(d['left'])
    left=size(updated)
    require(0<left<original and left==event['witnesses'][value]['count'],'例外筛选的计数不一致')
    event.update(label=event['prompt'][value],original=original,remaining=left,
                 constraint=old['constraint'],unspecified_exception=(
                     event['prompt']['scope']=='general' and value=='no'))
    d['left']=updated
