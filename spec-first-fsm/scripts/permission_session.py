"""Use the factored permission table in an interview without enumerating full functions."""
from math import prod
from pathlib import Path

from contrast import sha
from permission_support import analyze
from permission_text import parse
from permission_table import Product,holds,cells
from permissions import state
from question_sources import page
from spec_only import digest,require

SOURCES=('permissions','permission_support','permission_table','permission_text','reply_review',
         'premises','spec_only','contrast')


def verify(m,r):
    require(r.get('format')=='permission-text-1' and r.get('source')==digest(m['source'])
            and r['seal']==digest({k:v for k,v in r.items() if k!='seal'})
            and r['modules']=={k:sha(Path(__file__).with_name(k+'.py')) for k in SOURCES},
            '需要与原文和程序相符的 --support 许可报告')
    usable(r)


def usable(r):
    require(r.get('status') in ('ambiguous','same_here') and not r.get('manual') and not r['excluded']
            and r.get('support',{}).get('status')=='counted' and not r['approved'] and not r['adopted']
            and not r['frozen'],'须完整读懂全部原句且每个事实组合相容。未决、排除、冲突或超限时先复核原文')


def begin(m,r,b,mode,terms,max_cost,capacity):
    usable(r)
    require(mode in ('exact','rules') and not terms and type(capacity) is int and capacity>0
            and (max_cost is None or type(max_cost) is int and max_cost>=0),
            '许可只支持逐格精确模式或通则探索。已有暂缓或补充须先单独复核')
    require(digest(m['source'])==r['source'],'原文已变')
    rows=r['support']['rows']
    b.check(len(rows))
    require(len(rows)==1<<len(r['facts']) and all(rows) and len(rows)<=capacity,
            '事实行数超过上限或行内没有联合决定')
    return dict(target='permissions',input=digest(m),general=mode=='rules'),(
        [list(rows)] if mode=='rules' else list(rows))


def size(rows):
    return prod(v.bit_count() for v in rows)


def identifier(row,j):
    return f'permit:{row}:{j}'


def offered(r,prev,event,b):
    """Restrict the existing reading only for a reviewed, volunteered general answer."""
    change=event['quote']
    q=event['prompt']
    if (prev['work']['target']!='permissions' or prev['work'].get('general')
            or event['origin'] not in ('user','exercise') or prev['shown'].get('reworded')
            or len(change)>256 or not change.strip().startswith(('只要','只有','如果'))):
        return None
    try:
        rules,manual=parse(change,b)
        if manual or len(rules)!=1 or rules[0]['quote']!=change.strip() or any(c in change for c in '？?'):
            return None
        rule=rules[0]
        if rule['action']!=q['action'] or any(t['kind']!='fact' for t in rule['terms']):
            return None
        for t in rule['terms']:
            if t['name'] in r['facts']:
                continue
            for pre,positive in [('没有','有'),('不是','是')]:
                alt=positive+t['name'][len(pre):]
                if t['name'].startswith(pre) and alt in r['facts']:
                    t.update(name=alt,positive=False)
                    break
            else:
                return None
        # This is a single assertion about the asked permission, not
        # universal closure of an answer about one concrete row.
        updated=list(prev['left'])
        removed=[]
        for i,mask in enumerate(updated):
            facts={k:bool(i & (1<<j)) for j,k in enumerate(r['facts'])}
            keep=0
            for v in cells(mask):
                b.check(len(r['actions'])+len(rule['terms']))
                vector={k:bool(v & (1<<j)) for j,k in enumerate(r['actions'])}
                if holds(rule,facts,vector):
                    keep |= 1<<v
            if not keep:
                return None
            if keep!=mask:
                updated[i]=keep
                removed.append(dict(row=i,before=mask,after=keep))
        chosen={bool(v&(1<<q['column'])) for v in cells(updated[q['row']])}
        if len(chosen)!=1 or size(prev['left'])<=size(updated):
            return None
        event.update(label=q['yes' if chosen.pop() else 'no'],supplied=rule,changes=removed,
                     original=size(prev['left']),remaining=size(updated))
        return updated
    except ValueError:
        return None


def plain(reply,p):
    """Only a direct option applies to just the displayed factual assignment."""
    text=reply['quote'].strip(' ，,！!。.\t\n')
    key=reply['meaning']
    if p.get('scope')=='general' and key=='no' and text=='有例外':
        return True
    return key in ('yes','no') and text in (p[key],{'yes':'1','no':'2'}[key])


def condition(r,d,event):
    prompt=event['prompt']
    i,j=prompt['row'],prompt['column']
    require(event['question']==identifier(i,j) and r['actions'][j]==prompt['action'],
            '答复与原表的现场或许可不一致')
    before=d['left']
    after=list(before)
    yes=event['meaning']=='yes'
    after[i]=sum(1<<x for x in cells(before[i]) if bool(x & (1<<j))==yes)
    require(0<after[i]<before[i],'答复不能在同一现场分开两套相容决定')
    event.update(label=prompt[event['meaning']],remaining=size(after),original=size(before))
    d['left']=after


def residual(r,rows,b):
    """Reuse the original rule compilation. Only the answered table cells can change."""
    p=Product(r['rules'],b)
    require(p.facts==r['facts'] and p.ops==r['actions'] and len(rows)==1<<len(p.facts),
            '原始字段顺序不同')
    compact=sum(mask<<(i*p.width) for i,mask in enumerate(rows))
    require(all(type(mask) is int and 0<mask<=p.block for mask in rows) and
            (compact & p.feasible)==compact,'筛选后的许可超出原话范围')
    p.feasible=compact
    return analyze(p)


def plan(r,d,b,repeats):
    choices=d['left']
    out=dict(mode='exact',next=None,worst_cost=None,remaining=size(choices),metric='questions')
    d.update(plan=out,shown=None)
    if d['deferred']:
        d['status']='blocked'
        out.update(status='blocked',reason='要确定整张许可表就会代定暂缓项，保留当前所有可能。')
        return
    data=residual(r,choices,b) if d['history'] else r['support']
    require(data['policies']==out['remaining'],'相容的政策数与剩余选择不符')
    out.update(worst_cost=data['worst_questions'],dependencies=data['dependencies'])
    if d['max_cost'] is not None and out['worst_cost']+d['spent']>d['max_cost']:
        d['status']='unknown'
        out.update(status='unknown',minimum_required=out['worst_cost'],reason='逐个办理的最坏问题数超过本轮上限')
        return
    if not data['probe']:
        require(out['remaining']==1,'仍有未解决的现场')
        out['status']=d['status']='same'
        d['result']=[next(cells(mask)) for mask in choices]
        return
    item=data['probe']
    i,action=item['row'],item['action']
    j=r['actions'].index(action)
    ident=identifier(i,j)
    p=dict(kind='policy',id=ident,row=i,column=j,action=action,
           situation='只核对这一种情况。'+state(item['when'])+'。',
           ask='在这种情况下，允许'+action+'吗？',yes='允许'+action,no='不允许'+action)
    if item['coupled']:
        p['situation']+='按这些规定，这还会牵涉到“'+'、'.join(item['coupled'])+'”。'
    if repeats(p,d['history']):
        d['status']='blocked'
        out.update(status='blocked',reason='场景或用词无法和以前的问题区分，须复核原文。')
        return
    w={}
    for key in ('yes','no'):
        values=item[key]
        vector=sum((1<<idx) for idx,a in enumerate(r['actions']) if values[a])
        b.check(1+len(r['rules']))
        require(all(holds(rule,item['when'],values) for rule in r['rules'])
                and values[action]==(key=='yes') and choices[i]&(1<<vector)
                and i==sum(1<<idx for idx,k in enumerate(r['facts']) if item['when'][k]),
                '无法复核许可的两套后果')
        w[key]=dict(when=item['when'],permissions=values,vector=vector,
                    support=item['positive' if key=='yes' else 'negative'])
    shown=dict(prompt=p,witnesses=w,cost=1)
    if any(e['origin']=='exercise' for e in d['history']):
        shown['prefix']='本轮含模拟答复，结论仅作演练。\n\n'
    shown['text']=page(shown)
    out.update(status='ask',next=ident)
    d.update(status='ask',shown=shown)
    b.check()
