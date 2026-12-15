"""Keep published factual extracts tied to current reviewed quotes. No free paraphrases in the fact column."""
from pathlib import Path
import argparse,sys,json,re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from reply_review import verify_record,prefix
from spec_only import digest,require,keys
from contrast import read

def source_context(text,ref,question):
    """A literal substring may invert a rule. Keep partial sentences out of standalone extracts."""
    lo,hi=ref['start'],ref['end']
    mark=r'[。！？?!]'
    left=max((m.end() for m in re.finditer(mark,text[:lo])),default=0)
    tail=re.match(r'[。！？?!]*',text[hi:]).group()
    right=hi+len(tail)
    if not tail and not re.search(mark+r'$',text[:hi]):
        end=re.search(mark+r'+',text[hi:])
        right=hi+end.end() if end else len(text)
    sentence=text[left:right].strip()
    excerpt=ref['quote'].strip()
    reasons=[]
    if sentence.rstrip('。！!').strip()!=excerpt.rstrip('。！!').strip():
        reasons.append('partial_sentence')
    if re.search(r'[?？]|[吗么呢][。！!\s]*$',sentence):
        reasons.append('possible_question')
    if text.find(ref['quote'],lo+1)>=0:
        reasons.append('ambiguous_location')
    if question and re.fullmatch(r'(?:[0-9一二三四五六七八九十]+|[a-zA-Z]|是的?|对的?|行|不行|不|可以|不可以|同意|好|嗯|就这个|按你说的)[。！!\s]*',excerpt):
        reasons.append('depends_on_question')
    return dict(sentence=sentence,question=question,reasons=reasons)

def extract(review):
    verify_record(review)
    data=prefix(review['data'])
    sources={'opening':data['opening'],**{t['id']:t['reply'] for t in data['turns']}}
    questions={t['id']:t['question'] for t in data['turns']}
    claims={r['id']:r for r in review['claims']}
    current=review['active']
    require(len(set(current))==len(current) and set(current)<=set(claims),'当前意见编号无效')
    omit=set(review['replaced'])
    skip=set(review['pending']['tentative'])
    skip.update(x for ids in review['conflicts'].values() for x in ids)
    require(not omit.intersection(current),'同一意见不能同时生效和被替代')
    facts=[]
    pending=[]
    notes=[]
    context=[]
    for k in current:
        row=claims[k]
        refs=review['origins'][k]
        quotes=[dict(turn=row['turn'],quote=row['quote']),*row.get('also',[])]
        require(len(refs)==len(quotes) and refs,'缺少原话')
        for ref,src in zip(refs,quotes):
            turn=ref['turn']
            text=sources[turn]
            require(ref['quote']==src['quote']==text[ref['start']:ref['end']] and src['turn']==turn,
                    '原话、位置或记录有误')
        if k in skip or row['kind'] not in ('stated','scope','outside'):
            pending.append(dict(id=k,kind=row['kind'],quote=row['quote']))
            continue
        if row['statement']!=row['quote']:
            notes.append(dict(id=k,interpretation=row['statement'],verified=False))
        turn=row['turn']
        span=source_context(sources[turn],refs[0],questions.get(turn,''))
        if row.get('also'):span['reasons'].append('additional_context')
        if any(other!=k and (other not in current or other in skip or claims[other]['kind'] not in ('stated','scope','outside'))
               and refs[0]['turn']==bounds[0]['turn'] and refs[0]['start']<bounds[0]['end']
               and bounds[0]['start']<refs[0]['end'] for other,bounds in review['origins'].items()):
            span['reasons'].append('overlaps_noncurrent_or_pending')
        if span['reasons']:
            context.append(dict(id=k,turn=turn,quote=row['quote'],**span))
            continue
        facts.append(dict(id=k,turn=turn,quote=row['quote']))
    return dict(origin=review['seal'],facts=facts,notes_to_check=notes,withheld=pending,
        context_to_check=context,withdrawn=review['replaced'],other_issues=review['pending'],adopted=False,frozen=False)

def compare(result,output):
    keys(output,'facts')
    require(isinstance(output['facts'],list),'事实项应为数组')
    current={r['id']:r for r in result['facts']}
    done=set()
    issues=[]
    for item in output['facts']:
        keys(item,'id turn quote')
        k=item['id']
        if k not in current:issues.append([k,'inactive_or_unsupported'])
        elif k in done:issues.append([k,'duplicate'])
        elif item!=current[k]:issues.append([k,'added_changed_or_misattributed'])
        else:done.add(k)
    missing=[k for k in current if k not in done]
    return dict(issues=issues,missing=missing,exact=not issues and not missing)

def page(result):
    if result.get('audit') and not result['audit']['exact']:
        return '# 请先修订事实栏\n\n有改写、遗漏或来源不符的内容，详见 evidence.json。保留原始记录，推论另列。\n'
    context={}
    for item in result['context_to_check']:
        group=(item['turn'],item['sentence'],item['question'])
        context.setdefault(group,[]).append(item['id'])
    extra=['','## 要连同上下文读，暂不单列为事实','','同一句可能含有旧意见或待定项，不能整句视作已确认。',''] if context else []
    for (turn,text,q),ids in context.items():
        extra.append(f"- 第 {turn} 轮（{'、'.join(ids)}）"+(f" 当时问「{q}」" if q else '')+f" 原话「{text}」")
    return '\n'.join(['# 当前可引用的原话','','原句只约束它所说的范围。没有新的批准。','',
        *['- '+r['quote'] for r in result['facts']],'',
        *extra,'',
        '其他转述、假设、暂缓、引文外的内容和适用范围需另行核对。',''])

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('review',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--check',type=Path)
    opt=parser.parse_args()
    try:
        result=extract(read(opt.review))
        if opt.check:result['audit']=compare(result,read(opt.check))
        result['seal']=digest(result)
        opt.out.mkdir(exist_ok=False,parents=True)
        def write(f,x):(opt.out/f).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        write('evidence.json',result)
        write('facts.json',dict(facts=result['facts']))
        (opt.out/'quotes.md').write_text(page(result),encoding='utf8')
        print(len(result['facts']),'extracts',len(result['withheld']),'withheld',len(result['context_to_check']),'context',result.get('audit',{}).get('exact','draft'))
        sys.exit(1 if opt.check and not result['audit']['exact'] else 0)
    except (ValueError,OSError,TypeError,KeyError,IndexError,AttributeError) as e:
        print('无法引用',e,file=sys.stderr)
        sys.exit(2)
