"""Read the archived teaching examples. No solver calls or model execution."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from research_scores import read,require

ROOT=Path(__file__).resolve().parents[1]
DOCS=ROOT/'docs/research'
ASSETS=ROOT/'spec-first-fsm/assets'
INPUTS={
    'reading':'induction/reading','choir':'induction/choir','rights':'induction/choir-rights',
    'stamp':'induction/stamp','visit':'induction/visit-answer','exhibit':'obstacles/exhibit',
    'delivery':'assurances/deliver','room':'ordinary/room',
}


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def sealed(record,k):
    require(record['seal']==digest({key:v for key,v in record.items() if key!='seal'}),k+' 存档摘要不符')
    require(not record.get('adopted') and not record.get('frozen'),k+' 出现了采纳或冻结')


def check_path(data,key):
    previous=None
    history=[]
    reference=digest(data[key])
    for i in range(3):
        r=data[f'{key}-{i}']
        h=r['history']
        require(r['report']==reference and r['parent']==previous and len(h)==i,key+' 轮次来源不符')
        if i:
            require(h[:-1]==history and h[-1]['previous']==previous and h[-1]['origin']=='exercise',
                    key+' 不是接续同一份教学记录')
        require(r['status']==('same' if i==2 else 'ask'),key+' 状态不符')
        history,previous=h,r['seal']


def check_demo(report):
    """Independently interpret the embedded decision tree against its truth tables."""
    html=(DOCS/'demo.html').read_text('utf8')
    tags=re.findall(r'<script type="application/json" id="tree">(.*?)</script>',html,re.S)
    require(len(tags)==1,'演练数据块缺失或重复')
    tree=json.loads(tags[0])
    sealed(tree,'演练页')
    require(digest(tree['source'])==report['source'] and tree['facts']==report['facts'] and
            tree['rows']==report['support']['rows']==[1,3,3,3,3,3,3,2],'演练的输入与原句计算结果不同')
    results={}
    for action in ('exact','rules'):
        branches=tree[action]
        visited=set()
        costs=Counter()
        def visit(k,policies):
            visited.add(k)
            node=branches[k]
            yes=no=255
            for p in policies:
                yes&=p
                no&=255^p
            require(policies and node[:3]==[len(policies),yes,no],action+' '+k+' 结论与剩余规定不符')
            if len(policies)==1:
                require(len(node)==3,'演练终点仍然在提问')
                costs[len(k)]+=1
                return
            require(len(node)==5 and len(k)<8,'非终点缺题目或超出本例范围')
            rows,result=node[3:]
            require(0<rows<=255 and result in (0,1),'演练问题超出范围')
            selected={p for p in policies if (p&rows)==(rows if result else 0)}
            visit(k+'1',selected)
            visit(k+'2',policies-selected)
        visit('',set(range(128,256,2)))
        require(visited==branches.keys(),'演练有孤立分支')
        results[action]=dict(sorted(costs.items()))
    return results


def inspect():
    data={p.stem:read(p) for p in (DOCS/'examples').glob('*.json')}
    expected=set(INPUTS)|{'loss','repairs','card','copies'}|{f'{k}-{i}' for k in ['copies','card'] for i in range(3)}
    require(set(data)==expected,'样例文件清单不符')
    for k,r in data.items():
        sealed(r,k)
    for k,p in INPUTS.items():
        require(data[k]['input']==digest(read(ASSETS/(p+'.json'))),k+' 输入版本不符')
    require(data['copies']['input']==digest(read(DOCS/'inputs/copies-before.json')),'纸名单原始输入不符')
    for k,p in [('model','archive-loss'),('expect','archive.claims')]:
        require(data['loss'][k]==digest(read(ASSETS/'places'/(p+'.json'))),'转运资料不符')
    for k,p in [('model','show'),('catalog','cost')]:
        require(data['repairs'][k]==read(ASSETS/'corrections'/(p+'.json')),'可调整的提议或代价不符')
    for k in ('copies','card'):
        check_path(data,k)
    demo=check_demo(data['card'])
    print(len(data),'份存档与教学输入相符。以下只读原记录，不重做推演。')
    print('读书会行为数',len(data['reading']['worlds']),'排练室行为数',len(data['choir']['worlds']))
    print('乐团规则',len(data['rights']['hypotheses']),'→',len(data['rights']['candidates']))
    print('盖章最小记忆状态',data['stamp']['minimum'],'种，可区别行为',data['stamp']['behavior_count'],'种')
    print('接件后有路',data['exhibit']['live'],'外部仍可取回时保留出路',data['exhibit']['protected'])
    print('交付条件组',len(data['delivery']['solutions']),'直播修正组',len(data['repairs']['repairs']))
    print('档案转运',data['loss']['status'],'核对状态',data['loss']['reachability']['states'])
    print('修琴阶段',len(data['visit']['stages']),'生效办法',data['visit']['policy_count'])
    print('活动室例子省略',data['room']['witness']['absent'],'代价',data['room']['witness']['cost'])
    print('名单查档花费',*[data[f'copies-{i}']['spent'] for i in range(3)])
    print('这段名单演练沿用 inputs/copies-before.json，后来的教学原文已补写纸名单完整性。')
    print('年卡剩余规定',*[data[f'card-{i}']['plan']['remaining'] for i in range(3)])
    print('演练每种问数对应的规定数',demo)
    for p in ('transfer.evidence','transfer-gap.evidence','transfer.progress','finish.progress'):
        r=read(ASSETS/'pdr'/(p+'.json'))
        model=ASSETS/'pdr'/(p.split('.')[0]+'.json')
        require(sha256(model.read_bytes()).hexdigest()==r['model_sha256'],p+' 对应的模型文件已变动')
        print(p,r['status'],r['stats']['elapsed_ms'],'ms',r['verification'])


if __name__=='__main__':
    try:
        inspect()
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError) as e:
        sys.exit(str(e))
