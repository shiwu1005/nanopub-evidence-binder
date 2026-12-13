"""先浏览再量字号：候选筛选与文献区截断的纯函数测试（不需要真实 PDF）。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import fonts
import segments

TEXT = "\f".join([
    "LETTERS\nNATURE PHOTONICS\nABSTRACT\nWe show that a pure transformer works well on images.\n" + "body " * 60,
    "LETTERS\nNATURE PHOTONICS\n−60 V\n10 Gbit s−1\n1 INTRODUCTION\nThe Transformer is the standard.\n" + "body " * 60,
    "LETTERS\nNATURE PHOTONICS\n2 METHOD\nWe split the image into patches.\n" + "body " * 60,
    "LETTERS\nNATURE PHOTONICS\nREFERENCES\nSmith, J. et al. Nature 4, 297 (2010).\nDoe, A. et al. Science 3, 1 (2011).\n",
    "APPENDIX\nA DETAILS\nExtra material.\n" + "body " * 30,
])


def main():
    fails = []
    cands = fonts.candidates(TEXT)
    lines = [l for _p, l in cands]
    for want in ("ABSTRACT", "1 INTRODUCTION", "2 METHOD", "REFERENCES", "APPENDIX"):
        if want not in lines:
            fails.append("candidate missing: %s" % want)

    kept = [l for _p, l in fonts._drop_noise(cands)]
    if any(l == "LETTERS" for l in kept):
        fails.append("running header not dropped")
    if any(l.startswith("−60 V") or l.startswith("10 Gbit") for l in kept):
        fails.append("axis label not dropped")
    if "ABSTRACT" not in kept:
        fails.append("real heading dropped with noise")

    text, info = fonts.cut_references(TEXT, [{"page": 4, "line": "REFERENCES"},
                                              {"page": 5, "line": "APPENDIX"}])
    if "Smith, J." in text:
        fails.append("references not cut")
    if "Extra material" not in text:
        fails.append("appendix dropped unexpectedly")
    if not info or not info.get("kept_appendix"):
        fails.append("cut info wrong: %s" % info)

    # 分页符必须变成页码：splitlines() 会把 \f 当换行吃掉，页码全变 None
    paged = ("Page one body text with 45.0 BLEU and enough words to keep the block.\n"
             "\fPage two body text with 28.4 BLEU and enough words to keep the block.\n")
    spans = segments.make_spans(segments.segment(paged))
    pages = [s["page"] for s in spans]
    if 1 not in pages or 2 not in pages:
        fails.append("form feed did not yield page numbers: %s" % pages)

    print(json.dumps({"ok": not fails, "failures": fails, "candidates": len(cands)},
                     ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
