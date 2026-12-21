"""First-run tests. All profiles, databases and study files live in temporary directories."""
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parent
DAY = str(date.today())


class FirstRun(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp=Path(tmp.name).resolve()
        self.home=self.temp/"private"
        self.root=self.temp/"New 学习 #1"
        self.env=dict(os.environ,HOME=str(self.temp),USERPROFILE=str(self.temp),
                      APPDATA=str(self.temp/"roaming"),FINALS_HOME=str(self.home))
        self.env.pop("FINALS_SOURCE",None)
        self.locations={"codex":self.temp/".codex", "dsh":self.temp/".dsh",
                        "tokenworks":self.temp/"roaming"/"tokenworks-desktop-harness"}

    def call(self,*args,script="setup",base=BASE,ok=True):
        if script=="setup":
            args=(*args,"--offline")
        result=subprocess.run([sys.executable,"-I","-X","utf8",str(base/"scripts"/(script+".py")),*args],
                              env=self.env,capture_output=True,encoding="utf8",timeout=40)
        out=result.stdout+result.stderr
        self.assertEqual(result.returncode==0,ok,out)
        return out

    def db(self,query="SELECT count(*) FROM log"):
        db=sqlite3.connect((self.home/"study.db").as_uri()+"?mode=ro",uri=True)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    def test_clean_install_and_sample(self):
        self.env["PATH"]=""
        self.assertIn("离线且无可用",self.call())
        self.assertEqual(self.db(),[(0,)])
        demo=self.home/"demo-v1"
        self.assertFalse((demo/"study.db").exists())
        self.assertIn("虚构演示",(demo/"index.html").read_text(encoding="utf8"))
        page=next(demo.glob("*-本节节奏.html")).read_text(encoding="utf8")
        self.assertIn("data-figures=",page)
        self.assertIn("Q1 小车",page)
        self.assertIn("#s1400-b2-qQ1",(demo/"学习速查.html").read_text(encoding="utf8"))
        for path in [self.home/"index.html",self.home/"学习"/"学习速查.html",self.home/"学习"/"今日学习计划.md"]:
            self.assertNotIn("小车",path.read_text(encoding="utf8"))
        self.assertIn("未在已索引",self.call("find","小车",script="lesson_index"))
        self.call("--root",str(self.root),"--course","力学")
        self.assertTrue((self.root/"力学"/"MEMORY.md").exists())
        self.assertEqual(self.db(),[(0,)])

    def test_installed_agents_share_a_single_database(self):
        self.env.pop("FINALS_HOME")
        self.home=self.temp/".finals-sync"
        for i,(name,folder) in enumerate(self.locations.items()):
            self.call("--agent",name)
            target=folder/"skills"/"finals-sync"
            self.assertTrue((target/"scripts/velocity.png").exists())
            self.assertFalse((target/"test_sync.py").exists())
            self.call(str(i),"进度/数学/断点",str(i),base=target,script="sync")
        self.assertEqual(self.db("select source from origins order by v"),[("Codex",),("DSH",),("TokenWorks",)])
        self.call("--agent","codex")
        path=self.locations["codex"]/"skills/finals-sync/SKILL.md"
        path.write_text("custom")
        self.call("--agent","codex",ok=False)
        self.assertEqual(path.read_text(),"custom")
        self.assertEqual(self.db(),[(3,)])

    def test_discover_then_register_and_refresh(self):
        course=self.root/"Science 101"
        course.mkdir(parents=True)
        memo=course/"MEMORY.md"
        memo.write_text("private sample",encoding="utf8")
        out=self.call("--root",str(self.root))
        self.assertIn("Science 101",out)
        self.assertEqual(json.loads((self.home/"courses.json").read_text()),{})
        self.call("--course","物理=Science 101")
        self.call("0","日/"+DAY,"08:00-09:00 物理 图像|09:15-09:25 休息|10:00-10:30 数学 复习",script="sync")
        page=self.root/(DAY+"-本节节奏.html")
        self.assertIn("待备课",page.read_text(encoding="utf8"))
        folder=course/"备课"/DAY
        folder.mkdir(parents=True)
        for name in ("讲义","练习","答案"):
            (folder/(name+".md")).write_text("## Q8 "+name+"\n测试内容",encoding="utf8")
        self.call("brief",script="sync")
        rendered=page.read_text(encoding="utf8")
        self.assertNotIn("private sample",rendered)
        self.assertNotIn('id="s0915"',rendered)
        self.assertIn("独立练习",rendered)
        self.assertIn("08:37–08:42",rendered)
        self.assertIn("#s0800-b2",self.call("start",DAY,"08:00",script="lesson_links"))
        self.assertIn("#s0800-b2-qQ8",self.call("find","Q8",script="lesson_index"))
        self.assertEqual(memo.read_text(encoding="utf8"),"private sample")
        self.assertEqual(self.db(),[(1,)])

    def test_existing_settings_preserved_and_overrides_win(self):
        self.call("--root",str(self.root),"--no-demo")
        path=self.home/"plan.json"
        config={"root":str(self.root),"note":"keep","rhythm":{DAY:{"数学 阅读":{
            "title":"自定义步骤","goal":"手动优先","steps":[[10,"阅读","总结",[["例题","example.md",0]]]]}}}}
        (self.root/"example.md").write_text("example")
        path.write_text(json.dumps(config),encoding="utf8")
        prefs=self.home/"study-index.json"
        prefs.write_text('{"enabled":false, "days":7}',encoding="utf8")
        original=path.read_bytes(),prefs.read_bytes()
        self.call("0","日/"+DAY,"11:00-11:10 数学 阅读",script="sync")
        self.call("--no-demo")
        self.assertEqual(original,(path.read_bytes(),prefs.read_bytes()))
        self.assertFalse((self.home/"demo-v1").exists())
        self.call("--enable-views")
        self.assertEqual(json.loads(prefs.read_text()),{"enabled":True,"days":7})
        self.assertIn("自定义步骤",(self.root/(DAY+"-本节节奏.html")).read_text(encoding="utf8"))
        self.assertEqual(next(self.home.glob("plan.json.*.bak")).read_bytes(),original[0])
        self.assertEqual(self.db(),[(1,)])

    def test_conflicts(self):
        self.root.mkdir()
        page=self.root/"今日学习计划.md"
        page.write_text("private")
        self.call("--root",str(self.root),ok=False)
        self.assertEqual(page.read_text(),"private")
        self.assertFalse((self.home/"study.db").exists())
        self.call("--course","A=..",ok=False)
        self.call("--course","A=bad/sub",ok=False)
        self.call("--course","A=first","--course","A=other",ok=False)
        self.assertFalse((self.home/"courses.json").exists())
        self.env["FINALS_HOME"]="relative"
        self.call(ok=False)

    def test_foreign_dashboard_and_invalid_plan_are_preserved(self):
        self.home.mkdir()
        board=self.home/"index.html"
        board.write_text("unrelated homepage")
        self.call(ok=False)
        self.assertEqual(board.read_text(),"unrelated homepage")
        self.assertFalse((self.home/"study.db").exists())
        self.home=self.temp/"other"
        self.env["FINALS_HOME"]=str(self.home)
        self.home.mkdir()
        plan=self.home/"plan.json"
        plan.write_text("{broken")
        self.call(ok=False)
        self.assertEqual(plan.read_text(),"{broken")
        self.assertFalse((self.home/"study.db").exists())

    def test_reschedule_and_unready_materials(self):
        self.call("--course","物理","--no-demo")
        self.call("0","日/"+DAY,"07:00-07:10 物理 阅读|08:00-09:00 物理考试",script="sync")
        root=self.home/"学习"
        lesson=root/(DAY+"-本节节奏.html")
        self.assertNotIn('id="s0800"',lesson.read_text(encoding="utf8"))
        self.call("--root",str(self.root),ok=False)
        self.call("1","日/"+DAY,"11:00-11:10 物理 阅读",script="sync")
        page=lesson.read_text(encoding="utf8")
        self.assertNotIn('id="s0700"',page)
        self.assertIn('id="s1100"',page)
        self.assertIn("待备课",page)
        self.assertEqual(self.db(),[(2,)])


if __name__=="__main__":
    unittest.main()
