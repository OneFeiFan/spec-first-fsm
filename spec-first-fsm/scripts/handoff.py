"""Bind an accepted, proved slice to module-level delivery tasks before implementation."""
from pathlib import Path
from collections import defaultdict
import argparse, sys, json, re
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

def impact_scope(c):
    fields=('first','states','events','inside','outside','duties','channels','effects','engine','kind')
    return {**{k:core.digest(c[k]) for k in fields},'reply_check':core.digest(c.get('reply_check'))}

def previous_basis(c):
    return dict(contract=c['seal'],lock=c['lock'],requests=core.digest(sorted(c['rows'])),
                rows=core.digest(c['rows']),scope=impact_scope(c),impact_bound='impact_sha256' in c)

def scope_changes(previous,c):
    now=impact_scope(c)
    before=previous['scope']
    require(isinstance(before,dict) and before.keys()==now.keys() and type(previous['impact_bound']) is bool,
            '缺少旧复核范围')
    changed=[k for k in now if before[k]!=now[k]]
    if not previous['impact_bound']:changed.append('previous_impact')
    return changed

def downstream(before,after,direct):
    # Both versions can contribute successors. A cycle can affect the starting stage.
    edges=defaultdict(set)
    affected=set()
    for table in (before,after):
        for key,row in table.items():
            if key in direct and row['reachable']:affected.add(row['to'])
            if row['decision']=='allow':edges[row['at']].add(row['to'])
    todo=list(affected)
    while todo:
        for dest in edges[todo.pop()]-affected:
            affected.add(dest)
            todo.append(dest)
    return {k for k,row in after.items() if k not in direct and row['at'] in affected}

def impact_groups(build,c):
    rows=c['rows']
    if 'impact_sha256' not in c:
        # Pre-binding contracts can still describe the work, never narrow it.
        return 'review_all',dict.fromkeys(rows,'review_all'),[]
    raw=(build/'impact.json').read_bytes()
    require(sha256(raw).hexdigest()==c['impact_sha256'],'变更影响表摘要与合同不符')
    impact=json.loads(raw,object_pairs_hook=core.unique)
    mode=impact['mode']
    previous=c['previous']
    require(impact['new_lock']==c['lock'] and impact['new_round']==c['round'],
            '变更影响表与本轮证明或采纳记录不符')
    groups={}
    for group in ('direct','downstream','untouched','retired'):
        keys=impact[group]
        require(isinstance(keys,list) and all(map(core.label,keys)),'影响分组必须是请求编号列表')
        for key in keys:
            require(key not in groups,'影响分组重复请求 '+key)
            groups[key]=group
    retired=set(impact['retired'])
    require(set(groups)-retired==set(rows),'影响分组与当前请求不一致')
    if previous is None:
        require(mode=='first' and not retired and set(impact['direct'])==set(rows)
                and not any(k in impact for k in ('old_contract','old_lock','changes','scope_changes')),
                '首次交接须逐项复核，不能沿用旧版分类')
    else:
        require(all(re.fullmatch('[0-9a-f]{64}',previous[k]) for k in ('contract','lock')) and
                impact['old_contract']==previous['contract'] and impact['old_lock']==previous['lock'],
                '变更影响表与旧合同或旧证明不符')
        changed=impact['scope_changes']
        require(isinstance(changed,list) and all(map(core.label,changed)) and
                ((mode=='delta' and not changed and not retired) or
                 (mode=='review_scope' and changed and not impact['untouched'])),
                '复核范围与影响分组不一致')
        # Restore the complete old table before trusting any proposed exclusions.
        pending=set(impact['direct'])|retired
        prior=dict(rows)
        require(isinstance(impact['changes'],list),'变更明细必须为列表')
        for change in impact['changes']:
            key=change['key']
            require(key in pending and core.canonical(change['after'])==core.canonical(rows.get(key)),
                    '变更明细与本轮请求不符')
            pending.remove(key)
            old=change['before']
            if old is None:
                require(key not in retired and mode=='review_scope','新增请求应复核范围，移除项须有旧请求')
                del prior[key]
            else:
                require(key==old['at']+'.'+old['on'],'旧请求编号与变更明细不符')
                require(core.canonical(old)!=core.canonical(change['after']),'变更明细中存在未变请求')
                prior[key]=old
        require(not pending and core.digest(sorted(prior))==previous['requests'],'旧请求范围或变更明细不完整')
        if not {'rows','scope','impact_bound'}<=previous.keys():
            return 'review_all',dict.fromkeys(rows,'review_all'),impact['retired']
        require(core.digest(prior)==previous['rows'],'变更明细无法还原旧请求表')
        require(changed==scope_changes(previous,c),'复核范围与旧合同不一致')
        if mode=='delta':
            tail=downstream(prior,rows,set(impact['direct']))
            require(tail==set(impact['downstream']),'下游分组与新旧请求路径不符')
    return mode,groups,impact['retired']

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
    if c['kind']=='project':
        reply_binding.project_scope(r,c['approval'])
    derived=None
    require(('stage_certificate' in c)==('derivation' in brief),'生效证据与交接合同不配套')
    if 'derivation' in brief:
        import stage_bridge
        derived=stage_bridge.verify(brief,c['kind'],r,c)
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
    mode,groups,retired=impact_groups(build,c)
    out=[]
    for key,row in c['rows'].items():
        e=row['on']
        require(key==row['at']+'.'+e and row['reachable']==(row['at'] in c['paths']),'映射与业务域不一致')
        if row['reachable']:
            require(r['result']['fixed'][key]==row['code'],'与批准版本不一致')
        out.append(dict(id=key,owner=owners[e],prefix=c['paths'].get(row['at']),request=row,
            impact=groups[key]))
        if derived:
            out[-1]['activation']={k:derived['support'][int(row[k][1:])] for k in ('at','to')}
    if trace:
        for task in out:
            task['claims']={k:val['goals'] for k,val in trace['bound'].items() if task['id'] in val['rows']}
        require(set().union(*(set(t['claims']) for t in out))==
                {k for k,row in trace['bound'].items() if row['rows']},'有采用的要求未关联到任务')
    return dict(kind=c['kind'],contract=c['seal'],review=c['review'],approval=c['approval'],
                **(dict(derivation=derived) if derived else {}),
                **(dict(reply_check=trace,proof=lock['seal'],reply_history=r['reply_bundle']['review'],
                        carried_notes=r['reply_bundle']['notes']) if trace else {}),
                  **(dict(review_chain=r['reply_bundle']['review_chain']) if trace and 'review_chain' in trace else {}),
                origins=brief["sources"],decisions=r['history'],tasks=out,impact_mode=mode,
                impact_sha256=c.get('impact_sha256'),retired=retired)

def guide(data,c):
    lines=['# '+('教学演练' if c['kind']=='demo' else '开发交接'),'',
           c['inside'],'','不覆盖　'+c['outside'],'','采纳依据　'+c['approval'],'',
           '每一行从列出的阶段发起。拒绝时不改状态、回执或数量。域外输入在入口拒绝并核实来源。权限假定调用方身份已核实。']
    if 'derivation' in data:
        m=data['derivation']['source']['model']
        lines+=['','## 首次生效的依据','',
                '下列观察只用于判断生效时间。前置顺序、拒绝重试与原子处理是单列的建模前提。'
                '在 tasks.json 中按每项 activation 的前后阶段查看边界及对应观察。','']
        for row in m['evidence']:
            lines.append('- '+row['id']+'　“'+row['anchor']+'”')
    if data['impact_mode']=='review_all':
        lines+=['','旧合同缺少影响表或旧请求的核对依据。本次全量复核，不能据旧表缩减范围。']
    if data['impact_mode']=='review_scope':
        lines+=['','复核范围有变或缺少旧版依据。请核对全部请求。']
    if data['retired']:
        lines+=['','已移除的请求也需核对旧入口和下游影响。见 impact.json。','、'.join(data['retired'])]
    if data['impact_mode'] in ('delta','review_scope') and any(t['impact']=='direct' for t in data['tasks']):
        lines+=['','按请求编号对照 impact.json 中的新旧规则号。凡编号变化，须重新映射实现位置和验证证据。']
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
