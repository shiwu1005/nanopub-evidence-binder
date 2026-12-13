"""消融测评：关掉某一项检查，看指标掉多少。用来回答"这些规则到底有没有用"。

做法是运行时替换函数，不改动生产代码。每项单独关，互不影响。
"""
import importlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

SETS = [
    ("attention", "attention.txt", "gold-attention.jsonl"),
    ("nphoton", "nphoton-default.txt", "gold-nphoton.jsonl"),
    ("nphoton2", "nphoton-default.txt", "gold-nphoton2.jsonl"),
    ("units", "nphoton-default.txt", "gold-units.jsonl"),
    ("gpt3", "gpt3.txt", "gold-gpt3.jsonl"),
    ("vit", "vit-excerpt.txt", "gold-vit.jsonl"),
    ("mace", "mace-excerpt.txt", "gold-mace.jsonl"),
]


def run_eval():
    """跑一遍六组标注，返回 (tp, fp, fn, tn) 与逐条状态。"""
    import segments
    import claims as cm
    total = [0, 0, 0, 0]
    detail = []
    for name, text, gold in SETS:
        spans = segments.make_spans(segments.segment(
            segments.load_text(os.path.join(HERE, "fixtures", text))))
        with open(os.path.join(HERE, gold), encoding="utf-8") as fh:
            items = [json.loads(l) for l in fh if l.strip()]
        for it in items:
            v = cm.judge(it["text"], cm.retrieve_rank(it["text"], spans) if hasattr(cm, "retrieve_rank") else None, None) \
                if False else None
    return total, detail


def score():
    """直接用 build_record，保证与线上同一路径。"""
    import segments
    import run as runner
    import claims as cm
    total = [0, 0, 0, 0]
    bad = []
    for name, text, gold in SETS:
        spans = segments.make_spans(segments.segment(
            segments.load_text(os.path.join(HERE, "fixtures", text))))
        with open(os.path.join(HERE, gold), encoding="utf-8") as fh:
            rows = [json.loads(l) for l in fh if l.strip()]
        rec = runner.build_record("x", {"id": "x"}, [], spans, 0,
                                  {"high": 0.38, "low": 0.20, "lex_min": 0.40},
                                  mode="assign", external=[r["text"] for r in rows])
        for want, claim in zip(rows, rec["claims"]):
            w = want["expect"] == "supported"
            got = claim["status"] == "supported"
            total[0 if (w and got) else 1 if (not w and got) else 2 if (w and not got) else 3] += 1
            if w != got:
                bad.append({"set": name, "text": claim["text"][:60],
                            "status": claim["status"], "expect": want["expect"]})
    tp, fp, fn, tn = total
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0,
            "recall": round(tp / (tp + fn), 3) if tp + fn else 0.0,
            "acc": round((tp + tn) / sum(total), 3)}, bad


def main():
    import claims as cm
    keep = {}
    results = {}

    full, bad = score()
    results["full"] = {"metrics": full, "misses": bad}

    def ablate(name, patches):
        saved = [(obj, attr, getattr(obj, attr)) for obj, attr, _ in patches]
        try:
            for obj, attr, fn in patches:
                setattr(obj, attr, fn)
            m, bad = score()
            results[name] = {"metrics": m, "misses": bad}
        finally:
            for obj, attr, val in saved:
                setattr(obj, attr, val)

    ablate("no_numeric", [(cm, "salient_numbers", lambda t: set())])
    ablate("no_unit_conversion", [(cm.units, "check", lambda a, b: ([], set(), False))])
    ablate("no_entity", [(cm, "entity_conflicts", lambda a, b: []),
                         (cm, "family_conflict", lambda a, b: None),
                         (cm, "entity_listed_only", lambda a, b: False)])
    ablate("no_clause", [(cm, "clause_conflict", lambda a, b: None)])
    ablate("no_condition", [(cm, "condition_missing", lambda a, b: None)])
    ablate("no_polarity", [(cm, "negated", lambda t: False)])
    # 不再做 no_attribution：attributed_elsewhere 不参与判定，只用来提问，
    # 拿它做消融必然 0 变化，属于自欺的指标（见 RULES §5.40）

    base = results["full"]["metrics"]
    for name, r in results.items():
        m = r["metrics"]
        r["delta"] = {"precision": round(m["precision"] - base["precision"], 3),
                      "recall": round(m["recall"] - base["recall"], 3),
                      "acc": round(m["acc"] - base["acc"], 3)}
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
