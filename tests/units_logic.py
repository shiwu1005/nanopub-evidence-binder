"""单位层单测：只验 parse / equivalent，不涉及检索与判定。

成对写"同一事实的两种写法"与"数值不同但写法相近"的两种情况下，
前者必须判等价，后者必须判不等价。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import units

SAME = [
    ("16 GHz", "16000 MHz"),
    ("1.55 um", "1550 nm"),
    ("6.1 mA/W", "6.1e-3 A/W"),
    ("50 meV", "0.05 eV"),
    ("6x6 um", "36 um2"),
    ("3e8 m/s", "3 x 10^8 m/s"),
    ("10 mW/cm2", "100 W/m2"),
    ("1.5e-3 A", "1.5 mA"),
    ("1.55 mm", "1.55 um"),
    ("10 Gbit/s", "10000 Mbit/s"),
]
DIFF = [
    ("16 GHz", "16000 kHz"),
    ("1.5 mA", "1.5 A"),
    ("60x60 um", "6x6 um"),
    ("0.5 eV", "0.05 eV"),
    ("100 W/m2", "1 mW/cm2"),
]


def eq(a, b):
    qa = [q for q in units.parse(a) if q["dim"]]
    qb = [q for q in units.parse(b) if q["dim"]]
    return bool(qa and qb) and any(units.equivalent(x, y) for x in qa for y in qb)


def main():
    fails = []
    for a, b in SAME:
        if not eq(a, b):
            fails.append("should be equal: %r vs %r" % (a, b))
    for a, b in DIFF:
        if eq(a, b):
            fails.append("should differ: %r vs %r" % (a, b))
    import json
    print(json.dumps({"ok": not fails, "failures": fails,
                      "same": len(SAME), "diff": len(DIFF)}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
