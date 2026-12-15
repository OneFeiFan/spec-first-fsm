"""Continue a stored counterexample through the moment someone tries to use a promise."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from belief_matrix import project,matches
from contrast import read,sha
from spec_only import digest,require


def events(mapping,proof,policy,record):
    scope=proof['scopes'][-1]
    rows={(r['src'],r['op'],r['context']):r for r in scope['matrix']}
    keys=[]
    state=policy['start']
    for step in record['steps']:
        ctx=step['context']
        op=step['op']
        require(step['src']==state,'反例的前后状态没有衔接')
        row=rows[state,op,ctx]
        dest=step['dst']
        require(step['decision']==row['decision'] and
                (dest in row['targets'] if row['decision']=='allow' else state==dest),
                '反例与原矩阵不一致')
        labels=[k for k,x in mapping['actions'].items() if x['op']==op and matches(scope['contexts'][ctx],x['input'])]
        require(len(labels)==1,'反例涉及未映射或不唯一的入口')
        keys.append(labels[0])
        state=dest
    require(state==record['end'],'反例末态与原记录不一致')
    return keys


def follow(world,actions):
    # Retain every hidden alternative. Never join one arbitrarily chosen reply per step.
    current=set(world['start'])
    steps=[]
    for action in actions:
        outcomes={}
        for src in current:
            for reply,dests in world['table'][src][action].items():
                outcomes.setdefault(reply,set()).update(dests)
        steps.append(dict(action=action,from_states=sorted(current),
                          replies={k:sorted(v) for k,v in sorted(outcomes.items())}))
        current=set().union(*outcomes.values())
    return steps


def loss_point(proof,goal,world,steps):
    scope=proof['scopes'][-1]
    g=scope['goals'][goal]
    if g['kind']!='recover':return None
    reachable=set(g['can_reach'])
    ranks=scope['games'][goal]['ranks']['possible']
    groups=[set(map(int,world['start']))]
    groups.extend({int(d) for dest in step['replies'].values() for d in dest} for step in steps)
    for states in groups:
        require(states and all((n in reachable)==(ranks[str(n)]>=0) for n in states),
                '目标逆向路径和可达性等级不符')
    # A single bad hidden state does not make every observed possibility irrecoverable.
    first=next((n for n,states in enumerate(groups) if states.isdisjoint(reachable)),None)
    if first is None:return None
    require(all(states.isdisjoint(reachable) for states in groups[first:]),'后续步骤越出了无法兑现的集合')
    trigger=next((n for n,states in enumerate(groups) if n>=first and states<=set(g['no_return'])),None)
    return dict(after=first,states=sorted(groups[first]),target=proof['model']['goals'][goal]['target'],
                failed_precondition_active_at=trigger,
                previously_possible=bool(first and groups[first-1]&reachable),
                target_seen_earlier=any(x & set(g['targets']) for x in groups[:first]))


def explain(a):
    report=read(a.review)
    require(report['seal']==digest({k:v for k,v in report.items() if k!='seal'}) and
            report['mapping']==sha(a.mapping),'承诺表或映射已改变')
    b=read(a.mapping)
    spec=project(a.mapping)
    policy=report['policies'][a.policy]
    failed=policy['claims'][a.claim]
    records=[row for row in failed['records'] if row['status']=='fail' and 'steps' in row
             and (not a.goal or row['goal']==a.goal)]
    require(len(records)==1,'需要一条有实际操作的反例。多条时用 --goal 指定，不能凭缺少路径编造操作')
    rec=records[0]
    proof=a.mapping.parent/b['policies'][a.policy]['file']
    require(sha(proof)==report['matrix'],'与证明版本不一致')
    raw=read(proof)
    prefix=events(b,raw,policy,rec)
    require(all(k in spec['actions'] for k in a.then),'后续操作没有对应的可见入口')
    labels=[a.policy,*a.compare]
    require(len(set(labels))==len(labels) and set(labels)<=set(report['policies']),'对照做法重复或未定义')
    actions=prefix+a.then
    observations={k:follow(spec['worlds'][k],actions) for k in labels}
    states={k:report['policies'][k]['claims'][a.claim]['status'] for k in labels}
    loss={k:loss_point(raw,rec['goal'],spec['worlds'][k],observations[k]) for k in labels}
    data=dict(review=report['seal'],goal=rec['goal'],claim=a.claim,policy=a.policy,status=states,loss=loss,
              target_text=a.target_text,
              prefix=prefix,then=a.then,observations=observations,frozen=False,adopted=False)
    data['seal']=digest(data)
    lines=['# “'+report['claims'][a.claim]['text']+'”能做到吗？','',spec['scenario'],'',
           '只替换做法，操作顺序保持不变。表中显示参与者看见的回执。','',
           '| 步骤 | 动作 | '+' | '.join(labels)+' |','|---|---|'+'---|'*len(labels)]
    ambiguous=False
    def cell(txt):return txt.replace('|','｜').replace('\n',' ')
    for i,op in enumerate(actions):
        cells=[]
        for name in labels:
            replies=list(observations[name][i]['replies'])
            ambiguous |= len(replies)>1
            cells.append(' 或 '.join(map(cell,replies)))
        phase='反例' if i<len(prefix) else '后续'
        lines.append('| '+str(i+1)+' · '+phase+' | '+cell(spec['actions'][op])+' | '+' | '.join(cells)+' |')
    for name,cut in loss.items():
        if cut is None:continue
        when='第 '+str(cut['after'])+' 步后' if cut['after'] else '从起点开始'
        target='“'+a.target_text+'”' if a.target_text else '原目标'
        lines+=['',f'**{name}**　{when}，在本次推演范围内，即使继续重试或换用其他允许的操作，也没有路径能再实现{target}。']
        trigger=cut['failed_precondition_active_at']
        if trigger is not None and trigger>cut['after']:
            lines.append(f'到第 {trigger} 步，承诺适用的情形才实际发生。')
    lines+=['','## 对照原承诺','']
    verdict={'pass':'在原模型范围内成立','fail':'在原模型范围内不成立','unknown':'未能判定'}
    for name in labels:lines+=['- '+name+'　'+verdict[states[name]]]
    lines+=['','范围限制　'+raw['model']['scope']['outside']]
    if ambiguous:
        lines+=['','同一步有多个可能回复。表格逐步汇总所有可能，不能跨行随意拼接为一条实际历史。']
    lines+=['','反例来自原矩阵，后续步骤是另加的假设。承诺结论沿用原有范围，单次成功不能证明所有顺序都成功。未采纳、未冻结。']
    return data,'\n'.join(lines)+'\n'


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mapping',type=Path)
    ap.add_argument('review',type=Path)
    ap.add_argument('--policy',required=True)
    ap.add_argument('--claim',required=True)
    ap.add_argument('--goal')
    ap.add_argument('--target-text',help='经核对的恢复目标中文说明，原谓词保存在 trace.json')
    ap.add_argument('--then',nargs='+',required=True)
    ap.add_argument('--compare',nargs='+',default=[])
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args()
    try:
        data,report=explain(args)
        args.out.mkdir(parents=True,exist_ok=False)
        (args.out/'trace.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (args.out/'report.md').write_text(report,encoding='utf8')
        print(len(data['prefix']),'prefix',len(args.then),'follow-up')
    except (OSError,ValueError,IndexError,KeyError,TypeError,AttributeError) as e:
        print('没有可复查的场景。'+str(e),file=sys.stderr)
        sys.exit(2)
