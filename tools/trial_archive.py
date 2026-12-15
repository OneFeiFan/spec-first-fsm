"""Inspect the four archived comparisons. Never run a trial, a model or a solver."""
from pathlib import Path
import argparse
import json
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from research_scores import fingerprint,read,require,summarize

RECORD=HERE.parent/'docs/research/trials.json'
JUDGES=('primary','control')
SIGNALS=('n','false','extra','commit','reask','withdraw','multiple','chars')


def checked_hash(p):
    actual=fingerprint(p)
    require(actual==p.with_suffix('.sha256').read_text(encoding='utf8').strip(),'摘要不符 '+p.name)
    return actual


def collect(root):
    """Export numbers, public Git object IDs and file digests only, never wording."""
    data=dict(format='exploration-comparisons-1',batches={})
    for number,phase in enumerate('ABCD'):
        seals=read(root/('topic-seals.json' if number<2 else f'topic-seals-{phase}.json'))
        topics={k:seals[f'{phase}-{k}.json'] for k in ('first','later','gold')}
        p=root/'marked'/phase
        versions={}
        ids={}
        for j,(side,name) in enumerate([('base','original'),('candidate','research'+phase)],1):
            run=f'R{2*number+j}'
            ids[run]=side
            f=read(root/'frozen'/(name+'.json'))
            versions[side]=dict(commit=f['commit'],tree=f['tree'],files=len(f['files']),
                                answers={k:checked_hash(root/'attempts'/run/(k+'.json'))
                                         for k in ('first','later')})
        batch=data['batches'][phase]=dict(topics=topics,versions=versions)
        for judge in JUDGES:
            report=read(p/(judge+'.report.json'))
            expected=dict(scores=checked_hash(p/judge/'scores.json'),papers=fingerprint(p/judge/'papers.json'),
                          mapping=fingerprint(p/(judge+'.key.json')))
            require(report['hashes']==expected,'评分材料摘要不符')
            cases={ids[k]:v for k,v in report['cases'].items()}
            # Recheck arithmetic only. Do not store private texts or original answers.
            for run,value in report['cases'].items():
                require(summarize(value)==report['summary'][run],'合计与留存数值不同')
            batch[judge]=dict(hashes=expected,cases=cases)
    return data


def hex_id(key,size):
    require(isinstance(key,str) and bool(re.fullmatch('[0-9a-f]{'+str(size)+'}',key)),'摘要或版本编号格式有误')


def verify(data):
    require(data['format']=='exploration-comparisons-1' and set(data['batches'])==set('ABCD'),'批次不完整')
    baselines=set()
    targets=set()
    output=[]
    for phase,batch in sorted(data['batches'].items()):
        observed={}
        totals={}
        require(set(batch['versions'])=={'base','candidate'},'对照双方不完整')
        require(set(batch['topics'])=={'first','later','gold'},'题目摘要不完整')
        for h in batch['topics'].values():
            hex_id(h,64)
        for side,version in batch['versions'].items():
            for k in ('commit','tree'):
                hex_id(version[k],40)
            for k in ('first','later'):
                hex_id(version['answers'][k],64)
            (baselines if side=='base' else targets).add(version['tree'])
        for judge in JUDGES:
            for k in ('papers','mapping','scores'):
                hex_id(batch[judge]['hashes'][k],64)
            for side in ('base','candidate'):
                group=batch[judge]['cases'][side]
                require(set(group)=={phase+str(n) for n in range(1,6)},'缺少个案')
                for case,item in group.items():
                    key=item['key']
                    require(type(key) is int and 1<=key<=3 and observed.setdefault(case,key)==key,
                            '关键项编号不一致')
                    for turn,cap,n_marks in [('first',6,3),('later',3,1)]:
                        row=item[turn]
                        require(set(row)=={*SIGNALS,'marks'} and type(row['multiple']) is bool and
                                all(type(row[k]) is int and row[k]>=0 for k in SIGNALS if k!='multiple'),
                                '观察指标有误')
                        require(row['false']+row['extra']<=row['n']<=cap,'题量超过约定')
                        sizes=row['n'],row['chars']
                        require(observed.setdefault((case,side,turn),sizes)==sizes,'同一答卷长度不同')
                        require(len(row['marks'])==n_marks,'得分项数不符')
                        for triple in row['marks']:
                            require(len(triple)==3 and triple==sorted(triple) and all(
                                type(v) in (int,float) and v in (0,.5,1) for v in triple),'逐项得分不符')
                totals[judge,side]=summarize(group)
        for side in ('base','candidate'):
            s=totals['primary',side]
            c=totals['control',side]
            a,z=s['first'],s['later']
            output.append((phase,side,a['score'],z['score'],a['key_full'],a['median_chars'],z['median_chars'],
                           s['meets'],c['first']['score'],c['later']['score'],c['meets']))
    require(len(baselines)==1 and len(targets)==4 and not baselines & targets,'基线或四版快照不符')
    return output


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--collect',type=Path,help='仅维护者使用，指向已有的本地数值报告')
    ap.add_argument('--file',type=Path,default=RECORD)
    args=ap.parse_args()
    data=collect(args.collect) if args.collect else read(args.file)
    rows=verify(data)
    if args.collect:
        with args.file.open('x',encoding='utf8',newline='\n') as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
            f.write('\n')
    print('批次 版本 主评首轮 补充 高损失首问/前二/全 首问字数 补问字数 通过 复评首轮 补充 通过')
    for row in rows:
        print(*row)


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        sys.exit(str(error))
