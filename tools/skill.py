"""Compare, package or locally install one committed spec-first-fsm snapshot."""
import argparse
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "spec-first-fsm"
HOME = Path.home() / ".codex"
INSTALLED = HOME / "skills" / NAME


def git(*args):
    proc = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.decode("utf-8", "replace").strip())
    return proc.stdout


def sha(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(ref):
    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip().decode()
    raw = git("archive", "--format=zip", commit, NAME)
    entries = {}
    paths = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            p = PurePosixPath(entry.filename)
            if (not p.parts or p.parts[0] != NAME or len(p.parts) < 2
                    or entry.filename != p.as_posix() or ".." in p.parts
                    or any(c in entry.filename for c in ("\\", ":"))
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.filename.casefold() in paths):
                raise ValueError(f"不安全或重复的路径 {entry.filename}")
            paths.add(entry.filename.casefold())
            entries[p.relative_to(NAME).as_posix()] = archive.read(entry)
    if "SKILL.md" not in entries or "scripts/spec_only.py" not in entries:
        raise ValueError("目标提交中找不到完整技能")
    return commit, raw, entries


def linked(path):
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    return path.is_symlink() or bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def inspect(folder):
    files = {}
    if not os.path.lexists(folder):
        return files
    if linked(folder) or not folder.is_dir():
        raise ValueError(f"目录类型不适合直接操作 {folder}")
    pending = [folder]
    while pending:
        for p in pending.pop().iterdir():
            if linked(p):
                raise ValueError(f"请先检查链接 {p}")
            if p.name == ".git":
                raise ValueError(f"这是 Git 检出目录，请直接通过 Git 维护 {p.parent}")
            if p.is_dir():
                if p.name != "__pycache__":
                    pending.append(p)
            elif p.is_file() and p.suffix not in (".pyc", ".pyo"):
                files[p.relative_to(folder).as_posix()] = sha(p.read_bytes())
    return files


def difference(label, expected, actual):
    diff = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
    print(f"{label} · {len(actual)} 个文件，{len(diff)} 处差异")
    for k in diff[:12]:
        mark = "多出" if k not in expected else "缺少" if k not in actual else "内容不同"
        print(f"  {mark}  {k}")
    if len(diff) > 12:
        print(f"  另有 {len(diff)-12} 处差异")
    return bool(diff)


def install(entries, hashes, previous):
    if INSTALLED.exists() and ("SKILL.md" not in previous or "scripts/spec_only.py" not in previous):
        raise ValueError(f"目标是其他目录，未替换 {INSTALLED}")
    for parent in (HOME / "skills", HOME / "skill-backups", HOME / "skill-backups" / NAME):
        if os.path.lexists(parent) and linked(parent):
            raise ValueError(f"请先检查链接 {parent}")
        parent.mkdir(parents=True, exist_ok=True)
    batch = Path(tempfile.mkdtemp(prefix="install-", dir=HOME / "skill-backups" / NAME))
    stage, old = batch / "incoming", batch / "previous"
    for rel, data in entries.items():
        path = stage / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
    if inspect(stage) != hashes or inspect(INSTALLED) != previous:
        raise ValueError(f"暂存校验失败或原安装已变化，未切换。暂存位置 {batch}")
    if INSTALLED.exists():
        INSTALLED.rename(old)
        print(f"已备份原目录 {old}")
    try:
        stage.rename(INSTALLED)
    except OSError:
        if old.exists() and not os.path.lexists(INSTALLED):
            old.rename(INSTALLED)
        raise
    print(f"已安装 {INSTALLED}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("status", "pack", "install"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--ref", default="HEAD", help="Git 提交、分支或标签")
        if name == "pack":
            cmd.add_argument("--out", type=Path, required=True, help="新的 ZIP 文件")
        if name == "install":
            cmd.add_argument("--apply", action="store_true", help="备份现有目录并安装，默认只预览")
    args = ap.parse_args()
    commit, raw, entries = snapshot(args.ref)
    hashes = {k: sha(b) for k, b in entries.items()}
    print(f"{args.ref} · {commit[:12]} · {len(hashes)} 个技能文件")
    if args.command == "pack":
        if args.out.suffix.lower() != ".zip":
            raise ValueError("请使用 .zip 文件名")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("xb") as fp:
            fp.write(raw)
        print(f"{sha(raw)}  {args.out}")
        return 0
    work = difference("仓库工作区", hashes, inspect(ROOT / NAME))
    original = inspect(INSTALLED)
    changes = difference("Codex 安装目录", hashes, original)
    if args.command == "status":
        return int(work or changes)
    if not changes:
        print("已是目标版本，无需切换")
    elif args.apply:
        install(entries, hashes, original)
    else:
        print("仅预览。只会安装所选提交中的技能文件。确认后加 --apply 执行。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        print(f"未完成。{exc}", file=sys.stderr)
        sys.exit(2)
