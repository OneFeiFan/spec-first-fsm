"""Estimate the size of a specification without enumerating a single state."""
import argparse
import json
import math
from pathlib import Path
import sys


def unique(pairs):
    if len(dict(pairs))!=len(pairs):
        raise ValueError("JSON 键重复")
    return dict(pairs)


def product(dom):
    if not isinstance(dom,dict) or not all(isinstance(v,list) and v for v in dom.values()):
        raise ValueError("变量的值域须为非空数组")
    return math.prod(map(len,dom.values()))


def orders(plans):
    # The exact count is useful in practical windows. Avoid constructing enormous factorials.
    total=counted=0
    count=1
    for plan in plans.values():
        if not isinstance(plan,list) or not plan:
            raise ValueError("参与者需要非空计划")
        total+=len(plan)
        if total>4096:
            return dict(steps=sum(len(p) for p in plans.values()),orders=None)
        count*=math.comb(total,counted)
        counted=total
    return dict(steps=total,orders=count if count.bit_length()<12000 else None)


def scope(m,budget):
    states=product(m["state"])
    ctx=product(m["context"])
    actions=m["operations"]
    if not actions:
        raise ValueError("缺操作")
    request=states*ctx*len(actions)
    rules=sum(len(rs) for rs in actions.values())
    indexed=0
    widths={}
    for op,rs in actions.items():
        for r in rs:
            if r["decision"]=="allow":
                width=math.prod(len(m["state"][k]) for k in r["writes"])
                widths[r["id"]]=width
                indexed+=width*states*ctx
    warnings=[]
    if request>budget:
        warnings.append("原始请求组合已超过本预算，先分片。")
    elif indexed>budget or states*ctx*rules>budget:
        warnings.append("上界超过预算。实际开销还取决于不变量和分支命中，优先复核写集。")
    return dict(raw_states=states,contexts=ctx,raw_requests=request,guard_checks_upper=states*ctx*rules,
                indexed_candidates_upper=indexed,largest_write_sets=sorted(widths.items(),key=lambda x:-x[1])[:4],
                warnings=warnings)


def estimate(m,budget):
    result=scope(m,budget)
    result["plans"]={}
    result["local"]={}
    for name,g in m["goals"].items():
        if g["kind"] in ("serial","window"):
            result["plans"][name]=orders(g["plans"])
        if g["kind"]=="projection":
            result["local"][name]=scope(g["local"],budget)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("model",type=Path)
    p.add_argument("--budget",type=int,default=2_000_000)
    p.add_argument("--json",action="store_true")
    args=p.parse_args()
    if args.budget<1:
        raise ValueError("预算须为正数")
    m=json.loads(args.model.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    d=estimate(m,args.budget)
    if args.json:
        print(json.dumps(d,ensure_ascii=False))
        return
    print("只估算完整域，未求解。请求与候选均按不变量过滤前的上界计算。")
    print("候选状态",d["raw_states"],"上下文",d["contexts"],"请求组合",d["raw_requests"],
          "按写集索引的后继候选上界",d["indexed_candidates_upper"])
    for k,n in d["largest_write_sets"]:
        print(k,"每次至多检查",n,"个后继")
    for k,v in d["plans"].items():
        print(k,"步骤",v["steps"],"每个起点的排列数，不含不确定结果",v["orders"] or "过大，略")
    for k,v in d["local"].items():
        print(k,"单片另有候选状态",v["raw_states"],"请求组合",v["raw_requests"])
        for warning in v["warnings"]:
            print(k,warning)
    for warning in d["warnings"]:
        print(warning)


if __name__=="__main__":
    try:
        main()
    except (KeyError,TypeError,ValueError,OSError,AttributeError,RecursionError) as e:
        print("输入错误",e,file=sys.stderr)
        sys.exit(2)
