"""Attribute obligations to policy-specific histories in a completed format-6 matrix."""
from pathlib import Path
from collections import deque, defaultdict
from time import perf_counter
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import read,sha,Matrix
from belief_matrix import project
from spec_only import canonical,digest,require,keys,label,compile_pred


def paths(m,start):
    # All successors count. No parameter, nondeterministic outcome or refusal is selected as a default.
    prev={start:None}
    queue=deque([start])
    while queue:
        src=queue.popleft()
        for op in sorted(m.ops):
            for ctx in m.contexts:
                row=m.rows[src,op,ctx]
                if row['decision']=='deny' and not row['targets']:continue
                require(row['decision']=='allow' and row['targets'],'动作有未决结果')
                for dst in row['targets']:
                    if dst not in prev:
                        prev[dst]=dict(src=src,op=op,context=row['context'],dst=dst,decision='allow')
                        queue.append(dst)
    return prev


def trace(prev,end):
    steps=[]
    while prev[end] is not None:
        edge=prev[end]
        steps.append(edge)
        end=edge['src']
    return steps[::-1]


def one(key,model,scope,paths):
    g=model['goals'][key]
    v=scope['goals'][key]
    kind=g['kind']
    require(kind==v['kind'],'目标类型与结果不一致')
    record=dict(goal=key,kind=kind,sources=g['from'])
    def result(outcome,reason,**kw):
        return dict(**record,status=outcome,reason=reason,**kw)
    if kind=='forbid':
        dom={'$':model['state'],'^':model['state'],'@':model['context']}
        where=compile_pred(g['when'],dom,'$@')
        target=compile_pred(g['target'],dom,'$')
        if not any(target(x) for x in scope['states']):
            return result('unknown','禁止结果在合法域内为空，先核查过滤条件')
        applicable=[row for row in scope['matrix'] if row['src'] in paths and row['op'] in g['via']
                    and where(scope['states'][row['src']],scope['contexts'][row['context']])]
        if not applicable:return result('unknown','未遇到需要限制的请求，不能认定规则已生效')
        broken={(row['src'],row['op'],row['context'],dst) for row in applicable
                for dst in row['targets'] if target(scope['states'][dst])}
        reported={(x['src'],x['op'],x['context'],x['dst']) for x in v['forbidden_edges'] if x['src'] in paths}
        require(broken==reported,'禁止边和已记录的可达结果不一致')
        if not broken:return result('pass','在有适用条件的可达请求中没有越界写入',applicable=len(applicable))
        order={x:i for i,x in enumerate(paths)}
        src,op,ctx,dst=min(broken,key=lambda x:(order[x[0]],x[1:]))
        edge=dict(src=src,op=op,context=ctx,dst=dst,decision='allow')
        return result('fail','该操作不应产生这个后果',applicable=len(applicable),end=dst,
                      steps=trace(paths,src)+[edge],violations=len(broken))
    if kind=='window':
        roots=set(v['roots'])
        common=roots.intersection(paths)
        if not common:return result('outside','该窗口没有本方案的起点')
        if not roots<=paths.keys():return result('unknown','窗口混合了不同方案的起点，须先拆分')
        count=v['counts']
        if count['unresolved'] or not count['runs']:
            return result('unknown','窗口未完整展开')
        facts=dict(counts=count,roots=sorted(roots))
        for issue,n in [('safety','unsafe'),('finish','unfinished'),('rejected','with_rejections')]:
            if issue=='rejected' and not g.get('require_accept'):continue
            if count[n]:
                example=v.get('examples',{}).get(issue)
                if not example:return result('unknown','缺少可归属的窗口反例',**facts)
                steps=example['steps']
                if not steps or steps[0]['src'] not in common:
                    return result('unknown','反例起点不能归入本方案',**facts)
                start=steps[0]['src']
                return result('fail',{'finish':'窗口结束时目标未达成','rejected':'窗口内发生不允许的拒绝',
                                     'safety':'窗口内违反安全要求'}[issue],
                              steps=trace(paths,start)+steps,end=steps[-1]['dst'],**facts)
        if v['issues']:return result('unknown','仍有其他窗口问题',**facts)
        return result('pass','所列交错窗口内成立',**facts)
    if kind in ('reach','avoid'):
        hits=set(v['reachable_targets'])
        first=next((x for x in paths if x in hits),None)
        if first is None:
            if kind=='avoid':return result('pass','从这个起点不能到达禁止状态')
            return result('fail','从这个起点没有到达目标的路径',excluded_states=len(paths))
        if kind=='reach':return result('pass','存在一条到达路径',end=first,steps=trace(paths,first))
        return result('fail','从这个起点可以到达禁止状态',end=first,steps=trace(paths,first))
    if kind=='recover':
        game=scope['games'][key]
        roots=set(game['roots']) & paths.keys()
        if not roots:return result('unknown','恢复前提从未发生，无法据此确认承诺')
        loss=roots.intersection(v['no_return'])
        require(loss=={i for i in roots if game['ranks']['possible'][str(i)]<0},'存档中的恢复结果不一致')
        if not loss:return result('pass','各适用起点都有一条兑现路径，仍可能无限等待',applicable=len(roots))
        first=next(x for x in paths if x in loss)
        return result('fail','到达此处后再无兑现路径',end=first,steps=trace(paths,first),
                      applicable=len(roots),stranded=len(loss))
    return result('unknown','此类目标需另行复核，不能作为通过依据')


def outcome(rows):
    statuses={x['status'] for x in rows}
    if 'fail' in statuses:return 'fail'
    if 'unknown' in statuses or 'pass' not in statuses:return 'unknown'
    return 'pass'


def select(table,suppose):
    def surviving(conditions):
        return [k for k,v in table.items() if all(v['claims'][n]['status']!='fail' for n in conditions)]
    keep=surviving(suppose)
    excluded={k:[n for n in suppose if v['claims'][n]['status']=='fail']
              for k,v in table.items() if k not in keep}
    unresolved={k:[n for n in suppose if table[k]['claims'][n]['status']=='unknown'] for k in keep}
    pending={k:v for k,v in unresolved.items() if v}
    conflict=[]
    if not keep:
        conflict=list(suppose)
        for n in suppose:
            if not surviving([x for x in conflict if x!=n]):conflict.remove(n)
    status=('conflict' if not keep else 'unknown' if pending else 'single' if len(keep)==1 else 'compare')
    return dict(status=status,considered=keep,excluded=excluded,pending=pending,
                conflict=conflict,suppose=suppose,adopted=False,frozen=False)


def evaluate(mapping,claims,premises):
    start=perf_counter()
    b=read(mapping)
    bridge=read(claims)
    keys(bridge,'mapping_sha256 claims')
    require(bridge['mapping_sha256']==sha(mapping),'场景或矩阵版本与承诺表不一致')
    groups=bridge['claims']
    require(isinstance(groups,dict) and groups and set(premises)<=set(groups)
            and len(premises)==len(set(premises)),'条件未定义或重复')
    checklist=[]
    for short,entry in groups.items():
        keys(entry,'text goals')
        require(label(short) and label(entry['text']) and isinstance(entry['goals'],list)
                and entry['goals'] and all(map(label,entry['goals'])),'承诺必须逐条关联目标')
        checklist+=entry['goals']
    policies=b['policies']
    require(len(policies)>=2 and all(ref['class']==k and not ref.get('before') for k,ref in policies.items())
            and len({ref['file'] for ref in policies.values()})==1,
            '需要一份共同的完整矩阵。每项政策按自身编号标记，必须从原始初态出发')
    case=project(mapping)
    first=next(iter(policies.values()))
    file=mapping.parent/first['file']
    require(sha(file)==first['sha256'],'证据已改变')
    raw=read(file)
    m=Matrix(raw)
    scope,model=raw['scopes'][-1],raw['model']
    require(sorted(checklist)==sorted(model['goals']),'每项证明目标必须恰好归组一次')
    for entry in groups.values():
        ids=entry['goals']
        if len(ids)>1:
            # Only disjoint instances of the same window may be combined.
            windows=[model['goals'][name] for name in ids]
            require(all(g['kind']=='window' for g in windows) and
                    len({canonical({k:v for k,v in g.items() if k!='where'}) for g in windows})==1,
                    '只能把同一承诺的分起点窗口列在一起')
    origins={k:m.start(row['initial']) for k,row in policies.items()}
    require(sorted(origins.values())==sorted(m.initial),'各政策必须覆盖全部初态且互不重复')
    table={}
    reached=set()
    for name,src in origins.items():
        prev=paths(m,src)
        # Changing policy inside the history would invalidate the attribution.
        selector=policies[name]['initial']
        require(all(all(canonical(m.states[i][k])==canonical(v) for k,v in selector.items()) for i in prev),
                '政策筛选字段在过程中改变，需另设不可变的政策编号')
        reached.update(prev)
        per={}
        for short,entry in groups.items():
            rows=[one(k,model,scope,prev) for k in entry['goals']]
            per[short]=dict(status=outcome(rows),records=[row for row in rows if row['status']!='outside'])
        table[name]=dict(start=src,selector=selector,states=list(prev),claims=per)
    require(reached==set(scope['reachable']),'按政策展开的可达范围和证明不一致')
    decision=select(table,premises)
    summary=dict(matrix=first['sha256'],mapping=sha(mapping),checklist=sha(claims),
                 claims=groups,policies=table,blockers=m.notes,decision=decision,
                 sources=model['sources'],operation_names={x['op']:x['text'] for x in b['actions'].values()},
                 elapsed_ms=round((perf_counter()-start)*1000,3))
    summary['seal']=digest(summary)
    if decision['status']=='compare':
        keep=decision['considered']
        case['worlds']={k:v for k,v in case['worlds'].items() if k in keep}
        case['provenance']['review']=dict(seal=summary['seal'],conditions=[groups[x]['text'] for x in premises],
            claims={k:{t:obj['status'] for t,obj in table[k]['claims'].items()} for k in keep},
            wording={n:v['text'] for n,v in groups.items()})
    else:case=None
    return summary,case


def render(report):
    claims=report['claims']
    sel=report['decision']
    lines=['# 各种做法分别能兑现哪些承诺','','所有结论仅限这次矩阵。下列条件只用于试算，未采纳、未冻结。','']
    if sel['suppose']:
        lines+=['本次同时要求','']+['- '+claims[n]['text'] for n in sel['suppose']]+['']
    if sel['status']=='conflict':
        lines+=['**现有候选没有一种能同时做到。** 下列一组条件已足以排除所有候选，在这组中去掉任一项就无法再排除全部。仍可另提做法。','']
        lines.extend('- '+claims[n]['text'] for n in sel['conflict'])
    elif sel['pending']:lines+=['有条件尚未判清，暂停推举候选。']
    else:lines+=['保留比较　'+'、'.join(sel['considered'])]
    lines+=['','| 做法 | '+' | '.join(claims)+' |','|---|'+'---|'*len(claims)]
    for name,item in report['policies'].items():
        labels={'pass':'成立','unknown':'未决','fail':'不成立'}
        lines+=['| '+name+' | '+' | '.join(labels[x['status']] for x in item['claims'].values())+' |']
    lines+=['']+['- '+n+'　'+x['text'] for n,x in claims.items()]+['','## 逐项回查']
    for name,item in report['policies'].items():
        lines+=['','### '+name,'']
        for k,row in item['claims'].items():
            if row['status']=='pass':continue
            if not row['records']:lines+=['- '+k+'　缺少适用窗口']
            for rec in row['records']:
                if rec['status']=='pass':continue
                steps=[report['operation_names'].get(step['op'],step['op'])+
                       ('（被拒绝）' if step['decision']=='deny' else '') for step in rec.get('steps',[])]
                lines+=['- '+k+'　'+(' → '.join(steps)+'。' if steps else '')+rec['reason']+'。']
    if report['blockers']:lines+=['','## 原矩阵仍有阻断','']+['- '+x for x in report['blockers']]
    return '\n'.join(lines)+'\n'


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mapping',type=Path)
    ap.add_argument('claims',type=Path)
    ap.add_argument('--suppose',nargs='+',default=[])
    ap.add_argument('--out',required=True,type=Path)
    args=ap.parse_args()
    try:
        report,case=evaluate(args.mapping,args.claims,args.suppose)
        page=render(report)
        args.out.mkdir(exist_ok=False,parents=True)
        for name,value in [('review',report),('study',case)]:
            if value is not None:
                (args.out/(name+'.json')).write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        (args.out/'report.md').write_text(page,encoding='utf8')
        result=report['decision']['status']
        print(result,len(report['decision']['considered']))
        sys.exit({'conflict':1,'unknown':3}.get(result,0))
    except (ValueError,KeyError,TypeError,IndexError,OSError,AttributeError) as e:
        print('不能归属到具体方案',e,file=sys.stderr)
        sys.exit(2)
