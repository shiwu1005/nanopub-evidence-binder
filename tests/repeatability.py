"""重复性验证：同一输入跑 3 次，结果必须逐字节一致（时间戳与耗时除外）。

对应平台的"3 个案例 × 3 次重复"要求。用内容哈希比对，不看耗时字段。
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
VOLATILE = ("generated_at", "elapsed_s", "input")


def find_pdf():
    """PDF 用例的输入从哪来：环境变量 NANOPUB_PDF，或 tests/fixtures/*.pdf。

    仓库里不放 PDF（提交包只收文本文件），所以缺 PDF 或缺 pdftotext 时这一档跳过，
    跳过原因写进报告，不伪装成通过。
    """
    cands = [os.environ.get("NANOPUB_PDF") or ""]
    cands += sorted(glob.glob(os.path.join(HERE, "fixtures", "*.pdf")))
    for cand in cands:
        if cand and os.path.exists(cand):
            return cand
    return None


PDF = find_pdf()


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
    if PDF and shutil.which("pdftotext"):
        cases.append(("assign-pdf", ["--text", PDF, "--paper-id", "doi:10.1038/nphoton.2010.40",
                                     "--claims", os.path.join(HERE, "gold-nphoton.jsonl")]))
    elif PDF:
        # 没有 poppler 时走内置解析器（run.py 自动降级）。两条路径的哈希不同，
        # 报告里用 case 名区分，别把一个环境的哈希说成另一个环境的。
        cases.append(("assign-pdf-builtin", ["--text", PDF, "--paper-id", "doi:10.1038/nphoton.2010.40",
                                            "--claims", os.path.join(HERE, "gold-nphoton.jsonl")]))
    report = {"cases": [], "skipped": []}
    ok = True
    for name, argv in cases:
        runs = []
        for i in range(3):
            runs.append(trial(i + 1, argv, os.path.join(base, "%s-%d" % (name, i + 1))))
        hashes = {r["sha256_16"] for r in runs}
        stable = len(hashes) == 1 and None not in hashes
        ok = ok and stable
        report["cases"].append({"case": name, "runs": runs, "stable": stable})
    if len(cases) == 1:
        report["skipped"].append(
            "assign-pdf: 需要一份论文 PDF（NANOPUB_PDF=<路径> 或 tests/fixtures/*.pdf）与 pdftotext；"
            "当前 %s" % ("有 PDF 但缺 pdftotext" if PDF else "没有 PDF"))
    report["ok"] = ok
    shutil.rmtree(base, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
