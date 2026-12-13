"""拿不准就问人：触发条件、优先级、回答回填。"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import escalate


def claim(cid, status="weak_support", checks=None, ev=None, text="A claim about 88.55% on ImageNet."):
    base_ev = {"span_id": "b0001-s01", "quote": "the accuracy of 88.55% on ImageNet", "page": 3}
    base_ev.update(ev or {})
    return {"claim_id": cid, "text": text, "status": status,
            "checks": checks or {}, "evidence": [base_ev]}


def rec(*claims):
    return {"paper": {"id": "p"}, "claims": list(claims)}


CASES = {
    "clause": claim("c01", checks={"clause_conflict": "94.55", "overlap": 0.8, "margin": 0.3}),
    "condition": claim("c02", checks={"condition_missing": "2 V bias", "overlap": 0.7, "margin": 0.2}),
    "table": claim("c03", "insufficient", checks={"overlap": 0.25, "margin": 0.02},
                   ev={"table_window": True, "quote": "name ViT-B/32 ViT-B/16 86M 307M 632M"}),
    "entity": claim("c04", checks={"entity_missing": ["CIFAR-10"], "overlap": 0.8, "margin": 0.2},
                    ev={"quote": "88.55% on ImageNet, 94.55% on CIFAR-100"}),
    "near_miss": claim("c05", "insufficient", checks={"overlap": 0.62, "margin": 0.05}),
    "margin": claim("c06", "supported", checks={"overlap": 0.9, "margin": 0.001}),
    "attributed": claim("c07", checks={"attributed_elsewhere": True, "overlap": 0.9, "margin": 0.4}),
    "confident": claim("c08", "supported", checks={"overlap": 0.95, "margin": 0.5}),
}


def main():
    fails = []
    qs = escalate.questions_for(rec(*CASES.values()))
    kinds = [q["kind"] for q in qs]
    for want in ("clause", "condition", "table", "entity", "near_miss", "margin", "attributed"):
        if want not in kinds:
            fails.append("missing kind: %s" % want)
    if "c08" in {q["claim_id"] for q in qs}:
        fails.append("confident claim asked a question")
    if kinds[:2] != ["clause", "condition"]:
        fails.append("priority order wrong: %s" % kinds)
    for q in qs:
        if not q.get("options") or not q.get("question") or not q.get("qid"):
            fails.append("incomplete question: %s" % q.get("claim_id"))

    r = rec(*CASES.values())
    again = escalate.questions_for(r)
    if [q["question"] for q in qs] != [q["question"] for q in again]:
        fails.append("not deterministic")

    recs = [copy.deepcopy(r)]
    n = escalate.apply_answers(recs, [{"claim_id": "c03", "status": "supported", "note": "632M 属于 ViT-H/14"}])
    c = [x for x in recs[0]["claims"] if x["claim_id"] == "c03"][0]
    if n != 1 or c["status"] != "supported" or c.get("resolved_by") != "human":
        fails.append("answer not applied: %s %s" % (c["status"], c.get("resolved_by")))
    if c.get("auto_status") != "insufficient":
        fails.append("auto status not kept")

    md = escalate.questions_md({"papers": [r]})
    if "需要人工确认" not in md:
        fails.append("markdown header missing")

    # 元数据缺失：问、渲染、回填、回填后不再问
    missing = {"paper": {"id": "arXiv:2010.11929", "meta": {"title": None, "authors": None, "year": None}},
               "claims": []}
    mq = escalate.meta_questions(missing)
    if [q["field"] for q in mq] != ["title", "authors", "year"]:
        fails.append("meta questions wrong: %s" % [q["field"] for q in mq])
    if escalate.meta_questions({"paper": {"id": "p", "meta": {"title": "T", "authors": ["A B"], "year": "2021"}}}):
        fails.append("asked for metadata that is already present")
    md2 = escalate.questions_md({"papers": [missing]})
    if "论文元数据" not in md2 or "paper_id" not in md2:
        fails.append("metadata section missing from questions.md")

    recs2 = [copy.deepcopy(missing)]
    n2 = escalate.apply_answers(recs2, [
        {"paper_id": "arXiv:2010.11929", "field": "year", "value": "2021"},
        {"paper_id": "arXiv:2010.11929", "field": "authors", "value": "Alexey Dosovitskiy, Lucas Beyer"}])
    meta2 = recs2[0]["paper"]["meta"]
    if n2 != 2 or meta2["year"] != "2021" or len(meta2["authors"]) != 2:
        fails.append("metadata answers not applied: %s %s" % (n2, meta2))
    if meta2.get("filled_by", {}).get("year") != "human":
        fails.append("metadata provenance not recorded")
    left = [q["field"] for q in escalate.meta_questions(recs2[0])]
    if left != ["title"]:
        fails.append("answered fields asked again: %s" % left)

    # 清单过长时只展开前 N 条，其余指向 result.json（否则几十条没人看）
    many = []
    for k in range(10):
        many.append(claim("p1c%02d" % k, checks={"clause_conflict": "94.55", "overlap": 0.8, "margin": 0.3}))
    two = [{"paper": {"id": "a"}, "claims": many}, {"paper": {"id": "b"}, "claims": many}]
    md3 = escalate.questions_md({"papers": two})
    if "### p1（" not in md3 or "### p2（" not in md3:
        fails.append("questions not grouped by paper: %s" % md3.count("### p"))
    if "### p1（10 条）" not in md3 or "### p2（10 条）" not in md3:
        fails.append("group headers wrong: %s" % [l for l in md3.splitlines() if l.startswith("### p")])
    if md3.count("\n#### ") != escalate.SHOW_CLAIM_QUESTIONS:
        fails.append("detail sections: %d" % md3.count("\n#### "))

    print(json.dumps({"ok": not fails, "failures": fails, "questions": len(qs)}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
