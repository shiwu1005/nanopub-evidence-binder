"""无 poppler 时的兜底文本抽取：直接解析 PDF 内容流。

能做的事：解压 FlateDecode 流，按 BT/ET、Td/TD/T*/Tm 判断换行，按 TJ 里的字距数值
（≤ -100/1000 em）判断词间空格。这三点决定了词能不能分开——没有空格，检索和判定都会失效。

做不到的事：字体宽度表、ToUnicode 映射、分栏阅读顺序、图片里的字。
所以它只作为最后一层：先用 poppler，缺了才用它，并且结果里写明 `extractor: "builtin"`。
"""
import re
import zlib

STRING = re.compile(rb"\((?:\\.|[^\\()])*\)")
NUM = re.compile(rb"-?\d+(?:\.\d+)?")
TEXT_OPS = re.compile(rb"(BT|ET|Td|TD|T\*|Tm|Tj|TJ|'|\")")
SPACE_KERN = -100          # TJ 里的负值字距：小于它按一个空格算（1/1000 em）


def _unescape(raw):
    out = bytearray()
    i = 0
    while i < len(raw):
        ch = raw[i:i + 1]
        if ch != b"\\":
            out += ch
            i += 1
            continue
        if i + 1 >= len(raw):
            break
        nxt = raw[i + 1:i + 2]
        if nxt in b"nrtbf()\\":
            out += {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b",
                    b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\"}[nxt]
            i += 2
            continue
        if nxt.isdigit():
            m = re.match(rb"[0-7]{1,3}", raw[i + 1:i + 4])
            if m:
                out.append(int(m.group(0), 8) & 0xFF)
                i += 1 + len(m.group(0))
                continue
        i += 2
    return bytes(out)


def _decode(b):
    if b[:2] == b"\xfe\xff":
        return b[2:].decode("utf-16-be", "ignore")
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1", "ignore")


def _streams(raw):
    """按对象顺序取内容流。正则的惰性匹配会跨流吞字节，所以这里用索引扫描。"""
    pos = 0
    while True:
        s = raw.find(b"stream", pos)
        if s < 0:
            return
        if raw[max(0, s - 3):s] == b"end":       # 命中 "endstream" 里的 stream
            pos = s + 6
            continue
        j = s + 6
        if raw[j:j + 2] == b"\r\n":
            j += 2
        elif raw[j:j + 1] in (b"\n", b"\r"):
            j += 1
        e = raw.find(b"endstream", j)
        if e < 0:
            return
        body = raw[j:e]
        pos = e + 9
        try:
            yield zlib.decompress(body)
        except zlib.error:
            # 未压缩的内容流也存在（手写 PDF、某些导出工具）
            yield body if (b"Tj" in body or b"TJ" in body) else None


def _collapse_repeat(text):
    """整行或整段被重复写入时截掉重复部分：假粗体与共用内容流都会造成这种情况。"""
    lines, seen = [], set()
    for line in text.split("\n"):
        key = line.strip()
        if len(key) > 12:
            k = len(line) // 2
            while k > 8:
                if line[:k] == line[k:k * 2]:
                    line = line[:k]
                    key = line.strip()
                    break
                k -= 1
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        lines.append(line)
    return "\n".join(lines)


def _content_text(data):
    """从一个内容流里还原文本：Td/T* 换行，TJ 负字距补空格。"""
    out = []
    for m in TEXT_OPS.finditer(data):
        op = m.group(1)
        if op in (b"Td", b"TD", b"T*", b"Tm"):
            if out and not out[-1].endswith("\n"):
                out.append("\n")
            continue
        if op == b"TJ":
            arr_start = data.rfind(b"[", 0, m.start())
            arr_end = data.rfind(b"]", 0, m.start())
            if arr_start < 0 or arr_end < arr_start:
                continue
            arr = data[arr_start + 1:arr_end]
            pieces = []
            for el in re.finditer(rb"\((?:\\.|[^\\()])*\)|-?\d+(?:\.\d+)?", arr):
                tok = el.group(0)
                if tok.startswith(b"("):
                    pieces.append(_decode(_unescape(tok[1:-1])))
                else:
                    try:
                        if float(tok) <= SPACE_KERN:
                            pieces.append(" ")
                    except ValueError:
                        pass
            line = "".join(pieces)
            # 假粗体常用"同一串叠印三遍"实现，叠印不算内容
            for _ in range(3):
                half = len(line) // 2
                if half and line[:half] == line[half:half * 2]:
                    line = line[:half]
            out.append(line)
            continue
        # Tj / ' / "：单个字符串
        s_start = data.rfind(b"(", 0, m.start())
        if s_start < 0:
            continue
        sm = re.match(rb"\((?:\\.|[^\\()])*\)", data[s_start:m.start() + 1])
        if not sm:
            continue
        piece = _decode(_unescape(sm.group(0)[1:-1]))
        if out and out[-1] == piece:             # 同一串连续出现，是叠印不是新内容
            continue
        out.append(piece)
    text = "".join(out)
    text = _collapse_repeat(text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _plausible(text):
    """兜底抽取会混进矢量噪声。用"每页字符数"和"可读字符比例"两条硬指标判断结果能不能用。"""
    t = str(text or "")
    if not t.strip():
        return False, "empty"
    # 阈值取自实测：poppler 的字母占比约 68%、控制字符约 3.5%；
    # 兜底在 MACE 上 67% / 2.5%（可用），在 ViT 上 43% / 25%（矢量噪声，弃用）
    letters = sum(1 for c in t if c.isalpha()) / len(t)
    ctrl = sum(1 for c in t if ord(c) < 32 and c not in "\n\t") / len(t)
    if letters < 0.55:
        return False, "letters=%.2f" % letters
    if ctrl > 0.08:
        return False, "control_chars=%.2f" % ctrl
    return True, ""


def _obj_offsets(raw):
    return {int(m.group(1)): m.start() for m in re.finditer(rb"(\d+)\s+0\s+obj", raw)}


def _stream_body(raw, obj_num, offsets):
    """取某个间接对象的流内容（必要时解压）。"""
    start = offsets.get(obj_num)
    if start is None:
        return b""
    head_end = raw.find(b"stream", start)
    if head_end < 0:
        return b""
    body_start = head_end + 6
    while body_start < len(raw) and raw[body_start:body_start + 1] in (b"\r", b"\n"):
        body_start += 1
    body_end = raw.find(b"endstream", body_start)
    if body_end < 0:
        return b""
    data = raw[body_start:body_end]
    if b"/FlateDecode" in raw[start:head_end]:
        try:
            data = zlib.decompress(data)
        except zlib.error:
            try:
                data = zlib.decompressobj().decompress(data)
            except zlib.error:
                return b""
    return data


def page_texts(path):
    """按页给文本：走 /Type /Page 的 /Contents 引用，而不是靠流出现的顺序。
    返回 (list_of_text, pages)。任何一页拿不到内容就返回 ([], pages)，由调用方退回整篇。"""
    with open(path, "rb") as fh:
        raw = fh.read()
    offsets = _obj_offsets(raw)
    refs = []
    for m in re.finditer(rb"/Type\s*/Page\b(?!s)", raw):
        seg = raw[m.start():m.start() + 500]
        arr = re.search(rb"/Contents\s*\[([^\]]*)\]", seg)
        if arr:
            refs.append([int(x) for x in re.findall(rb"(\d+)\s+0\s+R", arr.group(1))])
            continue
        one = re.search(rb"/Contents\s+(\d+)\s+0\s+R", seg)
        refs.append([int(one.group(1))] if one else [])
    out = []
    for page_refs in refs:
        buf = []
        for num in page_refs:
            data = _stream_body(raw, num, offsets)
            if data and (b"Tj" in data or b"TJ" in data):
                buf.append(_content_text(data))
        out.append("\n".join(x for x in buf if x.strip()))
    return out, len(refs)


def extract(path):
    """返回 (text, stats)。有页树可走时按页拼接（用 \\f 分页），否则退回整篇拼接。"""
    with open(path, "rb") as fh:
        raw = fh.read()
    chunks, total, seen = [], 0, set()
    for data in _streams(raw):
        total += 1
        if not data or (b"Tj" not in data and b"TJ" not in data):
            continue
        t = _content_text(data)
        if not t.strip():
            continue
        h = hash(t)
        if h in seen:
            continue
        seen.add(h)
        chunks.append(t)

    paged = False
    text = "\n".join(chunks).strip()
    try:
        pages_text, pages = page_texts(path)
    except Exception:
        pages_text, pages = [], 1
    with_text = [x for x in pages_text if x.strip()]
    # 有一页是整页插图（没有文本流）也照样分页：空页留空，页码序列才不会错位
    if pages > 1 and with_text:
        text = "\n\f".join(pages_text).strip()
        paged = True
        chunks = with_text

    stats = {"streams": total, "text_streams": len(chunks), "pages": max(1, pages),
             "chars": len(text), "chars_per_page": round(len(text) / max(1, pages)),
             "paged": paged}
    ok, why = _plausible(text)
    if ok and stats["chars_per_page"] > 9000:
        ok, why = False, "chars_per_page=%d" % stats["chars_per_page"]
    stats["usable"] = ok
    stats["reason"] = why
    return (text if ok else ""), stats
