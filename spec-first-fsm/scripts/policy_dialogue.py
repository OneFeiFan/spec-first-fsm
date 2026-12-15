"""Use one recorded reply at a time. Binding a branch never approves or freezes it."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from ask_policy import page
from contrast import read,sha
from spec_only import require,digest,label


def state(history):
    active=[]
    for answer in history:
        if answer['op']=='undo':
            require(active,'没有可撤销的答复')
            active.pop()
        else:
            if active and active[-1]['op']=='defer':active.pop()
            active.append(answer)
    path=[it['choice'] for it in active if it['op'] in ('choose','observe')]
    hold=active[-1] if active and active[-1]['op'] in ('other','defer') else None
    return path,hold


def outstanding(old):
    revision=old.get('revision') or {}
    notes=list(revision.get('open_notes',[]))
    _,hold=state(old['history'])
    if hold and hold['op']=='other':
        notes.append(dict(quote=hold['quote'],source=old['study'],question=hold['question']))
    return notes


def prior(folder):
    old=read(folder/'session.json')
    require(old['seal']==digest({k:v for k,v in old.items() if k!='seal'})
        and sha(folder/'next.md')==old['page_hash'],'旧问题或记录已被改动，不能接续')
    return old


def run(a):
    require(not a.out.exists(),'请用新目录留存这一轮')
    op=next((k for k in ('choose','observe','defer','undo','other') if getattr(a,k) is not None),None)
    study=read(a.folder/'analysis.json')['seal']
    tools={name:sha(Path(__file__).with_name(name)) for name in ('ask_policy.py','policy_dialogue.py')}
    log=[]
    before=None
    revision=None
    decision,watch=a.decision,a.watch
    if a.prev:
        require(op and label(a.quote) and not a.decision and not a.watch,'接续时只录入一项答复及其原话')
        old=prior(a.prev)
        require(old['study']==study and old['tools']==tools,'场景或工具版本不一致，请另开修订并重新核对')
        log=old['history']
        before=old['seal']
        revision=old['revision']
        decision,watch=old['decision'],old['watch']
        path,hold=state(log)
        lines,last=page(a.folder,path,decision,watch)
        require(last==old['branch'],'旧答复无法重放到同一题')
        answer=dict(op=op,quote=a.quote,question=old['page_hash'],node=last['node'])
        if op!='undo':
            require(not last['ready'] and (not hold or hold['op']=='defer'),'当前没有可直接继续的问题，请撤销或修订')
            if hold:answer['question']=hold['question']
            if op in ('choose','observe'):
                require(last['kind']==('decision' if op=='choose' else 'observation'),
                    '现场观察与业务选择不能互相替代')
                choice=getattr(a,op)
                require(1<=choice<=len(last['options']),'此题没有这个选项')
                answer.update(choice=choice,reply=last['options'][choice-1])
            elif op=='defer':
                require(not hold,'这题已经暂缓')
        log.append(answer)
    elif a.revision:
        require(not op and label(a.quote),'另开版本时记录修订原因，不继承答案')
        old=prior(a.revision)
        require(old['study']!=study or old['tools']!=tools,'没有版本差异，请继续原轮或撤销')
        revision=dict(previous=old['seal'],study=old['study'],old_history=old['history'],reason=a.quote,
                      open_notes=outstanding(old))
    else:require(not op and a.quote is None,'第一轮只能出题，不可代答')
    path,hold=state(log)
    lines,branch=page(a.folder,path,decision,watch)
    status='identified' if branch['ready'] else branch['kind']
    if hold:
        if hold['op']=='defer':
            status='deferred'
            lines=['# 暂时保留本题','','没有采纳任何选项。原问题和选项保存在本轮记录中。']
        else:
            status='revise'
            lines=['# 现有选项不够','','已保留原话，先修订候选规则，不能套用最相似的答案。']
    pending=(revision or {}).get('open_notes',[])
    if pending:
        lines.extend(['','另有 '+str(len(pending))+' 条旧版意见未核对。请在修订需求时保留原话。'])
        if branch['ready']:
            status='identified_with_open_notes'
            lines.extend(['','这里只定位到条件相符的候选，不能据此结束需求审阅。'])
    a.out.mkdir(parents=True)
    (a.out/'next.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    record=dict(study=study,tools=tools,previous=before,revision=revision,history=log,path=path,decision=decision,
                watch=watch,status=status,branch=branch,page_hash=sha(a.out/'next.md'),adopted=False,frozen=False)
    record['open_notes']=outstanding(record)
    record['seal']=digest(record)
    (a.out/'session.json').write_text(json.dumps(record,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    return status


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path)
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--decision',action='store_true')
    ap.add_argument('--watch')
    link=ap.add_mutually_exclusive_group()
    link.add_argument('--prev',type=Path)
    link.add_argument('--revision',type=Path)
    action=ap.add_mutually_exclusive_group()
    for op in ['choose','observe']:action.add_argument('--'+op,type=int)
    for op in ['defer','undo','other']:action.add_argument('--'+op,action='store_true',default=None)
    ap.add_argument('--quote')
    try:print(run(ap.parse_args()))
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,OSError) as e:
        print('本轮没有接续。'+str(e),file=sys.stderr)
        sys.exit(2)
