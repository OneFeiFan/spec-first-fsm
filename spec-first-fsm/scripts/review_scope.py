"""Check one prospective question against the supplied reply review. Never adopt a rule."""
from reply_binding import validate_material
from reply_review import DECISIONS, _PAUSE, clause
from spec_only import keys, label, require


def _status(review, topic, cited, sources, protected):
    # The choice of excerpts cannot hide another active answer on the same topic.
    current = set(review['active'])
    active = {r['id']: r for r in review['claims'] if r['id'] in current}
    topics = {topic, *(active[k]['topic'] for k in cited)}
    relevant = {k: r for k, r in active.items() if r['topic'] in topics}
    if topics.intersection(review['conflicts']):
        return 'conflict', '本题或所引依据有多种口径，请先核对冲突，保留各方原话。'
    if relevant.keys() & set(review['pending']['tentative']):
        return 'review', '声明含疑问、转述或暂缓依据不足，请先核对标注和原话。'
    for key, row in relevant.items():
        # A clipped “暂缓” in “不要暂缓” must not turn into an instruction to wait.
        ref = review['origins'][key][0]
        whole = clause(sources[ref['turn']], ref['start'], ref['end'])
        if bool(_PAUSE.search(whole)) != (row['kind'] == 'defer'):
            return 'review', '暂缓措辞与标注不一致，请先核对整句及其适用事项。'

    kinds = {r['kind'] for r in relevant.values() if r['topic'] == topic}
    if 'defer' in kinds:
        return 'deferred', '用户已明确暂缓这件事，请保留原有决定并暂停追问。'
    if 'outside' in kinds:
        return 'outside', '用户已排除这件事，不再追问或据此授权。'
    if 'scope' in kinds:
        return 'scope', '用户已界定本次范围，不再追问或据此授权。'
    if kinds.intersection(DECISIONS):
        return 'decided', '这件事已有明确口径，请沿用原条件，不再重问。'
    if any(r['kind'] in ('outside', 'defer') and k not in protected for k,r in relevant.items()):
        return 'review', '所引主题涉及排除或暂缓，请先核实是否仍适用。'
    if topic in review['pending']['questions'] or any(r['topic'] == topic for r in review['claims']):
        return 'pending', '这件事仍未决，请结合已有问答核对不同假设的后果。'
    return 'new', '当前记录没有同编号的决定，请先检查是否换了说法。'


def check(m, review, anchors, *, protected=()):
    """Return permission to explore hypotheses, never permission to ask or adopt."""
    require(isinstance(m, dict) and label(m.get('source')), '需要用户原话')
    require(isinstance(anchors, list) and anchors and all(label(a) and a in m['source'] for a in anchors),
            '每条引文都须是原话中非空的连续片段')
    require(('record' in m) == (review is not None), '原话审查记录与 record 必须一起提供')
    warnings = ['引文只作定位，提问前须核对整段原话、否定、条件和例外。']
    result = dict(conditional=True, adopted=False, frozen=False, warnings=warnings)
    if review is None:
        return dict(result, state='unbound', probe=True, reason='未关联多轮审查，仅作假设推演，尚未核对已有决定。')

    record = m['record']
    keys(record, 'seal topic anchors')
    require(isinstance(review, dict), '需要原话审查记录')
    validate_material(review)
    require(record['seal'] == review['seal'], '原话审查版本不一致，请重新核对引文')
    require(label(record['topic']), '请给出这件事的稳定编号')
    data = review['data']
    sources = {'opening': data['opening'], **{t['id']: t['reply'] for t in data['turns']}}
    require(m['source'] == '\n'.join(sources.values()), '请按轮次用单个换行连接首句和每次用户回答')
    links = record['anchors']
    require(isinstance(links, dict) and set(links) == set(anchors), '请逐一对应本次所有引文，不要增删')
    current = set(review['active'])
    for text, key in links.items():
        require(label(key) and key in current, '不能引用已失效或不存在的声明')
        require(any(text in ref['quote'] for ref in review['origins'][key]),
                '引文应在所指声明的一条原话依据内，不能跨轮拼接')

    # Only an adapter which enforces *joint* deferral in its own hypotheses
    # may isolate specifically cited holds. Any other use of a hold stays blocked.
    refs = set(protected)
    require(refs <= links.keys(), '保护项没有对应引文')
    blocks = {links[x] for x in refs} - {k for x,k in links.items() if x not in refs}
    require(blocks <= {r['id'] for r in review['claims'] if r['kind']=='defer'}, '保护项应为暂缓')
    pending = review['pending']
    if any(pending.values()):
        warnings.append('记录仍有待核对内容，请保留未决项，不要把推演当成用户决定。')
    if pending['unquoted']:
        warnings.append('部分原话未被引用，请先核对遗漏的回答或限制。')
    state, reason = _status(review, record['topic'], set(links.values()), sources, blocks)
    return dict(result, seal=review['seal'], topic=record['topic'], pending=pending,
                state=state, probe=state in ('new', 'pending'), reason=reason)
