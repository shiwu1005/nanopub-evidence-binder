"""无方法基线：只按词面重合判"有没有证据"。

用途：给"使用增益"提供可复现的对照——同一个读取器、同一组 72 条标注，
把本技能的七项检查全部关掉，只留"最佳词面重合 ≥ 阈值即判支持"。
它模拟的是不用技能、直接让模型看原文猜支持关系时能达到的水平。

用法：python scripts/baseline.py            # 打印逐集与合计
      python scripts/baseline.py --json     # 机器可读
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import caseio
import claims
import segments

TESTS = os.path.join(ROOT, "tests")
SETS = [
    ("attention", "attention.txt"),
    ("nphoton", "nphoton-default.txt"),
    ("nphoton2", "nphoton-default.txt"),
    ("units", "nphoton-default.txt"),
    ("gpt3", "gpt3.txt"),
    ("vit", "vit-excerpt.txt"),
    ("mace", "mace-excerpt.txt"),
]
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]*")
THRESHOLD = 0.5


def tokens(text):
    return {t.lower() for t in TOKEN.findall(text) if len(t) > 1}


def best_overlap(claim, spans):
    """最佳词面重合：断言词集与候选片段词集的重合比例（不做单位/极性/条件判断）。"""
    want = tokens(claim)
    if not want:
        return 0.0
    best = 0.0
    for span in spans:
        got = tokens(span["text"] if isinstance(span, dict) else span)
        if not got:
            continue
        overlap = len(want & got) / float(len(want))
        if overlap > best:
            best = overlap
    return best


def run():
    total = [0, 0, 0, 0]
    per_set = []
    for name, fixture in SETS:
        rows = segments.load_gold(TESTS, name)
        spans = segments.make_spans(segments.segment(
            segments.load_text(os.path.join(TESTS, "fixtures", fixture))))
        tp = fp = fn = tn = 0
        for row in rows:
            want = row["expect"] == "supported"
            got = best_overlap(row["text"], spans) >= THRESHOLD
            if want and got:
                tp += 1
            elif (not want) and got:
                fp += 1
            elif want and not got:
                fn += 1
            else:
                tn += 1
        total = [a + b for a, b in zip(total, [tp, fp, fn, tn])]
        p = round(tp / (tp + fp), 3) if tp + fp else 0.0
        r = round(tp / (tp + fn), 3) if tp + fn else 0.0
        per_set.append({"set": name, "n": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                        "precision": p, "recall": r,
                        "accuracy": round((tp + tn) / len(rows), 3) if rows else 0.0})
    tp, fp, fn, tn = total
    overall = {
        "n": sum(total), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0,
        "recall": round(tp / (tp + fn), 3) if tp + fn else 0.0,
        "accuracy": round((tp + tn) / sum(total), 3) if sum(total) else 0.0,
        "threshold": THRESHOLD,
        "note": "无七项检查、无单位/极性/条件判断，只按词面重合阈值判支持。",
    }
    return {"sets": per_set, "overall": overall}



COMPOUND_RE = re.compile(r"\b(and|while|but|whereas)\b", re.I)


def _tokset(text):
    return set(t.lower() for t in re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _near_dups(rows):
    """与抽取器同口径的近重复对（Jaccard >= 0.85）。"""
    sets = [_tokset(r.get("text")) for r in rows]
    pairs = 0
    for i in range(len(sets)):
        if not sets[i]:
            continue
        for j in range(i + 1, len(sets)):
            if not sets[j]:
                continue
            u = sets[i] | sets[j]
            if u and len(sets[i] & sets[j]) / float(len(u)) >= 0.85:
                pairs += 1
    return pairs


def naive_claims(text, max_claims=20):
    """句子基线：含测量数字的句子按数字个数取前 N 条。

    不做去重、不做原子拆分、不给 minimal_span/SVO/relation_type/checks/confidence_basis，
    也不抽标题、作者、年份。页与 span_id 照给，避免基线在"能不能落到页"上被人为削弱。
    """
    spans = segments.make_spans(segments.segment(text))
    cands = []
    for u in spans:
        if u.get("table_window") or u.get("chunk_window") or u.get("back_matter"):
            continue
        if segments.is_caption(u.get("text", "")):
            continue
        for sent in claims.split_sentences(u["text"]):
            if not claims.is_claim_like(sent) or claims.looks_citation(sent):
                continue
            if segments.is_caption(sent) or segments.has_numeric_run(sent):
                continue
            n = len(claims.salient_numbers(sent))
            if not n:
                continue
            cands.append({"text": sent, "nums": n, "order": len(cands),
                          "span_id": u.get("id"), "page": u.get("page"),
                          "section": u.get("section")})
    cands.sort(key=lambda c: (-c["nums"], c["order"]))
    return cands[:max_claims]


def metrics(rows, mode):
    """rows：naive 的 [{text,page,...}] 或 skill 的 result.json claims。"""
    n = len(rows)
    if not n:
        return {"claims": 0}
    texts = [str(r.get("text") or "") for r in rows]
    page = 0
    minimal = svo = checks = 0
    for r in rows:
        if mode == "skill":
            ev = (r.get("evidence") or [{}])[0]
            if ev.get("page"):
                page += 1
            if ev.get("minimal_span"):
                minimal += 1
            if r.get("subject") or r.get("relation_type"):
                svo += 1
            if r.get("checks") or r.get("confidence_basis"):
                checks += 1
        else:
            if r.get("page"):
                page += 1
    return {"claims": n,
            "mean_chars": round(sum(len(t) for t in texts) / float(n), 1),
            "max_chars": max(len(t) for t in texts),
            "compound": sum(1 for t in texts if COMPOUND_RE.search(t)),
            "near_dups": _near_dups(rows),
            "with_page": page,
            "with_minimal": minimal,
            "with_svo": svo,
            "with_checks": checks}


def bench(dirpath, outroot=None):
    """对一个目录里的 PDF/TXT 跑句子基线与本技能，返回逐篇指标。"""
    files = sorted(f for f in os.listdir(dirpath)
                   if f.lower().endswith((".pdf", ".txt", ".md")))
    rows, tmp = [], tempfile.mkdtemp(prefix="nanopub_bench_")
    for fn in files:
        path = os.path.join(dirpath, fn)
        row = {"file": fn}
        t0 = time.time()
        try:
            text, extractor = caseio.read_text_with_source(path)
        except Exception as e:
            row["error"] = "read: %s" % e
            rows.append(row)
            continue
        naive = naive_claims(text)
        row["extractor"] = extractor
        row["naive_time_s"] = round(time.time() - t0, 2)
        row["naive"] = metrics(naive, "naive")
        out = os.path.join(outroot or tmp, os.path.splitext(fn)[0])
        os.makedirs(out, exist_ok=True)
        t1 = time.time()
        proc = subprocess.run([sys.executable, os.path.join(HERE, "run.py"),
                               "--text", path, "--out", out,
                               "--mode", "extract", "--max-claims", "20"],
                              capture_output=True, cwd=ROOT)
        row["skill_time_s"] = round(time.time() - t1, 2)
        rp = os.path.join(out, "result.json")
        if proc.returncode != 0 or not os.path.exists(rp):
            row["error"] = "skill: %s" % (proc.stderr or b"").decode("utf-8", "replace")[-200:]
            rows.append(row)
            continue
        d = json.load(io.open(rp, encoding="utf-8"))
        paper = (d.get("papers") or [{}])[0]
        meta0 = (paper.get("paper") or {}).get("meta", {})
        row["skill"] = metrics(paper.get("claims") or [], "skill")
        row["skill"]["title"] = meta0.get("title")
        row["skill"]["authors"] = len(meta0.get("authors") or [])
        row["skill"]["status"] = d.get("status")
        row["skill"]["elapsed_s"] = (d.get("stats") or {}).get("elapsed_s")
        rows.append(row)
    agg = {}
    for key in ("naive", "skill"):
        got = [r[key] for r in rows if key in r]
        if got:
            agg[key] = {m: sum(g.get(m, 0) for g in got) for m in
                        ("claims", "compound", "near_dups", "with_page", "with_minimal",
                         "with_svo", "with_checks")}
            agg[key]["mean_chars"] = round(sum(g.get("mean_chars", 0) for g in got) / len(got), 1)
    return {"dir": dirpath, "papers": rows, "aggregate": agg,
            "note": "句子基线=含数字句子按数字数取前20，无去重/检查/元数据；不是基础 Agent 对照。"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", help="对目录里的 PDF/TXT 跑句子基线 vs 本技能")
    ap.add_argument("--out", help="--bench 时保留逐篇结果的目录")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.bench:
        result = bench(args.bench, args.out)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=1))
            return 0
        for r in result["papers"]:
            if r.get("error"):
                print("%-28s ERROR %s" % (r["file"], r["error"][:120]))
                continue
            nv, sk = r.get("naive", {}), r.get("skill", {})
            print("%-28s naive: n=%d mean=%.0f page=%d | skill: n=%d mean=%.0f page=%d "
                  "minimal=%d svo=%d checks=%d | %.2fs vs %.2fs" % (
                      r["file"], nv.get("claims", 0), nv.get("mean_chars", 0), nv.get("with_page", 0),
                      sk.get("claims", 0), sk.get("mean_chars", 0), sk.get("with_page", 0),
                      sk.get("with_minimal", 0), sk.get("with_svo", 0), sk.get("with_checks", 0),
                      r.get("naive_time_s", 0), r.get("skill_time_s", 0)))
        print("aggregate: %s" % json.dumps(result["aggregate"], ensure_ascii=False))
        return 0
    result = run()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    for row in result["sets"]:
        print("%-10s n=%-3d P=%.3f R=%.3f Acc=%.3f" % (
            row["set"], row["n"], row["precision"], row["recall"], row["accuracy"]))
    o = result["overall"]
    print("合计       n=%-3d P=%.3f R=%.3f Acc=%.3f" % (o["n"], o["precision"], o["recall"], o["accuracy"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
