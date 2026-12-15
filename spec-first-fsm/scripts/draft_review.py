"""Check one fixed situation and one projected consequence. Review wording in all submitted prose."""
from pathlib import Path
import sys,json,re,argparse
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import require,keys,label,digest
from contrast import read
FREQ=re.compile(r'每[个一]?(?:天|日|晚|周|星期|月|季度|季|年|次|回|笔|单)|天天|日日|一天一次|总是|必然|永远|从不|从未|一律|无一例外|百分之百|100%|(?:每天|每[周月年])?[零一二三四五六七八九十百千万\d]+(?:天|周|月|年)一?次')
def strings(x,path=''):
    if isinstance(x,str):yield path,x
    elif isinstance(x,dict):
        for k,v in x.items():yield from strings(v,path+'/'+k)
    elif isinstance(x,list):
        for i,v in enumerate(x):yield from strings(v,path+'/'+str(i))
def scalar(x):return type(x) in (bool,int) or label(x)
def mapping(m):
    require(isinstance(m,dict) and all(label(k) and scalar(v) for k,v in m.items()),'条件和后果须使用明确的标量')
    return m
def assess(data):
    keys(data,'source delivery','pairs')
    require(label(data['source']) and any(label(s) for _,s in strings(data['delivery'])),'应提供当前原话与未删节的拟交付内容')
    prompts=[]
    for path,t in strings(data['delivery']):
        for hit in FREQ.finditer(t):
            if hit.group() not in data['source']:
                prompts.append(dict(path=path,term=hit.group(),context=t[max(0,hit.start()-16):hit.end()+16]))
    checks={}
    pairs=data.get('pairs',[])
    require(isinstance(pairs,list),'pairs 必须为数组')
    for pair in pairs:
        keys(pair,'id common focus options')
        k=pair['id']
        require(label(k) and k not in checks and label(pair['focus']),'缺少唯一编号或要比较的后果')
        given=mapping(pair['common'])
        target=pair['focus']
        require(given and target not in given,'需要固定一个场景，不能提前指定答案')
        options=pair['options']
        require(isinstance(options,list) and len(options)>=2,'至少给出两个解释')
        issues=[]
        projected=[]
        for n,opt in enumerate(options):
            keys(opt,'needs effects')
            needs=mapping(opt['needs'])
            extra=[x for x,y in needs.items() if x not in given or digest(given[x])!=digest(y)]
            if extra:issues.append(dict(option=n,issue='different_situation',fields=extra))
            effects=mapping(opt['effects'])
            if target not in effects:issues.append(dict(option=n,issue='no_direct_result'))
            elif digest(effects[target]) in projected:issues.append(dict(option=n,issue='same_result'))
            else:projected.append(digest(effects[target]))
        checks[k]=dict(issues=issues,distinguishes=not issues)
    return dict(source=digest(data),check_wording=prompts,contrasts=checks,paired=len(pairs),
                review=bool(prompts or any(x['issues'] for x in checks.values())),approved=False,frozen=False)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('draft',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args()
    try:
        report=assess(read(args.draft))
        report['seal']=digest(report)
        with args.out.open('x',encoding='utf8') as fp:json.dump(report,fp,indent=2,ensure_ascii=False)
        print(report['paired'],'pairs',len(report['check_wording']),'wording cues','review' if report['review'] else 'no flags')
        sys.exit(1 if report['review'] else 0)
    except (TypeError,ValueError,OSError,KeyError) as e:
        print('需要修订',e,file=sys.stderr)
        sys.exit(2)
