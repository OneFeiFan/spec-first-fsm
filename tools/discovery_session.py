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
TRIALS = {
    "15": (VERSIONS["research"], "display15"),
    "16": ("0b5d808b85b6d73c9c3fcc97a7208dce4add0e2e", "ground16"),
    "17": ("331ad4ed5d984d2772ceb4372bdb07b34cd4fac7", "ground16"),
    "18": ("b290d886ee746f3ed1dd17e9775dd3aaee494f06", "ground16"),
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


def session_files(folder):
    # Previously created sessions use the round 15 template and have no version file.
    return [SOURCE, "version.json"] if (folder/"version.json").exists() else [SOURCE]


def protection_template(folder):
    if not (folder/"version.json").exists():
        return "display15"
    version = read(folder/"version.json")
    commit, template = TRIALS[version["round"]]
    require(commit == version["research"] and version["original"] == VERSIONS["original"],
            "会话记录中的版本不匹配")
    return template


def start(folder, text, trial="15"):
    require(string(text), "原话不能为空")
    folder.mkdir(parents=True)
    for name in ("tasks", "primary", "sealed/Q", "attempts/A", "attempts/B"):
        (folder / name).mkdir(parents=True)
    for name in PANEL:
        (folder / "panel" / name).mkdir(parents=True)
    versions = dict(VERSIONS, research=TRIALS[trial][0])
    write(folder/"version.json", dict(versions, round=trial))
    for slot, commit in versions.items():
        archive = subprocess.check_output(
            ["git", "archive", "--format=zip", commit, "spec-first-fsm"], cwd=ROOT)
        with ZipFile(BytesIO(archive)) as files:
            files.extractall(folder / "frozen" / slot)
    write(folder / SOURCE, [{"id": "Q", "text": text.strip()}])
    write(folder / "source-seal.json", fingerprint(folder, session_files(folder)))
    instructions(folder, "1-draft", "trial", slot="original", run="A")
    for n in ("1", "2", "3"):
        instructions(folder, "1-reader-" + n, "predict18" if int(trial) >= 18 else "predict", n=n)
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
    sealed = fingerprint(folder, [*session_files(folder), DRAFT, *BEFORE])
    require(len({sealed[p] for p in BEFORE}) == 3, "三份预想中发现相同材料，不能当成独立意见")
    require(not any((folder / p).exists() for p in MATCHES), "预想尚未封存就已有对照文件")
    write(folder / "before-seal.json", sealed)
    for n in ("1", "2", "3"):
        instructions(folder, "2-reader-" + n, "associate", n=n)
    instructions(folder, "2-protect", protection_template(folder))
    print("把 2-reader 说明按编号发回三位原会话。2-protect 交给新会话。收齐后用 review。")


def review(folder):
    check(folder, "before-seal")
    draft = read(folder / DRAFT)
    forecasts, votes = aggregate(draft, [(read(folder / a), read(folder / b))
                                         for a, b in zip(BEFORE, MATCHES)])
    fields = ["locked", "cosmetic", "later"]
    if protection_template(folder) == "ground16":
        fields.append("contingent")
    guard = index(read(folder / PROTECTION), fields, "保护", {"Q"})["Q"]
    possible = guard.get("contingent", {})
    require(isinstance(guard["locked"], dict) and len(guard["locked"]) == 1
            and isinstance(guard["later"], list) and isinstance(guard["cosmetic"], dict)
            and sorted([*guard["locked"], *guard["later"]]) ==
                [f"B{i+1}" for i in range(len(draft[0]["items"]))]
            and set(guard["cosmetic"]) <= set(guard["later"]) and isinstance(possible, dict)
            and len(possible) <= 1 and possible.keys() <= set(guard["later"])
            and possible.keys().isdisjoint(guard["cosmetic"]) and all(map(string, possible.values())),
            "首要风险、待核实前提与可后置编号不符")
    out = folder / "panel/Q"
    out.mkdir()
    write(out / "forecast.json", forecasts)
    write(out / "votes.json", votes)
    write(folder / "review-seal.json", fingerprint(folder, [
        *session_files(folder), DRAFT, *BEFORE, *MATCHES, PROTECTION, "panel/Q/forecast.json", "panel/Q/votes.json"]))
    current = (folder/"version.json").exists() and int(read(folder/"version.json")["round"]) >= 18
    instructions(folder, "3-review", "start18" if current else "start13", slot="research", run="B")
    print("把 3-review 交给新的审议会话。完成后用 first 查看首问，保留其余材料。")


def first(folder):
    check(folder, "review-seal")
    print(answer(folder / "attempts/B/first.json")["prompt"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("start", "match", "review", "first"))
    parser.add_argument("name", help="本地工作目录的简短名称，如 museum-1")
    parser.add_argument("--round", choices=tuple(TRIALS), help="仅 start 可用。默认仍为第十五轮")
    parser.add_argument("--source", type=Path, help="仅 start 可用。UTF-8 纯文本文件，默认从标准输入读一行")
    args = parser.parse_args()
    try:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", args.name), "名称请用字母、数字、短横线、下划线")
        folder = ROOT / "work" / "discovery" / args.name
        if args.step == "start":
            start(folder, args.source.read_text(encoding="utf-8-sig") if args.source else input(), args.round or "15")
        else:
            require(args.source is None and args.round is None, "只在 start 时提供原话和轮次")
            {"match": match, "review": review, "first": first}[args.step](folder)
        if args.step != "first":
            print(folder / "tasks")
    except (EOFError, OSError, TypeError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
