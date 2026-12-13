"""自检：跑两种模式，检查结构不变量。

不评价科研质量，只保证"每次运行都产出可解析、可追责的结果"。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import segments
import run as runner

STATUSES = {"supported", "weak_support", "numeric_mismatch", "unit_mismatch", "entity_mismatch",
            "direction_conflict", "polarity_conflict", "insufficient"}
FIXTURE = os.path.join(HERE, "fixtures", "attention.txt")
GOLD = os.path.join(HERE, "gold-attention.jsonl")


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

    gold = [json.loads(l) for l in open(GOLD, encoding="utf-8") if l.strip()]
    ext_claims = [g["text"] for g in gold]
    asg = runner.build_record("smoke", {"id": "arxiv:1706.03762", "title": "Attention"}, blocks, spans,
                              0, {"high": 0.38, "low": 0.20}, mode="assign", external=ext_claims)
    check([asg], "assign", failures)
    preds = {c["text"]: c["status"] for c in asg["claims"]}
    tp = sum(1 for g in gold if g["expect"] == "supported" and preds.get(g["text"]) == "supported")
    fp = sum(1 for g in gold if g["expect"] != "supported" and preds.get(g["text"]) == "supported")
    fn = sum(1 for g in gold if g["expect"] == "supported" and preds.get(g["text"]) != "supported")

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
