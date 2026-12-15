"""PDF 边界输入：无文本层、加密、截断、坏 case.json。只断言"行为符合预期"，不评科学质量。"""
import io
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")


def make_pdf(path, encrypted=False, truncated=False, blank=False):
    content = b"" if blank else b"BT /F1 12 Tf 72 720 Td (The model achieves 90.1% accuracy on the benchmark.) Tj ET\n"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    if encrypted:
        objs.append(b"<< /Filter /Standard /V 1 /R 2 /O <" + b"00" * 32 + b"> /U <" + b"00" * 32 + b"> /P -1 >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offs = []
    for i, body in enumerate(objs, 1):
        offs.append(out.tell())
        out.write(("%d 0 obj\n" % i).encode() + body + b"\nendobj\n")
    xref_at = out.tell()
    out.write(("xref\n0 %d\n" % (len(objs) + 1)).encode())
    out.write(b"0000000000 65535 f \n")
    for off in offs:
        out.write(("%010d 00000 n \n" % off).encode())
    trailer = "<< /Size %d /Root 1 0 R" % (len(objs) + 1)
    if encrypted:
        trailer += " /Encrypt %d 0 R" % len(objs)
    trailer += " >>"
    out.write(("trailer\n" + trailer + "\nstartxref\n%d\n%%%%EOF\n" % xref_at).encode())
    data = out.getvalue()
    if truncated:
        data = data[: int(len(data) * 0.6)]
    with open(path, "wb") as fh:
        fh.write(data)


def run_case(base, label, args):
    out = os.path.join(base, "out-" + label)
    p = subprocess.run([sys.executable, RUN] + args + ["--out", out], capture_output=True)
    if p.returncode != 0:
        return None, "%s exit=%d %s" % (label, p.returncode, p.stderr.decode("utf-8", "replace")[:160])
    rp = os.path.join(out, "result.json")
    if not os.path.exists(rp):
        return None, "%s: no result.json" % label
    return json.load(open(rp, encoding="utf-8")), None


def main():
    base = os.path.join(HERE, "_tmp_pdf_edge")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    fails = []

    blank = os.path.join(base, "blank.pdf")
    make_pdf(blank, blank=True)
    r, err = run_case(base, "blank", ["--text", blank])
    if err:
        fails.append(err)
    else:
        if r.get("status") != "partial":
            fails.append("blank pdf: status=%s, expected partial" % r.get("status"))
        if (r.get("stats") or {}).get("claims"):
            fails.append("blank pdf: expected 0 claims")
        if not any("almost no extractable text" in w for w in r.get("warnings") or []):
            fails.append("blank pdf: missing no-text warning")

    enc = os.path.join(base, "enc.pdf")
    make_pdf(enc, encrypted=True)
    r, err = run_case(base, "enc", ["--text", enc])
    if err:
        fails.append(err)
    else:
        kinds = [e.get("kind") for e in (r.get("errors") or [])]
        detail = " ".join(str(e.get("detail")) for e in (r.get("errors") or []))
        if r.get("status") != "failed" or "text_unavailable" not in kinds:
            fails.append("encrypted pdf: expected failed/text_unavailable, got %s %s" % (r.get("status"), kinds))
        if "encrypted" not in detail.lower():
            fails.append("encrypted pdf: reason not stated (%s)" % detail[:120])
        if (r.get("stats") or {}).get("claims"):
            fails.append("encrypted pdf: produced claims from ciphertext")

    empty_case = os.path.join(base, "empty.json")
    io.open(empty_case, "w", encoding="utf-8").write(json.dumps({"case_id": "e", "papers": []}))
    r, err = run_case(base, "empty", ["--case", empty_case])
    if err:
        fails.append(err)
    else:
        kinds = [e.get("kind") for e in (r.get("errors") or [])]
        if "no_papers" not in kinds:
            fails.append("empty case: expected no_papers error, got %s" % kinds)

    bad_case = os.path.join(base, "bad.json")
    io.open(bad_case, "w", encoding="utf-8").write("{not json")
    r, err = run_case(base, "bad", ["--case", bad_case])
    if err:
        fails.append(err)
    else:
        if not any("not valid JSON" in w for w in r.get("warnings") or []):
            fails.append("broken case.json: expected a JSON warning")

    shutil.rmtree(base, ignore_errors=True)   # 测试产物不进提交包（.pdf/.jsonl 会被 preflight 拒）
    if fails:
        for f in fails:
            print("FAIL:", f)
        return 1
    print(json.dumps({"ok": True, "cases": ["blank.pdf", "encrypted.pdf", "empty case", "broken case.json"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
