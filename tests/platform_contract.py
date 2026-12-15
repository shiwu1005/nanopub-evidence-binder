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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
SCHEMA_PATH = os.path.join(ROOT, "schema", "record.schema.json")
REQUIRED = ("result.json", "nanopubs.jsonld", "report.md", "questions.md")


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
    _force_rmtree(base)
    bad = [r for r in results if r["problems"]]
    print(json.dumps({"ok": not bad, "results": results}, ensure_ascii=False, indent=2))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
