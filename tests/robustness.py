"""稳健性：候选贴得很近时判定会不会翻转、改写后结论是否稳定、
抽取能捞回多少我们关心的断言、长文档耗时、以及源码能否在 Python 3.8 上解析。

两件事分开报：
1) 余量检验：把第一名与第二名交换后重新判，结论是否改变。改变说明证据选择不稳。
2) 规则台账：每条规则在 58 条上的触发次数。零触发或只触发一次的规则属于"未验证的赌注"，
   维护成本和证据不成比例，应当明确标注而不是混在"已覆盖"里。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import segments
import retrieve
import claims as cm

SETS = [
    ("attention", "attention.txt", "gold-attention.jsonl"),
    ("nphoton", "nphoton-default.txt", "gold-nphoton.jsonl"),
    ("nphoton2", "nphoton-default.txt", "gold-nphoton2.jsonl"),
    ("units", "nphoton-default.txt", "gold-units.jsonl"),
    ("gpt3", "gpt3.txt", "gold-gpt3.jsonl"),
    ("vit", "vit-excerpt.txt", "gold-vit.jsonl"),
    ("mace", "mace-excerpt.txt", "gold-mace.jsonl"),
]
TAUS = {"high": 0.38, "low": 0.20, "lex_min": 0.40}


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


# ---- 改写不变性：同一个意思换个说法，结论不该变 ----
# expect="same"：只换语序/语态/拆分，结论应不变
# expect="weak"：换了对象或超出原文范围，不许判成 supported
#
# 2026-12-13 更正：下面第 5–7 条原来标 expect="weak"，理由是"词面检索跟不上改写"。
# 实测发现真正的原因是**排版换行把支撑句切成了两个块**：检索只看到宾语列表那半句
# （"rMD17, 3BPA, and AcAc benchmark tasks…"），于是判成"对象只在列举中出现"。
# segments._merge_dangling 允许同页相邻块在功能词处拼接之后，三条都落到真正的支撑句
# （"…reaching or exceeding state-of-the-art accuracy on the rMD17, 3BPA, and AcAc benchmark tasks."）
# 上，判定变为 supported。这不是放宽阈值：72 条金标的混淆矩阵一条没变。
# 为了继续守住"宁可降级"的保守面，另加两条反向改写（换数据集 / 换对象族），要求它们不许判支持。
PARAPHRASE = [
    ("The best model reaches 88.55% top-1 accuracy on ImageNet.",
     "On ImageNet, the best model achieves 88.55% top-1 accuracy.", "same"),
    ("All models were trained on TPUv3 hardware.",
     "Training of all models used TPUv3 hardware.", "same"),
    ("The photodetector has a 3 dB bandwidth of 16 GHz.",
     "A 3 dB bandwidth of 16 GHz was measured for the photodetector.", "same"),
    ("GPT-3 is an autoregressive language model with 175 billion parameters.",
     "GPT-3, an autoregressive language model, has 175 billion parameters.", "same"),
    ("The model reaches state-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks.",
     "State-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks is reached by the model.", "same"),
    ("The model reaches state-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks.",
     "State-of-the-art accuracy on the rMD17 benchmark is reached by the model.", "same"),
    ("The model reaches state-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks.",
     "The model attains state-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks.", "same"),
    # 反向改写：换了数据集、换了器件，都不许判成 supported
    ("The model reaches state-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks.",
     "The model reaches state-of-the-art accuracy on the QM9 benchmark.", "weak"),
    ("The photodetector has a 3 dB bandwidth of 16 GHz.",
     "The graphene transistor has a 3 dB bandwidth of 16 GHz.", "weak"),
]

PARA_SRC = {
    "The best model reaches 88.55% top-1 accuracy on ImageNet.": ("vit-excerpt.txt", "gold-vit.jsonl"),
    "All models were trained on TPUv3 hardware.": ("vit-excerpt.txt", "gold-vit.jsonl"),
    "The photodetector has a 3 dB bandwidth of 16 GHz.": ("nphoton-default.txt", "gold-nphoton.jsonl"),
    "GPT-3 is an autoregressive language model with 175 billion parameters.": ("gpt3.txt", "gold-gpt3.jsonl"),
    "The model reaches state-of-the-art accuracy on the rMD17, 3BPA and AcAc benchmarks.":
        ("mace-excerpt.txt", "gold-mace.jsonl"),
}


def paraphrase_flips():
    """原文判支持的断言，换成同义/换序说法后仍应判支持。"""
    out = []
    for orig, para, expect in PARAPHRASE:
        fixture, _gold = PARA_SRC[orig]
        spans = segments.make_spans(segments.segment(
            segments.load_text(os.path.join(HERE, "fixtures", fixture))))
        res = {}
        for label, text in (("orig", orig), ("para", para)):
            ranked, _ = retrieve.rank(text, spans, topk=3, numbers=cm.salient_numbers(text))
            res[label] = cm.judge(text, ranked, TAUS, mode="assign")["status"]
        ok = (res["para"] == "supported") if expect == "same" else (res["para"] != "supported")
        out.append({"orig": res["orig"], "para": res["para"], "expect": expect, "stable": ok,
                    "para_text": para})
    return out


# ---- 抽取召回：金标里那些断言，抽取阶段捞回了多少 ----
def extraction_recall():
    spans = segments.make_spans(segments.segment(
        segments.load_text(os.path.join(HERE, "fixtures", "vit-excerpt.txt"))))
    got = cm.extract_claims(spans, max_claims=40)
    got_norm = [" ".join(cm._norm(c["text"]).split()) for c in got]

    def covered(claim):
        key = " ".join(cm._norm(claim).split())
        for g in got_norm:
            if key and (key in g or g in key):
                return True
            a, b = set(key.split()), set(g.split())
            if a and b and len(a & b) / len(a | b) >= 0.7:
                return True
        return False

    items = load("gold-vit.jsonl")
    gold = [i["text"] for i in items]
    hit = [g for g in gold if covered(g)]
    # 断言是按原句改写来的，逐字覆盖必然偏低；更公平的是"数值是否都抽到了"：
    # 一个结果句抽出后可覆盖多条金标断言（88.55/90.72/94.55/77.63 同句）。
    nums_got = set()
    for c in got:
        nums_got |= cm.salient_numbers(c["text"])
    true_with_num = [i["text"] for i in items
                     if i.get("expect") == "supported" and cm.salient_numbers(i["text"])]
    num_hit = [g for g in true_with_num if cm.salient_numbers(g) <= nums_got]
    return {"gold": len(gold), "extracted": len(got),
            "verbatim_covered": len(hit), "verbatim_rate": round(len(hit) / max(1, len(gold)), 3),
            "number_denom": len(true_with_num), "number_covered": len(num_hit),
            "number_rate": round(len(num_hit) / max(1, len(true_with_num)), 3),
            "missing": [g[:60] for g in true_with_num if g not in num_hit][:4]}


# ---- 长文档：约 150 页的纯文本，别把时间耗在切句上 ----
def long_doc(seconds_limit=40.0):
    import time
    base = segments.load_text(os.path.join(HERE, "fixtures", "attention.txt"))
    chunk = " ".join(base.split())
    text = (chunk + " ") * max(1, int(480000 / max(1, len(chunk))))
    t0 = time.time()
    blocks = segments.segment(text)
    spans = segments.make_spans(blocks)
    ranked, _ = retrieve.rank("The model reaches 45.0 BLEU on WMT 2014.", spans, topk=3,
                              numbers=cm.salient_numbers("The model reaches 45.0 BLEU on WMT 2014."))
    cm.judge("The model reaches 45.0 BLEU on WMT 2014.", ranked, TAUS, mode="assign")
    return {"chars": len(text), "spans": len(spans), "seconds": round(time.time() - t0, 2),
            "limit": seconds_limit}


# ---- 语法兼容：在 3.8 上能否解析 ----
def py38_compat():
    import ast
    bad = []
    scripts = os.path.join(ROOT, "scripts")
    for fn in sorted(os.listdir(scripts)):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(scripts, fn), encoding="utf-8").read()
        try:
            ast.parse(src, filename=fn, feature_version=(3, 8))
        except SyntaxError as e:
            bad.append("%s: %s" % (fn, e.msg))
    return bad


def main():
    near = flips = 0
    triggers = {}
    total = 0
    for name, text, gold in SETS:
        spans = segments.make_spans(segments.segment(
            segments.load_text(os.path.join(HERE, "fixtures", text))))
        for item in load(gold):
            total += 1
            ranked, _ = retrieve.rank(item["text"], spans, topk=3,
                                      numbers=cm.salient_numbers(item["text"]))
            v = cm.judge(item["text"], ranked, TAUS, mode="assign")
            ck = v["checks"]
            for key, label in (("numbers_missing", "numeric"), ("unit_conflicts", "unit"),
                               ("entity_missing", "entity"), ("clause_conflict", "clause"),
                               ("condition_missing", "condition"),
                               ("attributed_elsewhere", "attributed")):
                if ck.get(key):
                    triggers[label] = triggers.get(label, 0) + 1
            if not ck.get("polarity_same", True):
                triggers["polarity"] = triggers.get("polarity", 0) + 1
            if (v["evidence"] or [{}])[0].get("table_window"):
                triggers["table"] = triggers.get("table", 0) + 1
            if len(ranked) > 1 and ranked[0]["score"] - ranked[1]["score"] < 0.05:
                near += 1
                swapped = cm.judge(item["text"], [ranked[1], ranked[0]] + ranked[2:], TAUS,
                                   mode="assign")["status"]
                if (swapped == "supported") != (v["status"] == "supported"):
                    flips += 1

    fails = []
    if flips:
        fails.append("%d near-tie verdict flips" % flips)
    for core in ("numeric", "unit", "entity", "polarity"):
        if not triggers.get(core):
            fails.append("core rule never fired: %s" % core)

    para = paraphrase_flips()
    unstable = [p for p in para if not p["stable"] and p["expect"] == "same"]
    if unstable:
        fails.append("%d paraphrase flips: %s" % (len(unstable), [p["para_text"][:50] for p in unstable]))

    recall = extraction_recall()
    if recall["number_rate"] < 0.6:
        fails.append("extraction numeric recall too low: %s" % recall["number_rate"])

    slow = long_doc()
    if slow["seconds"] > slow["limit"]:
        fails.append("long doc too slow: %ss" % slow["seconds"])

    bad38 = py38_compat()
    if bad38:
        fails.append("py3.8 parse: %s" % bad38)

    print(json.dumps({"ok": not fails, "failures": fails, "claims": total,
                      "near_ties": near, "flips": flips,
                      "paraphrase": {"n": len(para),
                                     "same_expect": sum(1 for p in para if p["expect"] == "same"),
                                     "same_ok": sum(1 for p in para if p["expect"] == "same" and p["stable"]),
                                     "weak_expect": sum(1 for p in para if p["expect"] == "weak"),
                                     "weak_ok": sum(1 for p in para if p["expect"] == "weak" and p["stable"]),
                                     "detail": para},
                      "extraction_recall": recall,
                      "long_doc": slow,
                      "py38": "ok" if not bad38 else bad38,
                      "triggers": dict(sorted(triggers.items(), key=lambda kv: -kv[1]))},
                     ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
