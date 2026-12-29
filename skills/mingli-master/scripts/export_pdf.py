#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
命理報告 → PDF(HTML 排版 + Chrome/Chromium headless 輸出)

用法:
  python3 export_pdf.py --name "王小明" --date "2026-06-13" --content "報告全文(Markdown)..."
  python3 export_pdf.py --name "王小明" --content-file report.md
可選:
  --out-dir DIR      輸出資料夾(預設目前資料夾)
  --keep-html        同時保留排版用的 HTML
  --webhook URL      經自己的 Apps Script(upload_pdf 處理器)上傳 Drive

支援的 Markdown:# ~ #### 標題、表格、- / 1. 清單、> 引言、---、**粗體**、`程式碼`
輸出 JSON:{"ok":true,"pdf_path":...,"filename":...};失敗時 ok:false 並以非 0 結束。

為什麼不用 reportlab:reportlab 無法載入 Noto CJK(OTF/CFF 字型),會靜默改用
Helvetica,中文全部變成方塊,而且不支援表格。改由 Chrome 排版,中文與表格都正常。
純標準庫,無外部 Python 依賴;需要本機有 Chrome 或 Chromium。
"""
import argparse, html, json, os, re, shutil, subprocess, sys, tempfile
from datetime import datetime

FONT_STACK = ('"Noto Sans CJK TC","Noto Sans TC","PingFang TC","Microsoft JhengHei",'
              '"Heiti TC","Noto Sans CJK SC",sans-serif')

CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: %s; font-size: 11pt; line-height: 1.7; color: #222; }
h1 { font-size: 18pt; margin: 0 0 4pt; }
h2 { font-size: 14pt; margin: 16pt 0 6pt; padding-bottom: 3pt; border-bottom: 1px solid #ccc; }
h3 { font-size: 12pt; margin: 12pt 0 4pt; }
h4 { font-size: 11pt; margin: 10pt 0 4pt; }
.meta { color: #777; font-size: 9pt; margin-bottom: 14pt; }
table { border-collapse: collapse; width: 100%%; margin: 6pt 0 10pt; page-break-inside: auto; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 4pt 6pt; vertical-align: top; text-align: left; }
th { background: #f2f2f2; }
blockquote { margin: 6pt 0; padding: 4pt 10pt; border-left: 3px solid #bbb; color: #555; }
code { font-family: monospace; background: #f4f4f4; padding: 0 2pt; }
hr { border: 0; border-top: 1px solid #ddd; margin: 12pt 0; }
ul, ol { margin: 4pt 0 8pt; padding-left: 18pt; }
p { margin: 4pt 0; }
""" % FONT_STACK


def inline(text):
    t = html.escape(text, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    return t


def _cells(line):
    s = line.strip()
    if s.startswith("|"): s = s[1:]
    if s.endswith("|"): s = s[:-1]
    return [c.strip() for c in s.split("|")]


def md_to_html(md):
    lines = md.replace("\r\n", "\n").split("\n")
    out, i, para = [], 0, []

    def flush():
        if para:
            out.append("<p>" + "<br>".join(inline(x) for x in para) + "</p>")
            para.clear()

    while i < len(lines):
        raw = lines[i]; s = raw.strip()
        if not s:
            flush(); i += 1; continue
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush(); n = len(m.group(1))
            out.append(f"<h{n}>{inline(m.group(2))}</h{n}>"); i += 1; continue
        if re.match(r"^(-{3,}|\*{3,})$", s):
            flush(); out.append("<hr>"); i += 1; continue
        # 表格:本行有 | 且下一行是分隔線
        if "|" in s and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{2,}", lines[i + 1].strip()):
            flush()
            head = _cells(s); i += 2; rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i])); i += 1
            t = ["<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"]
            for r in rows:
                r = r + [""] * (len(head) - len(r))
                t.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r[:len(head)]) + "</tr>")
            out.append("".join(t) + "</tbody></table>"); continue
        if s.startswith(">"):
            flush(); q = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q.append(inline(lines[i].strip()[1:].strip())); i += 1
            out.append("<blockquote>" + "<br>".join(q) + "</blockquote>"); continue
        if re.match(r"^[-*]\s+", s) or re.match(r"^\d+[.)]\s+", s):
            flush(); ordered = bool(re.match(r"^\d", s)); items = []
            pat = r"^\d+[.)]\s+" if ordered else r"^[-*]\s+"
            while i < len(lines) and re.match(pat, lines[i].strip()):
                items.append(inline(re.sub(pat, "", lines[i].strip()))); i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{x}</li>" for x in items) + f"</{tag}>"); continue
        para.append(s); i += 1
    flush()
    return "\n".join(out)


def build_html(name, date, content):
    body = md_to_html(content)
    return (f'<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">'
            f'<title>{html.escape(name)}_{html.escape(date)}</title><style>{CSS}</style></head><body>'
            f'<h1>命理分析報告</h1><div class="meta">當事人:{html.escape(name)}　　日期:{html.escape(date)}</div>'
            f'{body}</body></html>')


def find_chrome():
    env = os.environ.get("CHROME_PATH")
    if env and os.path.exists(env): return env
    for c in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
        p = shutil.which(c)
        if p: return p
    for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(p): return p
    return None


def has_cjk_font():
    """Linux 用 fc-list 檢查;沒有 fc-list(Mac/Windows)時回傳 None 代表不檢查,系統內建中文字型。"""
    if not shutil.which("fc-list"): return None
    try:
        r = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, text=True, timeout=20)
        return bool(r.stdout.strip())
    except Exception:
        return None


def pdf_has_cjk(pdf_path):
    """有 pdffonts 時確認 PDF 內嵌了中文字型;沒有工具回傳 None。"""
    if not shutil.which("pdffonts"): return None
    try:
        r = subprocess.run(["pdffonts", pdf_path], capture_output=True, text=True, timeout=20)
        txt = r.stdout.lower()
        return any(k in txt for k in ("cjk", "notosans", "notoserif", "pingfang", "jhenghei", "heiti", "mingliu"))
    except Exception:
        return None


def make_pdf(name, date, content, out_path, keep_html=False):
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("找不到 Chrome/Chromium。請安裝 Chrome,或用環境變數 CHROME_PATH 指定執行檔位置")
    if has_cjk_font() is False:
        raise RuntimeError("系統沒有中文字型。Debian/Ubuntu 請執行:sudo apt install fonts-noto-cjk")
    html_path = os.path.splitext(out_path)[0] + ".html"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(build_html(name, date, content))
    profile = tempfile.mkdtemp(prefix="mingli-chrome-")
    cmd = [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
           f"--user-data-dir={profile}", f"--print-to-pdf={out_path}", "file://" + os.path.abspath(html_path)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        if not keep_html and os.path.exists(html_path): os.remove(html_path)
    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise RuntimeError("Chrome 沒有產生 PDF:" + (r.stderr or r.stdout)[-500:])
    if pdf_has_cjk(out_path) is False:
        raise RuntimeError("PDF 未嵌入中文字型,中文可能顯示為方塊;請安裝 Noto CJK 字型後重試")
    return out_path


def upload_drive(pdf_path, filename, webhook_url):
    """透過自己的 Apps Script 端點上傳(base64 POST,需 upload_pdf 處理器)"""
    import urllib.request, base64
    payload = json.dumps({"action": "upload_pdf", "filename": filename,
                          "data": base64.b64encode(open(pdf_path, "rb").read()).decode()}).encode()
    req = urllib.request.Request(webhook_url, data=payload,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"ok": False, "error": str(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--content", help="報告全文(Markdown)")
    g.add_argument("--content-file", help="報告全文檔案(UTF-8 Markdown)")
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--keep-html", action="store_true")
    ap.add_argument("--webhook", help="Apps Script URL(含 upload_pdf 處理)")
    a = ap.parse_args()

    content = a.content if a.content is not None else open(a.content_file, encoding="utf-8").read()
    os.makedirs(a.out_dir, exist_ok=True)
    filename = f"{a.name}_{a.date}.pdf"
    out_path = os.path.abspath(os.path.join(a.out_dir, filename))
    try:
        make_pdf(a.name, a.date, content, out_path, a.keep_html)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)); sys.exit(1)
    result = {"ok": True, "pdf_path": out_path, "filename": filename}
    if a.webhook:
        result["drive"] = upload_drive(out_path, filename, a.webhook)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
