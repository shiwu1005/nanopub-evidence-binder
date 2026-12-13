"""退化输入：这些输入不该让脚本崩，也不该静默产出"看起来正常"的空结果。

覆盖：空文件、纯空白、一句话、一段没有标点的长文、纯数字、二进制垃圾。
每种情况都要求：退出码 0、result.json 合法、warnings 里有可读的原因。
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")

CASES = {
    "empty.txt": "",
    "blank.txt": "   \n\n\t\n",
    "one-line.txt": "Graphene photodetectors reach 16 GHz in this device.\n",
    "no-punct.txt": ("graphene photodetector responsivity bandwidth measurement " * 400).strip(),
    "numbers.txt": "1.5 6.1 16 300 6.1 2.3 250 1000 " * 50,
    "binary.bin": "\x00\x01\x02\xff\xfe garbage \x00",
}


def main():
    base = os.path.join(HERE, "_tmp_degen")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    fails = []
    for name, content in CASES.items():
        path = os.path.join(base, name)
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(content)
        out = os.path.join(base, "out-" + name.replace(".", "_"))
        p = subprocess.run([sys.executable, RUN, "--text", path, "--out", out], capture_output=True)
        if p.returncode != 0:
            fails.append("%s exit=%d %s" % (name, p.returncode, p.stderr.decode("utf-8", "replace")[:120]))
            continue
        with open(os.path.join(out, "result.json"), encoding="utf-8") as fh:
            r = json.load(fh)
        stats = r["papers"][0]["stats"] if r["papers"] else {}
        if name in ("empty.txt", "blank.txt"):
            if not any("almost no extractable text" in w for w in r["warnings"]):
                fails.append("%s: missing no-text warning" % name)
        if name == "no-punct.txt":
            if not stats.get("spans"):
                fails.append("no-punct: chunk windows not produced")
            if not any("no claims produced" in w for w in r["warnings"]):
                fails.append("no-punct: missing no-claims warning")
        if name == "numbers.txt":
            if not any("no claims produced" in w for w in r["warnings"]):
                fails.append("numbers: missing no-claims warning")
        if name == "binary.bin":
            if not r["warnings"]:
                fails.append("binary: no warning")
    shutil.rmtree(base, ignore_errors=True)
    print(json.dumps({"ok": not fails, "failures": fails}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
