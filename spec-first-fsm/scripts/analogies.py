"""Transfer a distinction across two linked actions, never a source-domain policy."""
import re

from reply_review import HOLD
from spec_only import keys, label, require


def hold_for_review(clauses):
    """A pause cue blocks a fresh suggestion, not a decision about its scope."""
    return any(re.search(HOLD + r'|别(?:再)?[问提]|暂不讨论|先不讨论', c['quote']) for c in clauses.values())


# A relation A supplies a value on which B relies. Surface nouns do not participate.
# Each precedent supplies a coincidence to break and two observations to compare.
PRECEDENTS = (
    ('input', 'decision', '志愿与录取', '可提交的意向', '最后能拿到的份数',
     '同一人再报一项。先看能否留下两项，再单独看两项能否都兑现。'),
    ('input', 'compare', '仓库预报与盘点', '已经有记录', '能进入本轮判断',
     '两条都记下了，只有一条已经落实。先看结果里有没有另一条，再看它是否挤掉别人。'),
    ('input', 'group', '往来信件与待办事件', '一条来源', '一件要办的事',
     '同一件事从两处报来，或一条里有两件事。合并以后原来的人各能找回什么？'),
    ('input', 'use', '钥匙登记与领用', '记录描述的对象', '现场真能用的对象',
     '同一份记录在两个现场都对得上，只有一个现场能照办。办事的人还须知道什么？'),
    ('input', 'transfer', '投稿与刊发', '交上来的原件', '对外发出的版本',
     '同一人先后交了两份。第一次交出去的结果靠哪一份能原样还原？'),
    ('decision', 'transfer', '录取与报到', '已获资格', '实际收到或接下',
     '两个人都被选上，仅一人有条件接下。原来的承诺分别还欠谁？'),
    ('decision', 'use', '领用许可与出库', '当时符合条件', '真正办理时仍符合条件',
     '决定时一样，等到使用时其中一项变了。谁仍能照原决定办？'),
    ('decision', 'compare', '竞赛入围与总评', '有资格参加比较', '比较中的先后',
     '先把得分固定，只换一项准入条件。有人不进入比较，还是人人都能排到某处？'),
    ('group', 'compare', '接力赛与个人成绩', '全体合计相同', '每个组成部分都达标',
     '让合计相同，一边各自满足，另一边一多一少。两次得到的结论会相同吗？'),
    ('group', 'use', '装箱与取件', '外层整体可用', '里面某一件可单独用',
     '同一批中只拿一件用，剩下的仍跟整批走吗？先核实使用需要细到哪一件。'),
    ('group', 'transfer', '档案汇编与摘录', '内容分在同一组', '交给同一人同一份',
     '一项同时属于两组。照着交付物去办，会重复办还是漏一份？'),
    ('compare', 'use', '质检预警与放行', '算出异常', '实际拦住下一步',
     '两次都看到同一信号，一次允许继续，一次必须处理才能继续。谁能做的事变了？'),
    ('compare', 'transfer', '计量读数与结算', '内部用于比较的值', '对外交付的值',
     '内部数值可区分，交到手上的看起来相同。接收人凭什么复核或复现决定？'),
    ('change', 'transfer', '勘误与已印刷品', '最新的内容', '使用者手里的那一版',
     '一份刚被改动，另一份早已交出。拿旧份还能照办吗？若不能，谁能看出它已过期？'),
    ('change', 'use', '接班与在办事项', '新的默认关系', '旧事上继续有效的关系',
     '改变前后各开一件，改变后再继续。两件会沿着同一条关系办吗？'),
    ('transfer', 'use', '交班与接手', '交出去的材料', '下一人独立行动所需的依据',
     '接手人只拿到这份东西，原经手人不在。举两个材料看起来一样但下一步应不同的现场。'),
    ('transfer', 'change', '发证与补发', '变更了原记录', '收回已经发生的效力',
     '手里原来那份已经用过一回。更改后还能不能用，第一次产生的结果怎么认？'),
    ('use', 'input', '出勤与工时记录', '实际做过一次', '留下一次证据',
     '做了两次只留一条，与只做了一次留下两条，分别应该怎样认？'),
    ('transfer', 'transfer', '转运与签收', '直接接收者', '最终要用的人',
     '中间的人收到了，最后的人还没拿到。这两步之间能不能算交完？'),
)

ROLES = {role for row in PRECEDENTS for role in row[:2]}
ASPECTS = {'input':'input', 'decision':'decision', 'order':'compare', 'effect':'use',
           'preview':'compare', 'reminder':'transfer', 'display':'transfer', 'sync':'change',
           'lookup':'use', 'grouping':'group', 'delivery':'transfer'}


def propose(record, flows=None):
    """Map two supplied roles, or suggest pairs for inspection using surface cues."""
    clauses = record['clauses']
    if hold_for_review(clauses):
        return dict(basis='hold', suggested=[], unmatched=[], adopted=False)
    explicit = flows is not None
    if not explicit:
        cues = record['ordinary_cues']
        actions = [dict(role=ASPECTS[c['aspect']], source=c['clause'], quote=c['quote'])
                   for c in cues if c['aspect'] in ASPECTS]
        # Adjacency is weak evidence. Never infer a verified business dependency.
        flows = [[a, b] for a, b in zip(actions, actions[1:])]
    require(isinstance(flows, list), '需要前后相接的动作对')
    matches, unmatched = [], []
    for pair in flows:
        require(isinstance(pair, list) and len(pair) == 2, '每条联系需要两个动作')
        for node in pair:
            keys(node, 'role source quote')
            require(label(node['role']) and node['role'] in ROLES and label(node['source'])
                    and node['source'] in clauses and label(node['quote'])
                    and node['quote'] in clauses[node['source']]['quote'], '动作类型或原话引文有误')
        found = False
        for a, b, precedent, one, two, test in PRECEDENTS:
            if [a, b] == [n['role'] for n in pair]:
                found = True
                matches.append(dict(actions=pair, analogy=precedent, distinction=[one, two],
                                    experiment=test, assumed=True))
        if not found:
            unmatched.append(pair)
    return dict(basis='assistant' if explicit else 'adjacent_hints', suggested=matches,
                unmatched=unmatched, adopted=False)
