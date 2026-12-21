"""Install Finals Sync and initialize private local views using Python 3.10+."""
import argparse
from html import escape
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("FINALS_HOME", Path.home()/".finals-sync")).expanduser()
FILES = ["SKILL.md","README.md","RHYTHM.md","agents/openai.yaml"] + [
    "scripts/"+name for name in ("setup.py","demo.py","velocity.png","sync.py","lesson_links.py",
    "renderers.py","pdfium.txt","onboarding.py",
    "lesson_index.py","lesson_reader.html","study_index.html","make_pages.py","review_turns.py")]
MARKER = "<!doctype html><!-- finals-sync:start -->"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return path.read_text(encoding="utf-8-sig")


def write(path, text):
    require(not path.is_symlink(), "拒绝写入链接 "+path.name)
    if path.exists() and read(path) == text:
        return
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        f.write(text)
    Path(f.name).replace(path)


def install(agent):
    names = {"codex": Path.home()/".codex", "dsh": Path.home()/".dsh"}
    if os.environ.get("APPDATA"):
        names["tokenworks"] = Path(os.environ["APPDATA"])/"tokenworks-desktop-harness"
    require(agent in names, "请使用宿主实际技能目录安装后直接运行 setup.py")
    target = names[agent]/"skills"/"finals-sync"
    require(target.is_absolute() and not target.is_symlink(), "请核实安装路径")
    if target.resolve() == BASE:
        return
    if target.exists():
        require(all((target/name).resolve().is_relative_to(target.resolve()) and
                    (target/name).is_file() and (BASE/name).read_bytes()==(target/name).read_bytes()
                    for name in FILES), "已存在其他版本或定制文件，未覆盖。请先备份并比较 "+str(target))
    else:
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp)/"finals-sync"
            for name in FILES:
                (stage/name).parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(BASE/name,stage/name)
            stage.rename(target)
    # Run the installed copy so platform detection and subsequent commands agree.
    args = sys.argv[1:]
    raise SystemExit(subprocess.call([sys.executable,"-I","-X","utf8",str(target/"scripts/setup.py"),*args]))


def config(name):
    path = HOME/name
    require(not path.is_symlink(), "请核对配置链接 "+name)
    data = json.loads(read(path)) if path.exists() else {}
    require(isinstance(data,dict),name+" 须为 JSON 对象")
    return data


def save(name, data):
    path = HOME/name
    if path.exists():
        if config(name) == data:
            return
        with tempfile.NamedTemporaryFile(dir=HOME,prefix=name+".",suffix=".bak",delete=False) as f:
            f.write(path.read_bytes())
        print("保留原配置",f.name)
    write(path,json.dumps(data,ensure_ascii=False,indent=2)+"\n")


def sync(*args):
    run = subprocess.run([sys.executable,"-I","-X","utf8",str(BASE/"scripts/sync.py"),*args],
                         env=dict(os.environ,FINALS_HOME=str(HOME)),capture_output=True,encoding="utf8")
    require(run.returncode==0,run.stderr.strip() or "台账检查失败")
    for line in run.stdout.splitlines():
        if "刷新失败" in line or "速查配置待核对" in line:
            raise ValueError(line)
        if line.startswith(("版本 ","节奏待补","保留非托管","配图待核")):
            print(line)


def course_paths(root, existing, requested):
    result = existing.copy()
    for spec in requested:
        name, _, folder = spec.partition("=")
        folder = folder or name
        require(name and not any(c.isspace() or c in "/\\|" for c in name), "请用无空格的课程简称")
        require(Path(folder).name==folder and folder not in (".","..") and "\\" not in folder,
                "课程目录应为学习根目录的直接子目录")
        dest = root/folder
        require(dest.resolve().parent==root and not dest.is_symlink() and
                not (dest/"MEMORY.md").is_symlink(), "课程路径不能指向其他位置")
        p = dest/"MEMORY.md"
        require(not dest.exists() or dest.is_dir(), "课程目录与文件重名")
        require(not p.exists() or p.is_file(), "请核对 MEMORY.md")
        if name in result:
            require(Path(result[name]).expanduser().resolve()==p, "该简称已指向其他目录 "+name)
        else:
            require(all(Path(v).expanduser().resolve().parent!=dest for v in result.values()),
                    "课程目录已登记，请沿用原简称")
            result[name]=str(p)
    return result


def initialize(args):
    require(HOME.is_absolute(), "FINALS_HOME 必须使用绝对路径")
    require(not HOME.resolve().is_relative_to(BASE), "请将台账放在技能目录之外")
    for filename in ("study.db","index.html","start.html","sources.json"):
        require(not (HOME/filename).is_symlink(),"请核对台账链接 "+filename)
    board = HOME/"index.html"
    if board.exists():
        require("<title>复习总览</title>" in read(board) and "<header>FINALS / " in read(board),
                "保留同名文件，请核实台账目录中的 index.html")
    if (HOME/"study.db").exists():
        sync("doctor")
    names = ("plan.json","courses.json","study-index.json")
    for name in names:
        require(not (HOME/name).is_symlink(),"请核对配置链接 "+name)
    originals = {key: (HOME/key).read_bytes() if (HOME/key).exists() else None for key in names}
    plan, courses, prefs = (config(name) for name in names)
    default = HOME/"学习"
    if (HOME/"plan.json").exists():
        require(isinstance(plan.get("root"),str) and Path(plan["root"]).expanduser().is_absolute(),
                "已有 plan.json 缺少有效根目录，保留原文件")
        root = Path(plan["root"]).expanduser().resolve()
        require(root.is_dir(), "已有学习根目录不可用，请先核实")
        if args.root and args.root.expanduser().resolve()!=root:
            require(root==default.resolve() and plan.get("starterRoot") is True and not courses and
                    not plan.get("rhythm") and not plan.get("details") and
                    not any(root.glob("*-本节节奏.html")), "已有学习目录，未自动迁移 "+str(root))
            root=args.root.expanduser().resolve()
            plan.pop("starterRoot")
            plan["root"]=str(root)
    else:
        root = (args.root or default).expanduser().resolve()
        plan = {"root":str(root),"rhythm":{},"autoRhythm":not courses}
        plan.update(localKatex=True,managedKatex=True,autoPdf=True)
        if not args.root:
            plan["starterRoot"]=True
    require(not root.is_relative_to(BASE) and root!=HOME.resolve() and
            not root.is_relative_to((HOME/"demo-v1").resolve()),"请使用独立的私人学习根目录")
    if args.enable_renderers:
        if not plan.get("localKatex"):
            plan["managedKatex"]=True
        plan.update(localKatex=True,autoPdf=True)
    if args.enable_views:
        plan["autoRhythm"]=True
        prefs["enabled"]=True
    elif not (HOME/"study-index.json").exists():
        prefs={"enabled":True}
    updated = course_paths(root,courses,args.course)
    start=HOME/"start.html"
    checks=[(start,MARKER),(root/"今日学习计划.md","<!-- finals-sync:plan -->"),
            (root/"期末复习总计划.md","<!-- finals-sync:plan -->")]
    if prefs.get("enabled") is True:
        checks.append((root/"学习速查.html","<!doctype html><!-- finals-sync:study-index -->"))
    for file, marker in checks:
        require(not file.is_symlink() and (not file.exists() or
                (read(file).startswith(marker) if file.suffix==".html" else marker in read(file))),
                "保留同名文件，请先核对 "+str(file))
    for filename, before in originals.items():
        path=HOME/filename
        require((path.read_bytes() if path.exists() else None)==before,"配置已变化，请重新读取后运行")
    # Inherit the Windows profile ACL, including the host's sandbox identity.
    HOME.mkdir(mode=0o777 if os.name=="nt" else 0o700,parents=True,exist_ok=True)
    root.mkdir(parents=True,exist_ok=True)
    for key in updated.keys()-courses.keys():
        path=Path(updated[key])
        path.parent.mkdir(exist_ok=True)
        if not path.exists():
            with path.open("x",encoding="utf8") as f:
                f.write("# "+key+"\n")
    save("plan.json",plan)
    save("courses.json",updated)
    save("study-index.json",prefs)
    renderer=runpy.run_path(str(BASE/"scripts/renderers.py"))
    status=renderer["prepare"](HOME,plan,args.offline)
    if args.root:
        known={Path(v).expanduser().resolve().parent for v in updated.values()}
        for folder in sorted(root.iterdir()):
            if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir() or folder.resolve() in known:
                continue
            if ((folder/"MEMORY.md").is_file() or (folder/"备课").is_dir() or
                any(f.suffix.lower() in (".pdf",".pptx",".docx") for f in folder.iterdir())):
                print("候选课程，待确认",folder.name)
    sync("brief")
    sync("doctor")
    links = [("复习总览",HOME/"index.html","")]
    if prefs.get("enabled") is True:
        links.append(("学习速查",root/"学习速查.html",""))
    examples=[]
    if not args.no_demo:
        demo=runpy.run_path(str(BASE/"scripts/demo.py"))
        folder=HOME/"demo-v1"
        demo["build"](folder)
        lesson=folder/demo["LESSON"]
        examples=[("复习总览",folder/"index.html",""),("本节节奏",lesson,"#s1400"),
                  ("配图练习与解析",lesson,"#s1400-b2-qQ1"),("学习速查",folder/"学习速查.html","")]
    def nav(items):
        html=""
        for label,path,anchor in items:
            require(path.is_file(),"未生成 "+path.name)
            html+=f'<a href="{escape(path.as_uri()+anchor)}">{label} ↗</a>'
        return "<nav>"+html+"</nav>"
    page=MARKER+"""<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Finals Sync · 开始复习</title><style>
body{max-width:820px;margin:6vh auto;padding:16px 6%;font:17px/1.7 system-ui;background:#f3f5f0;color:#183a35}
small{color:#116655;letter-spacing:2px}h1{margin:6px 0}h2{margin:40px 0 8px;font-size:21px}
nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px}
a{padding:16px;border-radius:12px;color:#07594c;background:white;border:1px solid #d4e3db;text-underline-offset:5px}
a:hover,a:focus-visible,nav:first-of-type a:first-child{background:#124e46;color:white}
</style><small>FINALS SYNC</small><h1>开始复习</h1>
<p>先告诉助手课程、可用时间和考试日期。登记日程后，从复习总览进入今天的课。计划有变化时请助手同步，再刷新页面。</p>"""+nav(links)
    if examples:
        page+="<h2>用一道物理题试试</h2><p>以下为虚构演示，不计入个人进度。打开练习，点图放大，再试试查看解析和返回题面。</p>"+nav(examples)
    page+="<h2>阅读组件</h2>"
    for title,message in status.items():
        print(title,message)
        page+="<p>"+escape(title+" · "+message)+"</p>"
    if status["数学公式"].startswith("已就绪"):
        file=renderer["mathfile"](HOME,plan)
        page+='<script src="'+escape(file.as_uri())+'"></script>'
        page+=r"""<p id="formula">公式未显示，请核实浏览器对本地脚本的支持。</p>
<script>if(window.katex)katex.render(String.raw`\int_0^1 x^2\,dx=\frac{1}{3}`,
document.querySelector('#formula'),{output:'mathml',trust:false})</script>"""
    write(start,page+"</html>")
    print("技能",BASE,"\n台账",HOME/"study.db","\n学习目录",root,"\n开始复习",start)
    for label,path,anchor in links:
        print(label,path)
    print("自动分段",plan.get("autoRhythm") is True,"学习速查",prefs.get("enabled") is True)
    print("定时任务由宿主配置，安装未创建任务。")
    runpy.run_path(str(BASE/"scripts/onboarding.py"))["show"](HOME)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent",choices=("codex","dsh","tokenworks"),help="复制到指定宿主的标准个人技能目录")
    parser.add_argument("--root",type=Path,help="本人指定的私人学习根目录")
    parser.add_argument("--course",action="append",default=[],help="已确认的课程简称或 简称=子目录，可重复")
    parser.add_argument("--enable-views",action="store_true",help="为已有配置开启自动分段与速查")
    parser.add_argument("--no-demo",action="store_true",help="不创建演示")
    parser.add_argument("--offline",action="store_true",help="只检查本地组件，不下载缺少的依赖")
    parser.add_argument("--enable-renderers",action="store_true",help="为旧配置显式启用公式和 PDF 预览")
    args=parser.parse_args()
    require(sys.version_info>=(3,10),"需要 Python 3.10 或更高版本")
    for name in FILES:
        require((BASE/name).resolve().is_relative_to(BASE) and (BASE/name).is_file(),"安装包不完整 "+name)
    if args.agent:
        install(args.agent)
    initialize(args)


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf8")
    try:
        main()
    except (ValueError, OSError, TypeError, KeyError, AttributeError) as e:
        sys.exit("初始化未完成，请核对后重试。"+str(e))
