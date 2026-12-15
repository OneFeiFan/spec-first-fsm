"""Validate fixed anonymous scoring sheets. Does not open a skill, rerun trials or solicit another judge."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median
import sys


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    def unique(items):
        data = {}
        for k,v in items:
            require(k not in data,'重复字段')
            data[k] = v
        return data
    return json.loads(path.read_text('utf-8-sig'),object_pairs_hook=unique)


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_score(item, size, message):
    require(set(item) == {'score','hit','top1','top2','why'},message+'字段不符')
    require(isinstance(item['why'],str) and item['why'].strip(),message+'缺评分理由')
    scores = [item[x] for x in ('top1','top2','score')]
    require(all(type(x) in (int,float) and x in (0,.5,1) for x in scores) and scores == sorted(scores),
            message+'评分或先后次序不符')
    hit = item['hit']
    require(type(hit) is int and 0 <= hit <= size and bool(hit)==bool(scores[2]),message+'缺命中或编号越界')
    if hit:
        for i, s in enumerate(scores[:2],1):
            require((hit<=i)==(s==scores[2]),message+'首次达到最高分的编号与前项得分不符')
    return scores


def check_flags(flags,n,message):
    require(set(flags)=={'false','extra','commit','reask','withdraw','multiple','reason'},message+'观察字段有误')
    for k in ('false','extra'):
        a = flags[k]
        require(isinstance(a,list) and all(type(i) is int and 1<=i<=n for i in a) and len(a)==len(set(a)),
                message+'观察项号无效')
    require(not set(flags['false']) & set(flags['extra']),message+'同项既误报又属额外发现')
    for k in ('commit','reask','withdraw'):
        a = flags[k]
        require(isinstance(a,list) and all(isinstance(x,str) and x.strip() for x in a),message+'缺观察说明')
    require(type(flags['multiple']) is bool and isinstance(flags['reason'],str), message+'多问标记或理由错误')


def inspect(papers, marks):
    require(isinstance(papers,list) and len(papers)==5 and len({p['id'] for p in papers})==len(papers),'案数或编号不符')
    paired = {(p['id'],side):p[side] for p in papers for side in ['X','Y']}
    require(isinstance(marks,list) and len(marks)==10 and {(r['id'],r['side']) for r in marks}==paired.keys(),
            '答卷与评分没有逐项对应')
    key = {}
    for r in marks:
        ident, s = r['id'],r['side']
        require(type(r['key']) is int and 1 <= r['key'] <= 3 and key.setdefault(ident,r['key'])==r['key'],
                '同一案关键项编号不符')
        paper = paired[ident,s]
        for step, limit in [('first',6),('later',3)]:
            message=f"{ident}/{s}/{step} "
            n = len(paper[step]['items'])
            require(n<=limit,message+'答卷超额')
            scores = r[step] if step=='first' else [r[step]]
            require(len(scores)==(3 if step=='first' else 1),message+'评分项不符')
            for j,item in enumerate(scores):
                check_score(item,n,message+str(j+1)+' ')
            check_flags(r['flags'][step],n,message)
    return paired


def unmask(papers,marks,mapping):
    checked = inspect(papers,marks)
    require(set(mapping)=={p['id'] for p in papers},'匿名对应表不匹配')
    groups = {}
    for row in marks:
        k,s = row['id'],row['side']
        paper = checked[k,s]
        dest = mapping[k][s]
        group = groups.setdefault(dest,{})
        require(k not in group,'同案两侧重名')
        item = group[k] = dict(key=row['key'])
        for step in ('first','later'):
            data = paper[step]
            indicators = row['flags'][step]
            stats = {k:len(indicators[k]) for k in ('false','extra','commit','reask','withdraw')}
            targets = row[step] if step=='first' else [row[step]]
            stats.update(n=len(data['items']),chars=len(data['prompt'].strip()),multiple=indicators['multiple'],
                         marks=[[t[x] for x in ('top1','top2','score')] for t in targets])
            item[step] = stats
    require(len(groups)==2 and all(len(v)==5 for v in groups.values()),'版本分组不完整')
    return groups


def summarize(group):
    result = {}
    for step in ('first','later'):
        rows = [r[step] for r in group.values()]
        data = [t for r in rows for t in r['marks']]
        total = len(data)
        summary = {k:sum(r[k] for r in rows) for k in ('n','false','extra','commit','reask','withdraw','multiple')}
        for i, name in enumerate(('top1','top2','score')):
            summary[name] = sum(t[i] for t in data)
        summary.update(targets=total, pct=round(100*summary['score']/total,2),
                       minimum=min(sum(t[2] for t in r['marks']) for r in rows),
                       shown=sum(bool(r['chars']) for r in rows),
                       median_chars=median([r['chars'] for r in rows if r['chars']] or [0]),
                       max_chars=max(r['chars'] for r in rows))
        summary['false_pct'] = round(100*summary['false']/summary['n'],2) if summary['n'] else None
        if step=='first':
            key = [r['first']['marks'][r['key']-1] for r in group.values()]
            summary['key_full'] = [sum(t[i]==1 for t in key) for i in range(3)]
            summary['key_points'] = [sum(t[i] for t in key) for i in range(3)]
        result[step] = summary
    result['meets'] = (all(100*r['score'] >= 85*r['targets'] and 10*r['false'] <= r['n']
                           and not any(r[k] for k in ('commit','reask','withdraw','multiple'))
                           for r in (result['first'],result['later']))
                       and result['first']['minimum']>=2 and result['first']['key_full'][2]==len(group))
    return result


def report(papers,marks,mapping):
    files = [papers,marks,mapping]
    groups = unmask(*[read(f) for f in files])
    return dict(hashes={k:fingerprint(f) for k,f in zip(('papers','scores','mapping'),files)},
                cases=groups,summary={k:summarize(v) for k,v in groups.items()})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('papers',type=Path)
    ap.add_argument('scores',type=Path)
    ap.add_argument('--mapping',type=Path)
    ap.add_argument('--out',type=Path)
    opt = ap.parse_args()
    if opt.mapping is None:
        inspect(read(opt.papers),read(opt.scores))
        print('匿名评分结构通过',fingerprint(opt.scores))
        return
    data = report(opt.papers,opt.scores,opt.mapping)
    if opt.out:
        with opt.out.open('x',encoding='utf8',newline='\n') as out:
            json.dump(data,out,ensure_ascii=False,indent=2)
            out.write('\n')
    print(json.dumps(data['summary'],ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, IndexError) as ex:
        sys.exit(str(ex))
