"""Read a plain Chinese note. Show assumptions and excluded situations before asking about permissions."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from contrast import sha
from permission_text import parse
from permission_table import Product
from premises import Budget, Limit
from spec_only import digest, require


def _cycles(space):
    edges = {name:set() for name in space.ops}
    for r in space.rules:
        for t in r['terms']:
            if t['kind']=='may':
                src,dst = t['name'],r['action']
                if r['direction']=='necessary':
                    src,dst = dst,src
                edges[src].add(dst)
    for x in space.ops:
        for y in space.ops:
            if x in edges[y]:
                edges[y].update(edges[x])
    return sorted({tuple(sorted(y for y in edges[x] if x in edges[y])) for x in edges if x in edges[x]})


def infer(text,b,*,support=False):
    rules,manual = parse(text,b)
    report = dict(source=digest(text), rules=rules, manual=manual, approved=False, adopted=False,frozen=False,
                  assumption='单一现场，动作的许可条件按字面理解。事实穷举不代表实际可能发生。')
    if not rules:
        return dict(report,status='manual')
    p = Product(rules,b)
    detail = p.probes()
    cycles = [list(cs) for cs in _cycles(p)]
    hidden = p.forbidden()
    require(bool(hidden)==bool(detail['excluded']),'被排除的事实未能解释')
    unreachable = [k for k,x in p.causes.items() if not x & p.feasible]
    forced = {k:bool(x&p.feasible) for k,x in p.actions.items()
              if p.feasible and (not x&p.feasible or not p.feasible&~x)}
    conditional = 'contradiction' if not detail['possible'] else 'excluded' if hidden else (
        'ambiguous' if detail['questions'] else 'same_here')
    if support:
        if manual or hidden or not detail['possible']:
            report['support']=dict(status='withheld',reason='有未解析原话或被排除的原始情境，先核实这些前提。')
        else:
            from permission_support import analyze
            try:
                report['support']=analyze(p)
            except (Limit,RecursionError):
                report['support']=dict(status='unknown',reason='整体计数超过预算，逐句结果仍保留。')
    return dict(report,**detail,status='partial' if manual else conditional,
                reading=conditional,facts=p.facts,actions=p.ops, cycles=cycles,
                excluded_minimal=hidden,never_triggered=unreachable,constant=forced)


def state(facts):
    def word(name,yes):
        if yes:
            return name
        if len(name)>1 and name.startswith(('是','有')):
            return ('不' if name.startswith('是') else '没')+name
        return '不满足「'+name+'」'
    return '，'.join(word(n,v) for n,v in facts.items()) or '只看这组规定'


def recommendation(r):
    return r.get('support',{}).get('probe') or r['questions'][0]


def one(r):
    """One internal draft, never authorization or a conclusion on an ignored clause."""
    if r['status']=='excluded':
        conflict = r['excluded_minimal'][0]
        return state(conflict['when'])+'。实际办理时，可能出现这种情况吗？'
    if r['status']!='ambiguous':
        return None
    probe = recommendation(r)
    return state(probe['when'])+'。这种情况下，允许'+probe['action']+'吗？'


def page(r):
    if r['status']=='unknown':
        return '尚未算完。'+r['reason']+'。请缩小到同一件事，再核对其他原句。\n'
    body = ['# 先核对这几句话的意思','',r['assumption'],'']
    if r['manual']:
        body += ['## 这些原句先由人核对','']
        for row in r['manual']:
            body.append(f"- {row['id']}　{row['quote']}　{row['reason']}")
        body += ['', '其余分析只涉及识别出的语句。这些内容没有合在一起算，先不生成新问题。','']
    if not r['rules']:
        return '\n'.join(body)+'\n'
    body += ['## 暂时这样理解','']
    for row in r['rules']:
        cond = ('或' if row['join']=='any' else '且').join('「'+t['text']+'」' for t in row['terms'])
        action = '「'+row['action']+'」'
        if row['direction']=='necessary':
            words = '允许'+action+'就必须满足'+cond+'，满足后是否足够还要另查'
        else:
            words = '满足'+cond+'就'+('允许' if row['allow'] else '不允许')+action
        body.append(f"- {row['id']}　{row['quote']}　暂定的读法是{words}。")
    body += ['',f"事实组合共有 {r['product']} 种，{r['possible']} 种至少有一套符合的许可决定，"
                f"{r['excluded']} 种不管怎样决定都会撞上至少一条规定。"]
    if r['status']=='contradiction':
        body.append('在这种读法下没有一套一致的决定。请先复核语义和条件。')
    if r['excluded_minimal']:
        body += ['', '## 不要把这些情况直接删掉','']
        for item in r['excluded_minimal']:
            body.append('- '+state(item['when'])+'。不能一起满足的原句有 '+'、'.join(item['rules'])+'。')
        body += ['', '先核实实际能不能出现。若能，就需要澄清或修订，不能把不相容当成业务上不存在。']
    if r['cycles']:
        body+=['','有关联许可形成了环。仅提示检查，不能判断真实流程能否启动。']
        body.extend('- '+'、'.join(row) for row in r['cycles'])
    if r['never_triggered']:
        body.append('以下规则在相容分配中从来触发不了。'+'、'.join(r['never_triggered']))
    for action,allowed in r['constant'].items():
        body.append('按全部相容情形，「'+action+'」'+('始终允许' if allowed else '始终不允许')+'。要核实是否本来就这样要求。')
    if 'support' in r:
        from permission_support import lines
        body+=lines(r['support'])
    first = one(r)
    if first:
        body += ['', '## 先确认这一点','',first]
        if r['status']=='ambiguous':
            related = recommendation(r)['coupled']
            body.append('给出相反答案的两套许可也会改变「'+'、'.join(related)+'」。' if related
                        else '可以只改变这一项，其余许可保持不变。')
    elif r['status']=='same_here':
        body.append('这些条件下，已识别的许可判断不再有分歧。仍需另查真实业务边界。')
    body+=['','先逐句核实主体、时间、否定范围和使用的词。这里没有建模动作执行顺序，也没有采纳规定。']
    return '\n'.join(body)+'\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    a = ap.add_mutually_exclusive_group(required=True)
    a.add_argument('--text',help='单一主体的中文许可规定')
    a.add_argument('--file',type=Path)
    ap.add_argument('--support',action='store_true',help='统计整套规定的可能取法和必要的事实区别')
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--work',type=int,default=250000)
    ap.add_argument('--ms',type=int,default=6000)
    args = ap.parse_args()
    try:
        require(0<args.ms<=600000 and args.work>0,'时限 1 至 600000 毫秒，工作量须为正')
        if args.file:
            require(args.file.stat().st_size<=65536,'输入上限为 64 KiB')
            raw = args.file.read_bytes()
        else:
            raw = args.text.encode('utf8')
        source = raw.decode('utf-8-sig')
        b = Budget(args.work,args.ms)
        try:
            r = infer(source,b,support=args.support)
        except (Limit,RecursionError) as ex:
            r = dict(status='unknown',reason=str(ex),source=digest(source),adopted=False,frozen=False)
        r.update(format='permission-text-1',stats=b.stats(),modules={k:sha(HERE/(k+'.py')) for k in
                 'permissions permission_text permission_table reply_review premises spec_only contrast'.split()})
        if args.support:
            r['modules']['permission_support']=sha(HERE/'permission_support.py')
        r['seal']=digest(r)
        human=page(r)
        args.out.mkdir(exist_ok=False,parents=True)
        (args.out/'source.txt').write_bytes(raw)
        (args.out/'permission.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (args.out/'scene.md').write_text(human,encoding='utf8')
        print(r['status'],len(r.get('rules',[])),len(r.get('manual',[])))
        if r['status']=='unknown' or r.get('support',{}).get('status')=='unknown':
            return 3
        return int(r['status'] in ('manual','partial','contradiction','excluded'))
    except (ValueError,TypeError,KeyError,OSError,IndexError,AttributeError) as ex:
        print('需要核对',ex,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
