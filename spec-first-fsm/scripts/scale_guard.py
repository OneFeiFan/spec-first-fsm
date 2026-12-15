"""Nonnegative rational quantities attached to a single interview scene.

Exact positive ratios and closed one-field bounds only. Variables are scoped
by the modeler, not inferred from a unit name or an isolated numeral.
"""
from fractions import Fraction
import re

from reply_review import _explicit_hold, release_pause, tentative_quote
from spec_only import keys, label, require


def number(x):
    require((type(x) is int and 0 <= x < 10**18) or
            (type(x) is str and re.fullmatch(r'[0-9]{1,18}(?:/[1-9][0-9]{0,17}|\.[0-9]{1,18})?',x)),
            '用非负整数、有限小数或分数的字符串记录精确读数')
    return Fraction(x)


def parse_term(fields,t):
    require(isinstance(t,list) and t and (len(t)==4 if t[0]=='ratio' else len(t)==3)
            and t[0] in ('ratio','ge','le','eq') and all(k in fields for k in t[1:-1]),
            '请写一个值、上下界或明确方向的比例')
    k=number(t[-1])
    if t[0]=='ratio':
        require(k>0 and fields[t[1]]['dimension']==fields[t[2]]['dimension'],
                '换算要求相同量纲和正比例')
    return (*t[:-1],k)


def bounds(fields,terms,b,*,decisions=()):
    """Return exact inclusive intervals per field, or None if infeasible.

    All terms here have already been validated; use parse_term at intake.
    """
    graph={k:[] for k in fields}
    limits={k:[] for k in fields}
    for op,x,k,value in decisions:
        limits[x].append((op if value else {'eq':'ne','ge':'lt','le':'gt'}[op],k))
    for t in terms:
        b.check()
        if t[0]=='ratio':
            _,v,u,k=t
            graph[u].append((v,k))
            graph[v].append((u,1/k))
        else:
            sense,x,k=t
            limits[x].append((sense,k))
    result={}
    for root in graph:
        if root in result:
            continue
        weights={root:Fraction(1)}
        pending=[root]
        lo,hi=Fraction(0),None
        excluded=set()
        while pending:
            x=pending.pop()
            w=weights[x]
            b.check(1+len(graph[x])+len(limits[x]))
            for y,k in graph[x]:
                if y not in weights:
                    weights[y]=w*k
                    pending.append(y)
                elif weights[y]!=w*k:
                    # The only nonnegative solution on a cycle with product !=1 is zero.
                    hi=Fraction(0)
            for sense,value in limits[x]:
                if sense in ('gt','lt','ne'):
                    excluded.add(value/w)
                if sense in ('eq','ge','gt'):
                    lo=max(lo,value/w)
                if sense in ('eq','le','lt'):
                    hi=value/w if hi is None else min(hi,value/w)
        # A non-degenerate rational interval survives finitely many exclusions.
        # Use the closed hull only for display, not as a concrete witness.
        if hi is not None and (lo>hi or lo==hi and lo in excluded):
            return None
        for x,w in weights.items():
            result[x]=[str(lo*w),None if hi is None else str(hi*w)]
    return result


def read_scale(model,old,b):
    require('scale' in model,'请在模型中说明各量的参照物、单位和原话')
    sc=model['scale']
    keys(sc,'fields facts','links')
    if old:
        require(old['model'].get('scale',{}).get('links',{})==sc.get('links',{}),
                '不能悄悄改变旧读数与是非判断的对应关系')
    fields=sc['fields']
    require(isinstance(fields,dict) and 1<=len(fields)<=48,'一次处理 1 至 48 个量')
    labels=set()
    for k,v in fields.items():
        keys(v,'name dimension unit')
        require(k.isidentifier() and all(label(x) and x.isprintable() for x in v.values())
                and (v['name'],v['unit']) not in labels,'各量须有不同编号、可区分的名称、量纲和单位')
        labels.add((v['name'],v['unit']))
    history=sc['facts']
    require(isinstance(history,list) and len(history)<=128,'每个片段最多 128 条数量记录')
    if old:
        prev=old['model'].get('scale',{})
        require(all(fields.get(k)==v for k,v in prev.get('fields',{}).items()) and
                history[:len(prev.get('facts',[]))]==prev.get('facts',[]),'不要改动历史的参照物、单位或原话标注')
    data=model['data']
    sources={'opening':data['opening'],**{r['id']:r['reply'] for r in data['turns']}}
    seen=set()
    active={}
    replaced={}
    last=-1
    for r in history:
        b.check()
        keys(r,'id status turn quote','term field replaces')
        tv,q,k,kind=r['turn'],r['quote'],r['id'],r['status']
        require(label(k) and k.isidentifier() and k not in seen and tv in sources and
                label(q) and q in sources[tv] and kind in ('given','interpretation','defer','withdraw'),
                '数量记录须有唯一编号、口径和对应轮次的原文')
        seen.add(k)
        turn=list(sources).index(tv)
        require(turn>=last,'请按轮次记录新口径')
        last=turn
        before=r.get('replaces')
        src=sources[tv]
        if 'replaces' in r:
            require(before in active,'需要明确指出一项仍有效的旧记录')
        if kind=='withdraw':
            require(before and 'term' not in r and 'field' not in r,'撤回应只指明被撤销的旧项')
            if active[before]['status']=='defer':
                require(src.strip()==q.strip() and release_pause(q),'恢复须有独立明确的解除暂缓原话')
            else:
                require(not tentative_quote(src,q) and re.fullmatch(
                    r'(?:我们?)?(?:现在|正式)?(?:撤回|撤销|取消|收回)(?:上一条|上次的?|之前的?|这条|原来的?)?(?:要求|说法|决定|限制|规定)?[。！!]?',
                    src.strip()) and src.strip()==q.strip(),'需要完整明确的撤回原话')
            del active[before]
            replaced[before]=k
            continue
        if kind=='defer':
            require(not before and 'term' not in r and r.get('field') in fields and
                    _explicit_hold({tv:dict(original=src)},[dict(turn=tv,quote=q)]),'须有明确暂缓的原话，不填取值或撤销其他选择')
        else:
            require('term' in r and 'field' not in r,'单条已知结果或解释用一个式子表示')
            parse_term(fields,r['term'])
            if kind=='given':
                require(not tentative_quote(src,q),'数量依据含疑问或尚未确定')
            if before:
                prior=active[before]
                require(prior['status']!='defer' and (kind=='given' or prior['status']=='interpretation')
                        and prior['term'][1:-1]==r['term'][1:-1],'解释不能覆盖决定，换参照对象请明确处理旧要求')
                del active[before]
                replaced[before]=k
        active[k]=r
    return fields,active,replaced


def _limits(fields,tagged,b):
    raw=bounds(fields,[t for _,t in tagged],b)
    if raw is not None:
        return dict(feasible=True,ranges=raw)
    # A deletion-minimal conflicting subset with stable source pointers.
    core=list(tagged)
    for term in tagged:
        reduced=[v for v in core if v[0]!=term[0]]
        if bounds(fields,[t for _,t in reduced],b) is None:
            core=reduced
    return dict(feasible=False,conflict=[k for k,_ in core])


def _disjoint(a,c):
    return (a[1] is not None and Fraction(a[1])<Fraction(c[0]) or
            c[1] is not None and Fraction(c[1])<Fraction(a[0]))


def _affected(held,tagged,b):
    scope=set(held)
    while True:
        b.check(1+len(tagged))
        now=set(scope)
        for _,t in tagged:
            if t[0]=='ratio' and scope.intersection(t[1:3]):
                scope.update(t[1:3])
        if now==scope:
            return scope


def check_pairs(model,old,b):
    """Two feasibility checks per branch. A rejected number never grants the alternative."""
    fields,active,replaced=read_scale(model,old,b)
    held={v['field'] for v in active.values() if v['status']=='defer'}
    def facts(status):
        return [(k,parse_term(fields,r['term'])) for k,r in active.items() if r['status']==status]
    given,extra=facts('given'),facts('interpretation')
    actual=_limits(fields,given,b)
    trial=_limits(fields,given+extra,b) if extra else actual
    report=dict(active=list(active),replaced=replaced,derived=actual,conditional=trial,questions={})
    for key,q in model['questions'].items():
        require('measure' in q,'同一批数量比较的每个问题都须注明要核对的读数')
        v=q['measure']
        keys(v,'observe shared options')
        watch=v['observe']
        require(isinstance(watch,list) and watch and len(set(watch))==len(watch) and set(watch)<=fields.keys(),
                '请指定要看差异的量')
        require(isinstance(v['options'],list) and len(v['options'])==2,'请分别写出两个选项的读数或换算')
        def group(prefix,terms):
            require(isinstance(terms,list) and len(terms)<=64,'场景或选项最多列出 64 个式子')
            return [(prefix+str(i),parse_term(fields,t)) for i,t in enumerate(terms,1)]
        shared=group('scene.',v['shared'])
        options=[group('side'+str(i)+'.',ts) for i,ts in enumerate(v['options'],1)]
        require(all(options),'每一边都要给出具体的读数或比例')
        point=report['questions'][key]=dict(sides=[])
        related=_affected(held,given+extra+shared+options[0]+options[1],b)
        involved=set(watch)|{k for _,t in shared+options[0]+options[1] for k in t[1:-1]}
        if related&involved:
            point.update(status='deferred',fields=sorted(related&involved))
            continue
        for branch in options:
            real=_limits(fields,given+shared+branch,b)
            hypo=_limits(fields,given+extra+shared+branch,b) if extra else real
            point['sides'].append(dict(derived=real,conditional=hypo))
        left,right=point['sides']
        if not all(r['derived']['feasible'] for r in point['sides']):
            point['status']='incompatible'
        elif not all(r['conditional']['feasible'] for r in point['sides']):
            point['status']='check_interpretation'
        else:
            diff=[k for k in watch if _disjoint(left['derived']['ranges'][k],right['derived']['ranges'][k])]
            point.update(status='distinct' if diff else 'undetermined',different=diff)
    return report


class Projection:
    """Require one shared numerical witness for every readout of a Boolean world."""

    def __init__(self,m,report,b):
        self.fields=m['scale']['fields']
        self.links={}
        self.b=b
        self.cache={}
        self.contexts={}
        links=m['scale'].get('links',{})
        require(isinstance(links,dict) and set(links)<=m['axes'].keys(),'读数没有对应的决定')
        for name,t in links.items():
            parsed=parse_term(self.fields,t)
            require(parsed[0]!='ratio','请用单一读数判断真或假')
            self.links[name]=parsed
        def terms(facts):
            return [parse_term(self.fields,t) for t in facts]
        current=[v for v in m['scale']['facts'] if v['id'] in report['active']]
        self.given=terms(x['term'] for x in current if x['status']=='given')
        self.assumed=terms(x['term'] for x in current if x['status']=='interpretation')
        protected=_affected({v['field'] for v in current if v['status']=='defer'},
                            [(None,t) for t in self.given+self.assumed],b)
        self.held_axes={k for k,v in self.links.items() if v[1] in protected}
        if self.links:
            for key,q in m['questions'].items():
                v=q['measure']
                self.contexts[key,None]=terms(v['shared'])
                for i,ts in enumerate(v['options']):
                    self.contexts[key,i]=self.contexts[key,None]+terms(ts)

    def fits(self,x,key=None,side=None,assume=False):
        if not self.links:
            return True
        bits=tuple(x[k] for k in self.links)
        self.b.check(1+len(bits))
        token=(bits,key,side,assume)
        if token not in self.cache:
            decisions=[(*t,v) for t,v in zip(self.links.values(),bits)]
            terms=self.given+(self.assumed if assume else [])+self.contexts.get((key,side),[])
            self.cache[token]=bounds(self.fields,terms,self.b,decisions=decisions) is not None
        return self.cache[token]
