"""Same-input explicit and Z3 comparison. A bounded query never produces a specification lock."""
import argparse
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
now=time.perf_counter


def module(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+".py"))
    mod=importlib.util.module_from_spec(spec)
    sys.modules[name]=mod
    spec.loader.exec_module(mod)
    return mod


def unique(pairs):
    if len(pairs)!=len(dict(pairs)):
        raise ValueError("duplicate JSON key")
    return dict(pairs)


def load(path):
    data=path.read_bytes()
    return json.loads(data.decode("utf-8-sig"),object_pairs_hook=unique),hashlib.sha256(data).hexdigest()


def save(path,data):
    with path.open("x",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.write("\n")


def mem(pid):
    """Current and peak working set in MiB on Windows. Other hosts leave this metric null."""
    if os.name!="nt": return None,None
    k=ctypes.WinDLL("kernel32")
    k.OpenProcess.restype=ctypes.c_void_p
    h=k.OpenProcess(0x410,False,pid)
    if not h: return None,None
    try:
        class Counters(ctypes.Structure):
            _fields_=[("cb",ctypes.c_uint32),("faults",ctypes.c_uint32)]+[
                ("v"+str(i),ctypes.c_size_t) for i in range(8)]
        v=Counters()
        v.cb=ctypes.sizeof(v)
        if not ctypes.WinDLL("psapi").GetProcessMemoryInfo(ctypes.c_void_p(h),ctypes.byref(v),v.cb):
            return None,None
        return round(v.v1/1048576,2),round(v.v0/1048576,2)
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


class Limit(Exception):
    pass


class Limits:
    def __init__(self,a):
        self.start=now()
        self.end=self.start+a.ms/1000
        self.cap=a.states
        self.split=None
        self.calls=0
        self.check_s=0
        self.stats={}
        self.ticks=0

    def built(self):
        self.split=now()
        self.guard()

    def guard(self):
        if now()>=self.end: raise Limit("time")

    def tick(self):
        self.ticks+=1
        if not self.ticks%512:
            self.guard()

    def check(self,solver,z):
        self.guard()
        solver.set(timeout=max(1,int((self.end-now())*1000)))
        self.calls+=1
        t=now()
        value=solver.check()
        self.check_s+=now()-t
        if value==z.unknown: raise Limit("z3 "+solver.reason_unknown())
        self.guard()
        return value==z.sat

    def stop(self,msg):
        raise Limit(msg)


def worker(a):
    start=now()
    m,mhash=load(a.model)
    q,qhash=load(a.query)
    dag=m.get("schema")=="completion-dag-1"
    adapter=module("completion_dag" if dag else "bounded_fsm")
    z=None
    if a.engine=="z3":
        import z3 as z
    limits=Limits(a)
    try:
        result=adapter.solve(m,q,a.engine,limits,z)
        limits.guard()
    except Limit as error:
        result={"verdict":"UNKNOWN","reason":str(error),"metrics":limits.stats}
    end=now()
    if result["verdict"]=="SAT":
        adapter.replay(m,q,result)
        result["replayed"]=True
    result.update(engine=a.engine,model_sha256=mhash,query_sha256=qhash,
                  python=sys.version.split()[0],z3=z.get_version_string() if z else None,
                  setup_ms=round((limits.start-start)*1000,3),
                  analysis_ms=round((end-limits.start)*1000,3),
                  first_build_ms=round(((limits.split or end)-limits.start)*1000,3),
                  z3_check_ms=round(limits.check_s*1000,3) if z else None,
                  checks=limits.calls if z else None,
                  replay_ms=round((now()-end)*1000,3) if result.get("replayed") else None,
                  peak_mib=mem(os.getpid())[1])
    save(a.out,result)


def interpreter():
    local=Path.home()/".codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe"
    if importlib.util.find_spec("z3") is None and local.is_file():
        return str(local)
    return sys.executable


def launch(a,engine,exe):
    p=a.out/(engine+".json")
    t=now()
    cmd=[exe,"-I","-B","-X","utf8",str(Path(__file__).resolve()),str(a.model),str(a.query),
         "--out",str(p),"--worker","--engine",engine,"--ms",str(a.ms),"--states",str(a.states)]
    child=subprocess.Popen(cmd,stderr=subprocess.PIPE,stdout=subprocess.DEVNULL,encoding="utf-8")
    reason=None
    while child.poll() is None:
        current,peak=mem(child.pid)
        if current and current>a.memory:
            reason="memory"
        elif now()-t>a.ms/1000+6:
            reason="wall"
        if reason:
            child.kill()
            break
        time.sleep(0.01)
    _,err=child.communicate()
    elapsed=round((now()-t)*1000,2)
    if reason:
        return dict(engine=engine,verdict="UNKNOWN",reason=reason,peak_mib=peak,wall_ms=elapsed)
    if child.returncode:
        raise ValueError(err.strip()[-1400:] or f"{engine}: process exit {child.returncode}")
    result,_=load(p)
    result.pop("witness",None)
    result.update(wall_ms=elapsed)
    return result


def render(a,m,q,status,results):
    dag=m.get("schema")=="completion-dag-1"
    labels={"agree":"两方的判定和最短步数一致","DIFFER":"两方结果不一致，需要复核",
            "incomplete":"仅有一方得出结论，不能声称两方一致","unknown":"预算或前提不足，结论未定",
            "single":"只有一方给出判定，未作完整双边比较"}
    lines=["# 同一输入下的求解记录","",labels[status],"",
           "完整依赖图。查询指定终点是否能在缺少指定前置任务的情况下完成。" if dag else
           f"从初态开始，只检查声明的候选关系，最多 {q['depth']} 步。未验证完整规范。",
           "","SAT 表示找到了查询描述的情形。UNSAT 只排除本次范围内的情形。UNKNOWN 保留为未决。",""]
    if not dag:
        if m["questions"] or any(v.get("assumed") for v in m["sources"].values()):
            lines+=["存在假设或待决事项，结果仅供条件推演。",""]
        if q["kind"]=="goal":
            goal=m["goals"][q["id"]]
            text={"reach":"寻找达到目标的路径。","avoid":"寻找可达的禁止状态。",
                  "forbid":"寻找被禁止的成功请求。","window":"寻找窗口违规前缀或结尾。",
                  "deadline":"寻找超时前缀。无后继停滞或零时循环需在完整进度检查中另查。"}
            lines.extend([q["id"]+"　"+text[goal["kind"]],""])
    for r in results:
        name=r["engine"]
        lines.extend(["## "+name+" · "+r["verdict"],"",
                      f"分析 {r.get('analysis_ms','—')} ms，进程总耗时 {r['wall_ms']} ms，峰值工作集 {r.get('peak_mib') or '—'} MiB。",""])
        if r.get("reason"): lines.append("限制　"+r["reason"])
        if r.get("metrics",{}).get("inductive"):
            lines.append("另有归纳证明。初态未违反，所有允许步骤都不能增加这项计数差。")
        if r["verdict"]!="SAT":continue
        w=load(a.out/(name+".json"))[0]["witness"]
        lines.append(f"最短见证 {r['length']} 步，已回放。详见 [{name}.json]({name}.json)。")
        if dag:
            lines.append("最后几步　"+" → ".join(w[-4:]))
        else:
            state=w["initial"]
            for i,e in enumerate(w["steps"][:16]):
                changed={k:v for k,v in e["after"].items() if v!=state[k]}
                detail=json.dumps([e["context"],changed],ensure_ascii=False)
                when="，累计 "+str(e["elapsed"]) if "elapsed" in e else ""
                lines.append(f"- {i+1}. {e['op']} · {e['decision']}　输入及变更 {detail}{when}")
                state=e["after"]
        lines.append("")
    return "\n".join(lines)+"\n"


def run(a):
    m,mh=load(a.model)
    q,qh=load(a.query)
    a.out.mkdir(parents=True,exist_ok=False)
    engines=[a.engine]
    if a.engine=="both":
        engines=["explicit","z3"]
        if a.reverse: engines.reverse()
    if a.engine=="auto":
        # No performance claim follows from this dispatch heuristic.
        if m.get("schema")=="completion-dag-1":
            engines=["explicit"]
        else:
            import math
            size=math.prod(len(v) for v in m["state"].values())
            large=size>10**9 or (q.get("depth",0)>=8 and size>10**7)
            engines=["z3","explicit"] if large and len(m["operations"])>12 else ["explicit","z3"]
        if importlib.util.find_spec("z3") is None and interpreter()==sys.executable:
            engines=["explicit"]
    results=[]
    exe=interpreter()
    for engine in engines:
        r=launch(a,engine,exe)
        if (r.get("model_sha256",mh),r.get("query_sha256",qh))!=(mh,qh):
            raise ValueError("input changed during comparison")
        results.append(r)
        print(engine,r["verdict"],"length",r.get("length"),"analysis",r.get("analysis_ms"),
              "ms wall",r["wall_ms"],"ms peak",r.get("peak_mib"),"MiB",r.get("reason",""),flush=True)
        if a.engine=="auto" and r["verdict"]!="UNKNOWN": break
    complete=[r for r in results if r["verdict"]!="UNKNOWN"]
    if len(complete)==2:
        status="agree" if len({(r["verdict"],r.get("length"),r["scope"]) for r in complete})==1 else "DIFFER"
    elif not complete: status="unknown"
    else: status="incomplete" if a.engine=="both" else "single"
    save(a.out/"summary.json",dict(status=status,model_sha256=mh,query_sha256=qh,
         budget_ms=a.ms,state_cap=a.states,memory_mib=a.memory,results=results))
    (a.out/"report.md").write_text(render(a,m,q,status,results),encoding="utf-8")
    return 1 if status=="DIFFER" else 3 if status in ("unknown","incomplete") else 0


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("model",type=Path)
    p.add_argument("query",type=Path)
    p.add_argument("--engine",choices=["explicit","z3","both","auto"],default="both")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--ms",type=int,default=15000)
    p.add_argument("--states",type=int,default=30000)
    p.add_argument("--memory",type=int,default=512,help="Windows child working set cap in MiB")
    p.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    p.add_argument("--reverse",action="store_true",help="Z3 first in a paired run")
    a=p.parse_args()
    if min(a.ms,a.states,a.memory)<1: p.error("budgets must be positive")
    if a.worker:
        if a.engine not in ("explicit","z3"):p.error("select one worker")
        worker(a)
        return 0
    return run(a)


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,TypeError,KeyError,IndexError,ImportError,AttributeError,OSError,RecursionError) as e:
        print("输入、环境或后端错误",e,file=sys.stderr)
        sys.exit(2)
