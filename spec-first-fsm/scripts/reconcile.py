"""Review competing Boolean business interpretations across turns without discarding earlier answers."""
from pathlib import Path
import json,argparse,itertools,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import keys,label,digest,canonical,compile_pred,require
from reply_review import prefix,tentative_quote,verify_record,release_pause,_explicit_hold
from contrast import read
from premises import Budget,Limit

def names(expr):
    if type(expr) is str and expr.startswith('$'):return {expr[1:]}
    if not isinstance(expr,list):return set()
    return set().union(*(names(x) for x in expr[1:]))

def validate(m,old):
    keys(m,'data axes rules questions','scale')
    data=prefix(m['data'])
    sources={'opening':data['opening'],**{t['id']:t['reply'] for t in data['turns']}}
    if old:
        verify_record(old)
        prev=old['model']
        require('scale' not in prev or 'scale' in m,'修订不可省略先前的数量要求')
        require(prev['data']==prefix(data,len(prev['data']['turns'])),'不可改写原话')
        for field in ('axes','questions'):
            require(all(m[field].get(k)==x for k,x in prev[field].items()),'不可悄悄删除或改变旧问题的含义')
        require(m['rules'][:len(prev['rules'])]==prev['rules'],'要保留旧意见并明确替代')
    axes=m['axes']
    require(isinstance(axes,dict) and axes and all(k.isidentifier() and label(v) for k,v in axes.items()),'待推导的二值分歧须说明含义')
    dom={'$':{k:[False,True] for k in axes}}
    conditions={}
    active={}
    replaced={}
    last=-1
    for row in m['rules']:
        keys(row,'id basis status test','replaces')
        k=row['id']
        require(k not in conditions and label(k) and row['status'] in ('given','interpretation','defer','withdraw')
                and isinstance(row['basis'],list) and row['basis'],'每项须有编号、口径和原话依据')
        for ref in row['basis']:
            keys(ref,'turn quote')
            require(label(ref['quote']) and ref['quote'] in sources[ref['turn']],'依据与原话不符')
        turn=max(list(sources).index(ref['turn']) for ref in row['basis'])
        require(turn>=last,'决定需按引入顺序排列')
        last=turn
        changes=row.get('replaces',[])
        require(isinstance(changes,list) and (row['status']!='withdraw' or changes),'撤回需要给出被撤销的原规则')
        if row['status']=='defer':
            require(_explicit_hold({key:dict(original=v) for key,v in sources.items()},row['basis']),
                    '缺少明确暂缓原话，请先核实含义')
        release=row['status']=='withdraw' and any(active.get(c,{}).get('status')=='defer' for c in changes)
        if release:
            item=row['basis'][0]
            require(len(row['basis'])==len(changes)==1 and sources[item['turn']].strip()==item['quote'].strip()
                    and release_pause(item['quote']),'未明确单独解除本项暂缓，保留原有记录')
        elif row['status'] in ('given','withdraw'):
            require(not any(tentative_quote(sources[ref['turn']],ref['quote']) for ref in row['basis']),
                    '引文所在分句有疑问或未定措辞，不能直接定论或撤销')
            if row['status']=='withdraw':
                require(any(re.search(r'撤回|撤销|取消|作废|收回',ref['quote']) and not
                            re.search(r'没|别|不|如果|假如|是否|考虑',sources[ref['turn']]) for ref in row['basis']),
                        '撤回依据不清，先保留旧条件')
        conditions[k]=compile_pred(row['test'],dom,'$')
        require(names(row['test']),'条件没有涉及可变化的决定')
        for key in changes:
            require(key in active and names(row['test'])&names(active[key]['test']),'只能替代有相同决定的当前规则')
            require(names(active[key]['test'])<=names(row['test']),
                    '替代只覆盖旧规则的一部分，请先拆分并保留仍有效的部分')
            require(not (active[key]['status']=='given' and row['status']=='defer'),
                    '暂缓不自动撤销已确认条件，需要另行说明原决定是否失效')
            require(not (row['status']=='interpretation' and active[key]['status']!='interpretation'),
                    '助手的解释不能替代用户意见')
            del active[key]
            replaced[key]=k
        if row['status']!='withdraw':active[k]=row
    questions={}
    for k,q in m['questions'].items():
        keys(q,'scene ask yes no test risk','when effects measure')
        require(('measure' in q)==('scale' in m),'请同时给出数量凭据和各个问题的计量条件')
        if 'effects' in q:
            require(isinstance(q['effects'],list) and len(q['effects'])==2,'分别列出两个选项的全部后果')
            for expr in q['effects']:compile_pred(expr,dom,'$')
        if 'when' in q:compile_pred(q['when'],dom,'$')
        require(label(k) and all(label(q[f]) for f in ['scene','ask','yes','no']) and q['yes']!=q['no']
                and type(q['risk'])is int and 1<=q['risk']<=3,'问题要有两种不同后果及影响级别')
        questions[k]=compile_pred(q['test'],dom,'$')
    return conditions,active,replaced,questions

def reconcile(m,budget,old=None):
    funcs,active,replaced,qtests=validate(m,old)
    scale=joint=None
    if 'scale' in m:
        from scale_guard import check_pairs,Projection
        scale=check_pairs(m,old,budget)
        joint=Projection(m,scale,budget)
    axes=sorted(m['axes'])
    if len(axes)>18 or 2**len(axes)>budget.work:raise Limit('组合太多，先按相互有关的决定拆分')
    certain=[k for k,r in active.items() if r['status']=='given']
    assumed=[k for k,r in active.items() if r['status']=='interpretation']
    pending=[k for k,r in active.items() if r['status']=='defer']
    if joint and joint.links:
        require(not {'@scale','@scale.assumed'}.intersection(funcs),'数量约束的内部编号冲突')
        funcs['@scale']=joint.fits
        certain.append('@scale')
        if joint.assumed:
            funcs['@scale.assumed']=lambda x:joint.fits(x,assume=True)
            assumed.append('@scale.assumed')
    all_states=[]
    for bits in itertools.product([False,True],repeat=len(axes)):
        budget.check(len(active)+1)
        x=dict(zip(axes,bits))
        all_states.append((x,{k for k in certain+assumed if not funcs[k](x)}))
    def feasible(subset):
        budget.check(len(all_states))
        return [(x,labels) for x,labels in all_states if not subset&labels]
    def minimal(pool,contrary):
        chosen=set(pool)
        for k in pool:
            budget.check(len(contrary)+1)
            if all((chosen-{k})&labels for _,labels in contrary):chosen.remove(k)
        return [k for k in pool if k in chosen]
    known=feasible(set(certain))
    hypothetical=feasible(set(certain+assumed))
    out=dict(model=m,previous=old['seal'] if old else None,active=list(active),replaced=replaced,
            confirmed_constraints=certain,interpretations=assumed,deferred=pending,world_count=len(known),
            conditional_count=len(hypothetical),adopted=False,frozen=False,decisions={},ask=[])
    if scale:
        out['scale']=scale
        if not scale['derived']['feasible']:
            return dict(out,status='conflict',scale_core=scale['derived']['conflict'])
        if not scale['conditional']['feasible']:
            out['scale_assumption_conflict']=scale['conditional']['conflict']
    if not known:return dict(out,status='conflict',core=minimal(certain,all_states))
    if not hypothetical:out['assumption_conflict']=minimal(certain+assumed,all_states)
    buckets={}
    held=set().union(*(names(active[k]['test']) for k in pending))
    if joint:
        held.update(joint.held_axes)
    dom={'$':{k:[False,True] for k in axes}}
    def consequence_check(key,q,func):
        # A verbal alternative may assert much more than the negation of the other.
        effects=q.get('effects',[q['test'],['not',q['test']]])
        yes,no=[compile_pred(t,dom,'$') for t in effects]
        when=compile_pred(q['when'],dom,'$') if 'when' in q else lambda x: True
        budget.check(6*len(all_states))
        local=[(x,labels) for x,labels in all_states if when(x) and (not joint or joint.fits(x,key))]
        outcomes=[]
        def fits(x,i):
            return (yes if i==0 else no)(x) and (not joint or joint.fits(x,key,i))
        for i,val in enumerate((True,False)):
            states=[(x,labels) for x,labels in local if fits(x,i)]
            eligible=[x for x,labels in states if not set(certain)&labels]
            ambiguous=any(func(x)!=val for x in eligible)
            outcomes.append(dict(feasible=len(eligible),witness=eligible[0] if eligible else None,
                conflicts=[] if eligible else minimal(certain,states),wrong_side=ambiguous))
        either=[x for x,labels in local if not set(certain)&labels]
        complete=all(fits(x,0) or fits(x,1) for x in either)
        return dict(scenario=len(either),results=outcomes,other_outcomes=not complete,
            **(dict(coverage='boolean_projection_only') if scale else {}),
            supported=all(r['feasible'] and not r['wrong_side'] for r in outcomes))
    for k,func in qtests.items():
        budget.check(len(all_states)+len(known))
        q=m['questions'][k]
        if scale:
            layer=scale['questions'][k]['status']
            if layer!='distinct':
                out['decisions'][k]=dict(status='deferred' if layer=='deferred' else 'revise_scenario',measure=layer)
                continue
        inspection=consequence_check(k,q,func) if (scale or 'when' in q or 'effects' in q) else None
        if inspection and not inspection['supported']:
            surviving=[i for i,row in enumerate(inspection['results']) if row['feasible']]
            if not scale and len(surviving)==1 and not inspection['other_outcomes'] and not inspection['results'][surviving[0]]['wrong_side']:
                i=surviving[0]
                effects=q.get('effects',[q['test'],['not',q['test']]])
                winning=compile_pred(effects[i],dom,'$')
                guard=compile_pred(q['when'],dom,'$') if 'when' in q else lambda x:True
                contrary=[(x,z) for x,z in all_states if guard(x) and (not winning(x) or func(x)!=(i==0))]
                basis=minimal(certain,contrary)
                out['decisions'][k]=dict(status='implied_in_scene' if basis else 'no_difference',
                        answer=i==0,basis=basis,inspection=inspection)
                continue
            out['decisions'][k]=dict(status='revise_scenario',inspection=inspection)
            continue
        if inspection:
            a,b=[compile_pred(t,dom,'$') for t in q.get('effects',[q['test'],['not',q['test']]])]
            where=compile_pred(q['when'],dom,'$') if 'when' in q else lambda x:True
            def choose(x):
                if not where(x) or not (a(x) or b(x)):return None
                answer=func(x)
                if joint and not joint.fits(x,k,0 if answer else 1):return None
                return answer
        else:choose=func
        bits=tuple(choose(x) for x,_ in known)
        yes=[i for i,v in enumerate(bits) if v is True]
        no=[i for i,v in enumerate(bits) if v is False]
        record=dict(counts=[len(yes),len(no)])
        if inspection:record['inspection']=inspection
        out['decisions'][k]=record
        if not yes or not no:
            val=bool(yes)
            basis=minimal(certain,[(x,labels) for x,labels in all_states if func(x)!=val])
            record.update(status='implied' if basis else 'no_difference',answer=val,basis=basis)
            continue
        record.update(opposites=[known[i][0] for i in (yes[0],no[0])])
        # Opposite outcomes possible solely by changing parked facts must not be re-asked.
        if held:
            rest=lambda i:tuple(known[i][0][f] for f in axes if f not in held)
            parked=lambda i:tuple(known[i][0][f] for f in axes if f in held)
            all_parked=set(map(parked,range(len(known))))
            if (not set(map(rest,yes)).isdisjoint(map(rest,no)) or
               set(map(parked,yes))!=all_parked or set(map(parked,no))!=all_parked):
                record.update(status='deferred',basis=pending)
                continue
        def hypothesis(x):
            value=choose(x)
            if value is not None and joint and joint.assumed and not joint.fits(x,k,0 if value else 1,True):
                return None
            return value
        possibilities={hypothesis(x) for x,_ in hypothetical}-{None}
        if scale and not possibilities:
            record.update(status='revise_scenario',measure='no_joint_interpretation')
            scale['questions'][k]['status']='no_joint_interpretation'
            continue
        if len(possibilities)==1:
            val=next(iter(possibilities))
            contrary=[]
            for x,labels in all_states:
                if choose(x)!=(not val):continue
                if joint and joint.assumed and hypothesis(x) is None:
                    labels=labels|{'@scale.assumed'}
                contrary.append((x,labels))
            record['conditional']=dict(value=val,basis=minimal(certain+assumed,contrary))
        sign=bits if yes[0]<no[0] else tuple(None if b is None else not b for b in bits)
        buckets.setdefault(sign,[]).append(k)
        record.update(status='open')
    for group in buckets.values():
        group.sort(key=lambda k:(-m['questions'][k]['risk'],len(m['questions'][k]['ask']),k))
        out['ask'].append(group[0])
        for k in group[1:]:
            out['decisions'][k].update(status='same_decision',use=group[0])
    out['ask'].sort(key=lambda k:(-m['questions'][k]['risk'],-min(out['decisions'][k]['counts']),k))
    if old:
        out['reopened']=[k for k in out['ask'] if old.get('decisions',{}).get(k,{}).get('status') in ('implied','implied_in_scene','deferred','revise_scenario')]
    out['status']='review' if out.get('assumption_conflict') or out.get('scale_assumption_conflict') else 'conditional'
    return out

def page(r):
    if r['status'] in ('unknown','conflict','review'):
        return '# 先核对依据\n\n'+r.get('reason','原话、解释或适用条件互相冲突。请先核对来源和版本。')+'\n'
    if not r['ask']:
        if any(row['status']=='revise_scenario' for row in r['decisions'].values()):
            return '# 先核对题设和两个后果\n\n至少一个场景或备选项无法成立。不能据此判定另一项已获确认。\n'
        return '# 暂无新的一问\n\n暂缓内容和假设仍需保留。未采纳或冻结。\n'
    q=r['model']['questions'][r['ask'][0]]
    return '\n'.join(['# 先看一件事','',q['scene'],'',q['ask'],'','1. '+q['yes'],'2. '+q['no'],'','也可补充或先不决定。',''])

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--prev',type=Path)
    ap.add_argument('--ms',type=int,default=6000)
    ap.add_argument('--work',type=int,default=1500000)
    a=ap.parse_args()
    try:
        b=Budget(a.work,a.ms)
        try:r=reconcile(read(a.model),b,read(a.prev/'review.json') if a.prev else None)
        except Limit as ex:r=dict(status='unknown',reason=str(ex),frozen=False)
        r['stats']=b.stats()
        r['seal']=digest(r)
        a.out.mkdir(parents=True,exist_ok=False)
        (a.out/'review.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (a.out/'next.md').write_text(page(r),encoding='utf8')
        print(r['status'],r.get('ask'))
        sys.exit({'conditional':0,'review':1,'conflict':1,'unknown':3}[r['status']])
    except (TypeError,KeyError,ValueError,AttributeError,OSError,IndexError) as e:
        print('需要校对',e,file=sys.stderr)
        sys.exit(2)
