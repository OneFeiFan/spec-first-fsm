"""Compare an independently recorded protocol against actual observations. Never infer missing observations."""
import sys,json,itertools,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import sha,read
from spec_only import canonical,require,digest
def traces(plan):
    for i in range(plan['depth']+1):
        yield from itertools.product(plan['actions'],repeat=i)
def index(rows):
    table={tuple(x['input']):x for x in rows}
    require(len(table)==len(rows),'重复的输入序列')
    return table
def compare(plan,expected,actual,unobserved=()):
    require(type(plan['depth']) is int and 1<=plan['depth']<=16 and plan['actions'] and
            sum(len(plan['actions'])**i for i in range(plan['depth']+1))<=4096,'观察范围超限')
    exp=index(expected)
    got=index(actual)
    domain=list(traces(plan))
    fields=set(plan['observations'])
    require(fields and set(exp)==set(domain) and set(unobserved)<=set(plan['actions']),'缺独立参考或范围不匹配')
    diffs=[]
    examined=0
    per={}
    for seq in domain:
        q=exp[seq]
        require(len(q['steps'])==len(seq) and set(q['initial'])==fields,'参考缺少步骤或初始观察')
        if seq:require(canonical(exp[seq[:-1]]['steps'])==canonical(q['steps'][:-1]),'独立预期前缀相悖')
        for action,step in zip(seq,q['steps']):
            require(step['action']==action and set(step)==fields|{'action'}|({'return'} if action not in unobserved else set()),'参考步骤或观察字段不符')
        if seq not in got:
            diffs.append(dict(input=seq,reason='缺运行证据'))
            continue
        row=got[seq]
        if canonical(row['initial'])!=canonical(q['initial']):
            diffs.append(dict(input=seq,reason='起点不一致',actual=row['initial'],expected=q['initial']))
            continue
        n=len(row['steps'])
        for i,action in enumerate(seq):
            if n<=i:
                diffs.append(dict(input=seq,at=i,reason='中途缺步骤'))
                break
            obs=dict(row['steps'][i])
            if action in unobserved:obs.pop('return',None)
            examined+=1
            per[action]=per.get(action,0)+1
            if canonical(q['steps'][i])!=canonical(obs):
                diffs.append(dict(input=seq,at=i,reason='实际行为不符',expected=q['steps'][i],actual=obs))
                break
        if n>len(seq):diffs.append(dict(input=seq,reason='出现额外步骤'))
    for seq in got.keys()-exp.keys():diffs.append(dict(input=seq,reason='多出未声明的输入'))
    diffs.sort(key=lambda x:(len(x['input']),x['input']))
    return dict(paths=len(domain),steps=examined,counts=per,first=diffs[:1],differences=len(diffs),
                status='mismatch' if diffs else 'matched_within_observed_bound',depth=plan['depth'],
                ignored_returns=list(unobserved))
def report(root,protocol,expected,actual,static,ignored):
    bundle=read(root/'bundle.json')
    plan=read(protocol)
    sample=read(actual)
    files=read(static)
    require(not bundle['issues'] and sample['planHash']==sha(protocol) and
            sample['observer']==sha(Path(__file__).with_name('observe_calls.mjs')) and
            files['reader']==sha(Path(__file__).with_name('js_paths.mjs')),'工具、输入或构建信息有变化')
    build=Path(sample['entry']).resolve().relative_to(root.resolve()).as_posix()
    module=bundle['outputs'][build]['entry']
    require(sample['sha256']==sha(root/build)==bundle['outputs'][build]['sha256'],'运行产物不符')
    pins={}
    for rel,x in {**bundle['inputs'],**bundle['outputs']}.items():
        path=(root/rel).resolve()
        require(path.is_relative_to(root.resolve()) and sha(path)==x['sha256'],'构建依赖已变化 '+rel)
        pins[rel]=x['sha256']
    def get(rel):
        choices=[f for f in files['files'] if Path(f['file']).resolve()==(root/rel).resolve() and f['sha256']==pins[rel]]
        require(len(choices)==1,'缺静态位置依据 '+rel)
        return choices[0]
    src,out=get(module),get(build)
    audit=compare(plan,read(expected),sample['rows'],ignored)
    audit['positions']={}
    for a,cmd in plan['actions'].items():
        matches={}
        for name,f in [('source',src),('bundle',out)]:
            refs=[x for x in f['entries'] if x['id'].split('.')[-1]==cmd['call']]
            matches[name]=[dict(id=x['id'],line=x['line'],branches=len(x['paths']),status=x['status']) for x in refs]
        audit['positions'][a]=matches
    audit['static']=[dict(status=f['status'],unresolved=[x['id'] for x in f['entries'] if x['unknown']],
        other_entries=[x['id'] for x in f['entries'] if not any(x['id'].split('.')[-1]==c['call'] for c in plan['actions'].values())])
        for f in (src,out)]
    audit['identity']=dict(files=pins,graph=sha(root/'bundle.json'),plan=sha(protocol),expected=sha(expected),
           sample=sha(actual),static=sha(static),runtime=sample['runtime'],comparer=sha(Path(__file__)))
    audit['seal']=digest(audit)
    return audit
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('root','protocol','expected','actual','static','out'):ap.add_argument(k,type=Path)
    ap.add_argument('--ignore-return',action='append',default=[])
    a=ap.parse_args()
    try:
        data=report(a.root,a.protocol,a.expected,a.actual,a.static,a.ignore_return)
        with a.out.open('x',encoding='utf8') as f:json.dump(data,f,indent=2,ensure_ascii=False)
        print(data['status'],data['steps'],data['first'])
        if data['differences']:sys.exit(1)
    except (ValueError,KeyError,OSError,TypeError,IndexError,AttributeError) as e:sys.exit('核对依据不足。'+str(e))
