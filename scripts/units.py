"""量纲与换算：把"数字+单位"折成基准量纲上的数值再比较。

为什么需要：断言写 `16000 MHz`、论文写 `16 GHz`，字面不同但事实相同；
只比字符串会把这类正确断言判成数值冲突。反过来 `6.1 A/W` 与 `6.1 mA/W` 字面几乎一样，
事实差 1000 倍，必须判冲突。两者只有换算到同一量纲才能区分。

已知噪声：PDF 字体层常把 `μm` 读成 `mm`（μ 丢失）。`mm` 与 `um` 之间的差异一律按相等处理，
这是为上游错误让路，代价是真正的 mm/μm 混用抓不到。
"""
import re

# 基准量纲：freq=Hz, len=m, power=W, current=A, volt=V, resp=A/W, rate=bit/s, time=s,
# area=m^2, energy=eV
UNITS = {
    "hz": ("freq", 1.0), "khz": ("freq", 1e3), "mhz": ("freq", 1e6),
    "ghz": ("freq", 1e9), "thz": ("freq", 1e12),
    "nm": ("len", 1e-9), "um": ("len", 1e-6), "mm": ("len", 1e-3),
    "cm": ("len", 1e-2), "m": ("len", 1.0),
    "uw": ("power", 1e-6), "mw": ("power", 1e-3), "w": ("power", 1.0), "kw": ("power", 1e3),
    "ua": ("current", 1e-6), "ma": ("current", 1e-3), "a": ("current", 1.0),
    "uv": ("volt", 1e-6), "mv": ("volt", 1e-3), "v": ("volt", 1.0), "kv": ("volt", 1e3),
    "ua/w": ("resp", 1e-6), "na/w": ("resp", 1e-9),
    "ma/w": ("resp", 1e-3), "a/w": ("resp", 1.0),
    "nw": ("power", 1e-9), "pw": ("power", 1e-12),
    "gbit/s": ("rate", 1e9), "mbit/s": ("rate", 1e6), "kbit/s": ("rate", 1e3), "bit/s": ("rate", 1.0),
    "gbit s-1": ("rate", 1e9), "mbit s-1": ("rate", 1e6),
    "hour": ("time", 3600.0), "hours": ("time", 3600.0), "hr": ("time", 3600.0),
    "min": ("time", 60.0), "mins": ("time", 60.0), "minute": ("time", 60.0),
    "minutes": ("time", 60.0), "second": ("time", 1.0), "seconds": ("time", 1.0),
    "day": ("time", 86400.0), "days": ("time", 86400.0),
    "s": ("time", 1.0), "ms": ("time", 1e-3), "us": ("time", 1e-6),
    "ns": ("time", 1e-9), "ps": ("time", 1e-12), "fs": ("time", 1e-15),
    "mev": ("energy", 1e-3), "ev": ("energy", 1.0),
    "k": ("temp", 1.0), "degc": ("temp", 1.0), "°c": ("temp", 1.0),
    "km/s": ("speed", 1e3), "m/s": ("speed", 1.0), "cm/s": ("speed", 1e-2), "mm/s": ("speed", 1e-3),
}
AREA = {"nm2": 1e-18, "um2": 1e-12, "mm2": 1e-6, "cm2": 1e-4, "m2": 1.0}
AREA_BARE = {"nm": 1e-18, "um": 1e-12, "mm": 1e-6, "cm": 1e-4, "m": 1.0}
# 复合单位：分子/分母，值为 分子因子 / 分母因子
COMPOUND = {
    "w/cm2": ("intensity", 1e4), "mw/cm2": ("intensity", 10.0), "uw/cm2": ("intensity", 0.01),
    "w/m2": ("intensity", 1.0), "mw/m2": ("intensity", 1e-3),
    "a/cm2": ("density", 1e4), "ma/cm2": ("density", 10.0), "ua/cm2": ("density", 0.01),
    "a/m2": ("density", 1.0),
    "ohm cm": ("resistivity", 1.0), "ohm*cm": ("resistivity", 1.0), "ohm·cm": ("resistivity", 1.0),
}

SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12, "万": 1e4, "亿": 1e8}


# 欧洲写法的小数逗号：0,965 / 236,7 / 1.234,5。逗号后三位通常是千分位（1,000），不转。
_DE3 = re.compile(r"(?<![\d.,])(\d{1,3})\.(\d{3}),(\d{1,2})(?![\d,])")
_DE0 = re.compile(r"(?<![\d.,])0,(\d{1,3})(?![\d,])")
_DE2 = re.compile(r"(?<![\d.,])(\d{1,3}),(\d{1,2})(?![\d,])")


def normalize_decimal(text):
    """把小数逗号统一成小数点，避免 0,965 被读成 965。"""
    t = str(text or "")
    t = _DE3.sub(r"\1\2.\3", t)
    t = _DE0.sub(r"0.\1", t)
    return _DE2.sub(r"\1.\2", t)

NUM = r"\d+(?:,\d{3})*(?:\.\d+)?"
_KEYS = sorted(list(UNITS) + list(AREA) + list(COMPOUND), key=len, reverse=True)
UNIT_ALT = "|".join(re.escape(u) for u in _KEYS)
SCIRE = re.compile(r"(%s)\s*(?:[×x]\s*10\s*\^?\s*([-−]?\d+)|[eE]\s*([-−]?\d+))" % NUM)
CITE = re.compile(r"\[[0-9,\s–-]+\]")

WORD_AREA_RE = re.compile(r"(%s)\s*(?:square|sq\.?)\s*(micro|nano|milli)?\s*met(?:re|er)s?"
                          % NUM, re.I)
RANGE_RE = re.compile(r"(%s)\s*[-–—~]\s*(%s)\s*(%s)\b" % (NUM, NUM, UNIT_ALT), re.I)
PLUSMINUS_RE = re.compile(r"(%s)\s*(?:±|\+/-)\s*(%s)\s*(%s)\b" % (NUM, NUM, UNIT_ALT), re.I)
AREA_RE = re.compile(r"(%s)\s*[×x]\s*(%s)\s*(%s)\b" % (NUM, NUM, UNIT_ALT), re.I)
QTY_RE = re.compile(r"(%s)\s*(?:(thousand|million|billion|trillion|万|亿)\s*)?(%s)\b"
                    % (NUM, UNIT_ALT), re.I)


def _norm(text):
    t = str(text or "")
    t = CITE.sub(lambda m: " " * len(m.group(0)), t)
    for a, b in (("μ", "u"), ("µ", "u"), ("²", "2"), ("³", "3"), ("−", "-")):
        t = t.replace(a, b)
    # 上标丢失后的写法：mA W21 / Gbit s21 → mA/W、Gbit/s
    t = re.sub(r"\b(mA|uA|A)\s+W\s*(?:21|-1)\b", r"\1/W", t)
    t = re.sub(r"\b(Gbit|Mbit|kbit)\s+s\s*(?:21|-1)\b", r"\1/s", t)
    # 科学计数法先折算成普通数字，后面的单位解析才能接上
    def _sci(m):
        val = float(m.group(1).replace(",", ""))
        exp = m.group(2) or m.group(3)
        v = val * (10 ** int(exp.replace("−", "-")))
        return "%.12g" % v
    t = SCIRE.sub(_sci, t)
    return t


def _factor(unit):
    u = unit.lower().replace(" ", "")
    if u in COMPOUND:
        return COMPOUND[u]
    if u in AREA:
        return "area", AREA[u]
    if u in UNITS:
        return UNITS[u]
    return None, None


def parse(text):
    """返回 [{num, unit, dim, base, lo, hi, raw}]，按出现顺序。
    无单位的数字也会返回（dim=None），由调用方决定怎么用。"""
    t = _norm(text)
    out, taken = [], []

    def free(sp):
        return not any(s <= sp[0] < e for s, e in taken)

    for m in WORD_AREA_RE.finditer(t):
        if not free(m.span()):
            continue
        val = float(m.group(1).replace(",", ""))
        pre = (m.group(2) or "").lower()
        factor = {"micro": 1e-12, "nano": 1e-18, "milli": 1e-6}.get(pre, 1.0)
        base = val * factor
        uword = {"micro": "um2", "nano": "nm2", "milli": "mm2"}.get(pre, "m2")
        out.append({"num": m.group(1), "unit": uword, "dim": "area", "base": base,
                    "mant": val, "lo": base, "hi": base, "raw": m.group(0).strip()})
        taken.append(m.span())

    for rx, kind in ((AREA_RE, "area"), (RANGE_RE, "range"), (PLUSMINUS_RE, "pm")):
        for m in rx.finditer(t):
            if not free(m.span()):
                continue
            a, b, unit = m.group(1), m.group(2), m.group(3)
            va, vb = float(a.replace(",", "")), float(b.replace(",", ""))
            dim, factor = _factor(unit)
            if kind == "area":
                dim, factor = "area", AREA_BARE.get(unit.lower().replace(" ", ""), 1.0)
                base = va * vb * factor
                lo = hi = base
            elif kind == "range":
                lo, hi = va * factor, vb * factor
                base = (lo + hi) / 2
            else:
                lo, hi = (va - vb) * factor, (va + vb) * factor
                base = va * factor
            out.append({"num": a, "unit": unit.lower(), "dim": dim, "base": base,
                        "mant": va * vb if kind == "area" else va,
                        "lo": lo, "hi": hi, "raw": m.group(0).strip()})
            taken.append(m.span())

    for m in QTY_RE.finditer(t):
        if not free(m.span()):
            continue
        unit_raw = m.group(3)
        # 单字母单位必须与数字分开，否则 "86100A"、"3D" 这类型号会被当成量
        if len(unit_raw) == 1 and m.start(3) == m.end(1):
            continue
        val = float(m.group(1).replace(",", ""))
        scale = SCALES.get((m.group(2) or "").lower(), 1.0)
        unit = unit_raw
        dim, factor = _factor(unit)
        base = val * scale * (factor or 1.0)
        out.append({"num": m.group(1), "unit": unit.lower(), "dim": dim, "base": base,
                    "mant": val * scale, "lo": base, "hi": base, "raw": m.group(0).strip()})
        taken.append(m.span())
    out.sort(key=lambda q: t.find(q["raw"]) if q["raw"] in t else 0)
    return out


def equivalent(a, b, rel=0.01):
    if not a.get("dim") or a["dim"] != b.get("dim"):
        return False
    if {a.get("unit"), b.get("unit")} <= {"mm", "um", "mm2", "um2"}:
        # 字体层 μm↔mm 噪声：只当"同一数值换了前缀写法"时放行（1.55 mm ≡ 1.55 um），
        # 数值本身不同（60×60 um vs 6×6 mm）仍按冲突处理。
        ma, mb = a.get("mant", a["base"]), b.get("mant", b["base"])
        return abs(ma - mb) <= max(abs(ma), abs(mb)) * rel
    tol = abs(a["base"]) * rel + max(abs(a["hi"] - a["lo"]), abs(b["hi"] - b["lo"]))
    return abs(a["base"] - b["base"]) <= tol


def check(claim, quote):
    """返回 (unit_conflicts, equivalent_numbers, all_equivalent)。
    all_equivalent 表示断言里所有带单位/量纲的量都能在引文中找到等价量——
    这是"换单位写法"的判据，可用来放宽词面重合要求。"""
    quote, claim = normalize_decimal(quote), normalize_decimal(claim)
    qqs = parse(quote)
    bad, ok = [], set()
    dim_qs = [q for q in parse(claim) if q["dim"]]
    for q in dim_qs:
        if any(equivalent(q, x) for x in qqs if x["dim"] == q["dim"]):
            ok.add(q["num"])
            continue
        same = [x for x in qqs if x["num"] == q["num"] and x["unit"] and x["unit"] != q["unit"]]
        if same:
            bad.append("%s %s≠%s" % (q["num"], q["unit"], same[0]["unit"]))
    return bad, ok, bool(dim_qs) and len(ok) == len(dim_qs)


if __name__ == "__main__":
    import sys
    for s in sys.argv[1:]:
        print(s, "→", [(q["raw"], q["dim"], q["base"]) for q in parse(s)])
