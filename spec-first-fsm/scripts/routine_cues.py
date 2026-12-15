"""Locate ordinary work in Chinese source clauses for a human reader to check."""
import re


# Each check concerns the normal result of the action. A match says nothing
# about whether the result applies, is already specified, or needs a question.
_RULES = {
    "input": (
        r"填写|填报|填入|填(?!补|充|坑)|录入|登记|输入|记下|提交|上传|导入|添加|收集|"
        r"勾选|勾上|勾(?!通|画|勒|结)|标出|圈出|选填|保存|存[到入放进下好档]|(?:^|(?<=[想能要先再]))存(?![在款货量])",
        "核对要填、选或保存的内容，什么样的输入能直接供下一步使用。"),
    "decision": (
        r"决定|(?<!不)确定|选定|挑选|选出|选择|敲定|拍板|定稿|定下|说了算|确认|审批|审核|"
        r"分配|分派|分到|安排|排好|排定|抽签",
        "核对由谁按什么依据定下结果，区分当事人的意愿和最终安排。"),
    "order": (
        r"顺序|先后|依次|先来|优先|轮流|轮换|轮到|轮值|排队|排序|编排|排列|排班|排期|"
        r"(?<!安)排(?=一?[个张份下]|表|人|成|值|名|到|在|时间)",
        "核对排列的依据和排完的结果，涉及轮值时看谁在哪一轮。"),
    "effect": (
        r"负责|接手|接替|交接|[换替代顶调交接]班|换人|顶替|生效|算数|算谁|以.{1,8}?为准|"
        r"(?:拿到|收到|到手|确认|同意)(?:后|就)|直接[用做办]",
        "核对哪一步起由谁负责，何时可以照此办理。换人时看新旧安排从何时交替。"),
    "reminder": (
        r"(?:提前.{0,8}?)?(?:提醒|通知|推送|发[个条]?消息|说一声)",
        "核对提醒谁，以哪件事的哪个时间为准，提前多久发。"),
    "preview": (
        r"预览|预看|预听|试听|试播|试看|试放|看(?:一?看|一下|下)?.{0,5}?(?:效果|样子|样图|成片|成品|长什么样)",
        "核对预览要看出什么，哪些细节要与最后拿到的结果一致。"),
    "display": (
        r"展示|显示|查看|公开|公示|公布|发布|张贴|贴[出在到上]|挂出|上墙|投屏|展出|放映|播放|给.{1,8}?看(?!看|效果)",
        "核对给谁看、在哪里看、要看见哪些内容，才能据此行动。"),
    "sync": (
        r"同步|刷新|更新|跟着变|变更|更正|修改|调整|替换|重排|改[动成好完了]|(?<=[能可也])改(?!善|进|造)",
        "核对变动后哪些人要看到新结果。若有展示、提醒或交付物，检查哪些要跟着更新。"),
    "lookup": (
        r"查找|查询|查到|查出|检索|搜索|搜到|找[到出回]|定位|指路|带路|导航|在哪[里儿]|怎么[找查走去]",
        "核对使用者凭什么找到目标，结果要具体到哪一项或哪个位置。"),
    "grouping": (
        r"分组|分批|分类|归类|汇总|合并|分开|分成|分别|"
        r"按(?:照)?.{1,8}?(?=导出|打印|生成|统计|存放|打包|整理|发给|发送|交付|归档|分组|分类|汇总)|"
        r"(?:每.{1,6}?|一[人组批类户])(?:各|一)[份张个本条包]",
        "核对哪些内容归到一起，组内逐项列出还是合成一个结果。"),
    "delivery": (
        r"导出|交付|交给|移交|转交|发给|发到|分发|发放|发送|送给|打印(?!机)|打包|分享|下载(?!量)",
        "核对每份交给谁、包含哪些项和细节，接收人能否直接拿来用。"),
}

# Apply doubt and quotation to the whole source sentence, including lists
# introduced by e.g. 听说，. Explicit details can also qualify a local action.
_CONTEXT = re.compile(
    r"转述|(?<![解小])说(?![明服法]|了算|一声)|听人讲|有人提议|"
    r"好像|可能|应该|也许|似乎|待定|是否|或者|暂缓|不|没|禁止|无需|别再|[？?吗呢吧]|"
    r"只能|只许|仅|必须|每|最多|至少|明确|已经|限定|规定|固定|除非|如果|才")
_DETAIL = re.compile(
    r"只(?!要)|(?<![分区特类])别(?!人)|按(?:照)?.{1,8}?(?:排|分|导出|打印|发给|打包|整理|汇总)|"
    r"由.{1,8}?(?:定|确认|负责|审核|安排)|以.{1,8}?为准|直接|"
    r"[0-9一二两三四五六七八九十半]{1,6}(?:分钟|小时|天|周|点|份|张)|[0-9]{1,2}[:：][0-9]{2}")


def scan(clauses: dict) -> list[dict]:
    """Keep one anchor per aspect per comma-delimited phrase, in source order.

    Spans are absolute Python string indices, with an exclusive end. Caution
    flags visible context to inspect, never the truth or polarity of a claim.
    """
    results = []
    for key, unit in clauses.items():
        text = unit["quote"]
        context = bool(unit.get("trailing_check") or unit.get("hints") or _CONTEXT.search(text))
        for part in re.finditer(r"[^，,。！？!?；;\r\n]+", text):
            phrase = part.group()
            offset = unit["start"] + part.start()
            caution = context or bool(_DETAIL.search(phrase))
            matches = [(match.start(), match.end(), aspect, check)
                       for aspect, (pattern, check) in _RULES.items()
                       if (match := re.search(pattern, phrase))]
            for start, end, aspect, check in sorted(matches):
                results.append(dict(id=f"N{len(results)+1}", clause=key, start=offset+start,
                                    end=offset+end, quote=phrase[start:end], aspect=aspect,
                                    check=check, caution=caution))
    return results
