"""变异测试：用人工改写的四种错误，测判定对各种"错法"的检出率。

为什么需要它：手写标注只有 34 条，统计不出"哪类错误抓得住、哪类抓不住"。
做法是拿论文自身的断言做真样本，按确定的规则制造错误（数字抄错、单位抄错、型号抄错、否定漏掉），
每条变异样本的错误类型是人给定的，因此不用再人工标注。

输出：
- 原断言被判 supported 的比例（假警报率，越低越好）
- 每种变异的检出率（判成非 supported 的比例，越高越好）
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import segments
import claims as claimmod
import run as runner

PAPERS = [
    ("attention", "fixtures/attention.txt"),
    ("nphoton", "fixtures/nphoton-default.txt"),
    ("gpt3", "fixtures/gpt3.txt"),
]
ENTITY_SWAP = [("P100", "V100"), ("graphene", "silicon"), ("Ti/Au", "Cr/Au"), ("BERT", "GPT-2")]
TAUS = {"high": 0.38, "low": 0.20, "lex_min": 0.40}


def mutate_number(s):
    """只改测量型数字（小数、带单位、≥20 的整数），引用编号与公式下标不动——
    否则测出来的"漏检"其实是把 [30] 改成 [3] 这类格式噪声。"""
    cands = sorted(claimmod.salient_numbers(s))
    for tok in cands:
        m = re.search(r"(?<![\d.])" + re.escape(tok) + r"(?![\d])", s)
        if not m:
            continue
        if "." in tok:
            new = tok[:-1] + str((int(tok[-1]) + 3) % 10)
        else:
            new = tok + "0" if len(tok) < 5 else str(int(tok) * 3)
        if new != tok:
            return s[:m.start()] + new + s[m.end():], "%s→%s" % (tok, new)
    return None, None


def mutate_unit(s):
    for pat, rep in ((r"\bmA\s*W", "A W"), (r"\bGHz\b", "MHz"), (r"\bμm\b", "nm"), (r"\bum\b", "nm")):
        m = re.search(pat, s)
        if m:
            return s[:m.start()] + rep + s[m.end():], m.group(0) + "→" + rep
    return None, None


def mutate_entity(s):
    for a, b in ENTITY_SWAP:
        # 必须整词替换：早先用 s.replace("BERT", ...) 把 "RoBERTa" 改成了 "RoGPT-2a"，
        # 造出的句子本身就是乱码，再判"支持"其实是判定对乱码无所谓。
        if re.search(r"\b" + re.escape(a) + r"\b", s):
            # 全部替换：只换第一处会留下 "silicon ... graphene ..." 的混合断言，
            # 那种断言由引文部分支持，判"支持"并不算错——留着会低估检出率。
            return re.sub(r"\b" + re.escape(a) + r"\b", b, s), "%s→%s" % (a, b)
    return None, None


def mutate_negation(s):
    # 原句已有否定词时不动：再插一个会造出"not not"这种双重否定，
    # 判"与原文同极性"反而成了正确行为，计入漏检就是冤枉判定。
    if re.search(r"\b(not|no|never|without)\b", s, re.I):
        return None, None
    m = re.search(r"\b(is|are|was|were|has|have|achieves|shows|uses|requires)\b", s)
    if m:
        return s[:m.start()] + m.group(0) + " not " + s[m.end():], "insert not"
    return None, None


MUTATORS = [("number", mutate_number), ("unit", mutate_unit),
            ("entity", mutate_entity), ("negation", mutate_negation)]


def evaluate(paper, text):
    spans = segments.make_spans(segments.segment(text))
    base = claimmod.extract_claims(spans, max_claims=60)
    base = [c["text"] for c in base]
    rec = runner.build_record("mut", {"id": paper}, [], spans, 0, TAUS, mode="assign", external=base)
    baseline = sum(1 for c in rec["claims"] if c["status"] == "supported") / max(1, len(rec["claims"]))
    per = {}
    for name, fn in MUTATORS:
        muts = []
        for s in base:
            m, desc = fn(s)
            if m:
                muts.append((m, desc))
        if not muts:
            continue
        rec = runner.build_record("mut", {"id": paper}, [], spans, 0, TAUS,
                                  mode="assign", external=[m for m, _ in muts])
        caught = sum(1 for c in rec["claims"] if c["status"] != "supported")
        # 实体替换可能"意外造出一句真话"：被换成的名字在论文别处真有对应句子
        # （例如把 graphene 换成 silicon，而相关工作里确实讨论 silicon 器件）。
        # 这类样本不再计入分母，单独报数，否则等于拿判定逻辑的错误记账。
        ambiguous = 0
        for c, (m, desc) in zip(rec["claims"], muts):
            if c["status"] == "supported" and name == "entity":
                new = desc.split("→")[-1].lower()
                quote = ((c.get("evidence") or [{}])[0].get("quote") or "").lower()
                if new and new in quote:
                    ambiguous += 1
        valid = max(1, len(muts) - ambiguous)
        per[name] = {"n": len(muts), "caught": caught, "ambiguous": ambiguous,
                     "rate": round(caught / valid, 3), "statuses": {}}
        for c in rec["claims"]:
            per[name]["statuses"][c["status"]] = per[name]["statuses"].get(c["status"], 0) + 1
    return {"paper": paper, "originals": len(base), "supported_rate": round(baseline, 3),
            "mutations": per}


def out_dir():
    """自检产物写系统临时目录：提交包只放技能本体，50 个文件是硬上限。

    NANOPUB_TEST_OUT 可指定目录；否则用 <tmp>/nanopub-tests。
    """
    import tempfile
    d = os.environ.get("NANOPUB_TEST_OUT") or os.path.join(tempfile.gettempdir(), "nanopub-tests")
    os.makedirs(d, exist_ok=True)
    return d


def main():
    out = []
    for name, path in PAPERS:
        out.append(evaluate(name, segments.load_text(os.path.join(HERE, path))))
    agg = {}
    for r in out:
        for k, v in r["mutations"].items():
            a = agg.setdefault(k, {"n": 0, "caught": 0, "ambiguous": 0})
            a["n"] += v["n"]
            a["caught"] += v["caught"]
            a["ambiguous"] += v.get("ambiguous", 0)
    for k, a in agg.items():
        a["rate"] = round(a["caught"] / max(1, a["n"] - a["ambiguous"]), 3)
    print(json.dumps({"papers": out, "overall": agg}, ensure_ascii=False, indent=2))
    with open(os.path.join(out_dir(), "mutation.json"), "w", encoding="utf-8") as fh:
        json.dump({"papers": out, "overall": agg}, fh, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
