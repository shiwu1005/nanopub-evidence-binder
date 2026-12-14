"""多论文案例：两篇论文、各自带断言。

检查三件事：
1. 每篇论文独立产出结果，nanopub 的 @id 不重复（早期版本用 case+claim_id，跨论文会撞车）；
2. 案例里按论文给的 `claims` 只作用于该论文，不会拿去核另一篇；
3. 没有给 claims 的论文退回 extract 模式。
"""
import json
import os
import tempfile
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import caseio
import segments
import run as runner

CASES = {
    "a.txt": [("The Transformer (big) model achieves 28.4 BLEU on WMT 2014 English-to-German.", True),
              ("The model was trained for 30 days on 8 GPUs.", False)],
    "b.txt": [("The active detector area is 6x6 um.", True),
              ("The external responsivity is 6.1 A/W.", False)],
}


def main():
    base = os.path.join(HERE, "_tmp_multi")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    shutil.copy(os.path.join(HERE, "fixtures", "attention.txt"), os.path.join(base, "a.txt"))
    shutil.copy(os.path.join(HERE, "fixtures", "nphoton-default.txt"), os.path.join(base, "b.txt"))
    case = {"case_id": "multi",
            "papers": [{"path": "a.txt", "id": "arx", "claims": [t for t, _ in CASES["a.txt"]]},
                       {"path": "b.txt", "id": "np", "claims": [t for t, _ in CASES["b.txt"]]},
                       {"path": "a.txt", "id": "arx_extract"}]}
    with open(os.path.join(base, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh)

    parsed = caseio.load_case(os.path.join(base, "case.json"))
    fails = []
    if len(parsed["jobs"]) != 3:
        fails.append("jobs=%d" % len(parsed["jobs"]))
    if [len(j.get("claims") or []) for j in parsed["jobs"]] != [2, 2, 0]:
        fails.append("per-paper claims not parsed: %s" % [len(j.get("claims") or []) for j in parsed["jobs"]])
    if parsed["external"]:
        fails.append("top-level external should be empty")

    records, ids = [], []
    for job in parsed["jobs"]:
        text = caseio.read_text_any(job["path"])
        meta = caseio.paper_meta(text, job)
        paper = {"id": meta["id"] or job["id"], "title": "", "meta": meta}
        blocks = segments.segment(text)
        spans = segments.make_spans(blocks)
        own = job.get("claims") or None
        rec = runner.build_record("multi", paper, blocks, spans, 20,
                                  {"high": 0.38, "low": 0.20, "lex_min": 0.40},
                                  mode="assign" if own else "extract", external=own)
        records.append((job["id"], rec))
        ids += [n["@id"] for n in runner.to_nanopubs(rec)["nanopubs"]]

    if len(ids) != len(set(ids)):
        fails.append("duplicate nanopub ids: %d/%d" % (len(set(ids)), len(ids)))

    got = {jid: rec for jid, rec in records}
    for jid, src in (("arx", "a.txt"), ("np", "b.txt")):
        statuses = [c["status"] for c in got[jid]["claims"]]
        wants = [w for _, w in CASES[src]]
        for s, w in zip(statuses, wants):
            if (s == "supported") != w:
                fails.append("%s: %s for expect=%s" % (jid, s, w))
    if got["arx_extract"]["stats"]["mode"] != "extract":
        fails.append("extract fallback failed: %s" % got["arx_extract"]["stats"]["mode"])

    # 端到端跑一次 CLI：多篇论文的断言编号必须全局唯一，否则人工回答会串篇
    out = os.path.join(base, "_out")
    cmd = [sys.executable, os.path.join(os.path.dirname(HERE), "scripts", "run.py"),
           "--case", os.path.join(base, "case.json"), "--out", out, "--max-claims", "5"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        fails.append("cli run failed: %s" % (proc.stderr or "")[-300:])
    else:
        res = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
        cids = [c["claim_id"] for p in res["papers"] for c in p.get("claims") or []]
        if len(cids) != len(set(cids)):
            dup = sorted({c for c in cids if cids.count(c) > 1})
            fails.append("claim ids repeat across papers: %s" % dup[:5])
        qids = [q["claim_id"] for p in res["papers"] for q in p.get("questions") or []]
        if len(qids) != len(set(qids)):
            fails.append("question claim ids repeat across papers")
        tag_ids = [q["qid"] for p in res["papers"] for q in p.get("questions") or []]
        if len(tag_ids) != len(set(tag_ids)):
            fails.append("question ids repeat across papers: %s" % tag_ids[:6])
        mq_ids = [q["qid"] for p in res["papers"] for q in p.get("meta_questions") or []]
        if len(mq_ids) != len(set(mq_ids)):
            fails.append("metadata question ids repeat: %s" % mq_ids[:4])

    # 批量模式：目录当一批论文；带外部断言时输出"断言 × 论文"矩阵
    corp = os.path.join(base, "_corpus")
    r1 = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "scripts", "run.py"),
                         "--corpus", os.path.join(HERE, "fixtures"), "--out", corp,
                         "--max-claims", "5"], capture_output=True, text=True)
    if r1.returncode != 0:
        fails.append("corpus run failed: %s" % (r1.stderr or "")[-200:])
    else:
        cj = json.load(open(os.path.join(corp, "corpus.json"), encoding="utf-8"))
        if cj["papers"] < 3 or not os.path.exists(os.path.join(corp, "corpus.md")):
            fails.append("corpus extract output incomplete: %s" % cj.get("papers"))

    corp2 = os.path.join(base, "_corpus2")
    r2 = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "scripts", "run.py"),
                         "--corpus", os.path.join(HERE, "fixtures"),
                         "--claims", segments.gold_claims_file(HERE, "vit", tempfile.mkdtemp(prefix="nanopub-")),
                         "--out", corp2], capture_output=True, text=True)
    if r2.returncode != 0:
        fails.append("corpus assign run failed: %s" % (r2.stderr or "")[-200:])
    else:
        cj2 = json.load(open(os.path.join(corp2, "corpus.json"), encoding="utf-8"))
        if cj2["claims"] != 16:
            fails.append("corpus assign claim count: %s" % cj2["claims"])
        if cj2["found"] < 5:
            fails.append("corpus assign found too few: %s" % cj2["found"])
        if cj2["found"] + cj2["unfound"] != cj2["claims"]:
            fails.append("corpus assign accounting mismatch")

    shutil.rmtree(base, ignore_errors=True)
    print(json.dumps({"ok": not fails, "failures": fails,
                      "papers": [{"job": j, "mode": r["stats"]["mode"], "claims": r["stats"]["claims"]}
                                 for j, r in records],
                      "nanopubs": len(ids)}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
