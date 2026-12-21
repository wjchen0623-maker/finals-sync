"""Opt-in local study directory and structural question/solution checks."""
import argparse
from collections import Counter
from datetime import date, timedelta
from html import unescape
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import unquote

MARKER = "<!doctype html><!-- finals-sync:study-index -->"
TOKEN = re.compile(r"([A-Z](?:\d+[a-z]?)?)(?=$|[\s、.．｜|：:])")
BOOK = re.compile(r'<details id="(s\d{4}-b\d+)"[^>]*><summary>([^<]*)</summary>'
                  r'(?:<a [^>]*>[^<]*</a>)?<article>(.*?)</article></details>', re.S)


def read(path):
    return path.read_text(encoding="utf-8-sig")


def headings(text):
    """Recognize numbered headings and older bold, inline problem labels."""
    fence = current = None
    body = []
    for line in text.splitlines():
        marker = line.lstrip()[:3]
        if fence:
            if marker == fence:
                fence = None
            continue
        if marker in ("~~~", chr(96)*3):
            fence = marker
            continue
        bold = re.match(r"^\*\*([A-Z]\d+[a-z]?(?:\s+[^*]+)?)\*\*\s*(.*)$", line)
        if line.startswith("## ") or bold:
            if current:
                yield current, "\n".join(body).strip()
            current, body = (bold[1].strip(), [bold[2]]) if bold else (line[3:].strip(), [])
        else:
            body.append(line)
    if current:
        yield current, "\n".join(body).strip()


def check_pair(questions, answers, expected):
    errors = []
    groups = []
    for label, text in (("题面", questions), ("解析", answers)):
        codes = Counter()
        for title, body in headings(text):
            match = TOKEN.match(title)
            if match:
                code = match[1]
                codes[code] += 1
                if not body:
                    errors.append(label+"空节 "+code)
        if not codes:
            errors.append(label+"缺少带题号的二级标题")
        errors.extend(label+"重复 "+k for k, count in codes.items() if count > 1)
        groups.append(set(codes))
    for label, codes in zip(("题面", "解析"), groups):
        for code in sorted((set(expected) | groups[0] | groups[1]) - codes):
            errors.append(label+"缺少 "+code)
    return errors


def settings(home):
    config = home/"study-index.json"
    if not config.is_file() or config.is_symlink():
        return {}
    obj = json.loads(read(config))
    if not isinstance(obj, dict):
        raise ValueError("study-index.json 应为对象")
    return obj if obj.get("enabled") is True else {}


def entries(root, cfg, today):
    """Index only designated cards and titles in managed pages, never answer bodies."""
    days = cfg.get("days", 30)
    if type(days) is not int or not 1 <= days <= 366:
        raise ValueError("days 应为 1 至 366")
    for card in cfg.get("cards", []):
        path, _, anchor = card.get("path", "").partition("#")
        url = ""
        if path:
            target = (root/unquote(path)).resolve()
            if not (target.is_relative_to(root) and target.suffix.lower()==".html" and target.is_file()):
                raise ValueError("速查卡须指向学习根目录中的本地网页")
            if anchor and not re.fullmatch(r"[\w.-]+", anchor):
                raise ValueError("速查卡锚点格式错误")
            if anchor and not re.search(r"""\bid=["']"""+re.escape(anchor)+r"""["']""",read(target)):
                raise ValueError("速查卡未找到对应章节 "+anchor)
            url = target.as_uri()+("#"+anchor if anchor else "")
        yield ["常用", card["title"], card.get("keywords", ""), url, card.get("note", "")]
    for delta in range(days):
        day = str(today-timedelta(days=delta))
        file = root/(day+"-本节节奏.html")
        if not file.is_file() or file.is_symlink():
            continue
        html = read(file)
        if not html.startswith("<!doctype html><!-- finals-sync:pace -->"):
            continue
        direct = "data-question-links" in html
        for tag, label, raw in BOOK.findall(html):
            name = unescape(label)
            kind = "解析" if re.search("解析|答案|讲评|解答|全解", name) else "资料"
            slot = day+" "+tag[1:3]+":"+tag[3:5]+" · "+name
            url = file.as_uri()+"#"+tag
            yield [kind, slot, "", url, ""]
            source = unescape(raw)
            titles = [title for title, _ in headings(source)]
            jumpable = {line[3:].strip() for line in source.splitlines() if line.startswith("## ")}
            counts = Counter(m[1] for title in titles if (m := TOKEN.match(title)))
            for title in titles:
                match = TOKEN.match(title)
                if not match:
                    continue
                # No spoilers in the directory, even when searching by ID.
                text = match[1] if kind == "解析" else title[:90]
                suffix = "-q"+match[1] if direct and title in jumpable and counts[match[1]] == 1 else ""
                yield [kind, text, slot, url+suffix, ""]


def publish(root, home, today, cfg):
    output = root/"学习速查.html"
    if output.is_symlink() or (output.exists() and not read(output).startswith(MARKER)):
        raise ValueError("保留非托管的学习速查页")
    records = list(entries(root.resolve(), cfg, today))
    if not all(isinstance(x, str) for row in records for x in row):
        raise ValueError("速查卡字段须为文字")
    template = read(Path(__file__).with_name("study_index.html"))
    page = MARKER+template.replace("%%ITEMS%%", json.dumps(records, ensure_ascii=False).replace("<", r"\u003c"))
    if output.is_file() and read(output) == page:
        return output
    with tempfile.NamedTemporaryFile("w", dir=root, encoding="utf8", delete=False) as fp:
        fp.write(page)
    os.replace(fp.name, output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    pair = sub.add_parser("pair")
    pair.add_argument("questions", type=Path)
    pair.add_argument("answers", type=Path)
    pair.add_argument("--expect", nargs="+", default=[])
    find = sub.add_parser("find")
    find.add_argument("query")
    find.add_argument("--answers", action="store_true")
    args = parser.parse_args()
    if args.cmd == "pair":
        errors = check_pair(read(args.questions), read(args.answers), args.expect)
        for error in errors:
            print(error)
        print("题号结构问题", len(errors), "· 仍需逐题验算与核对小问")
        return int(bool(errors))
    home = Path(os.environ.get("FINALS_HOME", Path.home()/".finals-sync"))
    if not home.is_absolute():
        raise ValueError("需要绝对台账目录")
    cfg = settings(home)
    if not cfg:
        raise ValueError("尚未启用学习速查")
    root = Path(json.loads(read(home/"plan.json"))["root"]).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("需要有效学习根目录")
    hits = 0
    for kind, title, context, url, _ in entries(root.resolve(), cfg, date.today()):
        if kind == "解析" and not args.answers:
            continue
        terms = (title+" "+context).casefold().split()
        if all((q in terms if re.fullmatch("[a-z](?:[0-9]+[a-z]?)?", q) else q in " ".join(terms))
               for q in args.query.casefold().split()):
            print(title, context, url or (root/"学习速查.html").as_uri())
            hits += 1
            if hits >= 20:
                break
    if not hits:
        print("未在已索引的标题或关键词中找到，请核对日期、课程与来源")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as exc:
        sys.exit(str(exc))
