"""Count deterministic joint permissions by their actual factual dependence.

Every raw input must have a nonempty set of joint outputs. No assumption
that the simplest completion is the correct policy. No permission adoption.
"""
from functools import lru_cache
from math import prod

from permission_table import cells
from spec_only import require


def blocks(n,allowed,b):
    """Common outputs for each projection of the input row, including the empty projection."""
    tables=[]
    for support in range(1<<n):
        b.check(len(allowed))
        table={}
        for row,outputs in enumerate(allowed):
            addr=row & support
            table[addr]=table.get(addr,outputs) & outputs
            if not table[addr]:
                table={}
                break
        tables.append(table)
    return tables


def invert(n,at_most,b):
    """Subset-lattice Möbius inversion. Remove functions ignoring each coordinate once."""
    exact=list(at_most)
    for i in range(n):
        b.check(len(exact))
        for s in range(len(exact)):
            if s & (1<<i):
                exact[s]-=exact[s^(1<<i)]
    require(min(exact)>=0 and sum(exact)==at_most[-1],'按依赖分解后的计数不一致')
    return exact


def distribution(n,tables,b,*,condition=None):
    totals=[]
    for idx,t in enumerate(tables):
        b.check(1+len(t))
        if not t:
            totals.append(0)
            continue
        count=prod(mask.bit_count() for mask in t.values())
        if condition is not None:
            row,truth=condition
            affected=t[row & idx]
            count=count//affected.bit_count()*(truth & affected).bit_count()
        totals.append(count)
    return invert(n,totals,b)


def minimal(exact,b):
    result=[]
    for mask,count in enumerate(exact):
        b.check(1+len(result))
        if count and not any((part & mask)==part for part in result):
            result.append(mask)
    return result


def strategy(flags,b):
    """Worst number of singleton action questions needed at a *single* fact valuation."""
    @lru_cache(maxsize=None)
    def cost(options):
        b.check(1+len(flags))
        if options.bit_count()==1:
            return 0,()
        require(options,'空输入行不能当作已决定')
        scores={}
        for j,flag in enumerate(flags):
            yes,no=flag & options,options & ~flag
            if yes and no:
                scores[j]=1+max(cost(yes)[0],cost(no)[0])
        best=min(scores.values())
        return best,tuple(j for j,v in scores.items() if v==best)
    return cost


def choose(tables,frontier,allowed,flags,cost,b):
    """Minimax first, then separate simple policies if possible, then balance all policies."""
    total=prod(v.bit_count() for v in allowed)
    pool=[]
    simple_count=0
    for mask in frontier:
        row=tables[mask]
        # Minimal nonempty projections are disjoint as sets of functions.
        count=prod(v.bit_count() for v in row.values())
        simple_count+=count
        pool.append((mask,row,count))
    best=None
    for i,v in enumerate(allowed):
        depth,possible=cost(v)
        for j in possible:
            b.check(1+len(pool))
            yes=total//v.bit_count()*(flags[j]&v).bit_count()
            simple=0
            for mask,row,count in pool:
                group=row[i&mask]
                simple+=count//group.bit_count()*(group&flags[j]).bit_count()
            rank=(-min(simple,simple_count-simple),-min(yes,total-yes),i.bit_count(),i,j)
            if best is None or rank<best[0]:
                best=rank,i,j,yes,simple
    return best


def witness(space,row,j,options,flag):
    yes=options & flag
    no=options & ~flag
    space.b.check(yes.bit_count()*no.bit_count())
    _,u,v=min(((p^q).bit_count(),p,q) for p in cells(yes) for q in cells(no))
    a=space.decode(row*space.width+u,space.tests)
    b=space.decode(row*space.width+v,space.tests)
    changed=[op for op in space.ops if a['permissions'][op]!=b['permissions'][op]]
    target=space.ops[j]
    require(a['permissions'][target] and not b['permissions'][target] and a['facts']==b['facts'],
            '对照必须只问相同现场中的一个许可')
    return dict(row=row,when=a['facts'],action=target,yes=a['permissions'],no=b['permissions'],
                coupled=[k for k in changed if k!=target])


def analyze(p):
    b=p.b
    n=len(p.facts)
    allowed=[m for _,_,m in p.scenarios()]
    require(all(allowed),'有原始情境被排除，不能用过滤后的表推断哪些事实足够')
    flags=[p.actions[k]&p.block for k in p.ops]
    tables=blocks(n,allowed,b)
    totals=distribution(n,tables,b)
    frontier=minimal(totals,b)
    total=sum(totals)
    simple=sum(totals[i] for i in frontier)
    cost=strategy(flags,b)
    depths=[cost(m)[0] for m in allowed]
    result=dict(status='counted',policies=total,minimal_policies=simple,
                others=total-simple,worst_questions=sum(depths),depths=depths,
                hard_cases=sum(v>0 for v in depths),rows=allowed,probe=None)
    split=choose(tables,frontier,allowed,flags,cost,b)
    if split:
        _,i,j,count,portion=split
        positive=distribution(n,tables,b,condition=(i,flags[j]))
        require(all(x<=z for x,z in zip(positive,totals)) and sum(positive)==count and
                sum(positive[k] for k in frontier)==portion,'问题分支与依赖计数不一致')
        probe=witness(p,i,j,allowed[i],flags[j])
        probe.update(positive=count,negative=total-count,minimal_yes=portion,minimal_no=simple-portion)
        result['probe']=probe
    else:
        require(total==1,'多种规定却没有区分例')
    result['dependencies']=[]
    for mask,count in enumerate(totals):
        if not count:
            continue
        entry=dict(fields=[k for i,k in enumerate(p.facts) if (1<<i)&mask],
                   count=count,minimal=mask in frontier)
        if split:
            entry.update(yes=positive[mask],no=count-positive[mask])
        if entry['minimal']:
            # One complete example using this projection. Include all joint
            # choices even though the first question asks about a single bit.
            first={key:next(cells(opts)) for key,opts in tables[mask].items()}
            entry['assignment']=[first[i&mask] for i in range(len(allowed))]
            require(all(u & (1<<v) for u,v in zip(allowed,entry['assignment'])),
                    '生成的完整例子不满足全部情境')
        result['dependencies'].append(entry)
    return result

def lines(r):
    if r['status']!='counted':
        return ['','已暂停整套规则计数。'+r['reason']]
    def compact(n):
        return str(n) if n<10**12 else '一个 '+str(len(str(n)))+' 位数，完整值见 permission.json'
    # Avoid adding another question on this internal page.
    total=compact(r['policies'])
    heads=[item for item in r['dependencies'] if item['minimal']]
    out=['','## 在这些假设下还剩多少种办法','',
         f"每一种事实组合都要给全部动作一套确定答复。允许不同事实组合各自决定。完整办法的数量为 {total}。",
         '如果每次只决定一个现场中的一个动作，每次都得到明确答复，'
         f"覆盖全部未定项的最优策略在最坏情况下要问 {r['worst_questions']} 次。"
         '这是假定每个现场都可能出现、只问具体情形时的成本。请先核实通用规则，不要逐条照问。',
         '','以下选择只保留一组不能再少的事实。每行都至少有一种能解释原话的办法。','']
    for row in heads[:6]:
        core='、'.join('“'+x+'”' for x in row['fields']) or '不用区分任何事实'
        out.append('- '+core+'。办法数为 '+compact(row['count'])+'。')
    if len(heads)>6:
        out+=['','其余依赖组合见 permission.json。']
    if r['others']:
        out+=['','还有使用更多条件的办法，不能默认最省条件的做法就正确。']
    if r['probe']:
        q=r['probe']
        out+=['', '只决定下方那一个具体情况。若允许，仍相容的办法数为 '+compact(q['positive'])+
              '。若拒绝，仍相容的办法数为 '+compact(q['negative'])+'。没有把各种办法看成等概率。']
    return out
