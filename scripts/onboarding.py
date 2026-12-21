"""Read existing structured answers. Host memory and schedules must be checked by the agent."""
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
import sys


def reminders(state, registered, today):
    courses=set(registered)
    courses.update(k.split("/")[1] for k,v in state.items()
                   if v and k.startswith(("科/","进度/","掌握/","考试/","候选/","目标/","考时/")))
    if not courses:
        yield "待核对", "本轮要复习哪些课程，资料放在哪里？"
    for course in sorted(courses):
        exam=state.get("考试/"+course)
        date_hint=state.get("候选/"+course)
        when=state.get("考时/"+course)
        if exam and exam < today:
            yield "已过期", course+" 的历史考期不自动用于新一轮复习"
            continue
        if exam or date_hint:
            info=exam or "待确认 "+date_hint
            yield "已有", course+" 考期 "+info+(" "+when if when else "")
            if exam and not when and not state.get("约束/考时/"+course):
                yield "待核对", course+" 若已公布，只补充考试的具体起止时间"
        elif not state.get("约束/考期/"+course):
            yield "待核对", course+" 考期（可待定）"
        period=state.get("约束/复习日期/"+course) or state.get("约束/复习日期")
        target=state.get("目标/"+course)
        if period and len(period.split())==2 and period.split()[1]<today:
            yield "待核对",course+" 原复习区间已过，是否有新的复习安排？"
        elif period:
            yield "已有", course+" 复习日期 "+period
        elif target:
            yield "已有", course+" 复习目标日 "+target
            yield "待核对", course+" 仅补充还不清楚的复习开始日"
        else:
            yield "待核对", course+" 想从哪天复习到哪天？"
    if not state.get("约束/可用时间") and not any(
            k.startswith("日/") and k[2:]>=today and v for k,v in state.items()):
        yield "待核对","近期有哪些可用时段或固定安排？"
    for name in ("定时复盘","定时备课"):
        pref=state.get("约束/"+name)
        if pref:
            yield "已有",name+"偏好 "+pref+"（实际任务由宿主核对）"
        else:
            yield "待核对","是否开启"+name+"？若开启，每天几点？"


def show(home):
    if not home.is_absolute():
        raise ValueError("需要绝对台账目录")
    courses=home/"courses.json"
    registered=json.loads(courses.read_text(encoding="utf-8-sig")) if courses.exists() else {}
    db=sqlite3.connect((home/"study.db").as_uri()+"?mode=ro",uri=True)
    state={}
    version=0
    try:
        for version, changes in db.execute("SELECT v,changes FROM log ORDER BY v"):
            state.update(json.loads(changes))
    finally:
        db.close()
    print("引导核对 · 台账版本",version,"· 请先核对授权记忆、日程和宿主已有任务，只问仍缺的内容")
    for label,line in reminders(state,registered,str(date.today())):
        print(label,line)


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf8")
    try:
        show(Path(os.environ.get("FINALS_HOME",Path.home()/".finals-sync")))
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
