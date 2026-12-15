"""Conditional thought experiment: keep a fixed policy while trying a fresh scenario."""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from belief import read,combine
from spec_only import require,digest,label

def replay(case,why):
    combine(case)
    require(label(why) and 'fresh_case' not in case['actions'],'说明为何可以在同一政策下从头询问另一场景')
    require(not case.get('evidence'),'补证手段不能跨场景借用')
    case["provenance"]=dict(previous=digest(case),assumption=why,base=case.get('provenance'))
    case['scenario']+=' 仅在纸面演练。'+why
    case['actions']['fresh_case']='换一场起点相同、政策不变的假想情境'
    for world in case['worlds'].values():
        for row in world['table'].values():
            row['fresh_case']={'回到相同提问起点':list(world['start'])}
    return case

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('study',type=Path)
    ap.add_argument('--premise',required=True)
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    try:
        demo=replay(read(a.study),a.premise)
        with a.out.open('x',encoding='utf8') as f:json.dump(demo,f,indent=2,ensure_ascii=False)
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as exc:sys.exit('无法演练。'+str(exc))
