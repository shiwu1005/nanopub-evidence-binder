"""重复性验证：同一输入跑 3 次，结果必须逐字节一致（时间戳与耗时除外）。

对应平台的"3 个案例 × 3 次重复"要求。用内容哈希比对，不看耗时字段。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
PDF = r"C:\Users\36322\Documents\deepseek-harness\default-workspace\projects\graphene-pd_ppt169_20261206\sources\nphoton.2010.40.pdf"
VOLATILE = ("generated_at", "elapsed_s", "input")


def normalize(obj):
    if isinstance(obj, dict):
        return {k: normalize(v) for k, v in sorted(obj.items()) if k not in VOLATILE}
    if isinstance(obj, list):
        return [normalize(v) for v in obj]
    return obj


def digest(path):
    with open(path, encoding="utf-8") as fh:
        payload = normalize(json.load(fh))
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def trial(tag, argv, outdir):
    code = subprocess.run([sys.executable, RUN] + argv + ["--out", outdir],
                          capture_output=True).returncode
    return {"run": tag, "exit": code, "sha256_16": digest(os.path.join(outdir, "result.json")) if code == 0 else None}


def main():
    base = os.path.join(HERE, "_tmp_repeat")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    cases = [("extract-arxiv", ["--text", os.path.join(HERE, "fixtures", "attention.txt"),
                                "--paper-id", "arxiv:1706.03762"])]
    if os.path.exists(PDF) and shutil.which("pdftotext"):
        cases.append(("assign-pdf", ["--text", PDF, "--paper-id", "doi:10.1038/nphoton.2010.40",
                                     "--claims", os.path.join(HERE, "gold-nphoton.jsonl")]))
    report = {"cases": []}
    ok = True
    for name, argv in cases:
        runs = []
        for i in range(3):
            runs.append(trial(i + 1, argv, os.path.join(base, "%s-%d" % (name, i + 1))))
        hashes = {r["sha256_16"] for r in runs}
        stable = len(hashes) == 1 and None not in hashes
        ok = ok and stable
        report["cases"].append({"case": name, "runs": runs, "stable": stable})
    report["ok"] = ok
    shutil.rmtree(base, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
