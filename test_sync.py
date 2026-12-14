import json, os, subprocess, sys, unittest, tempfile
from datetime import date, timedelta
from pathlib import Path

class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, FINALS_HOME=tmp.name)
        self.cmd = [sys.executable,"-I","-X","utf8",str(Path(__file__).parent/"scripts"/"sync.py")]
        self.today = str(date.today())

    def call(self,*args,ok=True):
        r = subprocess.run(self.cmd+list(args),env=self.env,capture_output=True,encoding="utf8")
        self.assertEqual(r.returncode==0,ok,r.stderr)
        return r.stdout+r.stderr

    def test_race(self):
        ps=[subprocess.Popen(self.cmd+["0","科/A",str(i)],env=self.env,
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

if __name__=="__main__":
    unittest.main()
