"""条件与转述：两个降级/标记规则的单测。

条件：断言自带数值条件（at 2 V bias），证据里是别的条件 → 必须报缺失。
转述：断言是在说别人的工作（et al. / according to） → 必须标记，但不是冲突。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import claims as cm

COND = [
    ("The bandwidth is 16 GHz at 2 V bias.", "The bandwidth is 16 GHz at 1.5 V bias.", True),
    ("The bandwidth is 16 GHz at 1.5 V bias.", "The bandwidth is 16 GHz at 1.5 V bias.", False),
    ("The bandwidth is 16 GHz in air.", "The bandwidth is 16 GHz in air at room temperature.", False),
    ("The bandwidth is 16 GHz at 300 K.", "measured at 300 K, the bandwidth is 16 GHz.", False),
    ("The gain is 3 dB under 5 mW illumination.", "the gain is 3 dB under 1 mW illumination.", True),
]

ATTR = [
    ("Smith et al. reported a 16 GHz bandwidth.", True),
    ("According to Jones, the gain is 3 dB.", True),
    ("The device reaches 16 GHz.", False),
    ("As shown in Fig. 3, the gain is 3 dB.", False),
    ("This was first demonstrated by Lee and co-workers.", True),
]


def main():
    fails = []
    for claim, quote, expect in COND:
        got = cm.condition_missing(claim, quote)
        if bool(got) != expect:
            fails.append("condition %r vs %r → %r" % (claim, quote, got))
    for claim, expect in ATTR:
        if cm.attributed_elsewhere(claim) != expect:
            fails.append("attribution %r" % claim)

    # 端到端：条件规则必须真的改变判定，而不只是在函数层面返回字符串
    import segments
    import run as runner
    text = ("The photodetector has a 3 dB bandwidth of 16 GHz at 1.5 V bias, "
            "measured at room temperature with a 50 ohm load.\n")
    spans = segments.make_spans(segments.segment(text))
    rec = runner.build_record(
        "cond", {"id": "cond"}, [], spans, 0,
        {"high": 0.38, "low": 0.20, "lex_min": 0.40}, mode="assign",
        external=["The photodetector has a 3 dB bandwidth of 16 GHz at 5 V bias.",
                  "The photodetector has a 3 dB bandwidth of 16 GHz at 1.5 V bias."])
    got = {c["text"].split(" at ")[-1]: c["status"] for c in rec["claims"]}
    # 5 V 这个数在引文里不存在，先命中数值不符；两者都属"不能判支持"
    if got.get("5 V bias.") not in ("weak_support", "numeric_mismatch"):
        fails.append("condition mismatch not downgraded end-to-end: %s" % got)
    if got.get("1.5 V bias.") != "supported":
        fails.append("matching condition wrongly downgraded: %s" % got)

    # 每条判定都要能说清理由：explain 非空，且最后一句是结论
    for c in rec["claims"]:
        ex = c.get("explain") or []
        if not ex or not any("=>" in x for x in ex):
            fails.append("explain missing for %r: %s" % (c["text"][:30], ex))

    # 端到端：转述断言不改变判定，只应产生一个问题（attributed_elsewhere 不进决策路径）
    import escalate
    fake = {"claim_id": "c900", "text": "Smith et al. reported a 16 GHz bandwidth.",
            "status": "weak_support",
            "checks": {"attributed_elsewhere": True, "overlap": 0.62, "margin": 0.3},
            "evidence": [{"span_id": "b0001-s01", "quote": "a 16 GHz bandwidth", "page": 1}]}
    kinds = [q["kind"] for q in escalate.questions_for({"paper": {"id": "p"}, "claims": [fake]})]
    if "attributed" not in kinds:
        fails.append("attribution did not raise a question: %s" % kinds)
    # 端到端：证据只是"见图 3"时不能判支持，必须降级并提问
    text2 = ("As shown in Figure 3, the device responds faster than the reference detector.\n")
    spans2 = segments.make_spans(segments.segment(text2))
    rec2 = runner.build_record(
        "fig", {"id": "fig"}, [], spans2, 0,
        {"high": 0.38, "low": 0.20, "lex_min": 0.40}, mode="assign",
        external=["The device responds faster than the reference detector."])
    st = rec2["claims"][0]["status"]
    if st not in ("weak_support", "insufficient"):
        fails.append("figure pointer treated as support: %s" % st)
    if rec2["claims"][0].get("checks", {}).get("figure_pointer") is not True:
        fails.append("figure pointer not recorded in checks")
    kinds2 = [q["kind"] for q in escalate.questions_for(rec2)]
    if "table" not in kinds2:
        fails.append("figure pointer did not raise a table question: %s" % kinds2)

    # 图注当证据：数值确实是论文写的，但它是图注，不能算正文陈述
    text3 = ("Figure 3: The photodetector bandwidth reaches 16 GHz at 5 V bias "
             "for the measured device.\n")
    spans3 = segments.make_spans(segments.segment(text3))
    rec3 = runner.build_record(
        "cap", {"id": "cap"}, [], spans3, 0,
        {"high": 0.38, "low": 0.20, "lex_min": 0.40}, mode="assign",
        external=["The photodetector bandwidth reaches 16 GHz at 5 V bias."])
    import tables
    tables.caption_cap(rec3, spans3)
    if rec3["claims"][0]["status"] == "supported":
        fails.append("caption treated as body evidence")
    if rec3["claims"][0].get("checks", {}).get("caption_evidence") is not True:
        fails.append("caption not recorded in checks")

    print(json.dumps({"ok": not fails, "failures": fails,
                      "cond": len(COND), "attr": len(ATTR)}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
