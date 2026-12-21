"""Exercise public scripts in a disposable study workspace with synthetic data."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parent/"scripts"


def sample_pdf():
    # Two empty pages, no private source document or third-party dependency.
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 2 /Kids [3 0 R 4 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 250 320] /Resources << >> >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 250 320] /Resources << >> >>",
    ]
    data = b"%PDF-1.4\n"
    xref = "xref\n0 5\n0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        xref += f"{len(data):010} 00000 n \n"
        data += f"{i} 0 obj\n".encode()+obj+b"\nendobj\n"
    return data+(xref+f"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF\n").encode()


class Reading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base/"ledger"
        self.home.mkdir()
        self.root = self.base/"study"
        self.today = str(datetime.now().date())
        self.folder = self.root/"A"/"备课"/self.today
        self.folder.mkdir(parents=True)
        self.page = self.root/(self.today+"-本节节奏.html")
        self.source = self.root/"Sample Test.pdf"
        self.source.write_bytes(sample_pdf())
        self.body = self.folder/"题面.md"
        self.body.write_text(
            "# Example\n**Sample**\n[查看原卷 · PDF 第 1 页，第 1–8 题](../../../Sample%20Test.pdf#page=1)\n"
            +str(self.source)+"\n\n## Q1 Example\nFirst\n## Q12 Example\n[Text](notes.md) after link\n",
            encoding="utf8")
        (self.folder/"notes.md").write_text("UNLISTED_PRIVATE_NOTES",encoding="utf8")
        (self.folder/"答案.md").write_text("## Q12 Answer\nSOLUTION_ONLY",encoding="utf8")
        path = self.body.relative_to(self.root).as_posix()
        self.item = {"title":"Sample", "goal":"Practice", "embed":True, "books":[path],
                     "steps":[[10, "Practice", "Done", [["Q12 题面",path,0]]]]}
        (self.home/"courses.json").write_text(json.dumps({"A":str(self.root/"A"/"MEMORY.md")}))
        self.save()
        self.call("sync", "0", "日/"+self.today, "09:00-09:10 A Sample")

    def save(self):
        cfg = {"root":str(self.root),"rhythm":{self.today:{"A Sample":self.item}}}
        (self.home/"plan.json").write_text(json.dumps(cfg),encoding="utf8")

    def call(self, script, *args, ok=True):
        env = dict(os.environ, FINALS_HOME=str(self.home))
        env.pop("FINALS_SOURCE",None)
        proc = subprocess.run([sys.executable,"-I","-X","utf8",str(SCRIPTS/(script+".py")),*map(str,args)],
                              env=env,capture_output=True,encoding="utf8",timeout=60)
        result = proc.stdout+proc.stderr
        self.assertEqual(proc.returncode==0,ok,result)
        return result

    def test_figures_are_local_to_one_book(self):
        import base64
        folder = self.folder/"figures"
        folder.mkdir()
        image = folder/"axis-1.png"
        image.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="))
        (folder/"bad.png").write_text("not an image")
        (self.folder/"other.png").write_bytes(image.read_bytes())
        with self.body.open("a",encoding="utf8") as stream:
            stream.write("![direction](figures/axis-1.png)\n![bad](figures/bad.png)\n"
                         "![escape](figures/../other.png)\n![missing](figures/missing.png)\n")
        result = self.call("sync","brief")
        self.assertIn("配图待核",result)
        page = self.page.read_text(encoding="utf8")
        self.assertEqual(page.count(" data-figures="),1)
        self.assertIn(image.as_uri(),page)
        self.assertNotIn((self.folder/"other.png").as_uri(),page)
        self.assertNotIn((folder/"bad.png").as_uri(),page)
        self.assertNotIn((folder/"missing.png").as_uri(),page)

    def test_section_links_use_actual_books(self):
        text = self.page.read_text(encoding="utf8")
        self.assertNotIn("UNLISTED_PRIVATE_NOTES",text)
        self.assertNotIn("打开原文件",text)
        self.assertIn('id="s0900-b2"',text)
        self.assertIn("after link",text)
        links = self.call("lesson_links","start",self.today,"09:00").splitlines()
        self.assertIn("#s0900-b1",links[3])
        self.assertIn("答案",links[3])
        self.assertIn("#s0900-b2",links[4])
        self.assertIn("题面",links[4])
        self.assertNotIn(".md)",links[4])
        self.call("lesson_links","check",self.body)
        self.call("sync","1","日/"+self.today,"10:00-10:10 A Sample")
        self.call("lesson_links","start",self.today,"09:00",ok=False)
        self.assertIn("#s1000-b2",self.call("lesson_links","start",self.today,"10:00"))

    def test_no_implicit_embedding(self):
        del self.item["embed"]
        self.save()
        self.call("sync","brief")
        text = self.page.read_text(encoding="utf8")
        for token in ["SOLUTION_ONLY","UNLISTED_PRIVATE_NOTES","Sample Test.pdf","after link"]:
            self.assertNotIn(token,text)
        self.call("make_pages",self.today,ok=False)
        self.assertFalse((self.home/"lesson-pages").exists())

    def test_scope_and_local_checks(self):
        bad = self.base/"private.md"
        bad.write_text("OUTSIDE_PRIVATE")
        self.item["books"] = ["../private.md"]
        self.save()
        self.assertIn("节奏待补", self.call("sync","brief"))
        self.assertNotIn("OUTSIDE_PRIVATE",self.page.read_text(encoding="utf8"))
        self.call("lesson_links","link","Outside",bad,ok=False)
        self.body.write_text("[X](missing.pdf#page=3)\n$$\n",encoding="utf8")
        errors = self.call("lesson_links","check",self.body,ok=False)
        self.assertIn("missing.pdf",errors)
        self.assertIn("未闭合",errors)

    @unittest.skipUnless(shutil.which("pdftoppm"),"Poppler unavailable")
    def test_selected_pages_and_stale_cache(self):
        self.call("make_pages",self.today)
        self.call("sync","brief")
        cache = self.home/"lesson-pages"
        self.assertEqual(len(list(cache.glob("*.jpg"))),1)
        self.assertIn("Sample%20Test.pdf#page=1",self.page.read_text(encoding="utf8"))
        self.item["steps"][0][3].append(["PDF 第 1–2 页",self.source.name,1])
        self.save()
        self.call("make_pages",self.today)
        self.call("sync","brief")
        self.assertEqual(len(list(cache.glob("*.jpg"))),2)
        self.assertIn("Sample%20Test.pdf#page=2",self.page.read_text(encoding="utf8"))
        self.source.write_bytes(sample_pdf()+b"\n")
        self.call("sync","brief")
        self.assertNotIn("lesson-pages/",self.page.read_text(encoding="utf8"))

    def review(self, fmt, *args, ok=True):
        return self.call("review_turns",self.today,"--sessions",self.base/"logs",
                         "--workspace",self.root,"--format",fmt,*args,ok=ok)

    def test_pair_check_matches_the_original_assignment(self):
        answer = self.folder/"答案.md"
        before = self.body.read_bytes()
        out = self.call("lesson_index","pair",self.body,answer,"--expect","Q1","Q12","Q20",ok=False)
        for text in ["解析缺少 Q1", "题面缺少 Q20", "解析缺少 Q20"]:
            self.assertIn(text,out)
        answer.write_text("## Q1 A\nX\n## Q12 B\nY\n",encoding="utf8")
        self.call("lesson_index","pair",self.body,answer,"--expect","Q1","Q12")
        answer.write_text("## Q12 A\n## Q12 B\nX",encoding="utf8")
        out = self.call("lesson_index","pair",self.body,answer,ok=False)
        self.assertIn("解析重复 Q12",out)
        self.assertIn("解析空节 Q12",out)
        self.assertEqual(self.body.read_bytes(),before)

    def test_study_index_and_deep_links(self):
        index = self.root/"学习速查.html"
        self.assertFalse(index.exists())
        (self.home/"study-index.json").write_text(json.dumps({"enabled":True, "cards":[
            {"title":"概念比较", "keywords":"辨析", "note":"</script><script>example()</script>"}]}))
        (self.root/"2000-01-01-本节节奏.html").write_text("UNRELATED")
        self.call("sync","brief")
        text = index.read_text(encoding="utf8")
        for secret in ("SOLUTION_ONLY","UNLISTED_PRIVATE_NOTES","UNRELATED","<script>example()"):
            self.assertNotIn(secret,text)
        self.assertIn("学习速查.html",self.page.read_text(encoding="utf8"))
        self.assertIn("概念比较",self.call("lesson_index","find","辨析"))
        self.assertNotIn("Q12",self.call("lesson_index","find","Q1"))
        out = self.call("lesson_index","find","q12")
        self.assertIn("#s0900-b2-qQ12",out)
        self.assertNotIn("答案",out)
        self.assertIn("#s0900-b1-qQ12",self.call("lesson_index","find","Q12","--answers"))
        self.call("lesson_links","link","Q12",self.page,"s0900-b2-qQ12")
        self.call("lesson_links","link","Q13",self.page,"s0900-b2-qQ13",ok=False)

    def test_legacy_bold_labels_and_fenced_examples(self):
        self.body.write_text("## Review\n**Q1　First** A\n**Q12 Second** B\n~~~\n## Q99 Example\n~~~\n",encoding="utf8")
        answer = self.folder/"答案.md"
        answer.write_text("## Q1 A\nX\n## Q12 B\nY\n", encoding="utf8")
        self.call("lesson_index","pair",self.body,answer,"--expect","Q1","Q12")

    def test_unmanaged_index_is_preserved(self):
        index = self.root/"学习速查.html"
        index.write_text("personal notes")
        (self.home/"study-index.json").write_text('{"enabled":true}')
        self.assertIn("保留非托管",self.call("sync","brief"))
        self.assertEqual(index.read_text(),"personal notes")
        self.assertNotIn("学习速查.html",self.page.read_text(encoding="utf8"))

    def test_visible_only_and_paging(self):
        log = self.base/"logs"
        log.mkdir()
        now = datetime.now().astimezone()
        def event(text, stamp=now, kind="user_message"):
            return {"type":"event_msg","timestamp":stamp.isoformat(),
                    "payload":{"type":kind,"message":text}}
        for name, cwd in [("good",self.folder),("other",self.home)]:
            rows = [{"type":"session_meta","payload":{"cwd":str(cwd)}},
                    event("YESTERDAY",now-timedelta(days=1)),
                    event("PRIVATE_TOOL",kind="tool"),
                    event("<heartbeat>"),event("AUTOMATED",kind="agent_message"),
                    event(name+"-question"),event("x"*4100+"TAIL",kind="agent_message")]
            (log/("rollout-"+name+".jsonl")).write_text("\n".join(map(json.dumps,rows)),encoding="utf8")
        listing = self.review("codex")
        self.assertIn("匹配会话 1", listing)
        self.assertNotIn("question",listing)
        args = ["--session",listing.split()[0]]
        page = self.review("codex",*args)
        self.assertIn("good-question",page)
        for word in ("YESTERDAY","AUTOMATED","PRIVATE_TOOL","TAIL","other-question"):
            self.assertNotIn(word,page)
        more = page.split("续读 ")[1].splitlines()[0].split()
        self.assertIn("TAIL", self.review("codex",*args,*more))
        self.assertFalse((self.home/"sessions").exists())

    @unittest.skipUnless(sys.version_info >= (3,14),"Python 3.14+ for zstd")
    def test_compressed_session_and_error(self):
        from compression import zstd
        folder = self.base/"logs"/"demo"
        folder.mkdir(parents=True)
        path = folder/"session.v4.jsonl.zstd"
        rows = [{"cwd":str(self.root)},{"time":datetime.now().timestamp()*1000,
                "type":"user/message","data":{"content":"GROUP_QUESTION"}}]
        path.write_bytes(zstd.compress("\n".join(map(json.dumps,rows)).encode()))
        result = self.review("harness")
        self.assertNotIn("GROUP_QUESTION",result)
        self.assertIn("GROUP_QUESTION",self.review("harness","--session",result.split()[0]))
        path.write_bytes(b"not a session")
        result = self.review("harness",ok=False)
        self.assertIn("读取缺口",result)
        self.assertNotIn("Traceback",result)


if __name__ == "__main__":
    unittest.main()
