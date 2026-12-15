"""Shared completions for all labels on a single observed relation table."""
import z3 as z

from learn_rules import check_quote
from relation_language import validate
from join_language import ground
from review_scope import check
from spec_only import keys, label, require


def _edge_pair(pair, a, b):
    require(isinstance(pair,list) and len(pair)==2 and all(type(i) is int for i in pair)
            and 0<=pair[0]<a and 0<=pair[1]<b, '关系下标超出已知对象数')
    return tuple(pair)


def _check_evidence(m, review, budget):
    """Check every constraint used even in given_only, after review_scope checks active references."""
    hard = [r for r in m['records'].values() if r['basis']=='given']
    hard.extend(m.get('laws', ()))
    # A plain set-valued link names a field. Other multiplicities restrict all completions.
    hard.extend(link for link in m['links'].values()
                if any(link.get(side, 'set') != 'set' for side in ('out', 'back')))
    if review is not None:
        claims = {x['id']:x for x in review['claims']}
        data = review['data']
        turns = {'opening':data['opening'],**{t['id']:t['reply'] for t in data['turns']}}
    for q in dict.fromkeys(row['anchor'] for row in hard):
        text = m['source']
        if review is not None:
            key = m['record']['anchors'][q]
            require(claims[key]['kind']=='stated' and key not in review['pending']['tentative'],
                    '给定记录、关系约束和数量限制须有明确陈述')
            where = {row['turn'] for row in review['origins'][key] if q in row['quote']}
            require(len(where)==1,'同一引文出现多轮，请重新定位证据')
            text = turns[where.pop()]
        check_quote(text,q,budget)


def parse(m, scope, ctx, review):
    keys(m,'source types links task records','laws record')
    core = {k:v for k,v in m.items() if k!='records'}
    validate(core,ctx.b)
    require(m['task']['ask'].isprintable() and label(m['task']['ask'].rstrip('。？?'))
            and not any(c in m['task']['ask'].rstrip('。？?') for c in '？?'), '请只列一问')
    require(type(scope) is int and 1<=scope<=4, '每类对象最多 1 至 4 个')
    records, task = m['records'],m['task']
    require(isinstance(records,dict) and len(records)<=128 and all(label(k) and k.isidentifier() for k in records),
            '每条观察表需要一个编号，最多 128 张')
    refs = [x['anchor'] for x in [task,*m['links'].values(),*m.get('laws',[])]]
    for k,r in records.items():
        ctx.b.check()
        keys(r,'anchor basis counts facts labels')
        refs.append(r['anchor'])
        require(r['basis'] in ('given','assumed'), '观察表需要给定或假设的说明')
        n = r['counts']
        require(isinstance(n,dict) and n.keys()==m['types'].keys()
                and all(type(x) is int and 0<=x<=scope for x in n.values()),'完整列出每类对象数，不得大于比较范围')
        require(isinstance(r['facts'],dict) and r['facts'].keys()<=m['links'].keys(),'表内存在未知关系')
        for field,info in r['facts'].items():
            ctx.b.check()
            keys(info,'yes','no closed')
            link = m['links'][field]
            seen = set()
            require(type(info.get('closed',False)) is bool and not (info.get('closed') and info.get('no')),
                    '完整名单不得另外标注排除项')
            for key in ('yes','no'):
                items = info.get(key,[])
                require(isinstance(items,list),'关系列表无效')
                for pair in items:
                    ctx.b.check()
                    val = _edge_pair(pair,n[link['from']],n[link['to']])
                    require(val not in seen,'同一关系真值重复或相反')
                    seen.add(val)
        labels = r['labels']
        require(isinstance(labels,list) and labels,'观察表至少要有一个实际判断')
        pairs = set()
        for arr in labels:
            ctx.b.check()
            require(isinstance(arr,list) and len(arr)==3 and type(arr[2]) is bool,'判断需写明两个对象和是否应命中')
            p = _edge_pair(arr[:2],n[task['from']],n[task['to']])
            require(p not in pairs,'同一表内同一对象对出现多个答案')
            pairs.add(p)
    gate = check(m,review,refs)
    if gate['probe']:
        _check_evidence(m,review,ctx.b)
    return core, gate


def expression(d, rule, x, y):
    """Both branches see the same world and the same pair of objects."""
    d.ctx.b.check()
    vals = [d.image(tuple(p),x)[y] for p in rule['paths']]
    op = rule['op']
    if op=='path':
        return vals[0]
    if op=='either':
        return z.Or(*vals)
    if op=='both':
        return z.And(*vals)
    if op=='except':
        return z.And(vals[0],z.Not(vals[1]))
    require(op=='shared', '未知规则')
    clauses = []
    for k in d.ar:
        terms = []
        for p,a in zip(rule['paths'],rule['at']):
            terms.extend([d.image(tuple(p[:a]),x)[k],d.image(tuple(p[a:]),k)[y]])
        clauses.append(z.And(*terms))
    return z.Or(*clauses)


class Sample:
    """All objects of each type are named, even if some facts about them are missing."""
    def __init__(self, d, r):
        """The caller owns a push/pop scope enclosing this table only."""
        self.r = r
        self.space = d
        self.closed = all(r['facts'].get(k,{}).get('closed') for k in d.table)
        s = d.s
        for name, num in r['counts'].items():
            for i,x in enumerate(d.live[name]):
                s.add(x == (i<num))
        for field, info in r['facts'].items():
            for (x,y), bit in d.table[field].items():
                d.ctx.b.check()
                if [x,y] in info['yes']:
                    s.add(bit)
                elif info.get('closed') or [x,y] in info.get('no',[]):
                    s.add(z.Not(bit))

    def replay(self, world, rule, good):
        r, b = self.r, self.space.ctx.b
        require(r['counts']==world['counts'],'补全时不得更换对象')
        for k,info in r['facts'].items():
            edges = world['facts'][k]
            b.check(1+len(edges))
            require(all(p in edges for p in info['yes']) and not any(p in edges for p in info.get('no',[]))
                    and (not info.get('closed') or len(edges)==len(info['yes'])),'补全时已知关系被改写')
        actual = [ground(rule,world['facts'],x,y,b) for x,y,t in r['labels']]
        violated = [i for i,v in enumerate(actual) if v!=r['labels'][i][2]]
        require(bool(violated)!=good,'补全后的标签重放不一致')
        return dict(world=world, labels=actual, wrong=violated)

    def witness(self, cond, rule, good):
        d = self.space
        d.s.push()
        try:
            d.s.add(cond)
            if d.ctx.sat(d.s):
                return self.replay(d.decode(d.s.model()),rule,good)
            return None
        finally:
            d.s.pop()

    def test(self, rule):
        d = self.space
        if self.closed:
            # Complete relations have exactly one possible value at every cell.
            # The enclosing caller has already established their consistency.
            w = dict(counts=self.r['counts'],facts={k:t['yes'] for k,t in self.r['facts'].items()})
            actual = [ground(rule,w['facts'],x,y,d.ctx.b) for x,y,_ in self.r['labels']]
            wrong = [i for i,t in enumerate(actual) if t!=self.r['labels'][i][2]]
            report = dict(world=w,labels=actual,wrong=wrong)
            if wrong:
                return dict(status='excluded',fit=None,miss=report,core=wrong[:1])
            return dict(status='robust',fit=report,miss=None)
        terms = [expression(d,rule,x,y)==want for x,y,want in self.r['labels']]
        valid = z.And(*terms)
        hit = self.witness(valid,rule,True)
        miss = self.witness(z.Not(valid),rule,False)
        require(hit or miss, '背景关系没有一致的补全')
        out = dict(status='excluded' if not hit else 'contingent' if miss else 'robust',fit=hit, miss=miss)
        if not hit:
            # Deletion-based minimal incompatible label set for this single policy.
            active = list(range(len(terms)))
            for skip in range(len(terms)):
                d.ctx.b.check()
                candidate = [i for i in active if i!=skip]
                d.s.push()
                try:
                    d.s.add(*(terms[i] for i in candidate))
                    if not d.ctx.sat(d.s):
                        active = candidate
                finally:
                    d.s.pop()
            require(active,'标签冲突实际上是背景无解')
            out['core'] = active
        return out
