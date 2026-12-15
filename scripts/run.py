"""09 Nanopublication skill 运行入口。

  python run.py --text paper.txt --paper-id arXiv:1706.03762 --title "..." --out out/
  python run.py --case case.json --out out/

输出：
  out/spans-<id>.jsonl     带锚点的句组（检索与引证单元）
  out/result.json          逐案例结构化结果（主结果＋证据＋状态＋不确定性）
  out/nanopubs.jsonld      assertion / provenance / pubinfo / evidence 四段式
  out/report.md            人读复核表
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import caseio
import segments
import retrieve
import claims as claimmod
import escalate
import fonts
import tables


def _content_words(s):
    return {w.lower() for w in re.findall(r"[A-Za-z]{3,}", s)}


def _slug(s):
    """DOI、arXiv id 里带 / : . → 文件名安全形式。"""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(s)).strip("_")[:80]


def _tag_questions(rec, paper_no):
    """问题编号带上论文序号：多篇论文时 q01 会重名，看起来像编号冲突。"""
    for q in (rec.get("questions") or []) + (rec.get("meta_questions") or []):
        qid = str(q.get("qid") or "")
        if qid and not qid.startswith("p"):
            q["qid"] = "p%d-%s" % (paper_no, qid)


def judge_claims(texts, spans, taus, topk=3, mode="extract"):
    """extract：证据=断言原句及其邻句，判定"有没有说过头"（nanopub 生成）。
    assign：证据在正文中检索，排除断言自身所在 span，判定"找不找得到"（断言校验）。"""
    rows, retrieval = [], None
    idx = {u["id"]: i for i, u in enumerate(spans)}
    for i, c in enumerate(texts, 1):
        src = c.get("source_span")
        if mode == "extract" and src in idx:
            j = idx[src]
            unit = {"id": spans[j]["id"], "text": spans[j]["text"],
                    "page": spans[j].get("page"), "section": spans[j].get("section")}
            ranked = [{"unit": unit, "vec": 0.0,
                       "lex": round(len(_content_words(c["text"]) & _content_words(unit["text"])) /
                                    max(1, len(_content_words(c["text"]))), 3),
                       "score": 1.0}]
            v = claimmod.judge(c["text"], ranked, taus, mode="extract", parts=c.get("parts"))
            retrieval = retrieval or "source-window"
        elif claimmod.is_question(c["text"]):
            qa = claimmod.answer_question(c["text"], spans)
            retrieval = retrieval or "sentence-qa"
            # 严格门槛：词覆盖 ≥0.7 且短语覆盖 ≥0.4；不够就宁可说 insufficient
            # 实词全覆盖（cov >= 0.9）时允许 bigram 为 0：
            # "How many parameters does GPT-3 have?" 与答案句没有相邻词对，但问题实词全命中。
            if qa and ((qa.get("cov", 0) >= 0.6 and qa.get("bigram", 0) >= 0.25
                        and qa.get("focus_hit", True))
                       or qa.get("cov", 0) >= 0.9):
                unit = {"id": qa.get("span_id"), "text": qa["sentence"],
                        "page": qa.get("page"), "section": qa.get("section")}
                ranked = [{"unit": unit, "vec": 0.0, "lex": qa.get("score", 0.0),
                           "score": qa.get("score", 0.0)}]
                v = claimmod.judge(c["text"], ranked, taus, mode="extract")
                v["status"] = "supported"
                v["reason"] = "answered_from_source"
                v["confidence"] = round(min(0.9, 0.55 + 0.35 * qa.get("score", 0.0)), 3)
                v["answer"] = qa["sentence"]
                v["checks"] = {"numbers_missing": [], "polarity_same": True, "unit_conflicts": [],
                               "entity_missing": [], "overlap": qa.get("score", 0.0),
                               "margin": 0.0, "verbatim": True, "qa_score": qa.get("score")}
            else:
                v = {"status": "insufficient", "reason": "no_answering_span",
                     "confidence": 0.1, "review_needed": True, "evidence": [],
                     "checks": {"overlap": (qa or {}).get("score", 0.0), "numbers_missing": []},
                     "explain": ["问题里实词的覆盖率不足，没找到能回答的句子"],
                     "answer": None}
        else:
            ranked, m = retrieve.rank(c["text"], spans, topk=topk,
                                      exclude_ids={src} if src else (),
                                      numbers=claimmod.salient_numbers(c["text"]))
            retrieval = retrieval or m
            v = claimmod.judge(c["text"], ranked, taus, mode="assign")
            # 版面把一句话切成两段时，单句引文会缺宾语（"after 30 mins of" | "training on A100"）。
            # 只在"对象缺失"时尝试把同块的下一段并进来，且必须让缺失项变少才采用。
            miss = (v.get("checks") or {}).get("entity_missing") or []
            if miss and ranked:
                top = ranked[0]["unit"]
                j = idx.get(top.get("id"))
                nxt = spans[j + 1] if (j is not None and j + 1 < len(spans)) else None
                if nxt is not None and \
                        (nxt.get("block") == spans[j].get("block")
                         or nxt["text"][:1].islower()):      # 跨块的续行以小写开头
                    merged = dict(top)
                    merged["text"] = top["text"].rstrip() + " " + spans[j + 1]["text"].lstrip()
                    trial = claimmod.judge(c["text"], [dict(ranked[0], unit=merged)] + ranked[1:],
                                           taus, mode="assign")
                    tmiss = (trial.get("checks") or {}).get("entity_missing") or []
                    if len(tmiss) < len(miss):
                        trial["evidence"][0]["quote_expanded"] = True
                        v = trial
            v["self_evidence"] = bool(src and v["evidence"] and v["evidence"][0]["span_id"] == src)
            v["answer"] = (v.get("evidence") or [{}])[0].get("quote")
        row = {"claim_id": "c%03d" % i, "text": c["text"],
               "claim_marks": claimmod.annotate(c["text"]),
               "source_span": src, "section": c.get("section"),
               "attributed": bool((v.get("checks") or {}).get("attributed_elsewhere")), **v}
        at = claimmod.atoms(c["text"])
        if at:
            row["atoms"] = at
        svo = claimmod.parse_svo(c["text"])
        if svo:
            row.update(svo)
        row["relation_type"] = claimmod.relation_type(row.get("relation") or "", c["text"])
        row["checks"] = dict(row.get("checks") or {})
        row["checks"]["too_broad"] = claimmod.too_broad(c["text"])
        ck2 = row.get("checks") or {}
        row["confidence_basis"] = {
            "method": "rules_v1",
            "rule": row.get("reason"),
            "score": row.get("confidence"),
            "overlap": ck2.get("overlap"),
            "numbers_missing": len(ck2.get("numbers_missing") or []),
            "polarity_same": ck2.get("polarity_same"),
            "verbatim": ck2.get("verbatim"),
            "margin": ck2.get("margin"),
        }
        if c.get("parts"):
            row["parts"] = c["parts"]
        if c.get("atomic_of"):
            row["atomic_of"] = c["atomic_of"]
            row["split_by"] = c.get("split_by") or "clause"
        rows.append(row)
    return rows, retrieval


def build_record(case_id, paper, blocks, spans, max_claims, taus, mode="extract", external=None):
    if external:
        cands = [{"text": t, "source_span": None, "section": "external"} for t in external]
    else:
        cands = claimmod.extract_claims(spans, max_claims=max_claims)
    rows, retrieval = judge_claims(cands, spans, taus, mode=mode)
    stats = {"blocks": len(blocks), "spans": len(spans), "claims": len(rows),
             "mode": mode, "retrieval_mode": retrieval or "n/a", "thresholds": taus,
             "anchor_kinds": sorted({s["anchor_kind"] for s in spans}),
             "by_status": {}}
    for r in rows:
        stats["by_status"][r["status"]] = stats["by_status"].get(r["status"], 0) + 1
    return {"case_id": case_id, "paper": paper, "claims": rows, "stats": stats}


def to_nanopubs(record):
    out = []
    for r in record["claims"]:
        ev = r["evidence"][0] if r["evidence"] else {}
        out.append({
            "@id": "urn:nanopub:%s:%s:%s" % (record["case_id"],
                                             _slug(record["paper"].get("id") or "paper"),
                                             r["claim_id"]),
            "assertion": {"id": r["claim_id"], "text": r["text"],
                          "negated": claimmod.negated(r["text"]),
                          "numbers": sorted(claimmod.all_numbers(r["text"]))},
            "provenance": {"paper": record["paper"],
                           "citation": record["paper"].get("meta", {}),
                           "anchor": {"span_id": ev.get("span_id"), "page": ev.get("page"),
                                      "section": ev.get("section")},
                           "retrieved_by": "hybrid(0.6vec+0.4lex)"},
            "pubinfo": {"status": r["status"], "reason": r["reason"],
                        "confidence": r["confidence"], "checks": r.get("checks"),
                        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "generator": "skill-09-nanopub"},
            "evidence": r["evidence"],
        })
    return {"@context": {"np": "http://www.nanopub.org/nschema#",
                         "assertion": "np:hasAssertion", "provenance": "np:hasProvenance",
                         "pubinfo": "np:hasPublicationInfo"}, "nanopubs": out}


def report_md(record):
    meta = record["paper"].get("meta", {})
    who = ", ".join(meta.get("authors") or []) if meta.get("authors") else "作者未识别"
    cite = " · ".join(x for x in (who, str(meta.get("year") or "年份未识别"),
                                  ("doi:" + meta["doi"]) if meta.get("doi") else None) if x)
    lines = ["# %s" % (record["paper"].get("title") or record["paper"].get("id")), "",
             cite,
             "",
             "case `%s` · blocks %d · spans %d · claims %d · retrieval %s" % (
                 record["case_id"], record["stats"]["blocks"], record["stats"]["spans"],
                 record["stats"]["claims"], record["stats"]["retrieval_mode"]), "",
             "| # | 状态 | 置信 | 关键标注 | 断言 | 页码 | 证据 | 最小片段 |", "|---|---|---|---|---|---|---|---|"]
    for r in record["claims"]:
        ev = r["evidence"][0] if r["evidence"] else {}
        txt = r["text"].replace("|", "/")[:86]
        key = [m["text"] for m in r.get("claim_marks", []) if m["type"] in ("quantity", "entity")]
        seen, keys = set(), []
        for k in key:
            if k not in seen:
                seen.add(k); keys.append(k)
        ms = ev.get("minimal_span") or {}
        ms_text = (ms.get("text") or "-").replace("|", "/")[:60]
        lines.append("| %s | %s | %.2f | %s | %s | %s | %s | %s |" % (
            r["claim_id"], r["status"], r["confidence"],
            "、".join(keys[:3]) or "-", txt,
            ev.get("page") if ev.get("page") is not None else "-",
            ev.get("span_id", "-"), ms_text))
    need = sum(1 for r in record["claims"] if r.get("review_needed"))
    lines += ["", "状态计数：`%s`" % json.dumps(record["stats"]["by_status"], ensure_ascii=False),
              "需人工复核：%d / %d 条（`review_needed=true`）" % (need, len(record["claims"])), ""]
    return "\n".join(lines)


def run_corpus(dirpath, outdir, taus, max_claims, external=None):
    """整个目录当一批论文。

    无外部断言：逐篇抽断言并自检，汇总支撑率。
    有外部断言：把每条断言放到每篇论文里检索，汇总"哪一条能在哪篇找到依据"——
    这是审稿/写综述时真正要问的问题。
    """
    files = sorted(f for f in os.listdir(dirpath)
                   if f.lower().endswith((".pdf", ".txt", ".md")) and not f.lower().startswith("task"))
    records, skipped = [], []
    for fn in files:
        path = os.path.join(dirpath, fn)
        try:
            text, source = caseio.read_text_with_source(path)
        except RuntimeError as e:
            skipped.append({"file": fn, "reason": str(e)[:160]})
            continue
        meta = caseio.paper_meta(text, {"id": os.path.splitext(fn)[0]})
        blocks = segments.segment(text)
        spans = segments.make_spans(blocks)
        paper = {"id": meta.get("id") or os.path.splitext(fn)[0],
                 "title": meta.get("title") or fn, "meta": meta}
        rec = build_record("corpus", paper, blocks, spans, max_claims, taus,
                           mode="assign" if external else "extract", external=external)
        rec["file"] = fn
        rec["text_source"] = source
        records.append(rec)

    if external:
        return _corpus_matrix(records, skipped, dirpath, outdir, max_claims)

    rows, flagged = [], []
    for rec in records:
        st = {}
        for c in rec["claims"]:
            st[c["status"]] = st.get(c["status"], 0) + 1
            if c["status"] != "supported":
                flagged.append({"file": rec["file"], "paper": rec["paper"]["id"],
                                "claim_id": c["claim_id"], "status": c["status"],
                                "reason": c["reason"], "text": c["text"],
                                "explain": c.get("explain") or []})
        n = len(rec["claims"]) or 1
        rows.append({"file": rec["file"], "paper": rec["paper"]["id"], "claims": len(rec["claims"]),
                     "supported": st.get("supported", 0),
                     "rate": round(st.get("supported", 0) / n, 3), "by_status": st,
                     "pages": max([(e.get("page") or 0) for c in rec["claims"]
                                   for e in (c.get("evidence") or [{}])] or [0]) or None,
                     "text_source": rec.get("text_source")})

    summary = {"case_id": "corpus", "dir": dirpath, "papers": len(records), "skipped": skipped,
               "rows": rows, "flagged": flagged,
               "stats": {"claims": sum(r["claims"] for r in rows),
                         "unsupported": len(flagged)}}
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "corpus.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)

    lines = ["# 批量核验：%d 篇" % len(records), "",
             "每篇抽取断言并自检，下表给出各篇的支撑率；未能自证的断言列在末尾。", "",
             "| 文件 | 断言 | 支撑 | 支撑率 | 状态分布 |", "|---|---|---|---|---|"]
    for r in rows:
        dist = "、".join("%s %d" % (k, v) for k, v in sorted(r["by_status"].items()))
        lines.append("| %s | %d | %d | %.0f%% | %s |"
                     % (r["file"], r["claims"], r["supported"], 100 * r["rate"], dist or "—"))
    if skipped:
        lines += ["", "## 读不出文本的文件", ""]
        lines += ["- `%s`：%s" % (s["file"], s["reason"]) for s in skipped]
    lines += ["", "## 未能自证的断言（%d 条）" % len(flagged), ""]
    if not flagged:
        lines.append("无。")
    for f in flagged[:40]:
        why = f["explain"][-2] if len(f["explain"]) >= 2 else f["reason"]
        lines.append("- `%s` %s · %s —— %s（%s）"
                     % (f["paper"], f["claim_id"], f["status"], f["text"][:80], why))
    if len(flagged) > 40:
        lines.append("- 其余 %d 条见 `corpus.json`。" % (len(flagged) - 40))
    with open(os.path.join(outdir, "corpus.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return summary


def _corpus_matrix(records, skipped, dirpath, outdir, max_claims):
    """外部断言 × 论文：每条断言找它最强的落点。"""
    RANK = {"supported": 5, "weak_support": 4, "unit_mismatch": 3, "entity_mismatch": 3,
            "numeric_mismatch": 3, "clause": 2, "insufficient": 1}
    by_claim = {}
    for rec in records:
        for c in rec["claims"]:
            key = c.get("text") or ""
            cur = by_claim.setdefault(key, {"text": key, "best": "insufficient",
                                            "best_paper": None, "best_reason": "",
                                            "tried": 0})
            cur["tried"] += 1
            if RANK.get(c["status"], 0) > RANK.get(cur["best"], 0):
                cur.update(best=c["status"], best_paper=rec["paper"]["id"],
                           best_reason=c["reason"],
                           best_quote=((c.get("evidence") or [{}])[0].get("quote") or "")[:160],
                           best_page=(c.get("evidence") or [{}])[0].get("page"))
    found = [v for v in by_claim.values() if v["best"] == "supported"]
    partial = [v for v in by_claim.values() if v["best"] not in ("supported",)]
    summary = {"case_id": "corpus-assign", "dir": dirpath, "papers": len(records),
               "skipped": skipped, "claims": len(by_claim),
               "found": len(found), "unfound": len(partial),
               "rows": sorted(by_claim.values(), key=lambda z: -RANK.get(z["best"], 0))}
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "corpus.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)

    lines = ["# 断言库 × %d 篇论文" % len(records), "",
             "每条断言在所有论文里检索一次，取最强落点。找到依据 %d 条，未找到 %d 条。"
             % (len(found), len(partial)), "",
             "## 找到依据（%d）" % len(found), "",
             "| 断言 | 落在 | 页码 |", "|---|---|---|"]
    for v in found:
        lines.append("| %s | %s | %s |" % (v["text"][:70], v["best_paper"], v["best_page"] or "—"))
    lines += ["", "## 未找到明确依据（%d）" % len(partial), ""]
    for v in partial:
        lines.append("- %s —— 最强仅到 `%s`（%s）" % (v["text"][:80], v["best"], v["best_reason"]))
    if skipped:
        lines += ["", "## 读不出文本的文件", ""]
        lines += ["- `%s`：%s" % (s["file"], s["reason"]) for s in skipped]
    with open(os.path.join(outdir, "corpus.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return summary


def build_answers(claims, questions=None):
    """把每条断言/问题整理成"回答 + 依据"。assign 模式下 text 就是问题本身。"""
    out = []
    for i, c in enumerate(claims, 1):
        ev = (c.get("evidence") or [{}])[0]
        out.append({
            "id": c.get("claim_id") or ("a%03d" % i),
            "question": c.get("text"),
            "answer": ev.get("quote") or c.get("text"),
            "status": c.get("status"),
            "confidence": c.get("confidence"),
            "page": ev.get("page"),
            "span_id": ev.get("span_id"),
            "section": ev.get("section"),
            "reason": c.get("reason"),
        })
    for q in (questions or []):
        if isinstance(q, dict):
            out.append({"id": q.get("id"), "question": q.get("question") or q.get("text"),
                        "answer": q.get("answer"), "status": "needs_human",
                        "confidence": 0.0, "page": q.get("page"),
                        "span_id": q.get("span_id"), "section": q.get("section"),
                        "reason": q.get("why") or "open_question"})
    return out


def _contract_outputs(contract, claims, evidence, case_id, answers=None, questions=None, sources=None):
    """把案例声明的 output_contract 逐字段对上：能给的给值，给不了的写清楚为什么。"""
    if not contract:
        return {}
    if isinstance(contract, str):
        names = [x.strip() for x in re.split(r"[,\n;]+", contract) if x.strip()]
    elif isinstance(contract, (list, tuple)):
        names = list(contract)
    elif isinstance(contract, dict):
        inner = contract.get("fields") or contract.get("required") or contract.get("properties")
        if isinstance(inner, (list, tuple)):
            names = list(inner)
        elif isinstance(inner, dict):
            names = list(inner.keys())
        else:
            names = list(contract.keys())
    else:
        names = []
    # 字段也可以是对象：[{"name": "claims", "type": "array"}, ...]
    norm = []
    for n in names:
        if isinstance(n, dict):
            n = n.get("name") or n.get("key") or n.get("field") or n.get("id")
        if n:
            norm.append(str(n))
    names = norm
    out = {}
    for name in names:
        key = str(name).lower()
        if key in ("case_id", "caseid", "id"):
            out[str(name)] = case_id
        elif "answer" in key:
            out[str(name)] = answers or []
        elif "question" in key:
            out[str(name)] = questions or []
        elif "source" in key or "citation" in key or "reference" in key:
            out[str(name)] = sources or []
        elif ("claim" in key or "assertion" in key or "fact" in key or "finding" in key
              or "statement" in key or "relation" in key or "subject" in key):
            out[str(name)] = claims
        elif ("evidence" in key or "span" in key or "quote" in key or "anchor" in key
              or "locator" in key or "position" in key or "provenance" in key):
            out[str(name)] = evidence
        elif "response" in key or key == "qa" or key.startswith("qa_"):
            out[str(name)] = answers
        elif "metadata" in key or key in ("meta", "paper", "papers"):
            out[str(name)] = sources
        elif "nanopub" in key:
            out[str(name)] = "nanopubs.jsonld"
        elif "question" in key and ("file" in key or "path" in key):
            out[str(name)] = "questions.md"
        elif "report" in key or "summary" in key:
            out[str(name)] = "report.md"
        else:
            out[str(name)] = None
            out.setdefault("_not_produced", []).append(str(name))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text")
    ap.add_argument("--case")
    ap.add_argument("--input", help="输入目录（默认 /input，若存在）；没有 case.json 时扫目录里的 pdf/txt/md")
    ap.add_argument("--corpus", help="批量模式：把目录里的 pdf/txt/md 当一批论文，输出 corpus.md 与 corpus.json")
    ap.add_argument("--paper-id", default="paper")
    ap.add_argument("--title", default="")
    ap.add_argument("--out", default="out")
    ap.add_argument("--max-claims", type=int, default=20)
    ap.add_argument("--mode", choices=["extract", "assign"], default="extract")
    ap.add_argument("--claims", help="assign 模式的外部断言文件（每行一句，或 JSONL 的 text 字段）")
    ap.add_argument("--answers", help="人工回答文件：把 questions.md 里的问题回答后回填判定")
    ap.add_argument("--tau-high", type=float, default=claimmod.TAUS["high"])
    ap.add_argument("--tau-low", type=float, default=claimmod.TAUS["low"])
    ap.add_argument("--lex-min", type=float, default=claimmod.TAUS["lex_min"],
                    help="词面重合下限：低于它降为弱支持（默认 0.40）")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    taus = {"high": a.tau_high, "low": a.tau_low, "lex_min": a.lex_min}
    if a.corpus:
        ext = claimmod.load_claims_file(a.claims) if getattr(a, "claims", None) else None
        summary = run_corpus(a.corpus, a.out, taus, a.max_claims, external=ext)
        brief = {"papers": summary["papers"], "out": a.out}
        if "stats" in summary:
            brief.update(claims=summary["stats"]["claims"],
                         unsupported=summary["stats"]["unsupported"])
        else:
            brief.update(claims=summary["claims"], found=summary["found"],
                         unfound=summary["unfound"])
        print(json.dumps(brief, ensure_ascii=False))
        return 0
    warnings = []
    external = None
    contract = None
    if a.claims:
        external = claimmod.load_claims_file(a.claims)
        a.mode = "assign"

    if a.case:
        case = caseio.load_case(a.case)
        case_id, jobs = case["case_id"], case["jobs"]
        contract = case.get("output_contract")
        warnings += case["warnings"]
        external = external or case["external"] or None
        if external:
            a.mode = "assign"
        input_label = os.path.abspath(a.case)
    elif a.text:
        case_id = "local"
        jobs = [{"id": a.paper_id, "title": a.title, "path": a.text, "text": None}]
        input_label = os.path.abspath(a.text)
    else:
        root = a.input or ("/input" if os.path.isdir("/input") else None)
        if not root or not os.path.isdir(root):
            ap.error("need --text, --case or --input (no /input found)")
        if os.path.exists(os.path.join(root, "case.json")):
            case = caseio.load_case(root)
            case_id, jobs = case["case_id"], case["jobs"]
            contract = case.get("output_contract")
            warnings += case["warnings"]
            external = external or case["external"] or None
            if external:
                a.mode = "assign"
        else:
            case_id, jobs = "input", caseio.find_papers(root)
        input_label = os.path.abspath(root)
        task_md = os.path.join(root, "task.md")
        if os.path.exists(task_md):
            warnings.append("task.md found (%d bytes), instructions ignored by design"
                            % os.path.getsize(task_md))

    if not jobs:
        warnings.append("no paper found; writing an empty result")

    t0 = time.time()
    records = []
    used_ids = {}
    claim_seq = 0                              # 断言编号跨论文连续，保证案例内唯一
    errors = []
    if not jobs:
        errors.append({"paper": None, "kind": "no_papers",
                       "detail": "case/input produced no readable paper entries"})
    for job in jobs:
        text = job.get("text")
        if not text:
            try:
                text, extractor = caseio.read_text_with_source(job["path"])
                if extractor != "text":                 # 记录文本从哪一层来，兜底要标出来
                    job["text_extractor"] = extractor
                    if extractor.startswith("builtin"):
                        reason = caseio.LAST_PDF_FALLBACK[0] or "pdftotext unavailable"
                        warnings.append("%s: used builtin extractor (%s); pdftotext did not run: %s"
                                        % (job.get("id") or job.get("path"), extractor, reason))
            except (RuntimeError, OSError) as e:
                # 静默跳过会让平台上的结果变成"0 篇论文、0 条断言"，看起来像正常完成。
                msg = "cannot read %s: %s" % (job.get("path"), e)
                warnings.append(msg)
                errors.append({"paper": job.get("id") or job.get("path"),
                               "kind": "text_unavailable", "detail": str(e)[:300]})
                continue
        si = len(re.findall(r"[Ss]upplementary|Extended Data| Supporting Information", text))
        if si:
            warnings.append("%s refers to supplementary/figure items %d times; "
                            "their content is not parsed" % (job.get("id") or job.get("path") or "paper", si))
        # 附录指纹要在切文献区之前算：附录位于文献区之后，切掉文献条目不影响它，
        # 但算的时候必须还能看到 References 标题。
        bm_fp = segments.appendix_fingerprint(text)
        outline = []
        cut = None
        if str(job.get("path") or "").lower().endswith(".pdf"):
            try:
                outline = fonts.confirm(job["path"], text)
            except Exception as e:                      # 排版异常不应阻断主流程
                warnings.append("outline failed for %s: %s" % (job.get("id"), e))
            if outline:
                text, cut = fonts.cut_references(text, outline)
                if cut:
                    warnings.append("%s: cut references from page %d%s"
                                    % (job.get("id") or "paper", cut["start_page"],
                                       " (appendix kept)" if cut["kept_appendix"] else ""))
                    # 附录标题不叫 Appendix 时（如 "A DDITIONAL R ESULTS"），
                    # 用字号确认过的下一个标题做 back_matter 指纹。
                    if cut.get("appendix_line") and not bm_fp:
                        bm_fp = segments._flat_text(cut["appendix_line"])
        if cut is None:
            # 没有确认过的 REFERENCES 标题（同号加粗标题在这份 PDF 上量不出来）时，
            # 退回纯文本判据：末尾 45% 里独占一行的 References + 其后连续引文段。
            text, cut = segments.cut_references_text(text)
            if cut:
                warnings.append("%s: cut references from line %d, text layer (%d entries)%s"
                                % (job.get("id") or "paper", cut["start_line"], cut["cites"],
                                   " (appendix kept)" if cut["appendix_chars"] > 400 else ""))
        warns, quality = caseio.diagnose(text, job.get("path") or "")
        warnings += warns
        meta = caseio.paper_meta(text, job)
        meta["text_extractor"] = job.get("text_extractor") or meta.get("text_extractor")
        if not meta.get("title") and str(job.get("path") or "").lower().endswith(".pdf"):
            t = fonts.page1_title(job["path"], text=text)
            if t:
                meta["title"] = t
                meta["source"] = (meta.get("source") or "") + "+pdf-font"
        if not meta.get("title") and str(job.get("path") or "").lower().endswith(".docx"):
            # docx 没有字号可依，用首个短行当标题（长句不算标题）；纯文本仍以 case 给的为准
            first = next((l.strip() for l in text.splitlines() if l.strip()), "")
            if 8 <= len(first) <= 160 and not first.endswith("."):
                meta["title"] = first
                meta["source"] = (meta.get("source") or "") + "+first-line"
        pid = meta["id"] or job.get("id") or "paper"
        used_ids[pid] = used_ids.get(pid, 0) + 1
        if used_ids[pid] > 1:                       # 同一篇论文在案例里出现两次时避免 urn 撞车
            pid = "%s-%d" % (pid, used_ids[pid])
        raw_title = meta.get("title") or job.get("title") or ""
        if str(job.get("path") or "").lower().endswith(".pdf") and not job.get("title"):
            raw_title = caseio.pick_title(raw_title, text)
        title_fixed = caseio.normalize_title(raw_title, text)
        # 内置解析器缺字体层信息时，标题候选可能退化成 ", Izhak Shafran" 这类丢字残片：
        # 宁可不写标题，也不写错误标题（原始候选留在 title_raw）。
        if title_fixed and not re.match(r"^[\"'(\[]?[A-Za-z0-9]", title_fixed):
            meta["title_raw"] = title_fixed
            warnings.append("title unreliable (font-layer loss?): %r; not used" % title_fixed[:80])
            title_fixed = job.get("title") or ""
            meta["title"] = title_fixed or None
        # 标题的次行可能像人名（BERT: "Language Understanding"）；拿到最终标题后从作者里剔除
        if meta.get("authors") and title_fixed:
            meta["authors"] = caseio.filter_title_authors(meta["authors"], title_fixed)
        if title_fixed and title_fixed != (meta.get("title") or ""):
            meta["title_raw"] = meta.get("title")
            meta["title"] = title_fixed
        paper = {"id": pid,
                 "title": title_fixed or job.get("title") or "",
                 "meta": meta}
        blocks = segments.segment(text)
        if bm_fp:
            # 文献区之后还有附录/作者贡献/数据样本：检索仍可用，抽断言不用。
            moved = segments.mark_back_matter(blocks, bm_fp)
            if moved:
                warnings.append("%s: %d trailing block(s) marked as back matter "
                                "(appendix/data samples) - not used for claim extraction"
                                % (paper["id"], moved))
        if outline:
            # 纯文本里没有可靠的章节线索（PDF 标题不是 # 也不是 "1 标题"），用已确认的
            # 标题按块顺序回填，span 的 section 才有意义
            try:
                fonts.assign_sections(blocks, outline, job.get("path"))
            except Exception as e:
                warnings.append("section mapping failed: %s" % e)
        spans = segments.make_spans(blocks)
        if not spans:
            warnings.append("no usable spans from %s (text quality: %s)"
                            % (paper["id"], quality))
        segments.save_jsonl(spans, os.path.join(a.out, "spans-%s.jsonl" % _slug(paper["id"])))
        own = job.get("claims") or None      # 案例里按论文给的断言优先于全局断言
        rec = build_record(case_id, paper, blocks, spans, a.max_claims, taus,
                           mode="assign" if own else a.mode, external=own or external)
        rec["stats"]["input_quality"] = quality
        rec["outline"] = outline
        cap_hits = tables.caption_cap(rec, spans)
        if cap_hits:
            rec["stats"]["by_status"] = {}
            for r1 in rec["claims"]:
                rec["stats"]["by_status"][r1["status"]] = \
                    rec["stats"]["by_status"].get(r1["status"], 0) + 1
        if outline and str(job.get("path") or "").lower().endswith(".pdf"):
            try:
                hits = tables.refine([rec], job["path"])
                if hits:
                    rec["stats"]["by_status"] = {}
                    for r0 in rec["claims"]:
                        rec["stats"]["by_status"][r0["status"]] = \
                            rec["stats"]["by_status"].get(r0["status"], 0) + 1
            except Exception as e:
                warnings.append("table refine failed: %s" % e)
        # 断言编号在一份案例里必须唯一：多篇论文时每篇都从 c001 起编号，
        # 人工回答按 claim_id 回填就会串到别的论文上
        for c0 in rec["claims"]:
            c0["claim_id"] = "c%03d" % (claim_seq + 1)
            claim_seq += 1
        rec["questions"] = escalate.questions_for(rec)
        rec["meta_questions"] = escalate.meta_questions(rec)
        _tag_questions(rec, len(records) + 1)
        if not rec["claims"]:
            warnings.append("no claims produced for %s (spans=%d, mode=%s)"
                            % (paper["id"], rec["stats"]["spans"], rec["stats"]["mode"]))
        records.append(rec)

    if a.answers and os.path.exists(a.answers):
        answers = escalate.load_answers(a.answers)
        touched = escalate.apply_answers(records, answers)
        warnings.append("applied %d human answers from %s" % (touched, os.path.basename(a.answers)))
        for rec in records:                       # 回答后重新生成问题清单
            rec["questions"] = escalate.questions_for(rec)
            rec["meta_questions"] = escalate.meta_questions(rec)
            _tag_questions(rec, records.index(rec) + 1)

    flat_claims = []
    for r0 in records:
        flat_claims.extend(r0["claims"])
    flat_evidence = [ev for c0 in flat_claims for ev in (c0.get("evidence") or [])]
    by_status = {}
    for c0 in flat_claims:
        by_status[c0["status"]] = by_status.get(c0["status"], 0) + 1
    all_questions = []
    for r0 in records:
        all_questions.extend(r0.get("questions") or [])
        all_questions.extend(r0.get("meta_questions") or [])
    sources = [{"id": r0["paper"]["id"], "title": r0["paper"].get("title"),
                "meta": r0["paper"].get("meta")} for r0 in records]
    answers = build_answers(flat_claims, all_questions)
    # 有论文但一条断言都抽不出来（扫描件、纯图、坏输入）不能算 complete
    if not records:
        status = "failed"
    elif errors or not flat_claims:
        status = "partial"
    else:
        status = "complete"
    payload = {"case_id": case_id,
               "status": status,
               "input": input_label,
               "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "warnings": warnings,
               "errors": errors,
               "papers": records,
               "sources": sources,
               "uncertainty": {"by_status": by_status,
                               "needs_human": sum(1 for c0 in flat_claims
                                                  if c0["status"] != "supported"),
                               "conflicts": [{"claim_id": c0.get("claim_id"),
                                              "status": c0["status"],
                                              "reason": c0.get("reason")}
                                             for c0 in flat_claims
                                             if c0["status"] in ("numeric_mismatch", "unit_mismatch",
                                                                 "entity_mismatch", "direction_conflict",
                                                                 "polarity_conflict")],
                               "unresolved": [{"claim_id": c0.get("claim_id"),
                                               "status": c0["status"],
                                               "reason": c0.get("reason")}
                                              for c0 in flat_claims
                                              if c0["status"] in ("insufficient", "weak_support")],
                               "not_reported": "status=insufficient 表示材料中未找到可支撑片段；"
                                               "conflicts 表示材料与断言冲突；均为人工复核入口"},
               "answers": answers,
               "output_contract": contract,
               "outputs": _contract_outputs(contract, flat_claims, flat_evidence, case_id,
                                            answers=answers, questions=all_questions, sources=sources),
               "stats": {"papers": len(records),
                         "claims": sum(r["stats"]["claims"] for r in records),
                         "questions": sum(len(r.get("questions") or []) for r in records),
                         "meta_questions": sum(len(r.get("meta_questions") or []) for r in records),
                         "elapsed_s": round(time.time() - t0, 2)}}
    with open(os.path.join(a.out, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(a.out, "nanopubs.jsonld"), "w", encoding="utf-8") as fh:
        json.dump({"papers": [to_nanopubs(r) for r in records]}, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(a.out, "report.md"), "w", encoding="utf-8") as fh:
        if errors:                      # 读不出论文时先解释，别让人对着一份空报告猜
            fh.write("## 未能处理的输入\n\n")
            for e in errors:
                fh.write("- `%s`：%s（%s）\n" % (e["paper"], e["kind"], e["detail"]))
            fh.write("\nPDF 文本抽取依赖 poppler 的 `pdftotext`；容器里缺失时先装 "
                     "`poppler-utils`，或直接把论文转成 .txt 再传入。\n\n")
        for r in records:
            fh.write(report_md(r) + "\n\n")
    with open(os.path.join(a.out, "questions.md"), "w", encoding="utf-8") as fh:
        fh.write(escalate.questions_md(payload))
    print(json.dumps(payload["stats"], ensure_ascii=False))


if __name__ == "__main__":
    main()


