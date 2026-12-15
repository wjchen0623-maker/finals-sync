import json, os, subprocess, sys, unittest, tempfile
from datetime import date, timedelta
from pathlib import Path

class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, FINALS_HOME=tmp.name)
        self.env.pop("FINALS_SOURCE",None)
        self.cmd = [sys.executable,"-I","-X","utf8",str(Path(__file__).parent/"scripts"/"sync.py")]
        self.today = str(date.today())

    def call(self,*args,ok=True):
        r = subprocess.run(self.cmd+list(args),env=self.env,capture_output=True,encoding="utf8")
        self.assertEqual(r.returncode==0,ok,r.stderr)
        return r.stdout+r.stderr

    def test_pace_moves_and_invalidates(self):
        root = self.root
        folder = root/"A"/"备课"/self.today
        folder.mkdir(parents=True)
        for title in ("讲义","练习","答案","讲评补页"):
            (folder/(title+".md")).write_text("<script>example()</script>",encoding="utf8")
        (root/"courses.json").write_text(json.dumps({"A":str(root/"A"/"MEMORY.md")}))
        (root/"a.pdf").touch()
        item={"embed":True,"title":"例题","goal":"核对","steps":[[20,"读图","画箭头",[["图","a.pdf",2]]],[5,"休息","放松",[]]]}
        (root/"plan.json").write_text(json.dumps({"root":str(root),"rhythm":{self.today:{"A 读图":item}}}))
        key="日/"+self.today
        path=root/(self.today+"-本节节奏.html")
        self.call("0",key,"11:00-11:25 A 读图")
        self.assertIn("#s1100",(root/"今日学习计划.md").read_text(encoding="utf8"))
        self.assertIn("a.pdf#page=2",path.read_text(encoding="utf8"))
        self.assertNotIn("<script>example()",path.read_text(encoding="utf8"))
        self.assertIn("&lt;script&gt;example()",path.read_text(encoding="utf8"))
        self.call("1",key,"12:00-12:25 A 读图")
        self.assertIn("12:20–12:25",path.read_text(encoding="utf8"))
        self.assertIn("节奏待补",self.call("2",key,"12:00-12:15 A 读图"))
        self.assertNotIn('id="s1200"',path.read_text(encoding="utf8"))
        self.call("3",key,"12:00-12:25 A 改题")
        self.assertNotIn("#s1200",(root/"今日学习计划.md").read_text(encoding="utf8"))


    def test_pace_is_optional_and_private(self):
        cfg = {"root":str(self.root)}
        path = self.root/"plan.json"
        path.write_text(json.dumps(cfg))
        key="日/"+self.today
        self.call("0",key,"09:00-09:10 A 阅读")
        page=self.root/(self.today+"-本节节奏.html")
        self.assertFalse(page.exists())
        (self.root/"text.pdf").touch()
        (self.root/"katex.min.js").touch()
        item={"title":"主题","goal":"练习","steps":[[10,"阅读","总结",[["参考","text.pdf",1]]]]}
        cfg["rhythm"]={self.today:{"A 阅读":item}}
        path.write_text(json.dumps(cfg))
        self.call("brief")
        self.assertNotIn("katex.min.js",page.read_text(encoding="utf8"))
        self.assertIn('id="s0900"',page.read_text(encoding="utf8"))
        item["steps"][0][-1][0][1]="../outside.pdf"
        path.write_text(json.dumps(cfg))
        self.assertIn("节奏待补",self.call("brief"))
        self.assertNotIn('id="s0900"',page.read_text(encoding="utf8"))
        page.write_text("personal notes",encoding="utf8")
        self.call("brief")
        self.assertEqual(page.read_text(encoding="utf8"), "personal notes")

    def test_plan_documents(self):
        folder = self.root/"A"/"备课"/self.today
        folder.mkdir(parents=True)
        (folder/"练习.md").touch()
        (self.root/"courses.json").write_text(json.dumps({"A":str(self.root/"A"/"MEMORY.md")}))
        cfg = {"root":str(self.root),"details":{self.today:{"A 学习":"章节一"}}}
        (self.root/"plan.json").write_text(json.dumps(cfg))
        key = "日/"+self.today
        self.call("0",key,"09:00-10:00 A 学习")
        full, current = [self.root/name for name in ("期末复习总计划.md","今日学习计划.md")]
        self.assertIn("章节一",full.read_text(encoding="utf8"))
        self.assertIn("[练习]",current.read_text(encoding="utf8"))
        with full.open("a",encoding="utf8") as f:
            f.write("个人笔记")
        self.call("1",key,"13:00-14:00 A 学习")
        self.assertIn("章节一",current.read_text(encoding="utf8"))
        self.call("2",key,"13:00-14:00 B 复习")
        for p in (full,current):
            txt = p.read_text(encoding="utf8")
            self.assertIn("13:00-14:00",txt)
            self.assertNotIn("章节一",txt)
            self.assertNotIn("[练习]",txt)
        self.assertTrue(full.read_text(encoding="utf8").endswith("个人笔记"))
        full.write_text("手写计划",encoding="utf8")
        self.assertIn("计划文档刷新失败",self.call("3",key,""))
        self.assertEqual(full.read_text(encoding="utf8"),"手写计划")
        self.assertIn("版本 4",self.call("brief"))

    def test_race(self):
        ps=[subprocess.Popen(self.cmd+["--source",("DSH","TokenWorks")[i],"0","科/A",str(i)],env=self.env,
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE) for i in range(2)]
        errors=[p.communicate()[1].decode() for p in ps]
        self.assertEqual(sorted(p.returncode for p in ps),[0,1])
        self.assertIn("版本冲突","".join(errors))

    def test_atomic(self):
        self.call("0","科/B","bad","日/"+self.today,"11:00-12:00 A|11:30-12:15 B",ok=False)
        self.assertNotIn("bad",self.call())
        self.call("0","掌握/A/T","5 1 20 "+self.today+" bad",ok=False)
        self.call("0","科/A","a","科/A","b",ok=False)

    def test_plan(self):
        d=str(date.today()+timedelta(days=1))
        exam=str(date.today()+timedelta(days=2))
        self.call("0","掌握/A/T","2 3 150 "+self.today+" <script>",
                         "日/"+d,"08:00-09:00 A 合练|09:00-10:00 机动","日/"+exam,"08:00-12:00 A")
        result=self.call("1","考试/A",exam)
        self.assertIn("缺 90 分钟",result)
        self.assertIn("剩余 240 分钟",result)
        self.assertIn(exam+" 08:00-12:00",result)
        self.assertIn("最多 60 分钟",result)
        self.assertNotIn("<script>",(self.root/"index.html").read_text(encoding="utf8"))
        self.assertTrue(Path(self.call("backup").strip()).is_file())

    def test_confirmed_time(self):
        d=str(date.today()+timedelta(days=3))
        self.call("0","考试/A",d,"考时/A","14:00-16:00","日/"+d,"14:00-16:00 A考试")
        self.call("1","日/"+d,"14:00-16:00 B",ok=False)
        self.call("1","日/"+d,"14:00-16:00 A考试|16:00-17:00 B")
        self.call("2","日/"+d,"14:00-16:00 A考试|17:00-18:00 A",ok=False)

    def test_candidate(self):
        d,e,f=[str(date.today()+timedelta(days=i)) for i in (1,2,3)]
        self.call("0","候选/A",f+","+e,"日/"+d,"10:00-11:00 A")
        self.call("1","日/"+e,"10:00-11:00 A",ok=False)
        self.call("1","日/"+f,"10:00-11:00 A",ok=False)
        self.call("1","考试/A",f,"日/"+e,"10:00-11:00 A")

    def test_daily(self):
        self.call("0","日/"+self.today,"00:00-01:00 A 合练|01:00-02:00 机动",
                  "完成/"+self.today+"/00:00","独立完成","进度/A","<script>")
        for i in range(1,13):
            self.call(str(i),"进度/A",str(i))
        args=("daily","--root",str(self.root),"--date",self.today)
        path=Path(self.call(*args).strip())
        body=path.read_text(encoding="utf8")
        self.assertIn("计划学习 60 分钟",body)
        self.assertIn("独立完成",body)
        self.assertNotIn("<script>",body)
        self.assertEqual(body.count("进度/A"),13)
        path.write_text("notes",encoding="utf8")
        self.call(*args)
        self.assertEqual(path.read_text(encoding="utf8"),"notes")
        yesterday=Path(self.call("daily","--root",str(self.root)).strip())
        self.assertEqual(yesterday.name,f"学习日报-{date.today()-timedelta(days=1)}.md")
        self.assertNotIn("独立完成",yesterday.read_text(encoding="utf8"))
        self.assertIn("版本 13",self.call())

    def test_actions(self):
        import runpy
        from datetime import datetime
        fn=runpy.run_path(self.cmd[-1])["action"]
        d=self.today
        key="日/"+d
        state={key:"15:00-17:00 A 理论|17:30-18:00 B"}
        def act(op,t="15:40",times="15:00-17:00"):
            state.update(fn(state,[d,times,op],datetime.fromisoformat(d+"T"+t)))
        act("start")
        act("pause20")
        self.assertIn("16:00",state["状态/"+d+"/15:00"])
        act("resume","15:55")
        act("extend15","17:00")
        self.assertIn("17:15",state[key])
        with self.assertRaises(ValueError):
            act("extend30","17:15","15:00-17:15")
        act("stop","17:13","15:00-17:15")
        self.assertFalse(any(k.startswith("完成/") for k in state))
        act("reopen","17:14","15:00-17:15")
        act("finish","17:15","15:00-17:15")
        self.assertIn("掌握待核实",state["完成/"+d+"/15:00"])
        with self.assertRaises(ValueError):
            act("extend15","17:15","15:00-17:15")

    def test_action_transaction(self):
        d=self.today
        self.call("0","日/"+d,"00:00-23:59 A 理论")
        args=("--source","DesktopPet","act",d,"00:00-23:59")
        self.call(*args,"finish","stale",ok=False)
        self.call(*args,"cancel")
        self.assertIn("已取消",self.call("brief"))
        self.assertIn("DesktopPet",self.call("history"))
        self.call("2","日/"+d,"00:00-23:59 B")
        self.assertNotIn("已取消",self.call("brief"))
        self.call(*args,"finish")
        self.assertIn("本节结束",self.call())

    def test_lock(self):
        k="日/2024-01-01"
        self.call("0",k,"10:00-11:00 A","完成/2024-01-01/10:00","独立完成")
        self.call("1",k,"10:00-11:00 B",ok=False)
        self.assertIn("版本 1",self.call())

    def test_memory(self):
        p=self.root/"note"
        p.write_text("a")
        (self.root/"courses.json").write_text(json.dumps({"A":str(p)}))
        h=next(l for l in self.call().splitlines() if "MEMORY" in l).split()[-1]
        self.assertNotIn("MEMORY",self.call("0","已读/A",h))
        p.write_text("b")
        self.assertIn("MEMORY",self.call("brief"))

    def test_two_workspaces(self):
        import shutil
        paths = {}
        for host,folder in (("DSH",".dsh"),("TokenWorks","tokenworks-desktop-harness")):
            installed = self.root/folder/"skills"/"finals-sync"/"scripts"/"sync.py"
            installed.parent.mkdir(parents=True)
            shutil.copyfile(self.cmd[-1],installed)
            work=self.root/host/"Math"
            work.mkdir(parents=True)
            paths[host]=(installed,work)
        def run(host,*args):
            script,work=paths[host]
            return subprocess.run(self.cmd[:-1]+[str(script),*args],cwd=work,env=self.env,
                                  capture_output=True,encoding="utf8",check=True).stdout
        run("DSH","0","进度/数学/理论","换元")
        self.assertIn("换元 · 写入 DSH",run("TokenWorks","brief"))
        run("TokenWorks","1","进度/数学/练习","练习一")
        self.assertIn("练习一 · 写入 TokenWorks",run("DSH"))
        self.assertIn("版本 2",run("DSH","2","进度/数学/练习","练习一"))
        self.assertIn("最近写入 TokenWorks",run("DSH","doctor"))
        self.assertIn("TokenWorks",(self.root/"index.html").read_text(encoding="utf8"))
        body=Path(self.call("daily","--date",self.today,"--root",str(self.root)).strip()).read_text(encoding="utf8")
        self.assertIn("DSH · 进度/数学/理论",body)
        self.assertEqual(body.count("TokenWorks · 进度/数学/练习"),1)
        self.assertEqual(len(list(self.root.rglob("study.db"))),1)

    def test_source_hashes(self):
        files = {"DSH":self.root/"one","TokenWorks":self.root/"two"}
        for p in files.values():
            p.write_text("body")
        (self.root/"sources.json").write_text(json.dumps({"A":{a:str(p) for a,p in files.items()}}))
        h=next(l for l in self.call().splitlines() if "MEMORY" in l).split()[-1]
        self.call("0","已读/A/DSH",h,"已读/A/TokenWorks",h)
        files["TokenWorks"].write_text("new")
        output=self.call()
        self.assertIn("A/TokenWorks",output)
        self.assertNotIn("A/DSH",output)
        self.call("1","已读/A/TokenWorks","wrong","进度/A","bad",ok=False)
        self.assertNotIn("bad",self.call())
        files["DSH"].unlink()
        self.assertIn("不可读",self.call())

    def test_mixed_memory(self):
        old, new = self.root/"old", self.root/"new"
        old.write_text("old")
        new.write_text("new")
        (self.root/"courses.json").write_text(json.dumps({"A": str(old)}))
        h=next(l for l in self.call().splitlines() if "MEMORY" in l).split()[-1]
        self.call("0","已读/A",h)
        (self.root/"sources.json").write_text(json.dumps({"A":{"DSH":str(old),"TokenWorks":str(new)}}))
        notices=[l for l in self.call().splitlines() if "MEMORY" in l]
        self.assertEqual(len(notices),1)
        self.assertIn("A/TokenWorks",notices[0])

    def test_source_priority(self):
        self.env["FINALS_SOURCE"]="Codex"
        self.assertIn("当前平台 DSH",self.call("--source","DSH","0","科/A","test"))
        self.assertIn("当前平台 Codex",self.call("brief"))
        self.assertIn("DSH 1",self.call("history"))
        self.env["FINALS_HOME"]="relative"
        self.assertIn("绝对路径",self.call("brief",ok=False))

    def test_legacy(self):
        import sqlite3
        self.call("doctor",ok=False)
        self.assertFalse((self.root/"study.db").exists())
        db=sqlite3.connect(self.root/"study.db")
        db.execute("CREATE TABLE log(v INTEGER PRIMARY KEY, stamp TEXT, changes TEXT)")
        db.execute("INSERT INTO log VALUES(1,?,?)",(self.today+"T00:00",json.dumps({"进度/A":"old"})))
        db.commit()
        db.close()
        body=Path(self.call("daily","--root",str(self.root),"--date",self.today).strip()).read_text(encoding="utf8")
        self.assertIn("未标注",body)
        self.call("--source","词元工坊","1","进度/B","new")
        out=self.call("history")
        self.assertIn("未标注 1",out)
        self.assertIn("TokenWorks 2",out)

    def test_shared_completion(self):
        self.call("--source","DSH","0","日/"+self.today,"00:00-01:00 A","完成/"+self.today+"/00:00","done")
        self.call("--source","TokenWorks","1","完成/"+self.today+"/00:00","done","进度/A","done")
        body=Path(self.call("daily","--root",str(self.root),"--date",self.today).strip()).read_text(encoding="utf8")
        self.assertIn("有完成记录 1 块",body)
        self.assertIn("DSH · done",body)
        self.assertIn("TokenWorks · 进度/A",body)

if __name__=="__main__":
    unittest.main()
