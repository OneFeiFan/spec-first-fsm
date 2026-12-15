"""Record visible decisions and replies separately from candidates and scripted replays."""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import label,require,keys,digest
from contrast import read
from reply_review import normalize

def measure(data):
    keys(data,'source turns')
    require(label(data['source']) and isinstance(data['turns'],list),'须说明样本及逐轮出处')
    report={}
    ids=set()
    for row in data['turns']:
        keys(row,'id origin prompt decisions reply')
        require(row['origin'] in ('live','historical','replay','preview') and label(row['id']) and
                row['id'] not in ids and label(row['prompt']) and type(row['decisions']) is int and
                row['decisions']>0 and (row['reply'] is None or label(row['reply'])),'轮次、问题或回复无效')
        require(row['origin']!='preview' or row['reply'] is None,'预览不能计入真实回复')
        ids.add(row['id'])
        bucket=report.setdefault(row['origin'],dict(rounds=0,decisions=0,max_decisions=0,answers=0,
                                                       reply_chars=0,waiting=[],same_wording=[],seen={}))
        bucket['rounds']+=1
        bucket['decisions']+=row['decisions']
        bucket['max_decisions']=max(bucket['max_decisions'],row['decisions'])
        if row['reply'] is None:bucket['waiting'].append(row['id'])
        else:
            bucket['answers']+=1
            bucket['reply_chars']+=len(row['reply'])
        key=normalize(row['prompt'])
        if key in bucket['seen']:bucket['same_wording'].append([bucket['seen'][key],row['id']])
        bucket['seen'][key]=row['id']
    for bucket in report.values():del bucket['seen']
    return dict(input=digest(data),by_origin=report,note='来源与每轮决定数需人工核实。相同措辞仅供检查，语义重复需审阅。未记录轮次不能计为零次提问。')
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('out',type=Path)
    args=ap.parse_args()
    try:
        result=measure(read(args.input))
        with args.out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,ensure_ascii=False)
        print(result['by_origin'])
    except (IndexError,AttributeError,OSError,ValueError,TypeError,KeyError) as e:sys.exit(str(e))
