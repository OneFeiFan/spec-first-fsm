"""Match V8 ranges to audited bundle declarations. Source links use export names, not guessed name similarity."""
from pathlib import Path
import argparse,json,sys
from collections import defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import digest,require,canonical
from contrast import read,sha
from build_inputs import inside

def coverage_entry(root,record,sample):
    # The collector records a real absolute filename. Equal bytes at another
    # location can resolve relative imports to a different set of modules.
    raw=sample.get('file')
    require(isinstance(raw,str) and raw,'缺少采集器记录的入口绝对路径')
    path=Path(raw)
    require(path.is_absolute() and root in path.parents and '..' not in path.parts,
            '运行入口必须是授权根目录内的绝对路径')
    actual=path.resolve(strict=True)
    require(actual==path and root in actual.parents and actual.is_file(),'运行入口真实路径不符')
    name=actual.relative_to(root).as_posix()
    row=record['outputs'].get(name)
    require(row and row.get('entry') and row['entry'] in record['inputs'],
            '运行路径没有对应的构建入口及来源')
    require(row['sha256']==sample['sha256'],'运行入口与构建记录的摘要不符')
    return name

def bind(root,record,static,sample):
    here=Path(__file__).resolve().parent
    require(sha(here/'source_flow.mjs')==static['mapper'] and
            sha(here/'local_coverage.mjs')==sample['collector'],'工具版本不符')
    root=root.resolve(strict=True)
    require(record['issues']==[] and not record['inputs'].keys() & record['outputs'].keys(),
            '构建证据有缺口或输入输出重名')
    artifact=coverage_entry(root,record,sample)
    src=record['outputs'][artifact]['entry']
    for name,x in {**record['inputs'],**record['outputs']}.items():
        p=inside(root,name)
        require(p.relative_to(root).as_posix()==name and p.is_file(),'模块或产物真实路径不匹配 '+name)
        require(sha(p)==x['sha256']==static['files'][name]['hash'],'模块或产物字节不匹配 '+name)
    nodes=static['nodes']
    source=static['files'][src]['exports']
    output=static['files'][artifact]['exports']
    names=defaultdict(list)
    for k,x in nodes.items():
        if x['file']==artifact and x['parent'] is not None:names[x['start'],x['end']].append(k)
    executed=defaultdict(list)
    uncertain=[]
    markers=set()
    traces=[]
    for i,row in enumerate(sample['records']):
        tag=canonical(row['tag'])
        require(tag not in markers,'检查点标识重复')
        markers.add(tag)
        found=[]
        for f in row['functions']:
            start,end,n=f['spans'][0]
            require(type(n) is int and n>0 and 0<=start<end,'缺少有效的函数执行范围')
            choices=names[start,end]
            if len(choices)!=1:
                uncertain.append(dict(checkpoint=i,name=f['name'],range=[start,end]))
                continue
            fn=choices[0]
            executed[fn].append(i)
            found.append(fn)
        traces.append(dict(tag=row['tag'],bundle_functions=sorted(set(found))))
    public={}
    def locate(point,entry,table):
        if not point or not point.get('target'):return None
        fn=nodes[point['target']]
        # A static map may cover additional files outside this build. Check
        # the source and emitted module sets independently, even for re-exports.
        deps=point.get('modules')
        require(isinstance(deps,list) and entry in deps and fn['file'] in deps,
                '入口或重导出目标不在静态依赖中 '+entry)
        for dep in deps:
            require(dep in record[table],f'{entry} 的依赖未在构建 {table} 中核实 {dep}')
        return dict(id=point['target'],name=fn['name'],file=fn['file'],line=fn['line'],column=fn['column'],
                    static=point['status'],dependencies=deps)
    for key in sorted(set(source)|set(output)):
        left=locate(source.get(key),src,'inputs')
        right=locate(output.get(key),artifact,'outputs')
        observed=executed.get(right['id'],[]) if right else []
        status='unresolved'
        if left and right:status='observed_function' if observed else 'not_seen'
        if key not in source:status='bundle_only'
        if key not in output:status='source_only'
        aliases=sorted(n for n,x in output.items() if right and n!=key and x.get('target')==right['id'])
        public[key]=dict(source=left,bundle=right,status=status,other_names=aliases,checkpoints=observed)
    return dict(scope='函数范围完全重合才计命中。公开名用于跨文件索引，内部调用也可能到达同一函数。不能据此推断具体调用边、分支或权限已验证。',
        input_hashes=dict(bundle=digest(record),static=digest(static),coverage=digest(sample),binder=sha(Path(__file__))),
        output=artifact,source=src,public=public,seen=dict(executed),unresolved=uncertain,traces=traces)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ('root','static','sample','out'):ap.add_argument(name,type=Path)
    a=ap.parse_args()
    try:
        raw=read(a.sample)
        root=a.root.resolve(strict=True)
        result=bind(root,read(inside(root,'bundle.json')),read(a.static),raw.get('coverage',raw))
        result['seal']=digest(result)
        with a.out.open('x',encoding='utf8') as f:json.dump(result,f,ensure_ascii=False,indent=1)
        print(len(result['public']),'exports',len(result['seen']),'identified functions',len(result['unresolved']),'unmatched samples')
    except (OSError,RuntimeError,ValueError,TypeError,AttributeError,KeyError,IndexError) as e:sys.exit('证据不足。'+str(e))
