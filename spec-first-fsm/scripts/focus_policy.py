"""Prefer observable user actions among already proved optimal moves, without lengthening the strategy."""
import argparse,sys,shutil,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import read
from spec_only import require,digest
from belief import page

def prioritize(folder,actions):
    spec=read(folder/'study.json')
    result=read(folder/'analysis.json')
    require(result['seal']==digest({k:v for k,v in result.items() if k!='seal'})
            and result['input']==digest(spec) and result['status']=='guaranteed','需要已核对且保证能区分的策略')
    require(actions and set(actions)<=set(spec['actions'])-set(spec.get('evidence',{})),
            '只能聚焦当前已经能执行的动作')
    policy=result['current']['policy']
    graph=result['graph']
    def rank(n):
        if len(graph[n]['labels'])==1:return 0
        v=policy.get(str(n))
        return v['worst'] if v else float('inf')
    moved=[]
    for key,plan in policy.items():
        for op in actions:
            replies=graph[int(key)]['moves'][op]
            if 1+max(rank(n) for n in replies.values())!=plan['worst']:continue
            if op!=plan['action']:
                moved.append(dict(node=key,old=plan['action'],new=op))
                plan.update(action=op,after=replies)
            break
    require(moved,'没有可替换的同长动作，沿用原策略')
    result['focus']=dict(previous=result.pop('seal'),actions=actions,changed=moved)
    result['seal']=digest(result)
    return result,page(spec,result)

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder',type=Path)
    cli.add_argument('--prefer',nargs='+',required=True)
    cli.add_argument('--out',type=Path,required=True)
    a=cli.parse_args()
    try:
        model,md=prioritize(a.folder,a.prefer)
        a.out.mkdir(parents=True,exist_ok=False)
        shutil.copyfile(a.folder/'study.json',a.out/'study.json')
        (a.out/'analysis.json').write_text(json.dumps(model,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        (a.out/'report.md').write_text(md,encoding='utf8')
        print(len(model['focus']['changed']),'equal-cost choices')
    except (KeyError,IndexError,TypeError,ValueError,OSError,AttributeError) as e:
        print('未另生成策略。'+str(e),file=sys.stderr)
        sys.exit(2)
