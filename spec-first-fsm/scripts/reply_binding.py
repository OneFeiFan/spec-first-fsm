"""Bind active statements to exact adopted outcomes and goal IDs. Semantic fidelity requires review."""
from pathlib import Path
import sys,re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import canonical,digest,require,keys,label
from reply_review import prefix,make,verify_record,release_pause,tentative_quote,_explicit_hold


# Keep the history interpreter independent of z3. The compiler and task handoff
# also use it when opening an archive created under older quote rules.
def answers(history):
    result=dict(picks={},once={},deferred={},other={})
    for row in history:
        op,key=row['op'],row['id']
        if op=='approve':continue
        text=row['quote']
        require(label(text),'答复缺少原话')
        if key in result['deferred']:
            require(op=='undo' and release_pause(text),'原问题已暂缓，须先明确单独解除本项暂缓')
            del result['deferred'][key]
            continue
        if op=='undo':
            require(any(key in d for d in result.values()),'没有可撤销的旧选择')
            require(not tentative_quote(text,text) and re.search(r'撤[回销]|收回|取消|作废',text)
                    and not re.search(r'不|没|别|如果|假如|考虑|等到|之后|请问|吗|能否|是否|不要',text),
                    '撤销原话未定或未明确要求撤回本项选择')
            for d in result.values():d.pop(key,None)
            continue
        require(op in result and key.startswith('once:')==(op=='once'),'记录类型与操作不符')
        require(key not in result['once'] and key not in result['picks'],'已确认的问题须先撤销再改答')
        require(key not in result['other'],'有选项以外的原话，请修订模型或先明确撤回旧意见')
        if op=='deferred':
            require(_explicit_hold({'q':dict(original=text)},[dict(turn='q',quote=text)])
                    and not re.search(r'如果|假如|只要|才暂缓|是否|吗|能否|建议|考虑',text),
                    '没有明确暂缓的原话，保留意见，先核对范围')
        result[op][key]=dict(choice=row.get('choice'),quote=text)
    result['once']={k[5:]:v for k,v in result['once'].items()}
    return result


def previous_pauses(record):
    revision=record.get('revision') or {}
    old=answers(revision.get('old_decisions_for_review',[]))['deferred']
    prefix=record['history'][:len(old)]
    require(len(prefix)==len(old) and
            all(row['op']=='deferred' and row.get('from_round')==revision['previous'] for row in prefix)
            and answers(prefix)['deferred']==old,'旧版暂缓未原样移交，请回到仍含原话的轮次修订')


# Only a narrowly worded assent to the whole proposal can pass automatically.
# Even a match needs the reviewer to verify the speaker, authority and scope.
_APPROVAL=re.compile(
    r'(?:我们?)?(?:现在|正式|明确)?(?:全部|整体|完全)?(?:同意|采纳|批准|接受|认可|确认(?:采纳|通过|冻结))'
    r'(?:(?:按|采用|采纳|使用|执行|冻结|通过|将|把)?(?:这份|这套|这张|这版|本次|本版|本|整份|整套|整张|整|全部|所有)'
    r'(?:审阅页(?:中|上)?的?|审阅材料中的?)?(?:全部|所有|整套|完整)?(?:项目|业务)?'
    r'(?:规则|方案|表|材料|审阅页|审阅材料|决策表|操作表|行为表|规范|版本)'
    r'(?:执行|实施|开发|冻结|用于(?:实际|本)?项目(?:开发)?|作为(?:本次|项目)?开发依据)?)?[。！!]?')


def project_scope(record,quote):
    require(label(quote) and _APPROVAL.fullmatch(quote.strip()),
            '没有清楚的整份项目采纳原话，收到材料、局部同意或带条件的表态均保留待审')
    previous_pauses(record)
    active=answers(record['history'])
    if 'answers' in record:
        require(active==record['answers'],'历史与当前答复不一致，先复核原记录')
    require(not active['deferred'] and not active['other'],'仍有暂缓或候选以外的意见，请明确处理去向')
    for kind in ('picks','once'):
        for row in active[kind].values():
            text=row['quote']
            require(not tentative_quote(text,text),'旧选择仍有疑问或未定措辞，请先复核')
    notes=(record.get('revision') or {}).get('quotes',[])
    if notes:
        bundle=record.get('reply_bundle')
        require(bundle,'候选之外的答复尚未逐条对应模型')
        require(not omitted_notes(bundle['review'],notes),'旧意见仍缺少可追溯的声明和处理去向')


def omitted_notes(material,notes):
    """Each old remark must be reviewed in its own turn, beyond background."""
    covered={x['turn'] for x in material['claims'] if x['kind']!='context'}
    missing=[]
    for text in notes:
        turns={r['id'] for r in material['data']['turns'] if r['reply']==text}
        if not turns or not turns<=covered:
            missing.append(text)
    return missing


def validate_material(material):
    require(isinstance(material,dict),'请提供完整的原话审阅记录')
    verify_record(material)
    data=prefix(material['data'])
    rebuilt=make(data,{k:material[k] for k in ('claims','questions','compatible')},
                 archive=material['question_history'])
    for key in rebuilt:
        if key not in ('seal','previous'):
            require(canonical(material[key])==canonical(rebuilt[key]),'声明或修订状态不能从原话重建')


def _advance(earlier,review):
    """Replay one link, including the disposition of every earlier question."""
    require(review['previous']==earlier['seal'],'缺少相邻的原话修订，请按先后顺序提供中间审阅记录')
    new=review['question_history'][len(earlier['question_history']):]
    moves={x['question']['topic']:x['move'] for x in new}
    annot={k:review[k] for k in ('claims','questions','compatible')}
    rebuilt=make(review['data'],dict(annot,followup=moves),earlier)
    require(canonical(rebuilt)==canonical(review),'旧问题移交记录不符')
    # A later annotation of an old reply is not a new reversal of a decision.
    fresh={t['id'] for t in review['data']['turns'][len(earlier['data']['turns']):]}
    for row in review['claims'][len(earlier['claims']):]:
        require(not row.get('replaces') or row['turn'] in fresh,'改口或撤回须有本轮新增答复')


def _check_chain(review,chain):
    """Every intermediate record is evidence. Only the final one can authorize rows."""
    keys(chain,'anchor via')
    earlier=chain['anchor']
    require(isinstance(chain['via'],list) and chain['via'],'缺少中间审阅记录')
    validate_material(earlier)
    for current in [*chain['via'],review]:
        validate_material(current)
        _advance(earlier,current)
        earlier=current


def attach(brief,review,links,session=None,older=None,*,via=()):
    require(isinstance(via,(list,tuple)) and (not via or older),'中间审阅记录须按序提供，并对应前版的原话审查')
    chain=None
    if older and 'review_chain' in older:
        prior=older['review_chain']
        keys(prior,'anchor via')
        require(isinstance(prior['via'],list) and prior['via'],'旧版缺少中间审阅记录')
        bridge=[older['review'],*via] if via or review['seal']!=older['review']['seal'] else []
        chain=dict(anchor=prior['anchor'],via=[*prior['via'],*bridge])
        _check_chain(review,chain)
    elif via:
        chain=dict(anchor=older['review'],via=list(via))
        _check_chain(review,chain)
    else:
        validate_material(review)
        if older and review['seal']!=older['review']['seal']:
            _advance(older['review'],review)
    keys(links,'review brief map')
    require(links['review']==review['seal'] and links['brief']==digest(brief),'原话或模型版本已改变，请重新核对映射')
    require(isinstance(links['map'],dict) and set(links['map'])<=set(review['active']),'不能引用已撤销或不存在的要求')
    carried=list(older['notes']) if older else []
    if session is not None:
        verify_record(session)
        require('open_notes' in session,'旧对话需要先核实未决自由回答')
        for note in session['open_notes']:
            if note not in carried:carried.append(note)
    bundle=dict(review=review,links=links,notes=carried)
    if chain:bundle['review_chain']=chain
    return bundle


def inspect(bundle,brief,table,duties):
    material=bundle['review']
    if 'review_chain' in bundle:
        _check_chain(material,bundle['review_chain'])
    else:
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
    for text in omitted_notes(material,[n['quote'] for n in bundle['notes']]):
        issues.append('未核对旧版意见　'+text)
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
    result=dict(review=material['seal'],brief=digest(brief),links=digest(links),bound=bound,issues=issues)
    if 'review_chain' in bundle:result['review_chain']=digest(bundle['review_chain'])
    return result


def ready(record,brief,duties):
    if not record.get('reply_bundle'):
        require('review_chain' not in (record.get('reply_check') or {}),'缺少核对过的原话修订记录')
        return None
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
    if 'review_chain' in bundle:
        chain=bundle['review_chain']
        path=[chain['anchor'],*chain['via'],bundle['review']]
        result+=['逐版核对的原话记录　'+' → '.join(r['seal'][:12] for r in path),
                 '中间记录只供追溯，仍需核对当前的范围和行为。','']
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
