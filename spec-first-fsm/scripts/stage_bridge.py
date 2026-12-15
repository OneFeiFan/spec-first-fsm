"""Check a solved milestone slice independently, then offer a deterministic brief for review.

No solver, user selection or adoption here. The archived stage sets form a
certificate. Check closure, reachability, each observation and every adjacent
single-stage change before transferring them into the approval workflow.
"""
import argparse
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from contrast import read
import milestones
from premises import Budget, Limit
from review_scope import check
from spec_only import canonical, digest, keys, label, require

MODULES='stage_bridge milestones upsets premises reply_review reply_binding review_scope spec_only contrast learn_rules finite_rules'.split()


def _certificate(m,review,points,b):
    anchors,deps=milestones.parse(m,b)
    require(all(x['basis']=='given' for x in m['evidence']), '有假设或暂缓，先取得对应的原话再转入审阅')
    status=check(m,review,anchors)
    require(status['probe'] and not any(status.get('pending',{}).values()), '有未决、遗漏或范围限制')
    milestones._provenance(m,review,b)
    require(isinstance(points,list) and 1<len(points)<=32 and len(points)*len(deps)<=128,
            '此桥最多 32 个阶段、128 个请求，请缩小本轮范围')
    index={}
    stages=[]
    truth=set()
    for i,p in enumerate(points):
        keys(p,'done value')
        done=milestones._steps(p['done'],deps)
        require(type(p['value']) is bool and done not in index,'阶段重复或生效状态仍未确定')
        if p['value']:
            truth.add(i)
        index[done]=i
        stages.append(done)
    require(not stages[0] and frozenset(deps) in index and 0 not in truth and truth,
            '需要从未生效开始，且能经某一步生效并做完全部步骤')
    # A reached source and all of its legal one-step successors, starting from
    # the empty ideal, characterize the entire reachable set. No assumed order.
    edges={}
    seen={0}
    todo=[0]
    while todo:
        i=todo.pop()
        for k,after in deps.items():
            b.check()
            done=stages[i]
            if k in done or not after<=done:
                continue
            j=index.get(done|{k})
            require(j is not None,'缺少合法步骤到达的阶段')
            require(i not in truth or j in truth,'生效后又失效')
            edges[i,k]=j
            if j not in seen:
                seen.add(j)
                todo.append(j)
    require(len(seen)==len(points),'带入了走不到的阶段')
    cases=[]
    for e in m['evidence']:
        b.check(len(points))
        small=set(e['done'])
        big=small if e['mode']=='exact' else deps.keys()-set(e['absent'])
        selected={i for i,s in enumerate(stages) if small<=s<=big}
        require(selected,'存在无法发生的观察')
        cases.append((e,selected))

    def violations(on):
        fails=[]
        for e,selected in cases:
            b.check(len(selected))
            predicate=any if e['mode']=='some' else all
            if not predicate((i in on)==e['value'] for i in selected):
                fails.append(e['id'])
        return fails

    require(not violations(truth),'生效规则不能重现原始观察')
    # In any different upset there is a maximal added point or a minimal
    # removed point. Changing just that point is monotone and stays between
    # the two policies for every one-polarity observation. Check all such moves.
    frontier=set(range(len(points)))
    for (i,_),j in edges.items():
        if (i in truth)==(j in truth):
            frontier.discard(j if i in truth else i)
    forced={}
    for i in sorted(frontier):
        failed=violations(truth^{i})
        require(failed,'另有成立的生效条件，请先核对分歧')
        forced[i]=failed
    # For each row keep one frontier witness for both the old and new value.
    support=[]
    for i,s in enumerate(stages):
        j=next(k for k in forced if (k in truth)==(i in truth)
               and (stages[k]<=s if i in truth else s<=stages[k]))
        support.append(dict(boundary=j,observations=forced[j]))
    return stages,edges,truth,support


def _order(steps):
    sequence=[]
    left=set(steps)
    while left:
        ready=sorted(k for k in left if not left.intersection(steps[k]['after']))
        require(ready,'步骤有循环')
        sequence.extend(ready)
        left.difference_update(ready)
    return sequence


def compile_draft(origin):
    keys(origin,'format archive model review points kind name version effect')
    require(origin['format']=='stages-1' and origin['kind'] in ('demo','project'),'请输入可识别的审阅来源与范围')
    require(all(label(origin[k]) and origin[k].isprintable() for k in ('name','version','effect')),
            '填写名称、版本和首次生效的业务效果')
    require(label(origin['archive']) and len(origin['archive'])==64,'需要原始推演摘要')
    m=origin['model']
    review=origin['review']
    require(origin['kind']=='demo' or review is not None,'项目草案须关联完整的多轮原话审查')
    if origin['kind']=='project':
        require(origin['effect']==m['result']['anchor'],'项目效果须用生效问题对应的原文，不得自由改写')
    try:
        stages,edges,truth,support=_certificate(m,review,origin['points'],Budget(350000,6000))
    except Limit as ex:
        raise ValueError('未完成来源检查，请缩小审阅范围') from ex
    title=origin['effect']
    steps=m['steps']
    ordered=_order(steps)
    ids=['I'+str(i) for i in range(len(stages))]
    def words(i):
        return '、'.join(steps[k]['name'] for k in ordered if k in stages[i]) or '尚未办理'
    def stage(i):
        return words(i)+'（'+('已生效' if i in truth else '未生效')+'）'
    states={key:stage(i) for i,key in enumerate(ids)}
    require(len(set(states.values()))==len(ids),'阶段名称可能混淆，请给步骤更明确的名称')
    events={}
    rules=[]
    for k in ordered:
        name=steps[k]['name']
        outcomes={}
        denied=[]
        for i,key in enumerate(ids):
            if (i,k) in edges:
                j=edges[i,k]
                code='to_'+ids[j]
                emit=i not in truth and j in truth
                outcomes[code]=dict(text='完成，进入「'+states[ids[j]]+'」',at=[key],to=ids[j],
                                    emit=['activate'] if emit else [])
            else:
                code='deny'
                denied.append(key)
            rules.append(dict(at=key,on=k,result=code,source='hypothesis'))
        outcomes['deny']=dict(text='前置步骤不足或本轮已经办过，拒绝且不改变原记录',at=denied,to='=')
        events[k]=dict(action=name,question='怎样处理这次请求？',outcomes=outcomes)
    active=[i for i in truth if support[i]['boundary']==i]
    start='，或'.join(words(i) for i in sorted(active))
    sources=dict(
        material=dict(kind='user' if origin['kind']=='project' else 'contract',
                      text=m['source'] if origin['kind']=='project' else '教学材料。'+m['source']),
        meaning=dict(kind='proposal',text=(
            '原问题「'+m['result']['ask']+'」。原文依据「'+m['result']['anchor']+'」。首次生效拟记作「'+title+'」。'
            '请单独核对三者是否指同一件事。')),
        hypothesis=dict(kind='proposal',text=(
            '每步只办一次，无其他门槛。未满足前提或重复时拒绝。每步是一个原子操作。生效后不撤销。'
            '在这些前提下，做完以下任意一组时首次生效。'+start+'。这里列的是完成项，先后只受前置步骤限制。')))
    duties=[dict(kind='reach',value=ids[stages.index(frozenset(steps))],source='hypothesis'),
            dict(kind='once',value='activate',source='hypothesis')]
    inside='单次办理，全部步骤可以完成。首次生效时记入「'+title+'」。'
    outside='取消、跨单、并发、重启、时限、交付失败与外部系统的真实副作用。'
    if origin['kind']=='demo':
        inside='仅供教学。'+inside
    else:
        # Keep the actual limits visible next to, and separate from, the
        # scope statements. A scope excerpt cannot authorize an operation.
        active={x['id']:x for x in review['claims'] if x['id'] in review['active']}
        refs=m['record']['anchors']
        require(active[refs[title]]['kind']=='stated','项目生效效果需要明确陈述，范围、背景不能授权')
        require(all(active[refs[v['anchor']]]['kind'] in ('stated','context') for v in steps.values()),
                '步骤不可仅由范围声明授权')
        def scope_text(text,kind):
            items=[x['quote'] for x in active.values() if x['kind']==kind]
            if not items:return text
            return text+' 范围原话“'+'”“'.join(items)+'”。请核对是否相符，超出模型的要求须另行推演。'
        inside=scope_text(inside,'scope')
        outside=scope_text(outside,'outside')
    return dict(name=origin['name'],version=origin['version'],initial=ids[0],inside=inside,outside=outside,
                sources=sources,states=states,events=events,effects=dict(activate=title),rules=rules,
                obligations=duties,derivation=dict(source=origin,support=support))


def verify(b,kind=None,record=None,contract=None):
    """Reconstruct the certificate at each trust boundary, including old handoffs."""
    origin=b['derivation']['source']
    expected=compile_draft(origin)
    require(canonical(expected)==canonical(b),'审阅草案与原始生效条件不一致')
    if kind is not None:
        require(kind==origin['kind'],'教学与项目的适用范围不能互换')
    if record is not None:
        if kind=='project':
            require((record.get('reply_bundle') or {}).get('review')==origin['review'],
                    '项目来源须对应同一份原话审查和行为映射')
        result=record['result']
        table={r['at']+'.'+r['on']:r['result'] for r in expected['rules']}
        require(result['fixed']==table and not record['answers']['once'],'确认操作与唯一生效条件不符')
    if contract is not None:
        require(record is not None,'需要核实合同对应的采纳记录')
        require(contract.get('stage_certificate')==digest(b['derivation']) and
                contract['duties']==b['obligations'] and contract['states']==b['states']
                and contract['effects']==b['effects'] and contract['first']==b['initial']
                and contract['events']=={k:r['action'] for k,r in b['events'].items()}
                and set(contract['rows'])==set(table),'交接范围与生效依据不一致')
        for cell,code in table.items():
            start,event=cell.split('.')
            item=b['events'][event]['outcomes'][code]
            dest=start if item['to']=='=' else item['to']
            row=contract['rows'][cell]
            require(row['at']==start and row['on']==event and row['code']==code and row['reachable']
                    and row['emit']==item.get('emit',[]) and row['to']==dest and row['text']==item['text']
                    and row['decision']==('deny' if code=='deny' else 'allow'),'合同与生效效果不一致')
    return expected['derivation']


def make(folder,*,name,version,effect,kind):
    record=read(folder/'stages.json')
    m=read(folder/'input.json')
    f=folder/'review.json'
    review=read(f) if f.is_file() else None
    require(record['format']=='milestones-1' and record['seal']==digest({k:v for k,v in record.items() if k!='seal'})
            and record['input']==digest(m) and record.get('review_hash')==(digest(review) if review is not None else None),
            '原始观察、审查记录或生效推演版本不符')
    require(record['status']=='same' and record['policy_count']==1 and not record['held'],
            '尚无唯一可审阅规则，先解决分歧、暂缓或冲突')
    points=[dict(done=r['done'],value=r['value']) for r in record['stages']]
    require(record['unique']['values']==[i for i,r in enumerate(points) if r['value']],
            '阶段清单与推演结果不一致')
    origin=dict(format='stages-1',archive=record['seal'],model=m,review=review,points=points,
                name=name,version=version,effect=effect,kind=kind)
    return compile_draft(origin)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--kind',choices=('demo','project'),required=True)
    for option in ('name','version','effect'):
        p.add_argument('--'+option,required=True)
    p.add_argument('--out',type=Path,required=True)
    opt=p.parse_args()
    try:
        b=make(opt.folder,name=opt.name,version=opt.version,effect=opt.effect,kind=opt.kind)
        with opt.out.open('x',encoding='utf8') as f:
            json.dump(b,f,ensure_ascii=False,indent=2)
            f.write('\n')
        print('仅待审',len(b['states']),'阶段',len(b['rules']),'项操作')
    except (AttributeError,IndexError,ValueError,KeyError,OSError,TypeError,RecursionError) as ex:
        print('不能交接',ex,file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    sys.exit(main())
