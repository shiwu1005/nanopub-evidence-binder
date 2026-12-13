"""输入适配的回归测试：四种进入方式都要能跑完并产出结构完整的结果。

A 目录里的 case.json 指向 PDF（真实双栏论文）
B 目录里只有论文文件、没有 case.json
C case.json 自带外部断言（assign 模式）
D case.json 不是合法 JSON（当成纯文本，不崩）
E 空目录（输出空结果，不崩）
"""
import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import caseio                                      # noqa: E402  "这台机器有没有 poppler"只问它


def find_pdf():
    """A 档要的真实双栏 PDF：环境变量 NANOPUB_PDF，或 tests/fixtures/*.pdf。

    仓库不放 PDF（提交包只收文本），找不到就跳过 A 档并写明原因。
    """
    cands = [os.environ.get("NANOPUB_PDF") or ""]
    cands += sorted(glob.glob(os.path.join(HERE, "fixtures", "*.pdf")))
    for cand in cands:
        if cand and os.path.exists(cand):
            return cand
    return None


PDF = find_pdf()


def run(argv):
    p = subprocess.run([sys.executable, RUN] + argv, capture_output=True)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def load(out):
    with open(os.path.join(out, "result.json"), encoding="utf-8") as fh:
        return json.load(fh)


def check(cond, msg, failures):
    if not cond:
        failures.append(msg)
    return cond


def main():
    failures, notes = [], []
    tmp = os.path.join(HERE, "_tmp_adapter")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        # A：PDF
        if PDF and caseio._find_poppler("pdftotext"):
            d = os.path.join(tmp, "a")
            os.makedirs(os.path.join(d, "input"))
            shutil.copy(PDF, os.path.join(d, "input", "paper.pdf"))
            with open(os.path.join(d, "case.json"), "w", encoding="utf-8") as fh:
                json.dump({"case_id": "a", "papers": [{"path": "input/paper.pdf"}]}, fh)
            code, _, err = run(["--case", os.path.join(d, "case.json"), "--out", os.path.join(d, "out")])
            check(code == 0, "A exit %s %s" % (code, err[:120]), failures)
            r = load(os.path.join(d, "out"))
            meta = r["papers"][0]["paper"]["meta"]
            check(r["papers"][0]["stats"]["blocks"] > 10, "A blocks too few", failures)
            # 不写死某一篇 PDF 的 DOI/年份：NANOPUB_PDF 可以是任何一篇论文。
            # 改校验"元数据与正文自洽"——抽到的 DOI / 年份必须真的在正文里出现过。
            text, _how = caseio.read_text_with_source(PDF)
            if meta.get("doi"):
                check(meta["doi"].lower() in text.lower().replace("\n", ""),
                      "A doi not found in text: %s" % meta["doi"], failures)
            if meta.get("year"):
                check(str(meta["year"]) in text, "A year not found in text: %s" % meta["year"], failures)
            np_ = json.load(open(os.path.join(d, "out", "nanopubs.jsonld"), encoding="utf-8"))
            cit = np_["papers"][0]["nanopubs"][0]["provenance"]["citation"]
            check((cit.get("year") or "") == (str(meta.get("year")) if meta.get("year") else ""),
                  "A citation year %r != meta year %r" % (cit.get("year"), meta.get("year")), failures)
            if meta.get("authors"):
                first = str(meta["authors"][0]).split()[-1]
                check(first.lower() in text.lower(), "A first author not found in text: %s" % first,
                      failures)
            notes.append("A ok: %s / %s / %s" % (meta.get("doi"), meta.get("year"),
                                                 len(meta.get("authors") or [])))
        else:
            notes.append("A skipped: pdf or pdftotext unavailable")

        # B：无 case.json
        d = os.path.join(tmp, "b")
        os.makedirs(d)
        shutil.copy(os.path.join(HERE, "fixtures", "attention.txt"), os.path.join(d, "1706.03762.txt"))
        code, _, err = run(["--input", d, "--out", os.path.join(d, "out")])
        check(code == 0, "B exit %s %s" % (code, err[:120]), failures)
        r = load(os.path.join(d, "out"))
        check(len(r["papers"]) == 1, "B paper count %d" % len(r["papers"]), failures)
        check(r["papers"][0]["paper"]["meta"].get("version") == "7", "B version missing", failures)

        # C：外部断言
        d = os.path.join(tmp, "c")
        os.makedirs(d)
        shutil.copy(os.path.join(HERE, "fixtures", "attention.txt"), os.path.join(d, "p.txt"))
        claims = ["The Transformer (big) model achieves 28.4 BLEU on WMT 2014 English-to-German.",
                  "The model was trained for 30 days on 8 GPUs."]
        with open(os.path.join(d, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "c", "paper": {"path": "p.txt"}, "claims": claims}, fh)
        code, _, err = run(["--case", os.path.join(d, "case.json"), "--out", os.path.join(d, "out")])
        check(code == 0, "C exit %s %s" % (code, err[:120]), failures)
        r = load(os.path.join(d, "out"))
        got = r["papers"][0]
        check(got["stats"]["mode"] == "assign", "C mode %s" % got["stats"]["mode"], failures)
        check(got["stats"]["claims"] == len(claims), "C claim count %d" % got["stats"]["claims"], failures)
        check(got["claims"][1]["status"] != "supported", "C false claim judged supported", failures)

        # D：坏 JSON
        d = os.path.join(tmp, "d")
        os.makedirs(d)
        with open(os.path.join(d, "case.json"), "w", encoding="utf-8") as fh:
            fh.write("this is not json { broken")
        code, _, err = run(["--case", os.path.join(d, "case.json"), "--out", os.path.join(d, "out")])
        check(code == 0, "D exit %s %s" % (code, err[:120]), failures)
        r = load(os.path.join(d, "out"))
        check(any("not valid JSON" in w for w in r["warnings"]), "D no warning", failures)

        # E：空目录
        d = os.path.join(tmp, "e")
        os.makedirs(d)
        code, _, err = run(["--input", d, "--out", os.path.join(d, "out")])
        check(code == 0, "E exit %s %s" % (code, err[:120]), failures)
        r = load(os.path.join(d, "out"))
        check(r["papers"] == [], "E expected empty papers", failures)
        check(any("no paper found" in w for w in r["warnings"]), "E no warning", failures)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(json.dumps({"ok": not failures, "failures": failures, "notes": notes}, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
