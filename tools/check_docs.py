"""Offline checks for relative documentation links and archived summaries. Never runs a solver."""
from pathlib import Path
import hashlib
import json
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "docs/records"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def check_links():
    files = list(ROOT.glob("*.md"))
    files.extend((ROOT / "docs").rglob("*.md"))
    files.extend((ROOT / "spec-first-fsm").rglob("*.md"))
    links = 0
    for f in files:
        for hit in re.finditer(r"\]\(([^)\s]+)\)", f.read_text(encoding="utf-8")):
            href = urlsplit(hit[1])
            if href.scheme in ("http", "https", "mailto") or not href.path:
                continue
            target = (f.parent / unquote(href.path)).resolve()
            if href.scheme or href.netloc or not target.is_relative_to(ROOT) or not target.exists():
                raise ValueError(f"{f.relative_to(ROOT)} 中的本地链接无效 {hit[1]}")
            links += 1
    print(f"{len(files)} 份 Markdown，{links} 个本地链接")


def check_records():
    data = load(RECORDS / "warehouse-result.json")
    seal = data.pop("seal")
    if seal != digest(data):
        raise ValueError("拣货记录内容已变化")
    model = load(ROOT / "spec-first-fsm/assets/premises/warehouse.json")
    if data["input"] != digest(model):
        raise ValueError("当前样例和留存推演输入不同，请同步修订入门说明")
    sizes = [r["observed"]["consistent_worlds"] for r in load(RECORDS / "warehouse-branches.json")["rows"]]
    if sizes != [3, 1, 2] or data["queries"][0]["steps"] != ["pick", "load"]:
        raise ValueError("拣货例子的候选数或最短步骤改变")
    scores = load(RECORDS / "scores.json")
    for side, total in scores["descriptive_totals"].items():
        for key, expected in total.items():
            if sum(row[side][key] for row in scores["batches"].values()) != expected:
                raise ValueError(f"评分合计不符 {side} {key}")
    load(RECORDS / "slices.json")
    print("拣货输入和记录摘要、评分合计、切片 JSON 格式通过")


if __name__ == "__main__":
    try:
        check_links()
        check_records()
    except (ValueError, OSError, IndexError, KeyError, TypeError) as error:
        sys.exit(str(error))
