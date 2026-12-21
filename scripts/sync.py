"""Local multi-session study ledger. Python 3.10+, standard library only."""
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import unquote

HOME = Path(os.environ.get("FINALS_HOME", Path.home() / ".finals-sync"))
NOW = datetime.now()
TODAY = NOW.date()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def day(s):
    d = date.fromisoformat(s)
    check(str(d) == s, "日期请用 YYYY-MM-DD")
    return d


def minute(t):
    x = datetime.strptime(t, "%H:%M")
    check(x.strftime("%H:%M") == t, "请用 HH:MM")
    return x.hour * 60 + x.minute


def slots(value):
    end = 0
    for block in value.split("|") if value else []:
        times, task = block.strip().split(maxsplit=1)
        a, b = map(minute, times.split("-"))
        check(end <= a < b, "时段重叠或次序错误")
        end = b
        yield a, b, times, task


def validate(k, x):
    kind, name = k.split("/", 1)
    check(name.strip() and kind in "日 科 约束 进度 周 依据 考试 候选 考时 目标 掌握 完成 状态 关联 已读".split(), "未知键")
    if kind == "日":
        day(name)
        list(slots(x))
    if not x:
        return
    if kind in ("考试", "目标"):
        day(x)
    if k in ("约束/定时复盘","约束/定时备课") and x not in ("关闭","稍后"):
        minute(x)
    if (k=="约束/复习日期" or k.startswith("约束/复习日期/")) and x not in ("待定","稍后"):
        start,end=x.split()
        check(day(start)<=day(end),"复习开始日不能晚于结束日")
    if kind == "候选":
        for d in x.split(","):
            day(d)
    if kind == "考时":
        list(slots(x+" exam"))
        check(len(x)==11 and "|" not in x, "考时格式 HH:MM-HH:MM")
    if kind == "掌握":
        course, topic = name.split("/", 1)
        level, weight, minutes, tested, evidence = x.split(maxsplit=4)
        check(course and topic and level in "0 1 2 3 4".split() and weight in ("1","2","3")
              and 0 <= int(minutes) <= 9999 and day(tested) <= TODAY and evidence.strip(),
              "掌握值应为 级别0-4 权重1-3 剩余分钟 评估日期 依据")
    if kind=="状态" and x:
        d,start = name.split("/")
        day(d)
        minute(start)
        if x.startswith("暂停至 "):
            check(len(x.split())>=2,"缺少恢复时间")
            minute(x.split()[1])
    if kind == "完成":
        d, start = name.split("/")
        check(day(d) <= TODAY and minute(start) >= 0, "不能提前完成未来日期")


def platform_name(value):
    check(isinstance(value, str) and 0 < len(value) <= 40 and
          all(ch.isalnum() or ch in "_-" for ch in value), "平台名仅支持文字、数字、下划线和短横线")
    return {"dsh":"DSH", "tokenworks":"TokenWorks", "词元工坊":"TokenWorks",
            "codex":"Codex"}.get(value.casefold(), value)


def source_name():
    if os.getenv("FINALS_SOURCE"):
        return platform_name(os.environ["FINALS_SOURCE"])
    # Infer only from the installed script location, never the course folder.
    names = {".dsh":"DSH", ".codex":"Codex", "tokenworks-desktop-harness":"TokenWorks"}
    parent = Path(__file__).resolve().parents[1].parent
    if parent.name.casefold() == "skills":
        return names.get(parent.parent.name.casefold(), "未标注")
    return "未标注"


def memories():
    seen = set()
    registered = set()
    for filename in ("courses.json", "sources.json"):
        config = HOME / filename
        if not config.exists():
            continue
        mapping = json.loads(config.read_text(encoding="utf-8-sig"))
        check(isinstance(mapping, dict), f"{filename} 须为对象")
        for course, paths in mapping.items():
            check(course.strip() and "/" not in course, "课程简称不能为空或含斜线")
            if filename == "courses.json":
                paths = {"": paths}
            check(isinstance(paths,dict) and paths, "sources.json 每科需要平台到路径的映射")
            for name, raw in paths.items():
                label = course if filename == "courses.json" else course+"/"+platform_name(name)
                check(isinstance(raw,str) and Path(raw).expanduser().is_absolute(),
                      f"{label} 需要绝对路径")
                path = Path(raw).expanduser()
                check(label not in seen, f"重复来源 {label}")
                seen.add(label)
                identity = (course, path)
                if identity in registered:
                    continue
                registered.add(identity)
                try:
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
                except OSError:
                    digest = "不可读"
                yield label, digest


def origins(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='origins'").fetchone():
        return {}
    return dict(db.execute("SELECT v,source FROM origins"))


def doctor(source):
    from contextlib import closing
    path = (HOME/"study.db").resolve()
    print("来源", source, "台账", path)
    check(path.is_file(), "未找到共享台账，先核对 FINALS_HOME")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        row = db.execute("SELECT v,stamp FROM log ORDER BY v DESC LIMIT 1").fetchone()
        print("最新版本", *(row or [0]), "最近写入", origins(db).get(row[0],"未标注") if row else "无")
    for label,digest in memories():
        print(label,digest)
    print("只读检查完成，未测试写权限")


def cutoff(s, c):
    candidates = s.get("候选/"+c)
    return s.get("考试/"+c) or (min(candidates.split(",")) if candidates else None)


def guard_schedule(s, old, delta):
    for k, value in s.items():
        if not value or not k.startswith("考时/"):
            continue
        c = k[3:]
        d = s.get("考试/"+c)
        check(d, "考时需要已确认考试日期")
        blocks = list(slots(s.get("日/"+d, "")))
        check(any(t==value and task in (c+"考试",c+" 考试") for _,_,t,task in blocks),
              f"必须保留 {d} {value} {c}考试，请在同次提交中更新日程")
    for k, x in delta.items():
        if not k.startswith("日/") or day(k[2:]) < TODAY:
            continue
        previous = set(slots(old.get(k,"")))
        for block in slots(x):
            if block in previous:
                continue
            task = block[-1]
            c = task.split()[0]
            limit = cutoff(s,c)
            if limit and k[2:] >= limit and task not in (c+" 考试", c+" 不可用", c+" 休息"):
                raise ValueError(f"{c} 已确认或最早候选考试日 {limit}，该科复习须排在此前")


def clock(n):
    return f"{n//60:02}:{n%60:02}"


def action(s, args, now):
    check(len(args) in (3,4), "act YYYY-MM-DD HH:MM-HH:MM 操作 [校验码]")
    d, times, op = args[:3]
    check(day(d)==now.date(), "已跨日，请重新读取日程")
    key = "日/"+d
    blocks = list(slots(s.get(key,"")))
    idx = next((i for i,r in enumerate(blocks) if r[2]==times),None)
    check(idx is not None, "课表已变，请刷新")
    a,b,_,task = blocks[idx]
    suffix = d+"/"+times[:5]
    status = "状态/"+suffix
    current = s.get(status,"")
    signature = hashlib.sha256((task+"\n"+current).encode()).hexdigest()
    if len(args)==4:
        check(args[3]==signature,"任务或状态已变化，请刷新")
    check(not any(word in task for word in ("考试","不可用","自留","机动","休息","午餐","晚餐","已完成","已取消")),
          "该时段不是可调整的学习任务")
    n = now.hour*60+now.minute
    check(not s.get("完成/"+suffix), "本节已完成")
    check(not current.startswith(("已取消","已收尾","已延期")) or op=="reopen","已结束，请先重新启用")
    stamp = clock(n)
    if op=="cancel":
        return {status:"已取消 "+stamp+" · "+task}
    if op=="reopen":
        check(n<b,"时段已过，请另排")
        return {status:""}
    if op=="finish":
        check(n>=a,"尚未开始")
        return {"完成/"+suffix:"本节结束 "+stamp+"，掌握待核实",status:"本节完成 "+stamp}
    if op=="stop":
        check(n>=a,"尚未开始")
        return {status:"已收尾 "+stamp+" · 待续 "+task}
    if op in ("start","resume"):
        check(a<=n<b,"当前不在本节时段内")
        check(op!="resume" or current.startswith("暂停至"),"当前未暂停")
        check(op!="start" or not current,"已有学习状态，请核实后再调整")
        return {status:("实际开始 " if op=="start" else "已恢复 ")+stamp}
    if op.startswith("pause"):
        minutes=int(op[5:])
        check(a<=n<b and 1<=minutes<b-n,"休息将超出本节，请缩短或先收尾")
        return {status:"暂停至 "+clock(n+minutes)+" · "+stamp+" 开始休息"}
    if op.startswith("extend"):
        minutes=int(op[6:])
        check(1<=minutes<=180 and a<=n<=b+10,"请在本节期间或结束后十分钟内延长")
        end=max(b,n)+minutes
        check(end<1440,"跨日请另排")
        if idx+1<len(blocks):
            nxt=blocks[idx+1]
            check(end<=nxt[0],f"与 {clock(nxt[0])} {nxt[3][:14]} 冲突，原安排不变")
        blocks[idx]=(a,end,times[:6]+clock(end),task)
        return {key:"|".join(t+" "+x for _,_,t,x in blocks),
                status:current if current.startswith("暂停至") else "延长至 "+clock(end)+" · "+stamp+" 调整"}
    raise ValueError("未知学习操作")


def report(s):
    available, days, topics, risks = {}, [], [], []
    now = NOW.hour * 60 + NOW.minute
    for key, val in sorted(s.items()):
        if val and key.startswith("候选/") and not s.get("考试/"+key[3:]):
            risks.append(f"{key[3:]} 考期未确认 · {val} · 按最早候选日倒排至 {day(min(val.split(',')))-timedelta(days=1)} 或更早目标日")
    for k, x in sorted(s.items()):
        if not x or not k.startswith("日/") or day(k[2:]) < TODAY:
            continue
        d = k[2:]
        for a, b, times, task in slots(x):
            course = task.split()[0]
            done = bool(s.get("完成/" + d + "/" + times[:5]))
            left = max(0, b - max(a, now if d == str(TODAY) else 0))
            label = "已完成" if done else "待核实" if not left else "进行中" if left < b-a else "计划"
            st = s.get("状态/"+d+"/"+times[:5],"")
            if not done and st.startswith(("已收尾","已取消","已延期")):
                label, left = st.split()[0], 0
            elif not done and st.startswith("暂停至 ") and left:
                until = minute(st.split()[1])
                label = "暂停至 "+clock(until) if now < until else "待恢复"
                left = min(left,max(0,b-until))
            days.append((d, times, task, label))
            if not done and left and not any(t in task for t in ("自留","考试","不可用","休息")):
                available.setdefault(course, []).append((d, left, times))
    for c, blocks in available.items():
        flagged = [(d,m,t) for d,m,t in blocks if cutoff(s,c) and d >= cutoff(s,c)]
        if flagged:
            detail = "、".join(f"{d} {t}" for d,_,t in flagged)
            risks.append(f"{c} 考试或最早候选日及之后仍有 {len(flagged)} 块，剩余 {sum(m for _,m,_ in flagged)} 分钟，请核对用途 · {detail}")
    demand = {}
    for k, x in s.items():
        if not x or not k.startswith("掌握/"):
            continue
        _, c, topic = k.split("/", 2)
        level, weight, mins, tested, evidence = x.split(maxsplit=4)
        l = int(level)
        due = day(tested) + timedelta(days=[0,1,1,3,7][l])
        deadline = min(filter(bool, [cutoff(s,c), s.get("目标/"+c)]), default=None)
        if cutoff(s,c) and day(cutoff(s,c)) < TODAY:
            continue
        if deadline:
            due = min(due, day(deadline) - timedelta(days=int(deadline == cutoff(s,c))))
        demand[c] = demand.get(c, 0) + int(mins)
        topics.append((c, topic, l, int(weight), int(mins), due, deadline, evidence))
    pressure, deficit = {}, {}
    for c, need in demand.items():
        cap = sum(m for d,m,_ in available.get(c, [])
                  if d < (cutoff(s,c) or "9999-12-31") and d <= (s.get("目标/"+c) or "9999-12-31"))
        pressure[c] = min(3, need / max(1, cap))
        deficit[c] = max(0, need - cap)
        if need > cap:
            risks.append(f"{c} 已录任务需 {need} 分钟，已排可用 {cap} 分钟，缺 {need-cap} 分钟")
    queue = []
    for c, topic, l, w, mins, due, limit, evidence in topics:
        gap = (day(limit)-TODAY).days if limit else None
        score = w*(5-l) + 4*pressure[c] + (10/max(1,gap) if gap is not None else 0) + (6 if due <= TODAY else 0)
        queue.append((round(score,2), c, topic, f"L{l}", str(due), mins, evidence))
    queue.sort(reverse=True)
    remaining = {(c,t): m for _,c,t,_,_,m,_ in queue}
    for d, m, times in available.get("机动", []):
        for _, c, topic, _, due, mins, _ in queue:
            if d >= (cutoff(s,c) or "9999-12-31") or d > (s.get("目标/"+c) or "9999-12-31"):
                continue
            used = min(m, deficit[c], remaining[c,topic])
            if used:
                risks.append(f"建议 {d} {times} 机动块优先补 {c} {topic}，最多 {used} 分钟")
                deficit[c] -= used
                remaining[c,topic] -= used
                break
    for c,missing in deficit.items():
        if missing:
            risks.append(f"{c} 机动后仍缺 {missing} 分钟，需调配或缩减范围")
    return days, queue, risks


def board(s, version, days, queue, risks, authors, pace_path=None):
    def table(head, rows):
        return ("<div><table><tr>" + "".join(f"<th>{h}</th>" for h in head.split()) + "</tr>" +
                "".join("<tr>"+"".join(f"<td>{escape(str(x))}</td>" for x in row)+"</tr>" for row in rows)
                + "</table></div>")
    today = [row for row in days if row[0] == str(TODAY)]
    counts = [("今日完成",f"{sum(r[-1]=='已完成' for r in today)} / {len(today)}"),
              ("到期诊断与复测",sum(r[4]<=str(TODAY) for r in queue)),("已评估知识点",len(queue))]
    page = """<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>复习总览</title><style>
body{max-width:1040px;margin:auto;background:#f4f6f1;color:#183632;font:16px/1.6 system-ui;padding:4vw}
header{letter-spacing:2px;color:#337970}section{display:flex;gap:12px;flex-wrap:wrap}
article,div{background:white;border-radius:14px;overflow:auto}article{padding:18px;flex:1;min-width:110px}
b{display:block;font-size:28px;color:#097362}h2{margin-top:32px;font-size:19px}
table{border-collapse:collapse;width:100%;text-align:left}td,th{padding:12px;border-bottom:1px solid #edf1ee}
th{background:#174c47;color:white;white-space:nowrap}td:first-child,td:nth-child(2){white-space:nowrap}
p{color:#915513}summary{cursor:pointer;margin:22px 0}</style><body>"""
    page += f"<header>FINALS / {NOW:%Y.%m.%d · %H:%M} · v{version}</header><h1>复习总览</h1><section>"
    page += "".join(f"<article>{k}<b>{x}</b></article>" for k,x in counts)+"</section>"
    page += "".join(f"<p>{escape(x)}</p>" for x in risks)
    if pace_path:
        page += f'<p><a style="color:#076c61;font-weight:bold" href="{escape(pace_path.as_uri())}">打开今日各节节奏与随堂资料 ↗</a></p>'
    page += "<h2>今天</h2>"+(table("日期 时段 内容 状态",today) if today else "今天暂无安排")
    page += "<h2>优先队列</h2>"+(table("优先分 课程 知识点 掌握 复测 剩余分钟 依据",queue) if queue else "尚无评估证据，掌握度未知")
    courses = sorted({k.split("/")[1] for k in s if s[k] and k.startswith(("科/","掌握/","进度/","考试/","候选/","考时/","目标/"))})
    overview = []
    for c in courses:
        items = [x.split(maxsplit=4) for k,x in s.items() if x and k.startswith("掌握/"+c+"/")]
        total = sum(minute(t[6:])-minute(t[:5]) for d,t,task,label in days
                    if (day(d)-TODAY).days < 7 and task.split()[0]==c and label in ("计划","进行中")
                    and not any(word in task for word in ("自留","考试","不可用","休息")))
        passed = sum(int(x[0])>=3 for x in items)
        overview.append((c, s.get("考试/"+c) or "待确认",s.get("目标/"+c) or "—",
                         f"{total//60}h {total%60}m",f"{passed} / {len(items)}" if items else "未知"))
    page += "<h2>各科概览</h2>"+table("课程 考试 目标日 7天排课含当前整块 独立通过/已评估",overview)
    page += "<h2>断点与期限</h2>"+table("项目 记录 最后写入",[(k,x,authors.get(k,"未标注")) for k,x in sorted(s.items()) if x and k.startswith(("进度/","关联/","考试/","候选/","考时/","目标/"))])
    page += "<details><summary>展开后续日程</summary>"+table("日期 时段 内容 状态",days[len(today):])+"</details>本地快照 · 每次同步后重新打开或刷新页面</body></html>"
    tmp = HOME / f"board-{os.getpid()}.tmp"
    tmp.write_text(page,encoding="utf-8")
    tmp.replace(HOME / "index.html")


def daily(args):
    import argparse
    from contextlib import closing
    from collections import Counter

    parser = argparse.ArgumentParser(description="按台账所在地的本地自然日生成学习日报")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--date", type=day, default=TODAY - timedelta(days=1))
    options = parser.parse_args(args)
    root = options.root.expanduser().resolve()
    check(root.is_dir(), "请指定已存在的学习工作区")
    d = options.date
    check(d <= TODAY, "无法复盘未来日期")
    path = root / f"学习日报-{d}.md"
    if path.exists():
        check(path.is_file() and not path.is_symlink(), "报告路径异常")
        print("已存在，保留原文件", path)
        return
    source = (HOME / "study.db").resolve()
    check(source.is_file(), "未找到台账，请先运行 sync.py 并登记计划")
    state, updates = {}, []
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        labels = origins(db)
        authors = {}
        for version, stamp, payload in db.execute(
                "SELECT v,stamp,changes FROM log WHERE stamp < ? ORDER BY v",
                (str(d + timedelta(days=1)),)):
            change = json.loads(payload)
            author = labels.get(version, "未标注")
            authors.update(dict.fromkeys(change, author))
            state.update(change)
            if stamp[:10] == str(d):
                updates.extend((stamp[11:16], author, k, v) for k,v in change.items()
                               if k.startswith(("状态/","进度/","掌握/","考试/","候选/","考时/","目标/","约束/","关联/")))

    def clean(value):
        import re
        return re.sub(r"([\\|*_`\[\]~])", r"\\\1", escape(" ".join(value.split())))

    rows, minutes, done = [], 0, 0
    subjects = Counter()
    for a,b,t,task in slots(state.get(f"日/{d}", "")):
        if any(word in task for word in ("考试","自留","不可用","休息","机动")):
            rows.append(f"| {t} | {clean(task)} | 不计学习时长 |")
            continue
        st = state.get(f"状态/{d}/{t[:5]}","")
        if st.startswith(("已取消","已延期")):
            rows.append(f"| {t} | {clean(task)} | {clean(st)} |")
            continue
        minutes += b-a
        subjects[task.split()[0]] += b-a
        key = f"完成/{d}/{t[:5]}"
        evidence = state.get(key)
        if evidence:
            evidence = authors[key]+" · "+evidence
        done += bool(evidence)
        rows.append(f"| {t} | {clean(task)} | {clean(evidence) if evidence else clean(st or '待核实')} |")
    body = [f"# 学习日报 · {d}", "", f"计划学习 {minutes} 分钟 · 有完成记录 {done} 块",
            "按当日台账快照统计。计划时间不代表实际投入，待核实不代表未完成。", "",
            "## 分科计划", "", " · ".join(f"{clean(c)} {m} 分钟" for c,m in subjects.items()) or "未登记学习时段",
            "", "## 日程与完成依据", "", "| 时段 | 安排 | 记录 |", "| --- | --- | --- |",
            *(rows or ["| — | 暂无日程 | — |"]), "", "## 当日进度与约束变更", ""]
    body.extend([f"- {time} · {clean(author)} · {clean(k)} · {clean(x) or '已清除'}" for time,author,k,x in updates] or ["暂无相关变更。"])
    body.extend(["", "## 次日已有安排", ""])
    body.extend([f"- {t} {clean(task)}" for _,_,t,task in slots(state.get(f"日/{d+timedelta(days=1)}",""))]
                or ["尚未排课。"])
    with path.open("x", encoding="utf-8") as out:
        out.write("\n".join(body)+"\n")
    print(path)




def pdf_pages(label, page):
    """Only a page range can extend a link. Question numbers and years cannot."""
    for lo, hi in re.findall(r"(?:第|PDF)\s*(\d+)\s*[-–—~至～]\s*(\d+)\s*页", label, re.I):
        if int(lo) == page:
            check(page <= int(hi) < page + 16, "页码范围倒置或超过 16 页，请分段")
            return range(page, int(hi) + 1)
    return [page]


def page_key(path, number):
    st = path.stat()
    key = json.dumps([str(path), number, st.st_mtime_ns, st.st_size])
    return hashlib.sha256(key.encode()).hexdigest() + ".jpg"


def figure_data(root, book, text):
    """Resolve only explicitly assigned PNGs beside this lesson. Reserve their layout."""
    import re
    images = {}
    folder = book.resolve().parent / "figures"
    for key in re.findall(r"!\[[^]\n]+\]\(([^)\n]+)\)", text):
        try:
            if not re.fullmatch(r"figures/[\w-]+\.png", key):
                raise ValueError("请使用 figures/图名.png")
            path = (folder / key[8:]).resolve()
            if path.parent != folder or not path.is_relative_to(root.resolve()) or not path.is_file():
                raise ValueError("文件缺失或越界")
            with path.open("rb") as stream:
                head = stream.read(24)
            w, h = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" or not (0 < w <= 12000 and 0 < h <= 12000):
                raise ValueError("检查 PNG 尺寸和格式")
            images[key] = [path.as_uri(), w, h]
        except (ValueError, OSError, RuntimeError) as exc:
            print("配图待核", book.name, key, exc)
    return ' data-figures="' + escape(json.dumps(images)) + '"' if images else ""


def automatic_steps(root, d, task, courses, minutes):
    """Optional fallback for scheduled lessons without a reviewed step plan."""
    name, _, topic = task.partition(" ")
    files = {}
    if name in courses:
        folder = Path(courses[name]).parent / "备课" / d
        for label in ("讲义", "练习", "答案", "讲评补页"):
            file = folder / (label + ".md")
            if file.is_file() and file.resolve().is_relative_to(root):
                files[label] = (label, str(file), 0)
    steps = []
    if not files:
        steps.append([minutes, topic or "按计划学习", "据实记录学习断点", []])
    elif minutes < 15 or not ("练习" in files and "答案" in files):
        steps.append([minutes, topic or "阅读随堂资料", "记录疑问和下一步", list(files.values())])
    else:
        rest = 5 if minutes >= 55 else 0
        intro = (minutes-rest)//4 if "讲义" in files else 0
        review = (minutes-rest)//3
        if intro:
            steps.append([intro, "回顾本节要点", "写下要解决的问题", [files["讲义"]]])
        steps.append([minutes-rest-intro-review, "独立练习", "保留独立作答", [files["练习"]]])
        if rest:
            steps.append([rest, "休息", "离开屏幕", []])
        steps.append([review, "核对与复测", "标记第一处困难", [files[k] for k in ("答案","讲评补页") if k in files]])
    return {"title": topic or name, "embed": bool(files), "steps": steps,
            "goal": "自动分段 · 以本节资料为准" if files else "已排课 · 尚无本节资料"}


def pace(root, d, version, state, courses, cfg, collect=None):
    """Build a dated lesson navigator from reviewed, relative-duration steps."""
    import tempfile
    path = root / f"{d}-本节节奏.html"
    marker = "<!doctype html><!-- finals-sync:pace -->"
    if path.is_symlink() or (path.exists() and not path.read_text(encoding="utf8").startswith(marker)):
        print("保留非托管节奏页", path)
        return {}
    tasks = list(slots(state.get("日/"+d, "")))
    specs = cfg.get("rhythm", {}).get(d, {})
    if not isinstance(specs, dict):
        print("节奏待补",d,"需要按任务名配置")
        specs = {}
    cards, tabs, ready = [], [], {}
    pages = set()
    root = root.resolve()

    def request(label, file, number):
        check(file.is_relative_to(root) and file.is_file() and file.suffix.lower()==".pdf"
              and number > 0, "PDF 文件或页码无效")
        requested.update((file, n) for n in pdf_pages(label, number))

    def ref(label, file, page=0):
        file = (root / file).resolve()
        if not file.is_relative_to(root.resolve()) or not file.is_file() or file.suffix.lower() not in (".md",".pdf",".docx",".pptx",".png",".jpeg",".jpg",".txt"):
            raise ValueError("资料不可用 "+file.name)
        if type(page)!=int or page<0 or (page and file.suffix.lower()!=".pdf"):
            raise ValueError("文件页设置错误")
        if page:
            request(label, file, page)
        uri = file.as_uri() + ("#page="+str(page) if page else "")
        return '<a target="_blank" rel="noopener" href="'+escape(uri)+'">'+escape(label)+'</a>'
    def reader(name, p):
        p = p.resolve()
        check(p.parent in allowed and p.is_file() and p.suffix.lower()==".md", "请核对备课文件")
        check(p not in included, "重复嵌入备课文件")
        included.add(p)
        text = p.read_text(encoding="utf-8-sig")
        for label, uri, n in re.findall(r"\[([^\]\n]+)\]\(([^)\n]+?\.pdf)#page=(\d+)\)", text, re.I):
            file = unquote(uri)
            if not file.startswith(("//", "\\")) and "://" not in file:
                request(label, (p.parent/file).resolve(), int(n))
        ident = f"{tag}-b{len(books)+1}"
        return (f'<details id="{ident}" data-file="{escape(p.as_uri())}" data-label="{escape(name)}"{figure_data(root,p,text)}>'
                f'<summary>{escape(name)}</summary><article>{escape(text)}</article></details>')
    for start, end, period, task in tasks:
        item = specs.get(task)
        auto = cfg.get("autoRhythm") is True and task not in specs
        key = d+"/"+period[:5]
        status = state.get("状态/"+key) or state.get("完成/"+key) or "已排"
        if any(w in task+status for w in ("取消","延期","不可用","机动","自留","缺席","休息","考试")):
            continue
        try:
            if auto:
                item = automatic_steps(root,d,task,courses,end-start)
            if not item:
                continue
            check(isinstance(item["title"],str) and item["title"].strip() and isinstance(item["goal"],str), "需要标题与目标")
            check(sum(t==task for *_,t in tasks)==1, "当天任务名重复，请加序号")
            course = task.split()[0]
            tag = "s"+period[:5].replace(":","")
            cur, rows, books = start, [], []
            requested, allowed, included = set(), set(), set()
            for minutes, action, result, refs in item["steps"]:
                check(type(minutes)==int and 0<minutes<=end-cur and action and result, "检查动作、产出和分钟")
                stop = cur + minutes
                links = "　".join(ref(*v) for v in refs)
                if auto and not item["embed"]:
                    links = "待备课"
                check(links or "休息" in action, "缺少步骤来源")
                rows.append(f'<div class="row" data-a="{cur}" data-b="{stop}"><time>{clock(cur)}–{clock(stop)}</time><div><b>{escape(action)}</b><small>{escape(result)}</small></div><div>{links}</div></div>')
                cur = stop
            check(cur==end, f"需 {end-start} 分，实际 {cur-start} 分")
            # Never copy private notes into a page without explicit opt-in.
            check(isinstance(item.get("also", []), list), "also 应为科目数组")
            for subject in dict.fromkeys([course]+item.get("also", [])) if item.get("embed") is True else []:
                folder = (Path(courses[subject]).parent/"备课"/d).resolve()
                check(folder.is_relative_to(root), "备课目录超出学习根目录")
                allowed.add(folder)
                for title in ("讲义","练习","答案","讲评补页"):
                    src = folder/(title+".md")
                    if src.is_file():
                        books.append(reader(subject+" · "+title,src))
            if item.get("embed") is True:
                check(isinstance(item.get("books", []), list), "books 应为文件数组")
                for extra in item.get("books", []):
                    src = (root/extra).resolve()
                    books.append(reader(src.stem, src))
            heading = "<h3>随堂资料</h3>" if books else ""
            title, goal = escape(item["title"]), escape(item["goal"])
            tabs.append(f'<a href="#{tag}"><time>{period.replace("-","–")}</time>{escape(course)} · {title}</a>')
            cards.append(f'<section id="{tag}" data-task="{escape(task)}" data-a="{start}" data-b="{end}"><small>{escape(course)}　/　{period}　·　{end-start} 分钟　·　{escape(status)}</small><h2>{title}</h2><p>{goal}</p><div class="sheet">{"".join(rows)}</div>{heading}{"".join(books)}</section>')
            pages.update(requested)
            ready[period] = (path, tag, item["title"])
            if collect is None:
                print("本节节奏", d, period, task, str(path)+"#"+tag)
        except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
            if collect is not None:
                raise ValueError(f"{period} 节奏待补 {exc}") from exc
            print("节奏待补",d,period,task,exc)
    if collect is not None:
        collect.update(pages)
        return ready
    if not ready and not path.exists():
        return {}
    page = marker+"""<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>本节节奏 · """+d+"""</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:1080px;padding:30px 4% 80px;color:#183a35;background:#f3f5f0;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif}
header,footer{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;color:#5e706b;font-size:14px;gap:10px}
h1{font-size:32px;margin:18px 0}h2{font-size:26px;margin:4px 0}h3{font-size:18px;margin:24px 0 10px}
p{margin:4px 0 18px;color:#455d58}a{color:#076c61;text-underline-offset:4px;text-decoration-color:#9cc7bc}a:hover{color:#994612}
nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-bottom:28px}
nav a,details,.sheet{background:white;border:1px solid #dae3dc;border-radius:14px}
nav a{padding:12px 16px;text-decoration:none;font-weight:600}nav a[aria-current=true]{background:#134e47;color:white}
time{font:600 14px/1.8 Consolas,monospace;display:block;font-variant-numeric:tabular-nums}
nav time{font-weight:400}small{display:block;font-size:14px;color:#586f69}
.sheet{overflow:hidden}.row{display:grid;grid-template-columns:120px 1.35fr 1fr;gap:12px;padding:15px 20px;align-items:center}
.row+.row{border-top:1px solid #e5ece7}.row>div:last-child{font-size:14px}.row.live{background:#fff5d9;box-shadow:inset 4px 0 #db9124}.live time:after{content:"  当前";color:#945111;display:block}
details{padding:10px 16px;margin-bottom:7px}summary{cursor:pointer;font-weight:600}details[open] summary{margin-bottom:12px}
article{max-width:760px;margin:12px auto;font:17px/1.95 system-ui;overflow-wrap:anywhere;white-space:pre-wrap}
article strong{color:#096458}article h3{margin:8px 0 6px;scroll-margin:32px}details{scroll-margin:24px}.up{position:fixed;right:4%;bottom:22px;background:#134e47;color:white;border-radius:28px;padding:8px 16px;font-size:14px}.up[hidden]{display:none}article .eq{display:block;overflow-x:auto;padding:10px 0}math{font-size:1.13em}
footer{margin-top:24px}button{font:inherit;background:none;color:#126655;border:0;cursor:pointer;padding:0}
@media(max-width:680px){body{padding:17px 14px}nav{grid-template-columns:1fr 1fr;gap:6px}nav a{font-size:13px;padding:10px}.row{display:block;padding:12px 16px}.row>div:last-child{margin-top:5px}.live time:after{display:inline}h2{font-size:22px}}
</style><body data-date=""" + '"'+d+'" data-version="'+str(version)+'">' + f'<header><span>课程复习　/　{d}　·　v{version}</span><button onclick="follow()">按时间定位 ↗</button></header><h1>本节节奏</h1><nav>{"".join(tabs)}</nav><div id="hint"></div>'+("".join(cards) or "安排已更新，暂无核实过的分段。")+f'<footer><span>文件页从 1 开始 · 更新后请刷新</span><a href="{escape((HOME/"index.html").as_uri())}">全局看板 ↗</a></footer>'
    if cfg.get("localKatex") is True:
        import runpy
        mathfile = runpy.run_path(str(Path(__file__).with_name("renderers.py")))["mathfile"](HOME,cfg)
        if mathfile:
            page += '<script src="'+escape(mathfile.as_uri())+'"></script>'
    page += r"""
<script>
const blocks=[...document.querySelectorAll('section')],tabs=[...document.querySelectorAll('nav a')],hint=document.querySelector('#hint')
function follow(){history.replaceState(null,'',location.href.split('#')[0]);paint()}
function paint(){
 const now=new Date(),day=[now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-')
 const t=day===document.body.dataset.date?60*now.getHours()+now.getMinutes():-1
 const active=e=> +e.dataset.a<=t && t<+e.dataset.b
 const pin=blocks.find(e=>'#'+e.id===location.hash.split('-b')[0])
 const target=pin||blocks.find(e=>t<+e.dataset.b)||blocks.at(-1)
 hint.textContent=location.hash&&!pin?'这个时段已调整，请按新时间选择。':''
 blocks.forEach((e,i)=>{e.hidden=e!==target;tabs[i].setAttribute('aria-current',String(!e.hidden))})
 document.querySelectorAll('.row').forEach(e=>e.classList.toggle('live',active(e)))
}
tabs.forEach(a=>a.onclick=ev=>{ev.preventDefault();history.pushState(null,'',a.hash);paint();scrollTo(0,0)})
onhashchange=paint;onpopstate=paint;paint();setInterval(paint,15000)
document.querySelectorAll('details').forEach(box=>box.ontoggle=()=>{
 const el=box.querySelector('article');if(!box.open||el.dataset.ready)return
 const src=el.textContent.split('\n').filter(line=>!line.startsWith('# ')).join('\n').trim();el.replaceChildren();el.dataset.ready='1'
 const add=(type,t)=>{const x=document.createElement(type);x.textContent=t;el.append(x);return x}
 const figures=JSON.parse(box.dataset.figures||'{}')
 for(const chunk of src.split(/(\$\$[\s\S]*?\$\$|\$[^$\n]+\$|!?\[[^\]\n]+\]\([^\n)]*\)|^#{1,4} [^\n]+|\*\*[^*\n]+\*\*)/gm)){
 if(!chunk)continue; else if(chunk.startsWith('$')&&window.katex){const block=chunk.startsWith('$$'),n=block?2:1,x=add('span',chunk);if(block)x.className='eq'
 try{katex.render(chunk.slice(n,-n),x,{displayMode:block,output:'mathml',trust:false,throwOnError:true})}catch{ x.textContent=chunk }}
 else if(/^#{1,4} /.test(chunk))add('h3',chunk.replace(/^#+ /,''))
 else if(chunk.startsWith('**'))add('strong',chunk.slice(2,-2))
 else if(chunk.startsWith('![')){
  const [caption,key]=chunk.slice(2,-1).split(']('), data=figures[key]
  if(!Array.isArray(data)){add('small','配图待核 · '+caption);continue}
  const [uri,w,h]=data,fig=add('figure',''),a=document.createElement('a'),pic=new Image(w,h)
  a.href=uri;a.target='_blank';a.rel='noopener';a.title='点击放大示意图'
  pic.alt=caption;pic.style.cssText='width:100%;height:auto;display:block;cursor:zoom-in'
  fig.style.cssText='margin:8px auto;max-width:860px;white-space:normal'
  const label=document.createElement('figcaption')
  label.textContent=caption;label.style.cssText='font-size:15px;line-height:1.6;color:#36534e'
  pic.onerror=()=>{a.textContent='配图加载失败，请检查原图'}
  a.append(pic);fig.append(a,label);pic.src=uri
 }
 else if(/^\[.*\]\(/.test(chunk)){
  const [label,u]=chunk.slice(1,-1).split(']('),link=add('a',label)
  let url;try{url=new URL(/^[A-Za-z]:\//.test(u)?'file:///'+u:u,box.dataset.file)}catch{continue}
  if(url.protocol==='file:'&&!url.host){link.href=url.href;link.target='_blank';link.rel='noopener'}
 }
 else el.append(document.createTextNode(chunk.replace(/^\n+(?=.)/s, m=>el.lastElementChild?.tagName==="H3" && el.lastChild===el.lastElementChild?"":m)))
 }
})
const up=document.createElement('button');up.textContent='↑ 回到节奏';up.className='up';up.hidden=true;document.body.append(up)
let last
up.onclick=()=>{if(last&&last.offsetParent)last.scrollIntoView({block:'center'});else scrollTo(0,0);up.hidden=true}
addEventListener('scroll',()=>up.hidden=scrollY<380)
addEventListener('load',()=>{if(location.hash)scrollTo(0,0)})
blocks.forEach(panel=>panel.querySelectorAll('.row a').forEach(a=>{
 const book=[...panel.querySelectorAll('details')].find(b=>b.dataset.file===a.href)
 if(!book)return
 a.onclick=e=>{
  if(e.ctrlKey||e.metaKey||e.shiftKey)return
  e.preventDefault();last=a
  panel.querySelectorAll('details[open]').forEach(b=>{if(b!==book)b.open=false})
  book.open=true;book.ontoggle()
  const id=a.textContent.match(/(?:^|[\s·])([A-Z]\d*|§\d+)(?=$|[\s/·、，–—-])/)
  const target=id&&[...book.querySelectorAll('h3')].find(h=>h.textContent.trim().split(/[\s、.．｜|：:]+/)[0]===id[1])
  ;(target||book).scrollIntoView({block:'start'})
 }
}))
</script></body></html>"""
    pictures = []
    cache = HOME/"lesson-pages"
    if not cache.is_symlink():
        for file, n in sorted(pages):
            image = cache/page_key(file, n)
            if not image.is_file():
                image = image.with_suffix(".png")
            if image.is_file() and not image.is_symlink():
                pictures.append([file.as_uri()+f"#page={n}", image.as_uri()])
    template = Path(__file__).with_name("lesson_reader.html")
    if cfg.get("_study_index_path"):
        page = page.replace('<button onclick="follow()">', '<a href="学习速查.html">学习速查 ↗</a><button onclick="follow()">', 1)
    if template.is_file():
        data = json.dumps(pictures, ensure_ascii=True).replace("<", r"\u003c")
        viewer = template.read_text(encoding="utf8").replace("%%PAGES%%", data)
        page = page.removesuffix("</body></html>")+viewer+"</body></html>"
    if not path.exists() or path.read_text(encoding="utf8")!=page:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=root,delete=False) as f:
            f.write(page)
        Path(f.name).replace(path)
    return ready






def plans(state, version):
    """Publish opt-in local views while the version check holds the DB lock."""
    import tempfile
    from urllib.parse import quote
    config = HOME / "plan.json"
    if not config.is_file():
        return
    cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    root = Path(cfg["root"]).expanduser()
    check(root.is_absolute() and root.is_dir(), "请核对 plan.json 的绝对根目录")
    today = str(TODAY)
    full, current = root/"期末复习总计划.md", root/"今日学习计划.md"
    begin, end = "<!-- finals-sync:plan -->", "<!-- /finals-sync:plan -->"

    def link(title, p):
        return f"[{title}]({quote(p.as_posix(),safe='/:')})"

    def cell(value):
        return " ".join(value.splitlines()).replace("|", "｜").replace("<", "&lt;")

    def publish(path, lines):
        old = ""
        check(not path.is_symlink(), f"拒绝写入符号链接 {path}")
        if path.exists():
            old = path.read_text(encoding="utf-8")
            check(old.count(begin)==old.count(end)==1 and old.index(begin)<old.index(end),
                  f"保留非托管文档 {path}，请先核对文件")
        body = begin+"\n"+"\n".join(lines)+"\n"+end
        data = old.split(begin)[0]+body+old.split(end)[1] if old else body+"\n"
        if data == old:
            return
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as f:
                tmp = Path(f.name)
                f.write(data)
            tmp.replace(path)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)

    courses = json.loads((HOME/"courses.json").read_text(encoding="utf-8-sig")) if (HOME/"courses.json").is_file() else {}
    routes = {c: Path(p) for c,p in cfg.get("routes",{}).items() if Path(p).is_file()}
    dates = sorted(k[2:] for k,x in state.items() if k.startswith("日/") and x)
    header = f"台账 v{version} · {today} · 以共享日表为准。自动区域外可写笔记。"
    overview = ["# 期末复习总计划", "", link("今日学习计划", current)+" · "+header, ""]
    if routes:
        overview += ["各科路线　"+"　".join(link(c,p) for c,p in routes.items()), ""]
    for k,x in sorted(state.items()):
        kind,_,c = k.partition("/")
        if not x or kind not in ("考试","候选") or (kind=="候选" and state.get("考试/"+c)):
            continue
        target = state.get("目标/"+c)
        overview.append(f"- **{cell(c)}**　{kind} {cell(x)} {cell(state.get('考时/'+c,''))}" +
                        (f" · 复习目标 {target}" if target else ""))
    if cfg.get("note"):
        overview += ["",cell(cfg["note"])]
    overview += ["", "时间与状态取自台账。细目按日期和任务匹配，调换课程后不沿用原时段的内容。", ""]

    schedules = {}
    cfg.pop("_study_index_path", None)
    indexer = Path(__file__).with_name("lesson_index.py")
    if (HOME/"study-index.json").is_file() and indexer.is_file():
        import runpy
        try:
            tools = runpy.run_path(str(indexer))
            prefs = tools["settings"](HOME)
            out = root/"学习速查.html"
            if prefs and not out.is_symlink() and (not out.exists() or tools["read"](out).startswith(tools["MARKER"])):
                cfg["_study_index_path"] = out
            elif prefs:
                print("保留非托管的学习速查页")
        except (OSError, ValueError) as exc:
            print("速查配置待核对", exc)
    rhythm = cfg.get("rhythm",{})
    if not isinstance(rhythm,dict):
        print("节奏待补：rhythm 应按日期配置")
        rhythm = {}
        cfg["rhythm"] = {}
    for d in sorted(set([today]+dates+list(rhythm))):
        try:
            day(d)
        except ValueError:
            print("节奏待补：日期无效",d)
            continue
        if d >= today and (d in rhythm or cfg.get("autoRhythm") is True or (root/f"{d}-本节节奏.html").is_file()):
            try:
                schedules[d] = pace(root,d,version,state,courses,cfg)
            except (OSError, ValueError, TypeError) as exc:
                print("节奏待补", d, exc)
    def section(d):
        title = f"{d}　周{'一二三四五六日'[day(d).weekday()]}"
        nav = root/f"{d}-学习导航.md"
        out = ["## "+title+("　"+link("学习导航",nav) if nav.is_file() and not schedules.get(d) else ""), ""]
        if not state.get("日/"+d):
            return out+["暂无已登记时段。",""]
        out += ["| 时间 | 科目 | 学习内容与验收 | 资料 | 状态 |","|---|---|---|---|---|"]
        for _,_,t,task in slots(state["日/"+d]):
            c,_,topic = task.partition(" ")
            key = d+"/"+t[:5]
            status = state.get("状态/"+key) or state.get("完成/"+key) or ""
            if not status:
                status = next((w for w in ("缺席未做","已取消","已完成","已延期","自留","机动","考试") if w in task),
                              "待核实" if d<today else "已排")
            extra = cfg.get("details",{}).get(d,{}).get(task,"")
            desc = topic or ("应试" if c.endswith("考试") else "按原安排")
            if extra:
                desc = (topic+" · " if topic and topic not in ("阶段学习","推导做题") else "")+extra
            if state.get("考试/"+c) and d>state["考试/"+c]:
                desc, status = "考后旧安排，待复核用途", "待复核 · "+status
            refs = []
            if c in routes:
                refs.append(link("路线",routes[c]))
            if c in courses:
                folder = Path(courses[c]).parent/"备课"/d
                for name in ("讲义","练习","答案","讲评补页"):
                    file = folder/(name+".md")
                    if file.is_file():
                        refs.append(link(name,file))
                        if d==today:
                            print("本日资料",c,name,file)
            if t in schedules.get(d,{}) and not status.startswith("待复核"):
                dest,tag,title = schedules[d][t]
                if d == today:
                    desc = title
                refs = [link("本节节奏",dest)[:-1]+"#"+tag+")"]+refs
            out.append("| "+" | ".join(map(cell,[t,c,desc," · ".join(refs) or "—",status]))+" |")
        return out+[""]

    now = section(today)
    for d in dates:
        overview.extend(now if d==today else section(d))
    if cfg.get("_study_index_path"):
        try:
            index = tools["publish"](root, HOME, TODAY, prefs)
            overview.insert(3, link("学习速查", index))
            now.insert(0, link("学习速查", index)+"\n")
            print("学习速查", index)
        except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
            print("速查刷新失败", exc)
    publish(full,overview)
    publish(current,["# 今日学习计划", "", link("期末复习总计划",full)+" · "+header,""]+now)
    print("今日学习计划",current)
    print("期末复习总计划",full)
    if schedules.get(today):
        return root/f"{today}-本节节奏.html"


def main(args):
    if args[:1] == ["--source"]:
        check(len(args)>=2, "缺少平台名")
        source = platform_name(args[1])
        args = args[2:]
    else:
        source = source_name()
    check(HOME.is_absolute(), "FINALS_HOME 必须为绝对路径，避免各工作区创建独立台账")
    if args == ["doctor"]:
        return doctor(source)
    if args[:1] == ["daily"]:
        return daily(args[1:])
    is_action = args[:1] == ["act"]
    if is_action:
        check((HOME/"study.db").is_file(), "找不到原台账")
    HOME.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(HOME/"study.db", timeout=10)
    db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS log(v INTEGER PRIMARY KEY, stamp TEXT, changes TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS origins(v INTEGER PRIMARY KEY REFERENCES log(v), source TEXT NOT NULL)")
    labels, authors = origins(db), {}
    s, v = {}, 0
    for v, _, payload in db.execute("SELECT * FROM log ORDER BY v"):
        change = json.loads(payload)
        authors.update(dict.fromkeys(change, labels.get(v,"未标注")))
        s.update(change)
    if args == ["history"]:
        for row in db.execute("SELECT * FROM log ORDER BY v DESC LIMIT 10"):
            print(labels.get(row[0],"未标注"), *row)
        return
    if args == ["backup"]:
        db.commit()
        path = HOME / NOW.strftime("backup-%Y%m%d-%H%M%S-%f.db")
        with sqlite3.connect(path) as dest:
            db.backup(dest)
        print(path)
        return
    if is_action:
        patch = action(s,args[1:],datetime.now())
        args = [str(v)] + [value for pair in patch.items() for value in pair]
    delta = {}
    if args and args != ["brief"]:
        expected, *pairs = args
        check(int(expected)==v, "版本冲突，请重新读取并合并")
        check(pairs and len(pairs)%2==0, "需要键值对")
        delta = dict(zip(pairs[::2],pairs[1::2]))
        check(len(delta)*2==len(pairs), "重复键")
        for k,x in delta.items():
            validate(k,x)
        delta = {k:x for k,x in delta.items() if s.get(k,"") != x}
        if not delta:
            print("内容相同，未新增记录")
        for k,x in list(delta.items()):
            if k.startswith("日/"):
                new = {t[:5]:(t,task) for _,_,t,task in slots(x)}
                for _,_,t,task in slots(s.get(k,"")):
                    sk = "状态/"+k[2:]+"/"+t[:5]
                    if s.get(sk) and new.get(t[:5])!=(t,task) and not (is_action and sk in patch):
                        delta.setdefault(sk,"")
        old = s.copy()
        s.update(delta)
        guard_schedule(s,old,delta)
        for k,x in s.items():
            if x and k.startswith("完成/"):
                _, d, start = k.split("/")
                key = "日/"+d
                def lookup(data):
                    return next(((t,task) for _,_,t,task in slots(data.get(key,"")) if t.startswith(start)), None)
                check(lookup(s) and (not old.get(k) or lookup(old)==lookup(s)), "已完成时段不可移动或替换")
                check(d < str(TODAY) or start <= NOW.strftime("%H:%M"), "不能提前完成")
    days, queue, risks = report(s)
    hashes = dict(memories())
    for k,x in delta.items():
        if k.startswith("已读/") and x:
            check(x != "不可读" and hashes.get(k[3:]) == x, "记忆已变化或不可读，重新核对后再提交")
    for c,h in hashes.items():
        if h=="不可读" or s.get("已读/"+c)!=h:
            risks.append(f"核对 MEMORY.md · {c} · {h}")
    if delta:
        v += 1
        db.execute("INSERT INTO log VALUES(?,?,?)",(v,NOW.isoformat(timespec="seconds"),json.dumps(delta,ensure_ascii=False)))
        db.execute("INSERT INTO origins VALUES(?,?)", (v,source))
        authors.update(dict.fromkeys(delta,source))
    db.commit()
    print("版本",v,NOW.isoformat(timespec="minutes"),"当前平台",source)
    # Render outside the write lock. The version check below still gates publication.
    plan = HOME/"plan.json"
    if (delta or args == ["brief"]) and plan.is_file() and s.get("日/"+str(TODAY)):
        try:
            if json.loads(plan.read_text(encoding="utf-8-sig")).get("autoPdf") is True:
                import runpy
                runpy.run_path(str(Path(__file__).with_name("make_pages.py")))["generate"](str(TODAY),True)
        except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
            print("PDF 预览待补，保留原件链接", exc)
    try:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT max(v) FROM log").fetchone()[0] in (None,v):
            try:
                pace_path = plans(s,v)
            except (ValueError,OSError,KeyError,TypeError,AttributeError) as e:
                pace_path = None
                print("计划文档刷新失败，台账已读取或提交",e)
            board(s,v,days,queue,risks,authors,pace_path)
        db.commit()
    except (OSError,sqlite3.Error) as e:
        print("台账已读取或提交，看板刷新失败",e)
    if is_action:
        return
    for r in risks:
        print(r)
    for item in queue[:5]:
        print("优先分/科目/主题/等级/复测/剩余分钟/依据",*item)
    for k,x in sorted(s.items()):
        if not x or k.startswith("已读/"):
            continue
        if k.startswith("日/") and (day(k[2:])<TODAY-timedelta(days=1) or
                                  (args==["brief"] and day(k[2:])>TODAY+timedelta(days=1))):
            continue
        if args==["brief"] and k.startswith(("依据/","周/","掌握/","完成/")):
            continue
        if k.startswith(("状态/","进度/","掌握/","完成/")):
            print(k,x,"· 写入",authors[k])
        else:
            print(k,x)
    for d,t,task,label in days:
        if d==str(TODAY):
            print(label,t,task)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main(sys.argv[1:])
    except (ValueError,sqlite3.Error,OSError) as e:
        sys.exit(str(e))
