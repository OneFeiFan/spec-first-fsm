"""Parse a narrow set of Chinese permission clauses. Never infer acceptance from a parse."""
import re
from reply_review import _CHECK_TAIL, tentative_quote
from spec_only import label, require


_SENTENCE = re.compile(r'[^。！？!?；;\r\n]+[。！？!?；;]*')
_ATOM = re.compile(r'[\u3400-\u9fffA-Za-z0-9_]{1,24}')
_RULE = re.compile(r'(?P<lead>只有|只要|如果|当且仅当)?(?P<body>.+?)(?:[，,])?'
                   r'(?P<link>就|才)(?P<mode>可以|能够|能|不能|不可以|不得|不允许|允许)(?P<target>.+)')
_MODAL = re.compile(r'(可以|能够|不能|不可以|不允许|允许|能)(.+)')
_RISK = re.compile(
    r'只有|只要|如果|倘若|假如|一旦|除非|即使|并非|既不|既要|仅|最多|至少|全都|所有|任何|一律|必须|'
    r'才|就|否则|但是|除了|除外|例外|不一定|不必|不需|不只|未必|并不|不再|似乎|据说|想要|'
    r'之前|之后|同时|以前|以后|期间|直到|仍然|后来|再次|实际|依次|好像|暂时|就算|可能|'
    r'或者|并且|而且|同时|除去|以外|不同意|虽然|但|又|也|或|且|以及|如果|还是|因为|'
    r'应该|似的|吗|吧|呢|建议|觉得|听说|也许|能否|是不是|能不能|是否|我想|要不要|想不想|'
    r'不让|撤回|取消之前|改成|举例|例如|举个|比如|说|请问|听闻|声称|表示')
_QUOTES = re.compile(r'[“”‘’「」『』"《》]|[：:]')
_DISTANCE = re.compile(
    r'谁(?:规定|要求|允许|同意|决定|承诺)|我(?:们)?(?:不|没|并不|从未)?(?:认为|觉得|认同|相信|承认|猜|怀疑)|'
    r'不(?:代表|等于|意味|表示|认为|认同|承认)|否认|质疑|有疑问|未同意|传言|据传|假设|待定|待核|'
    r'待批|拍板|撤销|收回|废止|取消|作废|采纳|保留意见|待议|待商量|暂缓|没决定|不确定|是不是这样|'
    r'难道|怎么|为什么|凭什么|到底|究竟|为啥|真的|当真|是不是|能否|会不会|不是(?:有|已|只要|只需)|'
    r'(?:么|嘛|行不行|可不可以|对不对|好不好|是不是|对么|可以不|是这样不|有没有|对不|是吗|对吧|行吗)$')


def _valid(token, *, action=False):
    if not _ATOM.fullmatch(token) or _RISK.search(token):
        return False
    if re.search(r'不能|不可以|需不需要|不得|可以|能够|不允许|允许|就能|才能',token):
        return False
    if action and token.startswith(('不','没','能','会','可','让','被','够','无','否','别','未','再')):
        return False
    if not action and token.startswith(('能','不能','不想','不可能','不需要','要是','不是不','没有不')):
        return False
    return True


def _atom(token):
    mo = _MODAL.fullmatch(token)
    if mo:
        op, action = mo.groups()
        if _valid(action, action=True):
            return dict(kind='may',name=action,positive=not op.startswith('不'),text=token)
        return None
    if _valid(token):
        return dict(kind='fact',name=token,positive=True,text=token)
    return None


def clause(text):
    text = re.sub('[ \t]+','',text.strip())
    if tentative_quote(text,text):
        return None,'有问句、转述、犹豫或暂缓线索'
    if _QUOTES.search(text) or any(c in text for c in '()（）'):
        return None,'有引述或分组，先核实语境'
    sentence = text.rstrip('。；;！!')
    if _DISTANCE.search(sentence):
        return None,'可能在质疑、转述或核对整条规定，先核实语气和否定范围'
    mo = _RULE.fullmatch(sentence)
    if not mo:
        return None,'没有识别出明确的必要或充分条件句'
    lead,body,link,mode,target = mo.groups()
    if (lead=='只有') != (link=='才') and lead is not None:
        return None,'关联词未成对'
    if lead=='当且仅当' or not _valid(target,action=True):
        return None,'动作范围、时间或语气需要人核实'
    if link=='才' and mode.startswith('不'):
        return None,'否定的必要条件须另行解释'
    parts = re.split('(并且|或者)',body)
    joins = set(parts[1::2])
    if len(joins)>1:
        return None,'且与或混用，需要明确分组'
    terms = [_atom(t) for t in parts[::2]]
    if not all(terms):
        return None,'条件中有无法确定的范围、否定或连接词'
    if len(terms)>1 and not all(t['kind']=='may' or t['text'].startswith(('是','不是','有','没有','已','持有'))
                                for t in terms):
        return None,'并列项可能共享另一个动作，先把各项写完整'
    return dict(direction='necessary' if link=='才' else 'sufficient', action=target, allow=not mode.startswith('不'),
                join='any' if '或者' in joins else 'all', terms=terms),None


def parse(text,b):
    require(label(text) and len(text)<=16384,'请提供 1 至 16384 字的原话')
    hits, manual = [],[]
    enclosed = re.search(r'[“”‘’「」『』"《》（）()]',text)
    fragments=list(_SENTENCE.finditer(text))
    # A question mark on a line of its own can fall in a gap between matches.
    ends=[0]+[m.end() for m in fragments]
    starts=[m.start() for m in fragments]+[len(text)]
    unattached=any(re.search('[?？]',text[i:j]) for i,j in zip(ends,starts))
    for i,match in enumerate(fragments,1):
        raw = match.group().strip()
        if not raw:
            continue
        b.check(1+len(raw))
        start = match.start()+match.group().index(raw)
        row = dict(id='S'+str(i),start=start,end=start+len(raw),quote=raw)
        if unattached:
            manual.append(dict(row,reason='有单独的问号，请先查清它指向哪句话'))
            continue
        if enclosed:
            manual.append(dict(row,reason='整段有引述或分组，先区分原话与转述'))
            continue
        if len(raw)>256:
            manual.append(dict(row,reason='句子过长，请核对分句和共同条件'))
            continue
        if (re.match(r'[\t \r\n]*[?？]',text[match.end():])
                or raw.endswith('。') and _CHECK_TAIL.match(text,start+len(raw)-1)):
            manual.append(dict(row,reason='后面还有疑问标记'))
            continue
        rule,reason = clause(raw)
        if rule:
            hits.append(dict(row,**rule))
        else:
            manual.append(dict(row,reason=reason))
    require(hits or manual,'没有可读语句')
    # A bare 能 can be the first character of a noun. Cross-references must
    # also have an independent predicate occurrence as a rule head.
    changed=True
    while changed:
        targets={r['action'] for r in hits}
        changed=False
        for r in list(hits):
            b.check()
            if any(t['kind']=='may' and t['name'] not in targets for t in r['terms']):
                manual.append(dict({k:r[k] for k in ('id','start','end','quote')}, reason='无法定位前提引用的许可动作'))
                hits.remove(r)
                changed=True
    manual.sort(key=lambda r:r['start'])
    # Only an exact lexical pair licenses the two narrow polarity transformations.
    terms = [t for row in hits for t in row['terms'] if t['kind']=='fact']
    names = {t['name'] for t in terms}
    for t in terms:
        for negative,positive in [('没有','有'),('不是','是')]:
            x = t['text']
            other = positive+x[len(negative):]
            if x.startswith(negative) and other in names and len(x)>len(negative):
                t.update(positive=False,name=other)
    return hits,manual
