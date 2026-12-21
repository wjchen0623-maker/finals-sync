"""Check local study links and list the actual sections for a lesson."""
import argparse, json, os, re, sqlite3, sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, quote

HOME = Path(os.environ.get("FINALS_HOME", Path.home()/".finals-sync"))


def read(p):
    return p.read_text(encoding='utf-8-sig')
def config(name):
    return json.loads(read(HOME/(name+'.json')))

def local(p):
    p=(ROOT/p).resolve()
    if not p.is_relative_to(ROOT) or not p.is_file():
        raise ValueError('文件不存在或超出课程目录 '+str(p))
    return p
def link(label,p,anchor=''):
    if not label.strip() or re.search(r'[\[\]\r\n|<>]',label):
        raise ValueError('请简化标题')
    p=local(Path(p))
    if anchor:
        if p.suffix.lower()=='.pdf':
            if not re.fullmatch(r'page=[1-9][0-9]*',anchor):
                raise ValueError('无效 PDF 定位')
        elif p.suffix.lower()=='.html' and re.fullmatch(r'[\w.-]+',anchor):
            html = read(p)
            target = re.fullmatch(r"(s\d{4}-b\d+)-q([A-Z](?:\d+[a-z]?)?)", anchor)
            if target and "data-question-links" in html:
                from html import unescape
                box = re.search(r'<details id="'+target[1]+r'"[^>]*>.*?<article>(.*?)</article>', html, re.S)
                if not box or len(re.findall(r"^## "+target[2]+r"(?=$|[\s、.．｜|：:])", unescape(box[1]), re.M)) != 1:
                    raise ValueError("题号缺失或重复 "+anchor)
            elif not re.search(r"""\bid=["']"""+re.escape(anchor)+r"""["']""",html):
                raise ValueError('锚点不存在 '+anchor)
        else:
            raise ValueError('无法验证定位 '+anchor)
    url=''.join(c if c.isalnum() or c in '/:._-~' else quote(c,safe='') for c in p.as_posix())
    return f'[{label}]({url}'+('#'+anchor if anchor else '')+')'

class Sections(HTMLParser):
    def __init__(self, tag):
        super().__init__()
        self.tag = tag
        self.inside = False
        self.version = self.task = None
        self.books = {}

    def handle_starttag(self, name, attrs):
        attr = dict(attrs)
        if name == "body":
            self.version = attr.get("data-version")
        if name == "section":
            self.inside = attr.get("id") == self.tag
            if self.inside:
                self.task = attr.get("data-task")
        if self.inside and name == "details":
            self.books[attr["data-file"]] = (attr["data-label"], attr["id"])

    def handle_endtag(self, name):
        if name == "section":
            self.inside = False


def start(day, clock):
    if str(date.fromisoformat(day)) != day or not re.fullmatch(r"\d\d:\d\d", clock):
        raise ValueError("日期与时间格式为 YYYY-MM-DD HH:MM")
    page = local(Path(day+"-本节节奏.html"))
    tag = "s"+clock.replace(":", "")
    sections = Sections(tag)
    sections.feed(read(page))
    state = {}
    version = 0
    with sqlite3.connect((HOME/"study.db").as_uri()+"?mode=ro", uri=True) as db:
        for version, change in db.execute("select v, changes from log order by v"):
            state.update(json.loads(change))
    tasks = [s.split(maxsplit=1)[1] for s in state.get("日/"+day, "").split("|")
             if s.strip().startswith(clock+"-")]
    if sections.version != str(version) or tasks != [sections.task]:
        raise ValueError("网页过期或无该时段，请运行 sync.py brief 并检查日表")
    plan = config("plan")
    item = plan.get("rhythm",{}).get(day,{}).get(sections.task)
    if item is None and plan.get("autoRhythm") is True:
        item = {"steps": []}  # Automatically generated steps reference only the embedded books.
    if not item:
        raise ValueError("已调整节奏配置，请先刷新网页")
    result = [link("本节节奏 "+clock, page, tag), link("今日学习计划","今日学习计划.md"),
              link("期末复习总计划","期末复习总计划.md")]
    for label, anchor in sections.books.values():
        result.append(link(label, page, anchor))
    for _, _, _, refs in item["steps"]:
        for label, path, num in refs:
            file = local(Path(path))
            if file.as_uri() in sections.books:
                continue
            result.append(link(label, file, "page="+str(num) if num else ""))
    return list(dict.fromkeys(result))


# Only inspect local inline Markdown destinations. Do not print student text.
def check(text,base):
    errors=[]
    block=False
    fence=None
    for n,line in enumerate(text.splitlines(),1):
        stripped=line.strip()
        if stripped.startswith(('~~~',chr(96)*3)):
            if not fence: fence=stripped[:3]
            elif stripped.startswith(fence): fence=None
            continue
        if fence: continue
        if stripped=='$$':
            block=not block
            continue
        line=re.sub(chr(96)+r'[^'+chr(96)+r']*'+chr(96),'',line)
        if '$$' in line: errors.append((n,'块公式起止符须独占行'))
        if '�' in line: errors.append((n,'替换字符'))
        for m in re.finditer(r'\[([^\[\]\n]*)\]([（(])',line):
            tail=line[m.end():]
            if tail.startswith(('https://','http://','mailto:','#','data:')):continue
            if m[2]!='(' or tail.startswith('<') or not re.match(r'[^<>\s()）]+[)]',tail):
                errors.append((n,'链接括号或路径不规范 '+m[1]))
                continue
            raw=tail.split(')',1)[0]
            path,_,frag=raw.partition('#')
            try:
                p=Path(unquote(path,errors='strict'))
                if not p.is_absolute():p=base/p
                link(m[1],p,frag)
            except (ValueError,OSError) as exc:errors.append((n,str(exc)))
    if block: errors.append((0,'块公式未闭合'))
    return errors
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('start')
    p.add_argument('date');p.add_argument('time')
    p=sub.add_parser('link')
    p.add_argument('label');p.add_argument('path');p.add_argument('anchor',nargs='?',default='')
    p=sub.add_parser('check')
    p.add_argument('files',nargs='+')
    a=parser.parse_args()
    global ROOT
    if not HOME.is_absolute(): raise ValueError("FINALS_HOME 必须为绝对路径")
    root=Path(config('plan')['root']).expanduser()
    if not root.is_absolute() or not root.is_dir(): raise ValueError('请核对学习根目录')
    ROOT=root.resolve()
    if a.cmd=='start':print(*start(a.date,a.time),sep='\n')
    elif a.cmd=='link':print(link(a.label,a.path,a.anchor))
    else:
        count=0
        for arg in a.files:
            if arg=='-':issues=check(sys.stdin.read(),ROOT)
            else:
                p=local(Path(arg))
                if p.suffix.lower()!='.md':raise ValueError('仅检查 Markdown')
                issues=check(read(p),p.parent)
            for n,msg in issues:print(f'{arg}:{n} {msg}')
            count+=len(issues)
        print(f'{len(a.files)} 份，{count} 处问题。页码内容仍需核原件。')
        return int(count>0)
if __name__=='__main__':
    try:sys.exit(main())
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error) as exc:sys.exit('未生成，请核对 '+str(exc))
