"""表格行绑定：判断一个数值是否与断言里的标签出现在同一表格行。

只用 bbox 坐标，不依赖表格线。同一页的词按 y 聚成行；若某行同时含有标签
（`ViT-Huge`）与数值（`632M`），绑定成立。表头可能被抽取丢掉，所以绑定结果
只抬到"弱支持"并进人工复核，不直接判支持。

型号缩写（`ViT-H/14` 在表里写作 `ViT-Huge`）按"词干 + 首字母"唯一匹配还原；
候选不唯一就放弃。合并表头（一个表头跨多列）仍无法还原，需要表格线或单元格坐标。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import claims as claimmod
import segments
import fonts


def rows_of(words, tol=2.5):
    rows = []
    for w in sorted(words, key=lambda z: z["y"]):
        if rows and abs(w["y"] - rows[-1][0]["y"]) <= tol:
            rows[-1].append(w)
        else:
            rows.append([w])
    return rows


def _flat(row):
    return "".join(ch for ch in " ".join(w["w"] for w in row).lower() if ch.isalnum())


def _cells(row):
    return [w["w"] for w in row]


def _numeric_ratio(cells):
    num = sum(1 for c in cells if re.fullmatch(r"[\d.,]+[A-Za-z%]*", c))
    return num / max(1, len(cells))


def find_row(words, token):
    """返回包含该 token 的行号（0 起），找不到返回 None。"""
    target = "".join(ch for ch in token.lower() if ch.isalnum())
    if not target:
        return None
    for i, row in enumerate(rows_of(words)):
        if target in _flat(row):
            return i
    return None


def alias_rows(words, label):
    """型号缩写还原：`ViT-H/14` → 表里的 `ViT-Huge`。返回 [(行号, 单元格列表)]。"""
    m = re.match(r"^([A-Za-z][A-Za-z0-9]*)[-/]([A-Za-z])(?:[/-]\d+)?$", label or "")
    if not m:
        return []
    stem, initial = m.group(1).lower(), m.group(2).lower()
    out = []
    for i, row in enumerate(rows_of(words)):
        cells = _cells(row)
        # 只在表行里找：正文句子也会出现 ViT-H/14，但数字占比低
        if len(cells) < 4 or _numeric_ratio(cells) < 0.4:
            continue
        if any(c.lower().strip(".,:")[:len(stem) + 2] == stem + "-" + initial
               and len(c.lower()) > len(stem) + 2 for c in cells):
            out.append((i, cells))
    return out


NUM_RE = re.compile(r"[\d.,]+[A-Za-z%]*")


def _is_num(cell):
    return bool(NUM_RE.fullmatch(cell or ""))


def columns(words, tol=9.0):
    """按数值单元格的 x 中心聚列。只统计"数字占比高"的行，正文句子不参与。"""
    xs = []
    for row in rows_of(words):
        cells = [w["w"] for w in row]
        if len(cells) < 3 or _numeric_ratio(cells) < 0.4:
            continue
        for w in row:
            if _is_num(w["w"]):
                xs.append((w["x"] + w.get("x1", w["x"])) / 2.0)
    if len(xs) < 3:
        return []
    xs.sort()
    centers, cur = [], [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] <= tol:
            cur.append(x)
        else:
            centers.append(sum(cur) / len(cur))
            cur = [x]
    centers.append(sum(cur) / len(cur))
    return [round(c, 1) for c in centers if True][:24]


def merged_headers(words, cols=None, tol=9.0):
    """跨列表头：一个词/短语的横向范围覆盖 ≥2 个列中心。
    返回 [(标签, [被覆盖的列号...])]。"""
    cols = cols if cols is not None else columns(words)
    if len(cols) < 2:
        return []
    out, rows = [], rows_of(words)
    first_data = None
    for i, row in enumerate(rows):
        cells = [w["w"] for w in row]
        if len(cells) >= 3 and _numeric_ratio(cells) >= 0.4:
            first_data = i
            break
    if first_data is None:
        return []
    for row in rows[max(0, first_data - 3):first_data]:
        if len(row) > 7:                    # 页眉整行（Published as a conference paper ...）
            continue
        for w in row:
            lo = w["x"]
            hi = w.get("x1", w["x"])
            covered = [k for k, c in enumerate(cols) if lo - 2 <= c <= hi + 2]
            if len(covered) >= 2:
                out.append((w["w"], covered))
    return out


def _label_columns(words, label, tol=9.0):
    """表头里这个标签覆盖了哪些列（按列中心表示）。"""
    cols = columns(words)
    key = "".join(ch for ch in str(label).lower() if ch.isalnum())
    if not key or not cols:
        return []
    out = []
    for row in rows_of(words):
        cells = [w["w"] for w in row]
        if len(cells) >= 3 and _numeric_ratio(cells) >= 0.4:
            break                                   # 表头只在第一个数据行之前
        for w in row:
            cell = "".join(ch for ch in str(w["w"]).lower() if ch.isalnum())
            if len(cell) < 4 or (cell not in key and key not in cell):
                continue
            lo, hi = w["x"], w.get("x1", w["x"])
            out.extend(c for c in cols if lo - 2 <= c <= hi + 2)
    return sorted(set(out))


def bind_pages(pages_words, label, number, tol=12.0):
    """跨页表格：表头在上一页、数据行续到下一页时，用列中心对齐来绑定。

    只在"同页找不到"时使用：先在本页定位标签覆盖的列，再在后续页里找横向落在这些列上的数值。
    续页没有行标签，所以这比同行绑定弱——调用方只应据此把断言抬到弱支持。
    """
    if not pages_words:
        return None, None
    first = pages_words[0]
    targets = _label_columns(first, label)
    if not targets:
        return None, None
    want = str(number)
    for words in pages_words[1:]:
        if not words:
            continue
        for row in rows_of(words):
            for w in row:
                if w["w"] != want:
                    continue
                cx = (w["x"] + w.get("x1", w["x"])) / 2.0
                if any(abs(cx - c) <= tol for c in targets):
                    return "continued", " ".join(x["w"] for x in row)[:90]
    return None, None


def bind(words, label, number):
    """在一页的词里判绑定：先精确行，再唯一缩写行。"""
    rows = rows_of(words)
    target = "".join(ch for ch in label.lower() if ch.isalnum())
    num = str(number)
    exact = [r for r in rows if target in _flat(r) and num in "".join(w["w"] for w in r)]
    if exact:
        return "exact", " ".join(w["w"] for w in exact[0])[:90]
    cands = alias_rows(words, label)
    if len(cands) == 1 and num in " ".join(cands[0][1]):
        return "alias", " ".join(cands[0][1])[:90]

    # 跨列合并表头：表头只写一次（ViT-L/16 管两列 patch），数值落在被覆盖的列里即算绑定
    cols = columns(words)
    lab_key = "".join(ch for ch in str(label).lower() if ch.isalnum())
    for lbl, covered in merged_headers(words, cols):
        key = "".join(ch for ch in str(lbl).lower() if ch.isalnum())
        if len(key) < 4 or key[:6] not in lab_key:
            continue
        targets = [cols[k] for k in covered]
        for row in rows:
            for w in row:
                if w["w"] != num:
                    continue
                cx = (w["x"] + w.get("x1", w["x"])) / 2.0
                if any(abs(cx - c) <= 12 for c in targets):
                    return "merged", " ".join(x["w"] for x in row)[:90]
    return None, None


def lower_value_rows(pdf, page, terms=None, min_numbers=2, max_rows=60):
    """表格行级体检：在答案涉及的行里找“某行数值低于另一行”的情况。

    只作为内容红队的候选，不直接断言例外；跨栏/OCR 错位时宁可返回 None。
    """
    words = fonts.page_words(pdf, page)
    if not words:
        return None
    terms = {str(t).lower() for t in (terms or []) if len(str(t)) >= 3}
    rows = []
    for row in rows_of(words):
        cells = _cells(row)
        if len(cells) < 3 or _numeric_ratio(cells) < 0.4:
            continue
        text = " ".join(cells)
        if terms and not any(t in text.lower() for t in terms):
            continue
        nums = []
        for cell in cells:
            if not _is_num(cell):
                continue
            for m in re.finditer(r"[\d,]+(?:\.\d+)?", cell):
                try:
                    v = float(m.group(0).replace(",", ""))
                except ValueError:
                    continue
                if v <= 1000:
                    nums.append(v)
        if len(nums) >= min_numbers:
            rows.append((text[:180], nums))
        if len(rows) >= max_rows:
            break
    for i, (ta, na) in enumerate(rows):
        for tb, nb in rows[i + 1:]:
            for a, b in zip(na, nb):
                if a < b:
                    return {"page": page, "lower_row": ta, "higher_row": tb,
                            "lower": a, "higher": b}
    return None


def row_match(pdf, page, label, number):
    """label 与 number 是否同处一行（含唯一缩写匹配）。"""
    words = fonts.page_words(pdf, page)
    if not words:
        return {"label_row": None, "number_row": None, "same_row": False, "label_found": False}
    lr = find_row(words, label)
    nr = find_row(words, number)
    return {"label_row": lr, "number_row": nr, "label_found": lr is not None,
            "same_row": lr is not None and lr == nr}


def refine(records, pdf, max_pages=20, cache=None):
    """表格证据后处理。

    两类断言会被处理：证据落在表格里的，以及"数字在正文里没找到"的。
    后者是关键——真实情况常是"数字只在表里"，若不查表，系统会错报成
    "论文里没有这个数"。两类都只抬到弱支持并标记人工复核。
    """
    cache = {} if cache is None else cache

    def page_words(n):
        if n not in cache:
            cache[n] = fonts.page_words(pdf, n)
        return cache[n]

    hits = 0
    for rec in records:
        for c in rec.get("claims") or []:
            status = c.get("status")
            if status not in ("insufficient", "weak_support", "numeric_mismatch"):
                continue
            ev = (c.get("evidence") or [{}])[0]
            text = c.get("text") or ""
            labels = re.findall(r"[A-Za-z][A-Za-z0-9]*[-/][A-Za-z0-9]+", text)
            # 用与判定同一套"显著数字"，否则 632M 这类带量级的写法会被漏掉
            nums = sorted(claimmod.salient_numbers(text))
            if not labels or not nums:
                continue
            pages = [ev["page"]] if ev.get("page") else list(range(1, max_pages + 1))
            hit_any = False
            for page in pages:
                words = page_words(page)
                if not words:
                    continue
                for lab in labels:
                    for num in nums:
                        kind, row_text = bind(words, lab, num)
                        if not kind:
                            continue
                        hit_any = True
                        c.setdefault("checks", {})["table_match"] = "%s=%s(%s)" % (lab, num, kind)
                        _degrade(c, "table_%s_row:%s=%s" % (kind, lab, num))
                        if c.get("evidence"):
                            c["evidence"][0]["table_row"] = row_text
                            c["evidence"][0]["page"] = c["evidence"][0].get("page") or page
                        hits += 1
                        break
                    if hit_any:
                        break
                if hit_any:
                    break

            # 同页找不到时，试跨页续行：表头在前一页、数据行续到这一页（或反之）
            if not hit_any and ev.get("page"):
                for start in (ev["page"], ev["page"] - 1):
                    if start < 1 or start > max_pages:
                        continue
                    seq = [page_words(start + k) for k in range(3) if start + k <= max_pages]
                    if not seq or not seq[0]:
                        continue
                    for lab in labels:
                        for num in nums:
                            kind, row_text = bind_pages(seq, lab, num)
                            if not kind:
                                continue
                            c.setdefault("checks", {})["table_match"] = "%s=%s(%s)" % (lab, num, kind)
                            _degrade(c, "table_%s_row:%s=%s(page %d+)" % (kind, lab, num, start))
                            if c.get("evidence"):
                                c["evidence"][0]["table_row"] = row_text
                            hits += 1
                            hit_any = True
                            break
                        if hit_any:
                            break
                    if hit_any:
                        break
    return hits


def _degrade(c, reason):
    """降级为弱支持时同步收 confidence：否则会出现 weak_support 带 0.85 置信度的记录。

    置信度刻度（RULES §3）：supported 0.80–0.95、weak_support 0.40–0.55。
    只改 status 不改 confidence，会让下游按置信度排序时把"弱支持"排在"支持"前面。
    """
    c["status"] = "weak_support"
    c["reason"] = reason
    c["review_needed"] = True
    try:
        conf = float(c.get("confidence") or 0.0)
    except (TypeError, ValueError):
        conf = 0.0
    c["confidence"] = round(min(conf, 0.55) if conf else 0.5, 2)


def is_caption(text):
    """这一行是不是图注/表注。

    判据用 `segments.is_caption`（编号后面必须有冒号/句点/破折号）。
    原来的宽松版 `^Figure \\d+` 会把正文里"Figure 4 compares the performance of …"这种
    句子也当图注，于是引文是正文却被打上"证据是图注"→ 强支持被压成弱支持。
    """
    return segments.is_caption(text)


def _caption_only(quote, span_text):
    """证据真的是图注：引文以图注标记开头，或者这段 span 本身就是一条短图注。

    span 常常是"图注 + 紧接的正文"（1–3 句聚在一起），那种情况下正文句子是合法证据，
    不能因为 span 以 `Figure N:` 开头就整段封顶。
    """
    if is_caption(quote):
        return True
    if not is_caption(span_text):
        return False
    return len(str(span_text or "")) <= 160


def caption_cap(record, spans):
    """证据本身是图注时，最多只给弱支持。

    图注里的数值确实是论文写的，但它描述的是图，正文没有对应陈述。
    把图注当正文依据，会让"图上读数"看起来像文字证据——位置对，性质不对。
    """
    idx = {s.get("id"): s for s in spans or []}
    hits = 0
    for c in record.get("claims") or []:
        ev = (c.get("evidence") or [{}])[0]
        quote = ev.get("quote") or ""
        sp = idx.get(ev.get("span_id")) or {}
        if not _caption_only(quote, sp.get("text")):
            continue
        c.setdefault("checks", {})["caption_evidence"] = True
        if c.get("status") == "supported":
            _degrade(c, "evidence_is_figure_caption")
            c["explain"] = (c.get("explain") or [])[:-1] + [
                "证据句是图注（描述图，不是正文陈述）",
                "=> weak_support（evidence_is_figure_caption）"]
            hits += 1
    return hits


if __name__ == "__main__":
    pdf, page, label, number = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
    print(row_match(pdf, page, label, number))
