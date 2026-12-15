"""先浏览、再量字号：用两段式确认标题行。

第一段只看纯文本，挑出"像标题"的行（短、无句末标点、全大写或带编号或命中章节词表）。
第二段只对出现候选的页跑 `pdftotext -bbox`，拿词高当中位数，跟同页正文的字号比：
比正文高 12% 以上才算标题，高 30% 以上算一级标题。候选没被确认就丢弃，不做猜测。

这样 bbox 只在少数页面解析，不必全文常驻；判据也从"看着像"变成"量出来的"。
"""
import os
import re
import statistics
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import caseio

HEAD_WORDS = ("abstract", "introduction", "related work", "background", "method", "methods",
              "approach", "experiment", "experiments", "evaluation", "results", "discussion",
              "conclusion", "conclusions", "references", "acknowledg", "appendix",
              "supplementary", "limitations", "future work")
NUMBERED = re.compile(r"^\s*(?:\d+(?:\.\d+)*|[IVX]+)\.?\s+\S")
SHORT_LINE = 70


def _looks_like_heading(line):
    s = line.strip()
    if not s or len(s) > SHORT_LINE:
        return False
    if s.endswith((".", ":", ",", ";")):
        return False
    low = s.lower().strip("0123456789. ")
    if any(low == w or low.startswith(w + " ") for w in HEAD_WORDS):
        return True
    if NUMBERED.match(s) and len(s.split()) <= 8:
        return True
    letters = [c for c in s if c.isalpha()]
    if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.8 and len(s.split()) <= 8:
        return True
    return False


def candidates(text):
    """按页切分纯文本，返回 [(page_no, line)]，page_no 从 1 开始。"""
    out = []
    for pno, page in enumerate(str(text).split("\f"), 1):
        for line in page.splitlines():
            if _looks_like_heading(line):
                out.append((pno, line.strip()))
    return out


def page_words(pdf, page_no):
    exe = caseio._find_poppler("pdftotext")
    if not exe:
        return []
    p = subprocess.run([exe, "-bbox", "-f", str(page_no), "-l", str(page_no), pdf, "-"],
                       capture_output=True)
    if p.returncode != 0:
        return []
    xml = p.stdout.decode("utf-8", "replace")
    words = []
    for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" '
                         r'yMax="([\d.]+)">([^<]*)</word>', xml):
        x0, y0, x1, y1, w = m.groups()
        words.append({"x": float(x0), "x1": float(x1), "y": float(y0),
                      "h": float(y1) - float(y0), "w": w})
    return words


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def body_size(words):
    if not words:
        return None
    heights = [round(w["h"], 1) for w in words if w["w"].strip()]
    if not heights:
        return None
    return statistics.median(heights)


def _line_gap(words, y):
    ys = sorted({round(w["y"], 1) for w in words})
    prev = [v for v in ys if v < y - 1]
    if not prev:
        return None
    return y - prev[-1]


def _median_gap(words):
    ys = sorted({round(w["y"], 1) for w in words})
    gaps = [ys[i] - ys[i - 1] for i in range(1, len(ys)) if ys[i] - ys[i - 1] > 1]
    return statistics.median(gaps) if gaps else None


def _drop_noise(cands):
    """去掉两类噪声：每页重复的页眉页脚、以及数字/单位为主的图内刻度标签。"""
    norm = [(p, l, _norm(l)) for p, l in cands]
    pages = {}
    for p, _l, k in norm:
        pages.setdefault(k, set()).add(p)
    out = []
    for p, l, k in norm:
        if len(pages[k]) >= 3:                       # 页眉页脚
            continue
        toks = l.split()
        if toks and sum(1 for t in toks if any(ch.isdigit() for ch in t)) / len(toks) > 0.3:
            continue                                  # 坐标轴刻度
        out.append((p, l))
    return out


def confirm(pdf, text, lo=1.12, hi=1.30, gap_ratio=1.8):
    """返回 [{'page','line','ratio','level'}]，只保留被字号确认过的候选。"""
    cands = _drop_noise(candidates(text))
    by_page = {}
    for pno, line in cands:
        by_page.setdefault(pno, []).append(line)
    found = []
    for pno, lines in by_page.items():
        words = page_words(pdf, pno)
        base = body_size(words)
        if not base:
            continue
        joined = _norm(" ".join(w["w"] for w in words))
        for line in lines:
            key = _norm(line)
            if len(key) < 4 or key not in joined:
                continue
            # 取该行文字在页面上的词序列，找最窄的连续窗口匹配
            target = key
            best, cur, start = None, "", 0
            for i, w in enumerate(words):
                cur += _norm(w["w"])
                while len(cur) > len(target) and start <= i:
                    cur = cur[len(_norm(words[start]["w"])):]
                    start += 1
                if cur == target:
                    best = words[start:i + 1]
                    break
            if not best:
                continue
            h = statistics.median(ww["h"] for ww in best)
            ratio = round(h / base, 2)
            # 行前空白：标题上方的间距明显大于正文行距；图内标签间距很小，靠这条剔除
            y = statistics.median(ww["y"] for ww in best)
            g = _line_gap(words, y)
            mg = _median_gap(words)
            gr = round(g / mg, 2) if (g and mg) else 0.0
            # 有两种排版：标题字号明显更大（ratio≥1.12），或同号但加粗、靠行前空白区分（gap≥1.9）。
            # 后者在 ICLR 模板里是常态，字号差只有 1.08。
            if (ratio >= lo and gr >= 1.4) or (gr >= 1.9 and ratio >= 1.03):
                found.append({"page": pno, "line": line, "ratio": ratio, "gap_ratio": gr,
                              "y": round(y, 1), "level": 1 if ratio >= hi else 2})
    seen, out = set(), []
    for f in found:
        if not plausible_outline(f["line"]):        # 图轴标签、公式标号不是章节
            continue
        k = (f["page"], _norm(f["line"]))
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


def _text_title(text, key, n_lines=1):
    """在纯文本里找与 bbox 拼接串匹配的行（保留原文空格），找不到返回 None。"""
    if not text:
        return None
    lines = [l.strip() for l in str(text).replace("\r", "").split("\n")[:60] if l.strip()]
    norm = [re.sub(r"[^a-z0-9]", "", l.lower()) for l in lines]
    head = re.sub(r"[^a-z0-9]", "", key.lower())[:18]
    for i, n in enumerate(norm):
        if not n or not head or not n.startswith(head):
            continue
        out = lines[i]
        # 标题常分两行：拼接后续行直到覆盖 bbox 拼串
        j = i + 1
        while len(out) < 60 and (j - i) < 3:      # 标题短于 60 字符且未满三行时，尝试续行
            if j >= len(lines) or out.rstrip().endswith((".", ":")):
                break
            nxt = lines[j]
            lower_tail = nxt[:1].islower() and len(nxt.split()) <= 3   # "communications"
            if not (nxt[:1].isupper() or nxt[:1].isdigit() or lower_tail):
                break
            if nxt.count(",") >= 2 or "@" in nxt or len(nxt.split()) > 20:   # 作者行/邮箱行
                break
            out += " " + nxt
            j += 1
        return re.sub(r"\s+", " ", out).strip()
    return None


NOISE_HEAD = re.compile(r"[\[\]{}%/=*†‡]|^\W*$")

# 首页字号最大的行不一定是标题：arXiv 的投递戳（`[cs.CL]`、`20 Oct 2023`）、
# 期刊页眉/接受状态行都常常比标题还大或同号。这些行按"版式垃圾"剔除。
TITLE_BOILER = re.compile(
    r"^\[?[a-z]{2,6}\.[A-Z]{2,4}\]?$"                      # arXiv 分类戳：[cs.CL] / [stat.ML]
    r"|^(?:arXiv:\S*(?:\s+\S+)*|\d{1,2}\s+\w{3}\s+\d{4})$"  # 投递戳与纯日期行
    r"|^(?:preprint|under review|accepted|published|received|revised|"
    r"proceedings|conference on|workshop on|volume|vol\.)\b",
    re.I)


def title_noise(line_text):
    """标题候选里的版式垃圾：分类戳、日期、状态行、只有括号符号的行。"""
    t = str(line_text or "").strip()
    if not t or TITLE_BOILER.match(t):
        return True
    if t.startswith("[") and t.endswith("]"):
        return True
    return not any(c.isalpha() for c in t)


def plausible_outline(line):
    """outline 里也会混进图轴标签（`MAE F [eV/A]`）、公式标号。带括号/斜杠/符号的直接剔除。"""
    t = str(line or "").strip()
    if len(t) < 3 or len(t) > 70:
        return False
    if NOISE_HEAD.search(t):
        return False
    words = t.split()
    if len(words) > 8:
        return False
    letters = sum(1 for c in t if c.isalpha())
    return letters / max(1, len(t)) >= 0.6


def page1_title(pdf, page=1, max_words=40, text=None):
    """首页字号最大的那几行多半是标题；标题常分两行，取相邻两行合并。"""
    words = page_words(pdf, page)
    if not words:
        return None
    # 同一行的小型大写字母常有 1–3pt 的基线抖动，先按 3pt 聚类
    rows = {}
    for w in sorted(words, key=lambda z: z["y"]):
        key = None
        for k in rows:
            if abs(k - w["y"]) <= 3:
                key = k
                break
        rows.setdefault(key if key is not None else w["y"], []).append(w)
    scored = []
    for y, ws in rows.items():
        ws = sorted(ws, key=lambda z: z["x"])
        h0 = statistics.median(z["h"] for z in ws)
        # 同一行内相邻碎片（间距小于 0.3 倍字高）直接拼接，避免 "A N I MAGE" 这种断词
        parts, prev_end = [], None
        for z in ws:
            gap = (z["x"] - prev_end) if prev_end is not None else 0
            parts.append(("" if prev_end is not None and gap <= 0.3 * h0 else " ") + z["w"])
            prev_end = z["x1"]
        line_text = "".join(parts).strip()          # 注意：不能覆盖参数 text（整篇正文）
        if len(line_text) < 6 or len(line_text.split()) > max_words:
            continue
        if re.search(r"arxiv|doi|http|@|\u00a9", line_text, re.I):
            continue
        if title_noise(line_text):                  # 分类戳/日期/状态行，不是标题
            continue
        scored.append((statistics.median(z["h"] for z in ws), y, line_text))
    if not scored:
        return None
    scored.sort(key=lambda t: (-t[0], t[1]))      # 字号优先，同号取更靠上的行
    rows_big = [t for t in scored if t[0] >= scored[0][0] * 0.85
                and 0 <= t[1] - scored[0][1] <= 80]
    best_h, best_y, best = scored[0]
    # 若下一行字号接近（≥85%），视为标题第二行
    for h, y, line_text in scored[1:]:
        upper = sum(1 for c in line_text if c.isupper()) / max(1, sum(1 for c in line_text if c.isalpha()))
        cont = upper > 0.6 or line_text[:1].islower()  # 大写续行，或小写续行（"communications"）
        if abs(y - best_y) < 40 and h >= best_h * 0.75 and cont and not best.rstrip().endswith("."):
            best = best + " " + line_text
            break
    if text:
        better = _text_title(text, re.sub(r"[^a-z0-9]", "", best.lower()),
                             n_lines=len(rows_big) or 1)
        # 纯文本里小型大写字母常被拆成 "A N I MAGE W ORTH"，出现大量单词单字母时不可用
        def weird(t):
            return sum(1 for w in t.split() if len(w) == 1 and w.isalpha())
        if better and weird(better) <= weird(best):
            return better
    return best


def _flat(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _block_y(words, text):
    """块的首行 y 坐标：取前 4 个词去页内词表里找，找不到就返回 None。"""
    toks = [w for w in re.findall(r"[A-Za-z0-9\u00c0-\u024f]{2,}", str(text or ""))][:4]
    if not toks or not words:
        return None
    flat_map, order = {}, []
    for w in words:
        k = _flat(w["w"])
        if not k:
            continue
        flat_map.setdefault(k, w["y"])
        order.append(k)
    joined = "".join(order)
    target = "".join(_flat(t) for t in toks[:2])
    for k in flat_map:
        if target and target in "".join(order):
            break
    else:
        return None
    pos = joined.find(target)
    seen, acc = 0, ""
    for k in order:
        acc += k
        if len(acc) >= pos + 1:
            return flat_map.get(k)
    return None


def _fix_multi_heading_pages(blocks, heads, cache):
    """一页出现多个标题时，用 y 坐标把这一页的块切开，而不是靠块序猜。"""
    by_page = {}
    for h in heads:
        if h.get("page") and h.get("y") is not None:
            by_page.setdefault(h["page"], []).append(h)
    fixed = 0
    for page, hs in by_page.items():
        if len(hs) < 2:
            continue
        hs.sort(key=lambda z: z["y"])
        words = cache(page)
        if not words:
            continue
        for b in blocks:
            if b.get("page") != page:
                continue
            y = _block_y(words, b.get("text"))
            if y is None:
                continue
            pick = None
            for h in hs:
                if h["y"] <= y + 2:
                    pick = h
            if pick:
                b["section"] = clean_heading(pick["line"])[:60]
                fixed += 1
    return fixed


def assign_sections(blocks, outline, pdf=None):
    """用已确认的标题给块标章节。

    标题有两种下场：被分块器当标题吃掉（正文里再也找不到），或以短块的形式被并进上一段
    （于是它只出现在块的中部）。所以匹配不能只看块首，也不能用"全文第一次出现"——
    后者会把附录里的 "Introduction to ..." 当成第一章。做法是按顺序推进游标：
    每个标题只从上一个标题之后开始找，且在块内任意位置匹配。
    """
    if not blocks or not outline:
        return 0
    marks = []
    for i, b in enumerate(blocks):
        sec = (b.get("section") or "").strip()
        if sec and sec.lower() != "front":
            marks.append((i, clean_heading(sec)))
    marks.sort()

    cursor = 0
    for h in outline:
        key = _flat(h.get("line") or "")
        if len(key) < 3:
            continue
        start, found = cursor, None
        hp = h.get("page")
        same_page = [i for i in range(cursor, len(blocks)) if blocks[i].get("page") == hp]
        for i in same_page + list(range(cursor, len(blocks))):
            if i < cursor:
                continue
            if key[:12] in _flat(blocks[i]["text"]):
                found = i
                break
        if found is None:
            continue
        marks.append((found, clean_heading(h["line"])))
        cursor = found + 1

    if not marks:
        return 0
    marks.sort()
    dedup, seen = [], set()
    for i, name in marks:
        if i in seen:
            continue
        seen.add(i)
        dedup.append((i, name))
    cur, j = "front", 0
    for i, b in enumerate(blocks):
        while j < len(dedup) and dedup[j][0] <= i:
            cur = dedup[j][1][:60]
            j += 1
        b["section"] = cur
    if pdf:
        try:
            memo = {}

            def cache(n):
                if n not in memo:
                    memo[n] = page_words(pdf, n)
                return memo[n]

            _fix_multi_heading_pages(blocks, outline, cache)
        except Exception:
            pass
    return len(dedup)


def cut_references(text, headings):
    """按确认过的 REFERENCES 标题截掉文献区；若后面还有 APPENDIX，保留附录。"""
    if not headings:
        return text, None
    pages = str(text).split("\f")
    start = end = None
    start_idx = end_line = None
    for idx, h in enumerate(headings):
        k = _norm(h["line"])
        if k.startswith("references") and start is None:
            start = h["page"]
            start_idx = idx
    if start is None:
        return text, None
    # 文献区结束 = 参考文献标题之后的下一个被确认标题（不要求一定叫 Appendix：
    # ICLR 论文的附录常写成 "A DDITIONAL R ESULTS"）。找不到就认为文献区一直到文末。
    if start_idx is not None:
        for h2 in headings[start_idx + 1:]:
            if h2["page"] >= start:
                end = h2["page"]
                end_line = h2["line"]
                break
    lines = []
    for pno, page in enumerate(pages, 1):
        if pno == start:
            keep = []
            hit = False
            for line in page.splitlines():
                if not hit and _norm(line).startswith("references"):
                    hit = True
                if not hit:
                    keep.append(line)
            lines.append("\n".join(keep))
        elif start < pno and (end is None or pno < end):
            continue
        else:
            lines.append(page)
    return "\f".join(lines), {"start_page": start, "kept_appendix": bool(end),
                               "appendix_page": end, "appendix_line": end_line}


def main():
    import json
    path = sys.argv[1]
    text = caseio.read_text_any(path)
    res = confirm(path, text)
    print(json.dumps({"pdf": os.path.basename(path), "candidates": len(candidates(text)),
                      "confirmed": len(res), "headings": res[:40]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()


def clean_heading(text):
    """小节标题规整：合并字母级字距，全大写转 Title Case。"""
    s = re.sub(r"\b([A-Z])\s+([A-Z]{2,})\b", r"\1\2", str(text or ""))
    s = re.sub(r"\s{2,}", " ", s).strip()
    if s and s.isupper():
        s = s.title()
    return s
