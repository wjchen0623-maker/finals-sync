import sys, sqlite3, json, os
from pathlib import Path
from datetime import datetime,date,timedelta
sys.stdout.reconfigure(encoding="utf-8")
root=Path(os.getenv("FINALS_HOME",str(Path.home()/".finals-sync")))
root.mkdir(exist_ok=True)
db=sqlite3.connect(root/"study.db",timeout=10)
db.execute("BEGIN IMMEDIATE")
db.execute("CREATE TABLE IF NOT EXISTS log(v INTEGER PRIMARY KEY, stamp TEXT, changes TEXT)")
state={}
v=0
for v,stamp,payload in db.execute("SELECT * FROM log ORDER BY v"):
    state.update(json.loads(payload))
args=sys.argv[1:]
if args and args[0]=="history":
    for row in db.execute("SELECT * FROM log ORDER BY v DESC LIMIT 10"): print(*row)
    sys.exit()
if args:
    expected,*pairs=args
    if int(expected)!=v: sys.exit("版本冲突，请重新读取并合并")
    if not pairs or len(pairs)%2: sys.exit("需要键值对")
    delta=dict(zip(pairs[::2],pairs[1::2]))
    if len(delta)*2!=len(pairs): sys.exit("重复键")
    for key,val in delta.items():
        if key.startswith("日/"):
            date.fromisoformat(key[2:])
            end="00:00"
            for block in val.split("|") if val else []:
                times,task=block.strip().split(maxsplit=1)
                a,b=times.split("-")
                for t in (a,b):
                    if datetime.strptime(t,"%H:%M").strftime("%H:%M")!=t: sys.exit("时间格式错误")
                if not end<=a<b: sys.exit("时段重叠或次序错误")
                end=b
        elif not key.startswith(("科/","约束/","进度/","周/","依据/")): sys.exit("未知键")
    state.update(delta)
    v+=1
    db.execute("INSERT INTO log VALUES(?,?,?)",(v,datetime.now().isoformat(timespec="seconds"),json.dumps(delta,ensure_ascii=False)))
db.commit()
print("版本",v,datetime.now().isoformat(timespec="minutes"))
for k,x in sorted(state.items()):
    if x and (not k.startswith("日/") or k[2:]>=str(date.today()-timedelta(days=1))): print(k,x)
