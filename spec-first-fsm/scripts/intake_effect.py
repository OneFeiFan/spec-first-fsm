"""Separate a proposed intake boundary from other causes of a scheduling warning.

All rows are hypothetical. Never change a record or claim an unmentioned
lifecycle stage exists. One indivisible item, half-open integer intervals,
a single Boolean warning. No travel, setup, priorities or replacements.
"""
import argparse
from bisect import bisect_left,bisect_right
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from contrast import read,sha
from premises import Budget,Limit
from reply_review import HOLD,tentative_quote
from review_scope import check
from spec_only import digest,keys,label,require


def _check_rows(rows,b):
    require(isinstance(rows,list) and 1<=len(rows)<=4096,'一次给出 1 到 4096 条假设安排')
    seen=set()
    names=set()
    for row in rows:
        b.check()
        keys(row,'id name start end stage','cost')
        i,name=row['id'],row['name']
        require(label(i) and i not in seen and label(name) and name.isprintable() and name not in names,
                '每项需要不同的编号与名称')
        seen.add(i)
        names.add(name)
        start,end=row['start'],row['end']
        require(type(start) is type(end) is int and -10**12<=start<end<=10**12,'时段需要严格递增的整数端点')
        require(row['stage'] in ('pending','confirmed'),'区分暂排与已敲定的安排')
        if 'cost' in row:
            require(row['stage']=='confirmed' and type(row['cost']) is int and 0<row['cost']<=10**9,
                    '只给允许在假设中不出现的已定安排标注正整数代价')


def first_pair(rows):
    ordered=sorted(rows,key=lambda x:(x['start'],x['end'],x['id']))
    for left,right in zip(ordered,ordered[1:]):
        if left['end']>right['start']:
            return [left['id'],right['id']]
    return None


def _touches(firm,pending):
    # Among proposed rows starting strictly before this one ends, find
    # the furthest finish. End-to-start contact does not constitute overlap.
    starts=[]
    latest=[]
    for item in sorted(pending,key=lambda x:x['start']):
        starts.append(item['start'])
        latest.append(max(item['end'],latest[-1]) if latest else item['end'])
    for row in firm:
        pos=bisect_left(starts,row['end'])
        yield pos>0 and latest[pos-1]>row['start']


def distinguish(rows,b):
    """Minimize omissions by (cost, count); None is conclusive only in this family."""
    _check_rows(rows,b)
    firm=sorted((r for r in rows if r['stage']=='confirmed'),key=lambda x:(x['end'],x['start'],x['id']))
    pending=[r for r in rows if r['stage']=='pending']
    if not pending:return None
    ends=[r['end'] for r in firm]
    compulsory=sum('cost' not in r for r in firm)
    # Key = would the proposed rows cause a collision? Values maximize,
    # lexicographically, protected count, saved cost and kept row count.
    initial=bool(first_pair(pending))
    score=[{initial:(0,0,0)}]
    back=[{}]
    for i,(row,touch) in enumerate(zip(firm,_touches(firm,pending))):
        b.check(3+2*len(rows).bit_length())
        out=score[-1].copy()
        links={k:(i,k,False) for k in out}
        p=bisect_right(ends,row['start'],0,i)
        for old,(hard,cost,n) in score[p].items():
            flag=old or touch
            v=hard+int('cost' not in row),cost+row.get('cost',0),n+1
            if flag not in out or v>out[flag]:
                out[flag]=v
                links[flag]=(p,old,True)
        score.append(out)
        back.append(links)
    b.check(len(rows))
    best=score[-1].get(True)
    if best is None or best[0]!=compulsory:return None
    chosen=set()
    pos=len(firm)
    flag=True
    while pos:
        prev,flag,keep=back[pos][flag]
        if keep:chosen.add(firm[pos-1]['id'])
        pos=prev
    absent=[row for row in firm if row['id'] not in chosen]
    stay=[row for row in firm if row['id'] in chosen]
    pair=first_pair(stay+pending)
    require(all('cost' in r for r in absent) and not first_pair(stay) and pair
            and len(chosen)==best[2] and sum(r.get('cost',0) for r in stay)==best[1],
            '不能还原同一现场的两种结果')
    return dict(cost=sum(r['cost'] for r in absent),absent=sorted(r['id'] for r in absent),
                pair=pair,with_pending=True,only_confirmed=False)


# Require two independent anchors. An input verb by itself does not identify
# a collision rule. No candidate label relies on a domain name or answer key.
_IN=re.compile(r'记进去|记上去|记下来|记在|记下|登记|录入|填进|填入|报上来|排进|排入|排上|排好|排期|安排|导入|加进')
_OUT=re.compile(r'撞(期|场|车|时间|档)|时间冲突|档期冲突|冲突|重叠|重了|赶不上|来不及|排不开|排重|同时占用')
_SLOT=re.compile(r'时段|时间|场次|档期|排期|排班|排练|排课|排表|上课|排演|订场|预订|租用|借用|下一场|撞期|撞场|同时占用')
_BOUNDARY=re.compile(r'暂|敲定|确定|待定|预排|草稿|预留|正式|确认|批准|通过后|审核|才能|仅|只有|直接|一律|所有|全部|'
                     r'不算|不计|不看|不要|别再|不再|不用|不能|不必|不得|无需|已经|先不|从不|排除|忽略|'
                     r'不提醒|不提示|不报警|不通知|不报|别提醒|禁止|生效|就算|一登记|立即|马上|也算|都算|先算|'
                     r'只看|只报|只提|只要|还没|未定|不允许|不接受|无论|一旦|再说|作废|撤[销回]|取消|'
                     r'从来|假如|如果|除非|请问|会不会|是否|能否|听说|据说|提议|建议|一直|[？“”「」"?]|'+HOLD)


def restricted(text):
    return bool(_BOUNDARY.search(text) or tentative_quote(text,text))


def detect(clauses):
    """Single-sentence clue only. Preserve both offsets. Defer semantic screening."""
    result=[]
    for key,c in clauses.items():
        text=c['quote']
        start=_IN.search(text)
        end=_OUT.search(text)
        if not (start and end and _SLOT.search(text)):continue
        def anchor(m):
            return dict(quote=m.group(),start=c['start']+m.start(),end=c['start']+m.end())
        review=bool(len(clauses)>1 or c.get('trailing_check') or restricted(text) or end.start()<start.end())
        result.append(dict(clause=key,entry=anchor(start),warning=anchor(end),needs_review=review))
    return result


def example():
    return [dict(id='a',name='甲',start=2,end=4,stage='confirmed'),
            dict(id='b',name='乙',start=3,end=5,stage='pending')]


def suggest(source,clauses,b):
    signals=detect(clauses)
    out=dict(input=digest(dict(source=source)),signals=signals,assumed=True,adopted=False,frozen=False)
    if not signals:return dict(out,status='unmatched')
    if len(signals)!=1 or signals[0]['needs_review']:return dict(out,status='review')
    rows=example()
    try:
        return dict(out,status='hypothesis',rows=rows,witness=distinguish(rows,b))
    except Limit as error:
        return dict(out,status='unknown',reason=str(error))


def analyze(m,b,review=None):
    keys(m,'source entry warning item rows','record')
    require(label(m['item']) and m['item'].isprintable(),'需要同一件不可共用物品的名称')
    gate=check(m,review,[m['entry'],m['warning']])
    require(m['entry']!=m['warning'],'请分别引用登记和后续判断')
    out=dict(input=digest(m),gate=gate,assumed=True,adopted=False,frozen=False)
    if not gate['probe']:return dict(out,status='withheld')
    if review is None and restricted(m['source']):return dict(out,status='review')
    if review is not None and any(gate['pending'].values()):return dict(out,status='review')
    rows=m['rows']
    witness=distinguish(rows,b)
    full=dict(with_pending=first_pair(rows),only_confirmed=first_pair([r for r in rows if r['stage']=='confirmed']))
    return dict(out,status='hypothesis' if witness else 'no_difference',full=full,witness=witness)


def page(m,r):
    state=r['status']
    if state=='unknown':return '暂未算完。保留未决。'+r['reason']+'\n'
    if state=='withheld':return r['gate']['reason']+'\n'
    if state=='unmatched':return '没有找到可直接试算的两处引文。请回到原句核对。\n'
    if state=='review':
        return ('原话可能已经限定了哪些安排参与判断，或另有上下文。'
                '先对照登记、时段与提醒的原句，不生成新问题。\n')
    out=['# 已经登记的安排，从什么时候算进去','']
    if 'signals' in r:
        s=r['signals'][0]
        out.extend(['原话提到“'+s['entry']['quote']+'”和“'+s['warning']['quote']+'”。',
                    '先核对一个假设。安排能先登记，稍后才敲定。若必须敲定才能登记，就没有这道选择。',''])
    out+=['假设同一资源不能同时给两边用。只看有没有撞期，前一项结束时可以直接接下一项。','']
    if state=='no_difference':
        return '\n'.join(out+['按这份排期和允许变化的范围，两种做法总给出相同的整体提醒。',
                              '单条明细或别的排期仍可能不同，保留原问题。',''])
    rows=r['rows'] if 'rows' in r else m['rows']
    item=m.get('item','')
    by_id={row['id']:row for row in rows}
    w=r['witness']
    if w['absent']:
        gone=w['absent']
        names='、'.join(by_id[k]['name'] for k in gone[:4])
        if len(gone)>4:names+='等 '+str(len(gone))+' 项'
        out+=['原表两种办法都会提醒。另设一个例子，假如没有'+names+'，其他记录都一样。'
              '原排期保持不动。','']
    def description(k):
        row=by_id[k]
        when='已敲定' if row['stage']=='confirmed' else '已登记但尚未敲定'
        return f"{row['name']}用 {row['start']} 到 {row['end']} 这段时间，{when}"
    a,c=w['pair']
    setting='假如两边都要用'+item+'。' if item else '假如甲、乙需要同一件物品。'
    out+=[setting+description(a)+'。'+description(c)+'。','',
          '**现在就提醒可能撞期，还是只看已敲定的安排，先不提醒？**','',
          '可另作安排或暂缓。两种做法都只供推演，不会改变预订或自动拒绝登记。','',
          '先核对能否暂排、是否真有排他性、时间单位和提醒范围。这里只看时段重叠，不含换装、路程和替代物。','']
    if 'gate' in r:out.extend(r['gate']['warnings'])
    return '\n'.join(out)+'\n'


def stamped(result,b,review=None):
    r=dict(result,stats=b.stats(),format='intake-effect-1',
           modules={k:sha(HERE/(k+'.py')) for k in
                    'intake_effect premises reply_binding reply_review review_scope spec_only contrast'.split()})
    if review is not None:r['review_hash']=digest(review)
    r['seal']=digest(r)
    return r


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('model',type=Path)
    p.add_argument('--review',type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--work',type=int,default=180000)
    p.add_argument('--ms',type=int,default=6000)
    args=p.parse_args()
    try:
        require(args.work>0 and args.ms>0,'请给出正数预算')
        m=read(args.model)
        review=read(args.review) if args.review else None
        require(not args.review or isinstance(review,dict),'原话记录不能为空')
        b=Budget(args.work,args.ms)
        try:
            result=analyze(m,b,review)
        except Limit as error:
            result=dict(status='unknown',reason=str(error),assumed=True,input=digest(m),adopted=False,frozen=False)
        r=stamped(result,b,review)
        text=page(m,r)
        args.out.mkdir(exist_ok=False,parents=True)
        for key,value in [('input',m),('review',review),('intake',r)]:
            if value is not None:
                (args.out/(key+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n','utf8')
        (args.out/'scene.md').write_text(text,'utf8')
        print(r['status'])
        return 3 if r['status']=='unknown' else 0
    except (OSError,KeyError,ValueError,TypeError,AttributeError,IndexError,RecursionError) as e:
        print('材料需复核',e,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
