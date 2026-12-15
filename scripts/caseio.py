"""输入适配层：把平台给的 /input 目录（或任意 case.json）读成统一任务，并补齐来源元数据。

设计原则
- 字段名不硬绑：同一含义允许多个键名（text/content/body、path/file/pdf…），
  官方 case.json 换了键名也能读。
- 找不到就当没有：缺文件、缺字段不抛异常，记录到 `warnings`，让主流程继续产出一份
  可读的空结果，而不是在评测机上崩掉。
- 元数据只写能核实的：作者、年份、版本、DOI 要么来自 case.json，要么从正文首页按规则抽取；
  抽不到就写 null，并记进 `meta.missing`，绝不按论文名猜。
"""
import json
import os
import re
import shutil
import subprocess

TEXT_KEYS = ("text", "content", "body", "full_text", "paper_text", "raw_text",
             "material_text", "passage", "abstract", "excerpt", "document_text")
PATH_KEYS = ("path", "file", "file_path", "pdf", "source", "paper_path", "document",
             "material_path", "pdf_path", "doc_path", "filepath", "input_path",
             "source_path", "local_path", "attachment")
ID_KEYS = ("id", "paper_id", "source_id", "doi", "arxiv_id", "doc_id", "identifier")
TITLE_KEYS = ("title", "name", "paper_title")
CLAIM_KEYS = ("claims", "assertions", "questions", "statements", "queries", "items")
LIST_KEYS = ("papers", "documents", "docs", "inputs", "files", "sources",
             "materials", "attachments", "assets")

# case.json 里"问题/任务"的键；和"待核验断言"分开，二者可以同时出现。
QUESTION_LIST_KEYS = ("questions", "queries", "tasks", "task_questions", "items",
                      "question_list", "question_set")
CLAIM_LIST_KEYS = ("claims", "assertions", "statements", "claim_list", "findings")
QUESTION_TEXT_KEYS = ("question", "q", "prompt", "ask", "text")
QUESTION_ID_KEYS = ("id", "qid", "question_id", "q_id", "name", "task_id")
CONSTRAINT_KEYS = ("constraints", "input_constraints", "rules", "requirements")
SCOPE_KEYS = ("evidence_scope", "evidence_range", "grading_scope", "scope",
              "evidence_scope_note")
LANG_KEYS = ("language", "lang", "source_language", "target_language", "target_lang",
             "source_lang", "locale")
READABLE_EXTS = (".pdf", ".txt", ".md", ".docx", ".pptx", ".xlsx", ".html", ".htm",
                 ".csv", ".tsv")

DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")
ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.I)
ARXIV_DATE_RE = re.compile(
    r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+"
    r"((?:19|20)\d{2})\b", re.I)
YEAR_RE = re.compile(r"(?:©|\(c\)|copyright|published|received|accepted)[^\d]{0,40}((?:19|20)\d{2})", re.I)
ANY_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")


LAST_PDF_FALLBACK = [None]


def _find_poppler(name):
    """找 pdftotext：PATH → 环境变量 → 运行时自带的 poppler（不在 PATH 里）。"""
    exe = shutil.which(name)
    if exe:
        return exe
    env = os.environ.get(name.upper().replace("-", "_"))
    if env and os.path.exists(env):
        return env
    roots = [os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMFILES"), "/usr/local/bin"]
    for root in [r for r in roots if r]:
        base = os.path.join(root, "com.bohrium.runtime")
        if not os.path.isdir(base):
            continue
        for dirpath, _dirs, files in os.walk(base):
            if name + ".exe" in files or name in files:
                cand = os.path.join(dirpath, name + (".exe" if os.name == "nt" else ""))
                if os.path.exists(cand):
                    return cand
    return None


def pdftotext(path, layout=False):
    """调系统 pdftotext；缺失时给出可执行的错误信息，由调用方降级或上报。"""
    exe = _find_poppler("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not found; convert the PDF to text first or install poppler-utils")
    cmd = [exe, "-enc", "UTF-8"]
    if layout:
        cmd.append("-layout")
    cmd += [path, "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("pdftotext failed: %s" % p.stderr.decode("utf-8", "replace")[:200])
    return p.stdout.decode("utf-8", "replace")


def read_docx(path):
    """docx 就是 zip 里的 XML，用标准库直接取段落，不引入 python-docx 依赖。

    段落按 `<w:p>` 切，单元格各自是段落，所以表格会被读成"每格一行"；
    这比读不出来强，但表格列名与数值的对应关系仍需人工判断（同 PDF 表格的局限）。
    """
    import html
    import zipfile
    with zipfile.ZipFile(path) as z:
        try:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        except KeyError:
            raise RuntimeError("docx has no word/document.xml")
    paras = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
    if not paras:
        paras = [xml]
    out = []
    for p in paras:
        runs = re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S)
        line = html.unescape("".join(runs)).strip()
        if line:
            out.append(line)
    text = "\n".join(out)
    text = re.sub(r"[ \t]+", " ", text)
    return text


def read_pptx(path):
    """pptx 也是 zip+XML：按 slideN.xml 顺序取 `<a:t>`，不引入 python-pptx。"""
    import html
    import zipfile
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist()
                 if re.match(r"ppt/slides/slide\d+\.xml$", n)]
    if not names:
        raise RuntimeError("pptx has no ppt/slides/slide*.xml")

    def num(n):
        m = re.search(r"slide(\d+)\.xml$", n)
        return int(m.group(1)) if m else 0

    out = []
    with zipfile.ZipFile(path) as z:
        for n in sorted(names, key=num):
            xml = z.read(n).decode("utf-8", "replace")
            pieces = [html.unescape(t) for t in
                      re.findall(r"<a:t[^>]*>(.*?)</a:t>", xml, re.S)]
            line = re.sub(r"\s+", " ", " ".join(pieces)).strip()
            if line:
                out.append("## Slide %d\n%s" % (num(n), line))
    return "\n\n".join(out)


def read_xlsx(path):
    """xlsx 用标准库读 sharedStrings 与 sheet XML，按行输出制表符分隔文本。

    只做"文本层"取数：合并单元格、公式缓存值和列宽不解释；下游以原文回查为准。
    """
    import html
    import zipfile
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            xml = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
            for si in re.findall(r"<si[ >].*?</si>", xml, re.S):
                texts = [html.unescape(t) for t in
                         re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)]
                shared.append("".join(texts))
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            raise RuntimeError("xlsx has no xl/worksheets/sheet*.xml")
        out = []
        for n in sheets:
            xml = z.read(n).decode("utf-8", "replace")
            lines = []
            for row in re.findall(r"<row[ >].*?</row>", xml, re.S):
                vals = []
                for c in re.findall(r"<c[ >].*?</c>", row, re.S):
                    vm = re.search(r"<v[^>]*>(.*?)</v>", c, re.S)
                    v = html.unescape(vm.group(1)) if vm else ""
                    if 't="s"' in c and v.isdigit():
                        v = shared[int(v)] if int(v) < len(shared) else ""
                    elif 't="inlineStr"' in c:
                        v = "".join(html.unescape(t) for t in
                                    re.findall(r"<t[^>]*>(.*?)</t>", c, re.S))
                    vals.append(v.strip())
                while vals and not vals[-1]:
                    vals.pop()
                if vals:
                    lines.append("\t".join(vals))
            if lines:
                out.append("## %s\n%s" % (n.rsplit("/", 1)[-1], "\n".join(lines)))
    return "\n\n".join(out)


def read_html(path):
    """html 取可见文本：去掉 script/style/标签，保留块级换行。"""
    import html
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        raw = fh.read()
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in raw.splitlines()]
    return "\n".join(l for l in lines if l)


def _read_plain(path):
    """读文本文件；带 NUL 或明显不可解码的二进制不当文本读，直接报错。"""
    with open(path, "rb") as fh:
        data = fh.read()
    if b"\x00" in data[:4096]:
        raise RuntimeError("binary file without a text layer: %s" % os.path.basename(path))
    return data.decode("utf-8-sig", "replace")


def read_text_with_source(path, layout=False):
    """PDF 走三层：pdftotext → 内置解析 → 明确报错。返回值第二项说明用了哪一层。

    `NANOPUB_PDF_LAYER=builtin` 可强制走内置解析器（用来复跑"没有 poppler"的场景，
    也让两层能被分别测量）；`auto`（默认）逐层降级，`poppler` 只允许 poppler。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return read_docx(path), "docx"
    if ext == ".pptx":
        return read_pptx(path), "pptx"
    if ext == ".xlsx":
        return read_xlsx(path), "xlsx"
    if ext in (".html", ".htm"):
        return read_html(path), "html"
    if ext != ".pdf":
        return _read_plain(path), "text"
    want = (os.environ.get("NANOPUB_PDF_LAYER") or "auto").strip().lower()
    first = RuntimeError("pdftotext disabled by NANOPUB_PDF_LAYER=builtin")
    if want != "builtin":
        try:
            return pdftotext(path, layout=layout), "pdftotext"
        except RuntimeError as exc:
            first = exc
            # 加密 PDF：poppler 打不开时不要退回内置解析器（解出来的是密文乱码）
            try:
                with open(path, "rb") as fh:
                    head = fh.read(8192)
            except OSError:
                head = b""
            if b"/Encrypt" in head:
                raise RuntimeError("PDF is encrypted and pdftotext could not open it (%s)" % exc)
            if want == "poppler":
                raise
    try:
        import pdffallback
        text, stats = pdffallback.extract(path)
    except Exception as e:                        # 兜底自身出错也不能挡住报错
        raise RuntimeError("%s; builtin extractor crashed: %s" % (first, e))
    LAST_PDF_FALLBACK[0] = str(first)[:160]
    if text:
        return text, "builtin(%d chars, %s streams)" % (len(text), stats.get("text_streams"))
    raise RuntimeError("%s; builtin extractor unusable (%s)"
                       % (first, stats.get("reason") or "unknown"))


def read_text_any(path, layout=False):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return read_docx(path)
    if ext == ".pptx":
        return read_pptx(path)
    if ext == ".xlsx":
        return read_xlsx(path)
    if ext in (".html", ".htm"):
        return read_html(path)
    if ext == ".pdf":
        return pdftotext(path, layout=layout)
    return _read_plain(path)


def text_quality(text):
    """粗略的文本质量指标，用来判断"抽不出可用内容"而不是"内容为空"。"""
    t = str(text or "")
    chars = len(t.strip())
    letters = sum(1 for ch in t if ch.isalpha())
    return {"chars": chars,
            "alpha_ratio": round(letters / max(1, chars), 3),
            "cjk_ratio": round(sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff") / max(1, chars), 3),
            "line_breaks": t.count("\n")}


def diagnose(text, path=""):
    """返回给使用者看的告警：没有文字层、文字层损坏、内容过短。"""
    q = text_quality(text)
    out = []
    if q["chars"] < 200:
        out.append("almost no extractable text (%d chars) from %s; "
                   "the PDF may be scanned and need OCR" % (q["chars"], path or "input"))
    elif q["alpha_ratio"] < 0.25 and q["cjk_ratio"] < 0.15:
        out.append("text has few letters (%d%%); extraction may have failed"
                   % round(100 * q["alpha_ratio"]))
    return out, q


def _first(d, keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k):
            return d[k]
    return None


def _extract_doi(text):
    m = DOI_RE.search(text or "")
    if not m:
        return None
    doi = m.group(0).rstrip(".,;)").lower()
    return doi


NAME_NOISE = re.compile(r"[*\u2217\u2020\u2021\u00a7\u00b6\u266f#\u00b0\u00b9\u00b2\u00b3\u2070-\u2079\d]|\{[^}]*\}|<[^>]*>")


def clean_name(x):
    """去掉星号/剑号/上标数字/邮箱括号，保留姓名本身。"""
    x = NAME_NOISE.sub(" ", str(x or ""))
    x = re.sub(r"\s+", " ", x).strip(" ,;:")
    return x


def _extract_authors(text):
    """在标题与 Abstract 之间找作者行；找不到返回 None，不猜。"""
    head = (text or "")[:4000]
    m = re.search(r"(?is)\babstract\b", head)
    front = head[:m.start()] if m else head[:1500]
    lines = [re.sub(r"\s+", " ", l).strip() for l in front.splitlines()]
    lines = [l for l in lines if l and len(l) < 300 and not l.lower().startswith(("http", "www"))]
    for line in lines[:12]:
        cand = clean_name(line)
        parts = [p.strip() for p in re.split(r",|;|\band\b|&|\s{2,}", cand) if p.strip()]
        names = [p for p in parts if 1 < len(p.split()) <= 4 and all(w[:1].isupper() for w in p.split())]
        if len(names) >= 2:
            return names[:20]
    return None


AFFIL = {"brain", "research", "university", "institute", "google", "deepmind", "inc", "ltd",
         "college", "school", "lab", "laboratory", "openai", "ai", "center", "centre", "gmbh"}


NAME_PARTICLES = {"van", "von", "de", "der", "la", "di", "da", "del", "bin", "al"}
INST_WORDS = {"universite", "universidad", "universitat", "universitaet", "universitat",
              "ecole", "institute", "institut", "laboratory", "laboratoire", "department",
              "school", "college", "centre", "center", "academy", "hospital", "inc", "ltd",
              "research", "team", "lab", "ens", "cnrs", "inria", "paris-saclay", "gmbh",
              "google", "microsoft", "deepmind", "meta", "openai", "university"}
NAME_MARKS = re.compile(r"[*\u2217\u2020\u2021\u00a7\u00b6\u2016\d\u00b9\u00b2\u00b3\u2070-\u207f]")


def _fold(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(s).lower())
                   if not unicodedata.combining(c))


def _clean_name_tok(tok):
    t = NAME_MARKS.sub("", str(tok or ""))
    t = t.replace("{", "").replace("}", "").replace("~", "").strip()
    return re.sub(r"^[\s,;:.]+|[\s,;:.]+$", "", t)


def _name_like(tok):
    t = _clean_name_tok(tok)
    if not t or "@" in t or len(t) < 4 or len(t) > 48:
        return False
    words = t.split()
    if not 2 <= len(words) <= 4:
        return False
    low = [_fold(w.strip(".,")) for w in words]
    if any(w in AFFIL for w in words) or any(w in INST_WORDS for w in low):
        return False
    # 全大写虚词碎片（"EASONING AND"、"CTING IN"）是损毁标题的残片，不是人名
    if not re.search(r"[a-z]", t) and re.search(r"\b(?:AND|IN|OF|THE|FOR|WITH|ON|TO)\b", t):
        return False
    if not t[:1].isupper():
        if words[0].lower() not in NAME_PARTICLES:
            return False
    if not words[-1][:1].isupper():
        return False
    letters = sum(1 for c in t if c.isalpha())
    return letters / len(t) >= 0.75


def _authors_multi(lines):
    """一行多作者（ICLR/Google 版式）：`A B*, C D, E F`，可跨多行。
    以"一行里出现 ≥2 个像人名的片段"为起点，按行推进到不再是名字为止。"""
    best = []
    for i, raw in enumerate(lines[:50]):
        toks = [_clean_name_tok(x) for x in raw.split(",")]
        good = [x for x in toks if _name_like(x)]
        if len(good) < 2:
            continue
        names = list(good)
        for nxt in lines[i + 1:i + 6]:
            nxt_toks = [_clean_name_tok(x) for x in nxt.split(",")]
            more = [x for x in nxt_toks if _name_like(x)]
            if not more:
                break
            names.extend(more)
            if not nxt.rstrip().endswith(","):
                break
        if len(names) > len(best):
            best = names
    return best


def _authors_by_email(lines):
    """arXiv 版式：作者名单独一行，下面跟机构与邮箱。
    用"姓氏或名字出现在邮箱本地名里"确认，避免把机构行（Google Brain）当成作者。
    返回 (names, partial)：partial 表示候选作者行多于匹配到的名字，列表不完整。"""
    clean = clean_name

    cands, names, picked = [], [], []
    for i, raw in enumerate(lines[:80]):
        line = clean(raw)
        words = line.split()
        if not (2 <= len(words) <= 3) or "@" in line:
            continue
        if "," in line:                        # "Gif-sur-Yvette, France" 是地名行
            continue
        if any(w.lower().strip(".,") in AFFIL for w in words):
            continue
        if not all(w[:1].isupper() for w in words):
            continue
        cands.append(i)
        window = " ".join(lines[i + 1:i + 9]).lower()      # 邮箱可能隔 7 行机构信息
        mails = re.findall(r"[\w.\-]+@[\w.\-]+", window)
        first = words[0].lower().strip(".,")
        surname = words[-1].lower().strip(".,")
        hit = False
        for m in mails:
            local = m.split("@")[0]
            if (surname and len(surname) >= 4 and surname in local) or (len(first) >= 4 and local.startswith(first)):
                hit = True
                break
        if not hit:
            # 没有邮箱的版式（剑桥那类）：名字后面紧跟 Laboratory/Department/University
            nxt = " ".join(lines[i + 1:i + 3]).lower()
            if any(w in nxt for w in ("laborator", "department", "universit",
                                      "institute", "centre", "center", "school")):
                hit = True
        if hit:
            names.append(line)
            picked.append(i)
    if len(names) < 2:
        return None, False
    # 只有"作者块内部还有没匹配上的候选行"才算不全；机构行已被上面的过滤挡掉
    last = max(picked) if picked else -1
    partial = any(i in cands and i not in picked for i in range(0, last + 1))
    return names, partial


AUTHOR_AFFIL = re.compile(r"[*\u2217\u2020\u2021\u00a7\u00b6\u266f#\d]+")
AUTHOR_NAME = re.compile(r"\b[A-Z][a-z]+(?:[-\s][A-Z][a-z]+){1,3}\b")
NOT_A_NAME = {"University", "Institute", "Department", "Abstract", "Google", "Open", "AI",
              "Microsoft", "Research", "Laboratory", "College", "School", "arXiv", "Preprint",
              "Equal", "Contribution", "Corresponding", "Author", "Work", "Done", "Published",
              "Conference", "Proceedings", "Figure", "Table"}
TITLE_WORDS = {"Learning", "Models", "Model", "Language", "Languages", "Visual", "Vision",
               "Supervision", "Adaptation", "Efficient", "Training", "Reasoning", "Acting",
               "Transformers", "Recognition", "Scale", "Low", "Rank", "Quantized", "Finetuning",
               "Instructions", "Human", "Feedback", "Transferable", "Natural", "Supervised",
               "Questions", "Words", "Image", "Values", "Attention", "Works"}


def _clean_name(s):
    words = [w for w in s.split() if w.strip(".")]
    if len(words) < 2 or len(words) > 3:
        return None
    if any(w in NOT_A_NAME for w in words):
        return None
    if any(w in TITLE_WORDS for w in words):
        return None
    if not all(w[:1].isupper() for w in words):
        return None
    return " ".join(words)


def filter_title_authors(authors, title):
    """标题的次行也可能像人名（BERT: "Language Understanding"）：按最终标题剔除。"""
    tl = (title or "").lower()
    if not tl:
        return list(authors or [])

    def _dedupe(a):
        w = a.split()
        if not w:
            return a
        last = w[-1]
        for n in range(len(last) // 2, 3, -1):
            x = last[-n:]
            if last[:-n].endswith(x):
                last = last[:-n]
                break
        return " ".join(w[:-1] + [last])

    return [a for a in (authors or []) if a.lower() not in tl and _dedupe(a).lower() not in tl]


def authors_from_head(text, max_authors=20):
    """从首页文本里抽作者；单行多作者与逐行姓名两种版式都覆盖。"""
    lines = [re.sub(r"\s+", " ", l).strip() for l in (text or "").splitlines()[:80]]
    lines = [l for l in lines if l]
    for idx, line in enumerate(lines[:12]):
        if len(line) < 12:
            continue
        # 用分隔符替换脚注/数字，避免 "Alec Radford * 1 Jong Wook Kim" 被连成一个名字
        marked = AUTHOR_AFFIL.sub("|", line)
        found = []
        for frag in marked.split("|"):
            frag = re.sub(r"\s+", " ", frag).strip(" ,;")
            for m in AUTHOR_NAME.finditer(frag):
                name = _clean_name(m.group(0))
                if name and _name_like(name):
                    found.append(name)
        if len(found) >= 2:
            toks = re.sub(r"\s+", " ", AUTHOR_AFFIL.sub(" ", line)).strip(" ,;").split()
            if len(toks) >= 5 and "," not in line and len(toks) % 2 == 0:
                chunks = [" ".join(toks[k:k + 2]) for k in range(0, len(toks), 2)]
                if all(_name_like(c) for c in chunks):
                    found = chunks
            uniq = []
            for f in found:
                if f not in uniq:
                    uniq.append(f)
            # 同一作者块可能从上一行的单人作者开始（BERT: "Jacob Devlin" 单独一行）
            prefix = []
            for prev in lines[max(0, idx - 3):idx]:
                sp = re.sub(r"\s+", " ", AUTHOR_AFFIL.sub(" ", prev)).strip(" ,;")
                if not sp or len(prev) > 60:
                    continue
                nm = [_clean_name(m.group(0)) for m in AUTHOR_NAME.finditer(sp)]
                nm = [x for x in nm if x and _name_like(x)]
                if not nm and _name_like(sp):
                    nm = [sp]
                if len(nm) == 1 and sp.replace(nm[0], "").strip(" ,;") == "" and \
                        all(len(w) >= 2 for w in nm[0].split()):
                    prefix.append(nm[0])        # 单字母词是字距标题的残留（"L ANGUAGE M ODELS"），不要
            uniq = prefix + [u for u in uniq if u not in prefix]
            # 作者常常跨多行：向后看，能出姓名就并进来，遇到机构/摘要就停
            for nxt in lines[idx + 1: idx + 13]:
                low = nxt.lower()
                if "abstract" in low:
                    break
                if "@" in nxt:
                    continue
                if re.search(r"(?i)\barxiv:|\bdoi:|\bpreprint\b", nxt) or re.match(r"^\d+\s", nxt):
                    continue
                marked_n = AUTHOR_AFFIL.sub("|", nxt)
                more = []
                affil = any(w.lower().strip(".,") in INST_WORDS or w.lower().strip(".,") in AFFIL
                            for w in re.split(r"[\s,]+", nxt))
                if affil:
                    break
                for frag in marked_n.split("|"):
                    frag = re.sub(r"\s+", " ", frag).strip(" ,;")
                    for m in AUTHOR_NAME.finditer(frag):
                        name = _clean_name(m.group(0))
                        if name and _name_like(name):
                            more.append(name)
                fresh = [n for n in more if n not in uniq]
                if fresh:
                    uniq.extend(fresh)
                elif affil:
                    break
            return uniq[:max_authors], True
    collected = []
    for line in lines[:80]:
        if not line.strip():
            continue
        if not re.search(r"[A-Za-z\u4e00-\u9fff]", line):
            continue                      # 只有符号/脚注编号的行不清空已收集的作者
        if len(re.sub(r"[^A-Za-z\u4e00-\u9fff]", "", line)) <= 1:
            continue                      # 字距碎片（单字母行）同理
        low = line.lower()
        if "abstract" in low:
            break
        if "@" in line:
            continue                      # 邮箱行：作者块里常见（BatchNorm: name / email / name）
        if len(line) > 48:
            # 一行多作者的长行（BERT 版式）先按 2 词一组判定，纯姓名就收下
            hstripped = re.sub(r"\s+", " ", AUTHOR_AFFIL.sub(" ", line)).strip(" ,;")
            htoks = hstripped.split()
            if "," not in hstripped and len(htoks) >= 4 and len(htoks) % 2 == 0 and \
                    all(("-" in t or t[:1].isupper()) for t in htoks):
                hcand = [" ".join(htoks[k:k + 2]) for k in range(0, len(htoks), 2)]
                if all(_name_like(c) for c in hcand):
                    collected.extend(hcand)
                    continue
            hparts = [p.strip(" ,;") for p in hstripped.split(",") if p.strip(" ,;")]
            if len(hparts) >= 2:
                hnames = []
                hok = True
                for hp in hparts:
                    hp2 = re.sub(r"[*\u2020\u2021\u00a7\u00b6#\d]+", " ", hp).strip()
                    if not _name_like(hp2):
                        hok = False
                        break
                    hnames.append(hp2)
                if hok:
                    collected.extend(hnames)
                    continue
            if len(collected) >= 2:
                break
            collected = []
            continue
        if re.search(r"(?i)\barxiv:|\bdoi:|\bpreprint\b", line) or re.match(r"^\d+\s", line):
            continue                      # arXiv 元数据行可能插在作者中间（QLoRA）
        if any(w.lower().strip(".,") in INST_WORDS or w.lower().strip(".,") in AFFIL
               for w in re.split(r"[\s,]+", line)):
            continue                      # 机构行：跳过，后面可能还有作者（CVPR 版式）
        stripped = re.sub(r"\s+", " ", AUTHOR_AFFIL.sub(" ", line)).strip(" ,;")
        found = [_clean_name(m.group(0)) for m in AUTHOR_NAME.finditer(stripped)]
        found = [f for f in found if f and _name_like(f)]
        # 一整行挤了 ≥3 个名字、且没有分隔符（BERT 版式）：按 2 词一组切开
        toks = stripped.split()
        if len(toks) >= 5 and all(("-" in t or t[:1].isupper()) for t in toks) and "," not in stripped:
            chunks = [" ".join(toks[k:k + 2]) for k in range(0, len(toks) - 1, 2)]
            if len(toks) % 2 == 0 and len(chunks) >= 2 and all(_name_like(c) for c in chunks):
                found = chunks
        if not found and _name_like(stripped):
            found = [stripped]                 # 中间名缩写："Carroll L. Wainwright"
        # 空格分隔的一行多作者（ResNet/BERT 的内置解析文本）：按 2 词一组切成姓名
        multi = []
        if "," not in stripped and len(toks) >= 4 and len(toks) % 2 == 0 and \
                all(("-" in t or t[:1].isupper()) for t in toks):
            cand = [" ".join(toks[k:k + 2]) for k in range(0, len(toks), 2)]
            if all(_name_like(c) for c in cand):
                multi = cand
        if multi:
            collected.extend(multi)
            continue
        if len(found) == 1 and stripped.replace(found[0], "").strip(" ,;") == "":
            collected.append(found[0])
        elif len(collected) >= 2:
            break
        else:
            collected = []
    if len(collected) >= 2:
        uniq = []
        for f in collected:
            if f not in uniq:
                uniq.append(f)
        return uniq[:max_authors], True
    return [], True


def paper_meta(text, given=None):
    """给定文本与已知字段，返回补全后的元数据；source 标明来自 case 还是正文推断。"""
    given = given or {}
    meta = {"id": given.get("id"), "title": given.get("title") or None,
            "authors": given.get("authors") or None, "year": given.get("year") or None,
            "doi": given.get("doi") or None, "version": given.get("version") or None,
            "source": "case"}
    inferred = False
    head = (text or "")[:6000]

    if not meta["doi"]:
        meta["doi"] = _extract_doi(head)
        inferred = inferred or bool(meta["doi"])
    m = ARXIV_RE.search(head)
    if m:
        if not meta["id"] or re.match(r"^(paper|doc|case)\d*$", str(meta["id"]), re.I):
            meta["id"] = "arXiv:%s" % m.group(1)
        if not meta["version"]:
            meta["version"] = (m.group(2) or "").lstrip("v") or None
        if not meta["year"]:
            # arXiv 行常带版本日期（... v2 [cs.CL] 24 May 2019）；优先用这个，
            # 否则才退回 arXiv ID 的 YY（1810 → 2018，可能与当前版本年份不同）。
            dm = ARXIV_DATE_RE.search(head[m.start():m.start() + 300])
            meta["year"] = dm.group(1) if dm else str(2000 + int(m.group(1)[:2]))
        inferred = True

    if not meta["year"]:
        ym = YEAR_RE.search(head) or ANY_YEAR.search(head)
        if ym:
            meta["year"] = ym.group(1)
            inferred = True
    if not meta["authors"]:
        by_head, partial_head = authors_from_head(text)
        # 标题的次行也可能长得像人名（BERT: "Language Understanding"），从作者里剔除
        title_l = (meta.get("title") or "").lower()
        if title_l and by_head:
            by_head = [a for a in by_head if a.lower() not in title_l]
        if by_head:
            meta["authors"] = by_head
            meta["authors_partial"] = partial_head
            inferred = True
    if not meta["authors"]:
        head_lines = [re.sub(r"\s+", " ", l).strip() for l in re.split(r"\n", (text or "")[:6000])]
        multi = _authors_multi([l for l in head_lines if l and len(l) < 200])
        if len(multi) >= 2:                      # 一行多作者的版式（ICLR/Google）
            meta["authors"] = multi
            meta["authors_partial"] = False
            inferred = True
        else:
            got, partial = _authors_by_email([l for l in head_lines if l and len(l) < 200])
            meta["authors"] = _extract_authors(text) or got
            if got:
                meta["authors_partial"] = partial
            if got:
                inferred = True
        inferred = inferred or bool(meta["authors"])
    if inferred and meta["source"] == "case":
        meta["source"] = "case+text"
    meta["missing"] = [k for k in ("authors", "year", "doi", "version") if not meta.get(k)]
    return meta


# 全大写标题、字间丢空格的标题，在 PDF 字体层里很常见；直接用会把 "QLORA:EfficientFinetuningof"
# 这种串进 provenance，看起来就像来源元数据是坏的。
SMALL_WORDS = {"a", "an", "the", "of", "for", "and", "or", "in", "on", "to", "with", "from",
               "by", "at", "as", "via", "is", "are", "be", "not", "into", "over", "under"}
KEEP_CAPS = {"viT", "ViT", "GPT", "LLM", "LLMs", "CNN", "CNNs", "GPU", "GPUs", "TPU", "TPUs",
             "BERT", "CLIP", "ReAct", "LoRA", "QLoRA", "SOTA", "API", "APIs", "AI", "ML", "NLP",
             "RL", "RLHF", "PPO", "SFT", "RAG", "MCP", "ARM", "DSH", "OCR", "PDF", "JSON", "YAML"}


def fix_spacing(text):
    """把字体层丢掉的空格补回来：小写接大写、字母接数字、冒号后接字母。

    "16x16" 里的 x 是乘号，不是词边界，不能被拆成 "16 X 16"。
    """
    s = str(text or "")
    # 字母级字距（"R E A C T"）：先把连续的单个大写字母粘回去，否则标题会是 "R E A C T"
    s = re.sub(r"\b[A-Z](?:\s+[A-Z]){1,}\b",
               lambda m: re.sub(r"\s+", "", m.group(0)), s)
    s = re.sub(r"(?<=\d)[xX\u00d7](?=\d)", "@X@", s)      # 先保护 16x16
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Za-z])(\d)", r"\1 \2", s)
    s = re.sub(r"(\d)([A-Za-z])", r"\1 \2", s)
    s = re.sub(r"([:;,.!?])([A-Za-z])", r"\1 \2", s)
    s = s.replace("@X@", "x")
    # 粘连的长单词：在常见虚词前补空格（"FinetuningofQuantized" -> "Finetuning of Quantized"）
    s = re.sub(r"([a-z]{4,})(of|in|on|for|and|with|to|the|from|by)(?=[A-Z])",
               lambda m: m.group(1) + " " + m.group(2), s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


TITLE_BOILER = re.compile(r"(?i)published as|preprint|under review|arxiv:|conference on|proceedings|"
                          r"iclr|neurips|icml|aaai|acl 20|copyright|all rights reserved|"
                          r"correspondence|equal contribution|open ai|\[cs\.|doi:|https?://")


def dehyphenate(text):
    """把断行连字符拼回去：'Lan-\nGuage' -> 'Language'。

    只处理两种明确情形：小写-换行-小写；小写-空格-大写（PDF 把词拆到两行且第二行首字母
    被大写化）。'state-of-the-art' 这种词内连字符不受影响。
    """
    s = str(text or "")
    def _join(m):
        a, b, c = m.group(1), m.group(2), m.group(3)
        if a[-1].islower() and b.isupper():      # "Lan- Guage" -> Language；"LAN- GUAGE" 保持大写
            b = b.lower()
        return a + b + c

    s = re.sub(r"([A-Za-z]{2,})[-\u2010]\s*\n\s*([A-Za-z])([A-Za-z]{2,})", _join, s)
    s = re.sub(r"([A-Za-z]{2,})[-\u2010][ \t]+([A-Za-z])([A-Za-z]{2,})", _join, s)
    return s


def title_quality(t):
    """标题候选打分：0 表示不能用。"""
    t = (t or "").strip()
    if not (15 <= len(t) <= 220):
        return 0
    if TITLE_BOILER.search(t):
        return 0
    words = t.split()
    if len(words) < 3:
        return 0
    letters = sum(1 for c in t if c.isalpha())
    if letters < 12 or letters / float(len(t)) < 0.55:
        return 0
    if sum(1 for w in words if len(w) == 1) >= 3:
        return 0
    score = min(len(words), 14)
    if t.endswith("."):
        score -= 4
    if t[:1].isupper():
        score += 2
    return score


def _ls_collapse(line):
    """行内字距：'R E A C T' -> 'REACT'，'L ANGUAGE' -> 'LANGUAGE'（字距风格行才做）。"""
    s = re.sub(r"\s+", " ", str(line or "")).strip()
    singles = re.findall(r"(?<![A-Za-z])[A-Z](?![A-Za-z])", s)
    if len(singles) < 2:
        return s
    s = re.sub(r"\b(?:[A-Z](?: [A-Z])*)\b", lambda m: m.group(0).replace(" ", ""), s)
    s = re.sub(r"\b([A-Z]) ([A-Z]{2,})\b", r"\1\2", s)
    return re.sub(r"\s+([,;:.!?])", r"\1", s)


def _title_tokens(t):
    return {w.lower().strip(":,.;()") for w in re.findall(r"[A-Za-z][A-Za-z-]*", str(t or ""))
            if len(w) > 1}


def _text_title_for(font, text):
    """字体层标题受损时，用正文行候选按与字体层标题的 token 重合度挑选。"""
    ft = _title_tokens(font)
    if not ft:
        return ""
    lines = [re.sub(r"\s+", " ", dehyphenate(l)).strip() for l in (text or "").splitlines()[:40]]
    cands = []
    for i in range(len(lines)):
        for span in (2, 1):
            if span == 2:
                if i + 1 >= len(lines):
                    continue
                cand = fix_spacing((_ls_collapse(lines[i]) + " " + _ls_collapse(lines[i + 1])).strip())
            else:
                cand = fix_spacing(_ls_collapse(lines[i]))
            cand = re.sub(r"\s+([,;:.!?])", r"\1", cand)
            if title_quality(cand):
                cands.append(cand)
    best, best_key = "", (0.0, 0)
    for c in cands:
        overlap = len(ft & _title_tokens(c)) / float(len(ft))
        key = (overlap, title_quality(c))
        if overlap >= 0.6 and key > best_key:
            best, best_key = c, key
    return best


DANGLING_END = {"of", "for", "with", "in", "on", "by", "to", "and", "or", "from",
                "the", "a", "an", "into", "under", "over", "between", "via", "using", "towards"}


def _join_title_continuation(title, text, allow_upper=False):
    """标题跨行：下一行小写开头直接拼；allow_upper 时，首行以悬空介词/连词结尾也允许拼大写续行。"""
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    if not t:
        return t
    lines = [re.sub(r"\s+", " ", l).strip() for l in (text or "").splitlines()[:60]]
    for i, line in enumerate(lines):
        if line.lower() == t.lower() or line.lower().startswith(t.lower()[:24]):
            nxt = next((x for x in lines[i + 1:] if x), "")
            if nxt and len(t) + 1 + len(nxt) <= 220:
                lower = bool(re.match(r"^[a-z]", nxt))
                upper = allow_upper and bool(re.match(r"^[A-Z]", nxt)) and \
                    t.split()[-1].lower().strip(":,") in DANGLING_END and len(nxt.split()) >= 2
                if lower or upper:
                    joined = t + " " + nxt
                    if title_quality(joined) >= title_quality(t):
                        return joined
            return t
    return t


def pick_title(font_title, text):
    """字体层标题优先；不合格再按正文行序取第一个合格的；受损时按重合度挑正文候选。"""
    for cand in [fix_spacing(dehyphenate(font_title))]:
        if title_quality(cand):
            cand = _join_title_continuation(cand, text)
            if re.search(r"\s:", cand):
                alt = _text_title_for(cand, text)
                if alt:
                    return alt
            return cand
    for line in (text or "").splitlines()[:40]:
        cand = re.sub(r"\s+", " ", dehyphenate(line)).strip()
        if title_quality(cand):
            return _join_title_continuation(cand, text, allow_upper=True)
    return fix_spacing(font_title or "")


def normalize_title(title, text=""):
    """标题规整：全大写转 Title Case、补空格；坏到读不通就用正文首行兜底。"""
    t = fix_spacing(title or "").strip()
    if not t:
        return t
    letters = [c for c in t if c.isalpha()]
    upper_ratio = (sum(1 for c in letters if c.isupper()) / float(len(letters))) if letters else 0.0
    if upper_ratio > 0.75 and len(letters) > 12:
        words = []
        for i, w in enumerate(t.split()):
            bare = re.sub(r"[^A-Za-z]", "", w)
            if bare and bare.upper() in {k.upper() for k in KEEP_CAPS}:
                words.append(w)
                continue
            low = w.lower()
            if i > 0 and low.strip(":;,") in SMALL_WORDS:
                words.append(low)
            else:
                words.append(low[:1].upper() + low[1:] if low else low)
        t = " ".join(words)
    # 常见缩写的大小写（PDF 常给 LORA / QLORA / VIT）
    ACR = {"lora": "LoRA", "qlora": "QLoRA", "vit": "ViT", "gpt": "GPT", "clip": "CLIP",
           "bert": "BERT", "react": "ReAct", "dpo": "DPO", "rlhf": "RLHF"}
    fixed = []
    for w in t.split():
        m = re.match(r"^(\W*)([A-Za-z]+)(\W*)$", w)
        if m and m.group(2).lower() in ACR:
            fixed.append(m.group(1) + ACR[m.group(2).lower()] + m.group(3))
        else:
            fixed.append(w)
    t = " ".join(fixed)

    # 内置解析器把相邻流重叠拼进同一个词："Supervisionvision"、"feedbackfeedback"、"LLMsLLMs"
    def _dedupe_tail(w):
        if len(w) <= 8:
            return w
        for n in range(len(w) // 2, 3, -1):
            x = w[-n:]
            if w[:-n].endswith(x):
                return w[:-n]
        return w
    t = " ".join(_dedupe_tail(w) for w in t.split())
    # 标题末尾孤立单字母且与前词尾字母相同："…Training by y" -> "…Training by"
    wt0 = t.split()
    if len(wt0) >= 2 and len(re.sub(r"[^A-Za-z]", "", wt0[-1])) == 1 and \
            wt0[-2].lower().endswith(wt0[-1].lower()):
        t = " ".join(wt0[:-1])

    # 去掉尾部重复（内置解析器会把页眉重复拼进标题："GPT-4 Technical Report Report"）
    wt = t.split()
    while len(wt) >= 2 and wt[-1].lower() == wt[-2].lower():
        wt.pop()
    if len(wt) >= 4 and [w.lower() for w in wt[-2:]] == [w.lower() for w in wt[-4:-2]]:
        wt = wt[:-2]
    t = " ".join(wt)

    # 粘连词修补：字体层常把词间空格吞掉（"Finetuningof"）。只在标题里做，
    # 且只认较长的停用词后缀，避免 Vision -> Visi on 这类误切。
    split2 = []
    for w in t.split():
        m = re.match(r"^([A-Za-z]{4,}?)(of|the|and|for|from|with|by)$", w, re.I)
        if m:
            split2.extend([m.group(1), m.group(2)])
        else:
            split2.append(w)
    t = " ".join(split2)

    # 标题以悬空虚词结尾（如 "... Training by"）时，把正文里的续行接上；
    # 内置解析器会把 "b"/"y" 这类字距碎片单独成行，跳过它们。
    wt1 = t.split()
    DANGLING = {"of", "for", "with", "in", "on", "by", "to", "and", "or", "from", "the", "a", "an",
                "into", "under", "over", "between", "via", "using", "towards"}
    if wt1 and wt1[-1].lower().strip(":;,") in DANGLING and text:
        def _norm_line(z):
            return re.sub(r"[^a-z0-9]+", "", z.lower())
        key = _norm_line(" ".join(wt1[:2]))[:24]
        lines_t = [re.sub(r"\s+", " ", l).strip() for l in (text or "").splitlines()[:120]]
        for li, line_t in enumerate(lines_t):
            if key and _norm_line(line_t).startswith(key):
                for nxt in lines_t[li + 1: li + 6]:
                    if not nxt or len(nxt) <= 2 or len(nxt) > 180:
                        continue
                    if re.search(r"(?i)\b(abstract|university|department|google|microsoft|@|arxiv|doi)\b", nxt):
                        break
                    t = t + " " + nxt
                    break
                break

    # 兜底：标题里单词平均长度过短（字体层丢了大量字符）时，用正文首个成句的短行
    words = t.split()
    isolated = sum(1 for w in words if len(re.sub(r"[^A-Za-z]", "", w)) == 1)
    if words and (sum(len(w) for w in words) / float(len(words)) < 3.2 or isolated >= 2) and text:
        boiler = re.compile(r"(?i)published as|preprint|under review|arxiv:|conference on|proceedings|"
                            r"iclr|neurips|icml|aaai|acl 20|copyright|all rights reserved|"
                            r"correspondence|equal contribution")
        for line in (text or "").splitlines()[:60]:
            cand = re.sub(r"\s+", " ", line).strip()
            if not (15 <= len(cand) <= 200 and len(cand.split()) >= 3):
                continue
            if cand.endswith(".") or boiler.search(cand):
                continue
            if sum(1 for w in cand.split() if w[:1].isupper()) < 2:
                continue
            # 标题可能跨行（"Training language models to follow instructions" /
            # "with human feedback"）：下一行小写开头就拼上
            return _join_title_continuation(cand, text, allow_upper=True)
    return t


def _normalize_claims(raw):
    out = []
    for item in raw or []:
        if isinstance(item, str):
            t = item.strip()
        elif isinstance(item, dict):
            t = str(_first(item, ("text", "claim", "statement", "content", "question")) or "").strip()
        else:
            continue
        if t:
            out.append(t)
    return out


_QUESTION_START = re.compile(
    r"^\s*(?:please\s+)?(?:what|which|how|when|where|who|why|whether|does|do|did|"
    r"is|are|was|were|can|could|should|will|would|has|have|had|"
    r"summari[sz]e|list|extract|identify|describe|explain|compare|translate|"
    r"verify|check|determine|report|give|provide|answer|write|find|state|"
    r"calculate|compute|discuss|critique|elaborate|respond|read\s+and)\b", re.I)


def _looks_like_question(text):
    t = str(text or "").strip()
    if not t:
        return False
    if t.endswith("?") or t.endswith("？"):
        return True
    if _QUESTION_START.match(t):
        return True
    return bool(re.match(r"^(?:请)?(?:什么|如何|怎么|是否|哪|谁|何时|为什么|"
                         r"总结|概括|列出|提取|识别|描述|解释|比较|翻译|核验|检查|"
                         r"判断|回答|写出|给出|说明|找出|计算|分析|评价|讨论)", t))


def _question_item(item, idx, prefix="q"):
    if isinstance(item, str):
        text = item.strip()
        return {"id": "%s%02d" % (prefix, idx), "question": text,
                "options": [], "kind": "question"} if text else None
    if not isinstance(item, dict):
        return None
    text = ""
    for k in QUESTION_TEXT_KEYS + TEXT_KEYS:
        v = item.get(k)
        if isinstance(v, str) and v.strip():
            text = v.strip()
            break
    if not text:
        return None
    qid = ""
    for k in QUESTION_ID_KEYS:
        v = item.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            qid = str(v).strip()
            break
    opts = item.get("options") or item.get("choices") or item.get("candidates") or []
    if isinstance(opts, dict):
        opts = list(opts.values())
    if not isinstance(opts, list):
        opts = []
    return {"id": qid or "%s%02d" % (prefix, idx), "question": text,
            "options": [str(x) for x in opts], "kind": "task"}


def _question_items(raw, prefix="q"):
    """把任意形状的问题/任务列表摊成 [{id, question, options, kind}]。"""
    out = []
    if raw is None:
        return out
    if isinstance(raw, str):
        it = _question_item(raw, 1, prefix)
        return [it] if it else []
    if isinstance(raw, dict):
        for k in ("questions", "items", "tasks", "queries"):
            if k in raw:
                sub = _question_items(raw[k], prefix)
                if sub:
                    return sub
        if any(k in raw for k in QUESTION_TEXT_KEYS + TEXT_KEYS):
            it = _question_item(raw, 1, prefix)
            return [it] if it else []
        # {"Q1": "…", "Q2": "…"} 这种 id→问题文本的映射
        mapped = []
        for k, v in raw.items():
            if isinstance(v, str) and v.strip():
                mapped.append({"id": str(k), "question": v.strip(),
                               "options": [], "kind": "question"})
            elif isinstance(v, dict):
                d = dict(v)
                d.setdefault("id", str(k))
                it = _question_item(d, len(mapped) + 1, prefix)
                if it:
                    mapped.append(it)
        if mapped:
            return mapped
        it = _question_item(raw, 1, prefix)
        return [it] if it else []
    if isinstance(raw, list):
        for i, item in enumerate(raw, 1):
            it = _question_item(item, i, prefix)
            if it:
                out.append(it)
    return out


def _unique_question_ids(items, prefix="q"):
    """给缺 id/重复 id 的问题补唯一编号；已有且唯一的 id 原样保留。"""
    seen = set()
    seq = 1
    for it in items:
        qid = str(it.get("id") or "").strip()
        if not qid or qid in seen:
            while ("%s%02d" % (prefix, seq)) in seen:
                seq += 1
            qid = "%s%02d" % (prefix, seq)
            it["id"] = qid
        seen.add(qid)
    return items


def _task_json_blocks(text):
    """从 task.md 的 fenced code 块里找可解析 JSON（接口示例/契约常放这里）。"""
    blocks = []
    for raw in re.findall(r"```(?:json|JSON)?\s*\n(.*?)```", str(text or ""), re.S):
        for cand in (raw.strip(), raw.strip().rstrip(";")):
            try:
                obj = json.loads(cand)
            except Exception:
                continue
            if isinstance(obj, (dict, list)):
                blocks.append(obj)
            break
    return blocks


def _task_questions(text):
    """只从 task.md 里显式的 Questions/Tasks/问题/任务 小节取问题，避免把题面里的
    修辞性问句全当成 case 的问题。"""
    out = []
    seen = set()

    def add(x, prefix="q"):
        for it in _question_items(x, prefix):
            key = re.sub(r"\s+", " ", it["question"]).strip().lower()
            if key and key not in seen:
                seen.add(key)
                out.append(it)

    for obj in _task_json_blocks(text):
        if isinstance(obj, dict):
            for k in ("questions", "tasks", "queries", "items"):
                if k in obj:
                    add(obj[k], "t")
    lines = str(text or "").splitlines()
    in_section = 0
    for line in lines:
        hm = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if hm:
            title = re.sub(r"[*_`]", "", hm.group(2)).strip().lower()
            if re.match(r"^(?:questions?|tasks?|问题|任务|问题清单)(?:\s*[（(:：].*)?$", title):
                in_section = len(hm.group(1))
            elif in_section and len(hm.group(1)) <= in_section:
                in_section = 0
            continue
        if not in_section:
            continue
        m = re.match(r"^\s*(?:\d+[.)、]|[-*+])\s+(.+)$", line)
        cand = m.group(1).strip() if m else ""
        if not cand and _looks_like_question(line.strip()):
            cand = line.strip()
        if not cand:
            continue
        cand = re.sub(r"^[\[(（]?\d+[\])）.\s、]+", "", cand).strip()
        if cand and (m or cand.endswith("?") or cand.endswith("？")):
            add(cand, "t")
    return _unique_question_ids(out, "t")


def _task_contract(text):
    """从 task.md 里找输出契约：优先 fenced JSON，其次明确的 must contain 句子。

    只认结构明确的东西；认不出返回 None。task.md 的具体说明仍会被记录，供执行
    Agent 阅读，不会被 silently 丢弃。
    """
    blocks = _task_json_blocks(text)
    for obj in blocks:
        if not isinstance(obj, dict):
            continue
        if "output_contract" in obj:
            return obj["output_contract"], "task.md/json/output_contract"
        if "properties" in obj and (obj.get("type") in (None, "object") or "required" in obj):
            return obj, "task.md/json/schema"
        if "fields" in obj and ("required" in obj or "output" in str(obj.get("title", "")).lower()):
            return obj, "task.md/json/schema"
        if "fields" in obj:
            return obj, "task.md/json/fields"
    for line in str(text or "").splitlines():
        if not re.search(r"(must contain|must include|required fields?|必须包含|必须包括|"
                         r"输出字段|字段包括|字段有)", line, re.I):
            continue
        names = re.findall(r"`([^`]{1,60})`", line)
        names += re.findall(r'"([A-Za-z_][A-Za-z0-9_\-]{1,40})"', line)
        clean = []
        for n in names:
            n = n.strip().strip(".,;:，。；：")
            if not n or len(n) > 40:
                continue
            if re.search(r"\.(json|md|py|txt|pdf|docx|pptx|xlsx)$", n, re.I):
                continue
            if n.lower() in ("result", "true", "false", "null", "must", "contain",
                             "include", "required", "fields", "the"):
                continue
            if n not in clean:
                clean.append(n)
        if len(clean) >= 2:
            return clean, "task.md/prose"
    return None, None


def _first_val(obj, keys, default=None):
    for k in keys:
        v = obj.get(k)
        if v is not None and v != "":
            return v
    return default


_CONTRACT_ALIASES = ("output_contract", "contract", "expected_outputs", "outputs_contract",
                     "expected_output", "result_contract", "output_schema",
                     "required_outputs", "contract_schema")


def _find_contract(obj, depth=0):
    """顶层找不到时，在 case 的嵌套对象里找 output_contract/contract。"""
    if depth > 4:
        return None
    if isinstance(obj, dict):
        for k in _CONTRACT_ALIASES:
            v = obj.get(k)
            if isinstance(v, (dict, list, str)) and v:
                return v
        for v in obj.values():
            got = _find_contract(v, depth + 1)
            if got is not None:
                return got
    elif isinstance(obj, list):
        for v in obj[:8]:
            got = _find_contract(v, depth + 1)
            if got is not None:
                return got
    return None


def _jobs_from(obj, base):
    """把任意形状的 case 结构摊平成任务列表。"""
    jobs, warnings = [], []
    if isinstance(obj, dict):
        for k in ("paper", "document", "source", "doc"):
            sub = obj.get(k)
            if isinstance(sub, dict) and (_first(sub, PATH_KEYS) or _first(sub, TEXT_KEYS)):
                merged = dict(sub)
                for kk, vv in obj.items():
                    merged.setdefault(kk, vv)
                obj = merged
                break
    items = None
    for k in LIST_KEYS:
        v = obj.get(k) if isinstance(obj, dict) else None
        if isinstance(v, list) and v:
            items = v
            break
        if isinstance(v, str) and v.strip() and k != "sources":
            items = [{"path": v.strip()}]
            break
        if isinstance(v, dict) and v and k != "sources":
            mapped = []
            for name, val in v.items():
                if isinstance(val, str) and val.strip():
                    mapped.append({"id": name, "path": val.strip()})
                elif isinstance(val, dict):
                    d = dict(val)
                    d.setdefault("id", name)
                    mapped.append(d)
            if mapped:
                items = mapped
                break
    if items is None and isinstance(obj, dict):
        items = [obj]
    for i, it in enumerate(items or []):
        if isinstance(it, str):
            it = {"path": it} if os.path.exists(os.path.join(base, it)) else {"text": it}
        if not isinstance(it, dict):
            continue
        path = _first(it, PATH_KEYS)
        if path and not os.path.isabs(path):
            cand = os.path.normpath(os.path.join(base, path))
            if os.path.exists(cand):
                path = cand
            elif os.path.exists(os.path.join(base, "input", path)):
                path = os.path.join(base, "input", path)
        text = _first(it, TEXT_KEYS)
        if isinstance(path, (list, tuple)):
            # 一个 material 条目给了多个文件时展开成多个任务
            for k, p in enumerate(path):
                sub = dict(it)
                sub["path"] = p
                sub["id"] = _first(it, ID_KEYS) or "paper%02d_%d" % (i + 1, k + 1)
                sub["text"] = None
                jobs2, w2 = _jobs_from(sub, base)
                jobs += jobs2
                warnings += w2
            continue
        if path and os.path.isdir(str(path)):
            for k, fn in enumerate(sorted(os.listdir(path))):
                cand = os.path.join(path, fn)
                if os.path.isfile(cand) and os.path.splitext(fn)[1].lower() in READABLE_EXTS:
                    sub = dict(it)
                    sub["path"] = cand
                    sub["text"] = None
                    sub["id"] = (_first(it, ID_KEYS) or "paper%02d" % (i + 1)) + \
                                 ("-%d" % (k + 1) if len(os.listdir(path)) > 1 else "")
                    jobs2, w2 = _jobs_from(sub, base)
                    jobs += jobs2
                    warnings += w2
            continue
        if path and os.path.basename(str(path)).lower() in ("case.json", "task.md"):
            warnings.append("ignored metadata file used as material: %s" % path)
            continue
        if not path and not text:
            warnings.append("item %d has neither path nor text" % i)
            continue
        own = None
        # 每篇论文自己的待核验断言；问题/任务由顶层 questions 统一处理，
        # 不在这里当成"论文断言"，否则同一问题会进两次流水线。
        for k in CLAIM_LIST_KEYS:
            if isinstance(it.get(k), list):
                own = _normalize_claims(it.get(k))
                break
        jobs.append({"id": str(_first(it, ID_KEYS) or "paper%02d" % (i + 1)),
                     "title": str(_first(it, TITLE_KEYS) or ""),
                     "authors": it.get("authors"), "year": it.get("year"),
                     "doi": it.get("doi") or it.get("DOI"),
                     "version": it.get("version"),
                     "path": path, "text": text, "claims": own})
    return jobs, warnings


def load_case(path_or_dir):
    """接受 case.json 路径或输入目录；返回统一后的案例信息。

    除了旧字段 {case_id, jobs, external, warnings, output_contract}，还返回：
    claims / questions / task / constraints / scope / glossary / language。
    这些信息只影响契约填充和问题式输入；找不到就保持空，不抛异常。
    """
    warnings = []
    path = path_or_dir
    task_text = ""
    if os.path.isdir(path_or_dir):
        cand = os.path.join(path_or_dir, "case.json")
        if not os.path.exists(cand):
            cands = [f for f in os.listdir(path_or_dir) if f.lower().endswith(".json")]
            cand = os.path.join(path_or_dir, cands[0]) if cands else None
        if cand is None:
            raise RuntimeError("no json found under %s" % path_or_dir)
        path = cand
    base = os.path.dirname(os.path.abspath(path))
    for tp in (os.path.join(base, "task.md"), os.path.join(base, "task.txt")):
        if os.path.isfile(tp):
            try:
                task_text = read_text_any(tp)
            except Exception as e:
                warnings.append("cannot read %s: %s" % (os.path.basename(tp), e))
            break
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        try:
            obj = json.load(fh)
        except json.JSONDecodeError as e:
            fh.seek(0)
            raw = fh.read()
            obj = {}
            warnings.append("case file is not valid JSON (%s); treated as plain text" % e)
            # 坏 JSON 时优先使用同目录里的真实材料；没有材料才把原始内容当文本。
            jobs0 = find_papers(base)
            if not jobs0:
                jobs0 = [{"id": "case", "title": "", "authors": None, "year": None,
                          "doi": None, "version": None, "path": None, "text": raw,
                          "claims": None}]
            jobs = jobs0
            case_id = os.path.basename(base) or "case"
            task_qs = _task_questions(task_text) if task_text else []
            contract, contract_src = _task_contract(task_text) if task_text else (None, None)
            if contract:
                warnings.append("output_contract read from task.md")
            return {"case_id": case_id, "jobs": jobs,
                    "external": [q["question"] for q in task_qs],
                    "warnings": warnings, "output_contract": contract,
                    "claims": [], "questions": task_qs,
                    "task": {"path": os.path.join(base, "task.md") if task_text else None,
                             "text": task_text, "bytes": len(task_text),
                             "questions": task_qs, "contract_source": contract_src},
                    "constraints": [], "scope": [], "glossary": None,
                    "language": {}, "case_id_raw": case_id, "instructions": []}

    if not isinstance(obj, dict):
        obj = {"papers": obj}
    case_id_raw = obj.get("case_id") or obj.get("id") or os.path.basename(base)
    case_id = str(case_id_raw)
    jobs, w = _jobs_from(obj, base)
    warnings += w

    claims = []
    for k in CLAIM_LIST_KEYS:
        if obj.get(k):
            claims += _normalize_claims(obj.get(k))
            break
    questions = []
    seen_q = set()

    def add_q(items):
        for it in items:
            key = re.sub(r"\s+", " ", it["question"]).strip().lower()
            if key and key not in seen_q:
                seen_q.add(key)
                questions.append(it)

    if obj.get("question"):
        add_q(_question_items(obj.get("question"), "q"))
    for k in ("questions", "queries", "task_questions", "question_list", "question_set"):
        if obj.get(k):
            add_q(_question_items(obj.get(k), "q"))
    if obj.get("tasks"):
        add_q(_question_items(obj.get("tasks"), "t"))
    # `items` 有时是待核验断言、有时是问题；按内容分流，避免把问题当断言判。
    items = obj.get("items")
    if isinstance(items, list):
        for it in items:
            one = _question_item(it, len(questions) + 1, "q")
            if one and _looks_like_question(one["question"]):
                add_q([one])
            else:
                claims += _normalize_claims([it])
    # JSON 里给出的 instruction/question 也可能是问题清单；只取明确的问句行。
    for k in ("instruction", "instructions", "task_instruction", "prompt", "brief", "task"):
        v = obj.get(k)
        if isinstance(v, str) and ("?" in v or "？" in v):
            for line in v.splitlines():
                cand = re.sub(r"^\s*(?:\d+[.)、]|[-*+])\s*", "", line).strip()
                if cand and _looks_like_question(cand):
                    add_q(_question_items([cand], "q"))
        elif isinstance(v, list):
            add_q(_question_items(v, "t"))
        elif isinstance(v, dict):
            for qk in ("questions", "tasks", "queries", "items"):
                if v.get(qk):
                    add_q(_question_items(v.get(qk), "t"))

    task_q = _task_questions(task_text) if task_text else []
    add_q(task_q)
    _unique_question_ids(questions, "q")
    # 同一个问题可能在 case.json 和 task.md 各写一遍；按文本去重。
    external = []
    for c in claims:
        if c not in external:
            external.append(c)
    for q in questions:
        if q["question"] not in external:
            external.append(q["question"])

    contract = None
    contract_src = None
    for key in _CONTRACT_ALIASES:
        if obj.get(key):
            contract = obj[key]
            contract_src = "case.json/" + key
            break
    if contract is None:
        contract = _find_contract(obj)
        if contract is not None:
            contract_src = "case.json/nested"
    task_contract, task_contract_src = \
        _task_contract(task_text) if task_text else (None, None)
    if contract is None and task_contract:
        contract, contract_src = task_contract, task_contract_src
        warnings.append("output_contract read from task.md (%s)" % (task_contract_src or "task.md"))

    constraints = []
    for k in CONSTRAINT_KEYS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            constraints.append(v.strip())
        elif isinstance(v, list):
            constraints += [str(x) for x in v if str(x).strip()]
    scope = []
    for k in SCOPE_KEYS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            scope.append(v.strip())
        elif isinstance(v, list):
            scope += [str(x) for x in v if str(x).strip()]
    instructions = []
    for k in ("instruction", "instructions", "task_instruction", "prompt", "brief",
              "task_description", "task"):
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            instructions.append(v.strip())
        elif isinstance(v, list):
            instructions += [str(x).strip() for x in v if str(x).strip()]
        elif isinstance(v, dict):
            for ik in ("instruction", "instructions", "prompt", "brief", "text"):
                if isinstance(v.get(ik), str) and v.get(ik).strip():
                    instructions.append(v.get(ik).strip())
    lang = {}
    for k in ("language", "lang", "source_language", "source_lang",
              "target_language", "target_lang", "locale"):
        if isinstance(obj.get(k), str) and obj.get(k).strip():
            lang[k] = obj.get(k).strip()
    glossary = obj.get("glossary") or obj.get("terms") or obj.get("term_map")
    if not jobs:
        # 平台案例可能只写 case.json，论文文件放在同目录或 /input；没有显式材料时扫描目录。
        declared = any(k in obj for k in LIST_KEYS) or \
                   any(k in obj for k in PATH_KEYS) or \
                   any(k in obj for k in TEXT_KEYS)
        if not declared:
            jobs = find_papers(base)
            if not jobs and os.path.isdir(os.path.join(base, "input")):
                jobs = find_papers(os.path.join(base, "input"))
            if jobs:
                warnings.append("case listed no material; scanned input directory")

    task = {"path": os.path.join(base, "task.md") if task_text else None,
            "text": task_text, "bytes": len(task_text),
            "questions": task_q, "contract_source": task_contract_src,
            "contract_hint": task_contract}
    return {"case_id": case_id, "case_id_raw": case_id_raw, "jobs": jobs,
            "external": external, "warnings": warnings,
            "output_contract": contract, "claims": claims, "questions": questions,
            "task": task, "constraints": constraints, "scope": scope,
            "glossary": glossary, "language": lang, "instructions": instructions}


def find_papers(root):
    """没有 case.json 时，扫目录里的文本/Office/PDF 材料，每个文件一个任务。"""
    jobs = []
    for name in sorted(os.listdir(root)):
        low = name.lower()
        if low == "task.md" or low.startswith("task"):   # 平台把题面放在 task.md，不能当论文
            continue
        p = os.path.join(root, name)
        if os.path.isfile(p) and os.path.splitext(low)[1] in READABLE_EXTS:
            jobs.append({"id": os.path.splitext(name)[0], "title": "", "authors": None,
                         "year": None, "doi": None, "version": None, "path": p, "text": None})
    return jobs
