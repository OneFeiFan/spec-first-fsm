"""Find the least missing associations of a merge and possible fields for reconstruction."""
import argparse
import importlib.util
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if __name__ == '__main__' and importlib.util.find_spec('z3') is None:
    py = Path.home() / '.codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe'
    if not py.exists() or py.resolve()==Path(sys.executable).resolve():
        sys.exit('需要安装 z3-solver 的 Python 环境')
    sys.exit(subprocess.call([str(py),'-I','-B','-X','utf8',str(Path(__file__).resolve()),*sys.argv[1:]]))

sys.path.insert(0,str(HERE))
import z3 as z
from contrast import read, sha
from correction_sets import enumerate_corrections
from premises import Budget, Limit
from relation_solver import Context
from review_scope import check
from spec_only import digest, require
from view_space import Space, validate


def _diagnose(space,views):
    """Monotonicity: any superset of a lost projection is also lost."""
    losses, seen, total = [], [], 0
    for k in range(1,len(space.fields)+1):
        for cols in combinations(space.fields,k):
            space.ctx.b.check(1+len(losses))
            total+=1
            if any(set(w['query'])<=set(cols) for w in losses):
                continue
            if any(set(cols)<=set(v) for v in views):
                continue
            witness = space.differing(views,cols)
            if not witness:
                seen.append(list(cols))
                continue
            losses.append(witness)
    origin = space.m.get('origin')
    losses.sort(key=lambda w: (origin not in w['query'],len(w['query']),w['total'],w['query']))
    return dict(lost=losses,checked_preserved=seen,queries=total)


def _restore(space, views):
    """One extension policy only: add the same chosen columns to every projection."""
    names = frozenset(space.fields)
    def oracle(retained):
        add = names-retained
        changed = [sorted(set(v)|add) for v in views]
        w = space.differing(changed,space.fields,smallest=False)
        return (False,w) if w else (True,dict(columns=sorted(add),views=changed))
    data = enumerate_corrections({k:1 for k in sorted(names)},oracle,space.ctx.b)
    return dict(complete=data['complete'],status=data['status'],calls=data['calls'],
                reason=data.get('reason'),choices=[dict(add=x['drop'],size=x['cost'],views=x['witness']['views'],
                loss_if_omitted=x['restore_conflicts']) for x in data['repairs']])


def solve(m,b,*,review=None,restore=True):
    refs = validate(m)
    gate = check(m,review,refs)
    r = dict(input=digest(m),review=gate,restore=restore,status='withheld',adopted=False,frozen=False)
    if not gate['probe']:
        return r
    ctx = Context(b)
    d = Space(m,ctx)
    if not ctx.sat(d.s):
        return dict(r,status='inconsistent',solver=ctx.stats())
    views = [v['columns'] for v in m['views']]
    report = _diagnose(d,views)
    r.update(report,possible_rows=len(d.rows))
    r['status'] = 'loss' if r['lost'] else 'determined_here'
    if restore and r['lost']:
        r['reconstruction'] = _restore(d,views)
    r['solver'] = ctx.stats()
    return r


def page(m,r):
    status = r['status']
    if status=='unknown':
        return '还没算完，不能断定来源能否还原。'+r['reason']+'\n'
    notes = [r['review']['reason'],*r['review']['warnings']]
    if status=='withheld':
        return '\n'.join(notes)+'\n'
    fields = m['fields']
    def title(seq):
        return '、'.join(fields[k]['name'] for k in seq)

    lines = ['# 合并以后，还能查回哪些原始信息', '',
             '这里只在假设的字段、值域和对应关系下比较。原件不作改动，能否另存、写回或公开仍需授权。','']
    if status=='inconsistent':
        lines.append('连一张符合全部前提的表都构造不出来。先核对字段范围、覆盖和依赖。')
    elif status=='determined_here':
        lines.append('在这个范围内，输出相同就能确定各原始行。还未验证真实数据范围和实际还原办法。')
    else:
        w = r['lost'][0]
        lines += ['合并后可见的结果完全相同，但「'+title(w['query'])+'」不同。',
                  '每个缺口各取两张合计行数最少的原表。若涉及来源，优先展示来源问题。']
        for fd in m.get('fds',[]):
            lines.append('这里另假定，原表中「'+title(fd['left'])+'」相同，就有相同的「'+title(fd['right'])+'」。')
        lines.append('')
        cols = sorted(fields)
        for name, rows in zip(['甲','乙'],w['tables']):
            lines += ['### 假设原来是情况'+name, '']
            for row in rows:
                lines.append('- '+'，'.join(fields[k]['name']+'为'+row[k] for k in cols))
            lines.append('')
        lines+=['### 两种情况合并后的共同结果','']
        for v in w['visible']:
            lines.append('- '+title(v['columns'])+'　'+'、'.join('（'+'，'.join(t)+'）' for t in v['rows']))
        lines.append('')
        if m.get('origin') in w['query']:
            lines.append('**合并后还要能分别打开原来的每一份，还是只需保留其中几项对应关系或合并结果？**')
        else:
            lines.append('**合并后还要能查回「'+title(w['query'])+'」原来的对应情况吗？**')
        lines += ['', '以下各组都缺信息。每组去掉任意一列，余下的结果就能够确定。']
        for x in r['lost']:
            lines.append('- '+title(x['query']))
        extra = r.get('reconstruction')
        if extra:
            lines += ['', '### 如果还要恢复所有原始行', '',
                    '假设可以给每项结果增加同一组字段，且保留独立的内部明细。'
                    '每种方案都不能再删字段，不同方案的字段数可以不同。请另行审查权限和必要性。']
            for choice in extra['choices']:
                lines.append('- 增加'+title(choice['add']))
            if not extra['complete']:
                lines.append('还原方案没有算完，不能排除其他做法。')
    return '\n'.join([*lines,'',*notes,''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--review',type=Path)
    ap.add_argument('--no-restore',action='store_true')
    ap.add_argument('--work',type=int,default=500000)
    ap.add_argument('--ms',type=int,default=6000)
    args = ap.parse_args()
    try:
        require(0<args.ms<=600000 and args.work>0,'请给出 1 至 600000 毫秒和正工作量')
        require(args.input.stat().st_size<=2**20,'输入限 1 MiB')
        m = read(args.input)
        review = read(args.review) if args.review else None
        b = Budget(args.work,args.ms)
        try:
            r = solve(m,b,review=review,restore=not args.no_restore)
        except (Limit,RecursionError) as ex:
            r = dict(input=digest(m),status='unknown',reason=str(ex),adopted=False,frozen=False,restore=not args.no_restore)
        if review:
            r['review_hash']=digest(review)
        r.update(format='view-loss-1',stats=b.stats(),z3=z.get_version_string(),
                 modules={k:sha(HERE/(k+'.py')) for k in
                         ('view_loss view_space correction_sets reconcile premises relation_solver '
                          'reply_binding review_scope reply_review spec_only contrast').split()})
        r['seal']=digest(r)
        text=page(m,r)
        args.out.mkdir(exist_ok=False,parents=True)
        for key,value in [('input',None if r['status']=='withheld' else m),('loss',r)]:
            if value is not None:
                (args.out/(key+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (args.out/'scene.md').write_text(text,encoding='utf8')
        print(r['status'],len(r.get('lost',[])))
        if r['status']=='unknown' or not r.get('reconstruction',{}).get('complete',True):
            return 3
        return int(r['status']=='inconsistent')
    except (KeyError,AttributeError,TypeError,ValueError,OSError,IndexError) as ex:
        print('请检查材料',ex,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
