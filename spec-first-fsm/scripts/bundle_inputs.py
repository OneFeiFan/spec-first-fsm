"""Import source-bound records from Vite/Rollup or a generic local bundler."""
import argparse, json, re, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_inputs as base
import spec_only as core
from spec_only import require

HERE=Path(__file__).resolve().parent
def adapter():
    return base.fingerprint(HERE,"bundle_inputs.py")

def capture(record,root,basis):
    core.keys(record,"format builder generator inputs outputs issues")
    require(record['format']==1 and core.label(record['generator']) and
        isinstance(record["issues"],list) and all(map(core.label,record["issues"])),"需要构建器、采集器标识和缺口列表")
    data={"inputs":{},"outputs":{}}
    issues={}
    for group,table in data.items():
        require(isinstance(record[group],dict) and record[group],"缺少输入或输出表")
        for name,row in record[group].items():
            core.keys(row,"sha256 imports"+(" inputs" if group=="outputs" else ""),"entry" if group=="outputs" else "")
            path=base.inside(root,name)
            require(isinstance(row["imports"],list) and all(map(core.label,row["imports"])),"引用列表无效")
            need=issues[name]=list(record["issues"])
            if not (isinstance(row["sha256"],str) and re.fullmatch("[0-9a-f]{64}",row["sha256"])
                    and base.fingerprint(root,name)==row["sha256"]):
                need.append("与构建当时的字节摘要不符")
            node=table[name]=dict(bytes=path.stat().st_size if path.is_file() else -1,
                 imports=[dict(path=k) for k in sorted(set(row["imports"]))],original=row["sha256"])
            if group=="outputs":
                require(isinstance(row["inputs"],list) and all(map(core.label,row["inputs"])),"缺少产物来源")
                node["inputs"]=dict.fromkeys(row["inputs"])
                if not node["inputs"]:need.append("产物来源为空")
                if row.get("entry"):
                    node["entryPoint"]=row["entry"]
                    if row["entry"] not in record["inputs"]:need.append("入口源文件未收录")
    graph=base.capture(data,root,record["builder"]+" / "+record["generator"]+" / "+adapter(),basis)
    for name,why in issues.items():graph["files"][name]["issues"].extend(why)
    graph.update(adapter=adapter(),record=core.digest(record))
    del graph['seal']
    graph["seal"]=core.digest(graph)
    return graph

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("record",type=Path)
    p.add_argument("--basis",default="")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    try:
        graph=capture(json.loads(a.record.read_bytes(),object_pairs_hook=core.unique),a.root.resolve(),a.basis)
        with a.out.open("x",encoding="utf8") as f:json.dump(graph,f,ensure_ascii=False,indent=2)
        print(len(graph['entries']),"entries",len(graph["files"]),"files")
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as e:sys.exit("依赖记录无效。"+str(e))
