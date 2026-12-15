"""Compare singleton and general questions over a tiny complete set of hypothetical policies."""
from collections import Counter
from itertools import product
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
from permission_families import select
from premises import Budget
from scoped_rules import load_report
from spec_only import require


def compare(r,*,guard=True):
    rows=r['support']['rows']
    n=r['support']['policies']
    require(n<=128 and len(rows)<=12,'只适用于至多 12 个现场、128 种假设的演练')
    def expand(boxes):
        result=set()
        for box in boxes:
            choices=[[j for j in range(v.bit_length()) if (v>>j)&1] for v in box]
            for assignment in product(*choices):
                require(assignment not in result,'分段重复计数')
                result.add(assignment)
        return result
    singleton=r['support']['depths']
    require(all(v.bit_count()==1<<d for v,d in zip(rows,singleton)),
            '完整逐一比较只用于单行代价无论回答如何都相同的例子')
    # One row at depth d has exactly 2**d outcomes. Every full decision
    # tree of optimal height is therefore full, so each leaf costs d.
    answers={}
    b=Budget(work=250000)
    def visit(boxes,worlds,path):
        require(worlds and worlds==expand(boxes),'分支与直接逐行试算不符')
        if len(worlds)==1:
            policy=next(iter(worlds))
            require(policy not in answers,'重复到达同一套规定')
            answers[policy]=path
            return
        q,pair=select(r,boxes,b,512,room=threshold+1-len(path) if guard else None)
        yes={f for f in worlds if all(bool(f[i] & (1<<q['column']))==q['allow'] for i in q['rows'])}
        for branch,subset,key in zip(pair,(yes,worlds-yes),('1','2')):
            visit(branch,subset,path+key)
    threshold=sum(singleton)
    visit([rows],expand([rows]),'')
    require(len(answers)==n,'遗漏可行政策')
    histogram=Counter(map(len,answers.values()))
    require(not guard or max(histogram)<=threshold+1,'超出预留的逐题上界')
    return dict(input=r['source'],policies=n,exact=threshold,guard=guard,
                rules=dict(sorted(histogram.items())),better=sum(k for d,k in histogram.items() if d<threshold),
                equal=histogram[threshold],worse=sum(k for d,k in histogram.items() if d>threshold),
                total=sum(k*d for d,k in histogram.items()),stats=b.stats())


if __name__=='__main__':
    _,r=load_report(Path(sys.argv[1]))
    result=compare(r,guard='--no-guard' not in sys.argv[2:])
    print(json.dumps(result,ensure_ascii=False,indent=2))
