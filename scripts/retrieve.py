"""混合检索：向量分 0.6 + 词面覆盖 0.4，检索单元是 span。

向量分默认是字符 n-gram / 词的 TF-IDF 余弦（零依赖、可复现）；
设置 EMBED_API_BASE / EMBED_API_KEY / EMBED_MODEL 后改用远端 embedding，
并通过 mode 字段如实标注，词面基线不会被说成语义向量。
"""
import json
import math
import os
import re
import urllib.request

from claims import ENT

import units as qty
from collections import Counter

ASCII_TOKEN = re.compile(r"[a-z0-9][a-z0-9\.\-_/]*")
CJK = re.compile(r"[\u4e00-\u9fff]")
STOP = set("the a an of and or to in on for with by as at from that this these those is are was were be been "
           "we our it its their they can may will not no than then which such using used use".split())


def tokens(text):
    t = str(text or "").lower()
    out = [w for w in ASCII_TOKEN.findall(t) if w not in STOP]
    cjk = CJK.findall(t)
    out.extend(cjk)
    out.extend("".join(cjk[i:i + 2]) for i in range(len(cjk) - 1))
    return out


class LexIndex:
    def __init__(self, docs):
        self.tfs = [Counter(tokens(d)) for d in docs]
        df = Counter()
        for tf in self.tfs:
            df.update(tf.keys())
        n = max(1, len(docs))
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
        self.norms = [math.sqrt(sum((v * self.idf.get(t, 1.0)) ** 2 for t, v in tf.items())) or 1.0
                      for tf in self.tfs]

    def score(self, query):
        q = Counter(tokens(query))
        if not q:
            return [0.0] * len(self.tfs)
        qn = math.sqrt(sum((v * self.idf.get(t, 1.0)) ** 2 for t, v in q.items())) or 1.0
        qv = {t: v * self.idf.get(t, 1.0) / qn for t, v in q.items()}
        out = []
        for tf, norm in zip(self.tfs, self.norms):
            dv = {t: v * self.idf.get(t, 1.0) / norm for t, v in tf.items()}
            small, big = (qv, dv) if len(qv) <= len(dv) else (dv, qv)
            out.append(sum(w * big.get(t, 0.0) for t, w in small.items()))
        return out

    def overlap(self, query):
        q = set(tokens(query))
        if not q:
            return [0.0] * len(self.tfs)
        out = []
        for tf in self.tfs:
            out.append(len(q & set(tf.keys())) / len(q))
        return out


def embed_batch(texts):
    base = os.environ.get("EMBED_API_BASE")
    key = os.environ.get("EMBED_API_KEY")
    model = os.environ.get("EMBED_MODEL", "text-embedding-nomic-embed-text-v1.5")
    if not (base and key and texts):
        return None
    req = urllib.request.Request(
        base.rstrip("/") + "/embeddings",
        data=json.dumps({"model": model, "input": texts}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as fh:
            data = json.load(fh)
        return [d["embedding"] for d in data["data"]]
    except Exception:
        return None


def _cos(a, b):
    n = min(len(a), len(b))
    dot = sum(a[i] * b[i] for i in range(n))
    na = math.sqrt(sum(a[i] * a[i] for i in range(n))) or 1.0
    nb = math.sqrt(sum(b[i] * b[i] for i in range(n))) or 1.0
    return dot / (na * nb)


NUMTOK = re.compile(r"\d")
GENERIC_Q = {"device", "devices", "system", "systems", "method", "methods", "result", "results",
             "figure", "figures", "table", "tables", "study", "paper", "work", "using", "based",
             "shows", "shown", "value", "values", "number"}


def numbers_in(text):
    """取 span 中的数字串（去千分位），只用于覆盖度加权，不做单位判断。"""
    return {m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or ""))}


def rank(query, units, w_vec=0.6, w_lex=0.4, use_embedding=True, topk=None, exclude_ids=(),
         numbers=()):
    """检索证据 span。exclude_ids 用于排除断言自身所在的 span，避免"自己支持自己"的退化解。
    numbers：断言里的测量型数字；含这些数字的 span 加权，用于把表格行/数值句排上来。"""
    keep = [u for u in units if u["id"] not in set(exclude_ids)]
    excluded = len(units) - len(keep)
    units = keep or units
    docs = [u["text"] for u in units]
    lex = LexIndex(docs)
    vec = lex.score(query)
    mode = "tfidf-char-ngram"
    if use_embedding:
        emb = embed_batch([query] + docs)
        if emb:
            vec = [_cos(emb[0], e) for e in emb[1:]]
            mode = "remote-embedding"
    ov = lex.overlap(query)
    want = {str(n).replace(",", "") for n in numbers or ()}
    qq = [q for q in qty.parse(query) if q["dim"]]
    qwords = {w for w in tokens(query)
              if (len(w) >= 4 or CJK.search(w)) and w not in STOP and w not in GENERIC_Q}
    rows = []
    for u, v, l in zip(units, vec, ov):
        cov = 0.0
        if want:
            txt = u["text"]
            tl = txt.lower()
            hit = set()
            for n in want:
                for m in re.finditer(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", txt):
                    win = tl[max(0, m.start() - 90):m.end() + 90]
                    if any(w in win for w in qwords):
                        hit.add(n)
                        break
            cov = len(hit) / len(want)
        # 量纲签名覆盖：16000 MHz 与 16 GHz 视为同一个量，靠它才能检索到等价写法的句子
        if qq:
            span_qs = [x for x in qty.parse(u["text"]) if x["dim"]]
            matched = sum(1 for a in qq if any(qty.equivalent(a, b) for b in span_qs))
            cov = max(cov, matched / len(qq))
        # 数字覆盖只在表格窗口上作为加分项：正文句子按语义分排序，
        # 否则"含同一个数字"的图表说明会把真正讲该指标的句子挤下去。
        bonus = 0.35 * cov if (want or qq) else 0.0
        ents = [e for e in ENT.findall(str(query)) if len(e) > 2]
        ent_cov = (sum(1 for e in ents if e.lower() in u["text"].lower()) / len(ents)) if ents else 0.0
        rows.append({"unit": u, "vec": round(v, 4), "lex": round(l, 4), "num_cov": round(cov, 3),
                     "ent_cov": round(ent_cov, 3),
                     "score": round(w_vec * v + w_lex * l + bonus, 4)})
    rows.sort(key=lambda r: -r["score"])
    # 只改"贴得很近"的名次：分数差 <0.05 时，优先选真正含该数值、且不是图注的那一句。
    # 不调整分数，避免把本该排前面的句子压下去（试过扣分，召回从 0.93 掉到 0.89）。
    if len(rows) > 1 and rows[0]["score"] - rows[1]["score"] < 0.05:
        a, b = rows[0], rows[1]
        a_cap = bool(re.match(r"\s*(figure|fig\.?)\s*\d", (a["unit"].get("text") or ""), re.I))
        b_cap = bool(re.match(r"\s*(figure|fig\.?)\s*\d", (b["unit"].get("text") or ""), re.I))
        if (b["num_cov"] > a["num_cov"] + 0.01
                or b.get("ent_cov", 0) > a.get("ent_cov", 0) + 0.01
                or (a_cap and not b_cap and b["num_cov"] >= a["num_cov"])):
            rows[0], rows[1] = b, a

    rows = rows[:topk] if topk else rows
    return rows, mode


if __name__ == "__main__":
    import sys
    from segments import load_jsonl
    units = load_jsonl(sys.argv[1])
    rows, mode = rank(sys.argv[2], units, topk=5)
    print("mode:", mode)
    for r in rows:
        print(r["score"], r["vec"], r["lex"], r["unit"]["id"], r["unit"]["text"][:90])
