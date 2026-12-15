"""Turn a short note into a clearly marked, editable hypothesis, never an approved rule."""
import argparse
import json
from pathlib import Path
import re
import sys

ASSETS=Path(__file__).resolve().parent.parent/"assets"/"discovery"
FRAMES={
 "produce":("制造|制作|加工|合成|生产|打造","制造及交付"),
 "reserve":("预约|预订|抢订|占座|订座|锁座","预约及兑现"),
 "review":("审批|审核|批准|发布|审稿|核准","审批及发布")
}


def boundary_cases(raw):
    """Suggestions only. Never add facts, permissions or inferred limits to the model."""
    cases=[]
    def add(kind,match,changes,observe):
        cases.append(dict(kind=kind,quote=match.group(0),start=match.start(),end=match.end(),
                          vary=changes,observe=observe,assumed=True))
    for m in re.finditer(r"(?:人数上限|上限|限制为|限额|限|最多|仅限)\s*(?:是|为|设为|[：:])?\s*"
                         r"([0-9]{1,8})\s*(人|位|席|个名额|个座位|件|份)",raw):
        limit=int(m[1])
        add("count",m,[x for x in (limit-1,limit,limit+1) if x>=0],
            "分别改变已获批、持有资格、已就位的人数或件数。确认单位、否定词和真正占用的那一项。")
    for kind,pat,changes,observe in [
        ("queue","候补|递补|等位|排队",["空位刚出现","已叫号未确认","确认后","无人回应"],
         "让一位新来者在每个时点提出请求。比较最终拿到资格的人、原队列和已送出的承诺。"),
        ("channel","座位码|二维码|扫码|定向邀请|分享链接",["本人","被指定的人","收到转发的另一人"],
         "固定入口与定向邀请分开，保持其他条件相同，核对实际授权。"),
        ("deadline","截止|到期|过期|超时",["边界前","恰好相等","边界后"],
         "把申请、同意、实际生效分开。只有明确计时单位及调度条件后才能作时限推演。"),
        ("recovery","存档|旧快照|重启|恢复|断线|崩溃|重连",["转移前保存","转移后保存","已生效但未收到确认","旧请求重送"],
         "把旧持有人、独立确认、恢复后的显示和实际收件人分开。另查无人能领取或领错人。"),
        ("identity","重新加入|转交|转让|撤销|移除",["变动前发起","失去资格期间送达","重新获得资格后送达"],
         "同一人重新获得资格时，原来的请求是否仍有权生效？")]:
        m=re.search(pat,raw)
        if m:add(kind,m,changes,observe)
    return cases


def seed(raw,frame,origin):
    if not raw.strip():raise ValueError("需要原话")
    hits=[k for k,(pattern,label) in FRAMES.items() if re.search(pattern,raw)]
    if not frame:frame=hits[0] if len(hits)==1 else "custom"
    note=["# 从原句到可核对的草案","","## 原话","",*("> "+line for line in raw.splitlines()),"",
          "## 最先核对的范围","",
          "以下均是待核对的推演线索。一个关键词只能帮助选例子，无法证明整套规则已经成立。",""]
    if frame=="custom":
        note+=["这段话没有唯一适用的现成流程。请由助手按原话重建阶段、事件和候选结果。不要把多个功能拼成一个固定模板。",""]
        draft=None
    else:
        draft=json.loads((ASSETS/(("craft" if frame=="produce" else frame)+".json")).read_text(encoding="utf8"))
        draft["sources"]["S"]=dict(kind=origin,text=raw)
        if frame=="produce":
            draft["sources"]["P"]["text"]="假设开工扣一份材料，有空位时发一件成品。额外考察能否暂存、取消及重复交付。"
        draft["sources"]["P"]["text"]+=" 阶段、常规路径、边界与所有候选集都是推演提议，需对照原句。"
        # No initial claim of a known outcome, even if an earlier example had a similar phrase.
        for row in draft["rules"]+draft["obligations"]:row["source"]="P"
        # When searching for hidden problems, try removing the example's assumed safety controls.
        draft["obligations"]=[r for r in draft["obligations"] if r["kind"]!="once"]
        draft["name"]=FRAMES[frame][1]+" · 待核对"
        note+=["暂用「"+FRAMES[frame][1]+"」作起点。先修改不贴合原话的假设，再交给求解器。",""]
    note+=["把“谁做了什么”与“之后谁得到什么”分开。对每段已明确的结果保留出处。接着逐一尝试以下改变，只保留业务上可能成立的情形。",""]
    probes=[
      ("交接","交付|完成|领取|收到|签到|发布|发送","完成前最后一步失败，谁还持有原来的东西？完成后通知又到一次，会再交一次吗？"),
      ("争用","玩家|用户|读者|多人|抢|库存|名额|工位|座位|房间","另一个人恰好先拿走最后一份资源。原来的人还能继续吗？"),
      ("晚到","过期|到期|超时|取消|撤销|没来|重试|重发","撤销或超时先发生，之前的成功消息后来才到。还算原来那一笔吗？"),
      ("版本","修改|编辑|审批|审核|批准|发布","同意之后内容被换了，批准的是旧内容还是现在要交付的内容？"),
      ("恢复","存档|重启|断线|离线|崩溃|重连","状态已经保存，对方却没收到确认。恢复后第一步该看哪份记录？")]
    picked=0
    for title,pat,prompt in probes:
        match=re.search(pat,raw)
        if match:
            note+=["- 原话提到「"+match.group(0)+"」。"+prompt]
            picked+=1
    if not picked:note+=["- 同一请求再来一次，结果会变吗？","- 在完成前中断，之前做过的事需要保留吗？"]
    note+=["","这些线索供助手建模使用。对外先问能让结果产生差异的一件事。"]
    return draft,"\n".join(note)+"\n"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("note",type=Path)
    p.add_argument("--frame",choices=[*FRAMES,"custom"])
    p.add_argument("--origin",choices=["user","contract"],required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    raw=a.note.read_text(encoding="utf-8-sig")
    draft,note=seed(raw,a.frame,a.origin)
    cases=boundary_cases(raw)
    if cases:
        note+="\n## 还要加入模型的对照情形（仅供筛选）\n\n"
        for row in cases:
            note+="表述「"+row["quote"]+"」可试 "+ "、".join(map(str,row["vary"]))+"。"+row["observe"]+"\n\n"
        note+="先核实提议适用，再用完整模型分别记录实际后果。多人或重启场景不能只看单人的阶段表。\n"
    a.out.mkdir(exist_ok=False,parents=True)
    (a.out/"source.txt").write_bytes(a.note.read_bytes())
    (a.out/"clues.md").write_text(note,encoding="utf8")
    if cases:
        (a.out/"probes.json").write_text(json.dumps(cases,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    if draft:
        (a.out/"draft.json").write_text(json.dumps(draft,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("draft" if draft else "custom",a.out)


if __name__=="__main__":
    try:main()
    except (ValueError,OSError,KeyError) as err:
        print("输入错误",err,file=sys.stderr)
        sys.exit(2)
