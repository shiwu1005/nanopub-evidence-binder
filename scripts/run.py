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


def _is_question_row(c):
    """是不是 case/task/外部问题行；论文正文里的 Question:/Answer: 行仍算论文内容。

    区分依据：case/task 问题会被打上 qid/question_kind；外部问题没有 source_span。
    从论文抽出的行有 source_span，即使句子以 Question:/Answer: 开头也不能当成任务问题。
    """
    c = c or {}
    if c.get("question_kind") or c.get("qid"):
        return True
    if c.get("source_span"):
        # 论文自己的 Q&A 段落（"Question: ... / Answer: ..."）是论文内容，
        # 不是 case/task 问题；其他正文里的疑问句仍按问题处理。
        if re.match(r"^\s*(?:question|answer|q|a)\s*(?:\d+)?\s*[:：]",
                    str(c.get("text") or ""), re.I):
            return False
        return claimmod.is_question(c.get("text"))
    return claimmod.is_question(c.get("text"))


def _overlay_claim_list(overlay):
    if not isinstance(overlay, dict):
        return None
    for root in (overlay, overlay.get("payload"), overlay.get("outputs")):
        if isinstance(root, dict):
            for key in ("claims", "assertions"):
                if isinstance(root.get(key), list):
                    return root[key]
    return None


def _norm_quote_text(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(s or "").lower())


def _normalize_agent_claims(claims, source_text, reserved_ids=()):
    """校验 Agent 重写的 claims: 必须有 text，且至少一条 evidence.quote 真在原文。"""
    src = _norm_quote_text(source_text)
    if not src or not isinstance(claims, list):
        return []
    reserved = {str(x) for x in reserved_ids if x}
    used = set(reserved)
    out = []
    for i, c in enumerate(claims, 1):
        if not isinstance(c, dict):
            continue
        text = str(c.get("text") or "").strip()
        if not text:
            continue
        evs = []
        for e in c.get("evidence") or []:
            if not isinstance(e, dict):
                continue
            quote = str(e.get("quote") or "").strip()
            nq = _norm_quote_text(quote)
            if not nq or nq not in src:
                continue
            ev = {"quote": quote}
            for k in ("page", "section", "span_id", "minimal_span", "marks", "marked"):
                if e.get(k) is not None:
                    ev[k] = e.get(k)
            evs.append(ev)
        if not evs:
            continue
        cid = str(c.get("claim_id") or "c%03d" % i)
        if cid in used:
            cid = "c%03d" % (900 + i)
        used.add(cid)
        try:
            conf = float(c.get("confidence", 0.85))
        except Exception:
            conf = 0.85
        row = {
            "claim_id": cid,
            "text": text,
            "status": str(c.get("status") or "supported"),
            "reason": str(c.get("reason") or "agent-refined claim"),
            "confidence": conf,
            "evidence": evs,
            "source_span": evs[0].get("span_id") or "agent",
            "section": evs[0].get("section") or "agent",
            "checks": {"agent_refined": True},
            "review_needed": bool(c.get("review_needed", False)),
        }
        if isinstance(c.get("checks"), dict):
            row["checks"].update(c["checks"])
        if c.get("claim_marks"):
            row["claim_marks"] = c["claim_marks"]
        if c.get("atoms"):
            row["atoms"] = c["atoms"]
        if c.get("atomic_of"):
            row["atomic_of"] = c["atomic_of"]
        out.append(row)
    return out


def _normalize_coverage(rows, source_text, questions):
    """校验 Agent 的覆盖矩阵；covered 行必须有可回查原文的 quote。"""
    src = _norm_quote_text(source_text)
    out, gaps = [], []
    if not isinstance(rows, list):
        return out, gaps
    seen_questions = set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        item = str(row.get("item") or row.get("text") or "").strip()
        if not item:
            continue
        q = str(row.get("question") or row.get("qid") or row.get("id") or "").strip()
        seen_questions.add(q)
        covered = row.get("covered")
        if covered is None:
            covered = str(row.get("status") or "").lower() in ("covered", "supported", "yes", "true")
        covered = bool(covered)
        priority = str(row.get("priority") or "medium").lower()
        evs = []
        for e in row.get("evidence") or []:
            if not isinstance(e, dict):
                continue
            quote = str(e.get("quote") or "").strip()
            nq = _norm_quote_text(quote)
            if not nq or nq not in src:
                continue
            ev = {"quote": quote}
            for k in ("page", "section", "span_id"):
                if e.get(k) is not None:
                    ev[k] = e.get(k)
            evs.append(ev)
        valid = covered and bool(evs)
        rec = {"question": q, "item": item, "priority": priority,
               "covered": covered, "valid": valid, "evidence": evs,
               "reason": str(row.get("reason") or "")}
        if not valid:
            rec["gap"] = True
            gaps.append(rec)
        out.append(rec)
    if out:
        for q in questions or []:
            qid = str(q.get("id") or q.get("qid") or "").strip()
            if qid and qid not in seen_questions:
                rec = {"question": qid, "item": "(no coverage rows)", "priority": "high",
                       "covered": False, "valid": False, "evidence": [],
                       "reason": "question has no coverage row", "gap": True}
                gaps.append(rec)
                out.append(rec)
    return out, gaps


def _tag_questions(rec, paper_no):
    """问题编号带上论文序号：多篇论文时 q01 会重名，看起来像编号冲突。"""
    for q in (rec.get("questions") or []) + (rec.get("meta_questions") or []):
        qid = str(q.get("qid") or "")
        if qid and not qid.startswith("p"):
            q["qid"] = "p%d-%s" % (paper_no, qid)


def _tag_case_questions(rec, qmap):
    """把 case/task.md 问题编号挂到对应断言行，answers 才能保留 input 的 qid。"""
    for c0 in rec.get("claims") or []:
        key = re.sub(r"\s+", " ", str(c0.get("text") or "")).strip()
        q = qmap.get(key)
        if q:
            c0["qid"] = q.get("id")
            c0["question_kind"] = q.get("kind") or "question"


def _extractive_task_answer(question, spans, kind):
    """对 summarize/list/extract 这类任务给"抽取式"答案：仍是原文句子 + 证据。

    翻译不在这里处理；没有可抽取句子时返回 (None, [])，由调用方标
    needs_agent/insufficient，不编造。
    """
    try:
        cands = claimmod.extract_claims(spans, max_claims=8)
    except Exception:
        cands = []
    qwords = {w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*",
                                             claimmod.qa_query(question))}
    scored = []
    for c in cands:
        text = str(c.get("text") or "")
        words = {w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", text)}
        overlap = len(words & qwords)
        scored.append((overlap + (0.25 if kind == "summarize" else 0.0), text, c))
    scored.sort(key=lambda x: (-x[0], len(x[1])))
    picked = []
    for _sc, text, c in scored:
        if text and (kind == "summarize" or not qwords or _sc > 0):
            picked.append((text, c))
        if len(picked) >= (3 if kind == "summarize" else 2):
            break
    if not picked:
        return None, []
    texts, evidence = [], []
    for text, c in picked:
        sid = c.get("source_span")
        sp = next((s for s in spans if s.get("id") == sid), None)
        if not sp:
            continue
        texts.append(text)
        ev = {"span_id": sid, "quote": text}
        if sp.get("page") is not None:
            ev["page"] = sp.get("page")
        if sp.get("section"):
            ev["section"] = sp.get("section")
        evidence.append(ev)
    return ("\n".join(texts) if texts and evidence else None), evidence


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
        elif claimmod.task_kind(c["text"]) == "translate":
            v = {"status": "insufficient", "reason": "translation_needs_agent",
                 "confidence": 0.0, "review_needed": True, "evidence": [],
                 "checks": {"overlap": 0.0, "numbers_missing": [],
                            "task_kind": "translate"},
                 "explain": ["翻译由执行模型完成；写入 agent_fields.json 后，"
                             "脚本会对译文做复核（translation_review）"],
                 "answer": None, "needs_agent": True}
        elif _is_question_row(c):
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
                v["qa_vector"] = qa.get("vector", 0.0)
                v["qa_vector_mode"] = qa.get("vector_mode")
                v["checks"] = {"numbers_missing": [], "polarity_same": True, "unit_conflicts": [],
                               "entity_missing": [], "overlap": qa.get("score", 0.0),
                               "margin": 0.0, "verbatim": True, "qa_score": qa.get("score"),
                               "qa_vector": qa.get("vector", 0.0),
                               "qa_vector_mode": qa.get("vector_mode")}
            elif claimmod.task_kind(c["text"]) in ("summarize", "list", "extract",
                                                   "describe", "explain", "compare",
                                                   "discuss", "task"):
                ans, evs = _extractive_task_answer(c["text"], spans,
                                                   claimmod.task_kind(c["text"]))
                if ans:
                    unit = {"id": evs[0].get("span_id"), "text": ans,
                            "page": evs[0].get("page"),
                            "section": evs[0].get("section")}
                    v = {"status": "supported", "reason": "extractive_task_answer",
                         "confidence": 0.6, "review_needed": True, "evidence": evs,
                         "checks": {"numbers_missing": [], "polarity_same": True,
                                    "unit_conflicts": [], "entity_missing": [],
                                    "overlap": 1.0, "margin": 0.0, "verbatim": True,
                                    "task_kind": claimmod.task_kind(c["text"])},
                         "explain": ["抽取式答案，未做跨句推理；原文片段可复核"],
                         "answer": ans}
                else:
                    v = {"status": "insufficient", "reason": "no_extractable_answer",
                         "confidence": 0.1, "review_needed": True, "evidence": [],
                         "checks": {"overlap": 0.0, "numbers_missing": []},
                         "explain": ["没有找到可抽取的答案句"],
                         "answer": None}
            else:
                v = {"status": "insufficient", "reason": "no_answering_span",
                     "confidence": 0.1, "review_needed": True, "evidence": [],
                     "checks": {"overlap": (qa or {}).get("score", 0.0), "numbers_missing": []},
                     "explain": ["问题里实词的覆盖率不足，没找到能回答的句子"],
                     "answer": None}
                if qa:
                    v["qa_vector"] = qa.get("vector", 0.0)
                    v["qa_vector_mode"] = qa.get("vector_mode")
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
        cands = []
        for x in external:
            if isinstance(x, dict):
                y = dict(x)
                y.setdefault("source_span", None)
                y.setdefault("section", "external")
                if y.get("text"):
                    cands.append(y)
            elif str(x).strip():
                cands.append({"text": str(x), "source_span": None, "section": "external"})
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
    claim_rows = [r for r in record["claims"] if not _is_question_row(r)]
    for r in claim_rows:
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
    claim_rows = [r for r in record["claims"] if not _is_question_row(r)]
    for r in claim_rows:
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
    need = sum(1 for r in claim_rows if r.get("review_needed"))
    q_count = len(record["claims"]) - len(claim_rows)
    lines += ["", "状态计数：`%s`" % json.dumps(record["stats"]["by_status"], ensure_ascii=False),
              "需人工复核：%d / %d 条（`review_needed=true`）" % (need, len(claim_rows))]
    if q_count:
        lines.append("问题行：%d 条（见 `result.json.answers`；不计入 claims/复核）" % q_count)
    lines.append("")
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
        kind = "question" if _is_question_row(c) else "claim"
        ans = c.get("answer")
        if ans is None:
            ans = ev.get("quote")
        if ans is None and kind != "question":
            ans = c.get("text")
        rec = {
            "id": c.get("qid") or c.get("claim_id") or ("a%03d" % i),
            "qid": c.get("qid"),
            "kind": kind,
            "question": c.get("text"),
            "answer": ans,
            "status": c.get("status"),
            "confidence": c.get("confidence"),
            "page": ev.get("page"),
            "span_id": ev.get("span_id"),
            "section": ev.get("section"),
            "reason": c.get("reason"),
            "needs_agent": bool(c.get("needs_agent")),
        }
        if c.get("qa_vector_mode"):
            rec["qa_vector"] = c.get("qa_vector")
            rec["qa_vector_mode"] = c.get("qa_vector_mode")
        out.append(rec)
    for q in (questions or []):
        if isinstance(q, dict):
            out.append({"id": q.get("id"), "question": q.get("question") or q.get("text"),
                        "kind": "open_question",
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


_CONTRACT_META = {
    "type", "properties", "required", "additionalproperties", "$schema", "title",
    "description", "items", "enum", "oneof", "anyof", "allof", "format", "minimum",
    "maximum", "minitems", "maxitems", "pattern", "default", "nullable", "const",
}


def _ck(name):
    """contract 字段名归一化：大小写、下划线、空格、连字符都不参与匹配。"""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(name).lower())


def _property_spec(v):
    """JSON Schema property 或嵌套的字段映射 → 统一 schema。"""
    if not isinstance(v, dict):
        return {}
    if not v:
        return {}
    if any(str(k).lower() in _CONTRACT_META for k in v):
        return v
    # {"payload": {"translation": "string"}} 这种没有 "type" 的嵌套字段映射
    return {"type": "object",
            "properties": {str(k): _property_spec(vv) for k, vv in v.items()}}


def _contract_spec(contract):
    """把平台可能下发的各种 output_contract 形状统一成 object/properties schema。"""
    if contract is None:
        return None
    if isinstance(contract, str):
        names = [x.strip() for x in re.split(r"[,\n;]+", contract) if x.strip()]
        return {"type": "object", "properties": {n: {} for n in names}}
    if isinstance(contract, list):
        props = {}
        for item in contract:
            if isinstance(item, str):
                if item.strip():
                    props[item.strip()] = {}
                continue
            if not isinstance(item, dict):
                continue
            name = (item.get("name") or item.get("key") or item.get("field")
                    or item.get("id"))
            if not name:
                continue
            spec = None
            for sk in ("schema", "spec", "definition", "field_schema"):
                if isinstance(item.get(sk), dict):
                    spec = item[sk]
                    break
            if spec is None:
                spec = {k: v for k, v in item.items()
                        if k not in ("name", "key", "field", "id", "required")}
            props[str(name)] = _property_spec(spec)
        return {"type": "object", "properties": props}
    if isinstance(contract, dict):
        for wrap in ("output_contract", "contract", "result_contract", "output_schema",
                     "schema", "expected_output"):
            if isinstance(contract.get(wrap), (dict, list, str)):
                return _contract_spec(contract[wrap])
        if isinstance(contract.get("properties"), dict):
            props = {str(k): _property_spec(v)
                     for k, v in contract["properties"].items()}
            root = {"type": contract.get("type") or "object", "properties": props}
            if isinstance(contract.get("required"), list):
                root["required"] = list(contract["required"])
                for n in root["required"]:
                    props.setdefault(str(n), {})
            return root
        if isinstance(contract.get("fields"), (dict, list)):
            sub = _contract_spec(contract["fields"])
            if sub is None:
                return None
            if isinstance(contract.get("required"), list):
                sub["required"] = list(dict.fromkeys(
                    (sub.get("required") or []) + list(contract["required"])))
                for n in contract["required"]:
                    (sub.setdefault("properties", {})).setdefault(str(n), {})
            return sub
        if isinstance(contract.get("required"), list):
            return {"type": "object",
                    "properties": {str(n): {} for n in contract["required"]}}
        # 普通字段映射 {"claims": "list", "answers": "..."}；跳过 schema 元键
        props = {}
        for k, v in contract.items():
            if str(k).lower() in _CONTRACT_META:
                continue
            props[str(k)] = _property_spec(v)
        return {"type": "object", "properties": props}
    return None


def _spec_type(spec):
    if not isinstance(spec, dict):
        return ""
    t = spec.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), t[0] if t else None)
    if isinstance(t, str) and t:
        return t
    if isinstance(spec.get("properties"), dict):
        return "object"
    if "items" in spec:
        return "array"
    return ""


def _deep_get(obj, path):
    cur = obj
    for p in path:
        if not isinstance(cur, dict) or p not in cur:
            return False, None
        cur = cur[p]
    return True, cur


def _overlay_value(ctx, path):
    for root in (ctx.get("overlay"), ctx.get("overlay_outputs")):
        if isinstance(root, dict):
            ok, v = _deep_get(root, path)
            if ok:
                return True, v
    return False, None


def _as_string(v):
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "\n".join(x for x in (_as_string(i) for i in v) if x)
    if isinstance(v, dict):
        for k in ("text", "answer", "sentence", "quote", "value"):
            if isinstance(v.get(k), (str, int, float)):
                return str(v[k])
        return json.dumps(v, ensure_ascii=False)[:2000]
    return ""


def _as_array(v):
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return [v]
    if v is None:
        return []
    return [v]


def _as_number(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:\.\d+)?", v)
        if m:
            return float(m.group(0)) if "." in m.group(0) else int(m.group(0))
    if isinstance(v, list) and v:
        return _as_number(v[0])
    return None


def _as_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "y")
    if isinstance(v, (int, float)):
        return bool(v)
    return None


def _adapt_scalar(v, spec):
    typ = _spec_type(spec)
    if typ == "string":
        return _as_string(v)
    if typ == "array":
        return _as_array(v)
    if typ == "object":
        return v if isinstance(v, dict) else {"text": _as_string(v)}
    if typ in ("integer", "number"):
        n = _as_number(v)
        return int(n) if typ == "integer" and isinstance(n, float) and n.is_integer() else n
    if typ == "boolean":
        return _as_bool(v)
    return v


def _needs_marker(spec, reason, ctx, path, name):
    ctx["needs_agent"].append({"field": ".".join(path), "name": name,
                               "reason": reason})
    ctx["needs_paths"].append(".".join(path))
    typ = _spec_type(spec)
    if typ == "array":
        return []
    if typ == "object":
        return {"status": "needs_agent", "reason": reason}
    if typ in ("integer", "number", "boolean"):
        return None
    return "__NEEDS_AGENT__: %s (see agent_guidance)" % reason


def _missing_marker(spec, ctx, path, name, reason="no deterministic mapping"):
    ctx["missing"].append({"field": ".".join(path), "name": name, "reason": reason})
    typ = _spec_type(spec)
    if typ == "array":
        return []
    if typ == "object":
        return {"status": "not_produced", "reason": reason}
    if typ in ("integer", "number", "boolean"):
        return None
    return ""


def _answer_text(ctx):
    qa = ctx.get("qa_answers") or []
    vals = []
    for a in qa:
        v = a.get("answer")
        if v:
            vals.append(_as_string(v))
    if vals:
        return "\n".join(vals)
    vals = []
    for a in (ctx.get("answers") or []):
        v = a.get("answer")
        if v:
            vals.append(_as_string(v))
    if vals:
        return "\n".join(vals[:5])
    return ""


def _summary_text(ctx):
    claims = ctx.get("claims") or []
    vals = []
    for c in claims:
        if c.get("status") in ("supported", "weak_support"):
            vals.append(_as_string(c.get("text")))
        if len(vals) >= 5:
            break
    if not vals:
        for c in claims[:5]:
            vals.append(_as_string(c.get("text")))
    return " ".join(v for v in vals if v)


def _needs_translation(ctx):
    src = (ctx.get("source_language") or "").lower()
    tgt = (ctx.get("target_language") or "").lower()
    if not tgt:
        return False
    src_zh = any(x in src for x in ("zh", "chinese", "中文")) or ctx.get("paper_is_zh")
    tgt_zh = any(x in tgt for x in ("zh", "chinese", "中文"))
    if src and tgt and src != tgt:
        return True
    if src_zh != tgt_zh and (src or ctx.get("paper_is_zh") is not None):
        return True
    return False


_SCOPE_SECTION_ALIASES = {
    "abstract": ("abstract", "summary", "摘要", "概要"),
    "introduction": ("introduction", "引言", "前言", "背景"),
    "methods": ("methods", "method", "methodology", "materials and methods",
                "experimental", "方法", "实验"),
    "results": ("results", "findings", "结果"),
    "discussion": ("discussion", "讨论"),
    "conclusion": ("conclusion", "conclusions", "结论"),
    "references": ("references", "bibliography", "参考文献"),
    "title": ("title", "标题"),
}
_SCOPE_WHOLE = re.compile(
    r"(whole\s+(?:paper|document|text)|entire\s+(?:paper|document|text)|"
    r"full\s+text|all\s+(?:pages|sections)|全文|整篇|全部材料|完整论文)", re.I)
_SCOPE_RESTRICT = re.compile(
    r"\b(?:only|just|restrict(?:ed)?|limited\s+to|exclude|excluding|except)\b|"
    r"只|仅|限于|排除|除了", re.I)


def _scope_string(scope, constraints):
    parts = []
    for v in list(scope or []) + list(constraints or []):
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
        elif isinstance(v, (list, tuple)):
            parts += [str(x).strip() for x in v if str(x).strip()]
    return " ".join(parts)


def _scope_pages(text):
    pages = set()
    pats = (
        r"(?:pages?|pp?\.?)\s*(\d+)(?:\s*[-–—~至到]\s*(\d+))?",
        r"第\s*(\d+)(?:\s*[-–—~至到]\s*(\d+))?\s*页",
        r"(?:first|前)\s*(\d+)\s*(?:pages?|页)",
    )
    for pat in pats:
        for m in re.finditer(pat, text, re.I):
            a = int(m.group(1))
            b = int(m.group(2) or m.group(1))
            if b < a:
                a, b = b, a
            if 0 < b - a <= 200 and a <= 200:
                pages.update(range(a, b + 1))
    return pages


def _scope_sections(text):
    found = set()
    low = text.lower()
    for canonical, aliases in _SCOPE_SECTION_ALIASES.items():
        if any(a in low for a in aliases):
            found.add(canonical)
    return found


def _scope_labels(spans, full_text):
    """取 span 的章节标签；纯文本没有章节字段时按全文标题位置回填（只用于范围过滤）。"""
    labels = [str(s.get("section") or "").strip().lower() for s in spans]
    if any(lbl and lbl != "front" for lbl in labels):
        return labels
    if not full_text:
        return labels
    heads = []
    # 只在行首识别标题，避免把正文里的 "results show" 当成章节。
    for m in re.finditer(r"(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?"
                         r"(abstract|摘要|introduction|引言|前言|methods?|方法|"
                         r"results?|结果|discussion|讨论|conclusions?|结论|"
                         r"references|参考文献)\s*[:：]?\s*$", full_text):
        word = m.group(1).lower()
        canon = "abstract" if word in ("abstract", "摘要") else \
                "introduction" if word in ("introduction", "引言", "前言") else \
                "methods" if word in ("methods", "method", "方法") else \
                "results" if word in ("results", "result", "结果") else \
                "discussion" if word in ("discussion", "讨论") else \
                "conclusion" if word in ("conclusion", "conclusions", "结论") else \
                "references"
        heads.append((m.start(), canon))
    if not heads:
        return labels
    pos = 0
    out = []
    for s, lbl in zip(spans, labels):
        t = str(s.get("text") or "").strip()
        idx = full_text.find(t, pos) if t else -1
        if idx >= 0:
            pos = idx + len(t)
        else:
            idx = pos
        sec = "front"
        for hp, name in heads:
            if hp <= idx:
                sec = name
            else:
                break
        out.append(lbl if lbl and lbl != "front" else sec)
    return out


def apply_evidence_scope(spans, scope, constraints, full_text=""):
    """把 case 的 evidence_scope/constraints 变成实际过滤。

    支持页码（pages 2-3 / 第 2-3 页 / 前 N 页）和章节（abstract/results/…）；
    “whole paper/全文”等价于不过滤。无法识别的范围不要假装已经执行：
    返回 applied=False 和 warning，由调用方写入 warnings。
    """
    text = _scope_string(scope, constraints)
    report = {"applied": False, "filtered": False, "scope": list(scope or []),
              "constraints": list(constraints or []), "total_spans": len(spans),
              "kept_spans": len(spans)}
    if not text or not spans:
        report["reason"] = "no scope or no spans"
        return spans, report
    pages = _scope_pages(text)
    sections = _scope_sections(text)
    if not pages and not sections:
        if _SCOPE_WHOLE.search(text) and not _SCOPE_RESTRICT.search(text):
            report.update(applied=True, mode="whole")
            return spans, report
        report["warning"] = "evidence scope not recognized; kept all spans"
        return spans, report
    labels = _scope_labels(spans, full_text)
    keep = []
    for s, label in zip(spans, labels):
        if pages and s.get("page") not in pages:
            continue
        if sections:
            ok = any(any(a in label for a in _SCOPE_SECTION_ALIASES[can])
                     for can in sections)
            if not ok:
                continue
        keep.append(s)
    report.update(applied=True, filtered=len(keep) != len(spans),
                  allowed_pages=sorted(pages), allowed_sections=sorted(sections),
                  kept_spans=len(keep), mode="filtered")
    if not keep:
        report.update(applied=False, filtered=False, kept_spans=len(spans),
                      warning="evidence scope matched 0 spans; kept all spans")
        return spans, report
    return keep, report


def _walk_translation_fields(obj, prefix=()):
    """找出 translation/译文 字段里的字符串叶子；跳过 review/instruction 等元字段。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if ("translat" in kl or "翻译" in str(k) or "译文" in str(k)):
                if any(x in kl for x in ("review", "instruction", "prompt", "note",
                                         "status", "needs_agent")):
                    continue
                yield from _string_leaves(v, prefix + (str(k),))
            elif isinstance(v, (dict, list)):
                yield from _walk_translation_fields(v, prefix + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, (dict, list)):
                yield from _walk_translation_fields(v, prefix + (str(i),))


def _string_leaves(obj, prefix=()):
    if isinstance(obj, str):
        if obj.strip():
            yield prefix, obj.strip()
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _string_leaves(v, prefix + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _string_leaves(v, prefix + (str(i),))


def _translation_model_review(overlay):
    """在 overlay 里找 translation_review/译文复核（可嵌套）。返回 (found, ok, issues)。"""
    if not isinstance(overlay, dict):
        return False, False, []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                kl = str(k).lower()
                if "translat" in kl and "review" in kl:
                    return True, v
                found, val = walk(v)
                if found:
                    return True, val
        elif isinstance(o, list):
            for v in o:
                found, val = walk(v)
                if found:
                    return True, val
        return False, None

    found, review = walk(overlay)
    if not found:
        return False, False, []
    if isinstance(review, bool):
        return True, review, [] if review else ["translation_review=false"]
    if isinstance(review, str):
        low = review.lower()
        if any(x in low for x in ("fail", "error", "不通过", "失败", "reject")):
            return True, False, [review]
        if any(x in low for x in ("pass", "ok", "通过", "合格", "approved")):
            return True, True, []
        return True, False, ["translation_review string not recognized"]
    if isinstance(review, dict):
        issues = review.get("issues") or review.get("problems") or []
        if isinstance(issues, str):
            issues = [issues]
        issues = [str(x) for x in issues if str(x).strip()]
        ok = review.get("ok")
        if ok is None:
            ok = review.get("passed")
        if ok is None:
            ok = review.get("verified")
        status = str(review.get("status") or "").lower()
        if ok is None and status:
            ok = status in ("pass", "passed", "ok", "okay", "approved", "通过", "合格")
        if isinstance(ok, str):
            ok = ok.lower() in ("true", "1", "yes", "pass", "passed", "ok", "okay",
                                "approved", "通过", "合格")
        if ok is None:
            ok = bool(review) and not issues
        return True, bool(ok) and not issues, issues
    if isinstance(review, list):
        if not review:
            return True, False, ["translation_review empty"]
        oks = []
        issues = []
        for item in review:
            if isinstance(item, dict):
                oks.append(bool(item.get("ok", item.get("passed", False))))
                for x in item.get("issues") or []:
                    issues.append(str(x))
            elif isinstance(item, bool):
                oks.append(item)
        return True, bool(oks) and all(oks) and not issues, issues
    return True, False, ["translation_review shape not recognized"]


def _audit_translation_text(text, ctx):
    issues = []
    checks = {}
    t = str(text or "").strip()
    if not t:
        return False, ["empty translation"], checks
    if re.search(r"__NEEDS_AGENT__|needs_agent|待翻译|未翻译", t, re.I):
        issues.append("translation contains placeholder")
    src = str(ctx.get("source_text") or "").strip()
    if src and re.sub(r"\s+", " ", t).strip() == re.sub(r"\s+", " ", src).strip():
        issues.append("translation is identical to source")
    tgt = str(ctx.get("target_language") or "").lower()
    zh = any(x in tgt for x in ("zh", "chinese", "中文"))
    en = bool(tgt) and not zh and any(x in tgt for x in ("en", "english", "英文"))
    cjk = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in t if ch.isascii() and ch.isalpha())
    checks.update(target_language=tgt or None, chars=len(t), cjk=cjk, latin=latin)
    if zh and cjk < max(2, int(len(t) * 0.08)):
        issues.append("target is Chinese but translation has too few CJK characters")
    if en and latin < max(2, int(len(t) * 0.10)):
        issues.append("target is English but translation has too few Latin letters")
    if len(t) < 8:
        issues.append("translation is too short")
    return not issues, issues, checks


def audit_translations(values, overlay, ctx):
    """翻译后复核：结构检查 + 模型写回的 translation_review。"""
    fields = []
    # contract 字段和 overlay 顶层都收集；按 (field,text) 去重。
    for root in (values or {}, overlay or {}):
        for path, text in _walk_translation_fields(root):
            fields.append((".".join(str(x) for x in path), text))
    seen, uniq = set(), []
    for field, text in fields:
        key = (field, text)
        if key not in seen:
            seen.add(key)
            uniq.append((field, text))
    if not uniq:
        return [], []
    found, review_ok, review_issues = _translation_model_review(overlay)
    reviews, needs = [], []
    for field, text in uniq:
        if "__NEEDS_AGENT__" in text:
            continue
        passed_text, issues, checks = _audit_translation_text(text, ctx)
        issues = list(issues)
        if not found:
            issues.append("translation_review_missing")
        elif not review_ok:
            issues += review_issues or ["translation_review_failed"]
        passed = passed_text and found and review_ok and not issues
        reviews.append({"field": field, "passed": bool(passed),
                        "checks": checks, "issues": issues,
                        "model_review": bool(found)})
        if not passed:
            needs.append({"field": field, "name": field.split(".")[-1],
                          "reason": "translation review failed: " +
                                    ("; ".join(issues) or "needs re-review")})
    return reviews, needs


def _language_note(ctx):
    lang = ctx.get("language") or {}
    bits = []
    for k in ("source_language", "source_lang", "target_language", "target_lang", "language"):
        if lang.get(k):
            bits.append("%s=%s" % (k, lang[k]))
    return "; ".join(bits)


def _structured_notes(ctx):
    return {"source": "scripts/run.py", "method": "rules_v1",
            "contract_fields": ctx.get("contract_fields") or [],
            "overlay_hash": ctx.get("overlay_hash") or "",
            "case_id": ctx.get("case_id")}


def _extract_answer_value(name, spec, ctx, path=None):
    """按字段名/类型挑一个值；不认识的字段返回 None。

    这只是"能确定给什么"的映射；返回 None 后由调用方决定是 placeholder 还是
    needs_agent。所有猜测都不改写原文，所有值都来自已抽取的断言/证据/元数据。
    """
    path = path or (name,)
    key = _ck(name)
    typ = _spec_type(spec)
    lang_note = _language_note(ctx)

    if key in ("caseid", "id", "uid", "sampleid", "taskid", "inputid") or "caseid" in key:
        return ctx.get("case_id")
    if "statusreason" in key or key in ("reason", "why", "explanation", "statusmessage"):
        return ctx.get("status_reason")
    if key in ("status", "runstatus", "resultstatus", "outcome", "state") or key.endswith("status"):
        return ctx.get("status")
    if key in ("warnings", "warning", "warn"):
        return ctx.get("warnings") or []
    if key in ("errors", "error"):
        return ctx.get("errors") or []
    if key in ("stats", "statistics", "metrics", "counts", "summary_stats"):
        return ctx.get("stats") or {}
    if key in ("generatedat", "createdat", "timestamp", "time", "runtime_timestamp"):
        return ctx.get("generated_at")
    if "targetlanguage" in key or key in ("targetlang", "targetlocale", "目标语言"):
        return (ctx.get("language") or {}).get("target_language") or \
               (ctx.get("language") or {}).get("target_lang")
    if "sourcelanguage" in key or key in ("sourcelang", "源语言"):
        return (ctx.get("language") or {}).get("source_language") or \
               (ctx.get("language") or {}).get("source_lang")
    if key == "language" or key == "lang" or key.endswith("language"):
        return _language_note(ctx)

    # 翻译/双语字段：没有确定性实现；overlay 已在外部优先处理
    if ("translat" in key or "bilingual" in key or key in ("译文", "翻译", "translatedtext")
            or "targettext" in key or "paralleltext" in key):
        if "glossary" in key or "术语" in key:
            return ctx.get("glossary")
        return _needs_marker(
            spec, "translation needs the executing Agent (target=%s%s)"
            % (ctx.get("target_language") or "unspecified",
               "; " + lang_note if lang_note else ""),
            ctx, path, name)

    # 嵌套对象里的通用字段名（answer.text / summary.text / translation.text 等）。
    # 这类名字脱离父字段就没有语义，必须按 path 的父名解释，不能一律当论文正文。
    if key in ("text", "content", "value", "sentence", "string", "body", "paragraph"):
        parent = _ck(path[-2]) if len(path) > 1 else ""
        if "translat" in parent:
            return _needs_marker(spec, "translation needs the executing Agent",
                                 ctx, path, name)
        if "summary" in parent or "abstract" in parent:
            val = _summary_text(ctx)
            if val and _needs_translation(ctx):
                ctx["needs_agent"].append({"field": ".".join(path), "name": name,
                                           "reason": "summary is in the source language; target "
                                                     "language is %s" % ctx.get("target_language")})
            return val or None
        if "answer" in parent or "qa" in parent or "response" in parent:
            val = _answer_text(ctx)
            if val and _needs_translation(ctx):
                ctx["needs_agent"].append({"field": ".".join(path), "name": name,
                                           "reason": "answer is in the source language; target "
                                                     "language is %s" % ctx.get("target_language")})
            return val or None
        if "task" in parent or "instruction" in parent:
            return (ctx.get("task") or {}).get("text") or ctx.get("instructions") or ""
        if "evidence" in parent or "quote" in parent:
            ev = ctx.get("evidence") or []
            return _as_string(ev[0].get("quote")) if ev else None
        return _answer_text(ctx) or _summary_text(ctx) or None

    # 摘要/概述
    if key in ("summary", "abstract", "overview", "tldr", "synopsis", "摘要", "概要", "总结") \
            or "summary" in key or "abstract" in key:
        if ("zh" in key or "chinese" in key or "中文" in key) and not ctx.get("paper_is_zh"):
            return _needs_marker(spec, "Chinese summary needs translation by the executing Agent",
                                 ctx, path, name)
        text = _summary_text(ctx)
        if text:
            if _needs_translation(ctx):
                ctx["needs_agent"].append({"field": ".".join(path), "name": name,
                                           "reason": "summary/answer is in the source language; "
                                                     "target language is %s" % ctx.get("target_language")})
            obj = {"text": text, "method": "extractive",
                   "language": ctx.get("source_language") or "unknown"}
            if typ == "object":
                return obj
            if typ == "array":
                return [obj]
            return text
        return None

    # 问题/答案
    if ("question" in key or key in ("queries", "tasks", "tasklist")) \
            and "answer" not in key and "response" not in key:
        qs = ctx.get("questions") or []
        if not typ:
            typ = "string" if key in ("question", "q") else "array"
        if typ == "string":
            return "\n".join(str(q.get("question") or "") for q in qs if q.get("question"))
        return qs
    if ("answer" in key or key in ("qa", "qaanswer", "finalanswer", "shortanswer",
                                   "response", "responses", "result", "results",
                                   "mainresult", "taskoutput", "output")):
        if "question" in key and "answer" not in key:
            return ctx.get("questions") or []
        if _needs_translation(ctx):
            ctx["needs_agent"].append({"field": ".".join(path), "name": name,
                                       "reason": "answer is in the source language; target "
                                                 "language is %s" % ctx.get("target_language")})
        if not typ:
            # 契约只写了字段名/说明时，用自然形状：单数 answer 给字符串，
            # 复数 answers/qa/responses 给数组，避免把 answer(s) 混成一个类型。
            typ = "string" if key in ("answer", "finalanswer", "shortanswer",
                                      "response", "result", "mainresult") else "array"
        if typ == "array":
            return (ctx.get("qa_answers") or ctx.get("answers") or [])
        if typ == "object":
            return {"answer": _answer_text(ctx),
                    "answers": ctx.get("qa_answers") or ctx.get("answers") or [],
                    "uncertainty": ctx.get("uncertainty") or {}}
        val = _answer_text(ctx)
        if val:
            return val
        if ctx.get("qa_answers") or ctx.get("questions"):
            return _needs_marker(spec, "question has no supported answering span; "
                                 "the executing Agent can answer from the source",
                                 ctx, path, name)
        return None

    # 断言/纳米出版物
    if "nanopub" in key:
        qtexts = {str(c.get("text") or "") for c in (ctx.get("claims") or [])
                  if c.get("question_kind") or c.get("qid")}
        return [n for n in (ctx.get("nanopubs") or [])
                if (n.get("assertion") or {}).get("text") not in qtexts]
    if ("claim" in key or "assert" in key or "finding" in key or "fact" in key
            or "statement" in key or "relation" in key or "triple" in key
            or key in ("subject", "predicate", "object") or key in ("论断", "断言", "结论")):
        val = [c for c in (ctx.get("claims") or [])
               if not (c.get("question_kind") or c.get("qid")
                       or _is_question_row(c))]
        if typ == "string":
            vals = [_as_string(c.get("text")) for c in val
                    if isinstance(c, dict) and c.get("text")]
            return "\n".join(vals[:20])
        return val

    # 证据/引用/定位
    if ("evidence" in key or "quote" in key or "span" in key or "anchor" in key
            or "locator" in key or "citation" in key or "引用" in key or "证据" in key):
        val = ctx.get("evidence") or []
        if typ == "string":
            vals = [_as_string(e.get("quote")) for e in val
                    if isinstance(e, dict) and e.get("quote")]
            return "\n".join(vals[:20])
        return val

    # 来源/元数据
    if ("source" in key or key in ("provenance", "metadata", "meta", "paper",
                                   "paperinfo", "document", "reference", "references",
                                   "bibliography", "citation") or "metadata" in key
            or key in ("来源", "元数据", "文献")):
        val = ctx.get("sources") or []
        if not typ:
            typ = "object" if key in ("source", "metadata", "meta", "paper",
                                      "paperinfo", "document") else "array"
        if typ == "string":
            return "\n".join(str(s.get("title") or s.get("id") or "") for s in val
                             if isinstance(s, dict))
        if typ == "object":
            return val[0] if val else {}
        return val

    if "constraint" in key or "requirement" in key or "rule" in key or key == "constraints":
        return ctx.get("constraints") or []
    if ("scope" in key or "evidence_scope" in key or "evidencerange" in key
            or "grading" in key or "boundary" in key or "limit" in key):
        return ctx.get("scope") or []

    if ("uncertain" in key or "conflict" in key or "unresolved" in key
            or "missing" in key or "notreported" in key or "gap" in key
            or "limitation" in key or "uncertain" in key or "不确定" in key):
        if "uncertain" in key and typ == "array":
            u = ctx.get("uncertainty") or {}
            return list(u.get("unresolved") or []) + list(u.get("conflicts") or [])
        if "conflict" in key:
            return (ctx.get("uncertainty") or {}).get("conflicts") or []
        if "unresolved" in key or "notreported" in key or "missing" in key or "gap" in key:
            return (ctx.get("uncertainty") or {}).get("unresolved") or []
        return ctx.get("uncertainty") or {}

    if ("quality" in key or "check" in key or "verif" in key or "validate" in key
            or "audit" in key):
        return ctx.get("checks") or {}
    if ("change" in key or "changelog" in key or "history" in key or "edit" in key
            or "revision" in key):
        return ctx.get("change_records") or []
    if ("method" in key or "approach" in key or "process" in key or "pipeline" in key
            or "workflow" in key):
        return ctx.get("method") or {}
    if ("instruction" in key or "task" in key or "prompt" in key or "brief" in key
            or "guidance" in key):
        task = ctx.get("task") or {}
        if isinstance(task, dict) and task.get("text"):
            return task.get("text")
        return ctx.get("instructions") or ""
    if ("artifact" in key or "file" in key or "export" in key or "deliverable" in key
            or key in ("产物", "文件")):
        return ctx.get("output_files") or []
    if ("report" in key or "notes" in key or "review" in key):
        return ctx.get("report_path") or "report.md"
    if key in ("title", "papertitle", "标题"):
        return ctx.get("paper_title")
    if key in ("authors", "author", "作者"):
        return ctx.get("paper_authors") or []
    if key in ("year", "年份"):
        return ctx.get("paper_year")
    if key in ("doi", "doiid"):
        return ctx.get("paper_doi")
    if key in ("version", "版本"):
        return ctx.get("paper_version")
    if "glossary" in key or key in ("terms", "term", "术语", "术语表"):
        return ctx.get("glossary") or []
    if key in ("input", "material", "path", "filepath", "素材", "材料"):
        return ctx.get("input")
    if key in ("summarytext",):
        return _summary_text(ctx)
    return None


_ITEM_ALIASES = {
    "id": ("claimid", "qid", "spanid", "sourceid", "blockid", "paperid", "docid"),
    "claimid": ("id",),
    "text": ("claim", "statement", "sentence", "content"),
    "claim": ("text",),
    "statement": ("text",),
    "quote": ("quote", "text", "evidence"),
    "evidence": ("evidence", "evidences", "support"),
    "status": ("status", "verdict"),
    "confidence": ("confidence", "score"),
    "page": ("page", "page_number"),
    "section": ("section", "chapter"),
    "spanid": ("spanid", "blockid"),
    "name": ("name", "title", "id"),
}


def _item_lookup(item, child):
    want = _ck(child)
    for k, v in item.items():
        if _ck(k) == want:
            return True, v
    for alias in _ITEM_ALIASES.get(want, ()):
        for k, v in item.items():
            if _ck(k) == alias:
                return True, v
    return False, None


def _adapt_array(items, item_spec, ctx, path):
    """数组元素若声明了 items schema，做一层轻量字段映射（不猜语义）。"""
    if not isinstance(item_spec, dict) or not item_spec:
        return items
    typ = _spec_type(item_spec)
    if typ in ("string", "number", "integer", "boolean"):
        return [ _adapt_scalar(x, item_spec) for x in items ]
    props = item_spec.get("properties")
    if typ != "object" or not isinstance(props, dict):
        return items
    out = []
    for item in items:
        if not isinstance(item, dict):
            out.append(item)
            continue
        obj = {}
        for child, cs in props.items():
            ok, v = _item_lookup(item, child)
            if ok:
                obj[child] = _adapt_scalar(v, cs if isinstance(cs, dict) else {})
            elif child in (item_spec.get("required") or []):
                obj[child] = _missing_marker(
                    cs if isinstance(cs, dict) else {}, ctx, path + ("[]", child),
                    child, "item lacks %s" % child)
        out.append(obj)
    return out


def _fill_node(name, spec, path, ctx):
    spec = spec if isinstance(spec, dict) else {}
    ok, ov = _overlay_value(ctx, path)
    if ok:
        ctx["overlay_used"].append(".".join(path))
        return _adapt_scalar(ov, spec)
    props = spec.get("properties")
    typ = _spec_type(spec)
    if typ == "object":
        props = dict(props) if isinstance(props, dict) else {}
        for need in (spec.get("required") or []):
            props.setdefault(str(need), {})
    if isinstance(props, dict) and props and typ in ("", "object"):
        obj = {}
        for child, cs in props.items():
            obj[child] = _fill_node(child, cs if isinstance(cs, dict) else {},
                                    path + (str(child),), ctx)
        return obj
    val = _extract_answer_value(name, spec, ctx, path)
    if val is None:
        return _missing_marker(spec, ctx, path, name)
    if typ == "array" or "items" in spec:
        arr = _as_array(val)
        return _adapt_array(arr, spec.get("items"), ctx, path)
    if typ == "object" and not isinstance(val, dict):
        return {"value": val}
    return _adapt_scalar(val, spec)


def _fill_contract(contract, ctx):
    spec = _contract_spec(contract)
    if not spec:
        return {}, [], [], []
    ctx["missing"] = []
    ctx["needs_agent"] = []
    ctx["needs_paths"] = []
    ctx["overlay_used"] = []
    props = spec.get("properties") or {}
    values = {}
    for name, child in props.items():
        values[name] = _fill_node(str(name), child, (str(name),), ctx)
    if "case_id" in values:
        # overlay 不能改输入标识；契约的其他字段可以覆盖。
        values["case_id"] = ctx.get("case_id")
    def dedupe(items):
        seen, out = set(), []
        for it in items:
            key = (it.get("field"), it.get("name"), it.get("reason")) \
                if isinstance(it, dict) else str(it)
            if key not in seen:
                seen.add(key)
                out.append(it)
        return out
    return values, dedupe(ctx["missing"]), dedupe(ctx["needs_agent"]), \
        list(ctx["overlay_used"])


def _deep_merge_into(dst, src, path=()):
    """把 overlay 里尚未被契约填充覆盖的值也并入（用于额外字段/嵌套覆盖）。"""
    if not isinstance(src, dict):
        return
    for k, v in src.items():
        if k in ("output_contract", "outputs", "papers", "stats", "warnings", "errors",
                 "input", "generated_at", "case_id"):
            continue
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge_into(dst[k], v, path + (k,))
        else:
            dst[k] = v
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text")
    ap.add_argument("--case")
    ap.add_argument("--input", help="输入目录（默认 /input，若存在）；没有 case.json 时扫目录里的 pdf/txt/md")
    ap.add_argument("--corpus", help="批量模式：把目录里的 pdf/txt/md 当一批论文，输出 corpus.md 与 corpus.json")
    ap.add_argument("--paper-id", default="paper")
    ap.add_argument("--title", default="")
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-claims", type=int, default=20)
    ap.add_argument("--mode", choices=["extract", "assign"], default="extract")
    ap.add_argument("--claims", help="assign 模式的外部断言文件（每行一句，或 JSONL 的 text 字段）")
    ap.add_argument("--answers", help="人工回答文件：把 questions.md 里的问题回答后回填判定")
    ap.add_argument("--agent-fields",
                    help="执行 Agent 补写的契约字段 JSON（overlay）；合并后重跑以保留全部字段")
    ap.add_argument("--embedding-backend", choices=["local", "web", "tfidf"],
                    default=None,
                    help="显式选择 embedding 后端；必须由用户确认 local 或 web，默认本地 TF-IDF")
    ap.add_argument("--tau-high", type=float, default=claimmod.TAUS["high"])
    ap.add_argument("--tau-low", type=float, default=claimmod.TAUS["low"])
    ap.add_argument("--lex-min", type=float, default=claimmod.TAUS["lex_min"],
                    help="词面重合下限：低于它降为弱支持（默认 0.40）")
    a = ap.parse_args()
    if a.embedding_backend:
        os.environ["NANOPUB_EMBED_BACKEND"] = a.embedding_backend

    if not a.out:
        a.out = "/app/output" if os.path.isdir("/app") else "out"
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
    case_questions = []
    case_claims = []
    task_info = {}
    case_instructions = []
    constraints = []
    scope = []
    glossary = None
    language = {}
    overlay = None
    overlay_path = a.agent_fields
    if overlay_path and os.path.exists(overlay_path):
        try:
            with open(overlay_path, "r", encoding="utf-8-sig") as fh:
                obj_ov = json.load(fh)
            if isinstance(obj_ov, dict):
                overlay = obj_ov
            else:
                warnings.append("agent-fields is not a JSON object; ignored")
        except Exception as e:
            warnings.append("cannot read agent-fields %s: %s" % (overlay_path, e))
    elif overlay_path:
        warnings.append("agent-fields not found: %s" % overlay_path)
    if a.claims:
        external = claimmod.load_claims_file(a.claims)
        a.mode = "assign"

    if a.case:
        case = caseio.load_case(a.case)
        case_id, jobs = case["case_id"], case["jobs"]
        contract = case.get("output_contract")
        case_questions = case.get("questions") or []
        case_claims = case.get("claims") or []
        task_info = case.get("task") or {}
        case_instructions = case.get("instructions") or []
        constraints = case.get("constraints") or []
        scope = case.get("scope") or []
        glossary = case.get("glossary")
        language = case.get("language") or {}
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
            case_questions = case.get("questions") or []
            case_claims = case.get("claims") or []
            task_info = case.get("task") or {}
            case_instructions = case.get("instructions") or []
            constraints = case.get("constraints") or []
            scope = case.get("scope") or []
            glossary = case.get("glossary")
            language = case.get("language") or {}
            warnings += case["warnings"]
            external = external or case["external"] or None
            if external:
                a.mode = "assign"
        else:
            case_id, jobs = "input", caseio.find_papers(root)
        input_label = os.path.abspath(root)
        task_md = os.path.join(root, "task.md")
        if not task_info and os.path.exists(task_md):
            try:
                task_text = caseio.read_text_any(task_md)
                tq = caseio._task_questions(task_text)
                tc, tcs = caseio._task_contract(task_text)
                task_info = {"path": task_md, "text": task_text,
                             "bytes": len(task_text), "questions": tq,
                             "contract_source": tcs}
                if tc and not contract:
                    contract = tc
                if tq:
                    case_questions = tq
                    ext_q = [q["question"] for q in tq]
                    external = list(external or []) + [q for q in ext_q
                                                       if q not in (external or [])]
                    if external:
                        a.mode = "assign"
            except Exception as e:
                warnings.append("cannot read task.md: %s" % e)

    if task_info.get("text"):
        warnings.append("task.md found (%d bytes); instructions parsed" % task_info["bytes"])
        if task_info.get("questions"):
            warnings.append("task.md supplied %d question(s)/task(s)"
                            % len(task_info["questions"]))

    # 平台式路径下，若执行 Agent 已按 agent_guidance 写好 /app/work/agent_fields.json，
    # 即使没有显式 --agent-fields 也自动合并；case_id 不匹配时拒绝，避免跨案例串用。
    if overlay is None and not overlay_path and \
            os.path.abspath(a.out) == "/app/output" and \
            os.path.isfile("/app/work/agent_fields.json"):
        cand = "/app/work/agent_fields.json"
        try:
            with open(cand, "r", encoding="utf-8-sig") as fh:
                obj_ov = json.load(fh)
            if isinstance(obj_ov, dict):
                ov_cid = obj_ov.get("case_id")
                if ov_cid is not None and str(ov_cid) != str(case_id):
                    warnings.append("ignored %s: case_id %r does not match %r"
                                    % (cand, ov_cid, case_id))
                else:
                    overlay, overlay_path = obj_ov, cand
                    warnings.append("auto-loaded agent fields from %s" % cand)
            else:
                warnings.append("ignored %s: not a JSON object" % cand)
        except Exception as e:
            warnings.append("cannot read auto agent-fields %s: %s" % (cand, e))

    qmap = {}
    for q in (case_questions or []):
        key = re.sub(r"\s+", " ", str(q.get("question") or "")).strip()
        if key:
            qmap[key] = q

    if not jobs:
        warnings.append("no paper found; writing an empty result")

    t0 = time.time()
    records = []
    record_paths = []
    used_ids = {}
    source_texts = []
    scope_reports = []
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
        spans_total = len(spans)
        spans, scope_report = apply_evidence_scope(spans, scope, constraints, text)
        scope_report["paper"] = paper["id"]
        scope_reports.append(scope_report)
        if scope_report.get("warning"):
            warnings.append("%s: %s" % (paper["id"], scope_report["warning"]))
        if not spans:
            warnings.append("no usable spans from %s (text quality: %s)"
                            % (paper["id"], quality))
        source_texts.append(text)
        segments.save_jsonl(spans, os.path.join(a.out, "spans-%s.jsonl" % _slug(paper["id"])))
        own = job.get("claims") or None      # 案例里按论文给的断言优先于全局断言
        extra_q = [{"text": q.get("question"), "source_span": None, "section": "question"}
                   for q in (case_questions or []) if q.get("question")]
        if own:
            if extra_q:
                own = list(own) + extra_q
            rec_mode, rec_external = "assign", own
        elif external:
            ext_texts = [x.get("text") if isinstance(x, dict) else str(x) for x in external]
            nonq = [t for t in ext_texts if t and not claimmod.is_question(t)]
            if case_questions and not case_claims and not nonq:
                # 只给问题不代表只做问答：仍从论文抽科学断言（供 assertions/nanopub），
                # 同时把问题放在候选尾部走问答分支。
                base_claims = claimmod.extract_claims(spans, max_claims=a.max_claims)
                rec_external = list(base_claims) + \
                    [{"text": t, "source_span": None, "section": "question"}
                     for t in ext_texts if t]
                rec_mode = "extract"
            else:
                rec_mode, rec_external = "assign", external
        else:
            rec_mode, rec_external = a.mode, None
        rec = build_record(case_id, paper, blocks, spans, a.max_claims, taus,
                           mode=rec_mode, external=rec_external)
        rec["stats"]["input_quality"] = quality
        rec["stats"]["scope_filter"] = scope_report
        rec["stats"]["spans_total"] = spans_total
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
        _tag_case_questions(rec, qmap)
        # stats 的 claims 只数科学断言；case/task 问题行仍保留在 claims/answers
        # 供回答和溯源，但不计入 claim 统计（与顶层 uncertainty 对齐）。
        nonq_claims = [c0 for c0 in rec["claims"] if not _is_question_row(c0)]
        rec["stats"]["claims"] = len(nonq_claims)
        rec["stats"]["by_status"] = {}
        for c0 in nonq_claims:
            rec["stats"]["by_status"][c0["status"]] = \
                rec["stats"]["by_status"].get(c0["status"], 0) + 1
        if not rec["claims"]:
            warnings.append("no claims produced for %s (spans=%d, mode=%s)"
                            % (paper["id"], rec["stats"]["spans"], rec["stats"]["mode"]))
        records.append(rec)
        record_paths.append(job.get("path"))

    agent_claims_used = 0
    overlay_claims = _overlay_claim_list(overlay)
    if overlay_claims is not None:
        if len(records) != 1:
            warnings.append("agent claims ignored: expected one paper, got %d" % len(records))
        else:
            rec0 = records[0]
            qrows = [c0 for c0 in rec0["claims"] if _is_question_row(c0)]
            reserved = [c0.get("claim_id") for c0 in qrows]
            refined = _normalize_agent_claims(overlay_claims, source_texts[0] if source_texts else "",
                                              reserved)
            if refined:
                rec0["claims"] = refined + qrows
                rec0["stats"]["claims"] = len(refined)
                rec0["stats"]["by_status"] = {}
                for c0 in refined:
                    rec0["stats"]["by_status"][c0["status"]] = \
                        rec0["stats"]["by_status"].get(c0["status"], 0) + 1
                agent_claims_used = len(refined)
                warnings.append("used %d agent-refined claims" % len(refined))
            else:
                warnings.append("agent claims rejected: no claim passed evidence quote validation")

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
    claim_rows = [c0 for c0 in flat_claims if not _is_question_row(c0)]
    by_status = {}
    for c0 in claim_rows:
        by_status[c0["status"]] = by_status.get(c0["status"], 0) + 1
    all_questions = []
    for r0 in records:
        all_questions.extend(r0.get("questions") or [])
        all_questions.extend(r0.get("meta_questions") or [])
    sources = [{"id": r0["paper"]["id"], "title": r0["paper"].get("title"),
                "meta": r0["paper"].get("meta")} for r0 in records]
    answers = build_answers(flat_claims, all_questions)
    # 契约 answers/Answer 视图只放真正的问题式回答；escalate 生成的开放式
    # 复核问题仍保留在 answers / papers[].questions，不混进契约答案。
    qa_answers = [a for a in answers if a.get("kind") == "question"]
    paper0 = records[0]["paper"] if records else {}
    meta0 = paper0.get("meta") or {}
    quality0 = ((records[0].get("stats") or {}).get("input_quality") or {}) if records else {}
    paper_is_zh = (quality0.get("cjk_ratio") or 0.0) >= 0.25
    source_language = (language.get("source_language") or language.get("source_lang")
                       or ("zh" if paper_is_zh else "en"))
    target_language = (language.get("target_language") or language.get("target_lang") or "")
    generated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    nanopubs_all = []
    for r0 in records:
        nanopubs_all.extend(to_nanopubs(r0).get("nanopubs") or [])
    output_files = ["result.json", "nanopubs.jsonld", "report.md", "questions.md"]
    checks = {"claims_total": len(claim_rows),
              "claims_supported": by_status.get("supported", 0),
              "claims_insufficient": by_status.get("insufficient", 0),
              "warnings": len(warnings), "errors": len(errors),
              "per_status": by_status}
    method = {"name": "nanopub-evidence-binder", "rules": "rules_v1",
              "model_calls": 0, "retrieval": "hybrid(0.6vec+0.4lex)",
              "qa": "sentence matching + focus gate",
              "contract": "deterministic fill; model-only fields via --agent-fields overlay"}
    uncertainty = {"by_status": by_status,
                   "needs_human": sum(1 for c0 in claim_rows if c0["status"] != "supported"),
                   "conflicts": [{"claim_id": c0.get("claim_id"),
                                  "status": c0["status"], "reason": c0.get("reason")}
                                 for c0 in claim_rows
                                 if c0["status"] in ("numeric_mismatch", "unit_mismatch",
                                                     "entity_mismatch", "direction_conflict",
                                                     "polarity_conflict")],
                   "unresolved": [{"claim_id": c0.get("claim_id"),
                                   "status": c0["status"], "reason": c0.get("reason")}
                                  for c0 in claim_rows
                                  if c0["status"] in ("insufficient", "weak_support")],
                   "not_reported": "status=insufficient 表示材料中未找到可支撑片段；"
                                   "conflicts 表示材料与断言冲突；均为人工复核入口"}

    # 有论文但一条断言都抽不出来（扫描件、纯图、坏输入）不能算 complete
    if not records:
        base_status = "failed"
    elif errors or not claim_rows:
        base_status = "partial"
    else:
        base_status = "complete"
    change_records = [{"action": "extract_and_verify",
                       "tool": "scripts/run.py", "input": input_label,
                       "case_id": case_id, "papers": len(records),
                       "claims": len(claim_rows), "contract": bool(contract),
                       "notes": "deterministic extraction; no model calls"}]
    if overlay:
        change_records.append({"action": "merge_agent_fields",
                               "tool": "scripts/run.py", "source": overlay_path,
                               "keys": sorted(overlay.keys())})
    if agent_claims_used:
        change_records.append({"action": "agent_claim_refinement",
                               "tool": "scripts/run.py", "claims": agent_claims_used,
                               "note": "overlay claims validated against source quotes"})

    def _status_reason(st, missing_n=0, needs_n=0, unresolved_n=0):
        if st == "failed":
            return "没有可读论文或没有产出断言；见 errors/warnings"
        if st == "partial":
            bits = []
            if errors:
                bits.append("%d 个材料读取错误" % len(errors))
            if not claim_rows:
                bits.append("未抽出断言")
            if missing_n:
                bits.append("%d 个契约字段无法确定性产出" % missing_n)
            if needs_n:
                bits.append("%d 个字段需要执行 Agent 补写" % needs_n)
            if unresolved_n:
                bits.append("%d 个问题尚未有有依据的回答" % unresolved_n)
            return "；".join(bits) or "部分完成"
        return "全部契约字段已产出；%d 条断言，%d 条 supported" % (
            len(claim_rows), by_status.get("supported", 0))

    def _overlay_answers():
        """返回 (是否有全局 answers 数组, 是否有 translation, 是否有单个 answer)。"""
        flags = {"list": False, "translation": False, "answer": False}
        if not isinstance(overlay, dict):
            return flags

        def walk(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    kl = str(k).lower()
                    if "translat" in kl:
                        flags["translation"] = True
                    if kl in ("answers", "qa", "responses", "qa_answers") and isinstance(v, list):
                        flags["list"] = True
                    if kl in ("answer", "final_answer", "short_answer", "response") and isinstance(v, str):
                        flags["answer"] = True
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(overlay)
        return flags

    def _unresolved_questions():
        flags = _overlay_answers()
        blob = json.dumps(overlay or {}, ensure_ascii=False)
        pending = []
        for a0 in qa_answers:
            if a0.get("kind") != "question":
                continue
            if a0.get("needs_agent") or a0.get("answer") in (None, "") or \
                    a0.get("status") in ("insufficient",):
                pending.append(a0)
        if flags["list"]:
            return []
        # 只给了一个 answer 字符串时，只有"恰好一道未答问题"才认为被覆盖；
        # 翻译任务则看 translation 字段是否出现，避免把别的问题也一并放过。
        if flags["answer"] and len(pending) == 1:
            return []
        out = []
        for a0 in pending:
            qid = str(a0.get("qid") or a0.get("id") or "")
            if flags["translation"] and a0.get("reason") == "translation_needs_agent":
                continue
            if qid and qid in blob:
                continue
            out.append(a0)
        return out

    unresolved_q = _unresolved_questions()
    if unresolved_q:
        uncertainty["needs_human"] += len(unresolved_q)
        for a0 in unresolved_q:
            uncertainty["unresolved"].append({
                "claim_id": a0.get("qid") or a0.get("id"),
                "status": "unresolved_question",
                "reason": a0.get("reason") or "question has no supported answer",
            })
    status = base_status
    if status == "complete" and unresolved_q:
        status = "partial"
    stats_obj = {"papers": len(records),
                 "claims": sum(r["stats"]["claims"] for r in records),
                 "questions": sum(len(r.get("questions") or []) for r in records),
                 "meta_questions": sum(len(r.get("meta_questions") or []) for r in records),
                 "elapsed_s": round(time.time() - t0, 2)}

    def _make_ctx(st, reason):
        return {
            "case_id": case_id, "status": st, "status_reason": reason,
            "claims": flat_claims, "evidence": flat_evidence, "sources": sources,
            "answers": answers, "qa_answers": qa_answers,
            "questions": case_questions or [],
            "uncertainty": uncertainty, "warnings": warnings, "errors": errors,
            "constraints": constraints, "scope": scope, "glossary": glossary,
            "language": language, "task": task_info,
            "instructions": (task_info or {}).get("text") or "\n".join(case_instructions),
            "method": method, "checks": checks, "change_records": change_records,
            "output_files": output_files, "nanopubs": nanopubs_all,
            "paper_meta": meta0, "paper_title": meta0.get("title") or paper0.get("title"),
            "paper_authors": meta0.get("authors") or [],
            "paper_year": meta0.get("year"), "paper_doi": meta0.get("doi"),
            "paper_version": meta0.get("version"),
            "paper_is_zh": paper_is_zh, "source_language": source_language,
            "target_language": target_language, "input": input_label,
            "source_text": source_texts[0] if source_texts else "",
            "scope_reports": scope_reports,
            "generated_at": generated_at, "stats": stats_obj,
            "report_path": "report.md", "overlay": overlay,
            "overlay_outputs": (overlay or {}).get("outputs") if isinstance(overlay, dict) else None,
            "overlay_hash": "",
        }

    ctx = _make_ctx(status, _status_reason(status, 0, 0, len(unresolved_q)))
    if contract:
        values, missing, needs_agent, overlay_used = _fill_contract(contract, ctx)
    else:
        values, missing, needs_agent, overlay_used = {}, [], [], []
    translation_reviews, review_needs = audit_translations(values, overlay, ctx)
    needs_agent = list(needs_agent) + list(review_needs)
    if status == "complete" and (missing or needs_agent):
        status = "partial"
    ctx["status"] = status
    ctx["status_reason"] = _status_reason(status, len(missing), len(needs_agent),
                                          len(unresolved_q))
    if contract:
        values, missing, needs_agent, overlay_used = _fill_contract(contract, ctx)
    needs_agent = list(needs_agent) + list(review_needs)
    _seen_na, _dedup_na = set(), []
    for _n in needs_agent:
        _key = (_n.get("field"), _n.get("reason")) if isinstance(_n, dict) else str(_n)
        if _key not in _seen_na:
            _seen_na.add(_key)
            _dedup_na.append(_n)
    needs_agent = _dedup_na
    # 契约字段都已给出，但仍有未回答问题：状态已经按 partial 处理；
    # 未回答问题只在 guidance 中出现，不去污染 contract 的 _not_produced。
    not_produced = []
    for m in missing:
        if m.get("field"):
            not_produced.append(m["field"])
    for n in needs_agent:
        if n.get("field"):
            not_produced.append(n["field"])
    not_produced = sorted(set(not_produced))
    if contract:
        values["_not_produced"] = not_produced
    produced = [k for k in values if k != "_not_produced" and k not in not_produced]
    task_out = {k: v for k, v in (task_info or {}).items() if k != "text"}
    if case_instructions:
        task_out["instructions"] = case_instructions
    payload = {"case_id": case_id,
               "status": status,
               "status_reason": ctx["status_reason"],
               "input": input_label,
               "generated_at": generated_at,
               "warnings": warnings,
               "errors": errors,
               "papers": records,
               "sources": sources,
               "uncertainty": uncertainty,
               "answers": answers,
               "qa_answers": qa_answers,
               "questions": case_questions or [],
               "task": task_out,
               "constraints": constraints,
               "scope": scope,
               "language": language,
               "glossary": glossary,
               "scope_reports": scope_reports,
               "tool_choice": {
                   "policy": "ask_first",
                   "translation": "executing-agent",
                   "embedding": retrieve.embedding_backend() or "local-tfidf",
                   "embedding_options": ["local", "web", "tfidf"],
               },
               "change_records": change_records,
               "output_contract": contract,
               "outputs": values,
               "stats": stats_obj}
    if contract:
        payload["contract_completeness"] = {
            "fields": [k for k in values if k != "_not_produced"],
            "produced": produced,
            "missing": not_produced,
            "needs_agent": [n.get("field") for n in needs_agent if n.get("field")],
        }
    protected = {"case_id", "status", "status_reason", "papers", "stats", "input",
                 "generated_at", "warnings", "errors", "output_contract", "outputs",
                 "contract_completeness", "agent_guidance", "change_records",
                 "qa_answers", "scope_reports"}
    for name, val in values.items():
        if name == "_not_produced" or name in protected:
            continue
        payload[name] = val
    if overlay:
        _deep_merge_into(payload, overlay)
        payload["case_id"] = case_id
        payload["status"] = status
        payload["status_reason"] = ctx["status_reason"]
        payload["papers"] = records
        payload["stats"] = stats_obj
    if translation_reviews:
        payload["translation_review"] = translation_reviews

    # 内容红队检查：全称结论的数字/表格/反向检索；高置信问题必须复核后才 complete。
    content_audit = []
    _audit_seen = set()
    source_text_one = source_texts[0] if len(records) == 1 and source_texts else ""
    pdf_path_one = (record_paths[0] if len(records) == 1 and record_paths
                    and str(record_paths[0]).lower().endswith(".pdf") else None)

    def _audit_text(field, text):
        for issue in claimmod.universal_audit(text):
            key = (field, issue.get("type"), issue.get("lower"), issue.get("higher"))
            if key in _audit_seen:
                continue
            _audit_seen.add(key)
            item = {"field": field}
            item.update(issue)
            content_audit.append(item)

    def _audit_reverse(field, text):
        if not source_text_one:
            return
        for issue in claimmod.reverse_exception_audit(text, source_text_one):
            key = (field, issue.get("type"), issue.get("quote"))
            if key in _audit_seen:
                continue
            _audit_seen.add(key)
            item = {"field": field}
            item.update(issue)
            content_audit.append(item)

    def _audit_table(field, text, evidence):
        if not pdf_path_one or not claimmod.UNIVERSAL_TEXT.search(text) or \
                claimmod.EXCEPTION_ACK.search(text):
            return
        terms = [w for w in claimmod._words(text) if w not in claimmod.STOPC]
        for ev in evidence or []:
            if not isinstance(ev, dict) or not ev.get("page"):
                continue
            hit = tables.lower_value_rows(pdf_path_one, int(ev["page"]), terms)
            if not hit:
                continue
            item = {"field": field, "type": "universal_table_lower_value",
                    "severity": "warning",
                    "detail": "答案涉及页的表格中存在更低数值行；检查是否为例外。"}
            item.update(hit)
            content_audit.append(item)
            break

    for a0 in payload.get("answers") or []:
        if isinstance(a0, dict) and a0.get("answer"):
            label = "answers.%s" % (a0.get("id") or a0.get("qid") or a0.get("claim_id") or "?")
            _audit_text(label, a0.get("answer"))
            _audit_reverse(label, a0.get("answer"))
            _audit_table(label, a0.get("answer"), a0.get("evidence"))
    for a0 in payload.get("qa_answers") or []:
        if isinstance(a0, dict) and a0.get("answer"):
            label = "qa_answers.%s" % (a0.get("id") or a0.get("qid") or a0.get("claim_id") or "?")
            _audit_text(label, a0.get("answer"))
            _audit_reverse(label, a0.get("answer"))
            _audit_table(label, a0.get("answer"), a0.get("evidence"))
    if isinstance(payload.get("answer"), str):
        _audit_text("answer", payload.get("answer"))
    for name, obj in (("payload", payload.get("payload")),
                      ("translation", payload.get("translation"))):
        if isinstance(obj, dict) and isinstance(obj.get("translation"), str):
            _audit_text(name + ".translation", obj.get("translation"))
        elif isinstance(obj, str):
            _audit_text(name, obj)
    for c0 in payload.get("claims") or []:
        if isinstance(c0, dict) and c0.get("text"):
            _audit_text("claims.%s" % (c0.get("claim_id") or "?"), c0.get("text"))
    # Reviewer 可显式接受一条审计 issue；未接受的 high issue 会把 complete 降为 partial。
    review = (overlay or {}).get("content_review") if isinstance(overlay, dict) else None
    if isinstance(review, dict):
        reviewed = review.get("reviewed") or review.get("resolved") or []
    elif isinstance(review, list):
        reviewed = review
    else:
        reviewed = []
    for item in content_audit:
        for r in reviewed:
            if not isinstance(r, dict):
                continue
            if r.get("field") != item.get("field"):
                continue
            if r.get("type") and r.get("type") != item.get("type"):
                continue
            item["reviewed"] = True
            item["resolution"] = r.get("resolution") or r.get("reason") or "reviewed"
            break
    high_unresolved = [x for x in content_audit
                       if x.get("severity") == "high" and not x.get("reviewed")]
    content_guidance = []
    if high_unresolved:
        if payload.get("status") == "complete":
            payload["status"] = "partial"
            payload["status_reason"] = "内容红队发现未处理的全称/例外冲突；见 content_audit"
        payload["review_needed"] = True
        for x in high_unresolved:
            content_guidance.append({
                "field": "content_audit.%s" % x.get("field"),
                "reason": x.get("detail"),
            })
    if content_audit:
        payload["content_audit"] = content_audit

    # 可选覆盖矩阵：Agent 自行列“该覆盖什么”，脚本校验 covered 项的 quote 和
    # 每个问题是否至少有一行；高优先级 gap 不能算 complete。
    coverage_rows = None
    if isinstance(overlay, dict):
        for root in (overlay, overlay.get("payload"), overlay.get("outputs")):
            if not isinstance(root, dict):
                continue
            for key in ("coverage", "coverage_matrix"):
                if isinstance(root.get(key), list):
                    coverage_rows = root[key]
                    break
            if coverage_rows is not None:
                break
    coverage_guidance = []
    if coverage_rows is not None:
        coverage_matrix, coverage_gaps = _normalize_coverage(
            coverage_rows, "\n".join(source_texts), case_questions or [])
        if coverage_matrix:
            payload["coverage_matrix"] = coverage_matrix
        if coverage_gaps:
            payload["coverage_gaps"] = coverage_gaps
        coverage_high = [g for g in coverage_gaps if g.get("priority") == "high"]
        if coverage_high:
            if payload.get("status") == "complete":
                payload["status"] = "partial"
                payload["status_reason"] = "覆盖矩阵存在未覆盖/无原文证据的高优先级项；见 coverage_gaps"
            payload["review_needed"] = True
            for g in coverage_high:
                coverage_guidance.append({
                    "field": "coverage.%s" % (g.get("question") or "?"),
                    "reason": g.get("item"),
                })

    # 需要 Agent 补写的字段/未回答问题：明确给出 overlay 路径和示例，方便执行 Agent
    # 二遍补写后重跑，而不是让结果里出现看起来正常的空值或假翻译。
    guidance_items = list(needs_agent) + content_guidance + coverage_guidance
    for a0 in unresolved_q:
        guidance_items.append({"field": "answers.%s" % (a0.get("qid") or a0.get("id") or "?"),
                               "name": a0.get("question"),
                               "reason": a0.get("reason") or "question has no supported answer"})
    if guidance_items or missing:
        payload["agent_guidance"] = {
            "purpose": "若 output_contract 或问题需要模型判断（翻译、开放问答、摘要等），"
                       "把字段值写成 JSON 后重跑，脚本会确定性部分保留，仅覆盖你给的字段。"
                       "翻译由执行模型生成，并在翻译后用 translation_review 做复核；"
                       "脚本同时检查目标语言、占位符和结构。",
            "needs_agent": guidance_items,
            "missing": missing,
            "overlay_file": "/app/work/agent_fields.json",
            "rerun": "python scripts/run.py --input /input --out /app/output "
                     "--agent-fields /app/work/agent_fields.json",
            "example_overlay": {"payload": {"translation": "<实际译文>"},
                                "translation_review": {"ok": True, "issues": []},
                                "answer": "<基于原文的直接回答>"},
            "source_excerpt": _summary_text(ctx)[:2000],
            "max_model_requests": 64,
        }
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
