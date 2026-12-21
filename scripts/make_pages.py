"""Render local PDF previews with Poppler or private PDFium."""
import argparse
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile

sync = runpy.run_path(str(Path(__file__).with_name("sync.py")))
tools = runpy.run_path(str(Path(__file__).with_name("renderers.py")))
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
    if target.is_symlink() or target.with_suffix(".png").is_symlink():
        raise ValueError("跳过缓存软链接")
    if target.is_file() or target.with_suffix(".png").is_file():
        return
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        image = tools["convert"](exe,path,number,Path(tmp)/"page")
        if target.name != sync["page_key"](path, number):
            raise ValueError("原件已更改，请重新运行")
        os.replace(image, target.with_suffix(image.suffix))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day")
    args = parser.parse_args()
    return generate(args.day)


def generate(day, automatic=False):
    sync["day"](day)
    refs = selected(day)
    if not refs:
        if automatic:
            return 0
        raise ValueError("未找到有效课时的 PDF 页码")
    exe = tools["backend"](home)
    if not exe:
        raise ValueError("未找到 PDF 渲染组件，请重跑 setup.py。仍可直接打开 PDF")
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
    if failures or not automatic:
        print(day, "原页", len(refs)-failures, "缺口", failures, "" if automatic else "请运行 sync.py brief 刷新网页")
    return int(failures > 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
