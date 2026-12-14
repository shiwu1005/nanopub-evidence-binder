"""无方法基线：只按词面重合判"有没有证据"。

用途：给"使用增益"提供可复现的对照——同一个读取器、同一组 72 条标注，
把本技能的七项检查全部关掉，只留"最佳词面重合 ≥ 阈值即判支持"。
它模拟的是不用技能、直接让模型看原文猜支持关系时能达到的水平。

用法：python scripts/baseline.py            # 打印逐集与合计
      python scripts/baseline.py --json     # 机器可读
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import segments

TESTS = os.path.join(ROOT, "tests")
SETS = [
    ("attention", "attention.txt"),
    ("nphoton", "nphoton-default.txt"),
    ("nphoton2", "nphoton-default.txt"),
    ("units", "nphoton-default.txt"),
    ("gpt3", "gpt3.txt"),
    ("vit", "vit-excerpt.txt"),
    ("mace", "mace-excerpt.txt"),
]
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]*")
THRESHOLD = 0.5


def tokens(text):
    return {t.lower() for t in TOKEN.findall(text) if len(t) > 1}


def best_overlap(claim, spans):
    """最佳词面重合：断言词集与候选片段词集的重合比例（不做单位/极性/条件判断）。"""
    want = tokens(claim)
    if not want:
        return 0.0
    best = 0.0
    for span in spans:
        got = tokens(span["text"] if isinstance(span, dict) else span)
        if not got:
            continue
        overlap = len(want & got) / float(len(want))
        if overlap > best:
            best = overlap
    return best


def run():
    total = [0, 0, 0, 0]
    per_set = []
    for name, fixture in SETS:
        rows = segments.load_gold(TESTS, name)
        spans = segments.make_spans(segments.segment(
            segments.load_text(os.path.join(TESTS, "fixtures", fixture))))
        tp = fp = fn = tn = 0
        for row in rows:
            want = row["expect"] == "supported"
            got = best_overlap(row["text"], spans) >= THRESHOLD
            if want and got:
                tp += 1
            elif (not want) and got:
                fp += 1
            elif want and not got:
                fn += 1
            else:
                tn += 1
        total = [a + b for a, b in zip(total, [tp, fp, fn, tn])]
        p = round(tp / (tp + fp), 3) if tp + fp else 0.0
        r = round(tp / (tp + fn), 3) if tp + fn else 0.0
        per_set.append({"set": name, "n": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                        "precision": p, "recall": r,
                        "accuracy": round((tp + tn) / len(rows), 3) if rows else 0.0})
    tp, fp, fn, tn = total
    overall = {
        "n": sum(total), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0,
        "recall": round(tp / (tp + fn), 3) if tp + fn else 0.0,
        "accuracy": round((tp + tn) / sum(total), 3) if sum(total) else 0.0,
        "threshold": THRESHOLD,
        "note": "无七项检查、无单位/极性/条件判断，只按词面重合阈值判支持。",
    }
    return {"sets": per_set, "overall": overall}


def main():
    result = run()
    if "--json" in sys.argv:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    for row in result["sets"]:
        print("%-10s n=%-3d P=%.3f R=%.3f Acc=%.3f" % (
            row["set"], row["n"], row["precision"], row["recall"], row["accuracy"]))
    o = result["overall"]
    print("合计       n=%-3d P=%.3f R=%.3f Acc=%.3f" % (o["n"], o["precision"], o["recall"], o["accuracy"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
