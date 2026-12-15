"""Display a single branch of a verified observation strategy. Never commits an answer."""
from pathlib import Path
import argparse,sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from belief import read
from spec_only import require,digest

def context(spec):
    source=spec.get('provenance') or {}
    if source.get('previous') and 'base' in source:source=source['base'] or {}
    review=source.get('review')
    blocked=bool(source.get('blockers') or any(x.get('blockers') for x in source.get('sources',{}).values()))
    if review:
        require(set(review['claims'])=={w['class'] for w in spec['worlds'].values()},'候选与条件表不匹配')
    return review,blocked


def implications(a,step,review):
    if not review:return {}
    result={}
    for reply,dst in step['after'].items():
        labels=a['graph'][dst]['labels']
        holds={}
        for key in review['wording']:
            outcomes={review['claims'][x][key] for x in labels}
            holds[key]=next(iter(outcomes)) if len(outcomes)==1 else 'mixed'
        result[reply]=dict(classes=labels,claims=holds)
    return result


def page(folder,choices,decision=False,watch=None):
    spec=read(folder/'study.json')
    a=read(folder/'analysis.json')
    require(a['input']==digest(spec) and a['seal']==digest({k:v for k,v in a.items() if k!='seal'}),
            '原始场景或策略已发生变化')
    require(a['status']=='guaranteed','没有对所有结果都有效的方案，请先查不可区分情境或未决项')
    review,blocked=context(spec)
    require(not watch or (decision and review and watch in review['wording']),'要观察的承诺未关联当前政策')
    node=0
    chosen=list(choices)
    prefix=[]
    transcript=[]
    bound=a['current']['worst']
    policy=a['current']['policy']
    while len(a['graph'][node]['labels'])>1:
        step=policy[str(node)]
        require(step['worst']<=bound and bound>0,'策略没有有限下降')
        bound=step['worst']-1
        name=spec['actions'][step['action']]
        responses=list(step['after'])
        if len(responses)>1 and not chosen:
            # If the same policy could yield several replies, ask for an observation,
            # never ask the person to choose a favorable random outcome.
            possible={}
            for wid,src in a["graph"][node]["worlds"]:
                world=spec["worlds"][wid]
                possible.setdefault(world["class"],set()).update(world["table"][src][step["action"]])
            variable=not decision or any(len(values)>1 for values in possible.values())
            title='# 先看这一步的结果' if variable else '# 当前只需决定这一件事'
            prompt='这一步实际看到了什么？' if variable else '这时应当发生什么？'
            scenario=spec['scenario']
            source=spec.get('provenance') or {}
            if source.get('previous') and source.get('assumption'):
                scenario=scenario.removesuffix(' 仅在纸面演练。'+source['assumption'])
                scenario+=' '+source['assumption']
            lines=[title,'',scenario,'']
            if review and decision and review['conditions']:
                facts=[x.rstrip('。') for x in review['conditions']]
                if len(facts)<=2:
                    lines+=['本轮假定满足“'+'”、“'.join(facts)+'”。','']
                else:
                    lines+=['本轮沿用已列的 '+str(len(facts))+' 项条件假设，仍待审阅。','']
            if prefix:lines+=[' → '.join(prefix),'']
            impacts=implications(a,step,review) if not variable else {}
            show=bool(impacts and watch and len({x['claims'][watch] for x in impacts.values()})>1)
            if show:lines+=['这一题会影响“'+review['wording'][watch].rstrip('。')+'”这项承诺。','']
            lines+=[name+'。'+prompt,'']
            wording={'pass':'仍能兑现','fail':'无法兑现','unknown':'尚未核实','mixed':'还要看其他选择'}
            for n,t in enumerate(responses,1):
                note='（'+wording[impacts[t]['claims'][watch]]+'）' if show else ''
                lines.append(f'{n}. {t}'+note)
            lines+=['','没拿到结果就先保留所有可能。看到其他情况也可以直接说。' if variable else '也可以另说一种做法或稍后再定。']
            return lines,dict(node=node,prior=transcript,options=responses,ready=False,adopted=False,
                              kind='observation' if variable else 'decision',impacts=impacts,
                              source_blocked=blocked,review=review['seal'] if review else None,
                              conditions=review['conditions'] if review else [])
        n=chosen.pop(0) if len(responses)>1 else 1
        require(1<=n<=len(responses),'该步骤没有这一选项')
        reply=responses[n-1]
        transcript.append(dict(node=node,action=step['action'],reply=reply,choice=n if len(responses)>1 else None))
        node=step['after'][reply]
        if step['action']=='fresh_case' and spec.get('provenance',{}).get('previous'):
            prefix=['换一场相同起点的演练']
        else:
            prefix.append(name+'（'+reply+'）')
    require(not chosen,'该分支已结束，不能多选')
    label=a['graph'][node]['labels'][0]
    lines=['# 在已列方案中只剩一种解释','',label,'']
    claims=review['claims'][label] if review else {}
    if review:
        for status,meaning in [('fail','无法同时兑现的条件'),('unknown','仍需核对的条件'),('pass','在本模型中成立的条件')]:
            texts=[review['wording'][k] for k,v in claims.items() if v==status]
            if texts:lines+=['## '+meaning,'',*['- '+t for t in texts],'']
    if blocked:lines+=['原研究仍有待定条件或反例。识别出候选不代表它可以投入开发。','']
    lines+=['仅供对照。仍须核实业务范围和业务方的明确采纳。']
    return lines,dict(node=node,prior=transcript,options=[],ready=True,candidate=label,adopted=False,
            source_blocked=blocked,review=review['seal'] if review else None,claims=claims,frozen=False)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path)
    ap.add_argument('--decision',action='store_true',help='仅比较可供业务方选择的政策，判断事实时省略')
    ap.add_argument('--path',type=int,nargs='+',default=[],help='仅用于试演，按顺序传入各分歧的选项号')
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--watch',help='业务方关心的一个承诺编号。各选项后果有差异时才显示')
    args=ap.parse_args()
    try:
        lines,meta=page(args.folder,args.path,args.decision,args.watch)
        meta.update(path=args.path,study=read(args.folder/'analysis.json')['seal'],decision_mode=args.decision)
        args.out.mkdir(parents=True,exist_ok=False)
        (args.out/'next.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
        (args.out/'branch.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        print('candidate' if meta['ready'] else 'question')
    except (ValueError,KeyError,TypeError,AttributeError,OSError,IndexError) as exc:sys.exit('问题未生成。'+str(exc))
