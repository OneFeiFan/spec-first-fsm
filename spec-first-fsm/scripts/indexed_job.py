"""Deterministic, finite operator workload inspired by the public Indexed Job contract."""
import argparse
import json
from pathlib import Path


def make(n,broken):
    if not 1<=n<=256: raise ValueError("1..256 indices")
    ids=[f"i{k}" for k in range(n)]
    fields={k:["idle","active","twin","ok","first","settled"] for k in ids}
    fields.update(total=list(range(n+2)),retried=[False,True])
    op={}
    def add(name,guard,writes,post,basis):
        op[name]=[{"id":"Y"+name,"from":[basis,"R1"],"when":guard,"decision":"allow",
                   "writes":writes,"post":post},
                  {"id":"N"+name,"from":["S4",basis],"when":["not",guard],"decision":"deny"}]
    for j,k in enumerate(ids):
        def at(phase):
            return ["eq","$"+k,phase]
        def put(phase):
            return ["eq","^"+k,phase]
        increment=["eq","^total",["add","$total",1]]
        add("start"+k,at("idle"),[k],put("active"),"S1")
        add("retry"+k,["and",at("active"),["not","$retried"]],[k,"retried"],
            ["and",put("twin"),"^retried"],"S2")
        add("complete"+k,at("active"),[k,"total"],["and",put("ok"),increment],"S3")
        add("first"+k,at("twin"),[k,"total"],["and",put("first"),increment],"S3")
        count_again=broken and j==n-1
        add("second"+k,at("first"),[k,"total"] if count_again else [k],
            ["and",put("settled"),increment] if count_again else put("settled"),"S3")
    distinct=["count",*[["one_of","$"+k,"ok","first","settled"] for k in ids]]
    return dict(name=f"索引任务 · {n} · "+("重复计数候选" if broken else "按索引计数"),version="1",
        scope=dict(inside="一个批次，任一索引可重试，整批至多一次重试。只考虑第一次与第二次回报的先后。",
                   outside="实际调度器、启动时间、回滚、第三次尝试、失败阈值、控制器实现。"),
        sources={
          "S1":{"kind":"contract","text":"独立教学模型。所有索引未开始，计数为零。每个索引可启动一个任务。"},
          "S2":{"kind":"contract","text":"允许在一个活动索引上启动第二个副本。每批只有一次这种机会。"},
          "S3":{"kind":"contract","text":"没有重复的索引或第一个成功回报会使总数加一。"+
             ("最后一个索引的第二个回报也被计入总数。这是人为插入的故障。" if broken else "同一索引后来的回报仅结束副本。")},
          "S4":{"kind":"contract","text":"其余请求拒绝。总数不能超过已经成功的不同索引数。","requires":["avoid"]}},
        state=fields,context={},initial={"from":["S1","S2"],"test":["and",["eq","$total",0],["not","$retried"],
            *[["eq","$"+k,"idle"] for k in ids]]},
        relations={"R1":{"from":["S1","S2","S3"],"meaning":"索引分别维护进度，共用一个重试机会和全局汇总。","vars":list(fields)}},
        invariants={},operations=op,goals={"G1":{"from":["S4"],"kind":"avoid","target":["gt","$total",distinct]}},
        questions=[],finite_reason="每个索引六个离散阶段，总计数保留一次错误多计的可能性，重试机会只有一个。")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("n",type=int)
    p.add_argument("--fault",action="store_true")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(make(a.n,a.fault),f,ensure_ascii=False,separators=(",",":"))
        f.write("\n")


if __name__=="__main__": main()
