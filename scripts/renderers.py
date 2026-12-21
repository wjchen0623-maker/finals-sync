"""Private, pinned reading dependencies. Only setup may fetch files."""
import base64
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zlib

HERE = Path(__file__).resolve().parent
PDF_DIR = "pdfium-5.15.2"
MATH = "katex-0.19.1.min.js"
# Integrity value from https://katex.org/docs/browser
SRI = "a1WQdjRj162i159OYq041X6I4K8NenkrI09LlPmiHg0YOb7CR+wJOraXwK9abpnE"


def verified(data):
    return base64.b64encode(hashlib.sha384(data).digest()).decode() == SRI


def mathfile(home, plan):
    if plan.get("localKatex") is not True:
        return None
    if not plan.get("managedKatex"):
        old = home/"katex.min.js"
        if old.is_file() and not old.is_symlink():
            return old
    path = home/MATH
    if path.is_file() and not path.is_symlink() and verified(path.read_bytes()):
        return path


def install_math(home, plan, offline):
    path = mathfile(home,plan)
    if path:
        return path.name
    target = home/MATH
    if target.is_symlink() or target.exists() and not verified(target.read_bytes()):
        raise ValueError("本地组件校验失败，保留原文件，请先核实 "+MATH)
    if not target.exists():
        if offline:
            raise ValueError("离线且无已验证组件")
        for url in ("https://cdn.jsdelivr.net/npm/katex@0.19.1/dist/katex.min.js",
                    "https://unpkg.com/katex@0.19.1/dist/katex.min.js"):
            try:
                with urllib.request.urlopen(url,timeout=15) as response:
                    data = response.read(1024*1024)
                if not verified(data):
                    raise ValueError("KaTeX 下载校验失败")
                with tempfile.TemporaryDirectory(dir=home) as tmp:
                    file = Path(tmp)/MATH
                    file.write_bytes(data)
                    file.replace(target)
                break
            except OSError as exc:
                if "unpkg.com" in url:
                    raise ValueError("无法获取 KaTeX，请检查网络") from exc
    return MATH


def pdfium_render(lib, src, number, output):
    # This isolated process handles a single page. No Pillow or compiler needed.
    sys.path.insert(0,str(lib))
    import pypdfium2 as pdf
    import pypdfium2.raw as raw
    with pdf.PdfDocument(str(src)) as doc:
        if not 1 <= number <= len(doc):
            raise ValueError("页码超出范围")
        page=doc[number-1]
        scale=1840/max(page.get_size())
        bitmap=page.render(scale=scale, force_bitmap_format=raw.FPDFBitmap_BGR, rev_byteorder=True)
        width,height=bitmap.width,bitmap.height
        pixels=bytes(bitmap.buffer)
        rows=b"".join(b"\0"+pixels[y*bitmap.stride:y*bitmap.stride+width*3] for y in range(height))
        def chunk(name,data):
            return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data))
        output.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">2I5B",width,height,8,2,0,0,0))
                           +chunk(b"IDAT",zlib.compress(rows,3))+chunk(b"IEND",b""))


def poppler():
    exe=shutil.which("pdftoppm")
    if exe and Path(exe).resolve().parent != Path.cwd().resolve():
        return exe


def backend(home):
    lib=home/PDF_DIR
    if not lib.is_symlink() and (lib/"pypdfium2"/"__init__.py").is_file():
        return lib
    return poppler()


def convert(engine, src, number, stem):
    if isinstance(engine, Path):
        out=stem.with_suffix(".png")
        command=[sys.executable,"-I","-X","utf8",str(HERE/"renderers.py"),str(engine),str(src),str(number),str(out)]
    else:
        out=stem.with_suffix(".jpg")
        command=[engine,"-f",str(number),"-l",str(number),"-singlefile","-jpeg",
                 "-jpegopt","quality=90","-scale-to","1840",str(src),str(stem)]
    result=subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=45,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode or not out.is_file() or not out.stat().st_size:
        raise ValueError("PDF 转图失败，请检查组件、页码与文件权限")
    return out


def probe(engine, folder):
    # One synthetic page. Never read course material for the dependency check.
    src=folder/"check.pdf"
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 80] /Resources << >> >>"]
    data=b"%PDF-1.4\n"
    xref="xref\n0 4\n0000000000 65535 f \n"
    for n,obj in enumerate(objects,1):
        xref+=f"{len(data):010d} 00000 n \n"
        data+=f"{n} 0 obj\n".encode()+obj+b"\nendobj\n"
    src.write_bytes(data+(xref+f"trailer\n<< /Root 1 0 R /Size 4 >>\nstartxref\n{len(data)}\n%%EOF\n").encode())
    convert(engine,src,1,folder/"check")


def install_pdf(home, offline):
    target=home/PDF_DIR
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        folder=Path(tmp)
        engine=backend(home)
        if engine:
            try:
                probe(engine,folder)
                return "PDFium" if isinstance(engine,Path) else "Poppler"
            except (ValueError, OSError, subprocess.TimeoutExpired):
                if isinstance(engine,Path):
                    raise
        if offline:
            raise ValueError("离线且无可用的 pdftoppm 或 PDFium")
        if target.is_symlink() or target.exists():
            raise ValueError("PDFium 目录异常，请核实原文件")
        stage=folder/"lib"
        result=subprocess.run([sys.executable,"-I","-m","pip","--isolated","--disable-pip-version-check",
            "install","--index-url","https://pypi.org/simple","--no-input","--retries","1","--timeout","20",
            "--target",str(stage),"--no-deps","--no-compile","--only-binary=:all:","--require-hashes",
            "-r",str(HERE/"pdfium.txt")],capture_output=True,timeout=110)
        if result.returncode:
            raise ValueError("PDFium 安装未完成，请检查 pip、网络或平台支持，也可提供 pdftoppm")
        probe(stage,folder)
        stage.rename(target)
        return "PDFium"


def prepare(home,plan,offline):
    status={}
    for key,title in (("localKatex","数学公式"),("autoPdf","PDF 页内预览")):
        if not plan.get(key):
            status[title]="保留原设置（未开启）"
            continue
        try:
            dependency=install_math(home,plan,offline) if key=="localKatex" else install_pdf(home,offline)
            status[title]="已就绪 · "+dependency
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            status[title]="待补 · "+str(exc)
    return status


if __name__=="__main__":
    pdfium_render(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]),Path(sys.argv[4]))
