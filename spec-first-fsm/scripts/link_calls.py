"""Trace observable behavior to the pre-read model. Never use expected state to fill an actual field."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import sha,read
from spec_only import require,canonical,digest,keys
from focus_checks import verify

def link(build,basis,expected,sample,comparison,encoding,tasks=None):
    c=read(build/'contract.json')
    lock=read(build/'proof/model.lock.json')
    verify(c)
    verify(lock)
    require(c['lock']==lock['seal'] and lock['complete'] and not lock['blockers'] and
            sha(build/'model.json')==c['model_hash']==lock['inputs']['model'],'模型证明与合同不符')
    prior=read(basis)
    require(prior['contract']==sha(build/'contract.json') and prior['proof']==sha(build/'proof/model.lock.json')
            and prior['expected']==sha(expected),'先验记录不匹配')
    obs=read(sample)
    result=read(comparison)
    verify(result)
    ident=result['identity']
    require(ident['sample']==sha(sample) and ident['expected']==sha(expected) and
            obs['sha256']==sha(Path(obs['entry'])) and ident['comparer']==sha(Path(__file__).with_name('compare_calls.py')),
            '对照输入或工具发生变化')
    enc=read(encoding)
    keys(enc,'states returns')
    states={canonical(val):state for state,val in enc['states'].items()}
    require(len(states)==len(enc['states']) and set(enc['states'])==set(c['paths']),'需要可区分且完整的状态观测')
    returns=enc['returns']
    aliases=set()
    for event in c['events']:
        used=[row for row in c['rows'].values() if row['on']==event and row['reachable']]
        codes={row['code'] for row in used}
        if event in result['ignored_returns']:
            require(event not in returns,'不能忽略已约定的回执')
            if any(row['decision']=='deny' for row in used):aliases.add(event)
        else:
            require(set(returns[event])==codes,'缺回执解释或多余解释')
            labels={}
            for row in used:
                name=canonical(returns[event][row['code']])
                before=labels.setdefault(name,row['decision'])
                if before!=row['decision']:aliases.add(event)
    task_rows={}
    if tasks:
        material=read(tasks)
        require(material['contract']==c['seal'] and material['kind']==c['kind'] and
                material.get('reply_check')==c.get('reply_check'),'交接来源不符')
        task_rows={row['id']:row for row in material['tasks']}
        require(set(task_rows)==set(c['rows']) and all(canonical(task_rows[k]['request'])==canonical(x)
                for k,x in c['rows'].items()),'交接任务不一致')
    visited={}
    failed=[]
    raw=sorted(obs['rows'],key=lambda x:len(x['input']))
    for trial in raw:
        state=states.get(canonical(trial['initial']))
        if state!=c['first']:
            failed.append(dict(input=trial['input'],reason='起点无法对应'))
            continue
        for index,step in enumerate(trial['steps']):
            e=step['action']
            key=state+'.'+e
            after=states.get(canonical({k:v for k,v in step.items() if k not in ('action','return','throw')}))
            row=c['rows'].get(key)
            if (not row or 'throw' in step or 'return' not in step or row['to']!=after or
                    (e not in result['ignored_returns'] and canonical(returns[e][row['code']])!=canonical(step['return']))):
                failed.append(dict(input=trial['input'],index=index,row=key,actual=step))
                break
            if key not in visited:
                visited[key]=dict(input=trial['input'],step=index,rule=row['rule'],actual=step,
                    locations=result['positions'][e],requires_effect_evidence=row['emit'],ambiguous_decision=e in aliases,
                    claims=[cid for cid,item in c.get('reply_check',{}).get('bound',{}).items() if key in item['rows']],
                    owner=task_rows[key]['owner'] if tasks else None)
            state=after
    missing=sorted(k for k,x in c['rows'].items() if x['reachable'] and k not in visited)
    data=dict(kind=c['kind'],contract=c['seal'],prior=sha(basis),comparison=result['seal'],map=sha(encoding),
        observed_rows=visited,missing=missing,mismatches=len(failed),first=failed[:1],
        unverified_effects=[k for k,x in visited.items() if x['requires_effect_evidence']],
        ambiguous=sorted(aliases),static=result['static'],depth=result['depth'])
    data['status']='mismatch' if failed or result['differences'] else (
        'partial' if missing or aliases or data['unverified_effects'] else 'bounded_observations_match')
    data['seal']=digest(data)
    return data

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('build','basis','expected','sample','comparison','encoding','out'):ap.add_argument(k,type=Path)
    ap.add_argument('--tasks',type=Path)
    a=ap.parse_args()
    try:
        result=link(a.build,a.basis,a.expected,a.sample,a.comparison,a.encoding,a.tasks)
        with a.out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,ensure_ascii=False)
        print(result['status'],len(result['observed_rows']),result['missing'],result['first'])
        sys.exit(dict(mismatch=1,partial=3,bounded_observations_match=0)[result['status']])
    except (KeyError,ValueError,TypeError,OSError,AttributeError,IndexError) as e:sys.exit('未能建立对应。'+str(e))
