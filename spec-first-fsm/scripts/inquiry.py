"""Preserve natural-language evidence, propose alternatives, and validate the reviewer's decision cards."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import label, require, unique, keys, digest
from reply_review import tentative_quote, _CHECK_TAIL, _DETACHED_QUESTION
import routine_cues

# Hypotheses below are deliberately alternatives. A keyword never commits either side.
ANGLES = {
    "aggregate": ("同[一张笔批份个组]|一[张笔批份个组].{0,16}(多|几|[两二三四五六七八九]|[2-9])|每[个份件双项]|哪[个份件双项]|分批|部分|其中|整[单批组]|一并",
                  "同一笔事里，一项已经办完，另一项还在补办或等候。",
                  "等未完的那项办好后整笔才能结束","整笔可以先结束，未完的那项另行跟进并保留关联"),
    "proxy": ("家人|亲属|代办|帮.{0,4}(取|领|报)|转录|抄进|代填|代为",
              "本人和代办人先后来办同一笔。","后来的只能查看之前的结果","核实前一笔能否撤回后允许接手"),
    "duplicate": ("群里|填表|抄进|补录|重填|自填|再报|又报|自行.{0,5}一回",
                  "同一个人通过不同途径先后报了同一件事。","把两条合在一起跟进","核清是不是同一件事再决定是否合并"),
    "payout": ("寄卖|结账|打款|分账|结算|抽成|佣金",
               "原来的账已结清，后来又出现换货或更换收款人的情况。","保留原账并另记后续差额","先核对原账再决定是否允许更换"),
    "holder": ("代办|代取|帮忙|转交|转发|本人|家属|同事|代理|别人|他人|指定|改名|换人|交接|接手|转让|归还",
               "交给另一个人之后，原来那个人又来办理。","只有交接后的持有人能继续","原持有人仍保留部分操作权"),
    "entry": ("线上|线下|现场|手机|小程序|网页|扫|入口|码|柜台|电话|现场|门店|链接|人工|后台|窗口|通道",
              "同一件事从不同入口先后提交。","后来的入口读回同一笔结果","每个入口可各自产生一笔记录"),
    "quantity": ("每|上限|最多|至少|只能|限额|余量|人数|额度|份|数量|排队|剩|满|名额",
                 "到了上限，已有一笔正在处理，还未兑现。","进行中也占用额度","生效后才占用额度"),
    "order": ("前|后|先|再|已经|同时|一起|来不及|没来|改|取消|撤|退|结束|之前|之后|期间|赶上|过期|失效",
              "在作出决定和它真正生效之间，原来的条件发生了变化。","沿用作决定时的条件","生效前重新核对条件"),
    "equality": (r"截止|到期|期限|超时|天内|小时|分钟|点[半钟]|[0-9]{1,2}[:：][0-9]{2}|当天|过期",
                 "开始办理时还有效，办到截止的那一刻。","截止前已受理的事项可继续","必须在截止前办完"),
    "fail": ("失败|没收到|重复|重发|重试|掉线|断|卡住|超时|通知|不清楚|没反应|出错|补|重开|丢|没网|异常",
             "第一步也许已生效，当事人却没拿到确认，又尝试了一次。","核对同笔记录再给回执","先暂停并等人确认"),
    "undo": ("修改|改|换|撤|退|取消|拒|关|停|废|删|锁|禁|作废|过期|失效",
             "操作已经引发下游变化，原决定此时失效。","联动撤销仍可撤销的结果","保留既有结果，只阻止后续操作"),
    "split": ("部分|一半|全部|一起|各自|分别|同一|同时|而且|都|还要|另|批量|多个",
              "一部分已经生效，另一部分办不成。","整笔挂起，核清后再结算","已办成部分保留，单独处理剩余部分"),
    "authority": ("管理员|负责|老师|员工|老板|客服|工作人员|同意|批准|允许|授权|同事|队长|人工|拒绝|审核",
                  "同一请求收到两个不同决定。","第一个有效决定结案","有权人员可以撤销或覆盖之前的决定")
}
UNCERTAIN=r"没想|没定|不一定|可能|好像|似乎|不清楚|或者|应该|不知道|要不要|能不能|是不是|怎么办|[吗呢吧？?]"
NEGATED=r"不再|不允许|不能|不可|不行|不用|不需要|不准|不许|不做|不得|禁止|别|没有|没法|无需"
RESTRICT=r"仅|只能|只有|才|必须|一定|除非|每|最多|至少|之后|之前|一旦"
def scan(text, origin):
    clauses = {}
    for match in re.finditer(r"[^。！？!?；;\r\n]+[。！？!?；;]?",text):
        quote=match.group().strip()
        if not quote:continue
        start=match.start()+match.group().index(quote)
        tags=[k for k,r in (("疑问或未定",UNCERTAIN),("有否定",NEGATED),("条件或量词",RESTRICT))
              if re.search(r,quote)]
        clauses[f"S{len(clauses)+1}"]=dict(quote=quote,start=start,end=start+len(quote),hints=tags)
        if (_DETACHED_QUESTION.match(text,start+len(quote))
                or quote[-1] not in '。！？!?；;' and _CHECK_TAIL.match(text,start+len(quote))
                or quote[-1]=='。' and _CHECK_TAIL.match(text,start+len(quote)-1)):
            clauses[f"S{len(clauses)}"]['trailing_check']=True
    require(clauses,"原话为空")
    hypotheses=[]
    for kind,(pattern,scenario,left,right) in ANGLES.items():
        hits={k:m.group() for k,v in clauses.items() if (m:=re.search(pattern,v["quote"]))}
        if hits:
            hypotheses.append(dict(angle=kind,signals=hits,change=scenario,
                                   alternatives=[left,right],assumed=True))
    return dict(origin=origin,text_hash=hashlib.sha256(text.encode()).hexdigest(),
                clauses=clauses,hypotheses=hypotheses,ordinary_cues=routine_cues.scan(clauses))


def valid_list(xs):
    return isinstance(xs,list) and xs and all(map(label,xs))


def reference(record, refs):
    require(valid_list(refs) and all(k in record["clauses"] for k in refs),"需要可追溯的原句编号")


def short(string):
    return re.sub(r"[\s。！!？，、?,]","",string)


def review(record,cards):
    keys(cards,"text_hash known conflicts decisions","settled ordinary")
    require(cards["text_hash"]==record["text_hash"],"原话版本已改变")
    old=cards.get("settled",[])
    require(isinstance(old,list) and all(map(label,old)) and len(old)==len(set(old)),"已定事项需要不同编号")
    settled=set(old)
    require(isinstance(cards["known"],dict) and isinstance(cards["decisions"],dict)
            and isinstance(cards["conflicts"],list),"缺少已知、分歧或冲突表")
    excluded=set()
    for topic,row in cards["known"].items():
        require(label(topic),"事项编号不能为空")
        keys(row,"source quote meaning status","also")
        require(isinstance(row.get("also",[]),list),"补充来源须列明原话")
        for extra in row.get("also",[]):
            keys(extra,"source quote")
            require(label(extra["quote"]) and extra["quote"] in record["clauses"][extra["source"]]["quote"],
                    "补充引文与来源不符")
        require(row["status"] in ("given","uncertain","out","reported") and label(row["meaning"])
                and label(row["quote"]) and row["quote"] in record["clauses"][row["source"]]["quote"],
                "事实或边界必须保留直接原话")
        if row["status"] in ("given","out"):
            for ref in (row,*row.get("also",[])):
                unit=record["clauses"][ref["source"]]
                require(not unit.get("trailing_check") and not tentative_quote(unit["quote"],ref["quote"]),
                        "原句含疑问、转述或未定措辞。请保留未决并检查完整上下文")
            excluded.add(topic)
    require(not (settled & (cards["known"].keys()-excluded)),"未定或转述不能记为已定")
    for x in cards["conflicts"]:
        keys(x,"sources reason")
        reference(record,x["sources"])
        require(label(x["reason"]) and len(set(x["sources"]))>=2,"冲突要保留双方依据")
    prompts=set()
    result=[]
    for topic,row in cards["decisions"].items():
        keys(row,"sources angle change question options impact")
        reference(record,row["sources"])
        require(label(topic) and topic not in excluded and topic not in settled,"不要重问已有结论")
        require(all(label(row[x]) for x in ("angle","change","question","impact"))
                and valid_list(row["options"]) and len({short(x) for x in row["options"]})>=2
                and len({short(x) for x in row["options"]})==len(row["options"]),"每个分歧至少有两种不同后果")
        prompt=short(row["question"])
        require(not re.search(r"[？?\r\n]",row["question"].rstrip("？?。 ")),
                "一个决定只展示一问，其他问题另记")
        require(prompt and prompt not in prompts and prompt not in {short(v["meaning"]) for v in cards["known"].values()
                if v["status"]=="given"},"问题重复")
        prompts.add(prompt)
        result.append(dict(id=topic,assumed=True,**row))
    review_gaps=[]
    if any(h["angle"]=="aggregate" for h in record["hypotheses"]) and not (
            "aggregate" in settled or "aggregate" in excluded or any(x["angle"]=="aggregate" for x in result)):
        review_gaps.append("核对单项未完时整笔能否结束。若无整笔状态，说明不适用，别追问用户。")
    linked={v["source"] for v in cards["known"].values()}
    linked.update(q["source"] for v in cards["known"].values() for q in v.get("also",[]))
    linked.update(k for d in result+cards["conflicts"] for k in d["sources"])
    unseen=[k for k in record["clauses"] if k not in linked]
    if unseen:review_gaps.append("这些原句没有关联到已知、冲突或待定项。先读原句核实是否漏掉实际后果。")
    audit={}
    if 'ordinary' in cards:
        import ordinary_review
        a=audit['ordinary']=ordinary_review.review(record,cards)
        if a['unaddressed']:
            review_gaps.append('这些日常结果没有直接对应的决定，先补一条正常办理的例子。')
        if a['shortfall']['missing']>len(a['unaddressed']):
            review_gaps.append('有不同结果共用少数问题。核实是否漏了独立决定，或应合并重复的结果。')
        if a['total']>a['maximum']:
            review_gaps.append('部分决定未进入本批，仍在备选中。')
        if a['unmapped_cues']:
            review_gaps.append('有原话中的动作还没有对应的日常结果。先查原句，不直接追问。')
    return dict(text_hash=record["text_hash"],cards_hash=digest(cards),pending=result,review_gaps=review_gaps,**audit,
                unlinked=unseen,known=cards["known"],conflicts=cards["conflicts"],adopted=False,frozen=False)


def question(card):
    lines=["# 先看这一种情况","",card["change"],"",card["question"],""]
    lines.extend(f"{i}. {x}" for i,x in enumerate(card["options"],1))
    return "\n".join(lines+["","也可以补充其他做法，或先留待以后再定。",""])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("note",type=Path)
    p.add_argument("--origin",choices=["user","contract","exercise"],required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--cards",type=Path)
    args=p.parse_args()
    raw=args.note.read_bytes()
    text=raw.decode("utf-8-sig")
    record=scan(text,args.origin)
    payload={"evidence":record}
    intake=None
    if args.cards:
        cards=json.loads(args.cards.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
        payload["review"]=review(record,cards)
    else:
        # Internal cue on first intake only. It must never override a card or
        # be shown as a decision that a user has actually been asked to make.
        from intake_effect import suggest,stamped,page
        from premises import Budget
        from contrast import sha
        b=Budget()
        hint=suggest(text,record['clauses'],b)
        if hint['signals']:
            hint.update(origin=args.origin,source_sha256=record['text_hash'],scanner=sha(Path(__file__)))
            payload['intake']=stamped(hint,b)
            record['intake']=dict(status=hint['status'],seal=payload['intake']['seal'],
                                  report='intake.json',page='intake.md',internal=True)
            intake=page({},hint)
    args.out.mkdir(parents=True,exist_ok=False)
    (args.out/"source.txt").write_bytes(raw)
    if intake:
        (args.out/'intake.md').write_text(intake,encoding='utf8')
    for key,row in payload.items():
        (args.out/(key+".json")).write_text(json.dumps(row,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    if args.cards and 'ordinary' in payload['review']:
        import ordinary_review
        content=ordinary_review.page(payload['review']['ordinary'],record,cards)
        (args.out/'ordinary.md').write_text(content,encoding='utf8')
    if args.cards and payload["review"]["pending"]:
        (args.out/"next.md").write_text(question(payload["review"]["pending"][0]),encoding="utf8")
    print('已保留',len(record["clauses"]),'段原话。通用检查线索',len(record["hypotheses"]),'条。')
    if intake:
        state=record['intake']['status']
        reason={'hypothesis':'另有一条排期假设，先核实登记和敲定能否分开。',
                'review':'排期原话有待核对，本次不追加问题。',
                'unknown':'排期检查未算完，保留未决。'}[state]
        print(reason+'详见 intake.md。')
        if state=='unknown':return 3
    return 0


if __name__=="__main__":
    try:sys.exit(main())
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as problem:
        print("材料有缺口",problem,file=sys.stderr)
        sys.exit(2)
