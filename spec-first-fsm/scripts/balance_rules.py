"""Infer finite grouping keys and counting stages from complete shortfall examples.

The observable is one total owed within a fixed boundary. The domain may
contain any nonnegative multiplicity of any declared type. Every credit
counts at most once. No ordering, partial conversion or repeated snapshots.
"""
from collections import defaultdict
from itertools import product
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from learn_rules import check_quote
from premises import Limit
from reply_review import normalize
from review_scope import check
from spec_only import digest,keys,label,require


def words(values):
    norm=set()
    for v in values:
        require(label(v) and v.isprintable() and not any(c in v for c in '“”？?<>[]'),
                '描述只放单行名称，不含问句或引号')
        clean=normalize(v).casefold()
        require(clean and clean not in norm,'显示给人的字段或取值必须能分清')
        norm.add(clean)


def parse(m,review,b):
    keys(m,'source boundary unit need credit fields rows stages examples','record')
    for name,cap in [('fields',12),('rows',24),('stages',12),('examples',64)]:
        table=m[name]
        require(isinstance(table,dict) and len(table)<=cap and (table or name=='examples')
                and all(label(k) and k.isidentifier() for k in table),f'{name} 需用不同编号，至多 {cap} 项')
    anchors=[m['boundary']]
    words(anchors)
    hard=[]
    for k in ('need','credit','unit'):
        keys(m[k],'name anchor')
        anchors.append(m[k]['anchor'])
    words(m[k]['name'] for k in ('need','credit','unit'))
    for name,control in [('fields','separate'),('stages','count')]:
        for row in m[name].values():
            keys(row,'name anchor',control)
            anchors.append(row['anchor'])
            if control in row:
                require(type(row[control]) is bool,'已定选择须为布尔值')
                hard.append(row['anchor'])
        words(v['name'] for v in m[name].values())
    fields=sorted(m['fields'])
    seen=set()
    for row in m['rows'].values():
        require(isinstance(row,dict) and row.keys()==m['fields'].keys(),'每种记录须写全字段')
        point=tuple(row[k] for k in fields)
        require(all(label(x) for x in point) and point not in seen,'同一组值只需一项')
        seen.add(point)
    for k in fields:
        words(sorted(set(row[k] for row in m['rows'].values())))
    for e in m['examples'].values():
        keys(e,'anchor need credit gap')
        anchors.append(e['anchor'])
        hard.append(e['anchor'])
        require(type(e['gap']) is int and 0<=e['gap']<=10**12,'给出核对后总共还差的非负整数')
        for side,n in [('need',2),('credit',3)]:
            entries=e[side]
            require(isinstance(entries,list) and len(entries)<=128,'每例每侧至多 128 行')
            for row in entries:
                b.check()
                require(isinstance(row,list) and len(row)==n and row[0] in m['rows']
                        and (n==2 or row[1] in m['stages']) and type(row[-1]) is int
                        and 1<=row[-1]<=10**12,'用既有记录、单一阶段和正整数登记一项')
        require(e['need'] or e['credit'],'空表不作证据')
    gate=check(m,review,anchors)
    if gate['probe']:
        if review is not None:
            data=review['data']
            refs={'opening':data['opening'],**{t['id']:t['reply'] for t in data['turns']}}
            stated={r['id'] for r in review['claims'] if r['kind']=='stated'}
        for q in dict.fromkeys(hard):
            text=m['source']
            if review is not None:
                cid=m['record']['anchors'][q]
                where={r['turn'] for r in review['origins'][cid] if q in r['quote']}
                require(cid in stated and cid not in review['pending']['tentative'] and len(where)==1,
                        '固定规则或算例须有单一出处的明确陈述')
                text=refs[where.pop()]
            check_quote(text,q,b)
    return gate


def gap(rows,key,stages,e):
    """Compute total unmatched need, summing only AFTER clipping within each group."""
    totals=defaultdict(int)
    def group(k):
        return tuple(rows[k][field] for field in key)
    for i,n in e['need']:
        totals[group(i)]+=n
    for j,status,n in e['credit']:
        if status in stages:
            totals[group(j)]-=n
    return sum(max(value,0) for value in totals.values())


def options(table,control):
    keys=sorted(table)
    bits=[(row[control],) if control in row else (False,True) for row in (table[k] for k in keys)]
    for mask in product(*bits):
        yield tuple(k for k,enabled in zip(keys,mask) if enabled)


def probes(m):
    """Swapping the two types cannot change key equality. The stage stays with credit."""
    kinds=sorted(m['rows'])
    return [(i,j,s) for s in sorted(m['stages']) for n,i in enumerate(kinds) for j in kinds[n:]]


def memberships(rows,key,stages,atoms):
    groups={k:tuple(r[f] for f in key) for k,r in rows.items()}
    return tuple(s in stages and groups[i]==groups[j] for i,j,s in atoms)


def equations(m,b,atoms):
    """Collapse repeated partition keys before comparing totals."""
    types=sorted(m['rows'])
    partitions=defaultdict(list)
    for key in options(m['fields'],'separate'):
        b.check((1+len(key))*len(types))
        tags={}
        partition=[]
        for k in types:
            value=tuple(m['rows'][k][f] for f in key)
            partition.append(tags.setdefault(value,len(tags)))
        partitions[tuple(partition)].append(key)
    b.check(len(atoms))
    counts=sum(len(e['need'])+len(e['credit'])+1 for e in m['examples'].values())
    total=0
    by={}
    for stages in options(m['stages'],'count'):
        for keys0 in partitions.values():
            total+=len(keys0)
            if total>65536:
                raise Limit('分组与纳入条件的组合超过 65536，请保留边界另作分片')
            b.check(len(atoms)+len(keys0))
            signature=memberships(m['rows'],keys0[0],stages,atoms)
            if signature not in by:
                b.check(counts*(1+len(keys0[0])))
                values={k:gap(m['rows'],keys0[0],stages,e) for k,e in m['examples'].items()}
                by[signature]=dict(count=list(stages),separate=[],observed=values)
            row=by[signature]
            require(row['count']==list(stages),'不能合并可观察的纳入差异')
            row['separate'].extend(list(key) for key in keys0)
    return total,by


def case(i,j,stage):
    return dict(need=[[i,1]],credit=[[j,stage,1]])

def order(m,atom):
    i,j,s=atom
    return (sum(m['rows'][i][k]!=m['rows'][j][k] for k in m['fields']),
            int('count' not in m['stages'][s]),s,i,j)


def solve(m,b,review=None):
    gate=parse(m,review,b)
    r=dict(format='balance-1',input=digest(m),gate=gate,adopted=False,frozen=False)
    if not gate['probe']:
        return dict(r,status='withheld')
    atoms=sorted(probes(m),key=lambda a:order(m,a))
    total,by=equations(m,b,atoms)
    forms={}
    valid={}
    conflicts={}
    for i,(bits,row) in enumerate(by.items()):
        key='B'+str(i+1)
        conflict={k for k,e in m['examples'].items() if row['observed'][k]!=e['gap']}
        forms[key]=dict(row,reject=sorted(conflict))
        if not conflict:
            valid[key]=bits
        conflicts[key]=conflict
    r.update(examined=total,distinct=len(forms),forms=forms,worlds=list(valid),
             fits=sum(len(forms[k]['separate']) for k in valid))
    if not valid:
        from correction_sets import enumerate_corrections
        def compatible(active):
            for k,errors in conflicts.items():
                b.check(1+min(len(active),len(errors)))
                if not active.intersection(errors):
                    return True,k
            return False,'没有分组及纳入条件能解释这些差额'
        issue=enumerate_corrections({k:1 for k in m['examples']},compatible,b,limit=12)
        return dict(r,status='conflict',diagnosis=issue)
    prompts={}
    for n,atom in enumerate(atoms):
        b.check(len(valid))
        yes=[k for k,x in valid.items() if x[n]]
        if not yes or len(yes)==len(valid):
            continue
        yes_set=set(yes)
        no=[k for k in valid if k not in yes_set]
        i,j,s=atom
        item=dict(need=i,credit=j,stage=s,yes=yes,no=no,changed=[
            f for f in sorted(m['fields']) if m['rows'][i][f]!=m['rows'][j][f]])
        for target,world in [(0,yes[0]),(1,no[0])]:
            form=forms[world]
            require(gap(m['rows'],form['separate'][0],form['count'],case(*atom))==target,'两笔记录未能重放')
        code='pair:'+digest([m['rows'][i],m['rows'][j],s,m['stages'][s]['name']])[:20]
        require(code not in prompts,'问题编号重复')
        prompts[code]=item
    require(bool(prompts)==(len(valid)>1),'缺少两笔记录的区分例')
    def preference(code):
        p=prompts[code]
        # One unresolved factor first. Avoid explaining a two-way tie by a long compound.
        return (len(p['changed'])+int('count' not in m['stages'][p['stage']]),
                max(len(p['yes']),len(p['no'])),len(p['changed']),code)
    return dict(r,status='ask' if prompts else 'same',probes=prompts,
                first=min(prompts,key=preference) if prompts else None)


def prompt(m,item):
    i,j,s=item['need'],item['credit'],item['stage']
    unit=m['unit']['name']
    def display(k):
        return '、'.join(m['fields'][f]['name']+'为“'+m['rows'][k][f]+'”' for f in sorted(m['fields']))
    first=m['need']['name']+'一'+unit+'，'+display(i)
    second=m['credit']['name']+'一'+unit+'，'+(display(j) if i!=j else '各项相同')
    status=m['stages'][s]['name']
    return dict(kind='policy',situation='假设在“'+m['boundary']+'”的范围内，只有这两笔。'+first+
                '。'+second+'，目前是“'+status+'”。',ask='核对这两笔时，能相抵吗？',
                yes='能，这次已经对齐',no='不能，仍差一'+unit)


def page(m,r):
    if r['status']=='withheld':
        return r['gate']['reason']+'\n'
    if r['status']=='conflict':
        return '这些差额无法由给定的记录、分组和纳入条件共同解释。先核对原话和算例，保留不同口径。\n'
    if r['status']=='unknown':
        return '这次没有算完。'+r['reason']+'\n'
    if r['status']=='same':
        origin='按给出的完整算例筛选后，' if m['examples'] else '还没有核对算例，仅按给出的限制，'
        return (origin+'剩余办法给出的总缺口相同。限于所列记录种类、按字段相等分组、按阶段统一决定是否计入，'
                '组内一份抵一份，互相独立。未判断明细、先后、额度或其他做法。尚未采纳。\n')
    from question_sources import page as present
    return present(dict(prompt=prompt(m,r['probes'][r['first']])))


def translate(m,r,b,capacity):
    require(r['status'] in ('ask','same') and r['input']==digest(m) and r['gate']['probe'],
            '没有可供逐轮核对的差额结果')
    if len(r['worlds'])>capacity:
        raise Limit('分组候选超出预算')
    scenes={}
    questions={}
    worlds={k:k for k in r['worlds']}
    b.check(len(worlds)*(1+len(r['probes'])))
    for q,p in r['probes'].items():
        yes=set(p['yes'])
        no=set(p['no'])
        require(yes and no and not yes & no and yes|no==worlds.keys(),'差额分组有遗漏或重复')
        scenes[q]=dict(prompt(m,p),observation=case(p['need'],p['credit'],p['stage']))
        questions[q]=dict(replies={k:['yes' if k in yes else 'no'] for k in worlds})
    return dict(target='balance',scenes=scenes,origins={k:dict(behavior=k) for k in worlds},
                model=dict(worlds=worlds,questions=questions))


def describe(m,r,p,q,witnesses):
    item=r['probes'][q]
    p.update(prompt(m,item))
    example=case(item['need'],item['credit'],item['stage'])
    for answer,w in witnesses.items():
        entry=r['forms'][w['world']]
        value=gap(m['rows'],entry['separate'][0],entry['count'],example)
        require(value==int(answer=='no'),'差额证据无法重放')
        w.update(example=example,gap=value,count=entry['count'],separate=entry['separate'][0])


def version():
    from learn_rules import modules
    return modules('balance_rules','review_scope','reply_binding','correction_sets')


def verify(m,r):
    require(r['format']=='balance-1' and r['input']==digest(m) and r['modules']==version()
            and r['adopted'] is False and r['frozen'] is False
            and r['seal']==digest({k:v for k,v in r.items() if k!='seal'}),
            '差额报告、输入或程序已变更')


def main():
    import argparse,json
    from contrast import read
    from premises import Budget
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('input',type=Path)
    cli.add_argument('--review',type=Path)
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--work',type=int,default=600000)
    cli.add_argument('--ms',type=int,default=6000)
    a=cli.parse_args()
    m=read(a.input)
    review=read(a.review) if a.review else None
    b=Budget(a.work,a.ms)
    try:
        r=solve(m,b,review)
    except (Limit,RecursionError) as e:
        r=dict(format='balance-1',input=digest(m),status='unknown',reason=str(e),adopted=False,frozen=False)
    r.update(stats=b.stats(),modules=version())
    r['seal']=digest(r)
    a.out.mkdir(parents=True,exist_ok=False)
    for name,data in [('input',m),('balance',r)]:
        (a.out/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (a.out/'next.md').write_text(page(m,r),encoding='utf8')
    print(r['status'],r.get('examined'),len(r.get('worlds',[])),r['stats'])
    return 3 if r['status']=='unknown' else int(r['status']=='conflict')


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError) as e:
        print('差额材料无效',e,file=sys.stderr)
        sys.exit(2)
