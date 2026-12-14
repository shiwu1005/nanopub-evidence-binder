"""重复性验证：同一输入跑 3 次，结果必须逐字节一致（时间戳与耗时除外）。

对应平台的"3 个案例 × 3 次重复"要求。用内容哈希比对，不看耗时字段。
PDF 案例同时报出用的是哪一层抽取（poppler / builtin）：两层的哈希不同，
报告里必须能分辨，否则换个环境就说不清"这个哈希是谁的"。
"""
import glob
import hashlib
import json
import os
import tempfile
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import segments
import caseio                                       # noqa: E402  只用来问"这台机器有没有 poppler"

VOLATILE = ("generated_at", "elapsed_s", "input")


def find_pdf():
    """PDF 用例的输入从哪来：环境变量 NANOPUB_PDF，或 tests/fixtures/*.pdf。

    仓库里不放 PDF（提交包只收文本文件），所以缺 PDF 时这一档跳过，
    跳过原因写进报告，不伪装成通过。
    """
    cands = [os.environ.get("NANOPUB_PDF") or ""]
    cands += sorted(glob.glob(os.path.join(HERE, "fixtures", "*.pdf")))
    for cand in cands:
        if cand and os.path.exists(cand):
            return cand
    return None


PDF = find_pdf()
HAS_POPPLER = bool(caseio._find_poppler("pdftotext"))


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


def trial(tag, argv, outdir, extra_env=None):
    env = dict(os.environ)
    env.pop("NANOPUB_PDF_LAYER", None)
    env.update(extra_env or {})
    code = subprocess.run([sys.executable, RUN] + argv + ["--out", outdir],
                          capture_output=True, env=env).returncode
    return {"run": tag, "exit": code, "sha256_16": digest(os.path.join(outdir, "result.json")) if code == 0 else None}


def extractor_of(outdir):
    """这次运行实际用的抽取层（run.py 写在 paper.meta.text_extractor 里）。"""
    try:
        with open(os.path.join(outdir, "result.json"), encoding="utf-8") as fh:
            meta = json.load(fh)["papers"][0]["paper"]["meta"]
        return meta.get("text_extractor") or meta.get("source")
    except Exception:
        return None


def main():
    base = os.path.join(HERE, "_tmp_repeat")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    pdf_argv = ["--text", PDF, "--paper-id", "doi:10.1038/nphoton.2010.40",
                "--claims", segments.gold_claims_file(HERE, "nphoton", tempfile.mkdtemp(prefix="nanopub-"))] if PDF else None
    cases = [("extract-arxiv", ["--text", os.path.join(HERE, "fixtures", "attention.txt"),
                                "--paper-id", "arxiv:1706.03762"], None)]
    if PDF:
        # 只跑一档：实际用的抽取层由 run.py 自己决定（poppler 优先，缺了才用内置），
        # 报告里如实打印 extractor，别把某一层的哈希当成另一层的。
        cases.append(("assign-pdf", pdf_argv, None))
    report = {"cases": [], "skipped": []}
    ok = True
    for name, argv, env in cases:
        runs = []
        for i in range(3):
            runs.append(trial(i + 1, argv, os.path.join(base, "%s-%d" % (name, i + 1)), env))
        hashes = {r["sha256_16"] for r in runs}
        stable = len(hashes) == 1 and None not in hashes
        ok = ok and stable
        report["cases"].append({"case": name, "extractor": extractor_of(os.path.join(base, "%s-1" % name)),
                                "runs": runs, "stable": stable})
    if not PDF:
        report["skipped"].append(
            "assign-pdf / assign-pdf-builtin: 需要一份论文 PDF"
            "（NANOPUB_PDF=<路径> 或 tests/fixtures/*.pdf）；当前没有 PDF")
    report["ok"] = ok
    shutil.rmtree(base, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
