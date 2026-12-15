"""按平台契约在本地跑一遍：输入只读、只写输出目录、退出码 0、产物齐全、限时。

不是平台真实运行的替代品，只能证明"契约层面不自伤"：
不改输入、不往别处写、不因为空目录或坏 JSON 崩掉。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
SCHEMA_PATH = os.path.join(ROOT, "schema", "record.schema.json")
REQUIRED = ("result.json", "nanopubs.jsonld", "report.md", "questions.md")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import caseio                                      # noqa: E402


def _type_ok(value, name):
    table = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }
    return table.get(name, True)


def validate(value, schema, path="result"):
    """校验 record.schema.json 用到的关键字：type/required/properties/items/enum/minimum/pattern。

    没有 jsonschema 依赖是有意的：比赛镜像不保证装它，而 schema 若无人执行就等于没有 schema。
    """
    errs = []
    t = schema.get("type")
    types = t if isinstance(t, list) else ([t] if t else [])
    if types and not any(_type_ok(value, x) for x in types):
        return ["%s: expected %s, got %s" % (path, types, type(value).__name__)]
    if "enum" in schema and value not in schema["enum"]:
        errs.append("%s: %r not in %s" % (path, value, schema["enum"]))
    if isinstance(value, str) and schema.get("pattern"):
        if not re.search(schema["pattern"], value):
            errs.append("%s: %r does not match %s" % (path, value, schema["pattern"]))
    if isinstance(value, (int, float)) and "minimum" in schema and value < schema["minimum"]:
        errs.append("%s: %r below minimum %r" % (path, value, schema["minimum"]))
    if isinstance(value, dict):
        for key in schema.get("required") or []:
            if key not in value:
                errs.append("%s: missing required field %s" % (path, key))
        props = schema.get("properties") or {}
        for key, sub in value.items():
            if key in props:
                errs.extend(validate(sub, props[key], "%s.%s" % (path, key)))
    if isinstance(value, list) and schema.get("items"):
        for i, item in enumerate(value):
            errs.extend(validate(item, schema["items"], "%s[%d]" % (path, i)))
    return errs

PAPER = ("Graphene photodetectors reach a 3 dB bandwidth of 16 GHz at zero bias. "
         "The external responsivity is 6.1 mA/W at 1.55 um. " * 40)


def _force_rmtree(path):
    """Windows 下只读目录删不掉：先恢复权限再删。"""
    for base, dirs, files in os.walk(path):
        for d in dirs:
            try:
                os.chmod(os.path.join(base, d), 0o755)
            except OSError:
                pass
        for f in files:
            try:
                os.chmod(os.path.join(base, f), 0o666)
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=True)


def digest_tree(path):
    out = {}
    for base, _dirs, files in os.walk(path):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, path)] = hashlib.sha256(fh.read()).hexdigest()[:16]
    return out


def scenario(base, name, files, expect_warn=None, expect_fields=None):
    work = os.path.join(base, name)
    ind = os.path.join(work, "input")
    outd = os.path.join(work, "output")
    os.makedirs(ind)
    os.makedirs(outd)
    for fn, content in files.items():
        with open(os.path.join(ind, fn), "w", encoding="utf-8") as fh:
            fh.write(content)
    before = digest_tree(ind)
    for fn in os.listdir(ind):
        os.chmod(os.path.join(ind, fn), 0o444)
    os.chmod(ind, 0o555)

    t0 = time.time()
    p = subprocess.run([sys.executable, RUN, "--input", ind, "--out", outd],
                       capture_output=True, cwd=work)
    elapsed = time.time() - t0
    os.chmod(ind, 0o755)

    problems = []
    if p.returncode != 0:
        problems.append("exit %d: %s" % (p.returncode, p.stderr.decode("utf-8", "replace")[:160]))
    after = digest_tree(ind)
    if before != after:
        problems.append("input directory was modified")
    missing = [f for f in REQUIRED if not os.path.exists(os.path.join(outd, f))]
    if missing:
        problems.append("missing outputs: %s" % ",".join(missing))
    stray = [f for f in os.listdir(work) if f not in ("input", "output")]
    if stray:
        problems.append("wrote outside output: %s" % stray)
    if elapsed > 900:
        problems.append("exceeded 900s budget: %.0fs" % elapsed)
    payload = {}
    try:
        with open(os.path.join(outd, "result.json"), encoding="utf-8") as fh:
            payload = json.load(fh)
    except Exception as e:
        problems.append("result.json unreadable: %s" % e)
    if expect_warn and not any(expect_warn in w for w in payload.get("warnings") or []):
        problems.append("expected warning %r missing" % expect_warn)
    if expect_fields:
        keys = set((payload.get("outputs") or {}).keys())
        missing_fields = [f for f in expect_fields if f not in keys]
        if missing_fields:
            problems.append("contract fields missing in outputs: %s" % ",".join(missing_fields))
    if name == "with_task_md" and len(payload.get("papers") or []) != 1:
        problems.append("task.md was treated as a paper")
    if payload and os.path.exists(SCHEMA_PATH):
        schema = json.load(open(SCHEMA_PATH, encoding="utf-8"))
        errs = validate(payload, schema)
        if errs:
            problems.append("schema violations (%d): %s" % (len(errs), "; ".join(errs[:3])))
    return {"scenario": name, "elapsed": round(elapsed, 2), "problems": problems,
            "papers": len(payload.get("papers") or [])}


def main():
    base = os.path.join(HERE, "_tmp_contract")
    _force_rmtree(base)
    os.makedirs(base)
    results = []
    # 校验器本身要有牙：故意破坏一份 payload，必须报错，否则等于没校验
    schema = json.load(open(SCHEMA_PATH, encoding="utf-8"))
    broken = {"stats": {"papers": 1, "claims": 0}, "papers": []}
    if not validate(broken, schema):
        results.append({"scenario": "validator_selfcheck", "elapsed": 0.0,
                        "problems": ["validator accepted payload without case_id"], "papers": 0})
    if not validate({"case_id": "x", "papers": "not-an-array", "stats": {}}, schema):
        results.append({"scenario": "validator_selfcheck2", "elapsed": 0.0,
                        "problems": ["validator accepted wrong type for papers"], "papers": 0})
    case = json.dumps({"case_id": "t", "paper": {"id": "p1", "path": "paper.txt"},
                       "claims": ["The detector reaches 16 GHz.", "It has 632M parameters."]})
    results.append(scenario(base, "case_json", {"case.json": case, "paper.txt": PAPER}))
    results.append(scenario(base, "no_case", {"paper.txt": PAPER}))
    results.append(scenario(base, "bad_json", {"case.json": "{not json", "paper.txt": PAPER},
                            expect_warn="not valid JSON"))
    results.append(scenario(base, "empty", {"README.md": "no paper here"}))
    results.append(scenario(base, "with_task_md",
                            {"task.md": "Extract claims from the paper.", "paper.txt": PAPER},
                            expect_warn="task.md found"))
    # output_contract 的不同形态（平台可能下发对象数组、字符串或嵌套 fields）
    for label, contract in (
        ("contract_list_dicts", [{"name": "claims", "type": "array"}, {"name": "answers"}]),
        ("contract_string", "claims, evidence, answers"),
        ("contract_nested", {"fields": [{"name": "claims"}, {"name": "answers"}]}),
        ("contract_dict", {"claims": "list of claims", "answers": "list of answers"}),
    ):
        cj = json.dumps({"case_id": label, "papers": [{"id": "p1", "path": "paper.txt"}],
                         "output_contract": contract})
        results.append(scenario(base, label, {"case.json": cj, "paper.txt": PAPER},
                                expect_fields=["claims", "answers"]))
    # 别名契约字段：facts/findings/anchors/qa/metadata 也要有值，不能进 _not_produced
    cj = json.dumps({"case_id": "contract_aliases",
                     "papers": [{"id": "p1", "path": "paper.txt"}],
                     "output_contract": ["extracted_claims", "findings", "anchors", "qa", "metadata", "report"]})
    results.append(scenario(base, "contract_aliases", {"case.json": cj, "paper.txt": PAPER},
                            expect_fields=["extracted_claims", "findings", "anchors", "qa", "metadata", "report"]))
    # papers 也可以直接是字符串路径
    cj = json.dumps({"case_id": "papers_strings", "papers": ["paper.txt"]})
    results.append(scenario(base, "papers_strings", {"case.json": cj, "paper.txt": PAPER}))

    # 官方接口形状：material_path、questions、约束/范围、嵌套 JSON Schema、
    # task.md 任务清单。断言字段里不能混入问题行；翻译字段应明确留给 Agent。
    work = os.path.join(base, "official_shape")
    ind = os.path.join(work, "input")
    outd = os.path.join(work, "out")
    os.makedirs(ind)
    os.makedirs(outd)
    case = {
        "case_id": "official-shape",
        "material_path": "paper.txt",
        "questions": [
            {"id": "Q1", "text": "What is the 3 dB bandwidth of the device?"},
            {"id": "Q2", "text": "How was the graphene photodetector fabricated?"},
        ],
        "constraints": ["each claim must have verbatim evidence"],
        "evidence_scope": "whole paper",
        "source_language": "en",
        "target_language": "zh",
        "output_contract": {
            "type": "object",
            "properties": {
                "case_id": {"type": "string"},
                "status": {"type": "string"},
                "assertions": {"type": "array"},
                "answer": {"type": "string"},
                "payload": {"type": "object",
                            "properties": {"translation": {"type": "string"}},
                            "required": ["translation"]},
                "sources": {"type": "array"},
                "uncertainty": {"type": "array"},
                "change_records": {"type": "array"},
            },
            "required": ["case_id", "status", "assertions", "answer", "payload",
                         "sources", "uncertainty", "change_records"],
        },
    }
    with open(os.path.join(ind, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh)
    with open(os.path.join(ind, "paper.txt"), "w", encoding="utf-8") as fh:
        fh.write(PAPER)
    with open(os.path.join(ind, "task.md"), "w", encoding="utf-8") as fh:
        fh.write("## Questions\n\n1. Translate the abstract into Chinese.\n")
    p = subprocess.run([sys.executable, RUN, "--input", ind, "--out", outd],
                       capture_output=True)
    problems = []
    if p.returncode != 0:
        problems.append("exit %d: %s" % (p.returncode,
                                         p.stderr.decode("utf-8", "replace")[:160]))
    payload = {}
    try:
        payload = json.load(open(os.path.join(outd, "result.json"), encoding="utf-8"))
    except Exception as e:
        problems.append("result.json unreadable: %s" % e)
    for field in ("case_id", "status", "assertions", "answer", "payload", "sources",
                  "uncertainty", "change_records"):
        if field not in payload:
            problems.append("top-level contract field missing: %s" % field)
    if payload.get("case_id") != "official-shape":
        problems.append("case_id was not retained")
    if not ((payload.get("payload") or {}).get("translation")):
        problems.append("nested payload.translation missing")
    if not payload.get("agent_guidance"):
        problems.append("missing agent_guidance for translation/unanswered question")
    qtexts = {q.get("text") for q in (payload.get("papers") or [{}])[0].get("claims") or []
              if q.get("qid")}
    if any((a.get("text") in qtexts) for a in payload.get("assertions") or []):
        problems.append("question rows leaked into assertions")
    if not any(q.get("id") == "Q1" for q in payload.get("answers") or []):
        problems.append("input question id Q1 not retained in answers")
    q1 = next((a for a in payload.get("answers") or [] if a.get("id") == "Q1"), None)
    if q1 and q1.get("qa_vector_mode") != "local-tfidf":
        problems.append("Q1 answer missing local QA vector mode")
    errs = validate(payload, schema)
    if errs:
        problems.append("schema violations (%d): %s" % (len(errs), "; ".join(errs[:3])))
    results.append({"scenario": "official_shape", "elapsed": 0.0,
                    "problems": problems,
                    "papers": len(payload.get("papers") or [])})

    # 执行 Agent 的第二遍：用 overlay 补上 answer/translation/answers。
    ov = {"case_id": "WRONG-ID",
          "answer": "该器件的 3 dB 带宽为 16 GHz。",
          "payload": {"translation": "摘要译文：石墨烯光电探测器在零偏压下达到 16 GHz 的 3 dB 带宽。"},
          "translation_review": {"ok": True, "issues": []},
          "answers": [
              {"id": "Q1", "kind": "question",
               "question": "What is the 3 dB bandwidth of the device?",
               "answer": "该器件的 3 dB 带宽为 16 GHz。", "status": "supported"},
              {"id": "Q2", "kind": "question",
               "question": "How was the graphene photodetector fabricated?",
               "answer": "材料没有给出制备方法。", "status": "insufficient"},
          ]}
    ov_path = os.path.join(work, "agent_fields.json")
    with open(ov_path, "w", encoding="utf-8") as fh:
        json.dump(ov, fh, ensure_ascii=False)
    out2 = os.path.join(work, "out-overlay")
    p2 = subprocess.run([sys.executable, RUN, "--input", ind, "--out", out2,
                         "--agent-fields", ov_path], capture_output=True)
    problems2 = []
    if p2.returncode != 0:
        problems2.append("overlay exit %d: %s" % (p2.returncode,
                                                  p2.stderr.decode("utf-8", "replace")[:160]))
    payload2 = {}
    try:
        payload2 = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
    except Exception as e:
        problems2.append("overlay result unreadable: %s" % e)
    if payload2.get("case_id") != "official-shape":
        problems2.append("case_id changed by overlay")
    if (payload2.get("outputs") or {}).get("case_id") != "official-shape":
        problems2.append("outputs.case_id changed by overlay")
    if payload2.get("answer") != ov["answer"]:
        problems2.append("top-level overlay answer was not used")
    if ((payload2.get("payload") or {}).get("translation")
            != ov["payload"]["translation"]):
        problems2.append("nested overlay translation was not used")
    if payload2.get("status") != "complete":
        problems2.append("overlay did not bring status to complete: %s" % payload2.get("status"))
    unresolved_ids = {x.get("claim_id") for x in
                      ((payload2.get("uncertainty") or {}).get("unresolved") or [])}
    if unresolved_ids & {"Q1", "Q2"}:
        problems2.append("answered questions still counted as unresolved")
    errs2 = validate(payload2, schema)
    if errs2:
        problems2.append("overlay schema violations (%d): %s" % (len(errs2), "; ".join(errs2[:3])))
    results.append({"scenario": "official_shape_overlay", "elapsed": 0.0,
                    "problems": problems2,
                    "papers": len(payload2.get("papers") or [])})

    # 有翻译但没有复核：不能 complete，必须留下 translation_review 缺口。
    ov_nr = dict(ov)
    ov_nr.pop("translation_review", None)
    ov_nr_path = os.path.join(work, "agent_fields_no_review.json")
    with open(ov_nr_path, "w", encoding="utf-8") as fh:
        json.dump(ov_nr, fh, ensure_ascii=False)
    out_nr = os.path.join(work, "out-no-review")
    p_nr = subprocess.run([sys.executable, RUN, "--input", ind, "--out", out_nr,
                           "--agent-fields", ov_nr_path], capture_output=True)
    problems_nr = []
    payload_nr = {}
    try:
        payload_nr = json.load(open(os.path.join(out_nr, "result.json"), encoding="utf-8"))
    except Exception as e:
        problems_nr.append("no-review result unreadable: %s" % e)
    if payload_nr.get("status") == "complete":
        problems_nr.append("translation without review was marked complete")
    if not payload_nr.get("translation_review"):
        problems_nr.append("missing translation_review for unreviewed translation")
    results.append({"scenario": "translation_review_required", "elapsed": 0.0,
                    "problems": problems_nr,
                    "papers": len(payload_nr.get("papers") or [])})

    # 没有 case.json、只有 task.md+论文：问题也要被读出来并回答，不能把 task.md 当论文。
    work2 = os.path.join(base, "task_only")
    ind2 = os.path.join(work2, "input")
    outd2 = os.path.join(work2, "out")
    os.makedirs(ind2)
    os.makedirs(outd2)
    with open(os.path.join(ind2, "paper.txt"), "w", encoding="utf-8") as fh:
        fh.write(PAPER)
    with open(os.path.join(ind2, "task.md"), "w", encoding="utf-8") as fh:
        fh.write("## Questions\n\n1. What is the 3 dB bandwidth of the device?\n")
    p3 = subprocess.run([sys.executable, RUN, "--input", ind2, "--out", outd2],
                        capture_output=True)
    problems3 = []
    if p3.returncode != 0:
        problems3.append("task-only exit %d" % p3.returncode)
    payload3 = {}
    try:
        payload3 = json.load(open(os.path.join(outd2, "result.json"), encoding="utf-8"))
    except Exception as e:
        problems3.append("task-only result unreadable: %s" % e)
    if not payload3.get("questions"):
        problems3.append("task.md questions were not parsed")
    if len(payload3.get("papers") or []) != 1:
        problems3.append("task.md was treated as a paper")
    if not any(a.get("kind") == "question" for a in payload3.get("answers") or []):
        problems3.append("task.md question was not answered")
    results.append({"scenario": "task_md_questions_only", "elapsed": 0.0,
                    "problems": problems3,
                    "papers": len(payload3.get("papers") or [])})

    # 非 PDF 材料：pptx/xlsx 用标准库读，html 去标签；读不出就明确报错。
    fmt = os.path.join(base, "formats")
    os.makedirs(fmt)
    pptx = os.path.join(fmt, "slides.pptx")
    with zipfile.ZipFile(pptx, "w") as z:
        z.writestr("ppt/slides/slide1.xml",
                   "<p:sld><a:t>Bandwidth is 16 GHz</a:t></p:sld>")
    xlsx = os.path.join(fmt, "table.xlsx")
    with zipfile.ZipFile(xlsx, "w") as z:
        z.writestr("xl/sharedStrings.xml",
                   "<sst><si><t>Bandwidth</t></si><si><t>16 GHz</t></si></sst>")
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet><sheetData><row><c r="A1" t="s"><v>0</v></c>'
                   '<c r="B1" t="s"><v>1</v></c></row></sheetData></worksheet>')
    html = os.path.join(fmt, "page.html")
    with open(html, "w", encoding="utf-8") as fh:
        fh.write("<html><body><h1>Bandwidth</h1><p>16 GHz</p>"
                 "<script>ignored()</script></body></html>")
    problems4 = []
    for path, how, expect in ((pptx, "pptx", "16 GHz"), (xlsx, "xlsx", "16 GHz"),
                              (html, "html", "16 GHz")):
        try:
            text, got_how = caseio.read_text_with_source(path)
            if got_how != how or expect not in text:
                problems4.append("%s reader: %s %r" % (how, got_how, text[:60]))
        except Exception as e:
            problems4.append("%s reader crashed: %s" % (how, e))
    results.append({"scenario": "material_formats", "elapsed": 0.0,
                    "problems": problems4, "papers": 0})
    _force_rmtree(base)
    bad = [r for r in results if r["problems"]]
    print(json.dumps({"ok": not bad, "results": results}, ensure_ascii=False, indent=2))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
