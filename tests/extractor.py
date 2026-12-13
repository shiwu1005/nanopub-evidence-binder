"""文本抽取的三层顺序：pdftotext → 内置解析 → 明确报错。

这里用一个手写的最小 PDF 当夹具（不随包分发真实论文），检验：
1. 内置解析能从内容流里取出文本，并且词是分开的；
2. poppler 不可用时，read_text_with_source 落到 builtin 而不是直接抛错；
3. 内置解析对噪声文本会拒用（返回空 + reason），不会把矢量垃圾当正文。
"""
import json
import os
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import caseio
import pdffallback
import segments


def make_pdf(stream_body, compress=False):
    data = stream_body.encode("latin-1")
    if compress:
        data = zlib.compress(data)
    obj = (b"<< /Length %d >>\nstream\n" % len(data)) + data + b"\nendstream"
    parts = [
        b"%PDF-1.4\n",
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n",
        b"4 0 obj\n" + obj + b"\nendobj\n",
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n",
    ]
    return b"".join(parts)


CONTENT = ("BT /F1 12 Tf 72 720 Td "
           "[(The)-250(model)-250(reaches)-250(88.55)-250(percent)-250(on)-250(ImageNet.)]TJ "
           "ET")


def main():
    fails = []
    tmp = os.path.join(HERE, "_tmp_extract.pdf")
    with open(tmp, "wb") as fh:
        fh.write(make_pdf(CONTENT))

    text, stats = pdffallback.extract(tmp)
    if "88.55 percent" not in text:
        fails.append("builtin lost the sentence: %r" % text[:80])
    if not stats.get("usable"):
        fails.append("builtin marked usable=False on clean text: %s" % stats)
    if "The model reaches" not in text.replace("\n", " "):
        fails.append("words not separated: %r" % text[:80])

    # 压缩流（FlateDecode）同样要能解
    with open(tmp, "wb") as fh:
        fh.write(make_pdf(CONTENT, compress=True))
    text2, _ = pdffallback.extract(tmp)
    if "88.55" not in text2:
        fails.append("flate stream not decompressed")

    # 某页是整页插图（没有文本流）时，页码不能整体退回 null
    saved_pages = pdffallback.page_texts
    pdffallback.page_texts = lambda path: (["Page one says 88.55 percent.", "", "Page three says 12 layers."], 3)
    try:
        text3, stats3 = pdffallback.extract(tmp)
        if not stats3.get("paged"):
            fails.append("paged=False when a page has no text stream")
        if text3.count("\f") != 2:
            fails.append("page markers lost with empty page: %d" % text3.count("\f"))
        pages = [b.get("page") for b in segments.segment(text3)]
        if pages != [1, 3]:
            fails.append("empty page shifted numbering: %s" % pages)
    finally:
        pdffallback.page_texts = saved_pages

    # poppler 缺失时应当落到 builtin
    saved = caseio._find_poppler
    caseio._find_poppler = lambda name: None
    try:
        got, src = caseio.read_text_with_source(tmp)
        if not src.startswith("builtin"):
            fails.append("did not fall back to builtin: %s" % src)
        if "88.55" not in got:
            fails.append("fallback text lost the number")
    except RuntimeError as e:
        fails.append("fallback raised instead of returning: %s" % e)
    finally:
        caseio._find_poppler = saved

    # 一行多作者（ICLR/Google 版式）必须抽全；机构行不能被当人名
    iclr = ["A N I MAGE IS W ORTH 16 X 16 W ORDS :",
            "Alexey Dosovitskiy\u2217,\u2020 , Lucas Beyer\u2217 , Alexander Kolesnikov\u2217 , Dirk Weissenborn\u2217",
            "Xiaohua Zhai\u2217 , Thomas Unterthiner, Mostafa Dehghani, Matthias Minderer,",
            "Georg Heigold, Sylvain Gelly, Jakob Uszkoreit, Neil Houlsby\u2217,\u2020",
            "\u2217", "equal technical contribution", "Google Research, Brain Team",
            "{adosovitskiy, neilhoulsby}@google.com", "A BSTRACT"]
    got = caseio._authors_multi(iclr)
    if len(got) != 12:
        fails.append("multi-author line parse got %d names (want 12): %s" % (len(got), got))
    if any("Google" in g or "Research" in g for g in got):
        fails.append("institution leaked into authors: %s" % got)
    if caseio._authors_multi(["ENS Paris-Saclay, Universit\u00e9 Paris-Saclay"]):
        fails.append("institution-only line accepted as authors")

    # 跨列合并表头：表头只写一次，数值落在被覆盖的列里才算绑定
    import tables as tabmod
    def _w(t, x, x1, y):
        return {"w": t, "x": x, "x1": x1, "y": y, "h": 8.0}
    tbl = [_w("Model", 60, 90, 100), _w("ViT-L/16", 150, 300, 100), _w("ViT-H/14", 310, 420, 100),
           _w("ViT-B", 60, 90, 120), _w("12", 150, 160, 120), _w("85.3", 200, 215, 120),
           _w("76.1", 250, 265, 120), _w("88.55", 320, 340, 120), _w("84.2", 380, 395, 120)]
    merged = dict((lbl, cov) for lbl, cov in tabmod.merged_headers(tbl))
    if "ViT-L/16" not in merged:
        fails.append("merged header not detected: %s" % merged)
    kind, _ = tabmod.bind(tbl, "ViT-L/16", "85.3")
    if kind != "merged":
        fails.append("number inside covered column not bound (got %s)" % kind)
    kind2, _ = tabmod.bind(tbl, "ViT-L/16", "88.55")
    if kind2 is not None:
        fails.append("number outside covered column wrongly bound (%s)" % kind2)

    # 跨页续行：表头在第 1 页，数据行续到第 2 页，靠列中心对齐绑定
    head = [_w("Model", 60, 90, 100), _w("ViT-L/16", 150, 200, 100), _w("ViT-H/14", 210, 260, 100),
            _w("Params", 265, 300, 100),
            _w("ViT-B", 60, 90, 120), _w("12", 150, 160, 120),
            _w("768", 210, 220, 120), _w("86M", 265, 275, 120)]
    cont = [_w("ViT-L/16", 60, 110, 300), _w("85.3", 205, 220, 300),
            _w("ResNet", 60, 110, 320), _w("76.1", 265, 280, 320)]
    kind3, _ = tabmod.bind_pages([head, cont], "ViT-H/14", "85.3")
    if kind3 != "continued":
        fails.append("cross-page continuation not bound: %s" % kind3)
    kind4, _ = tabmod.bind_pages([head, cont], "ViT-H/14", "12")
    if kind4 is not None:
        fails.append("cross-page bound a value already on the header page (%s)" % kind4)

    # 噪声文本必须被拒用
    noisy = "".join(chr(i % 40) for i in range(4000))
    ok, why = pdffallback._plausible(noisy)
    if ok:
        fails.append("noise accepted as text: %s" % why)

    os.remove(tmp)
    print(json.dumps({"ok": not fails, "failures": fails}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
