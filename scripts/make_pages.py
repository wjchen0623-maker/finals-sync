"""Opt-in local PDF previews. Run before sync.py brief. Requires Poppler."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile

sync = runpy.run_path(str(Path(__file__).with_name("sync.py")))
home = sync["HOME"]


def selected(day):
    if not home.is_absolute():
        raise ValueError("FINALS_HOME 必须为绝对路径")
    cfg = json.loads((home/"plan.json").read_text(encoding="utf-8-sig"))
    root = Path(cfg["root"]).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("请核对学习根目录")
    courses = home/"courses.json"
    mapping = json.loads(courses.read_text(encoding="utf-8-sig")) if courses.exists() else {}
    state = {}
    with sqlite3.connect((home/"study.db").as_uri()+"?mode=ro", uri=True) as db:
        for (changes,) in db.execute("select changes from log order by v"):
            state.update(json.loads(changes))
    refs = set()
    sync["pace"](root, day, 0, state, mapping, cfg, collect=refs)
    return refs


def render(exe, cache, path, number):
    target = cache/sync["page_key"](path, number)
    if target.is_symlink():
        raise ValueError("跳过缓存软链接")
    if target.is_file():
        return
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        stem = Path(tmp)/"page"
        result = subprocess.run(
            [exe, "-f", str(number), "-l", str(number), "-singlefile", "-jpeg",
             "-jpegopt", "quality=90", "-scale-to", "1840", str(path), str(stem)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        image = stem.with_suffix(".jpg")
        if result.returncode or not image.is_file() or image.stat().st_size == 0:
            raise ValueError("请核对页码、文件权限与 PDF 格式")
        if target.name != sync["page_key"](path, number):
            raise ValueError("原件已更改，请重新运行")
        os.replace(image, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day")
    args = parser.parse_args()
    sync["day"](args.day)
    refs = selected(args.day)
    if not refs:
        raise ValueError("未找到有效课时的 PDF 页码")
    exe = shutil.which("pdftoppm")
    if not exe:
        raise ValueError("未找到 Poppler 的 pdftoppm，仍可直接打开 PDF")
    cache = home/"lesson-pages"
    if cache.is_symlink():
        raise ValueError("缓存目录不能是软链接")
    cache.mkdir(exist_ok=True)
    failures = 0
    for path, n in sorted(refs):
        try:
            render(exe, cache, path, n)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            print(path.name, "PDF 第", n, "页", exc, file=sys.stderr)
            failures += 1
    print(args.day, "原页", len(refs)-failures, "缺口", failures, "请运行 sync.py brief 刷新网页")
    return int(failures > 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
