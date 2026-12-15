"""Run selected, offline checks for the skill. Invariant-bearing freezes use the Z3 audit."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"


def check(test, message):
    if not test:
        raise AssertionError(message)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def model(name):
    return load(ASSETS / (name + ".json"))


def run(script, *args, expected):
    r = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", HERE / script, *args],
                       encoding="utf-8", capture_output=True, timeout=30)
    check(r.returncode == expected,
          f"{script} {args} expected {expected}, got {r.returncode}\n{r.stderr}\n{r.stdout}")


def solve(out, name, allowed, custom=None, unresolved=False):
    path = ASSETS / (name + ".json") if custom is None else save(out / (name + ".json"), custom)
    dest = out / name
    run("spec_only.py", path, "--out", dest, "--freeze", expected=3 if unresolved else 0 if allowed else 1)
    check((dest / "model.lock.json").exists() == allowed, name + " freeze gate")
    report = load(dest / ("model.lock.json" if allowed else "analysis.json"))
    check(report["format"] == (6 if report["model"]["invariants"] else 2) and ("seal" in report) == allowed
          and bool(report["blockers"]) != allowed, name + " inconsistent verdict")
    return report, report["scopes"][-1]


def progress(out):
    for name, failures in (("loop", (False, True, True)), ("manual", (False, False, True)),
                           ("bounded", (False, False, False))):
        _, s = solve(out, "retry-" + name, name == "bounded")
        p = s["goals"]["G2"]["progress"]
        check(tuple(bool(p["failures"][k]) for k in ("possible", "strategy", "inevitable"))
              == failures, name + " mixed quantifiers")
        if name == "bounded":
            check(max(p["all_paths_bound"][str(i)] for i in p["obligated"]) == 2,
                  "two steps including forced resolution")
            row = next(r for r in s["matrix"] if r["op"] == "send" and r["targets"])
            check("phase" in row["must_change"] and "phase" not in row["forced_change"],
                  "value must change but is not unique")
        else:
            w = p["obstruction"]
            check([e["op"] for e in w["prefix"] + w["stem"] + w["cycle"]] == ["submit", "send"]
                  and w["cycle"][0]["dst"] == w["cycle"][0]["src"], name + " shortest loop")
        if name == "loop":
            check(any(v["counter_target"] is not None for v in p["no_strategy"]["responses"]),
                  "missing reply that defeats the strategy")
        if name == "manual":
            check(p["guarantee_policy"][str(p["obligated"][0])]["max_steps"] == 1,
                  "manual fallback bound")
    m = model("retry-loop")
    m["state"]["phase"].append("stuck")
    m["operations"]["send"][0]["post"] = ["eq", "^phase", "stuck"]
    _, s = solve(out, "dead-end", False, m)
    p = s["goals"]["G2"]["progress"]
    w = p["obstruction"]
    check(p["failures"]["possible"] and not w["cycle"]
          and s["states"][w["dead_end"]]["phase"] == "stuck", "dead end treated as success")


def choices(out):
    _, s = solve(out, "ticket", True)
    p = s["goals"]["G1"]["progress"]
    act = p["guarantee_policy"][str(p["obligated"][0])]
    check(act["choose"] == {"method": "manual"} and act["max_steps"] == 1
          and p["free_context"] == ["network"], "control and outside choice mixed")
    check(s["goals"]["G2"]["situations"] == 4 and p["failures"]["inevitable"]
          and len(s["goals"]["G1"]["incoming"]) == 3, "wrong ticket boundaries")
    m = model("ticket")
    m["goals"]["G1"]["control"] = []
    _, s = solve(out, "no-choice", False, m)
    check(s["goals"]["G1"]["progress"]["failures"]["strategy"], "uncontrolled method")


def serial(out):
    for fixed in (False, True):
        _, s = solve(out, "claim-fixed" if fixed else "claim-race", fixed)
        g = s["goals"]["G2"]
        c = g["counts"]
        check(g["complete"] and (c["serial_runs"], c["mixed_runs"]) == (2, 4),
              "missing interleavings")
        check(bool(g["witness"]) != fixed and bool(s["goals"]["G1"]["reachable_targets"]) != fixed,
              "double claim verdict")
        if not fixed:
            w = g["witness"]
            check(len(w["path"]) == 4 and w["observed"]["final"]["A"] == "won"
                  and w["observed"]["final"]["B"] == "won"
                  and w["observed"] not in w["serial_alternatives"], "bad schedule witness")
    m = model("claim-fixed")
    branch = m["operations"]["commitB"][0]
    m["operations"]["commitB"][0] = {k: branch[k] for k in ("id", "from", "when")}
    m["operations"]["commitB"][0]["decision"] = "open"
    _, s = solve(out, "open-commit", False, m, unresolved=True)
    check(not s["goals"]["G2"]["complete"] and s["goals"]["G2"]["counts"]["unresolved_prefixes"],
          "unknown prefix cannot be counted as safe")


def recovery(out):
    for fixed in (False, True):
        _, s = solve(out, "recovery-fixed" if fixed else "recovery-gap", fixed)
        g = s["goals"]
        check(not g["G2"]["no_return"] and g["G2"]["one_recovery"], "recovery lost")
        if fixed:
            check(g["G1"]["targets"] and not g["G1"]["reachable_targets"], "duplicate still reachable")
        else:
            check([e["op"] for e in g["G1"]["shortest"]] == ["send", "restart", "send"],
                  "wrong duplicate witness")


def grounding(out):
    m = model("retry-loop")
    m["goals"]["G2"]["require"] = "possible"
    r, s = solve(out, "weakened", False, m)
    check(not s["problems"] and any("inevitable" in b for b in r["blockers"]),
          "source cannot be weakened into reachability")
    m = model("recovery-fixed")
    m["sources"]["S2"]["assumed"] = True
    r, s = solve(out, "assumption", False, m)
    check(not s["problems"] and any("S2" in b for b in r["blockers"]), "unconfirmed assumption")
    m = model("review")
    permit, deny = m["operations"]["archive"]
    permit["when"][2].append("review")
    deny["when"] = ["not", permit["when"]]
    _, s = solve(out, "bypass", False, m)
    check([e["op"] for e in s["goals"]["G4"]["counterexample"]] == ["submit", "archive"],
          "authorized by mistake but explicitly forbidden")
    m = model("review")
    permit, deny = m["operations"]["publish"]
    permit["when"] = ["eq", "$phase", "review"]
    deny["when"] = ["not", permit["when"]]
    _, s = solve(out, "wrong-role", False, m)
    check(s["problems"].get("反推发现未授权入口") == 2, "identity lost in reverse entry check")


def audit(out):
    lock, s = solve(out, "review", True)
    path = out / "review" / "model.lock.json"
    check(s["decisions"] == {"allow": 5, "deny": 43} and s["legal"] == 4
          and len(s["goals"]["G3"]["incoming"]) == 1, "wrong review model")
    # Handwritten synthetic source and static observations. Never derive them from the table.
    obs = model("observations")
    obs["seal"] = lock["seal"]
    shutil.copyfile(ASSETS / "observed-source.txt", out / "observed-source.txt")
    run("compare_edges.py", path, save(out / "observations.json", obs),
        "--out", out / "comparison", expected=1)
    results = load(out / "comparison" / "comparison.json")
    check(results["by_kind"] == {"matches": 2, "forbidden_accepted": 1, "required_blocked": 1,
                                  "wrong_successor": 1} and len(results["unobserved"]) == 43
          and results["trace_gaps"] == 1 and not results["historical_format"], "mixed audit findings")
    obs["observations"] = [obs["observations"][0], obs["observations"][4]]
    obs["traces"] = [{"id": "gap", "start": "initial", "steps": [1, 2]}]
    run("compare_edges.py", path, save(out / "gap.json", obs), "--out", out / "gap", expected=3)
    gap = load(out / "gap" / "comparison.json")
    check(not gap["conflicts"] and gap["trace_gaps"] == 1
          and gap["by_kind"] == {"matches": 2}, "gap is not a code defect")
    lock["model"]["version"] = "changed"
    run("compare_edges.py", save(out / "tampered-sample.invalid", lock), out / "observations.json",
        "--out", out / "bad", expected=2)
    check(not (out / "bad").exists(), "modified lock accepted")


def history(out):
    for fixed in (False, True):
        lock, s = solve(out, "approval-fixed" if fixed else "approval-stale", fixed)
        g = s["goals"]
        check(all("$fresh" not in json.dumps(r["when"]) for branches in lock["model"]["operations"].values()
                  for r in branches), "observer must not grant or prevent a command")
        check(g["G1"]["reachable_targets"] and all(e["op"] == "publish"
              and s["states"][e["src"]]["phase"] == "approved" for e in g["G2"]["incoming"]),
              "the ordinary entry condition should hold for both designs")
        check(bool(g["G3"]["forbidden_edges"]) != fixed and bool(g["G4"]["reachable_targets"]) != fixed,
              "stale approval misclassified")
        if not fixed:
            path = g["G3"]["counterexample"]
            check([e["op"] for e in path] == ["approve", "edit", "publish"]
                  and path == g["G4"]["shortest"], "expected a three-event stale approval")
            a, b = [s["states"][path[i]["dst"]] for i in (0, 1)]
            check(a["phase"] == b["phase"] and a["fresh"] and not b["fresh"], "histories collapsed")
        else:
            check(g["G4"]["targets"] and not g["G4"]["reachable_targets"],
                  "must exclude by transitions, not by defining away the bad state")


CASES = {f.__name__: f for f in (progress, choices, serial, recovery, grounding, audit, history)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", choices=CASES, action="append", help="select affected groups only")
    ap.add_argument("--out", type=Path, help="preserve examples in new group directories")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="fsm-check-") as tmp:
        out = args.out or Path(tmp) / "examples"
        out.mkdir(exist_ok=True, parents=True)
        if any((out / name).exists() for name in (args.case or CASES)):
            ap.error("选中的组已有输出，请指定新目录或只选尚未生成的组")
        for name in dict.fromkeys(args.case or CASES):
            dest = out / name
            dest.mkdir()
            CASES[name](dest)
            print("PASS", name, flush=True)


if __name__ == "__main__":
    main()
