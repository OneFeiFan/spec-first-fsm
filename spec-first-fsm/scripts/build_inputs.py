"""Capture esbuild input/output relationships offline. Never run a build or a test."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require as check


def inside(root, name):
    check(core.label(name) and not PureWindowsPath(name).anchor and ":" not in name
          and "\\" not in name and str(PurePosixPath(name)) == name
          and not {".", "..", ".git", ".ssh"}.intersection(PurePosixPath(name).parts)
          and not any(part.lower().startswith(".env") for part in PurePosixPath(name).parts),
          "依赖不是可用的项目内路径")
    p = (root / name).resolve()
    check(root in p.parents, "依赖超出项目目录")
    return p


def fingerprint(root, name):
    p = inside(root, name)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def capture(meta, root, builder, basis):
    check(core.label(builder), "缺少构建方式和版本")
    inputs, outputs = meta["inputs"], meta["outputs"]
    check(inputs and outputs and not (inputs.keys() & outputs.keys()), "需要输入和独立输出")
    entries = defaultdict(list)
    records = {}
    for group, table in [("inputs", inputs), ("outputs", outputs)]:
        for key, node in table.items():
            issues, edges = [], []
            value = None
            try:
                path = inside(root, key)
                if path.is_file() and path.stat().st_size == node["bytes"]:
                    value = fingerprint(root, key)
            except ValueError:
                pass
            if value is None:
                issues.append("文件缺失、大小不符或路径不可用")
            if not isinstance(node.get("imports"), list):
                issues.append("缺少引用信息")
            else:
                for ref in node["imports"]:
                    dep = ref.get("path")
                    if ref.get("external") or dep not in table:
                        issues.append("外部或未解析的引用 "+str(dep))
                    else:
                        edges.append(dep)
            if group == "outputs":
                if "entryPoint" in node:
                    entries[node["entryPoint"]].append(key)
                if "cssBundle" in node:
                    edges.append(node["cssBundle"])
                    if node["cssBundle"] not in outputs:
                        issues.append("缺少样式产物")
                if not isinstance(node.get("inputs"), dict):
                    issues.append("缺少产物来源")
                else:
                    edges.extend(node["inputs"])
                    if set(node["inputs"]) - set(inputs):
                        issues.append("缺少产物的输入记录")
            records[key] = dict(group=group, sha256=value, shape=core.digest(node),
                                edges=sorted(set(edges)), issues=issues)
    check(entries, "找不到可追溯入口")
    graph = dict(format=1, builder=builder, basis=basis, meta=core.digest(meta),
                 tool=fingerprint(Path(__file__).resolve().parent, "build_inputs.py"),
                 entries={k:sorted(v) for k,v in entries.items()}, files=records)
    graph["seal"] = core.digest(graph)
    return graph


def validate(graph):
    check(graph["format"] == 1 and graph["seal"] == core.digest(
        {k:v for k,v in graph.items() if k!="seal"}), "依赖快照摘要错误")
    check(graph["tool"] == fingerprint(Path(__file__).resolve().parent, "build_inputs.py"),
          "依赖解析器变化，需要核对快照")


def trace(graph, entries, files):
    """Bind just the reachable build inputs, related chunks, and outputs to a check."""
    gaps = []
    if not entries:
        gaps.append("未映射到构建入口")
    if not core.label(graph["basis"]):
        gaps.append("未确认构建与源码同版及隐式依赖范围")
    todo = []
    for name in entries:
        outputs = graph["entries"].get(name)
        if not outputs or graph["files"].get(name, {}).get("group") != "inputs":
            gaps.append("缺少构建入口 "+name)
        else:
            todo.extend([name, *outputs])
    closure = {}
    while todo:
        path = todo.pop()
        if path in closure:
            continue
        row = graph["files"].get(path)
        if not row:
            gaps.append("未收录 "+path)
            continue
        closure[path] = row
        gaps.extend(path+" · "+msg for msg in row["issues"])
        todo.extend(row["edges"])
    names = sorted(closure)
    live = files([k for k in names if closure[k]["sha256"]])
    for name in names:
        if not live.get(name) or live[name] != closure[name]["sha256"]:
            gaps.append("与构建快照不一致 "+name)
    key = dict(files=closure, current=live, entries=entries, builder=graph["builder"],
               basis=graph["basis"], tool=graph["tool"])
    return dict(files=names, missing=sorted(set(gaps)), digest=core.digest(key))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("metafile", type=Path)
    parser.add_argument("--builder", required=True)
    parser.add_argument("--basis", default="", help="同版来源及构建图未收录的输入如何覆盖。缺省只报告缺口")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    graph = capture(json.loads(args.metafile.read_text(encoding="utf-8-sig"),
                               object_pairs_hook=core.unique), args.root.resolve(), args.builder, args.basis)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(graph, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("entries", len(graph["entries"]), "files", len(graph["files"]),
          "unresolved", sum(bool(row["issues"]) for row in graph["files"].values()))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as err:
        sys.exit(f"依赖记录无效。{err}")
