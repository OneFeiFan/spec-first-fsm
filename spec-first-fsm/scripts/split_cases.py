"""Find minimal missing attributes that separate incompatible outcomes in one finite decision table."""
import argparse,json,sys
from pathlib import Path
from itertools import combinations
from collections import defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parent))
from premises import Budget,Limit
from spec_only import require,keys,digest,canonical,label
from contrast import read

def separate(m,b):
    keys(m,'basis stage decision fields records')
    fields=m['fields']
    require(m['stage'] in ('prior','observed') and label(m['basis']) and label(m['decision']) and
            isinstance(fields,dict) and fields,'需要判断口径、来源和决策前可知的字段')
    for k,row in fields.items():
        keys(row,'meaning use')
        require(k.isidentifier() and label(row['meaning']) and row['use'] in ('known','candidate','unavailable'),
                '标明已有信息、待查信息或此时不可知')
    fixed=sorted(k for k,r in fields.items() if r['use']=='known')
    available=sorted(k for k,r in fields.items() if r['use']=='candidate')
    batches=defaultdict(list)
    seen=set()
    require(isinstance(m['records'],list) and m['records'],'缺少同一项决定的输入输出对')
    for row in m['records']:
        b.check()
        keys(row,'id source values outcome')
        token=row['id']
        require(label(token) and token not in seen and label(row['source']),'编号重复或记录没有出处')
        seen.add(token)
        data=row['values']
        require(isinstance(data,dict) and set(data)==set(fields) and
            all(type(x) in (str,int,bool) for x in [*data.values(),row['outcome']]),
            '每个字段须给出可比较值；未知不能当成不同的实际取值')
        batches[canonical([data[k] for k in fixed])].append(row)
    count=0
    examples={}
    impossible=[]
    for rows in batches.values():
        for a,c in combinations(rows,2):
            b.check(len(fields)+1)
            if canonical(a['outcome'])==canonical(c['outcome']):continue
            count+=1
            diff={k for k in fields if canonical(a['values'][k])!=canonical(c['values'][k])}
            hit=frozenset(diff.intersection(available))
            ex=dict(ids=[a['id'],c['id']],results=[a['outcome'],c['outcome']],different=sorted(hit),
                unavailable=sorted(diff-hit))
            if not hit:
                impossible.append(ex)
            else:examples.setdefault(hit,ex)
    out=dict(input=digest(m),basis=m['basis'],stage=m['stage'],decision=m['decision'],pairs=count,
        counterexamples=list(examples.values()),indistinguishable=impossible,adopted=False,frozen=False)
    if impossible:return dict(out,status='revise',suggestions=[])
    if not examples:return dict(out,status='no_witness',suggestions=[])
    if len(available)>50:raise Limit('待查字段太多')
    # Solve a minimum hitting set over *all* conflicting pairs. Keep all ties.
    best=len(available)+1
    answers=set()
    visited=set()
    def expand(chosen):
        nonlocal best
        b.check(1+len(examples))
        if chosen in visited or len(chosen)>best:return
        visited.add(chosen)
        rest=[e for e in examples if chosen.isdisjoint(e)]
        if not rest:
            if len(chosen)<best:
                answers.clear()
                best=len(chosen)
            answers.add(tuple(sorted(chosen)))
        elif len(chosen)<best:
            for k in sorted(min(rest,key=lambda e:(len(e),sorted(e)))):
                expand(chosen|{k})
    expand(frozenset())
    witnesses=[]
    for ans in sorted(answers):
        b.check(len(ans)*len(examples))
        witnesses.append(dict(add=list(ans),essential={k:next(ex['ids'] for clause,ex in examples.items()
                     if clause.intersection(ans)=={k}) for k in ans}))
    return dict(out,status='conditional',minimum=best,suggestions=witnesses,
        caution='仅排除当前样例中的混淆。相同预测可能来自共同变化的其他条件。先寻找能把两者分开的新例。')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--work',type=int,default=1000000)
    ap.add_argument('--ms',type=int,default=7000)
    a=ap.parse_args()
    b=Budget(a.work,a.ms)
    try:
        try:
            r=separate(read(a.model),b)
            rc=1 if r['status']=='revise' else 0
        except (Limit,RecursionError) as err:
            r=dict(status='unknown',reason=str(err),frozen=False)
            rc=3
        r['stats']=b.stats()
        r['seal']=digest(r)
        with a.out.open('x',encoding='utf8') as out:json.dump(r,out,ensure_ascii=False,indent=2)
        print(r['status'],r.get('pairs'),len(r.get('suggestions',[])))
        sys.exit(rc)
    except (TypeError,ValueError,KeyError,AttributeError,OSError,IndexError) as exc:
        print('输入需要补正',exc,file=sys.stderr)
        sys.exit(2)
