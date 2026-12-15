"""把论文文本切成块（block），再把块切成句组（span）作为检索与引证单元。

两级结构的原因：块保留章节与段落语境；span 提供"最小证据片段"，
避免把整段 600 字当作一条断言的支持证据。

锚点纪律：输入带分页符（\\f）才记录 page；否则 page 为 null，anchor_kind="block"，
绝不按块序号推算页码。
"""
import json
import os
import re

HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\s+([A-Z][^\n]{2,60})$")
SKIP_HEADS = ("references", "appendix", "acknowledg", "provided proper attribution")
SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(“\"])|(?<=[。！？；])")


def load_text(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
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
        if REF_ITEM.search(raw):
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
    text = re.sub(r"([a-z])-\s*\n\s*([a-z])", r"\1\2", text or "")   # 断行连字符拼回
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


# ---------------------------------------------------------------- 后置内容与版式特征
# 两个非正文信号：
#   1) 图注/表注（`Figure 4: …`、`Table 2: …`）——它们是解释，不是论文的断言；
#   2) 文献区之后的附录/作者贡献（贴数据集样本、附录表格），那里的句子常是"示例"而非结论。
# 抽取时都要跳过；但检索证据不跳过（附录里可能真有支撑），两者用不同开关。

CAPTION_RE = re.compile(r"^\s*(?:Fig(?:ure)?s?\.?|\u56fe|Table|\u8868|Algorithm|Listing|Scheme)"
                        r"\s*S?\d+\s*[:.|\u2014-]", re.I)

REF_HEAD = re.compile(r"^\s*(?:(?:\d+|[IVX]+)\.?\s+)?(?:references|bibliography|literature\s+cited)\s*$",
                      re.I)

# 单条文献的判据。比 CITE_LINE 宽：NeurIPS/ICLR 的文献条目常写成
# "Author A, Author B. Title. In Conference, 2023." —— 没有括号年份、也没有 et al.，
# 只有末尾一个年份。只用来在一个已确认的 References 标题之后数条目，不会误伤正文。
REF_ITEM = re.compile(r"(?<![\w])(?:19|20)\d{2}[a-z]?(?=[\s.,;)]|$)|arxiv:|doi:|"
                      r"\bvol\.\s*\d|\bpp?\.\s*\d|\bet\s+al\.|https?://|^[A-Z][A-Za-z\-]+,\s+[A-Z]\.",
                      re.I)


def is_caption(text):
    """图注/表注：`Figure 3: …`、`Table 2 Sample …`。"""
    return bool(CAPTION_RE.match(str(text or "")))


def has_numeric_run(text, run=3):
    """连续 `run` 个纯数字 token：表格行与图轴刻度的指纹，正文里几乎不会出现。

    `47 27 13`、`300 600 900` 是典型；`88.55%`、`3 dB` 这类带单位的不会连续成串。
    """
    streak = 0
    for tok in str(text or "").split():
        if NUMTOK.match(tok) and not re.search(r"[A-Za-z]", tok):
            streak += 1
            if streak >= run:
                return True
        else:
            streak = 0
    return False


TOC_DOTS = re.compile(r"\.{4,}\s*\d+")


def looks_like_toc(text, min_nums=4, max_gap=3, loose_gap=12):
    """目录行：`39 7 Related Work 39 8 Conclusion 40 A Details …` 或 `Introduction .... 3`。

    这类行在 pdf 抽出来的文本里会连成一整句（没有句号），当成断言抽出来毫无意义。
    两个判据：数字挨得极近（页码+章节号连排），或以数字开头且通篇都是"号+标题"节律。
    后者放宽了间隔（目录里章节标题很长），靠"首 token 就是裸数字"来限制误伤。
    """
    raw = str(text or "")
    toks = raw.split()
    if not toks:
        return False
    if TOC_DOTS.search(raw):
        return True
    pos = [i for i, t in enumerate(toks) if re.fullmatch(r"\d{1,4}", t)]
    if len(pos) < min_nums:
        return False
    gaps = sorted(pos[i + 1] - pos[i] for i in range(len(pos) - 1))
    median = gaps[len(gaps) // 2] if gaps else 0
    if median <= max_gap:
        return True
    return pos[0] == 0 and median <= loose_gap


def _flat_text(s):
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


BACK_MATTER_HEAD = re.compile(
    r"^\s*(?:appendix|appendices|author\s+contributions?|acknowledg|supplementary|"
    r"detailed\s+derivations?)\b", re.I)


def _looks_like_ref_item(line):
    """一条文献常常跨 2–3 行：首行有年份/期刊，续行是大写开头的标题片段。"""
    raw = line.strip()
    if not raw:
        return True
    return bool(REF_ITEM.search(raw))


def _head_clean(line):
    """标题行规整：合并字母级字距（"R EFERENCES" → "REFERENCES"）。"""
    s = re.sub(r"\b([A-Z])\s+([A-Z]{2,})\b", r"\1\2", str(line or ""))
    return re.sub(r"\s+", " ", s).strip()


def find_references(text, min_run=5, tail_fraction=0.45):
    """找"独占一行的 References 标题"，并判断文献段在哪里结束。

    结束位置优先取"附录/致谢/作者贡献"这类后置标题；找不到就认为文献区一直到文末。
    不数引文条目数：条目常被 pdftotext 拆成多行，按行数会让截断位置提前。
    返回 {"head": 标题起始偏移, "head_line": 行号(1基), "end": 结束偏移, "cites": 命中条数}。
    """
    t = str(text or "")
    if len(t) < 2000:
        return None
    lines = t.split("\n")
    offs, pos = [], 0
    for line in lines:
        offs.append(pos)
        pos += len(line) + 1
    head = None
    for i, line in enumerate(lines):
        if REF_HEAD.match(_head_clean(line)) and offs[i] >= len(t) * tail_fraction:
            head = i
    if head is None:
        return None
    hits, end = 0, None
    for j in range(head + 1, len(lines)):
        raw = lines[j].strip()
        if not raw:
            continue
        if BACK_MATTER_HEAD.match(_head_clean(raw)):
            end = offs[j]
            break
        if REF_ITEM.search(raw):
            hits += 1
    if hits < min_run:
        return None
    if end is None or end <= offs[head]:
        end = len(t)
    return {"head": offs[head], "head_line": head + 1, "end": end, "cites": hits}


def cut_references_text(text):
    """没有 poppler 时按文本截文献区：保留文献区之后的附录，只删文献条目本身。

    被删区间里的分页符按原数量补回，否则后面的页码会整体前移（页码是硬契约）。
    """
    hit = find_references(text)
    if not hit:
        return text, None
    t = str(text)
    removed = t[hit["head"]:hit["end"]]
    tail = t[hit["end"]:]
    return t[:hit["head"]] + "\f" * removed.count("\f") + "\n" + tail, {
        "start_line": hit["head_line"], "cites": hit["cites"], "appendix_chars": len(tail)}


def appendix_fingerprint(text, min_chars=400):
    """文献区之后若还有附录，取它的首个"像标题的行"当指纹（用于切块后标出后置内容）。"""
    hit = find_references(text)
    if not hit:
        return None
    tail = str(text)[hit["end"]:]
    if len(tail.strip()) < min_chars:
        return None
    for line in tail.splitlines()[:40]:
        raw = line.strip()
        if not raw or len(raw) > 60 or len(raw.split()) > 6:
            continue
        if REF_ITEM.search(raw) or raw[:1].isdigit() or not raw[:1].isupper():
            continue
        key = _flat_text(raw)[:60]
        if len(key) >= 8:
            return key
    return None


def mark_back_matter(blocks, fingerprint, tail_only=0.25):
    """从指纹命中的块开始，把后面所有块标成 back_matter（附录/作者贡献/数据样本）。

    只在文档后段命中时生效。门槛不能按块数给太高：附录常常比正文还长，
    文献区被截掉之后附录块会占到全文的一半以上，按 0.5 卡会把真正的附录放过。
    """
    if not fingerprint or not blocks:
        return 0
    start = None
    for i, b in enumerate(blocks):
        if fingerprint and fingerprint in _flat_text(b["text"]):
            start = i
            break
    if start is None or start < len(blocks) * tail_only:
        return 0
    for b in blocks[start:]:
        b["back_matter"] = True
    return len(blocks) - start


def _is_dangling(txt):
    """句子在单词中途被截断：结尾没有句末标点，且最后一个词是小写。"""
    t = txt.rstrip()
    if not t or t[-1] in ".!?;:)]”\"'":
        return False
    last = t.split()[-1]
    return bool(last) and last[-1].islower() and last not in ("et", "al", "Fig", "vs", "e.g", "i.e")


# 跨块拼接只在"上一块断在功能词上"时做：这说明句子被版面切开了。
# 断在实词上时多半是段落正常结束（"…state-of-the-art accuracy on the" 这种才是被切开）。
JOIN_CONNECTORS = frozenset(
    "the a an of and or to in on at with by for from that which who whom whose is are was were be been "
    "as than into using used shows show reaches reach achieves achieve attains attain surpassing "
    "surpass outperforms outperform exceeds exceed compared versus between across through".split())


def _ends_with_connector(txt):
    toks = str(txt or "").rstrip().split()
    if not toks:
        return False
    word = toks[-1].strip(",;:()[]").lower()
    return word in JOIN_CONNECTORS


def _block_num(block_id):
    m = re.search(r"(\d+)$", str(block_id or ""))
    return int(m.group(1)) if m else None


def _merge_dangling(spans, max_chars=520):
    """块边界会把句子切断，拼回去再当证据，否则引文缺主语或缺失语。

    拼接条件（保守）：
      1) 同一块内：和原来一样，句尾悬空就拼；
      2) 跨块：必须同页、章节相同、块号相邻、且上一块断在功能词上。
    第 2 条是为"双栏排版把一句话切进两个块"准备的：不拼的话，检索只能看到宾语列表
    那半句（"rMD17, 3BPA, and AcAc benchmark tasks…"），于是把一条本来成立的断言
    判成"对象只在列举中出现"。跨页不拼——页码归属会失真。
    """
    out = []
    for sp in spans:
        if out:
            prev = out[-1]
            joined_len = len(prev["text"]) + len(sp["text"]) + 1
            if joined_len <= max_chars and _is_dangling(prev["text"]):
                same_block = prev.get("block") == sp.get("block")
                pnum, snum = _block_num(prev.get("block")), _block_num(sp.get("block"))
                cross_ok = (not same_block
                            and prev.get("page") == sp.get("page")
                            and prev.get("section") == sp.get("section")
                            and pnum is not None and snum is not None and snum == pnum + 1
                            and _ends_with_connector(prev["text"]))
                if same_block or cross_ok:
                    prev["text"] = prev["text"].rstrip() + " " + sp["text"].lstrip()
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
                span = {
                    "id": "%s-s%02d" % (b["id"], sum(1 for s in spans if s["block"] == b["id"]) + 1),
                    "block": b["id"],
                    "text": txt,
                    "section": b["section"],
                    "page": b["page"],
                    "anchor_kind": b["anchor_kind"],
                }
                if b.get("back_matter"):
                    span["back_matter"] = True
                spans.append(span)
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
            span = {"id": "%s-t%02d" % (b["id"], k), "block": b["id"], "text": txt,
                    "section": b["section"], "page": b["page"],
                    "anchor_kind": b["anchor_kind"], "table_window": True}
            if b.get("back_matter"):
                span["back_matter"] = True
            spans.append(span)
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
            span = {"id": "%s-w%02d" % (b["id"], k), "block": b["id"], "text": chunk,
                    "section": b["section"], "page": b["page"],
                    "anchor_kind": b["anchor_kind"], "chunk_window": True}
            if b.get("back_matter"):
                span["back_matter"] = True
            spans.append(span)
    for i, s in enumerate(spans):
        s["order"] = i
        s["chars"] = len(s["text"])
    return _merge_dangling(spans)


def save_jsonl(rows, path):
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_gold(dirpath, name):
    """读 `tests/gold.json` 里某一组标注行（7 组合并成一个文件，省包内文件数）。"""
    path = os.path.join(dirpath, "gold.json")
    with open(path, "r", encoding="utf-8-sig") as fh:
        sets = json.load(fh)
    return list(sets.get(name) or [])


def gold_claims_file(dirpath, name, outdir, filename=None):
    """把一组标注落成 `run.py --claims` 能吃的纯文本断言文件，返回路径。"""
    rows = load_gold(dirpath, name)
    if not os.path.isdir(outdir):
        os.makedirs(outdir)
    target = os.path.join(outdir, filename or ("claims-%s.txt" % name))
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(str(row.get("text") or "").strip() + "\n")
    return target


def load_rows(path):
    """读标注/数据行：`.json` 是对象数组，`.jsonl` 是每行一个对象，两种都吃。

    平台预检不收 `.jsonl`，标注数据因此改成 `.json`；读取端同时兼容，
    免得旧数据（包括运行产物 spans-*.jsonl）读不了。
    """
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        text = fh.read().strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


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
