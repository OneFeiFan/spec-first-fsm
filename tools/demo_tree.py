"""Build the two teaching paths for the offline eight-row walkthrough. No real data."""
from pathlib import Path
import sys
import json
import argparse

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
from permissions import infer
from premises import Budget
from permission_families import permitted,size
from interview import answer_card,continue_with,start
from spec_only import require,digest


SOURCE='只要有年卡并且有预约并且有陪同就能体验。如果没有年卡并且没有预约并且没有陪同就不能体验。'


def export():
    m={'source':SOURCE}
    r=dict(infer(SOURCE,Budget(),support=True),format='permission-text-1')
    require(r['facts']==['有年卡','有陪同','有预约'] and r['actions']==['体验'],
            '教学例子的条件发生了变化，请复核说明与界面')
    data=dict(source=SOURCE,facts=r['facts'],rows=r['support']['rows'])
    for mode in ('rules','exact'):
        dest=data[mode]={}
        d=start(m,r,Budget(),mode=mode)
        def branch(path,session):
            # Compact records: [number of policies, forced-yes mask,
            # forced-no mask, question domain mask, proposed value].
            left=session['left']
            boxes=left if mode=='rules' else [left]
            possible=permitted(boxes)
            counts=[sum(1<<i for i,v in enumerate(possible) if v==bit) for bit in (2,1)]
            status=session['status']
            entry=dest[path]=[size(boxes),*counts]
            if status=='same':
                require(entry[0]==1 and counts[0]|counts[1]==255,'终点仍有未决项')
                return
            require(status=='ask','演练不能使用未决或需复核的分支')
            if mode=='rules':
                q=session['plan']['constraint']
                rows=q['rows']
                allow=int(q['allow'])
            else:
                rows=[session['shown']['prompt']['row']]
                allow=1
            entry.extend((sum(1<<i for i in rows),allow))
            for choice,reply in [('1','yes'),('2','no')]:
                answer=dict(answer_card(session),quote=choice,meaning=reply,
                            origin='exercise',why='仅生成供离线教学的对应分支')
                child=continue_with(m,r,session,answer,Budget())
                branch(path+choice,child)
            require(dest[path+'1'][0]+dest[path+'2'][0]==entry[0],'子分支数量不相符')
        branch('',d)
    data['seal']=digest(data)
    return data


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path)
    path=parser.parse_args().out
    result=export()
    with path.open('x',encoding='utf8',newline='\n') as out:
        json.dump(result,out,ensure_ascii=False,separators=(',',':'))
        out.write('\n')
    print(result['seal'],len(result['rules']),len(result['exact']))
