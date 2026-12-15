"""Bind an accepted, proved slice to module-level delivery tasks before implementation."""
from pathlib import Path
import argparse, sys, json
sys.path.insert(0,str(Path(__file__).resolve().parent))
import spec_only as core
import reply_binding
from spec_only import require
from focus_checks import load,verify
from hashlib import sha256

def sha(path):
    return sha256(path.read_bytes()).hexdigest()

def round_check(folder):
    record=load(folder/'round.json')
    verify(record)
    require(sha(folder/'brief.json')==record['brief_hash'] and
            sha(folder/'review.md')==record['review_hash'],'原话或审阅材料发生变化')
    return record

def tasks(build,folder,owners):
    r=round_check(folder)
    brief=load(folder/'brief.json')
    c=load(build/'contract.json')
    lock=load(build/'proof/model.lock.json')
    verify(c)
    verify(lock)
    require(c["kind"] in ("demo","project"),"文档核对没有产品批准，不能转开发交接")
    require(c['lock']==lock['seal'] and lock['complete'] and not lock['blockers'] and
            c['model_hash']==sha(build/'model.json')==lock['inputs']['model'] and
            c['round']==r['seal'] and c['review']==r['review_hash'] and r['history'][-1]['op']=='approve'
            and c['approval']==r['history'][-1]['quote'] and c['review']==r['history'][-1]['hash']
            and c['kind']==r['history'][-1].get('scope','demo')
            and r['result']['status']=='approved' and not r['result']['questions'] and not r['answers']['other'],
            '未确认、未冻结或来源不一致')
    trace=reply_binding.ready(r,brief,c['duties'])
    require(trace==c.get('reply_check'),'原始回答与合同的依据不同')
    if trace:
        for claim in trace['bound'].values():
            for goal in claim['goals']:
                require(goal in lock['model']['goals'],'没有对应的冻结证明')
    require(set(owners)==set(c['events']),'每个事件需要一个责任模块')
    for event,row in owners.items():
        core.keys(row,'actor module commit check')
        require(all(map(core.label,row.values())),'角色、模块、提交点和验证项都要说明')
    impact=load(build/'impact.json')
    out=[]
    for key,row in c['rows'].items():
        e=row['on']
        require(key==row['at']+'.'+e and row['reachable']==(row['at'] in c['paths']),'映射与业务域不一致')
        if row['reachable']:
            require(r['result']['fixed'][key]==row['code'],'与批准版本不一致')
        out.append(dict(id=key,owner=owners[e],prefix=c['paths'].get(row['at']),request=row,
            impact=next((k for k in ['direct','downstream','untouched'] if key in impact.get(k,[])),'initial')))
    if trace:
        for task in out:
            task['claims']={k:val['goals'] for k,val in trace['bound'].items() if task['id'] in val['rows']}
        require(set().union(*(set(t['claims']) for t in out))==
                {k for k,row in trace['bound'].items() if row['rows']},'有采用的要求未关联到任务')
    return dict(kind=c['kind'],contract=c['seal'],review=c['review'],approval=c['approval'],
                **(dict(reply_check=trace,proof=lock['seal'],reply_history=r['reply_bundle']['review'],
                        carried_notes=r['reply_bundle']['notes']) if trace else {}),
                origins=brief["sources"],decisions=r['history'],tasks=out,impact_sha256=sha(build/'impact.json'))

def guide(data,c):
    lines=['# '+('教学演练' if c['kind']=='demo' else '开发交接'),'',
           c['inside'],'','不覆盖　'+c['outside'],'','采纳依据　'+c['approval'],'',
           '每一行从列出的阶段发起。拒绝时不改状态、回执或数量。域外输入在入口拒绝并核实来源。权限假定调用方身份已核实。']
    if 'reply_check' in data:
        lines+=['','## 已审阅的原话与核对项','']
        for key,item in data['reply_check']['bound'].items():
            targets='、'.join(item['rows']) or ('本次范围' if item['kind']=='scope' else '本期范围外')
            lines.append('- '+key+'　“'+item['origin'][0]['quote']+'”　'+targets+'　'+'、'.join(item['goals']))
        history=data['reply_history']
        if history['replaced']:
            lines+=['','## 已失效的回答','']
            by_id={x['id']:x for x in history['claims']}
            for old,new in history['replaced'].items():
                lines.append('- '+old+' “'+by_id[old]['quote']+'” 已失效。见 '+new+' “'+by_id[new]['quote']+'”。')
    for e,action in c["events"].items():
        items=[t for t in data["tasks"] if t["request"]["on"]==e]
        x=items[0]["owner"]
        lines+=['',f'## {action}','',f'由{x["actor"]}发起，落实到 `{x["module"]}`。{x["commit"]}。用 `{x["check"]}` 核对。','',
                '| 请求 | 到达前提 | 响应和后态 | 额外效果 |','|---|---|---|---|']
        for t in items:
            z=t['request']
            prefix='域外' if t['prefix'] is None else ' → '.join(c['events'][v[1]] for v in t['prefix']) or '从初态开始'
            outcome=('接受' if z['decision']=='allow' else '拒绝')+'，'+z['text']+' → '+c['states'][z['to']]
            effects='、'.join(c['effects'][x] for x in z['emit']) or '无'
            lines.append(f"| {t['id']} | {prefix} | {outcome} | {effects} |")
    return '\n'.join(lines+['','对照 tasks.json 查看原话、改口记录、正反例前缀和变更影响。文件映射为开发约定，运行结果需另取证。',''])

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ('build','accepted','owners'):ap.add_argument(key,type=Path)
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    try:
        data=tasks(a.build,a.accepted,load(a.owners))
        page=guide(data,load(a.build/'contract.json'))
        a.out.mkdir(parents=True,exist_ok=False)
        (a.out/'tasks.json').write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        (a.out/'tasks.md').write_text(page,encoding='utf8')
        print(len(data['tasks']),data['kind'])
    except (ValueError,OSError,TypeError,KeyError,IndexError,AttributeError) as e:sys.exit('无法交接。'+str(e))
