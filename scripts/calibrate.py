"""在标注集上扫描阈值，输出"阈值—判定一致率"表。

注意：标注集不大（tests/gold.json 7 组 72 条），结论只能用于排除明显错误的阈值，
不能当作真实评测指标；正式案例由平台提供，白板由平台生成。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import segments
import retrieve
import claims as claimmod


def load_gold(path, setname=""):
    """读 JSONL（每行一条）或 tests/gold.json（{set: [rows]} / [rows]）。"""
    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()
    try:
        obj = json.loads(raw)
    except ValueError:
        return [json.loads(l) for l in raw.splitlines() if l.strip()]
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        if setname:
            return list(obj.get(setname) or [])
        if len(obj) == 1:
            return list(next(iter(obj.values())))
        rows = []
        for v in obj.values():
            rows.extend(v)
        return rows
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", required=True)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--set", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    spans = segments.make_spans(segments.segment(segments.load_text(a.text)))
    gold = load_gold(a.gold, a.set)
    ranked = []
    for g in gold:
        rows, _ = retrieve.rank(g["text"], spans, topk=3)
        ranked.append(rows)

    print("%-8s %-8s %-8s %-8s %-8s" % ("tau_hi", "tau_lo", "acc", "prec", "rec"))
    best = None
    for hi in [round(0.30 + 0.02 * i, 2) for i in range(10)]:
        for lo in [0.12, 0.16, 0.20, 0.24]:
            tp = fp = fn = tn = 0
            for g, rows in zip(gold, ranked):
                v = claimmod.judge(g["text"], rows, {"high": hi, "low": lo})
                pred = v["status"] == "supported"
                truth = g["expect"] == "supported"
                tp += pred and truth
                fp += pred and not truth
                fn += (not pred) and truth
                tn += (not pred) and (not truth)
            acc = (tp + tn) / len(gold)
            prec = tp / (tp + fp) if tp + fp else 0.0
            rec = tp / (tp + fn) if tp + fn else 0.0
            if best is None or acc > best[2]:
                best = (hi, lo, acc, prec, rec)
            print("%-8.2f %-8.2f %-8.2f %-8.2f %-8.2f" % (hi, lo, acc, prec, rec))
    print("\nbest: tau_hi=%.2f tau_lo=%.2f acc=%.2f prec=%.2f rec=%.2f" % best)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump({"n": len(gold), "best": {"tau_high": best[0], "tau_low": best[1],
                                                "acc": best[2], "precision": best[3],
                                                "recall": best[4]}}, fh, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
