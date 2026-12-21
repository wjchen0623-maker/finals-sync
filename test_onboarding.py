"""Offline installer, reading and structured first-run preferences."""
from datetime import date,timedelta
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parent
S=BASE/"scripts"
DAY=str(date.today())


class Onboarding(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()/"private"
        self.env=dict(os.environ,FINALS_HOME=str(self.home))
        self.env.pop("FINALS_SOURCE",None)

    def call(self,script,*args,ok=True):
        result=subprocess.run([sys.executable,"-I","-X","utf8",str(S/(script+".py")),*args],
                              env=self.env,capture_output=True,encoding="utf8",timeout=50)
        text=result.stdout+result.stderr
        self.assertEqual(result.returncode==0,ok,text)
        return text

    def start(self):
        return self.call("setup","--offline","--no-demo","--course","数学")

    def test_remember_preferences_without_reasking(self):
        self.env["PATH"]=""
        first=self.start()
        self.assertIn("是否开启定时备课",first)
        self.assertIn("想从哪天",first)
        exam=str(date.today()+timedelta(days=9))
        end=str(date.today()+timedelta(days=7))
        self.call("sync","0","考试/数学",exam,"考时/数学","09:00-11:00","日/"+exam,"09:00-11:00 数学 考试",
                  "约束/复习日期/数学",DAY+" "+end,"约束/定时复盘","21:30","约束/定时备课","关闭",
                  "约束/可用时间","周五下午")
        result=self.start()
        self.assertIn("版本 1",result)
        self.assertNotIn("待核对",result)
        self.assertIn("21:30",result)
        self.assertIn("关闭",result)
        self.assertIn("09:00-11:00",result)
        self.call("sync","1","约束/定时复盘","25:30",ok=False)
        self.call("sync","1","约束/复习日期",end+" "+DAY,ok=False)
        self.assertIn("21:30",self.call("onboarding"))

    def test_partial_answers_and_candidate_dates(self):
        self.env["PATH"]=""
        self.start()
        future=str(date.today()+timedelta(days=5))
        self.call("sync","0","候选/数学",future,"约束/复习日期","待定","约束/定时复盘","稍后")
        result=self.call("onboarding")
        self.assertIn("待确认 "+future,result)
        self.assertNotIn("考期（可待定）",result)
        self.assertNotIn("具体起止时间",result)
        self.assertNotIn("是否开启定时复盘",result)
        self.assertIn("是否开启定时备课",result)
        self.assertNotIn("想从哪天",result)

    def test_offline_and_legacy_opt_in(self):
        self.env["PATH"]=""
        out=self.start()
        self.assertIn("数学公式 待补",out)
        self.assertIn("PDF 页内预览 待补",out)
        plan=self.home/"plan.json"
        cfg=json.loads(plan.read_text(encoding="utf8"))
        self.assertTrue(cfg["autoPdf"] and cfg["localKatex"])
        cfg.update(autoPdf=False,localKatex=False)
        plan.write_text(json.dumps(cfg),encoding="utf8")
        self.start()
        self.assertFalse(json.loads(plan.read_text(encoding="utf8"))["autoPdf"])
        self.call("setup","--offline","--no-demo","--enable-renderers")
        self.assertTrue(json.loads(plan.read_text(encoding="utf8"))["autoPdf"])

    def test_untrusted_math_download_is_never_loaded(self):
        from io import BytesIO
        tools=runpy.run_path(str(S/"renderers.py"))
        self.home.mkdir()
        cfg=dict(localKatex=True,managedKatex=True)
        with patch("urllib.request.urlopen",return_value=BytesIO(b"broken")):
            with self.assertRaises(ValueError):
                tools["install_math"](self.home,cfg,False)
        file=self.home/tools["MATH"]
        self.assertFalse(file.exists())
        file.write_bytes(b"tampered")
        self.assertIsNone(tools["mathfile"](self.home,cfg))
        with self.assertRaises(ValueError):
            tools["install_math"](self.home,cfg,False)
        self.assertEqual(file.read_bytes(),b"tampered")

    @unittest.skipUnless(shutil.which("pdftoppm"),"requires local Poppler")
    def test_brief_renders_only_linked_pages_and_reuses_cache(self):
        self.assertIn("已就绪 · Poppler",self.start())
        root=self.home/"学习"
        folder=root/"数学"/"备课"/DAY
        folder.mkdir(parents=True)
        (folder/"source.pdf").write_bytes(runpy.run_path(str(BASE/"test_reading.py"))["sample_pdf"]())
        (folder/"讲义.md").write_text("## A1 例题\n[第 2 页](source.pdf#page=2)",encoding="utf8")
        self.call("sync","0","日/"+DAY,"09:00-10:00 数学 读图")
        photos=list((self.home/"lesson-pages").glob("*.jpg"))
        self.assertEqual(len(photos),1)
        page=root/(DAY+"-本节节奏.html")
        self.assertIn(photos[0].name,page.read_text(encoding="utf8"))
        stamp=photos[0].stat().st_mtime_ns
        self.call("sync","brief")
        self.assertEqual(photos[0].stat().st_mtime_ns,stamp)


if __name__=="__main__":
    unittest.main()
