"""Keep published factual extracts tied to current reviewed quotes. No free paraphrases in the fact column."""
from pathlib import Path
import argparse,sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from reply_review import verify_record,prefix
from spec_only import digest,require,keys
from contrast import read

def extract(review):
    verify_record(review)
    data=prefix(review['data'])
    sources={'opening':data['opening'],**{t['id']:t['reply'] for t in data['turns']}}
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
        # An active opinion may use an older premise only as context. Never re-publish it as active.
        facts.append(dict(id=k,turn=row['turn'],quote=row['quote']))
        if row['statement']!=row['quote']:
            notes.append(dict(id=k,interpretation=row['statement'],verified=False))
    return dict(origin=review['seal'],facts=facts,notes_to_check=notes,withheld=pending,
        withdrawn=review['replaced'],other_issues=review['pending'],adopted=False,frozen=False)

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
    return '\n'.join(['# 当前可引用的原话','','原句只约束它所说的范围。没有新的批准。','',
        *['- '+r['quote'] for r in result['facts']],'',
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
        print(len(result['facts']),'extracts',len(result['withheld']),'withheld',result.get('audit',{}).get('exact','draft'))
        sys.exit(1 if opt.check and not result['audit']['exact'] else 0)
    except (ValueError,OSError,TypeError,KeyError,IndexError,AttributeError) as e:
        print('无法引用',e,file=sys.stderr)
        sys.exit(2)
