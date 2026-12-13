"""把论文文本切成块（block），再把块切成句组（span）作为检索与引证单元。

两级结构的原因：块保留章节与段落语境；span 提供"最小证据片段"，
避免把整段 600 字当作一条断言的支持证据。

锚点纪律：输入带分页符（\\f）才记录 page；否则 page 为 null，anchor_kind="block"，
绝不按块序号推算页码。
"""
import json
import re

HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\s+([A-Z][^\n]{2,60})$")
SKIP_HEADS = ("references", "appendix", "acknowledg", "provided proper attribution")
SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(“\"])|(?<=[。！？；])")


def load_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _clean(line):
    return re.sub(r"\s+", " ", line).strip()


LIGATURES = {"\ufb01": "fi", "\ufb02": "fl", "\ufb00": "ff", "\ufb03": "ffi", "\ufb04": "ffl"}


def normalize_text(text):
    """连字符合成、行末连字符合并。只做不改变语义的归一，供切分与逐字校验共用。"""
    t = str(text or "")
    for a, b in LIGATURES.items():
        t = t.replace(a, b)

    def _join(m):
        left, right = m.group(1), m.group(2)
        # "state-of-" 这种本来带连字符的复合词，断行处保留连字符
        return (left + "-" + right) if "-" in left else (left + right)

    return re.sub(r"([A-Za-z][A-Za-z\-]*)-\n([a-z][A-Za-z]*)", _join, t)


CITE_LINE = re.compile(r"\((?:19|20)\d{2}[a-z]?\)|\bet al\.|doi:|arXiv:|\bvol\.\s*\d|\bpp?\.\s*\d|"
                       r"https?://|^[A-Z][A-Za-z\-]+,\s+[A-Z]\.", re.I)


def strip_references(text, min_run=6, tail_fraction=0.45):
    """从后往前找一段连续的文献条目并截掉。只处理位于文档后 55% 的连续块，
    避免把正文里偶尔出现的 (2019) 之类当成文献区。"""
    lines = str(text).splitlines()
    if len(str(text)) < 1500:
        return text
    start = None
    run = 0
    for i in range(len(lines) - 1, -1, -1):
        raw = lines[i].strip()
        if not raw:
            continue
        if CITE_LINE.search(raw):
            run += 1
            start = i
            continue
        break
    if run < min_run or start is None:
        return text
    if len("\n".join(lines[:start])) < len(str(text)) * tail_fraction:
        return text
    return "\n".join(lines[:start])


AFFIL_CITY = ("france", "united kingdom", " uk", "usa", "u.s.a", "germany", "china",
              "japan", "canada", "switzerland", "netherlands", "israel", "singapore")
NUM_HEAD = re.compile(r"^(\d+(?:\.\d+)*)\s+([A-Z][^\n]{2,60})$")


def _plausible_heading(num, title):
    """把"编号 + 标题"的误判挡掉：邮编行、公式标签、列表项、地址都会被这里拦下。"""
    t = title.strip()
    if not t or len(t) > 60 or len(t) < 4:
        return False
    words = t.split()
    if len(words) > 6:                              # 标题不会是一整句
        return False
    if not t[:1].isupper() or t.endswith((".", ",", ";", ":", "?")):
        return False
    if len(words) == 1 and len(t) < 5:              # "A"、"If" 这类行不是标题
        return False
    if any(ch in t for ch in "%()=[]{}"):
        return False
    letters = sum(1 for c in t if c.isalpha())
    if letters / max(1, len(t)) < 0.6:
        return False
    if any(c.lower() in t.lower() for c in AFFIL_CITY):
        return False
    if num and len(num.replace(".", "")) >= 4:      # 91190、10000 这类邮编/编号
        return False
    if "," in t and len(words) <= 4:                 # "Gif-sur-Yvette, France" 之类
        return False
    return True


def segment(text, min_chars=40):
    text = normalize_text(text)
    blocks = []
    section = "front"
    saw_formfeed = "\f" in text
    page = 1 if saw_formfeed else None      # 第一页内容在第一个 \f 之前
    skip_section = False
    pending_num = None          # 双栏排版常把"1"与"Introduction"拆成两行
    buf = []
    raw_lines = []

    def flush():
        nonlocal buf, raw_lines
        body = _clean(" ".join(buf))
        lines = list(raw_lines)
        buf = []
        raw_lines = []
        if skip_section:
            return
        if len(body) < min_chars:
            # 过短的"段落"多是断行残句（"training on NVIDIA A100 GPUs."），直接丢会丢内容：
            # 接到上一块末尾，但不超过 900 字符，避免把小标题、图注整段拖进正文。
            attached = False
            if blocks and lines and blocks[-1].get("page") == (page if saw_formfeed else None) \
                    and len(blocks[-1]["text"]) + len(body) + 1 <= 900:
                blocks[-1]["text"] = blocks[-1]["text"].rstrip() + " " + body
                blocks[-1]["lines"] = list(blocks[-1].get("lines") or []) + lines
                attached = True
            # 接不上（上一块已经很大）也不能丢：标题行 "Introduction" 正是这种短块，
            # 丢了就再也找不到这一节的起点。只有纯符号/纯数字的短块才丢。
            if not attached and sum(1 for ch in body if ch.isalpha()) >= 3:
                blocks.append({
                    "id": "b%04d" % (len(blocks) + 1),
                    "text": body,
                    "lines": lines,
                    "section": section,
                    "page": page if saw_formfeed else None,
                    "anchor_kind": "page+block" if saw_formfeed else "block",
                    "order": len(blocks),
                })
            return
        blocks.append({
            "id": "b%04d" % (len(blocks) + 1),
            "text": body,
            "lines": lines,
            "section": section,
            "page": page if saw_formfeed else None,
            "anchor_kind": "page+block" if saw_formfeed else "block",
            "order": len(blocks),
        })

    # 注意：不能用 splitlines()——它把 \f 当换行，分页符会被吃掉，页码恒为 None。
    for raw in re.split(r"\r\n|\r|\n", text):
        if "\f" in raw:
            flush()
            page = (page or 0) + raw.count("\f")
            raw = raw.replace("\f", "")
        line = raw.strip()
        if not line:
            flush()
            continue
        # 只认"行内编号 + 标题"；单独出现的编号行后面常跟坐标轴标签，
        # 那样会把 "Number of training data" 当标题，已放弃这条路
        m = HEADING_RE.match(line) or NUMBERED_HEADING_RE.match(line)
        if m and not _plausible_heading(m.group(1) if m.re is NUMBERED_HEADING_RE else "", _clean(m.group(2))):
            m = None
        if m:
            flush()
            title = _clean(m.group(2))
            section = title[:60]
            skip_section = any(k in title.lower() for k in SKIP_HEADS)
            continue
        buf.append(line)
        raw_lines.append(line)
    flush()
    for b in blocks:
        b["chars"] = len(b["text"])
    return blocks


NUMTOK = re.compile(r"^[\d.,%×x/()-]*\d[\d.,%×x/()-]*$")


def numeric_density(text):
    toks = text.split()
    if not toks:
        return 0.0
    return sum(1 for t in toks if NUMTOK.match(t)) / len(toks)


def table_windows(text, size=14, stride=8, min_nums=3):
    """表格被压成一行后没有句子边界，按固定窗口切，只保留数字密集的窗口。
    目的不是还原表格，而是让"表格里的数字"有可检索、可引用的片段。"""
    toks = text.split()
    out = []
    for i in range(0, max(1, len(toks) - size + 1), stride):
        chunk = toks[i:i + size]
        nums = sum(1 for t in chunk if NUMTOK.match(t))
        if nums >= min_nums:
            out.append(" ".join(chunk))
    return out


def split_sentences(text):
    out = []
    for part in SENT.split(text):
        s = _clean(part)
        if s:
            out.append(s)
    return out


def _is_dangling(txt):
    """句子在单词中途被截断：结尾没有句末标点，且最后一个词是小写。"""
    t = txt.rstrip()
    if not t or t[-1] in ".!?;:)]”\"'":
        return False
    last = t.split()[-1]
    return bool(last) and last[-1].islower() and last not in ("et", "al", "Fig", "vs", "e.g", "i.e")


def _merge_dangling(spans, max_chars=520):
    """块边界会把句子切断，拼回去再当证据，否则引文缺主语或缺失语。"""
    out = []
    for sp in spans:
        if out and out[-1]["block"] == sp["block"] and _is_dangling(out[-1]["text"]) \
                and len(out[-1]["text"]) + len(sp["text"]) + 1 <= max_chars:
            out[-1]["text"] = out[-1]["text"].rstrip() + " " + sp["text"].lstrip()
            continue
        out.append(sp)
    return out


def make_spans(blocks, max_chars=420, max_sent=3):
    """把每个块按句子聚成 1–3 句的 span，不超过 max_chars。"""
    spans = []
    for b in blocks:
        sents = split_sentences(b["text"])
        cur = []
        def flush_span():
            nonlocal cur
            if not cur:
                return
            txt = " ".join(cur).strip()
            if len(txt) >= 30:
                spans.append({
                    "id": "%s-s%02d" % (b["id"], sum(1 for s in spans if s["block"] == b["id"]) + 1),
                    "block": b["id"],
                    "text": txt,
                    "section": b["section"],
                    "page": b["page"],
                    "anchor_kind": b["anchor_kind"],
                })
            cur = []
        for s in sents:
            if len(s) > max_chars * 2:
                flush_span()
                continue
            cand = " ".join(cur + [s])
            if cur and (len(cand) > max_chars or len(cur) >= max_sent):
                flush_span()
            cur.append(s)
        flush_span()
    for b in blocks:
        if len(b["text"]) < 200 or numeric_density(b["text"]) < 0.18:
            continue
        for k, txt in enumerate(table_windows(b["text"]), 1):
            if any(txt in s["text"] for s in spans if s["block"] == b["id"]):
                continue
            spans.append({"id": "%s-t%02d" % (b["id"], k), "block": b["id"], "text": txt,
                          "section": b["section"], "page": b["page"],
                          "anchor_kind": b["anchor_kind"], "table_window": True})
    # 没有标点的块（抽取失败的段落）按字符窗口切，避免整块被丢弃
    have = {s["block"] for s in spans}
    for b in blocks:
        if b["id"] in have or len(b["text"]) < 300:
            continue
        txt = b["text"]
        step, size = 260, 320
        for k, start in enumerate(range(0, max(1, len(txt) - 40), step), 1):
            chunk = txt[start:start + size].strip()
            if len(chunk) < 120:
                continue
            spans.append({"id": "%s-w%02d" % (b["id"], k), "block": b["id"], "text": chunk,
                          "section": b["section"], "page": b["page"],
                          "anchor_kind": b["anchor_kind"], "chunk_window": True})
    for i, s in enumerate(spans):
        s["order"] = i
        s["chars"] = len(s["text"])
    return _merge_dangling(spans)


def save_jsonl(rows, path):
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_jsonl(path):
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


if __name__ == "__main__":
    import sys
    blocks = segment(load_text(sys.argv[1]))
    spans = make_spans(blocks)
    save_jsonl(blocks, sys.argv[2] + "/blocks.jsonl")
    save_jsonl(spans, sys.argv[2] + "/spans.jsonl")
    print("blocks=%d spans=%d" % (len(blocks), len(spans)))
