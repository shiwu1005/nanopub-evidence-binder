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

    fails += _back_matter_and_noise_tests()

    os.remove(tmp)
    print(json.dumps({"ok": not fails, "failures": fails}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


def _back_matter_and_noise_tests():
    """文献区/附录的纯文本识别，以及抽取端对图注、目录、表格行的过滤。

    这几条是为两篇没参与开发的 arXiv PDF（Mistral 7B、DPO）补的回归：
    原来附录里的数据集样本、图注、目录行都会被抽成"断言"。
    """
    import claims as claimmod

    fails = []
    body = ("We show that the model reaches 88.55% top-1 accuracy on ImageNet with 12 layers. "
            "The detector works at room temperature and keeps a bandwidth of 16 GHz. ") * 20
    refs = "References\n" + "\n".join(
        "Author%d, B. Title of paper number %d. In Proceedings of the Conference, 20%02d." % (i, i, 10 + i)
        for i in range(8))
    appendix = ("Author Contributions\nAll authors contributed to the experiments.\n"
                "Appendix\n" + "The Civil Rights Movement was a series of social movements in the 1950s. " * 6)
    doc = body + "\n" + refs + "\n" + appendix

    hit = segments.find_references(doc)
    if not hit:
        fails.append("find_references missed a plain References section")
    else:
        if hit["cites"] < 5:
            fails.append("find_references counted %d entries, want >=5" % hit["cites"])
        cut, info = segments.cut_references_text(doc)
        if "In Proceedings of the Conference" in cut:
            fails.append("text-layer cut left reference entries behind")
        if "Civil Rights" not in cut:
            fails.append("text-layer cut dropped the appendix")
        if not info or info["appendix_chars"] < 200:
            fails.append("cut info wrong: %s" % info)
        fp = segments.appendix_fingerprint(doc)
        if fp != "authorcontributions":
            fails.append("appendix fingerprint wrong: %r" % (fp,))
        blocks = segments.segment(cut)
        moved = segments.mark_back_matter(blocks, fp)
        if moved < 1:
            fails.append("back matter not marked (moved=%d)" % moved)
        marked = [b for b in blocks if b.get("back_matter")]
        if marked and "All authors" not in " ".join(b["text"] for b in marked):
            fails.append("back matter started at the wrong block")

    # 分页符数量不能在切文献区时丢失（页码是硬契约）
    paged = "intro text.\n\f" + "body text for page two. " * 40 + "\n\fReferences\n" + \
            "\n".join("Author%d, B. Paper %d. In Proceedings, 20%02d." % (i, i, 10 + i) for i in range(6)) + \
            "\n\fAppendix\n" + "appendix text. " * 40
    cut2, info2 = segments.cut_references_text(paged)
    if info2 and cut2.count("\f") != paged.count("\f"):
        fails.append("page markers changed by cut: %d -> %d" % (paged.count("\f"), cut2.count("\f")))

    # 抽取端：每条过滤都要"关掉就漏"——所以同时给正例（不关就抽得到）与反例（关掉会漏）。
    good = "We show that the model reaches 88.55% top-1 accuracy on ImageNet."
    caption_block = ("Figure 4: Best of N baseline for N = {1, 4, 16, 64, 128}. "
                     "Performance plateaus after roughly 64-128 samples.")
    inner = "Performance plateaus after roughly 64-128 samples."
    numrun = "The win rate was 47 27 13 across the three prompts that we compared in this study of ours."
    soft = "The win rate was 47%, 27% and 13% across the three prompts that we compared in this study of ours."
    toc = ("39 7 Related Work 39 8 Conclusion 40 A Details of Common Crawl Filtering "
           "43 B Details of Model Training Used for All Runs")
    appendix = "The Civil Rights Movement was a series of social movements in the 1950s."

    def run(spans):
        return [c["text"] for c in claimmod.extract_claims(spans, max_claims=10)]

    def span(text, **kw):
        row = {"id": "b1-s01", "text": text, "section": "Experiments"}
        row.update(kw)
        return [row]

    if not any("88.55" in t for t in run(span(good))):
        fails.append("real claim dropped by the new filters")
    # 图注整块不抽，但同一句在正文里照抽
    if any("Performance plateaus" in t for t in run(span(caption_block))):
        fails.append("caption block still extracted: %s" % run(span(caption_block)))
    if not any("Performance plateaus" in t for t in run(span(inner))):
        fails.append("control failed: the same sentence outside a caption is not extracted")
    # 连续数字（表格行指纹）不抽，写成百分比就照抽
    if any("47 27 13" in t for t in run(span(numrun))):
        fails.append("table-row style claim still extracted")
    if not any("47%" in t for t in run(span(soft))):
        fails.append("control failed: percent numbers were filtered as a table row")
    # 目录行不抽
    if any("Related Work" in t for t in run(span(toc))):
        fails.append("table-of-contents line still extracted")
    # 附录块不抽，去掉 back_matter 标记后照抽（证明标记本身是那条闸）
    if any("Civil Rights" in t for t in run(span(appendix, back_matter=True))):
        fails.append("appendix block still extracted")
    if not any("Civil Rights" in t for t in run(span(appendix))):
        fails.append("control failed: appendix text is not extracted even without the flag")
    # 断句残片（小写开头）与致谢/脚注不是科研断言
    lower = "also improving model performance in case of the latter."
    if any("also improving" in t for t in run(span(lower))):
        fails.append("lowercase fragment extracted")
    ack = "Lukasz and Aidan spent countless long days designing parts of the codebase for the community."
    if any("Lukasz" in t for t in run(span(ack))):
        fails.append("acknowledgement sentence extracted")
    return fails


if __name__ == "__main__":
    sys.exit(main())
