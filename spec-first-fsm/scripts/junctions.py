"""Generate internal relation probes before proposing a shortlist. No keywords, decisions or project imports."""
from pathlib import Path
import itertools,json,argparse,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import require,label,keys,digest
from contrast import read
from premises import Budget,Limit

def anchored(row,text):
    require(label(row['anchor']) and row['anchor'] in text,'关系或动作需要逐字引文')
def probe(m,b):
    keys(m,'source relations actions','seen')
    text,links,ops=m['source'],m['relations'],m['actions']
    require(label(text) and isinstance(links,dict) and links and isinstance(ops,dict) and ops,'需要原话、关系和动作')
    for k,row in links.items():
        keys(row,'anchor left right')
        anchored(row,text)
        require(k.isidentifier() and all(label(row[s]) for s in ('left','right')) and row['left']!=row['right'],'区分关系的两端')
    touches={k:[] for k in links}
    for name,op in ops.items():
        keys(op,'anchor text reads writes')
        anchored(op,text)
        require(name.isidentifier() and label(op['text']),'动作需要名称和说明')
        for attr in ('reads','writes'):
            a=op[attr]
            require(isinstance(a,list) and len(a)==len(set(a)) and set(a)<=links.keys(),'读写关系列表重复或越界')
        require(op['reads'] or op['writes'],'动作没有关联')
        for k in set(op['reads']+op['writes']):touches[k].append(name)
    probes={}
    def add(id,k,kind,scene,**extra):
        b.check()
        probes[id]=dict(relation=k,anchor=links[k]['anchor'],kind=kind,scene=scene,**extra)
    for k,link in links.items():
        names=touches[k]
        require(names,'关系没有用于任何动作 '+k)
        # Two distinct tuples sharing exactly one endpoint, modulo renaming.
        for same,other,second in [('left','right',[0,1]),('right','left',[1,0])]:
            add(f'{k}:same:{same}',k,'tuple',
                f"两条记录的{link[same]}相同，{link[other]}不同。",rows=[[0,0],second],actions=names)
        for a,z in itertools.combinations(names,2):
            b.check()
            if k not in ops[a]['writes'] and k not in ops[z]['writes']:continue
            for first,last in [(a,z),(z,a)]:
                add(f'{k}:order:{first}:{last}',k,'order',
                    f"先完整办完「{ops[first]['text']}」，再尝试「{ops[last]['text']}」。",
                    sequence=[first,last],opposite=f'{k}:order:{last}:{first}')
    seen=m.get('seen',{})
    require(isinstance(seen,dict) and set(seen)<=probes.keys() and all(map(label,seen.values())),'已检查事项需要有效编号及解释')
    return dict(source_hash=digest(m),status='hypotheses',probes=probes,seen=seen,
        unchecked=[k for k in probes if k not in seen],frozen=False,adopted=False)
def scene(r):
    if r['status']=='unknown':return '推演没有完成，不能据此判定没有遗漏。\n'
    rows=['# 未核对的关系','','仅供内部筛选。先找能走到的例子，再比较同一件事的相反结果。以下不代表用户要求。','']
    for code in r['unchecked']:
        x=r['probes'][code]
        rows.append(f"- {code}　依据「{x['anchor']}」　{x['scene']}")
    if not r['unchecked']:rows.append('列举项都已有备注。备注是否有效和输入关系是否齐全仍须核对。')
    return '\n'.join(rows)+'\n'
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--work',type=int,default=35000)
    opt=ap.parse_args()
    try:
        m=read(opt.input)
        try:r=probe(m,Budget(opt.work))
        except Limit:r=dict(status='unknown',source_hash=digest(m),adopted=False,frozen=False)
        r['seal']=digest(r)
        opt.out.mkdir(exist_ok=False,parents=True)
        (opt.out/'probes.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (opt.out/'scan.md').write_text(scene(r),encoding='utf8')
        print(r['status'],len(r.get('unchecked',[])))
        sys.exit(3 if r['status']=='unknown' else 0)
    except (TypeError,OSError,ValueError,AttributeError,KeyError) as e:
        print('需要修订',e,file=sys.stderr)
        sys.exit(2)
