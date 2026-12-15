"""Bind active statements to exact adopted outcomes and goal IDs. Semantic fidelity requires review."""
from pathlib import Path
import sys,re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import canonical,digest,require,keys,label
from reply_review import prefix,make,verify_record


def validate_material(material):
    verify_record(material)
    data=prefix(material['data'])
    rebuilt=make(data,{k:material[k] for k in ('claims','questions','compatible')},
                 archive=material['question_history'])
    for key in rebuilt:
        if key not in ('seal','previous'):
            require(canonical(material[key])==canonical(rebuilt[key]),'声明或修订状态不能从原话重建')


def attach(brief,review,links,session=None,older=None):
    validate_material(review)
    keys(links,'review brief map')
    require(links['review']==review['seal'] and links['brief']==digest(brief),'原话或模型版本已改变，请重新核对映射')
    require(isinstance(links['map'],dict) and set(links['map'])<=set(review['active']),'不能引用已撤销或不存在的要求')
    if older:
        earlier=older['review']
        require(review['seal']==earlier['seal'] or (
            review['previous']==earlier['seal'] and
            prefix(review['data'],len(earlier['data']['turns']))==earlier['data'] and
            review['claims'][:len(earlier['claims'])]==earlier['claims']),
            '新版未保留原话、修订关系或旧声明')
        if review['seal']!=earlier['seal']:
            new=review['question_history'][len(earlier['question_history']):]
            moves={x['question']['topic']:x['move'] for x in new}
            annot={k:review[k] for k in ('claims','questions','compatible')}
            require(make(review['data'],dict(annot,followup=moves),earlier)==review,'旧问题移交记录不符')
    carried=list(older['notes']) if older else []
    if session is not None:
        verify_record(session)
        require('open_notes' in session,'旧对话需要先核实未决自由回答')
        for note in session['open_notes']:
            if note not in carried:carried.append(note)
    return dict(review=review,links=links,notes=carried)


def inspect(bundle,brief,table,duties):
    material=bundle['review']
    validate_material(material)
    links=bundle['links']
    require(links['review']==material['seal'] and links['brief']==digest(brief),'原话或模型摘要已改变')
    issues=[]
    bound={}
    targets=links['map']
    active=material['active']
    by_id={x['id']:x for x in material['claims']}
    require(set(targets)<=set(active),'已撤销的要求仍有映射')
    if material['questions']:issues.append('仍有未回答的问题')
    if material['pending']['tentative']:issues.append('疑似把犹豫或转述当作定论　'+'、'.join(material['pending']['tentative']))
    if material['conflicts']:issues.append('同一事项有多条口径，须核对是否冲突')
    if material['unquoted']:issues.append('有原话片段未审阅　'+'、'.join(material['unquoted']))
    for note in bundle['notes']:
        covered={row['id'] for row in material['data']['turns'] if row['reply']==note['quote']}
        if not any(x['turn'] in covered and x['kind']!='context' for x in by_id.values()):
            issues.append('未核对旧版意见　'+note['quote'])
    for cid in active:
        claim=by_id[cid]
        kind=claim['kind']
        if kind=='context':
            require(cid not in targets,'背景不能直接作为开发依据')
            continue
        if kind not in ('stated','outside','scope'):
            issues.append(cid+' 仍有转述、假设、未决或暂缓')
            continue
        dest=targets.get(cid)
        if not dest:
            issues.append(cid+' 没有对应的行为、目标或排除范围')
            continue
        keys(dest,'source rows goals')
        source=brief['sources'].get(dest['source'])
        require(isinstance(dest['rows'],dict) and isinstance(dest['goals'],list),'需要逐个列出行为和目标')
        if not source or source['kind']=='proposal' or claim['quote'] not in source['text']:
            issues.append(cid+' 缺匹配的原话来源')
            continue
        if kind in ('outside','scope'):
            field='inside' if kind=='scope' else 'outside'
            if dest['rows'] or dest['goals'] or claim['quote'] not in brief[field]:
                issues.append(cid+' 范围说明不符或仍被用来授权')
        elif not dest['rows']:
            issues.append(cid+' 缺开发行为和检查入口')
        for row,code in dest['rows'].items():
            if not label(code) or table.get(row)!=code:issues.append(cid+' 与当前可达结果不符　'+row)
        goals=[]
        for name in dest['goals']:
            ids=[f'G{i}' for i,x in enumerate(duties,1) if x['kind']+'.'+x['value']==name]
            if len(ids)!=1:issues.append(cid+' 目标不唯一或不存在　'+str(name))
            else:goals.extend(ids)
        if kind=='stated' and re.search('只|不得|不能|不行|不了|别的|最多|禁止|仅|拒绝|不再',claim['quote']):
            if not ('deny' in dest['rows'].values() or
                    any(g.startswith(('once.','avoid.')) for g in dest['goals']) or
                    len(set(dest['rows'].values()))>1):
                issues.append(cid+' 限制性原话还需关联会被拒绝或区别处理的情形，或禁止、限次目标')
        bound[cid]=dict(origin=material['origins'][cid],text=claim['statement'],source=dest['source'],
                        rows=dest['rows'],goals=goals,kind=kind)
    if bound and not any(a['goals'] for a in bound.values()):issues.append('没有一项原话关联证明目标')
    if not any(a['rows'] for a in bound.values()):issues.append('没有一项原话关联可达行为')
    mapped=set().union(*(set(a['rows']) for a in bound.values()))
    uncovered=sorted(set(table)-mapped)
    if uncovered:issues.append('尚未关联原话的行为　'+'、'.join(uncovered))
    for rule in brief['rules']:
        row=rule['at']+'.'+rule['on']
        if (row in mapped and brief['sources'][rule['source']]['kind']!='proposal'
                and not any(row in v['rows'] and rule['source']==v['source'] for v in bound.values())):
            issues.append('原话来源与规则不一致　'+row)
    return dict(review=material['seal'],brief=digest(brief),links=digest(links),bound=bound,issues=issues)


def ready(record,brief,duties):
    if not record.get('reply_bundle'):return None
    check=inspect(record['reply_bundle'],brief,record['result']['fixed'],duties)
    require(not check['issues'] and check==record.get('reply_check'),'答复仍有缺口或对应版本已变')
    return check


KINDS_CN={'stated':'明确陈述','outside':'范围外','scope':'本次范围','withdraw':'撤回','context':'背景',
          'uncertain':'猜测','reported':'转述','proposal':'未采纳提议','defer':'暂缓'}

def source_label(bundle,key,item):
    base={'proposal':'提议','contract':'原始材料','user':'用户原话'}[item['kind']]
    if not bundle or item['kind']=='proposal':return base
    review=bundle['review']
    targets=bundle['links']['map']
    by_id={x['id']:x for x in review['claims']}
    marks=[]
    for cid,x in by_id.items():
        quote=x['quote']
        if not (targets.get(cid,{}).get('source')==key or quote==item['text'] or
                (len(quote)>=4 and quote in item['text'])):continue
        if cid in review['replaced']:
            tip=cid
            while tip in review['replaced']:tip=review['replaced'][tip]
            marks.append(cid+' 曾为'+KINDS_CN[x['kind']]+'，已失效，现为'+KINDS_CN[by_id[tip]['kind']]+' '+tip)
        elif x['kind'] not in ('stated','context') or cid in review['pending']['tentative']:
            marks.append(cid+' '+('疑似未定' if cid in review['pending']['tentative'] else KINDS_CN[x['kind']]))
    return base+('（'+'、'.join(marks)+'）' if marks else '')

def lines(bundle,check):
    result=['','## 从原话到行为','']
    for reply in bundle['review']['data']['turns']:
        result.append('- '+reply['id']+'　'+reply['question']+'　原答“'+reply['reply']+'”')
    for topic,pair in bundle['review']['compatible'].items():
        result.append('- '+topic+'　互补依据　'+pair['reason'])
    for event in bundle['review']['question_history']:
        result.append('- '+event['question']['question']+'　'+event['move']['reason'])
    for q in bundle['review']['questions']:
        result.append('- 待确认　'+q['question'])
    for cid,claim in check['bound'].items():
        result.extend(['- '+cid+'　“'+claim['origin'][0]['quote']+'”　'+claim['text'],
                       '  - 行为　'+('、'.join(k+' → '+v for k,v in claim['rows'].items()) or ('本次范围' if claim['kind']=='scope' else '范围外'))+
                       '　证明目标　'+('、'.join(claim['goals']) or '见行为约束')])
    report=bundle['review']
    for row in report['claims']:
        if row['id'] not in check['bound']:
            status='已被替代' if row['id'] in report['replaced'] else KINDS_CN[row['kind']]
            result.append('- '+row['id']+'　'+status+'　“'+row['quote']+'”')
    if check['issues']:result+=['','### 暂不能确认','']+['- '+x for x in check['issues']]
    result+=['','请核对原话、例外范围和每个后果的含义。摘要不能代替人工确认。']
    return result


if __name__=='__main__':
    import argparse,json
    from contrast import read
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ('brief','review','out'):ap.add_argument(name,type=Path)
    a=ap.parse_args()
    try:
        b,report=read(a.brief),read(a.review)
        validate_material(report)
        targets={x['id']:dict(source='',rows={},goals=[]) for x in report['claims']
                 if x['id'] in report['active'] and x['kind'] in ('stated','outside','scope')}
        with a.out.open('x',encoding='utf8') as f:
            json.dump(dict(brief=digest(b),review=report['seal'],map=targets),f,indent=2,ensure_ascii=False)
        print(len(targets),'项需逐项映射')
    except (ValueError,KeyError,OSError,TypeError,AttributeError) as e:sys.exit(str(e))
