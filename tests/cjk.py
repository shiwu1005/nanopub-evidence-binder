"""中文输入回归测试。

前半用人工构造的中文摘要，检查切句、抽取、单位在中文上是否工作。
后半用一篇真实中文论文的摘要原文（物理学报 2016, 65(16): 168101，
DOI 10.7498/aps.65.168101，开放获取，仅取摘要段用于回归），
检查真实排版里的中文科学表述——包括"提高了 93%""9-22 倍"这类写法。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import segments
import claims as claimmod
import run as runner

ZH = ("石墨烯光电探测器在光通信中受到关注。本文报道了一种非对称金属化的叉指结构，"
      "在零源漏偏压下外响应度为 1.5 mA/W。当源漏偏压增至 1 V 时，最大外响应度达到 6.1 mA/W，"
      "比此前的结果提高 15 倍；3 dB 带宽约为 16 GHz，受 RC 常数限制而非载流子渡越时间。"
      "器件有源区为 6×6 μm，测量在室温空气中完成。")

# 真实中文论文摘要（物理学报 2016, 65(16): 168101，开放获取）
ZH_REAL = ("由于石墨烯在太赫兹波范围内只发生带内跃迁，相比在可见光范围内，其光学吸收特性有显著优势。"
           "通过集成石墨烯与谐振腔，将太赫兹波限制在腔内，可进一步增强石墨烯对太赫兹波的吸收。"
           "采用麦克斯韦方程组并结合电磁场边界条件，研究了单层石墨烯在太赫兹波段范围内的光吸收机理。"
           "发现在太赫兹波段石墨烯的吸收是在可见光波段吸收的 9-22 倍。"
           "通过建立谐振腔型石墨烯光电探测器在太赫兹波段的光吸收模型，"
           "发现在 0.12 THz 处，吸收率可达 0.965，相比无腔状态下石墨烯在太赫兹波段的最大吸收率 0.5，提高了 93%。"
           "优化设计器件结构参数并表征，最终器件响应度最高达到 236.7 A/W，半高全宽为 0.035 THz。")

CASES = [
    ("外响应度在零偏压下为 1.5 mA/W。", "supported"),
    ("外响应度在零偏压下为 1.5 A/W。", "not_supported"),
    ("3 dB 带宽约为 60 GHz。", "not_supported"),
    ("器件有源区为 6×6 μm。", "supported"),
]

REAL_CASES = [
    ("在 0.12 THz 处，吸收率可达 0.965。", "supported"),
    ("最终器件响应度最高达到 236.7 A/W。", "supported"),
    ("在 0.12 THz 处，吸收率可达 0.695。", "not_supported"),
    ("最终器件响应度最高达到 263.7 A/W。", "not_supported"),
    ("半高全宽为 0.035 THz。", "supported"),
    # 数字都在文中，但绑错了对象：0.965 属于吸收率，不属于响应度
    ("最终器件响应度为 0.965 A/W。", "not_supported"),
]


def _assign(text, cases, fails):
    spans = segments.make_spans(segments.segment("# 摘要\n\n" + text))
    rec = runner.build_record("zh", {"id": "zh"}, [], spans, 0,
                              {"high": 0.38, "low": 0.20, "lex_min": 0.40},
                              mode="assign", external=[c for c, _ in cases])
    got = [c["status"] for c in rec["claims"]]
    for (claim, expect), status in zip(cases, got):
        if (status == "supported") != (expect == "supported"):
            fails.append("%s → %s" % (claim[:24], status))
    return got


def main():
    fails = []
    sents = segments.split_sentences(ZH)
    if len(sents) < 5:
        fails.append("sentence split: %d" % len(sents))
    spans = segments.make_spans(segments.segment("# 摘要\n\n" + ZH))
    if max(len(s["text"]) for s in spans) > 420:
        fails.append("span too long for Chinese text")
    ext = claimmod.extract_claims(spans, max_claims=10)
    if len(ext) < 3:
        fails.append("extracted claims: %d" % len(ext))
    if any(not c.get("source_span") for c in ext):
        fails.append("claim without span anchor")

    # 问题式输入（中文）：直接问句不能再按"断言"检索；要找到回答句并保留引用。
    for q, expect in (
        ("3 dB 带宽约为多少？", "16 GHz"),
        ("零源漏偏压下的外响应度是多少？", "1.5 mA/W"),
        ("外响应度最大达到多少？", "6.1 mA/W"),
    ):
        ans = claimmod.answer_question(q, spans)
        if not ans or expect not in ans.get("sentence", ""):
            fails.append("zh QA %s -> %s" % (q, (ans or {}).get("sentence", "None")))
        elif not ans.get("focus_hit"):
            fails.append("zh QA focus not hit: %s" % q)
        elif ans.get("vector_mode") != "local-tfidf":
            fails.append("zh QA vector mode: %s" % q)

    got = _assign(ZH, CASES, fails)
    got_real = _assign(ZH_REAL, REAL_CASES, fails)

    # 中文分句绑定的直接单测：数字落在装别的量名的分句里
    swap = ("吸收率可达 0.965，响应度最高达到 236.7 A/W。", "响应度为 0.965 A/W。")
    if claimmod.cjk_clause_conflict(swap[1], swap[0]) != "0.965":
        fails.append("cjk clause conflict not detected: %s"
                     % claimmod.cjk_clause_conflict(swap[1], swap[0]))
    same = ("吸收率可达 0.965，响应度最高达到 236.7 A/W。", "吸收率为 0.965。")
    if claimmod.cjk_clause_conflict(same[1], same[0]) is not None:
        fails.append("cjk clause conflict false positive on matching clause")

    # 德/日：小数逗号与全角句号。这里只验"数值能否对上"，不承诺抽取质量
    de = ("Die Bandbreite beträgt 16 GHz bei einer Wellenlänge von 1,55 μm. "
          "Die Responsivität erreicht 0,5 A/W bei 1,5 V.\n")
    de_cases = [("Die Bandbreite beträgt 16 GHz.", "supported"),
                ("Die Responsivität erreicht 0,5 A/W.", "supported"),
                ("Die Responsivität erreicht 0,7 A/W.", "not_supported")]
    got_de = _assign(de, de_cases, fails)

    ja = ("素子の応答度は 0.5 A/W である。帯域は 16 GHz である。\n")
    ja_cases = [("応答度は 0.5 A/W である。", "supported"),
                ("帯域は 12 GHz である。", "not_supported")]
    got_ja = _assign(ja, ja_cases, fails)

    print(json.dumps({"ok": not fails, "failures": fails,
                      "sentences": len(sents), "spans": len(spans),
                      "claims": len(ext), "assign": got, "assign_real": got_real},
                     ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
