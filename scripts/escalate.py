"""拿不准就问人。

判定层能判的照判；判不了的，不要硬给结论，也不要悄悄降级——把它变成一个人可以作答的问题：
卡在哪一条断言、哪一句证据、缺什么信息、可选答案是什么。

问题完全由规则触发，模板固定，同一输入产生同一批问题（可复跑）。
人回答后用 `--answers` 回填，判定会标 `resolved_by: human`，与自动判定区分开。
"""
import json

# 优先级数字越小越靠前：数值-对象错配最伤，转述最轻
KINDS = {
    "metadata": (0, "论文元数据缺失"),
    "clause": (1, "数字与对象不在同一分句"),
    "condition": (2, "断言的条件不在引文里"),
    "table": (3, "证据来自表格，但列名缺失"),
    "entity": (4, "对象疑似同族但不是同一个"),
    "near_miss": (5, "检索到了相关句子，但得分不够"),
    "margin": (6, "两个候选句都说得通"),
    "attributed": (7, "这句话转述自他人工作"),
}

# questions.md 里展开多少条断言问题的细节；表格里仍会列出全部（按论文分组）
SHOW_CLAIM_QUESTIONS = 8


def _short(text, n=56):
    """表格单元格用：去掉竖线、截断。"""
    t = " ".join(str(text or "").split()).replace("|", "/")
    return t if len(t) <= n else t[:n - 1] + "…"


def _paper_key(q):
    """题号形如 p2-q03，用它把问题归到论文。"""
    qid = str(q.get("qid") or "")
    head = qid.split("-")[0]
    return head if head.startswith("p") else "p1"

OPTIONS = {
    "clause": ["supported", "entity_mismatch", "insufficient"],
    "condition": ["supported", "weak_support", "insufficient"],
    "table": ["supported", "weak_support", "insufficient"],
    "entity": ["entity_mismatch", "supported", "insufficient"],
    "near_miss": ["supported", "weak_support", "insufficient"],
    "margin": ["supported", "weak_support", "insufficient"],
    "attributed": ["supported", "weak_support", "insufficient"],
}


def _prefix_entity(missing, quote):
    """CIFAR-10 与 CIFAR-100 这类：缺的实体是引文里某个实体的前缀/扩展。"""
    q = str(quote)
    for e in missing:
        for other in q.replace(",", " ").replace(";", " ").split():
            other = other.strip("().[]")
            if len(e) >= 4 and len(other) >= 4 and (other.startswith(e) or e.startswith(other)):
                return e, other
    return None


def _one(claim):
    ck = claim.get("checks") or {}
    ev = (claim.get("evidence") or [{}])[0]
    quote = (ev.get("quote") or "")[:160]
    base = {"claim_id": claim.get("claim_id"), "text": claim.get("text"),
            "status": claim.get("status"), "span_id": ev.get("span_id"),
            "page": ev.get("page"), "evidence": quote}
    if ck.get("clause_conflict"):
        return dict(base, kind="clause", priority=1, options=list(OPTIONS["clause"]),
                    question="数字 %s 在引文里与另一个对象同句，断言里的对象与它不在同一分句。"
                             "该数字是否确实属于断言所述对象？" % ck["clause_conflict"])
    if ck.get("condition_missing"):
        return dict(base, kind="condition", priority=2, options=list(OPTIONS["condition"]),
                    question="断言的条件“%s”没有出现在引文句里。论文是否在别处交代过这个条件？"
                             % ck["condition_missing"])
    if ck.get("table_window") or ev.get("table_window"):
        return dict(base, kind="table", priority=3, options=list(OPTIONS["table"]),
                    question="证据取自表格区域，抽取时列名丢失，无法把数值与列绑定。"
                             "请按论文原表确认该数值所属的行或列。")
    near = _prefix_entity(ck.get("entity_missing") or [], quote)
    if near:
        return dict(base, kind="entity", priority=4, options=list(OPTIONS["entity"]),
                    question="断言里的 %s 在引文中只找到 %s。这是同一个对象的不同写法，还是两个对象？"
                             % (near[0], near[1]))
    if str(claim.get("reason") or "") == "evidence_is_figure_caption":
        return dict(base, kind="table", priority=3, options=list(OPTIONS["table"]),
                    question="这句话是图注，描述的是图，不是正文陈述。该数值请以正文或图中读数为准。")
    if str(claim.get("reason") or "").startswith("points_to_figure"):
        return dict(base, kind="table", priority=3, options=list(OPTIONS["table"]),
                    question="引文句只是在指路（如图 N / 表 N），具体数值在图中。"
                             "请按图中的读数或数据点确认该断言的数值。")
    if claim.get("status") == "insufficient" and (ck.get("overlap") or 0) >= 0.5:
        return dict(base, kind="near_miss", priority=5, options=list(OPTIONS["near_miss"]),
                    question="检索到相关句子但综合得分低于阈值，无法自动判定。这句是否支持该断言？")
    if claim.get("status") in ("supported", "weak_support") and (ck.get("margin") or 1) < 0.05:
        return dict(base, kind="margin", priority=6, options=list(OPTIONS["margin"]),
                    question="两个候选句的得分几乎相同（差 %s），证据句可能选错。哪一个才是依据？"
                             % round(ck.get("margin") or 0, 3))
    if ck.get("attributed_elsewhere"):
        return dict(base, kind="attributed", priority=7, options=list(OPTIONS["attributed"]),
                    question="这句话是在转述他人工作（et al. / according to）。"
                             "是否要追查被引论文，而不是以本文为依据？")
    return None


def questions_for(record, limit=12):
    # 已经由人回答过的断言不再重复提问
    open_claims = [c for c in (record.get("claims") or []) if c.get("resolved_by") != "human"]
    qs = [q for q in (_one(c) for c in open_claims) if q]
    qs.sort(key=lambda q: (q["priority"], str(q["claim_id"])))
    for i, q in enumerate(qs, 1):
        q["qid"] = "q%02d" % i
        q["kind_label"] = KINDS[q["kind"]][1]
    return qs[:limit]


META_FIELDS = [
    ("title", "标题", "从首页抄一行完整标题"),
    ("authors", "作者列表", "按署名顺序，用逗号分隔；不确定的用 ? 标注"),
    ("year", "发表年份", "四位数字；预印本填首次发布年份"),
]


def meta_questions(record):
    """论文元数据缺失时向提交人追问。

    这不是判定问题，而是"我们不知道这篇论文是谁写的、哪年发的"。留空会削弱溯源链
    （断言—证据—论文—作者—年份），但猜一个更糟：错的作者比没有作者更难发现。
    """
    paper = record.get("paper") or {}
    meta = paper.get("meta") or {}
    out = []
    for field, label, hint in META_FIELDS:
        value = meta.get(field)
        if isinstance(value, (list, tuple)):
            if value and all(str(v).strip() for v in value):
                continue
        elif str(value or "").strip() and str(value).strip().lower() != "none":
            continue
        out.append({"kind": "metadata", "paper_id": paper.get("id"), "field": field,
                    "kind_label": KINDS["metadata"][1],
                    "question": "这篇论文的%s没能从正文可靠识别，请提供。" % label,
                    "hint": hint, "current": value})
    for i, q in enumerate(out, 1):
        q["qid"] = "m%02d" % i
    return out


def questions_md(payload):
    papers = payload.get("papers") or []
    qs = [q for p in papers
          for q in (p.get("questions") if p.get("questions") is not None else questions_for(p))]
    mqs = [(p, q) for p in papers
           for q in (p.get("meta_questions") if p.get("meta_questions") is not None
                     else meta_questions(p))]
    lines = ["# 需要人工确认的 %d 条" % (len(qs) + len(mqs)), "",
             "这些问题来自规则触发，不是随机采样。回答后写进 `answers.json`，"
             "用 `--answers` 重新运行即可回填：断言判定标 `resolved_by: human`，元数据标来源 `human`。", ""]
    if not qs and not mqs:
        lines.append("没有需要人工确认的条目。")
        return "\n".join(lines) + "\n"
    if mqs:
        lines += ["## 一、论文元数据（%d 条）" % len(mqs), "",
                  "这些字段没能从正文可靠识别。留空不影响判定结果，只影响溯源链的完整度；"
                  "但请不要猜：错的作者比没有作者更难发现。", ""]
        for p, q in mqs:
            lines += ["### %s · %s · %s" % (q["qid"], q.get("paper_id") or "?", q["kind_label"]), "",
                      "- 问题：%s" % q["question"],
                      "- 现在识别到：%s" % (q.get("current") if q.get("current") not in (None, "", [])
                                            else "（空）"),
                      "- 填写格式：%s" % q["hint"],
                      "- 回填写法：`{\"paper_id\": \"%s\", \"field\": \"%s\", \"value\": \"…\"}`"
                      % (q.get("paper_id") or "?", q["field"]), ""]
    if qs:
        if mqs:
            lines += ["## 二、断言判定（%d 条）" % len(qs), ""]
        # 按论文分组：一篇论文几十条时，混在一起看不出是哪篇的问题
        groups = {}
        for i, p in enumerate(papers, 1):
            own = p.get("questions") if p.get("questions") is not None else questions_for(p)
            for q in own:
                key = _paper_key(q) if str(q.get("qid") or "").startswith("p") else "p%d" % i
                groups.setdefault(key, []).append(q)
        for key in sorted(groups, key=lambda k: (len(k), k)):
            g = groups[key]
            lines += ["### %s（%d 条）" % (key, len(g)), "",
                      "| 题号 | 断言 | 当前判定 | 类型 | 问题 |", "|---|---|---|---|---|"]
            for q in g:
                lines.append("| %s | %s | %s | %s | %s |"
                             % (q["qid"], _short(q["text"], 44), q["status"],
                                q["kind_label"], _short(q["question"], 40)))
            lines.append("")
        detail = qs[:SHOW_CLAIM_QUESTIONS]
        lines += ["### 细节（按优先级前 %d 条）" % len(detail), ""]
        for q in detail:
            lines += ["#### %s · %s · %s" % (q["qid"], q["claim_id"], q["kind_label"]), "",
                      "- 断言：%s" % q["text"],
                      "- 当前判定：%s" % q["status"],
                      "- 证据：`%s`（%s）" % (q["evidence"] or "无", q["span_id"] or "无"),
                      "- 问题：%s" % q["question"],
                      "- 可选答案：%s" % " / ".join(q["options"]), ""]
    return "\n".join(lines)


def apply_answers(records, answers):
    """answers: [{"claim_id": "c003", "status": "supported", "note": "..."},
                {"paper_id": "arXiv:2010.11929", "field": "year", "value": "2021"}]"""
    idx, meta_idx = {}, {}
    for a in answers or []:
        if a.get("claim_id") and a.get("status"):
            idx[a["claim_id"]] = a
        elif a.get("paper_id") and a.get("field") and a.get("value") not in (None, ""):
            meta_idx.setdefault(a["paper_id"], {})[a["field"]] = a["value"]
    touched = 0
    for r in records:
        pid = (r.get("paper") or {}).get("id")
        for field, value in (meta_idx.get(pid) or {}).items():
            meta = r.setdefault("paper", {}).setdefault("meta", {})
            if field == "authors" and isinstance(value, str):
                value = [v.strip() for v in value.split(",") if v.strip()]
            meta[field] = value
            meta.setdefault("filled_by", {})[field] = "human"
            stats = r.setdefault("stats", {})
            stats["meta_filled_human"] = stats.get("meta_filled_human", 0) + 1
            touched += 1
        for c in r.get("claims") or []:
            a = idx.get(c.get("claim_id"))
            if not a:
                continue
            c["auto_status"] = c.get("status")
            c["status"] = a["status"]
            c["reason"] = "human_review:" + (a.get("note") or "no note")
            c["resolved_by"] = "human"
            c["review_needed"] = a["status"] != "supported"
            touched += 1
    return touched


def load_answers(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        data = data.get("answers") or []
    return data
