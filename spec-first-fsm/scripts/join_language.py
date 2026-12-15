"""Nonrecursive target rules over binary links, with independent ground evaluation."""
from itertools import combinations

from premises import Limit
from relation_language import ends, paths, traces
from spec_only import require


def clauses(m, b, *, hops=2, reuse=False, maximum=128):
    """Path atoms, union/intersection/difference, and one shared existential variable."""
    require(type(maximum) is int and 1<=maximum<=2048,'候选上限须为 1 至 2048')
    require(type(reuse) is bool,'路径复用标记应为真假')
    atoms = paths(m,hops,b,reuse=reuse)
    rules = []

    def add(op, *args, at=None):
        b.check()
        if len(rules) >= maximum:
            raise Limit('关系候选太多，请先缩小关联范围')
        row = dict(op=op, paths=[list(p) for p in args])
        if at is not None:
            row['at'] = list(at)
        rules.append(row)

    for p in atoms:
        add('path',p)
    for p,q in combinations(atoms,2):
        add('either',p,q)
        add('both',p,q)
        add('except',p,q)
        add('except',q,p)
        for i in range(1,len(p)):
            for j in range(1,len(q)):
                if ends(m,p[i-1])[1]==ends(m,q[j-1])[1]:
                    add('shared',p,q,at=(i,j))
    return rules


def ground(rule, facts, x, y, b):
    """Keep all ground derivations, including separate existential choices on each side."""
    rows = [[xs for xs in traces(facts,p,b,start=x) if xs[-1]==y] for p in rule['paths']]
    op = rule['op']
    if op=='path':
        return bool(rows[0])
    if op=='either':
        return any(rows)
    if op=='both':
        return all(rows)
    if op=='except':
        return bool(rows[0]) and not rows[1]
    require(op=='shared','未知规则')
    i,j = rule['at']
    return bool({t[i] for t in rows[0]} & {t[j] for t in rows[1]})


def explain(m,rule):
    def phrase(path,n=None):
        parts=[]
        for i,e in enumerate(path,1):
            k = e.removeprefix('~')
            parts.append(('反查' if e.startswith('~') else '查')+'「'+m['links'][k]['name']+'」'
                         + ('〔同一对象〕' if n==i else ''))
        return ' → '.join(parts)
    paths = rule['paths']
    if len(paths)==1:
        return phrase(paths[0])
    if (rule['op'] in ('shared','both') and all(len(p)==2 for p in paths)
            and paths[0][0]==paths[1][0] and all(not e.startswith('~') for p in paths for e in p)):
        link = m['links'][paths[0][0]]
        names = '和'.join('「'+m['links'][p[1]]['name']+'」' for p in paths)
        kind = m['types'][link['to']]
        who = '同一' + kind if rule['op']=='shared' else '不同' + kind + '也可以分别'
        if rule['op']=='shared':
            return f"在「{link['name']}」中，必须有{who}同时满足{names}两项条件"
        return f"在「{link['name']}」中，{who}满足{names}两项条件"
    at = rule.get('at',[None,None])
    x,y = [phrase(p,n) for p,n in zip(paths,at)]
    return {'either':f'{x} 或 {y}，至少一条能找到',
            'both':f'{x} 和 {y} 都能找到，中间人或物可以不同',
            'except':f'{x} 能找到，{y} 找不到',
            'shared':f'{x} 和 {y} 都能找到，且标记处是同一个'}[rule['op']]
