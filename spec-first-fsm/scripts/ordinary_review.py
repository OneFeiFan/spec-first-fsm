"""Choose a small working set of individual decisions to cover independent ordinary outcomes.

Ordinary outcomes and the semantic links are reviewed input. An edge is not a
claim that a whole workflow has been specified. The leading decision remains
first, even if it handles an exception with no ordinary counterpart.
"""
from spec_only import label,keys,require
from reply_review import _explicit_hold,tentative_quote


def augment(matching,links,q):
    """Try one augmenting path, rematching earlier questions if necessary."""
    visited=set()
    def visit(key):
        for unit in links[key]:
            if unit in visited:
                continue
            visited.add(unit)
            if unit not in matching or visit(matching[unit]):
                matching[unit]=key
                return True
        return False
    return visit(q)


def deficit(units,links,matched):
    """All unmatched outcomes, plus matched outcomes reachable by alternating paths."""
    left=set(units)-matched.keys()
    right=set()
    while True:
        adjacent={k for k,v in links.items() if left.intersection(v)}
        if adjacent==right:
            break
        left.update(u for u,q in matched.items() if q in adjacent)
        right=adjacent
    size=len(left)-len(right)
    require(size==len(units)-len(matched),'未能还原独立问题缺口')
    return dict(outcomes=sorted(left),questions=sorted(right),missing=size)


def choose(units,links,limit,pinned):
    """Keep pinned decisions, then take independent ones in order, then fill slack."""
    kept=list(links)[:pinned]
    full={}
    order=[*links]
    before=0
    protected=0
    choices={}
    for i,key in enumerate(order):
        new=augment(full,links,key)
        if i<pinned:
            protected=len(full)
        elif new and len(kept)<limit:
            kept.append(key)
        if i<limit:
            before=len(full)
        if len(kept)<limit or key in kept:
            choices=dict(full)
    remaining=[k for k in order if k not in kept]
    included=set(kept+remaining[:limit-len(kept)])
    batch=[k for k in order if k in included]
    require(len(choices)==min(len(full),protected+limit-pinned)
            and len(set(choices.values()))==len(choices)
            and all(q in included and u in links[q] for u,q in choices.items()),
            '保留问题与覆盖证据不一致')
    return dict(agenda=batch,reserve=[k for k in order if k not in included],
                assignment=choices,original=before,maximum=len(choices),total=len(full),
                missing_from_batch=sorted(set(units)-choices.keys()),
                unaddressed=sorted(set(units)-{u for targets in links.values() for u in targets}),
                shortfall=deficit(units,links,full))


def review(record,cards):
    info=cards['ordinary']
    keys(info,'outcomes links limit','pin')
    outcomes=info['outcomes']
    require(isinstance(outcomes,dict) and 1<=len(outcomes)<=128,'每次列 1 至 128 个日常结果')
    acts={}
    cues=record['ordinary_cues']
    covered=set()
    final={}
    checks=set()
    for k,r in outcomes.items():
        keys(r,'clause quote deliver','status basis')
        require(label(k) and k.isidentifier() and label(r['deliver']) and r['deliver'] not in checks,
                '给每个结果不同的编号和描述')
        checks.add(r['deliver'])
        clause=record['clauses'][r['clause']]
        text=clause['quote']
        anchor=r['quote']
        require(label(anchor) and anchor in text and text.find(anchor)==text.rfind(anchor),
                '给出原句中唯一的连续片段，重复出现时请补足上下文')
        start=clause['start']+text.index(anchor)
        covered.update(c['id'] for c in cues if c['clause']==r['clause'] and
                       start<=c['start']<c['end']<=start+len(anchor))
        status=r.get('status','open')
        require(status in ('open','fixed','outside','deferred') and ('basis' in r)==(status!='open'),
                '已定、排除和暂缓分别要有依据')
        if status=='open':
            require(k not in cards.get('settled',[]) and cards['known'].get(k,{}).get('status') not in ('given','out'),
                    '不能重开同编号的已定或范围外事项')
            acts[k]=r
        else:
            ref=r['basis']
            keys(ref,'clause quote')
            src=record['clauses'][ref['clause']]
            q=ref['quote']
            require(label(q) and q in src['quote'] and not src.get('trailing_check'),'请核实处置引文')
            if status=='deferred':
                require(_explicit_hold({'t':dict(original=src['quote'])},[dict(turn='t',quote=q)]),
                        '没有明确暂缓依据')
            else:
                require(not tentative_quote(src['quote'],q),'未定或疑问不能结束本项')
            final[k]=status
    links=info['links']
    questions=cards['decisions']
    require(isinstance(links,dict) and set(links)==set(questions) and len(links)<=128,
            '不超过 128 个决定，逐项核实与日常结果的关联')
    for k,row in questions.items():
        tied=links[k]
        require(isinstance(tied,list) and len(tied)==len(set(tied)) and set(tied)<=acts.keys(),
                '只能关联未定的日常结果，不要关联暂缓、已定或不存在的事项')
        require(k not in final and all(acts[u]['clause'] in row['sources'] for u in tied),
                '处置过的问题不能重问。请给决定附上日常结果对应的原句')
    limit,pin=info['limit'],info.get('pin',1 if links else 0)
    require(type(limit) is int and type(pin) is int and 1<=limit<=128 and
            (1<=pin<=min(limit,len(links)) if links else pin==0),'有题时至少保留原首问，保留数不能超出容量')
    audit=choose(acts,{k:links[k] for k in questions},limit,pin)
    audit.update(resolved=final,unmapped_cues=[c['id'] for c in cues if c['id'] not in covered],
                 active=list(acts),pinned=pin,limit=limit,displays=int(bool(audit['agenda'])))
    return audit


def page(audit,record,cards):
    """Internal follow-up, never an automatic questionnaire for the user."""
    by=cards['ordinary']['outcomes']
    n=len(audit['active'])
    rows=['# 先找一遍正常办理的空白','',
          f"保留前 {audit['pinned']} 项，在 {audit['limit']} 个名额内，"
          f"{n} 个待定结果中能各有一项对应决定的，从 {audit['original']} 个变成 {audit['maximum']} 个。",
          '再多给名额，现有问题最多能对应 '+str(audit['total'])+' 个结果。','',
          '对应关系来自人工标注。一个问题只计一次。以下内容供整理材料，不要整页发给当事人。']
    if audit['unaddressed']:
        rows+=['','## 还没有对应决定','']
        for k in audit['unaddressed']:
            rows.append('- “'+by[k]['quote']+'”　'+by[k]['deliver'])
    deficit=audit['shortfall']
    if deficit['missing']>len(audit['unaddressed']):
        rows+=['','## 当前问题不够分','',
               '、'.join(by[k]['deliver'] for k in deficit['outcomes'])+
               f"。合起来只有 {len(deficit['questions'])} 个不同问题。核实哪些结果需要分开定。"]
    if audit['total']>audit['maximum']:
        rows+=['','有决定留在后面。不要用未排入本批来说明无需决定。']
    if audit['unmapped_cues']:
        rows+=['','## 还要回看的原话','']
        unseen=set(audit['unmapped_cues'])
        for c in record['ordinary_cues']:
            if c['id'] in unseen:
                rows.append('- '+c['clause']+' “'+c['quote']+'”　'+c['check'])
    return '\n'.join(rows)+'\n'
