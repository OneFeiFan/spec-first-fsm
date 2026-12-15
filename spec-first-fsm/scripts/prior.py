"""Capture a business-only input before building a model. No project access."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def seal(brief):
    return hashlib.sha256(canonical(brief).encode()).hexdigest()


def unique(pairs):
    check(len(dict(pairs)) == len(pairs), "重复的键")
    return dict(pairs)


def text(s):
    return isinstance(s, str) and bool(s.strip())


def validate(b):
    check(isinstance(b, dict) and set(b) == {"name","version","scope","basis","contact","sources",
                                           "questions","predictions"}, "先验记录字段有缺失或多余")
    check(all(text(b[k]) for k in ("name","version","basis")) and b["contact"] in ("unseen","exposed"),
          "请记录业务出处、版本和是否接触实现")
    check(isinstance(b["scope"],dict) and set(b["scope"]) == {"inside","outside"}
          and all(map(text,b["scope"].values())), "需要明确适用边界")
    check(isinstance(b["questions"], list) and all(map(text,b["questions"])), "未决项应逐条记录")
    for name in ("sources","predictions"):
        check(isinstance(b[name],dict) and b[name], "原话与独立预期均不可缺少")
    for k,v in b["sources"].items():
        check(isinstance(v,dict) and k.isidentifier() and {"kind","text"} <= set(v)
              <= {"kind","text","requires","assumed"} and text(v["text"])
              and v["kind"] in ("contract","product","user","domain")
              and type(v.get("assumed",False)) is bool and isinstance(v.get("requires",[]),list)
              and all(map(text,v.get("requires",[]))), f"{k} 的业务原句不完整")
    for k,p in b["predictions"].items():
        check(isinstance(p,dict) and k.isidentifier() and set(p)=={"source","require","expect","challenge"}
              and all(map(text,p.values())) and p["source"] in b["sources"]
              and p["require"] in b["sources"][p["source"]].get("requires",[]), f"{k} 需要上游原句、预期和反驳场景")
    need={(k,v) for k,s in b["sources"].items() for v in s.get("requires",[])}
    got={(p["source"],p["require"]) for p in b["predictions"].values()}
    check(need==got,"有声明的义务尚未写下独立预期")


def verify(snapshot, m):
    check(isinstance(snapshot,dict) and set(snapshot)=={"brief","seal"}
          and seal(snapshot["brief"])==snapshot["seal"], "先验记录与摘要不符")
    b=snapshot["brief"]
    validate(b)
    errors=[]
    for k in ("name","version","scope","sources","questions"):
        if canonical(b[k])!=canonical(m[k]):
            errors.append(f"模型的 {k} 与先验记录不同，保留原记录并另立修订")
    if b["contact"]!="unseen":
        errors.append("已接触实现，请另取独立业务依据，当前仅作条件分析")
    if set(b["predictions"])!=set(m["goals"]):
        errors.append("先验预期与目标编号不一一对应")
    for k,p in b["predictions"].items():
        if k in m["goals"]:
            g=m["goals"][k]
            strength={"recover":"possible","progress":g.get("require")}.get(g["kind"],g["kind"])
            if p["source"] not in g["from"] or p["require"]!=strength:
                errors.append(f"{k} 来源或要求与原始预期不同")
    return errors


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("brief",type=Path)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    b=json.loads(a.brief.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    validate(b)
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/"prior.json").write_text(json.dumps(dict(brief=b,seal=seal(b)),indent=2,
                                               ensure_ascii=False)+"\n",encoding="utf-8")
    print("记录业务原句与预期，尚未冻结规范",seal(b)[:12])


if __name__=="__main__":
    try:
        main()
    except (TypeError,ValueError,KeyError,OSError,RecursionError) as err:
        print(err,file=sys.stderr)
        sys.exit(2)
