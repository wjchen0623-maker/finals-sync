"""Build an interactive, fictional walkthrough without writing any ledger entries."""
from datetime import datetime
from pathlib import Path
import runpy
import shutil

HERE = Path(__file__).resolve().parent
WHEN = datetime(2027, 6, 9, 14, 19)
DAY = WHEN.date().isoformat()
LESSON = DAY + "-本节节奏.html"
PAGES = ("index.html", LESSON, "学习速查.html")


def build(root):
    if root.is_symlink():
        raise ValueError("示例目录不可为链接")
    if root.exists():
        if not all((root/name).is_file() and not (root/name).is_symlink()
                   and "虚构演示" in (root/name).read_text(encoding="utf8") for name in PAGES):
            raise ValueError("示例目录已有其他文件或不完整，保留原目录。可用 --no-demo 跳过")
        return
    root.mkdir()
    # Use the real renderers in a private module namespace with a fixed demonstration clock.
    views = runpy.run_path(str(HERE/"sync.py"))["board"].__globals__
    views.update(HOME=root, NOW=WHEN, TODAY=WHEN.date())
    courses = {c: str(root/c/"MEMORY.md") for c in ("微积分","大学物理","线性代数")}
    for course in courses:
        (root/course/"备课"/DAY).mkdir(parents=True)
    physics = root/"大学物理"/"备课"/DAY
    (physics/"figures").mkdir()
    shutil.copyfile(HERE/"velocity.png", physics/"figures"/"velocity.png")
    (physics/"讲义.md").write_text("""## A1 速度图像的斜率和面积
要找加速度，先看每秒速度改变了多少，也就是图线的斜率。要找位移，先想匀速运动时的长方形面积。把时间切成越来越窄的小段，各段的速度乘以对应时长再求和，就得到图线与时间轴之间的有向面积。向左走的一段会抵消先前的一部分位移，路程却仍在增加。""", encoding="utf8")
    (physics/"练习.md").write_text("""## Q1 小车在第 6 秒末回到起点了吗？
小车沿直线运动，图中给出了前 6 秒的速度。请分别求这段时间的位移和路程。
![小车的速度随时间变化，向右为正方向。](figures/velocity.png)
## Q2 速度为零时，加速度也为零吗？
请从上图读出第 4 秒末的加速度，并说明依据。""", encoding="utf8")
    (physics/"答案.md").write_text("""## Q1 位移和路程
前 4 秒速度为正，三角形面积是 4 × 4 ÷ 2 = 8 m。后 2 秒小车反向，位移为 −2 × 2 ÷ 2 = −2 m。合位移为 8 − 2 = 6 m，小车仍在起点右侧。路程要把两段长度相加，得到 8 + 2 = 10 m。路程大于位移的绝对值，符合中途折返的事实。
## Q2 加速度
从头到尾速度沿同一直线下降，斜率为 (−2 − 4) ÷ 6 = −1 m/s²。第 4 秒末速度恰好为零，斜率没有改变。再过一秒，速度变成 −1 m/s，与图像一致。""", encoding="utf8")
    for course, text in (("微积分","变上限积分的上限是复合函数时，要乘以上限对自变量的导数。"),
                         ("线性代数","将非零向量左乘矩阵，检查结果是否为该向量的标量倍数。")):
        (root/course/"备课"/DAY/"讲义.md").write_text(text,encoding="utf8")
    task = "大学物理 速度与位移"
    state = {"日/"+DAY: "09:00-09:50 微积分 变上限积分|14:00-15:00 "+task+"|19:00-19:45 线性代数 特征向量",
             "完成/"+DAY+"/09:00":"已独立完成两题", "状态/"+DAY+"/14:00":"进行中",
             "掌握/大学物理/速度图像":"2 3 35 2027-06-08 负面积易漏符号",
             "掌握/线性代数/特征向量":"1 2 40 2027-06-08 能说出定义",
             "掌握/微积分/变上限积分":"3 2 15 2027-06-09 两题独立完成",
             "日/2027-06-10":"09:00-09:30 微积分 错题回看"}
    steps = [
        [10,"回顾速度的正负","画出运动的正方向","A1 讲义"],
        [20,"独立读图，完成两题","写出位移、路程和加速度","Q1 练习"],
        [5,"休息","离开屏幕",""],
        [15,"对照解析，核查符号","标出第一次出错的位置","Q1 答案"],
        [10,"遮住过程，重新判断","用一句话解释折返的影响","Q2 练习"]]
    for row in steps:
        label = row[-1]
        row[-1] = [[label, str(physics/(label.split()[-1]+".md")),0]] if label else []
    spec = {"title":"从速度图像读出位移","goal":"能用同一张图解释位移和路程为什么不同。",
            "steps":steps,"embed":True}
    from contextlib import redirect_stdout
    from io import StringIO
    with redirect_stdout(StringIO()):
        ready = views["pace"](root, DAY, 12, state, courses, {
            "rhythm":{DAY:{task:spec}}, "autoRhythm":True, "_study_index_path":True})
    if len(ready) != 3:
        raise ValueError("示例课时不完整")
    views["board"](state,12,*views["report"](state),{},root/LESSON)
    index = runpy.run_path(str(HERE/"lesson_index.py"))
    index["publish"](root,root,WHEN.date(),{"cards":[{
        "title":"速度图像的面积什么时候取绝对值？","keywords":"大学物理 · 位移与路程",
        "note":"求位移保留正负号。求路程先按速度变号的时刻分段，再把每段面积的绝对值相加。",
        "path":LESSON+"#s1400-b1"}]})
    for filename,title in zip(PAGES, ("复习总览","本节节奏","学习速查")):
        page = root/filename
        text = page.read_text(encoding="utf8").replace("<h1>"+title, "<h1>虚构演示 · "+title,1)
        if filename == LESSON:
            text = text.replace("const now=new Date(),day=", "const now=new Date('2027-06-09T14:19:00'),day=")
        page.write_text(text,encoding="utf8")
