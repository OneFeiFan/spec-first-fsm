"""Finite set relations and view determinacy with replay of concrete losses."""
from collections import defaultdict
from itertools import product
from math import prod

import z3 as z

from premises import Limit
from relation_solver import at_most
from spec_only import keys, label, require


def validate(m):
    keys(m,'source fields views','fds origin record')
    fields = m['fields']
    require(isinstance(fields,dict) and 1<=len(fields)<=7 and all(label(k) and k.isidentifier() for k in fields),
            '需要 1 至 7 列及字段代号')
    refs, names = [], set()
    for f in fields.values():
        keys(f,'name anchor values','cover')
        refs.append(f['anchor'])
        vals = f['values']
        require(label(f['name']) and f['name'] not in names and f['name'].isprintable(),'请区分各列的名称')
        names.add(f['name'])
        require(isinstance(vals,list) and 1<=len(vals)<=4 and all(label(v) and v.isprintable() for v in vals)
                and len(set(vals))==len(vals),'每列需要 1 至 4 个不同的代称')
        require(type(f.get('cover',False)) is bool,'覆盖标记应为真假')
    if 'origin' in m:
        require(m['origin'] in fields,'原始出处列不存在')

    def columns(xs):
        require(isinstance(xs,list) and xs and len(xs)==len(set(xs)) and set(xs)<=fields.keys(),
                '字段名无效或重复')
    views = m['views']
    require(isinstance(views,list) and 1<=len(views)<=20,'请列出 1 至 20 项合并后需要的结果')
    for item in views:
        keys(item,'anchor columns')
        refs.append(item['anchor'])
        columns(item['columns'])
    deps = m.get('fds',[])
    require(isinstance(deps,list) and len(deps)<=24,'最多 24 条函数依赖')
    for dep in deps:
        keys(dep,'anchor left right')
        refs.append(dep['anchor'])
        columns(dep['left'])
        columns(dep['right'])
    return refs


def project(rows,columns):
    return sorted(set(tuple(r[k] for k in columns) for r in rows))


def audit(m,rows):
    """Independent direct replay of assigned row sets."""
    fields = m['fields']
    require(rows and len(rows)==len(project(rows,sorted(fields))), '原表需为非空、无重复的行集')
    for name,f in fields.items():
        seen = {r[name] for r in rows}
        require(seen<=set(f['values']) and (not f.get('cover') or seen==set(f['values'])), '值域或覆盖要求受损')
    for dep in m.get('fds',[]):
        seen = {}
        for r in rows:
            src,dst = [tuple(r[k] for k in dep[key]) for key in ('left','right')]
            require(seen.setdefault(src,dst)==dst,'违反函数依赖')


class Space:
    """Two independent source tables. Each Boolean says one tuple is present."""
    def __init__(self,m,ctx):
        self.m, self.ctx = m,ctx
        self.fields = sorted(m['fields'])
        domains = [m['fields'][k]['values'] for k in self.fields]
        size = prod(map(len,domains))
        if size>128:
            raise Limit('可能的单行超过 128 种，请缩小同一问题所需的列和值域')
        self.rows = [dict(zip(self.fields,t)) for t in product(*domains)]
        self.s = z.Solver()
        self.columns = {}
        self.bits = [[z.Bool(f'source_{j}_{i}') for i in range(size)] for j in range(2)]
        ctx.b.check(size)
        for bits in self.bits:
            self.s.add(z.Or(*bits))
        for k,f in m['fields'].items():
            if f.get('cover',False):
                for a,b in self.projection([k]):
                    self.s.add(a,b)
        # For each represented determinant there may be at most one output tuple.
        for dep in m.get('fds',[]):
            ctx.b.check(size)
            groups = defaultdict(lambda:defaultdict(list))
            for i,r in enumerate(self.rows):
                left,right = [tuple(r[k] for k in dep[side]) for side in ('left','right')]
                groups[left][right].append(i)
            for group in groups.values():
                for atoms in self.bits:
                    self.s.add(at_most([z.Or(*(atoms[i] for i in indexes)) for indexes in group.values()],1))

    def projection(self,fields):
        # Each expression corresponds to one distinct projected tuple.
        key = tuple(sorted(fields))
        if key not in self.columns:
            self.ctx.b.check(1+len(self.rows)*len(key))
            cells = defaultdict(list)
            for i,r in enumerate(self.rows):
                cells[tuple(r[k] for k in key)].append(i)
            self.columns[key] = [tuple(z.Or(*(atoms[i] for i in indexes)) for atoms in self.bits)
                                 for indexes in cells.values()]
        return self.columns[key]

    def same(self,columns):
        self.ctx.b.check(1+len(self.rows))
        return z.And(*(a==b for a,b in self.projection(columns)))

    def _decode(self,model,views,target):
        result = []
        for vector in self.bits:
            rows = [r for x,r in zip(vector,self.rows) if z.is_true(model.eval(x,model_completion=True))]
            audit(self.m,rows)
            result.append(rows)
        a,b = result
        self.ctx.b.check((len(a)+len(b))*(len(views)+1))
        require(all(project(a,v)==project(b,v) for v in views),'两个输出不同，不能说明信息丢失')
        require(project(a,target)!=project(b,target),'没有重现来源区别')
        return dict(tables=result,query=list(target),answers=[[list(t) for t in project(r,target)] for r in result],
                    visible=[dict(columns=list(v),rows=[list(t) for t in project(a,v)]) for v in views],
                    total=len(a)+len(b))

    def differing(self,views,target,*,smallest=True):
        """Assume satisfiability of one source was checked by caller before interpreting None."""
        s = self.s
        s.push()
        try:
            for cols in views:
                s.add(self.same(cols))
            s.add(z.Not(self.same(target)))
            if not self.ctx.sat(s):
                return None
            model = s.model()
            if smallest:
                all_bits = self.bits[0]+self.bits[1]
                lo,hi = 2,sum(z.is_true(model.eval(x,model_completion=True)) for x in all_bits)
                while lo<hi:
                    mid = (lo+hi)//2
                    s.push()
                    try:
                        s.add(at_most(all_bits,mid))
                        if self.ctx.sat(s):
                            hi,model = mid,s.model()
                        else:
                            lo = mid+1
                    finally:
                        s.pop()
            return self._decode(model,views,target)
        finally:
            s.pop()
