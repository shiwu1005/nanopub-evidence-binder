"""在一组标注文件上跑 assign 模式，输出逐集与合计的混淆矩阵。

用法：python tests/evaluate.py
标注文件每行 {"text": ..., "expect": "supported"|"not_supported"}。
只做规则判定的准确性评估，不评价检索排序质量，也不替代平台评测。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import segments
import run as runner

SETS = [
    ("arXiv:1706.03762", "fixtures/attention.txt", "gold-attention.jsonl"),
    ("Nature Photonics 10.1038/nphoton.2010.40", "fixtures/nphoton-default.txt", "gold-nphoton.jsonl"),
    ("Nature Photonics 补充 10 条（独立标注）", "fixtures/nphoton-default.txt", "gold-nphoton2.jsonl"),
    ("Nature Photonics 单位换算 12 条", "fixtures/nphoton-default.txt", "gold-units.jsonl"),
    ("arXiv:2005.14165 (held-out)", "fixtures/gpt3.txt", "gold-gpt3.jsonl"),
    ("ViT 摘录 arXiv:2010.11929（外部论文）", "fixtures/vit-excerpt.txt", "gold-vit.jsonl"),
    ("MACE 摘录 arXiv:2206.07697（化学/材料）", "fixtures/mace-excerpt.txt", "gold-mace.jsonl"),
]


def evaluate(text_path, gold_path):
    spans = segments.make_spans(segments.segment(segments.load_text(text_path)))
    gold = [json.loads(l) for l in open(gold_path, encoding="utf-8") if l.strip()]
    rec = runner.build_record("eval", {"id": "x", "title": ""}, [], spans,
                             0, {"high": 0.38, "low": 0.20, "lex_min": 0.40}, mode="assign",
                             external=[g["text"] for g in gold])
    preds = [c for c in rec["claims"]]
    rows = []
    for g, p in zip(gold, preds):
        want = g["expect"] == "supported"
        got = p["status"] == "supported"
        rows.append((want, got, p["status"], g["text"]))
    tp = sum(1 for w, g_, _, _ in rows if w and g_)
    fp = sum(1 for w, g_, _, _ in rows if (not w) and g_)
    fn = sum(1 for w, g_, _, _ in rows if w and not g_)
    tn = sum(1 for w, g_, _, _ in rows if (not w) and (not g_))
    return rows, (tp, fp, fn, tn)


def wilson(k, n, z=1.96):
    """二项比例的 Wilson 区间：小样本下比正态近似靠谱（0 假阳时也能给出上界）。"""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def out_dir():
    """自检产物写系统临时目录：提交包只放技能本体，50 个文件是硬上限。

    NANOPUB_TEST_OUT 可指定目录；否则用 <tmp>/nanopub-tests。
    """
    import tempfile
    d = os.environ.get("NANOPUB_TEST_OUT") or os.path.join(tempfile.gettempdir(), "nanopub-tests")
    os.makedirs(d, exist_ok=True)
    return d


def main():
    total = [0, 0, 0, 0]
    out = []
    for name, text, gold in SETS:
        rows, cm = evaluate(os.path.join(HERE, text), os.path.join(HERE, gold))
        total = [a + b for a, b in zip(total, cm)]
        out.append({"set": name, "n": len(rows), "tp": cm[0], "fp": cm[1], "fn": cm[2], "tn": cm[3],
                    "rows": [{"expect": "supported" if w else "not_supported", "status": s,
                              "text": t} for w, g_, s, t in rows]})
        print("%-42s n=%2d  tp=%d fp=%d fn=%d tn=%d" % (name, len(rows), *cm))
    tp, fp, fn, tn = total
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    acc = (tp + tn) / sum(total) if sum(total) else 0.0
    plo, phi = wilson(tp, tp + fp)
    rlo, rhi = wilson(tp, tp + fn)
    print("TOTAL n=%d  tp=%d fp=%d fn=%d tn=%d  precision=%.2f recall=%.2f acc=%.3f" % (
        sum(total), tp, fp, fn, tn, prec, rec, acc))
    print("95%% Wilson: precision [%.2f, %.2f]  recall [%.2f, %.2f]" % (plo, phi, rlo, rhi))
    with open(os.path.join(out_dir(), "evaluation.json"), "w", encoding="utf-8") as fh:
        json.dump({"sets": out, "total": {"n": sum(total), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                                          "precision": round(prec, 3), "recall": round(rec, 3),
                                          "accuracy": round(acc, 3),
                                          "precision_ci": [round(plo, 3), round(phi, 3)],
                                          "recall_ci": [round(rlo, 3), round(rhi, 3)]}},
                  fh, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
