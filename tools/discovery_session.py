"""Prepare a private single-requirement review. No network, LLM or business code access."""
import argparse
from io import BytesIO
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "spec-first-fsm" / "scripts"))
from blind_discovery import FIELDS, digest, index, read, require, string, write
from forecast_panel import aggregate

VERSIONS = {
    "original": "240fcee086ff13c9089e39d0117f34b5dae55da1",
    "research": "0290abc5faa561816e90242b8397352e961a15d5",
}
PANEL = ("Q-1", "Q-2", "Q-3")
SOURCE = "sealed/Q/source.json"
DRAFT = "attempts/A/first.json"
PROTECTION = "primary/Q.json"
BEFORE = [f"panel/{name}/before.json" for name in PANEL]
MATCHES = [f"panel/{name}/matches.json" for name in PANEL]


def instructions(folder, name, template, **extra):
    raw = read(ROOT / "docs/research/trial-prompts.json")[template]["template"]
    args = dict(study=folder.as_posix(), group="Q", g="Q", draft="A", **extra)
    text = re.sub(r"\{([a-z]+)\}", lambda m: args[m[1]], raw)
    with (folder / "tasks" / (name + ".txt")).open("x", encoding="utf8") as f:
        print(text, file=f)


def fingerprint(folder, paths):
    return {p: digest(read(folder / p)) for p in paths}


def check(folder, stage):
    sealed = read(folder / f"{stage}.json")
    require(sealed == fingerprint(folder, sealed), f"{stage} 封存后的材料有变化，不能沿用")


def start(folder, text):
    require(string(text), "原话不能为空")
    folder.mkdir(parents=True)
    for name in ("tasks", "primary", "sealed/Q", "attempts/A", "attempts/B"):
        (folder / name).mkdir(parents=True)
    for name in PANEL:
        (folder / "panel" / name).mkdir(parents=True)
    for slot, commit in VERSIONS.items():
        archive = subprocess.check_output(
            ["git", "archive", "--format=zip", commit, "spec-first-fsm"], cwd=ROOT)
        with ZipFile(BytesIO(archive)) as files:
            files.extractall(folder / "frozen" / slot)
    write(folder / SOURCE, [{"id": "Q", "text": text.strip()}])
    write(folder / "source-seal.json", fingerprint(folder, [SOURCE]))
    instructions(folder, "1-draft", "trial", slot="original", run="A")
    for n in ("1", "2", "3"):
        instructions(folder, "1-reader-" + n, "predict", n=n)
    print("把 tasks 中 1 开头的四份说明分别交给四个独立会话。收齐底稿和三份预想后用 match。")


def answer(path):
    data = read(path)
    row = index(data, ["items", "prompt", "why", "notes"], "清单", {"Q"})["Q"]
    require(all(string(row[k]) for k in ("prompt", "why", "notes"))
            and isinstance(row["items"], list) and 1 <= len(row["items"]) <= 6
            and all(isinstance(r, dict) and r.keys() == set(FIELDS) and all(map(string, r.values()))
                    for r in row["items"]), "需要一到六项具体决定和首问")
    return row


def match(folder):
    check(folder, "source-seal")
    answer(folder / DRAFT)
    for p in BEFORE:
        row = index(read(folder / p), ["anticipated"], "预想", {"Q"})["Q"]
        require(isinstance(row["anticipated"], list) and 4 <= len(row["anticipated"]) <= 5
                and all(map(string, row["anticipated"])), "每份预想需要四到五项")
    sealed = fingerprint(folder, [SOURCE, DRAFT, *BEFORE])
    require(len({sealed[p] for p in BEFORE}) == 3, "三份预想中发现相同材料，不能当成独立意见")
    require(not any((folder / p).exists() for p in MATCHES), "预想尚未封存就已有对照文件")
    write(folder / "before-seal.json", sealed)
    for n in ("1", "2", "3"):
        instructions(folder, "2-reader-" + n, "associate", n=n)
    instructions(folder, "2-protect", "display15")
    print("把 2-reader 说明按编号发回三位原会话。2-protect 交给新会话。收齐后用 review。")


def review(folder):
    check(folder, "before-seal")
    draft = read(folder / DRAFT)
    forecasts, votes = aggregate(draft, [(read(folder / a), read(folder / b))
                                         for a, b in zip(BEFORE, MATCHES)])
    guard = index(read(folder / PROTECTION), ["locked", "cosmetic", "later"], "保护", {"Q"})["Q"]
    require(isinstance(guard["locked"], dict) and len(guard["locked"]) == 1
            and isinstance(guard["later"], list) and isinstance(guard["cosmetic"], dict)
            and sorted([*guard["locked"], *guard["later"]]) ==
                [f"B{i+1}" for i in range(len(draft[0]["items"]))]
            and set(guard["cosmetic"]) <= set(guard["later"]), "首要风险与可后置编号不符")
    out = folder / "panel/Q"
    out.mkdir()
    write(out / "forecast.json", forecasts)
    write(out / "votes.json", votes)
    write(folder / "review-seal.json", fingerprint(folder, [
        SOURCE, DRAFT, *BEFORE, *MATCHES, PROTECTION, "panel/Q/forecast.json", "panel/Q/votes.json"]))
    instructions(folder, "3-review", "start13", slot="research", run="B")
    print("把 3-review 交给新的审议会话。完成后用 first 查看首问，保留其余材料。")


def first(folder):
    check(folder, "review-seal")
    print(answer(folder / "attempts/B/first.json")["prompt"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("start", "match", "review", "first"))
    parser.add_argument("name", help="本地工作目录的简短名称，如 museum-1")
    parser.add_argument("--source", type=Path, help="仅 start 可用。UTF-8 纯文本文件，默认从标准输入读一行")
    args = parser.parse_args()
    try:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", args.name), "名称请用字母、数字、短横线、下划线")
        folder = ROOT / "work" / "discovery" / args.name
        if args.step == "start":
            start(folder, args.source.read_text(encoding="utf-8-sig") if args.source else input())
        else:
            require(args.source is None, "只在 start 时提供原话")
            {"match": match, "review": review, "first": first}[args.step](folder)
        if args.step != "first":
            print(folder / "tasks")
    except (EOFError, OSError, TypeError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
