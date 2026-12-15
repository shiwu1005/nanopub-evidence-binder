"""自检：跑两种模式，检查结构不变量。

不评价科研质量，只保证"每次运行都产出可解析、可追责的结果"。
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import segments
import claims
import baseline
import units
import run as runner

STATUSES = {"supported", "weak_support", "numeric_mismatch", "unit_mismatch", "entity_mismatch",
            "direction_conflict", "polarity_conflict", "insufficient"}
FIXTURE = os.path.join(HERE, "fixtures", "attention.txt")
GOLD = os.path.join(HERE, "attention")


def baseline_checks(failures):
    """句子基线：同一读取器下，naive_claims 只从原句里取含数字的句子，不产生新文本。"""
    text = io.open(os.path.join(HERE, "fixtures", "vit-excerpt.txt"), encoding="utf-8").read()
    spans = {u["id"]: u for u in segments.make_spans(segments.segment(text))}
    naive = baseline.naive_claims(text)
    if not 1 <= len(naive) <= 20:
        failures.append("baseline: naive_claims count %d" % len(naive))
    for c in naive:
        if not claims.salient_numbers(c["text"]):
            failures.append("baseline: naive claim without number")
        span = spans.get(c.get("span_id"))
        if span and c["text"] not in span["text"]:
            failures.append("baseline: naive claim not verbatim in its span")


def qa_checks(failures):
    """问题式输入回归：用 fixtures 的真实材料验证“找回答句 / 找不到就说 insufficient”。"""
    cases = [
        ("gpt3.txt", "How many parameters does GPT-3 have?", "supported", "175 billion"),
        ("vit-excerpt.txt", "What accuracy does the best model reach on ImageNet?", "supported", "88.55%"),
        ("nphoton-default.txt", "What is the maximum external responsivity?", "supported", "6.1 mA"),
        ("attention.txt", "What BLEU score does the model achieve on WMT 2014 English-to-German translation?",
         "supported", "BLEU score of 28"),
        ("nphoton-default.txt", "What is the 3 dB bandwidth of the device?", "supported", "16 GHz"),
        ("attention.txt", "What is the accuracy on GPT-3?", "insufficient", None),
        ("gpt3.txt", "What is the accuracy on ImageNet?", "insufficient", None),
        ("nphoton-default.txt", "How was the graphene photodetector fabricated?", "insufficient", None),
    ]
    cache = {}
    for fname, question, expect, needle in cases:
        if fname not in cache:
            text = io.open(os.path.join(HERE, "fixtures", fname), encoding="utf-8").read()
            sp = segments.make_spans(segments.segment(text))
            cache[fname] = {u["id"]: u for u in sp}
        spans_by_id = cache[fname]
        qa = claims.answer_question(question, list(spans_by_id.values()))
        found = bool(qa and ((qa.get("cov", 0) >= 0.6 and qa.get("bigram", 0) >= 0.25
                              and qa.get("focus_hit", True))
                             or qa.get("cov", 0) >= 0.9))
        status = "supported" if found else "insufficient"
        if status != expect:
            failures.append("qa: %s -> %s (expected %s, cov=%s bigram=%s)" % (
                question[:40], status, expect, (qa or {}).get("cov"), (qa or {}).get("bigram")))
            continue
        if expect == "supported":
            ans = (qa or {}).get("sentence") or ""
            span = spans_by_id.get((qa or {}).get("span_id"))
            if not ans or not span or ans not in span["text"]:
                failures.append("qa: answer not verbatim in its span: %r" % ans[:60])
            if needle and needle not in ans:
                failures.append("qa: expected %r in answer: %r" % (needle, ans[:80]))


def meta_checks(failures):
    """过宽检测与受控关系词表（2026-12-15 新增字段）。"""
    if not claims.too_broad("All methods always work correctly."):
        failures.append("too_broad: absolute claim without scope not flagged")
    if claims.too_broad("In this study, all five models improved."):
        failures.append("too_broad: scoped claim should not be flagged")
    if claims.relation_type("achieves") != "achieve":
        failures.append("relation_type: achieve")
    if claims.relation_type("can reduce") != "reduce":
        failures.append("relation_type: reduce")
    if claims.relation_type("is") != "property":
        failures.append("relation_type: property")


def units_checks(failures):
    """单位换算单测（原 tests/units_logic.py，合并以节省文件数）。"""
    same = [("16 GHz", "16000 MHz"), ("1.55 um", "1550 nm"), ("6.1 mA/W", "6.1e-3 A/W"),
            ("50 meV", "0.05 eV"), ("6x6 um", "36 um2"), ("3e8 m/s", "3 x 10^8 m/s"),
            ("10 mW/cm2", "100 W/m2"), ("1.5e-3 A", "1.5 mA"), ("1.55 mm", "1.55 um"),
            ("10 Gbit/s", "10000 Mbit/s")]
    diff = [("16 GHz", "16000 kHz"), ("1.5 mA", "1.5 A"), ("60x60 um", "6x6 um"),
            ("0.5 eV", "0.05 eV"), ("100 W/m2", "1 mW/cm2")]

    def eq(a, b):
        qa = [q for q in units.parse(a) if q["dim"]]
        qb = [q for q in units.parse(b) if q["dim"]]
        return bool(qa and qb) and any(units.equivalent(x, y) for x in qa for y in qb)

    for a, b in same:
        if not eq(a, b):
            failures.append("units: should be equal %r vs %r" % (a, b))
    for a, b in diff:
        if eq(a, b):
            failures.append("units: should differ %r vs %r" % (a, b))


def check(records, mode, failures):
    for rec in records:
        claims = rec["claims"]
        if not claims:
            failures.append("%s: 没有抽到断言" % mode)
        for c in claims:
            if c["status"] not in STATUSES:
                failures.append("%s: 非法状态 %s" % (mode, c["status"]))
            if c["status"] != "insufficient" and not c["evidence"]:
                failures.append("%s: %s 缺证据" % (mode, c["claim_id"]))
            for ev in c["evidence"]:
                if not ev.get("span_id") or not ev.get("quote"):
                    failures.append("%s: %s 证据缺锚点或引文" % (mode, c["claim_id"]))
            if not 0 <= c["confidence"] <= 1:
                failures.append("%s: %s 置信度越界" % (mode, c["claim_id"]))


def main():
    failures = []
    text = segments.load_text(FIXTURE)
    blocks = segments.segment(text)
    spans = segments.make_spans(blocks)
    if len(spans) < 10:
        failures.append("span 过少：%d" % len(spans))

    ext = runner.build_record("smoke", {"id": "arxiv:1706.03762", "title": "Attention"}, blocks, spans,
                              10, {"high": 0.38, "low": 0.20}, mode="extract")
    check([ext], "extract", failures)
    if any(c["status"] != "supported" for c in ext["claims"]):
        failures.append("extract 模式出现非 verbatim 断言：%s" % [
            c["claim_id"] for c in ext["claims"] if c["status"] != "supported"])

    gold = segments.load_gold(HERE, "attention")
    ext_claims = [g["text"] for g in gold]
    asg = runner.build_record("smoke", {"id": "arxiv:1706.03762", "title": "Attention"}, blocks, spans,
                              0, {"high": 0.38, "low": 0.20}, mode="assign", external=ext_claims)
    check([asg], "assign", failures)
    preds = {c["text"]: c["status"] for c in asg["claims"]}
    tp = sum(1 for g in gold if g["expect"] == "supported" and preds.get(g["text"]) == "supported")
    fp = sum(1 for g in gold if g["expect"] != "supported" and preds.get(g["text"]) == "supported")
    fn = sum(1 for g in gold if g["expect"] == "supported" and preds.get(g["text"]) != "supported")

    units_checks(failures)
    meta_checks(failures)
    baseline_checks(failures)
    qa_checks(failures)

    # 导出结构
    npub = runner.to_nanopubs(asg)
    for n in npub["nanopubs"]:
        for key in ("assertion", "provenance", "pubinfo", "evidence"):
            if key not in n:
                failures.append("nanopubs 缺字段 %s" % key)

    # 文本归一（原 text_norm.py 的检查，合并进来以节省文件数）
    if segments.normalize_text("a photo-\ndetector") != "a photodetector":
        failures.append("hyphen join")
    if "state-of-the-art" not in segments.normalize_text("state-of-\nthe-art"):
        failures.append("compound hyphen kept")
    if "field" not in segments.normalize_text("the \ufb01eld"):
        failures.append("ligature")

    summary = {
        "ok": not failures,
        "failures": failures,
        "spans": len(spans),
        "extract_claims": len(ext["claims"]),
        "assign_claims": len(asg["claims"]),
        "assign_confusion": {"tp": tp, "fp": fp, "fn": fn, "n": len(gold)},
        "status_counts": {"extract": ext["stats"]["by_status"], "assign": asg["stats"]["by_status"]},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
