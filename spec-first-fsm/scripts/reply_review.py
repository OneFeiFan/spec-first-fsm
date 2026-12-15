"""Append-only review of Chinese answers, including exceptions, reversals, and unresolved scope."""
from pathlib import Path
import argparse,sys,json,re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import keys,require,label,digest,unique
from contrast import read,sha

PENDING=r'先(?:别|不|不要|暂不)(?:做?决[定策]|定[下来]?|拍板|确认|选|处理|下结论)|暂(?:缓|时?不定|时?不确认|时?搁置)|等[我他她]?想想|(?:回头|以后|稍后|改天|下次)再[说定议看]|还没(?:定|想好|决定)|待(?:确认|讨论)|再商量'
HESITANT=r'应该|可能|大概|好像|我猜|似乎|没想好|不确定|听说|据说|拿不准|没把握|没定|没想过|再议|吧[。，？！!?]?$'
CUES={
 '条件或例外':r'只[有要]|除非|要是|如果|(?<!假)如遇|但是|不过|特殊|单独|例外|(?<!刚)才|前提|除了|除外|的情况',
 '否定或限制':r'不|没|禁止|不能|别|无需|只有|不得|最多|至少|仅限',
 '时间边界':r'点(?!头|了|击)|[时年月日秒分天周]|时刻|之前|之后|一到|算起|开始算|满|届满|过期|超时|之内|以内|截止|[0-9][:：][0-9]',
 '可能改口':r'上次说|刚[才刚]|我改成|取消刚|作废|改口|前面说|之前说|我撤[回销]|算了|不对|说错|纠正|我收回|说的.{0,6}不合适',
 '未决或转述':PENDING+'|'+HESITANT+r'|吧|想想|没想|说过|说是|稍后|不清楚|不太|[？?]',
}

def tentative_text(text):
    return bool(re.search(PENDING+'|'+HESITANT,text.strip()))

def clause(text,start,end):
    mark=r'[，。；？！,;?!\n]'
    left='' if re.match(mark,text[start]) else re.split(mark,text[:start])[-1]
    right='' if re.match(mark,text[end-1]) else re.split(mark,text[end:])[0]
    return left+text[start:end]+right
KINDS={'stated','uncertain','reported','outside','scope','proposal','withdraw','defer','context'}
def prefix(data,n=None):
    keys(data,'id opening turns')
    require(label(data['id']) and label(data['opening']) and isinstance(data['turns'],list),'需要原始要求和按顺序的回答')
    if n is not None:require(0<=n<=len(data['turns']),'轮次超出材料')
    out=dict(id=data['id'],opening=data['opening'],turns=data['turns'][:n])
    seen={'opening'}
    for turn in out['turns']:
        keys(turn,'id question reply')
        require(all(map(label,turn.values())) and turn['id'] not in seen,'问题或回答缺失，或编号重复')
        seen.add(turn['id'])
    return out

def intake(data):
    result={}
    for turn in [dict(id='opening',reply=data['opening'],question=''),*data['turns']]:
        text=turn['reply']
        signals=[dict(kind=k,quote=m.group(),start=m.start(),end=m.end()) for k,p in CUES.items()
                 for m in re.finditer(p,text)]
        result[turn['id']]=dict(original=text,question=turn['question'],signals=signals)
    return result

def verify_record(record):
    require(record.get('seal')==digest({k:v for k,v in record.items() if k!='seal'}),'答复记录摘要不符')
    return record

def make(data,annot,previous=None,*,archive=None):
    keys(annot,'claims questions','followup compatible')
    require(isinstance(annot['claims'],list) and isinstance(annot['questions'],list),'声明和问题需要按顺序写入')
    facts=intake(data)
    ids=list(facts)
    old=[]
    if previous:
        verify_record(previous)
        require(previous['data']==prefix(data,len(previous['data']['turns'])),'修订不得覆盖旧原话或切换材料')
        old=previous['claims']
        require(annot['claims'][:len(old)]==old,'原有解释要保留，请新增修订并注明替代对象')
    table={}
    active={}
    replaced={}
    covered=set()
    origins={}
    for i,item in enumerate(annot['claims']):
        keys(item,'id turn quote topic kind statement','replaces also')
        cid=item['id']
        require(label(cid) and cid not in table and label(item['topic']) and label(item['statement']) and
                item['kind'] in KINDS and item['turn'] in facts,'声明需要唯一编号、来源与含义')
        turn=item['turn']
        require(not table or ids.index(turn)>=ids.index(annot['claims'][i-1]['turn']),'按对话顺序记录')
        covered.add(turn)
        origins[cid]=[]
        require(isinstance(item.get('also',[]),list),'补充依据须列出来源和引文')
        for q in [dict(turn=turn,quote=item['quote']),*item.get('also',[])]:
            keys(q,'turn quote')
            require(q['turn'] in facts and ids.index(q['turn'])<=ids.index(turn) and label(q['quote']),
                    '不可引用以后的回答或没有内容的来源')
            text=facts[q['turn']]['original']
            pos=text.find(q['quote'])
            require(pos>=0,'引文必须逐字来自用户原话，提问不是回答')
            origins[cid].append(dict(**q,start=pos,end=pos+len(q['quote'])))
        prior=item.get('replaces',[])
        require(isinstance(prior,list) and len(set(prior))==len(prior),'请逐个列出被替代的编号')
        require(item['kind']!='withdraw' or prior,'撤回应指明范围')
        require(not prior or item['kind'] in ('withdraw','stated','outside','scope','defer'),
                '猜测、转述或不确定的说法不能自动替代原有条件')
        for key in prior:
            require(key in active and table[key]['topic']==item['topic'],'只能精确替代同一问题上尚有效的声明')
            del active[key]
            replaced[key]=cid
        table[cid]=item
        if item['kind']!='withdraw':active[cid]=item
    require(covered==set(facts),'有回答尚未审阅 '+str(sorted(set(facts)-covered)))
    by_topic={}
    for key,row in active.items():
        if row['kind']!='context':by_topic.setdefault(row['topic'],[]).append(key)
    conflicts={k:v for k,v in by_topic.items() if sum(active[a]['kind'] in ('stated','outside','scope') for a in v)>1}
    compatible=annot.get('compatible',{})
    require(isinstance(compatible,dict),'请逐项说明为何可以并存')
    for topic,pair in compatible.items():
        keys(pair,'refs reason')
        require(topic in conflicts and pair['refs']==conflicts[topic] and label(pair['reason']) and
                all(active[x]['kind']=='stated' for x in pair['refs']),'只能解释仍生效且均已明确的互补条件')
        del conflicts[topic]
    topics=set()
    prompts=set()
    for q in annot['questions']:
        keys(q,'topic refs change question options impact')
        require(all(label(q[k]) for k in ('topic','change','question','impact')) and
                isinstance(q['refs'],list) and q['refs'] and set(q['refs'])<=set(active),'追问需引用仍有效的原句依据')
        key=q['topic']
        symptom=normalize(q['question'])
        require(symptom and key not in topics and symptom not in prompts,'请合并重复问题')
        require(not any(active[x]['kind'] in ('stated','outside','scope','defer') for x in by_topic.get(key,[]))
                or key in conflicts,'不要重问明确给定、排除或暂缓的同一件事')
        require(isinstance(q['options'],list) and len(q['options'])>=2 and all(map(label,q['options'])) and
                len({normalize(k) for k in q['options']})==len(q['options']),'备选做法必须有不同后果')
        topics.add(key)
        prompts.add(symptom)
    prior=list(previous['question_history']) if previous else list(archive or [])
    if previous:
        moves=annot.get('followup',{})
        earlier={q['topic']:q for q in previous['questions']}
        require(isinstance(moves,dict) and set(moves)<=set(earlier),'请按上次问题编号处理')
        for topic,q in earlier.items():
            change=moves.get(topic)
            if change is None:
                require(topic in topics,'旧问题没有说明去向　'+topic)
                change={'to':topic,'reason':'接续同一问题'}
            keys(change,'reason','to claims')
            require(label(change['reason']) and (('to' in change)!=('claims' in change)),'保留去向和理由')
            if 'to' in change:
                require(change['to'] in topics,'合并后仍须保留问题')
            else:
                refs=change['claims']
                require(isinstance(refs,list) and refs and set(refs)<=set(active)
                        and any(x not in previous['active'] for x in refs)
                        and all(active[x]['kind'] in ('stated','outside','scope','defer') for x in refs),
                        '结束追问需要新的明确回答、排除或暂缓依据')
            prior.append(dict(previous=previous['seal'],question=q,move=change))
    else:require(not annot.get('followup'),'没有前一轮问题可处理')
    tentative=[]
    for cid,row in active.items():
        o=origins[cid][0]
        text=facts[row['turn']]['original']
        fragment=clause(text,o['start'],o['end'])
        if row['kind'] in ('stated','outside','scope') and (tentative_text(row['quote']) or tentative_text(fragment)):
            tentative.append(cid)
    unquoted={}
    for turn,fact in facts.items():
        mentioned=set()
        for entries in origins.values():
            for o in entries:
                if o['turn']==turn:mentioned.update(range(o['start'],o['end']))
        gaps=[dict(start=m.start(),quote=m.group()) for m in re.finditer(r'[\w]+',
              ''.join(' ' if i in mentioned else c for i,c in enumerate(fact['original'])))
              if m.group() not in ('想','哎','对了','嗯','啊','哦')]
        if gaps:unquoted[turn]=gaps
    open_ids=[k for k,row in active.items() if row['kind'] in ('uncertain','reported','proposal','defer')]
    result=dict(data=data,claims=annot['claims'],questions=annot['questions'],active=list(active),
                replaced=replaced,origins=origins,conflicts=conflicts,unresolved=open_ids,
                question_history=prior,compatible=compatible,unquoted=unquoted,
                pending=dict(claims=open_ids,questions=[q['topic'] for q in annot['questions']],
                             overlaps=list(conflicts),unquoted=list(unquoted),tentative=tentative),
                previous=previous['seal'] if previous else None,adopted=False,frozen=False,
                burden=dict(recorded_replies=len(data['turns']),proposed_followups=len(topics),
                            shown_now=int(bool(topics)),actual_human_replies=None))
    result['seal']=digest(result)
    return result

def normalize(text):
    return re.sub(r'[\s。！？、，,.?！!]','',text)

def show(review):
    if review['questions']:
        q=review['questions'][0]
        return '\n'.join(['# 当前先核对一个结果','',q['change'],'',q['question'],'',
            *(str(n)+'. '+text for n,text in enumerate(q['options'],1)),'','也可以补充另一种做法，或暂时不定。',''])
    if any(review['pending'].values()):
        return '# 保留未决\n\n还有转述、分歧、提议或暂缓的内容，不能直接交付。\n'
    return '# 本次没有新增问题\n\n还要核对适用范围和对应的模型。尚未采纳或冻结。\n'

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('--through',type=int)
    ap.add_argument('--annotate',type=Path)
    ap.add_argument('--prev',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args()
    try:
        data=prefix(read(args.input),args.through)
        results={'input':data,'signals':intake(data)}
        require(not args.prev or args.annotate,'接续时提交包含原记录的声明表')
        if args.annotate:
            results['review']=make(data,read(args.annotate),read(args.prev/'review.json') if args.prev else None)
        args.out.mkdir(exist_ok=False,parents=True)
        for key,obj in results.items():
            (args.out/(key+'.json')).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        if args.annotate:
            (args.out/'next.md').write_text(show(results['review']),encoding='utf8')
        print(len(data['turns']),'replies',len(results.get('review',{}).get('active',[])),'active')
    except (KeyError,TypeError,IndexError,AttributeError,ValueError,OSError) as e:
        print('原话或声明需要复核。'+str(e),file=sys.stderr)
        sys.exit(2)
