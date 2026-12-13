"""一条命令跑完全部自检，打印汇总。改一处规则后用它，不再手敲十几个脚本。

用法：
    python tests/run_all.py            # 跑全部
    python tests/run_all.py evaluate   # 只跑名字里含 evaluate 的
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP = {"run_all.py"}


def _summary(name, out, code):
    """从脚本输出里取一行可读结论。"""
    out = (out or "").strip()
    m = re.search(r"TOTAL n=(\d+).*precision=([\d.]+) recall=([\d.]+)", out)
    if m:
        return "n=%s P=%s R=%s" % m.groups()
    try:
        data = json.loads(out[out.find("{"):out.rfind("}") + 1])
        if isinstance(data, dict):
            if "ok" in data:
                extra = ""
                if data.get("failures"):
                    extra = " | " + "; ".join(str(x) for x in data["failures"][:2])
                elif "questions" in data:
                    extra = " | q=%s" % data["questions"]
                return ("ok" if data["ok"] else "FAIL") + extra
            if "overall" in data:
                return " ".join("%s=%.2f" % (k, v["rate"]) for k, v in data["overall"].items())
    except Exception:
        pass
    if '"sha256_16"' in out:
        hashes = re.findall(r'"sha256_16":\s*"([0-9a-f]+)"', out)
        return "hash " + ",".join(sorted(set(hashes)))
    return (out.splitlines()[-1][:60] if out else "")


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    scripts = sorted(f for f in os.listdir(HERE)
                     if f.endswith(".py") and f not in SKIP
                     and (only is None or only in f))
    rows, bad = [], 0
    for name in scripts:
        t0 = time.time()
        p = subprocess.run([sys.executable, os.path.join(HERE, name)],
                           capture_output=True, timeout=900)
        out = (p.stdout or b"").decode("utf-8", "replace")
        err = (p.stderr or b"").decode("utf-8", "replace")
        ok = p.returncode == 0
        if not ok:
            bad += 1
        rows.append((name, ok, _summary(name, out, p.returncode), time.time() - t0,
                     err.strip().splitlines()[-1][:80] if err.strip() else ""))

    width = max(len(r[0]) for r in rows) if rows else 10
    for name, ok, summary, dt, err in rows:
        print("%-*s %-4s %6.1fs  %s" % (width, name, "ok" if ok else "FAIL", dt, summary))
        if err:
            print("%-*s      %s" % (width, "", err))
    print("\n%d/%d passed" % (len(rows) - bad, len(rows)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
