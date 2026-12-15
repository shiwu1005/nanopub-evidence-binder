"""断言抽取、清洗与判定。

两种模式共用本模块：
  extract —— 从论文自身抽断言，证据是断言所在句及其邻句（"落地证据"），
             判定的是"这句话有没有被原文支撑、有没有说过头"；
  assign  —— 给定外部断言（摘要、审稿意见、问答），在正文里检索最小证据片段，
             判定的是"找得到找不到、数值与极性对不对"。

数值检查只针对"测量型数字"：小数、百分数、带单位的量、≥20 的整数；
引用编号 [13]、公式序号 (2)、指数 10−9 之类不参与，避免把格式噪声当成事实冲突。
"""
import json
import math
import os
import os
import re
from collections import Counter

import segments
import units

SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(“\"∗†‡§])|(?<=[。！？；])")
NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?(?:\s?%|×|x)?")
CITE = re.compile(r"\[[0-9,\s–-]+\]")
# 单独一个"无"多是构词（无腔、无偏压、无源），不能当否定；只认"无法/无明显/无响应"这类
NEG = re.compile(r"\b(not|no|never|without|none|cannot|isn'?t|aren'?t|doesn'?t|don'?t|fail(ed)? to)\b"
                 r"|(不|未|没有|并非|不能|无法|无明显|无显著|无任何|无变化|无响应|无影响)", re.I)
CLAIM_VERB = re.compile(
    r"\b(is|are|was|were|has|have|had|shows?|achiev\w*|improv\w*|reduc\w*|outperform\w*|require[sd]?|"
    r"consists?|train(?:ed|s)?|reach(?:es|ed)?|establish\w*|allow\w*|suggest\w*|indicat\w*|"
    r"demonstrat\w*|obtain\w*|gain(?:s|ed)?|exceed\w*|use[sd]?|perform\w*|report\w*|att(?:ain|ains|ained)\w*|"
    r"measur\w*|show(?:ed|n)?)\b"
    r"|(达到|表明|显示|提高|降低|优于|需要|采用|使用|证明|报道|提出|实现|测得|获得|给出|"
    r"说明|发现|认为|可达|高达|约为|受限于|增至|提升|为|是)", re.I)
SKIP_START = re.compile(r"^(fig(ure)?|table|algorithm|appendix|references|abstract)\b", re.I)

# 2026-12-15：抽取噪声。致谢/脚注/机构名不是科研断言；小写开头多是断句残片；
# 重复词组是 PDF 抽取把图内文字/表头拼坏的指纹。
ACK_NOISE = re.compile(r"\b(thank(?:s|ed|ing)?|grateful|acknowledg\w*|funded(?:\s+by)?|funding|"
                       r"sponsored|equal\s+contribution|corresponding\s+author|"
                       r"work\s+performed\s+while|spent\s+countless)\b", re.I)
REPEAT_NOISE = re.compile(r"\b(\w+(?:\s+\w+){1,2})\s+\1\b", re.I)
SYMBOLS = set("=+^_{}\\|<>[]$§")
RESULTS_HINT = re.compile(r"result|conclusion|discussion|experiment|evaluation|abstract|analysis", re.I)
INTRO_HINT = re.compile(r"introduction|background|related", re.I)

def load_claims_file(path):
    """外部断言文件：每行一句，或每行一个 JSON（取 text 字段）。空行与坏行跳过。"""
    out = []
    # utf-8-sig：Windows 上记事本/PowerShell 另存的断言文件常带 BOM，
    # 用 utf-8 读会把 \ufeff 留在第一条断言开头（词面重合与实体匹配都会受影响）。
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        text = fh.read()
    if text.lstrip().startswith("["):          # .json 数组形式（平台预检不收 .jsonl）
        try:
            rows = json.loads(text)
        except json.JSONDecodeError:
            rows = []
        out = []
        for item in rows if isinstance(rows, list) else []:
            value = item.get("text") if isinstance(item, dict) else item
            if str(value or "").strip():
                out.append(str(value).strip())
        return out
    if True:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("{"):
                try:
                    out.append(str(json.loads(line).get("text", "")).strip())
                except json.JSONDecodeError:
                    continue
            else:
                out.append(line)
    return [t for t in out if t]


TAUS = {"high": 0.38, "low": 0.20, "lex_min": 0.40}


def split_sentences(text):
    return [s.strip() for s in SENT.split(text) if s.strip()]


def _norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def _words(s):
    return {w.lower() for w in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,}", s)}



def numbers_ungrounded(claim, quote):
    """数字虽然出现在引文里，但与断言的任何内容词都不在同一句（±70 字符）——
    说明它是别处的事实被借用了。返回这些数字。"""
    q = str(quote or "")
    ql = q.lower()
    words = {w for w in re.findall(r"[a-z][a-z\-]{3,}", str(claim).lower()) if w not in GENERIC}
    words |= set(re.findall(r"[\u4e00-\u9fff]{2}", str(claim)))   # 中文用二字片段判断同现
    out = []
    for n in salient_numbers(claim):
        pat = r"(?<![\d.])" + re.escape(n) + r"(?![\d])"
        hit = False
        for m in re.finditer(pat, q):
            win = ql[max(0, m.start() - 70):m.end() + 70]
            if any(w in win for w in words):
                hit = True
                break
        if not hit and re.search(pat, q):
            out.append(n)
    return out

def best_sentence(claim, span_text):
    """在句组内挑引文：优先选包含断言测量型数字的句子，再按词重合度排序。
    这样"引文"与"数值检查"看的是同一句话，避免引文与数字各说各话。"""
    sents = split_sentences(span_text) or [span_text]
    if len(sents) == 1:
        return sents[0]
    want = salient_numbers(claim)
    cw = _words(claim)
    best, best_score = sents[0], -1.0
    for s in sents:
        have = salient_numbers(s)
        hit = (len(want & have) / len(want)) if want else 0.0
        overlap = len(cw & _words(s)) / (len(cw) or 1)
        score = hit * 0.6 + overlap * 0.4 + 0.0005 * len(s)
        if score > best_score:
            best, best_score = s, score
    return best


SCI_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[×x]\s*10\s*\^?\s*([+-]?\d+)")
THOU_RE = re.compile(r"(?<=\d),(?=\d{3}\b)")


MONTHS = ("January|February|March|April|May|June|July|August|September|October|November|December|"
          "Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec")
MONTH_RE = re.compile(r"\b(?:%s)\b" % MONTHS, re.I)


def is_date_like_year(text, match):
    """`October 6, 2023`、`2023-05`、`05/2023` 里的年份不是测量值。

    不整体排除年份：断言里 "released in 2023" 仍要能核对。只在日期上下文里排除，
    否则一条带日期的断言会凭空多出一个"证据里没有的 2023"，被判成分句错配。
    """
    try:
        value = float(match.group(0).replace(",", ""))
    except ValueError:
        return False
    if not value.is_integer() or not (1900 <= value <= 2099):
        return False
    t = str(text)
    left = t[max(0, match.start() - 30):match.start()]
    right = t[match.end():match.end() + 30]
    if MONTH_RE.search(left) or MONTH_RE.search(right[:16]):
        return True
    if re.search(r"\d[/.-]$", left) or re.match(r"[/.-]\d", right):
        return True
    return False


def num_norm(text):
    """只为取数字用：2.5×10^4 → 25000，1,000 → 1000。引文本身保持原样。"""
    def sci(m):
        try:
            val = float(m.group(1)) * (10 ** int(m.group(2)))
        except (ValueError, OverflowError):
            return m.group(0)
        if val == int(val):
            return str(int(val))
        return ("%.6g" % val)
    t = SCI_RE.sub(sci, str(text))
    return THOU_RE.sub("", t)


def salient_numbers(text):
    """只保留测量型数字，返回规范化字符串集合。"""
    t = units.normalize_decimal(CITE.sub(" ", str(num_norm(text) or "")))
    out = set()
    for m in NUM_RE.finditer(t):
        raw = m.group(0).replace(" ", "")
        pct = raw.endswith("%")
        raw = raw.rstrip("%×x")
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        # 型号/数据集名里的数字（CIFAR-100、ViT-B/16、ImageNet-21k）不是测量值；
        # 但 "14M-300M" 这类量级区间的数字要保留，差别在于 token 是否以字母开头。
        a = m.start()
        while a > 0 and not t[a - 1].isspace():
            a -= 1
        b = m.end()
        while b < len(t) and not t[b].isspace():
            b += 1
        token = t[a:b]
        if re.match(r"[A-Za-z]", token) and re.search(r"[-/]\d", token):
            continue
        tail = t[m.end():m.end() + 8]
        scaled = bool(SCALE.match(tail))
        if is_date_like_year(t, m):           # 日期里的年份不算测量值
            continue
        # 小整数（12 GHz、5 V、3 dB、96 layers 之外的小值）带单位时同样是测量值，
        # 不带单位才当噪声（"2 layers" 这类序数/计数）
        unit_after = bool(re.match(r"\s?(?:%s)(?![A-Za-z])" % units.UNIT_ALT, tail, re.I))
        if pct or scaled or unit_after or not float(v).is_integer() or abs(v) >= 20:
            out.add("%.6g" % v)
    return out


def all_numbers(text):
    out = set()
    for m in NUM_RE.finditer(CITE.sub(" ", str(text or ""))):
        try:
            out.add("%.6g" % float(m.group(0).replace(" ", "").rstrip("%×x").replace(",", "")))
        except ValueError:
            continue
    return out


def negated(text):
    return bool(NEG.search(text))


# ---- 单位、实体、方向：三类"数字对但意思错"的检查 ----

UNIT_PATTERNS = [
    (r"m\s?A\s?[/ ]?\s?W\s*(?:-?1|21)?", "mA/W"),
    (r"(?<![mM])A\s?[/ ]?\s?W\s*(?:-?1|21)?", "A/W"),
    (r"Gbit\s?[/ ]?\s?s\s*(?:-?1|21)?", "Gbit/s"),
    (r"Mbit\s?[/ ]?\s?s\s*(?:-?1|21)?", "Mbit/s"),
    (r"GHz", "GHz"), (r"MHz", "MHz"), (r"kHz", "kHz"), (r"Hz", "Hz"),
    (r"dB", "dB"), (r"mW", "mW"), (r"mV", "mV"),
    (r"μm|µm|um", "um"), (r"nm", "nm"), (r"mm", "mm"), (r"cm", "cm"),
    (r"W", "W"), (r"V", "V"),
]
ENT = re.compile(r"\b(?:[A-Z]{2,}[A-Za-z0-9]*(?:[-–][A-Za-z0-9]+)?|"
                 r"[A-Z][a-z]*\d+[A-Za-z0-9]*|"          # P100、V100
                 r"[A-Z][a-z]+(?:[A-Z][a-z]+)+)\b")       # CamelCase：ImageNet、GraphCast
UNIT_ENT = {"ghz", "mhz", "khz", "hz", "db", "nm", "mm", "cm", "um", "kw", "mw", "kv", "mv"}
UP_WORDS = ("faster", "higher", "larger", "greater", "outperform", "exceed", "better",
            "increas", "improv", "rise", "rises", "raised")
DOWN_WORDS = ("slower", "lower", "smaller", "worse", "underperform", "below",
              "decreas", "worsen", "degrad", "fall", "falls", "reduc")


SCALE = re.compile(r"\s?(thousand|million|billion|trillion|万|亿|[kKmMbB](?![a-zA-Z]))")
SCALE_CANON = {"thousand": "1e3", "万": "1e4", "k": "1e3", "K": "1e3",
               "million": "1e6", "M": "1e6", "亿": "1e8",
               "billion": "1e9", "B": "1e9", "m": "1e6", "b": "1e9",
               "trillion": "1e12"}


def quantities(text):
    """[(数值, 规范化单位)]；单位 = 可选量级词 + 单位符号，均取数字后 14 字符内。"""
    out = []
    for m in NUM_RE.finditer(CITE.sub(" ", str(text or ""))):
        raw = m.group(0).replace(" ", "").rstrip("%×x")
        try:
            v = "%.6g" % float(raw.replace(",", ""))
        except ValueError:
            continue
        tail = text[m.end():m.end() + 16]
        scale = ""
        sm = SCALE.match(tail)
        if sm:
            scale = SCALE_CANON.get(sm.group(1), "") or SCALE_CANON.get(sm.group(1).lower(), "")
            tail = tail[sm.end():]
        unit = None
        for pat, canon in UNIT_PATTERNS:
            if re.match(r"\s?" + pat, tail):
                unit = canon
                break
        out.append((v, (scale + "/" if scale else "") + (unit or "")))
    return out


def unit_conflicts(claim, quote):
    """同一数值在断言与引文中的单位不一致 → 冲突。
    例外：μm 与 mm 在 PDF 字体层常被读混（μ 丢成 m），只报冲突不报错，故不判冲突。"""
    qmap = {}
    for v, u in quantities(quote):
        if u:
            qmap.setdefault(v, set()).add(u)
    bad = []
    for v, u in quantities(claim):
        if not u or v not in qmap:
            continue
        cand = qmap[v]
        if u in cand:
            continue
        if u in ("mm", "um") and cand <= {"mm", "um"}:
            continue
        bad.append("%s%s≠%s" % (v, u, "/".join(sorted(cand))))
    return bad


# 中文没有词边界，但科学文本的"对象"高度集中在这些量名上：
# 只要数字所在分句里没有断言的那个量名，就不能认为数字属于该对象。
CJK_ANCHORS = (
    "响应度", "吸收率", "透过率", "反射率", "迁移率", "探测率", "量子效率", "效率",
    "带宽", "增益", "面积", "层数", "参数量", "准确率", "精度", "误差", "噪声",
    "温度", "偏压", "电压", "电流", "功率", "波长", "频率", "厚度", "长度", "速度",
    "时间", "浓度", "电阻", "电容", "沟道", "势垒", "带隙", "周期", "占空比", "焦距",
)


def _anchors(text):
    t = str(text or "")
    return [a for a in CJK_ANCHORS if a in t]


def cjk_clause_conflict(claim, quote):
    """中文版"数字与对象必须同分句"。

    例：引文"吸收率可达 0.965，响应度最高达到 236.7 A/W"，断言"响应度为 0.965 A/W"。
    0.965 所在分句里没有"响应度"，只有"吸收率"——数字绑到了别的对象上。
    """
    q, c = str(quote or ""), str(claim or "")
    q_anchors = _anchors(q)
    if not q_anchors:
        return None
    c_anchors = [a for a in q_anchors if a in c]
    if not c_anchors:
        return None
    for n in salient_numbers(c):
        if n not in q:
            continue
        for cl in re.split(r"[，,；;。！？]", q):
            if n not in cl:
                continue
            if any(a in cl for a in c_anchors):
                break                                # 数字与对象同分句，正常
            if any(a in cl for a in q_anchors):
                return n                             # 数字分句里装的是别的量名
            break
    return None


def entity_conflicts(claim, quote):
    """断言里的型号/缩写（P100、V100、SOI 之类）必须出现在引文中。"""
    ce = {e for e in ENT.findall(claim) if len(e) > 2 and e.lower() not in UNIT_ENT}
    qe = {e for e in ENT.findall(quote)}
    return sorted(e for e in ce if e not in qe)


def _dir_near(text):
    """只在比较词附近判断方向，避免整句里 other/smaller 等词干扰。
    有 ' than ' 时取它前 60 字符到后 20 字符的窗口。"""
    t = " " + str(text or "").lower() + " "
    i = t.find(" than ")
    win = t[max(0, i - 60):i + 20] if i >= 0 else t
    up = any(w in win for w in UP_WORDS)
    down = any(w in win for w in DOWN_WORDS)
    return up, down



LIST_MARK = re.compile(r"such as|for example|for instance|e\.g\.|including|, and", re.I)
TECH_TERM = re.compile(r"\b[a-z]+(?:-[a-z]+){2,}\b")
GENERIC = set("the and for with that this these those from into than then which while where when "
              "based using used uses their there they have has been were was are".split())


def key_terms(claim):
    """断言里值得绑定的对象名：大写缩写/型号 + 连字符复合词（silicon-on-insulator）。"""
    ents = {e for e in ENT.findall(claim) if len(e) > 2 and e.lower() not in UNIT_ENT}
    ents |= {t for t in TECH_TERM.findall(str(claim).lower()) if len(t) >= 8}
    return sorted(ents)


def entity_listed_only(claim, quote):
    """对象在引文里只以"举例/列举"形式出现时降级为弱支持。
    判定：该对象的所有出现都在列举标记之后，且断言自身的其他内容词在附近一个都不出现。
    典型情形：断言说"该器件基于 silicon-on-insulator"，引文写"For example, ... and
    silicon-on-insulator facilitates ..."，说的不是同一件事。
    这是主语绑定的近似做法：抓得住"举例列举"，抓不住更隐蔽的角色错置。"""
    terms = key_terms(claim)
    if not terms:
        return False
    q = str(quote or "")
    ql = q.lower()
    words = {w for w in re.findall(r"[a-z][a-z\-]{4,}", str(claim).lower()) if w not in GENERIC}
    for term in terms:
        rest = {w for w in words if w not in term and term not in w}
        for m in re.finditer(re.escape(term.lower()), ql):
            p0 = m.start()
            before = ql[max(0, p0 - 90):p0]
            near = ql[max(0, p0 - 90):p0 + 140]
            if not LIST_MARK.search(before):
                return False
            if any(w in near for w in rest):
                return False
        if re.search(re.escape(term.lower()), ql):
            return True
    return False




# ---- 对照词典：同族对象互斥 ----
_LEX_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lexicon.json")
try:
    with open(_LEX_PATH, encoding="utf-8") as _fh:
        _RAW = json.load(_fh)
    FAMILIES = {k: [t.lower() for t in v] for k, v in _RAW.items() if not k.startswith("_")}
except (OSError, ValueError):
    FAMILIES = {}


CONTRAST_CUES = ("unlike", "than", "versus", "vs.", "vs", "compared to", "compared with",
                 "whereas", "instead of", "other than", "rather than")


def _present_as_subject(name, text):
    """对象是否作为"谈论的对象"出现：排除 "unlike silicon"、"than silicon" 这类对照用法。"""
    for m in re.finditer(re.escape(name), text):
        left = text[max(0, m.start() - 26):m.start()]
        if any(cue in left for cue in CONTRAST_CUES):
            continue
        return True
    return False


def family_conflict(claim, quote):
    """断言用了某一族的对象 A，引文只出现同族的 B，且 A 完全不出现 → 判冲突。
    例：断言说 silicon 波导，引文只讲 graphene 探测器。
    词典可增补；不使用词典时本检查自动失效，不影响其他判定。"""
    if not FAMILIES:
        return None
    c, q = str(claim).lower(), str(quote).lower()
    for fam, members in FAMILIES.items():
        in_claim = [m for m in members if m in c]
        if not in_claim:
            continue
        present = [m for m in in_claim if _present_as_subject(m, q)]
        if present:
            continue
        others = [m for m in members if m not in in_claim and _present_as_subject(m, q)]
        if others:
            return "%s≠%s(%s)" % ("/".join(in_claim), "/".join(others[:2]), fam)
    return None

COND_RE = re.compile(r"\b(under|at|when|in|with)\s+([^,.;()]{3,45})", re.I)
COND_HINT = re.compile(r"bias|voltage|temperature|pressure|vacuum|air|ambient|illumination|"
                       r"strain|humidity|concentration|flow|gate|concentration|atmosphere", re.I)


def condition_missing(claim, quote):
    """断言自带的实验条件（偏压、温度、气氛…）若在证据里找不到，降级为弱支持。
    "条件不同、数值相同"是文献核验里最常见的误判来源。"""
    ql = str(quote or "").lower()
    for m in COND_RE.finditer(str(claim)):
        snippet = m.group(2).strip()
        # 先截到谓语前，再判断是不是"带数值的条件"（at 1 V、under 300 K）；
        # "zero source-drain bias" 这类无数值条件不进检索句时不应降级。
        cut = re.split(r"\b(is|are|was|were|has|have|reaches|achieves|shows|equals|=)\b", snippet)[0]
        snippet = cut.strip()[:30]
        if not re.search(r"\d", snippet):
            continue
        qs = [q for q in units.parse(snippet) if q["dim"]]
        if qs:
            if not all(any(units.equivalent(q, y) for y in units.parse(quote)) for q in qs):
                return snippet[:40]
            continue
        words = {w for w in re.findall(r"[a-z][a-z\-]{3,}|[\u4e00-\u9fff]{2}", snippet.lower())
                 if w not in GENERIC}
        if words and sum(1 for w in words if w in ql) / len(words) < 0.5:
            return snippet[:40]
    return None


def attributed_elsewhere(claim):
    """断言本身是在转述他人工作（"X et al. showed…"），其真值不属于本文。"""
    return bool(re.search(r"\bet al\.|according to|as (shown|reported) by|"
                          r"was (first )?(demonstrated|reported) by", str(claim), re.I))


def looks_tabular(text):
    """数字占比高的短句多半是表格行：没有列名，数值无法绑定。"""
    toks = str(text or "").split()
    if len(toks) < 6:
        return False
    nums = sum(1 for t in toks if re.search(r"\d", t))
    return nums / len(toks) >= 0.3


STOPC = set("the and for with that this these those from into than then which while where when "
            "are was were has have been its their also more most over under about using based such "
            "can may does not but all any our we they it of in on to at as by or be is an a".split())


def clause_conflict(claim, quote):
    """数字与对象必须落在同一子句。列表句（"88.55% on ImageNet, 94.55% on CIFAR-100"）
    里数字和对象分属不同分句时，不能因为整句都出现过就认为支持。"""
    # 中文没有词边界，拉丁词元比对会误报；中文走 cjk_clause_conflict（量名锚点）
    _t = str(quote)
    _latin = sum(1 for ch in _t if ch.isascii() and ch.isalpha())
    if _latin < 0.3 * max(1, sum(1 for ch in _t if ch.isalpha())):
        return None
    clauses = [c for c in re.split(r"[,;，；]", str(quote)) if c.strip()]
    if len(clauses) < 2:
        return None
    # 区间端点（300 nm to 6 μm）天然跨子句，不参与"数字与对象是否同句"的判断
    span_ranges = [(m.start(), m.end()) for m in
                   re.finditer(r"\d[\w.%]*\s*(?:nm|um|μm|mm|cm|m|s|K|V|W|Hz|%|M|B|k)?\s*(?:to|–|-|~)\s*\d",
                               str(claim))]
    def toks(s):
        # 连字符要保留："imagenet-real" 不等于 "imagenet"
        return {t.strip(".") for t in re.findall(r"[a-z0-9][a-z0-9\-/]*", str(s).lower())}

    for n in salient_numbers(claim):
        for m in re.finditer(re.escape(n), claim):
            if any(a <= m.start() < b for a, b in span_ranges):
                continue
            left = claim[:m.start()].split()[-6:]
            right = claim[m.end():].split()[:6]
            ctx = [w for w in toks(" ".join(left + right)) if len(w) > 2 and w not in STOPC]
            if not ctx:
                continue
            cand = [c for c in clauses if n in c]
            if not cand:
                continue
            if any(toks(c) & set(ctx) for c in cand):
                continue
            return n
    return None


def direction_conflict(claim, quote):
    cu, cd = _dir_near(claim)
    qu, qd = _dir_near(quote)
    if (cu and not cd) and (qd and not qu):
        return True
    if (cd and not cu) and (qu and not qd):
        return True
    return False


# ---- 标注层：把判定所依赖的片段在原文中定位出来 ----

DIR_WORDS = UP_WORDS + DOWN_WORDS + ("than",)


def annotate(text):
    """返回 [{type, text, start, end}]，type ∈ quantity / entity / direction / negation。
    偏移相对传入字符串，调用方必须对"最终写出的那段文本"调用，截断会破坏偏移。"""
    t = str(text or "")
    marks = []
    cite_spans = [m.span() for m in CITE.finditer(t)]
    for m in NUM_RE.finditer(t):
        if any(s <= m.start() < e for s, e in cite_spans):
            continue
        start, end = m.span()
        tail = t[m.end():m.end() + 16]
        sm = SCALE.match(tail)
        if sm:
            end += sm.end()
            tail = tail[sm.end():]
        for pat, canon in UNIT_PATTERNS:
            um = re.match(r"\s?" + pat, tail)
            if um:
                end += um.end()
                break
        piece = t[start:end]
        piece = piece.rstrip()                 # 单位正则可能吞掉尾随空格，end 要跟着收回
        marks.append({"type": "quantity", "text": piece,
                      "start": start, "end": start + len(piece)})
    for m in ENT.finditer(t):
        marks.append({"type": "entity", "text": m.group(0), "start": m.start(), "end": m.end()})
    low = t.lower()
    for m in re.finditer(r"\b(" + "|".join(re.escape(w) for w in DIR_WORDS) + r")\b", low):
        marks.append({"type": "direction", "text": m.group(0), "start": m.start(), "end": m.end()})
    for m in NEG.finditer(t):
        marks.append({"type": "negation", "text": m.group(0), "start": m.start(), "end": m.end()})

    marks.sort(key=lambda x: (x["start"], -(x["end"] - x["start"])))
    kept = []
    for mk in marks:
        if any(k["start"] <= mk["start"] and mk["end"] <= k["end"] for k in kept):
            continue
        kept.append(mk)
    return kept


def markup(text, marks, wrap="**"):
    """把标注片段包起来，供人读；不改变原文，偏移仍以纯文本为准。"""
    out, pos = [], 0
    for mk in marks:
        if mk["start"] < pos:
            continue
        out.append(text[pos:mk["start"]])
        out.append(wrap + text[mk["start"]:mk["end"]] + wrap)
        pos = mk["end"]
    out.append(text[pos:])
    return "".join(out)


def _junk_ratio(s):
    sym = sum(1 for ch in s if ch in SYMBOLS)
    digit = sum(1 for ch in s if ch.isdigit())
    short = sum(1 for w in s.split() if len(w) <= 2)
    words = max(1, len(s.split()))
    return sym / max(1, len(s)), digit / max(1, len(s)), short / words


def is_claim_like(s):
    cjk_ratio = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff") / max(1, len(s))
    min_len = 20 if cjk_ratio > 0.3 else 45      # 中文按字计，45 字相当于英文 45 词，过严
    if len(s) < min_len or len(s) > 480:
        return False
    if s.startswith(">") or SKIP_START.match(s):
        return False
    first = re.match(r"[^A-Za-z\u4e00-\u9fff]*([A-Za-z\u4e00-\u9fff])", s)
    if first and first.group(1).islower():
        return False                                   # "also improving…"、"it performs…"：断句残片
    if ACK_NOISE.search(s) or REPEAT_NOISE.search(s):
        return False
    # 网址、DOI、以年份引文开头的句子：不是论文的结论陈述
    if re.search(r"https?://|www\.|doi\.org|\barXiv:", s):
        return False
    if re.match(r"^\[?\(?(?:19|20)\d{2}[a-z]?\)?[,\s]", s):
        return False
    if s.count("|") >= 3 or s.count("=") >= 1:
        return False
    if re.search(r"\d\s?Table\b|\bTable \d", s):
        return False
    sym, digit, short = _junk_ratio(s)
    if sym > 0.05 or digit > 0.18:
        return False
    # 中文没有空格，按空白切出的"短词比例"不成立，只在拉丁文本上用这条
    if cjk_ratio < 0.3 and short > 0.45:
        return False
    if not re.search(r"[A-Za-z\u4e00-\u9fff]", s):
        return False
    return bool(CLAIM_VERB.search(s))


RESULT_METRIC = re.compile(
    r"\b(achie\w*|reach\w*|obtain\w*|attain\w*|achiev\w*|record\w*|yield\w*|outperform\w*|"
    r"improv\w*|reduc\w*|faster|better|higher|lower|accuracy|bleu|top-[15]|f1|precision|recall|"
    r"perplexity|wer|state-of-the-art)\b|\d+(?:\.\d+)?\s*(?:%|×|x)\b", re.I)
CITE_HINT = re.compile(r"et al\.|\((?:[^)]{0,24}?)(?:19|20)\d{2}[a-z]?(?:[;,][^)]*)?\)")


QA_STOP = set("what which how when where who why whether does do did is are was were can could should "
              "will would has have had the a an of in on at to for with by from and or as its their our "
              "we it this that these those be been being there here about into than then also "
              "device devices "
              "use used using uses achieve achieved achieves get gets obtain obtained require requires "
              "work works give gives show shows mean means happen happens make makes take takes "
              "add adds added increase increases increased reduce reduces reduced "
              "count counts claimed claim".split())
QA_QWORDS = re.compile(r"\b(what|which|how many|how much|how long|how fast|how large|when|where|who|why|"
                       r"whether|does|do|did|is|are|was|were|can|could|should|will|would|has|have|had)\b", re.I)
QA_NUMERIC = re.compile(r"\b(how many|how much|what percentage|what proportion|what fraction|what number|"
                        r"how large|how long|how fast|how accurate|what accuracy|how high|how low)\b", re.I)


def qa_query(text):
    """问句 → 检索用查询（去掉疑问词与停用词）。"""
    q = QA_QWORDS.sub(" ", str(text or ""))
    q = re.sub(r"[?？]", " ", q)
    return " ".join(w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", q)
                    if w.lower() not in QA_STOP)


def _qa_tokens(text):
    """QA 词元：保留连字符复合词（GPT-3），但把 "3-dB" 这类数字-单位拆出 "3","db"（两侧一致）。"""
    out = []
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", str(text or "")):
        wl = w.lower()
        out.append(wl)
        m = re.match(r"^(\d+(?:\.\d+)?)-([a-z]+)$", wl)
        if m:
            out.extend([m.group(1), m.group(2)])
    return out


def _qa_match(q, x):
    """查询词命中：相同，或查询词包含在句子词里（responsivity ⊂ photoresponsivity）。"""
    return q == x or (len(q) >= 5 and q in x)


_CJK_QSTOP = re.compile(
    r"什么|如何|怎么|怎样|是否|哪些|哪个|哪里|多少|几个|请问|为什么|是谁|何时|"
    r"这个|那个|这些|那些|探测器|器件|设备|装置|我们|本文|"
    r"以及|然后|如果|因为|所以|可以|能够|需要|应当|应该|"
    r"的|了|吗|呢|在|是|有|和|与|及|或|中|对|为|把|被|这|那|其")


def _qa_cjk_terms(text):
    """中文查询/句子词元：去疑问词/虚词后取 2-gram；没有词边界，二字符比单字稳。"""
    cleaned = _CJK_QSTOP.sub(" ", str(text or ""))
    out = []
    for seg in re.findall(r"[\u4e00-\u9fff]+", cleaned):
        if len(seg) == 1:
            out.append(seg)
        else:
            out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    return out


def _qa_local_vector_scores(query_terms, docs_terms):
    """本地 TF-IDF 向量余弦（词 + 中文 2-gram），纯标准库、无模型/网络。

    这里返回的是 *词面向量*，不是语义 embedding；唯一用途是给问答候选句
    一个可复现的向量相似度分量，不能替代翻译或跨语言语义模型。
    """
    if not query_terms or not docs_terms:
        return [0.0] * len(docs_terms)
    df = Counter()
    for toks in docs_terms:
        df.update(set(toks))
    n = max(1, len(docs_terms))
    idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
    qtf = Counter(query_terms)
    qv = {t: v * idf.get(t, 1.0) for t, v in qtf.items()}
    qn = math.sqrt(sum(v * v for v in qv.values())) or 1.0
    out = []
    for toks in docs_terms:
        dv = {t: v * idf.get(t, 1.0) for t, v in Counter(toks).items()}
        dn = math.sqrt(sum(v * v for v in dv.values())) or 1.0
        small, big = (qv, dv) if len(qv) <= len(dv) else (dv, qv)
        out.append(round(sum(v * big.get(t, 0.0) for t, v in small.items()) / (qn * dn), 4))
    return out


def _qa_embedding_scores(question, sentences):
    """显式选择了 local/web embedding 时，用模型向量替换 TF-IDF 向量。

    未选择或服务不可用时返回 (None, None)，调用方保留本地 TF-IDF；
    因此默认运行无网络、无模型依赖。``retrieve`` 延迟导入以避免循环导入。
    """
    if not sentences:
        return None, None
    try:
        import retrieve as _retrieve
        backend = _retrieve.embedding_backend()
        if not backend or backend == "tfidf":
            return None, None
        emb = _retrieve.embed_batch([question] + list(sentences))
        if not emb:
            return None, None
        base = emb[0]
        return [max(0.0, _retrieve._cos(base, e)) for e in emb[1:]], backend + "-embedding"
    except Exception:
        return None, None


def answer_question(question, spans, max_sentences=400):
    """在全文句子里挑最能回答问题的句子。

    返回 {sentence, span_id, page, section, score, cov, bigram, focus, focus_hit,
    numeric, vector, vector_mode}。vector 是本地 TF-IDF/中文 2-gram 余弦，
    只参与排序；不是语义 embedding，也不出网。
    2026-12-15：连字符数字-单位两侧一致（3-dB / 3 dB）、方向性词形匹配、跳过目录行、
    focus=查询最后一个实词（"3 dB bandwidth of the device" → bandwidth），由调用方门槛要求命中。
    """
    query = qa_query(question)
    tokens_q = [w for w in _qa_tokens(query) if w not in QA_STOP]
    qw = set(tokens_q)
    qc = set(_qa_cjk_terms(question))
    wants_num = bool(QA_NUMERIC.search(str(question or "")) or re.search(r"(多少|几|百分比|比例)", str(question or "")))
    if not qw and not qc:
        return None
    focus_terms = ([tokens_q[-1]] if tokens_q else []) + \
                  ([(list(_qa_cjk_terms(question)) or [""])[-1]] if qc else [])
    focus = focus_terms[-1] if focus_terms else ""
    candidates = []
    for u in spans[:max_sentences]:
        for sent in split_sentences(u["text"]):
            if len(sent) < (12 if qc else 25) or segments.is_caption(sent) or looks_citation(sent):
                continue
            # 表格行（"52.0/28.0/44.5 51.3/..."）、目录行不是回答句
            if segments.has_numeric_run(sent) or segments.looks_like_toc(sent):
                continue
            sym, digit, _short = _junk_ratio(sent)
            if digit > 0.15 or sym > 0.06:
                continue
            tokens_s = _qa_tokens(sent)
            sw = set(tokens_s)
            scj = set(_qa_cjk_terms(sent))
            hits_qw = sum(1 for q in qw if any(_qa_match(q, x) for x in sw))
            hits_cjk = len(qc & scj)
            hits = hits_qw + hits_cjk
            if hits == 0:
                continue
            total = len(qw) + len(qc)
            cov = hits / float(total) if total else 0.0
            qb = {a + " " + b for a, b in zip(tokens_q, tokens_q[1:])}
            sb = {a + " " + b for a, b in zip(tokens_s, tokens_s[1:])}
            bg_en = (len(qb & sb) / float(len(qb))) if qb else 0.0
            bg_cjk = (hits_cjk / float(len(qc))) if qc else 0.0
            bigram = (bg_en + bg_cjk) / 2.0 if (qw and qc) else (bg_en if qw else bg_cjk)
            focus_hit = any((_qa_match(f, x) for f in focus_terms for x in sw)) or \
                        any(f in scj for f in focus_terms if f and not f.isascii())
            candidates.append({"u": u, "sent": sent, "tokens_s": tokens_s, "scj": scj,
                               "cov": cov, "bigram": bigram, "focus_hit": focus_hit})
    if not candidates:
        return None
    # 本地向量：对通过过滤、且至少有一个词面命中的候选句建 TF-IDF 索引；
    # 索引只在本次问题内计算，不依赖外部模型，不产生随机性。
    q_terms = [w for w in tokens_q if w not in QA_STOP]
    q_terms.extend(qc)
    docs_terms = []
    for c in candidates:
        toks = [w for w in c["tokens_s"] if w not in QA_STOP]
        toks.extend(c["scj"])
        docs_terms.append(toks)
    vectors = _qa_local_vector_scores(q_terms, docs_terms)
    vector_mode = "local-tfidf"
    emb_vectors, emb_mode = _qa_embedding_scores(question, [c["sent"] for c in candidates])
    if emb_vectors is not None:
        vectors, vector_mode = emb_vectors, emb_mode
    best = None
    for c, vec in zip(candidates, vectors):
        sent = c["sent"]
        # 数量型问题保留原来的覆盖/数字排序：向量会偏好"提到 GPT-3 和参数"
        # 但数字更小的句子（例如 125M–13B），反而把 175B 的答案句挤下去。
        sc = 0.55 * c["cov"] + 0.45 * c["bigram"]
        if not wants_num:
            sc += 0.10 * vec
        if wants_num and salient_numbers(sent):
            sc += 0.25
        # 问句的重点词命中优先于“碰巧有很多数字”的句子；否则 focus 门槛
        # 会把真正回答问题的句子挡在最高分句子后面。
        if c["focus_hit"]:
            sc += 0.12
        if re.search(r"\b(is|are|was|were|has|have|achiev\w*|uses?|use[sd]?|requires?|takes?)\b", sent, re.I):
            sc += 0.05
        if best is None or sc > best["score"]:
            u = c["u"]
            best = {"sentence": sent.strip(), "span_id": u.get("id"), "page": u.get("page"),
                    "section": u.get("section"), "score": round(sc, 3),
                    "cov": round(c["cov"], 3), "bigram": round(c["bigram"], 3),
                    "focus": focus, "focus_hit": c["focus_hit"],
                    "numeric": bool(salient_numbers(sent)),
                    "vector": round(vec, 3), "vector_mode": vector_mode}
    return best


def score_claim(s, section=""):
    sc = 0.6 * min(3, len(salient_numbers(s)))
    sc += 0.5 if re.search(r"\b(than|compared|versus|while|whereas|because|due to)\b"
                          r"|(相比|高于|低于|优于|倍|较|而非)", s, re.I) else 0
    sc += 0.3 if re.search(r"\b(state-of-the-art|significant|improv|outperform|reduc|faster)\b", s, re.I) else 0
    sc += 0.2 if not negated(s) else 0
    # 带指标或结果动词的句子才是"关键结论"，优先留；堆引文的背景/相关工作句降权。
    if RESULT_METRIC.search(s):
        sc += 0.5
    sc -= 0.8 * min(3, len(CITE_HINT.findall(s)))
    if RESULTS_HINT.search(section or ""):
        sc += 0.5
    elif INTRO_HINT.search(section or ""):
        sc -= 0.6
    return round(sc, 3)


def best_overlap(claim, text):
    """整段引文里的词面重合率会被长表格稀释；按句（行）取最大值更接近"这句在讲这件事"。"""
    cw = {w for w in _words(claim) if w not in STOPC}
    if not cw:
        return 0.0
    pieces = [p for p in re.split(r"(?<=[.!?])\s+|\n|\u2022|\|", str(text)) if p and p.strip()]
    best = 0.0
    for piece in pieces:
        pw = {w for w in _words(piece) if w not in STOPC}
        if not pw:
            continue
        best = max(best, len(cw & pw) / len(cw))
        if best >= 1.0:
            break
    return round(best, 3)


QUESTION = re.compile(r"^\s*(?:what|which|how|when|where|who|why|whether|does|do|did|is|are|"
                      r"was|were|can|could|should|will|would|has|have|had)\b", re.I)

# 阅读任务里的祈使句/任务句（"Summarize the methods"、"Translate the abstract"）。
# 它们和显式问句一样需要按任务处理，不能被当成"待核验的科学断言"去检索。
TASK_VERB = re.compile(
    r"^\s*(?:please\s+)?(?:summari[sz]e|list|extract|identify|describe|explain|"
    r"compare|translate|verify|check|determine|report|give|provide|answer|write|"
    r"find|state|calculate|compute|discuss|critique|elaborate|respond|"
    r"read\s+and)(?=\s|[:：]|$)", re.I)
TASK_CJK = re.compile(
    r"^\s*(?:请)?(?:总结|概括|列出|提取|识别|描述|解释|比较|翻译|核验|检查|"
    r"判断|回答|写出|给出|说明|找出|计算|分析|评价|讨论)")


def task_kind(text):
    """识别任务句的类型；翻译任务交给执行模型，并由脚本/模型复核译文。"""
    t = str(text or "").strip()
    if re.match(r"^(?:please\s+)?(?:translate|翻译|请翻译|译成|译为)", t, re.I):
        return "translate"
    if re.match(r"^(?:please\s+)?(?:summari[sz]e|总结|概括)", t, re.I):
        return "summarize"
    if re.match(r"^(?:please\s+)?(?:list|列出|列举)", t, re.I):
        return "list"
    if re.match(r"^(?:please\s+)?(?:extract|提取|抽取)", t, re.I):
        return "extract"
    if re.match(r"^(?:please\s+)?(?:verify|check|核验|检查)", t, re.I):
        return "verify"
    if TASK_VERB.match(t) or TASK_CJK.match(t):
        return "task"
    return ""


LEAD_IN = re.compile(r"^(?:In particular|For example|For instance|However|Moreover|Here|Thus|"
                     r"Therefore|Additionally|In contrast|Notably|Interestingly|Finally|First|"
                     r"Second|Third|Specifically|Overall|Together|Consequently|As a result),?\s+", re.I)


def parse_svo(text):
    """粗粒度主体-关系-对象（启发式）：第一个限定动词前是主语，动词是关系，其余是对象。

    只给出可直接回查原文的片段（均为原句子串）；判不准就不给（空字典），不编。
    """
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    m = FINITE.search(t)
    if not m or m.start() < 3:
        return {}
    head = LEAD_IN.sub("", t[:m.start()].strip(" ,;:"))
    words = head.split()
    if not words or len(words) > 14:
        return {}
    rest = t[m.start():].strip()
    m2 = re.match(r"(\S+)\s+(.*)$", rest)
    relation = m2.group(1) if m2 else rest
    obj = (m2.group(2) if m2 else "").strip()
    # 助动词 + 主要动词一起作关系（"can reduce" 而不是 "can"）
    aux = {"is", "are", "was", "were", "has", "have", "had", "can", "could", "may", "might",
           "will", "would", "should", "does", "do", "did", "must"}
    if relation.lower() in aux and obj:
        m3 = re.match(r"(\S+)\s*(.*)$", obj)
        if m3:
            relation = relation + " " + m3.group(1)
            obj = m3.group(2).strip()
    return {"subject": " ".join(words), "relation": relation, "object": obj[:300] or None}


BROAD_RE = re.compile(r"\b(all|every|everyone|always|never|none|any|entire|completely|"
                      r"universally|invariably|necessarily|everywhere|anything|everything|"
                      r"without exception)\b", re.I)
SCOPE_RE = re.compile(r"\b(in this|in our|on this|on the|for the|for this|within|among|"
                      r"across|the proposed|this study|this paper|our|"
                      r"(?:for|in|on|across|over|at|within|throughout)\s+(?:all|every|each))\b", re.I)


def too_broad(text):
    """疑似"断言过宽"：出现全称/绝对化词，且没有范围限定词与数字限定。

    只给出需要人工复核的标记，不改判定状态（避免把"all existing systems"这类原文原话误杀）。
    """
    t = str(text or "")
    hits = [m.group(0).lower() for m in BROAD_RE.finditer(t)]
    if not hits:
        return []
    if SCOPE_RE.search(t):
        return []          # 有范围限定（in this study / for the ...）就不算过宽；数字本身不是范围限定
    return sorted(set(hits))


UNIVERSAL_TEXT = re.compile(
    r"\b(?:all|every|always|never|matches?\s+or\s+exceeds?|on[- ]par|"
    r"across\s+all|all\s+(?:three|datasets?|tasks?|"
    r"models?|systems?)|without\s+exception)\b", re.I)
COMPARE_HINT = re.compile(r"(?:compared\s+(?:with|to)|vs\.?|versus)", re.I)
EXCEPTION_ACK = re.compile(
    r"\b(?:except|exception|although|however|but|whereas|unlike|below|lower\s+than|"
    r"less\s+than|worse|underperform\w*|not\s+all|only\s+one|one\s+exception|"
    r"fails?\s+to|does\s+not\s+exceed)\b", re.I)
REVERSE_CONTRAST = re.compile(
    r"\b(?:except|however|but|whereas|although|lower|below|less\s+than|"
    r"not\s+all|contrary|surprisingly|only\s+on|fails?\s+to)\b", re.I)


def _compare_numbers(part):
    vals = []
    # 只取带小数的指标，避免 GPT-3/Table 4/token 数把左右序列错位。
    for m in re.finditer(r"(?<![\w.])(\d+\.\d+)(?![\d.]*[MBKkxT×])", part):
        try:
            vals.append(float(m.group(1)))
        except Exception:
            pass
    return vals


def universal_audit(text):
    """给全称结论标出“原文/回答里同时出现更低数值”的风险；不自动改状态。"""
    s = str(text or "")
    u = UNIVERSAL_TEXT.search(s)
    if not u:
        return []
    if EXCEPTION_ACK.search(s):
        return []          # 答案已经显式写出例外/转折，红队不再重复报警
    issues = []
    for sent in split_sentences(s):
        for m in COMPARE_HINT.finditer(sent):
            left = _compare_numbers(sent[:m.start()])
            right = _compare_numbers(sent[m.end():])
            # 每个比较词只看紧邻左右两数，避免一个句子里多个 vs 造成错位。
            if left and right and left[-1] < right[0]:
                issues.append({
                    "type": "universal_with_lower_value",
                    "severity": "high",
                    "phrase": u.group(0),
                    "lower": left[-1],
                    "higher": right[0],
                    "detail": "全称结论附近出现一对比较数值，前者低于后者；检查是否遗漏例外。",
                })
                break
            if issues:
                break
        if issues:
            break
    return issues


def reverse_exception_audit(text, source_text, max_hits=3):
    """反向检索：全称结论没有显式例外时，在原文找含转折/更低语义的候选句。"""
    s = str(text or "")
    if not UNIVERSAL_TEXT.search(s) or EXCEPTION_ACK.search(s):
        return []
    q = {w for w in _words(s) if w not in STOPC}
    if len(q) < 2:
        return []
    hits = []
    for sent in split_sentences(source_text or ""):
        if not REVERSE_CONTRAST.search(sent):
            continue
        sw = {w for w in _words(sent) if w not in STOPC}
        overlap = len(q & sw)
        if overlap < 2:
            continue
        hits.append({
            "type": "reverse_exception_candidate",
            "severity": "warning",
            "quote": sent.strip()[:320],
            "overlap": overlap,
        })
        if len(hits) >= max_hits:
            break
    return hits


RELATION_PATTERNS = [
    ("achieve", r"\b(?:achiev\w*|reach\w*|obtain\w*|attain\w*|record\w*)\b"),
    ("improve", r"\b(?:outperform\w*|surpass\w*|exceed\w*|improve\w*|better than|beats?|gains?\b)\b"),
    ("reduce", r"\b(?:reduc\w*|decreas\w*|lower\w*|fewer|less\b|shrink\w*|cut\w*)\b"),
    ("increase", r"\b(?:increas\w*|rais\w*|higher|grow\w*|boost\w*)\b"),
    ("compare", r"\b(?:compar\w*|versus|vs\.?|than|while|whereas)\b"),
    ("use", r"\b(?:us(?:e|es|ed|ing)|utiliz\w*|employ\w*|appl\w*|adopt\w*)\b"),
    ("propose", r"\b(?:propos\w*|introduc\w*|present\w*|develop\w*|design\w*)\b"),
    ("evaluate", r"\b(?:evaluat\w*|measur\w*|test(?:s|ed|ing)?|assess\w*|benchmark\w*)\b"),
    ("report", r"\b(?:report\w*|show\w*|find\w*|observ\w*|demonstrat\w*|reveal\w*)\b"),
    ("define", r"\b(?:defin\w*|represent\w*|denot\w*|describ\w*)\b"),
    ("require", r"\b(?:requir\w*|need\w*|depend\w*|necessitat\w*)\b"),
    ("train", r"\b(?:train\w*|finetun\w*|pre-?train\w*)\b"),
    ("generate", r"\b(?:generat\w*|produc\w*|predict\w*|yield\w*|output\w*)\b"),
    ("contain", r"\b(?:contain\w*|includ\w*|consist\w*|compris\w*)\b"),
    ("property", r"\b(?:is|are|was|were|has|have|had|remain\w*|stay\w*|keep\w*)\b"),
]
RELATION_TYPES = [name for name, _pat in RELATION_PATTERNS]


def relation_type(relation, claim=""):
    """受控关系类型：把自由文本 relation（或整句）映射到固定词表之一；映射不到返回 None。"""
    for name, pat in RELATION_PATTERNS:
        if re.search(pat, str(relation or ""), re.I):
            return name
    if not relation and claim:
        for name, pat in RELATION_PATTERNS:
            if re.search(pat, str(claim), re.I):
                return name
    return None


def is_question(text):
    """问题式输入：问号结尾，或以疑问词开头（中文以"什么/如何/是否/哪"等开头）。"""
    t = str(text or "").strip()
    if not t:
        return False
    if t.endswith("?") or t.endswith("？"):
        return True
    if QUESTION.match(t):
        return True
    if TASK_VERB.match(t) or TASK_CJK.match(t):
        return True
    return bool(re.match(r"^(什么|如何|怎么|是否|哪|谁|何时|为什么|请问)", t))


ATOM_SPLIT = re.compile(
    r";\s+|,\s+(?=(?:and|but|while|whereas)\b)|"
    r",\s+(?:compared\s+(?:to|with))\s+|"
    r"\s+(?:because|since|therefore|thus|hence|consequently)\s+|"
    r"\s+(?=(?:and|but|while|whereas)\s+[A-Za-z])")


def atoms(text):
    """把复合断言切成逐字子句，返回 [{text,start,end}]；切不出 2 段以上就返回空表。

    只在"两边都自足"的位置切：`but better on 90M+ subsets.`、`and 90M as well as ...`
    这类只有谓词或纯列举的片段不切，否则会得到没有主语的碎片。
    """
    s = str(text or "")
    pieces, start, last_ok = [], 0, []
    pos = 0
    for m in ATOM_SPLIT.finditer(s):
        # 括号里的 and/but 不切（"（10% for Pets and Flowers …）"这类）
        if s[:m.start()].count("(") != s[:m.start()].count(")"):
            continue
        left = s[start:m.start()].strip(" ,;")
        right = s[m.end():].strip(" ,;")
        if len(left) >= 20 and len(right) >= 20 and _self_contained(left) and _self_contained(right):
            pieces.append((start, m.start()))
            start = m.end()
    pieces.append((start, len(s)))
    out = []
    for a, b in pieces:
        piece = s[a:b].strip(" ,;")
        if len(piece) < 20:
            return []
        i = s.find(piece, a)
        out.append({"text": piece, "start": i, "end": i + len(piece)})
    return out if len(out) >= 2 else []


CLAUSE_CUT = re.compile(r",\s+|;\s+|\uFF0C|\uFF1B")


def minimal_span(claim, quote, min_chars=30):
    """在引文里找覆盖全部关键数字的最短连续子句窗口。

    返回 {"text","start","end","numbers_covered"}；找不到就返回 None。
    text 一定是 quote 的连续子串，可直接回查。
    """
    q = str(quote or "")
    claim = str(claim or "")
    if len(q) < 60:
        return None
    bounds, pos = [], 0
    for m in CLAUSE_CUT.finditer(q):
        bounds.append((pos, m.start()))
        pos = m.end()
    bounds.append((pos, len(q)))
    nums = salient_numbers(claim)
    key = {w for w in _words(claim) if len(w) > 2 and w not in STOPC}
    best = None
    for i in range(len(bounds)):
        for j in range(i, len(bounds)):
            a, b = bounds[i][0], bounds[j][1]
            text = q[a:b].strip(" ,;")
            if len(text) < min_chars:
                continue
            if nums and not nums <= salient_numbers(text):
                continue
            # 关键词覆盖：窗口里有多少断言实词
            cov = len(key & {w for w in _words(text) if w not in STOPC}) / float(max(1, len(key)))
            # 窗口必须同时覆盖断言的实词（≥0.65），否则会出现"只含数字、丢了主语"的最小片段
            if cov < 0.65:
                continue
            better = best is None or len(text) < len(best["text"]) or \
                (len(text) == len(best["text"]) and cov > best["cov"])
            if better:
                i0 = q.find(text, a)
                best = {"text": text, "start": i0, "end": i0 + len(text),
                        "numbers_covered": bool(nums) or None, "cov": round(cov, 3)}
    if best is None or len(best["text"]) >= len(q) - 5:
        return None
    best.pop("cov", None)
    return best


def judge(claim, ranked, taus=None, mode="assign", parts=None):
    """ranked 为 None 或空时视为"没有找到证据"。"""
    t = dict(TAUS)
    t.update(taus or {})
    if not ranked:
        return dict(status="insufficient", reason="no_candidate_span", confidence=0.10,
                    review_needed=True,
                    evidence=[], checks={"numbers_missing": sorted(salient_numbers(claim)),
                                         "polarity_same": None, "overlap": 0.0, "margin": 0.0})
    top = ranked[0]
    unit = top["unit"]
    ev_text = unit["text"]
    quote = best_sentence(claim, ev_text)
    q = quote[:420]
    q_marks = annotate(q)
    # 数值检查针对引文句本身：引文没写这个数，就不能声称它支持该数
    u_bad, eq_nums, qty_all = units.check(claim, quote)
    far = set(numbers_ungrounded(claim, quote))
    missing = sorted(n for n in salient_numbers(claim)
                     if n not in eq_nums and (n not in salient_numbers(quote) or n in far))
    pol_same = negated(claim) == negated(quote)
    mspan = minimal_span(claim, q)
    evidence = [{"span_id": unit["id"], "quote": q, "marked": markup(q, q_marks),
                 "marks": q_marks, "page": unit.get("page"),
                 "minimal_span": mspan, "minimal_of": q if mspan else None,
                 "section": unit.get("section"), "span_text": ev_text[:420],
                 "table_window": bool(unit.get("table_window")) or looks_tabular(ev_text),
                 "score": top["score"], "vec": top["vec"], "lex": top["lex"]}]

    if mode == "extract":
        # 落地模式：断言逐字取自该 span，极性天然一致；数值仍需在原文中可见
        verbatim = _norm(claim) in _norm(ev_text)
        # 列举句拆出来的断言是"主语前缀 + 数值分句"拼接，整体不是连续子串，
        # 但每个 part 都逐字来自原文；按 parts 判定，绝不能把它当成没落地。
        parts_ok = bool(parts) and all(_norm(p) in _norm(ev_text) for p in (parts or []))
        if missing:
            status, reason, conf = "numeric_mismatch", "numbers_not_in_source", 0.7
        elif verbatim:
            status, reason, conf = "supported", "verbatim_source_sentence", 0.85
        elif parts_ok:
            status, reason, conf = "supported", "verbatim_parts_joined", 0.8
        else:
            status, reason, conf = "weak_support", "claim_not_verbatim_in_span", 0.45
        ck = {"numbers_missing": missing, "polarity_same": True,
              "unit_conflicts": [], "entity_missing": [], "overlap": top["lex"],
              "margin": 0.0, "verbatim": verbatim, "verbatim_parts": parts_ok,
              "minimal_span": bool(mspan),
              "attributed_elsewhere": attributed_elsewhere(claim)}
        return dict(status=status, reason=reason, confidence=conf, evidence=evidence,
                    checks=ck, explain=_explain(status, reason, ck))

    s1 = top["score"]
    s2 = ranked[1]["score"] if len(ranked) > 1 else 0.0
    lex_best = max(top["lex"], best_overlap(claim, ev_text))
    e_bad = entity_conflicts(claim, quote)
    if s1 < t["low"]:
        status, reason, conf = "insufficient", "below_low_threshold", 0.10
    elif missing:
        status, reason, conf = "numeric_mismatch", "numbers_not_in_evidence:" + ",".join(missing), 0.70
    elif u_bad:
        status, reason, conf = "unit_mismatch", "unit_differs:" + ",".join(u_bad), 0.70
    elif e_bad:
        status, reason, conf = "entity_mismatch", "entities_absent:" + ",".join(e_bad), 0.70
    elif family_conflict(claim, quote):
        status, reason, conf = "entity_mismatch", "family_object_differs:" + family_conflict(claim, quote), 0.70
    elif entity_listed_only(claim, quote):
        status, reason, conf = "weak_support", "entity_only_in_enumeration", 0.45
    elif clause_conflict(claim, quote) or cjk_clause_conflict(claim, quote):
        # 子句绑定是启发式，结论强度只能到"弱支持"：误伤时不会说成"论文与你相反"
        _bad = clause_conflict(claim, quote) or cjk_clause_conflict(claim, quote)
        status, reason, conf = "weak_support", "number_bound_to_other_object:" + _bad, 0.45

    elif direction_conflict(claim, quote):
        status, reason, conf = "direction_conflict", "comparison_direction_differs", 0.65
    elif condition_missing(claim, quote):
        status, reason, conf = "weak_support", "condition_not_in_evidence:" + (condition_missing(claim, quote) or ""), 0.42
    elif not pol_same and top["lex"] >= 0.5:
        status, reason, conf = "polarity_conflict", "negation_differs_on_same_span", 0.65
    elif s1 >= t["high"] and (lex_best >= t["lex_min"]
                              or (qty_all and lex_best >= 0.25)):
        status, reason, conf = "supported", "span_matches_claim", 0.80 + 0.15 * min(1.0, s1)
    else:
        status, reason, conf = "weak_support", "score_or_overlap_between_thresholds", 0.40 + 0.15 * min(1.0, s1)
    if status == "supported" and figure_pointer(quote) and not any(
            n in quote for n in salient_numbers(claim)):
        # 引文只是"见图 3"，具体数值在图里，纯文本拿不到
        status, reason, conf = "weak_support", "points_to_figure_or_table", 0.40

    checks = {"numbers_missing": missing, "polarity_same": pol_same,
              "figure_pointer": figure_pointer(quote),
              "unit_conflicts": u_bad, "entity_missing": e_bad,
              "quantity_all_equivalent": qty_all,
              "condition_missing": condition_missing(claim, quote),
              "clause_conflict": clause_conflict(claim, quote) or cjk_clause_conflict(claim, quote),
              "attributed_elsewhere": attributed_elsewhere(claim),
              "overlap": top["lex"], "overlap_best": lex_best,
              "margin": round(s1 - s2, 4)}
    return dict(status=status, reason=reason, confidence=round(min(0.99, conf), 3),
                explain=_explain(status, reason, checks),
                review_needed=(status != "supported"
                               or (s1 - s2) < 0.05            # 两个候选贴得近
                               or evidence[0].get("table_window", False)),
                evidence=evidence,
                checks=checks)


FIG_PTR = re.compile(r"\b(?:Figs?|Figures?|Tables?)\.?\s*(?:S?\d+|[IVX]{1,4})\b")


def figure_pointer(text):
    """整句是在指路（"As shown in Figure 3"），而不是给出结果。

    图表里的数值纯文本取不到；这类句子即使词面重合很高，也不能当作支撑依据。
    """
    t = str(text or "")
    m = FIG_PTR.search(t)
    if not m:
        return False
    rest = t[:m.start()] + " " + t[m.end():]          # 去掉"图 3"本身再数实词
    words = [w for w in re.findall(r"[A-Za-z]{3,}", rest) if w.lower() not in STOPC]
    return len(words) <= 6


CITE_LIKE = re.compile(r"(?:et\s+al\.|Journal|Proceedings|Conference|arXiv:\d{4}\.\d{4,5}|"
                       r"\b(?:19|20)\d{2}\b[^.]*\.)\s*$", re.I)

# 以会议/期刊名开头的条目，本身已经足够像参考文献。此前这类句子会漏过去：
# "In Proceedings of the ... Performance Computing ... SC 2016." 里的 Performance/Computing
# 被 FINITE（找谓语）误当成动词，于是"像引文"这一条被判否，整句进了断言集。
STRONG_CITE = re.compile(
    r"^(?:in\s+)?(?:proceedings|advances\s+in|journal|transactions|conference|workshop|"
    r"arxiv\s+preprint|preprint\s+arxiv|ieee|acm|springer|neurips|nips|icml|iclr|aaai|emnlp|acl)\b",
    re.I)

# 附录里常有"数据样本"版式（`SUBREDDIT: …`、`TITLE: …`），整句是全大写字段名加冒号。
# 这类行不是论文的断言，抽出来只会污染下游。
SAMPLE_LABEL = re.compile(r"^\s*[A-Z][A-Z0-9 _\-]{2,30}:")


def looks_citation(text):
    """整句像参考文献条目：以年份/期刊/会议结尾，且没有谓语动词。"""
    t = str(text or "").strip()
    if not t or len(t) > 220:
        return False
    if STRONG_CITE.match(t):
        return True
    if not CITE_LIKE.search(t):
        return False
    return not FINITE.search(t)


def _explain(status, reason, checks):
    """把"为什么是这个判定"写成一句人话，供报表与人工复核直接看。"""
    bits = []
    if checks.get("numbers_missing"):
        bits.append("数值不在引文：" + ", ".join(str(x) for x in checks["numbers_missing"]))
    if checks.get("unit_conflicts"):
        bits.append("单位冲突：" + ", ".join(str(x) for x in checks["unit_conflicts"]))
    if checks.get("entity_missing"):
        bits.append("对象未出现：" + ", ".join(str(x) for x in checks["entity_missing"]))
    if checks.get("clause_conflict"):
        bits.append("数字与对象不同分句：" + str(checks["clause_conflict"]))
    if checks.get("condition_missing"):
        bits.append("条件缺失：" + str(checks["condition_missing"]))
    if checks.get("attributed_elsewhere"):
        bits.append("该句转述他人工作")
    if checks.get("figure_pointer"):
        bits.append("引文只指向图表，数值不在正文")
    if checks.get("polarity_same") is False:
        bits.append("否定极性相反")
    ov = checks.get("overlap")
    if isinstance(ov, (int, float)):
        bits.append("词面重合 %.2f" % ov)
    bits.append("=> %s（%s）" % (status, reason))
    return bits


CLAUSE_SPLIT = re.compile(
    r";\s+|,\s+(?:and|while|whereas|but|yet)\s+|"
    r",\s+(?:compared\s+(?:to|with))\s+|"
    r"\s+(?:because|since|therefore|thus|hence|consequently)\s+")
FINITE = re.compile(r"\b(is|are|was|were|has|have|had|can|could|may|might|"
                    r"connect\w*|contain\w*|provid\w*|produc\w*|obtain\w*|report\w*|describ\w*|"
                    r"comput\w*|encod\w*|decod\w*|feeds?|split\w*|takes?|keep\w*|forms?|"
                    r"includ\w*|measur\w*|defin\w*|propos\w*|adopt\w*|generat\w*|predict\w*|"
                    r"appl\w*|treat\w*|cover\w*|span\w*|involv\w*|depend\w*|correspond\w*|"
                    r"took|takes?|taken|made|makes?|gave|gives?|given|"
                    r"trained|trains?|evaluated|evaluates?|measured|measures?|"
                    r"observed|observes?|found|finds?|led|leads?|provided|provides?|"
                    r"remain\w*|grow\w*|scal\w*|hold\w*|reach\w*|"
                    r"shows?|achiev\w*|requires?|reduc\w*|increas\w*|outperform\w*|uses?|used|"
                    r"allow\w*|enabl\w*|perform\w*|equal\w*|yield\w*|exceed\w*|improv\w*|"
                    r"replac\w*|"
                    r"vanish\w*|overtak\w*|surpass\w*|underperform\w*|differ\w*|vary|varies|"
                    r"declin\w*|doubl\w*|halv\w*|compar\w*|correlat\w*)\b", re.I)
LEAD_ADV = re.compile(
    r"^(?:with|in|on|for|at|by|when|while|although|though|however|therefore|"
    r"thus|as|after|before|during|through|using|given|compared\s+to|"
    r"relative\s+to)\b[^,]{0,80},\s*", re.I)


def _self_contained(clause):
    """子句能否独立成断言：够长、有谓语、以主语性成分开头。"""
    c = clause.strip()
    lead = LEAD_ADV.match(c)
    probe = c[lead.end():].strip() if lead else c
    if len(c) < 35:
        return False
    if not FINITE.search(probe):
        return False
    return bool(re.match(r"^(the|a|an|this|these|those|its|their|our|we|it|all|each|both|[A-Z])",
                         probe))


# 长句里的并列/转折：不带逗号的 "X and Y" 也常见，长句不拆就会变成 300 字符的"断言"。
LONG_SPLIT = re.compile(r"\s+(and|but|while|whereas)\s+", re.I)
CLAUSE_START_OK = re.compile(r"^(the|a|an|this|these|those|its|their|our|we|it|all|each|both|"
                             r"[A-Z]|[0-9])")


def _split_long(sentence, min_part=40, max_parts=3):
    """长句按并列/转折切分；只切"两边都自足"的位置，切出来的片段必须是原文子串。"""
    sent = sentence.strip()
    if len(sent) < 140:
        return []
    hits = list(LONG_SPLIT.finditer(sent))
    if not hits:
        return []
    if "(" in sent and sent.count("(") != sent.count(")"):
        return []
    best = None
    for m in hits:
        left, right = sent[:m.start()].strip(" ,"), sent[m.end():].strip(" ,")
        if len(left) < min_part or len(right) < min_part:
            continue
        if not (_self_contained(left) and _self_contained(right)):
            continue
        # 左边以逗号+短列表结尾（"A, B, and C"）时不要切
        if left.endswith(",") or re.search(r",\s*[A-Za-z0-9.]+$", left):
            if len(left.split()) < 8:
                continue
        balance = abs(len(left) - len(right))
        if best is None or balance < best[0]:
            best = (balance, left, right)
    if not best:
        return []
    parts = [best[1], best[2]]
    out = []
    for part in parts:
        more = _split_long(part, min_part, max_parts - 1) if max_parts > 2 else []
        out.extend(more or [part])
    if len(out) > max_parts:
        return []
    if not all(_self_contained(p) or FINITE.search(p) for p in out):
        return []
    return out


def split_compound(sentence):
    """把一个复合句拆成各自可独立判断的子句；任一部分不自足就整句返回。
    只做"不改变语序、不拼接"的切分，保证每段都能在原文里逐字找到。"""
    sent = sentence.strip()
    parts = [p.strip(" ,") for p in CLAUSE_SPLIT.split(sent) if p.strip(" ,")]
    if len(parts) >= 2 and all(_self_contained(p) for p in parts):
        return parts
    long_parts = _split_long(sent)
    if long_parts:
        return long_parts
    return [sent]


# 列举句："达到 88.55%（ImageNet）、90.72%（ReaL）…" 一句话里塞了多个可分别核验的事实。
LIST_ITEM = re.compile(r",\s+(?:and\s+)?(?=[0-9])")
HEAD_NUM = re.compile(r"\d")
METRIC_ITEM = re.compile(r"\d+(?:\.\d+)?\s*%|(?:\bF1\b)|(?:\baccuracy\b)|"
                         r"(?:\berror\b)|(?:\bBLEU\b)|(?:\bROUGE\b)", re.I)


def split_list_claims(sentence, min_prefix=20, max_items=4):
    """把"同一主语 + 一串数值"的列举句拆成一条条单事实断言。

    text 由"主语前缀 + 该数值所在分句"拼接而成，两段都逐字来自原文；
    返回 [(text, start, end, prefix)]，start/end 是分句在原文里的偏移。
    """
    sent = sentence.strip()
    if len(sent) < 80:
        return []
    m = HEAD_NUM.search(sent)
    if not m:
        return []
    prefix = sent[:m.start()]
    if len(prefix) < min_prefix or not FINITE.search(prefix):
        return []
    cuts = [m.start()]
    for hit in LIST_ITEM.finditer(sent):
        cuts.append(hit.end())
    cuts = sorted(set(cuts))
    if len(cuts) < 2:
        return []
    bounds = cuts + [len(sent)]
    items = []
    for i in range(len(cuts)):
        start, end = bounds[i], bounds[i + 1]
        piece = sent[start:end].strip(" ,.;")
        if not HEAD_NUM.search(piece):
            continue
        if re.fullmatch(r"\(?(?:19|20)\d{2}[a-z]?\)?", piece, re.I):
            continue
        items.append((piece, start, end - 1))
    if len(items) < 2 or len(items) > max_items:
        return []
    if not any(METRIC_ITEM.search(piece) for piece, _s, _e in items):
        return []
    out = []
    head = prefix.strip().rstrip(",;:")
    for piece, start, end in items:
        out.append(("%s %s" % (head, piece), start, end, head))
    return out


ENUM_HEAD = re.compile(r"(?i)(?:,\s*|\s+)(including|such\s+as|e\.g\.|for\s+example)\s+")


def _split_top_level_items(text):
    """按顶层逗号和 and 切列表；括号、方括号里的内容不切。"""
    parts, start, depth, i = [], 0, 0, 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and ch == ",":
            parts.append(text[start:i])
            start = i + 1
        elif depth == 0 and text[i:i + 5].lower() == " and ":
            parts.append(text[start:i])
            start = i + 5
        i += 1
    parts.append(text[start:])
    return [p.strip(" ,;.") for p in parts if p.strip(" ,;.")]


def split_including_list(sentence, max_items=4):
    """拆 "..., including A, B and C" 里的并列结果，保留共同前缀。

    只在括号外切；每一项必须含数字且不是纯引文年份。每条的 text 由
    "共同前缀 + 原文列表项"组成，evidence 仍指向原句/原 span。
    """
    sent = sentence.strip()
    if len(sent) < 80:
        return []
    m = ENUM_HEAD.search(sent)
    if not m:
        return []
    head = sent[:m.end()].strip()
    tail = sent[m.end():].strip()
    if not head or not tail or not FINITE.search(head):
        return []
    if tail.count("(") != tail.count(")") or tail.count("[") != tail.count("]"):
        return []
    items = _split_top_level_items(tail)
    if len(items) < 2 or len(items) > max_items:
        return []
    out = []
    for item in items:
        if len(item) < 12 or not re.search(r"\d", item):
            return []
        if re.fullmatch(r"\(?(?:19|20)\d{2}[a-z]?\)?", item, re.I):
            return []
        if not re.search(r"\d+(?:\.\d+)?\s*%|(?:\d+\.\d+)|(?:F1|BLEU|accuracy|error)", item, re.I):
            return []
        out.append((head + " " + item, m.end(), len(sent), head))
    return out


SHARED_AND = re.compile(r"\s+and\s+", re.I)


def split_shared_predicate(sentence):
    """拆共享主语/谓语的并列数值结果，如
    'X outperforms A by +27.1% and B by 8.3%' / 'we use A (800M) and B (2.5B)'。
    右侧缺少主语/谓语时，只从左侧原文前缀补齐；不新增事实。"""
    sent = sentence.strip()
    if len(sent) < 80:
        return []
    for m in SHARED_AND.finditer(sent):
        if sent[:m.start()].count("(") != sent[:m.start()].count(")"):
            continue
        left = sent[:m.start()].strip(" ,;.")
        right = sent[m.end():].strip(" ,;.")
        if not left or not right or not re.search(r"\d", left) or not re.search(r"\d", right):
            continue
        if left.lower().startswith("both "):
            continue                                  # Both X and Y 需要保留两个主体，交给 Agent
        prefix = None
        if re.match(r"^[+\-]?[\d]", right):
            num = HEAD_NUM.search(left)
            if num:
                prefix = left[:num.start()].rstrip(" +-")
        else:
            fm = FINITE.search(left)
            if fm:
                prefix = left[:fm.end()].strip(" ,;")
        if not prefix:
            continue
        right_claim = (prefix + " " + right).strip(" ,;.")
        if not FINITE.search(right_claim) or len(right_claim) < 35:
            continue
        return [(left, 0, m.start(), None),
                (right_claim, m.end(), len(sent), prefix)]
    return []


def _singular_verb(text):
    """Both X and Y were/outperform -> 单主体 claim 时把常见复数谓语改成单数。"""
    m = re.match(r"^([A-Za-z]+)(\b.*)$", text.strip())
    if not m:
        return text
    forms = {
        "outperform": "outperforms", "achieve": "achieves", "obtain": "obtains",
        "reach": "reaches", "show": "shows", "use": "uses", "have": "has",
        "are": "is", "were": "was", "require": "requires", "perform": "performs",
        "exceed": "exceeds", "improve": "improves", "remain": "remains",
    }
    singular = forms.get(m.group(1).lower(), m.group(1))
    return singular + m.group(2)


def split_both_respective(sentence):
    """拆 `Both X and Y outperform ... obtaining A% and B% respective ...`。"""
    sent = sentence.strip()
    m = re.match(r"^Both\s+([A-Za-z0-9_.-]+)\s+and\s+([A-Za-z0-9_.-]+)\s+(.+)$",
                 sent, re.I)
    if not m:
        return []
    rest = m.group(3)
    if "respective" not in rest.lower():
        return []
    nums = re.findall(r"\d+(?:\.\d+)?\s*%", rest)
    if len(nums) != 2:
        return []
    pair = re.search(r"(" + re.escape(nums[0]) + r")\s+and\s+" +
                     re.escape(nums[1]), rest)
    if not pair:
        return []
    r1 = (rest[:pair.start()] + nums[0] + rest[pair.end():])
    r2 = (rest[:pair.start()] + nums[1] + rest[pair.end():])
    r1 = _singular_verb(re.sub(r"\s+respective\b", "", r1, flags=re.I).strip())
    r2 = _singular_verb(re.sub(r"\s+respective\b", "", r2, flags=re.I).strip())
    c1 = (m.group(1) + " " + r1).strip(" ,;.")
    c2 = (m.group(2) + " " + r2).strip(" ,;.")
    if len(c1) < 35 or len(c2) < 35:
        return []
    # parts 只放原文确实存在的片段，供 verbatim-parts 校验；sing/plural 的词形变化
    # 不改变“主体+数值”都在原文中的事实。
    return [(c1, 0, len(sent), [m.group(1), "outperform", nums[0]]),
            (c2, 0, len(sent), [m.group(2), "outperform", nums[1]])]


NUMBERED_ITEM = re.compile(r"\((\d+)\)\s*")


def split_numbered_list(sentence, max_items=6):
    """拆 `... with (1) A (2) B (3) C` 这种编号流程/选项列表。"""
    sent = sentence.strip()
    hits = list(NUMBERED_ITEM.finditer(sent))
    if len(hits) < 2 or len(hits) > max_items:
        return []
    nums = [int(m.group(1)) for m in hits]
    if nums != list(range(1, len(hits) + 1)):
        return []
    prefix = sent[:hits[0].start()].strip(" ,;")
    if len(prefix) < 20 or not FINITE.search(prefix):
        return []
    out = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(sent)
        item = sent[m.end():end].strip(" ,;.")
        if len(item) < 8:
            return []
        out.append((prefix + " " + item, m.start(), end, prefix))
    return out


CONJ_SPLIT = re.compile(
    r"\s+(?:and|but|while|whereas|because|since|therefore|thus|hence|consequently)\s+|"
    r",\s+(?:compared\s+(?:to|with))\s+",
    re.I)
VERB_START = re.compile(r"^(?:achiev|reach|obtain|attain|record|yield|outperform|improv|reduc|increas|"
                        r"use|uses|used|appl|allow|enabl|perform|show|require|predict|generat|"
                        r"represent|contain|includ|remain|appear|seem|become|offer|provide|"
                        r"vanish|overtake|surpass|underperform|differ|vary|decline|double|"
                        r"halve|compare|correlate)\w*\b", re.I)


def _subject_of(clause):
    """取左半句的主语：第一个谓语动词之前的部分，2–10 词。"""
    lead = LEAD_ADV.match(str(clause).strip())
    pos = lead.end() if lead else 0
    m = FINITE.search(clause, pos)
    if not m:
        return None
    subj = clause[pos:m.start()].strip(" ,;:")
    if not (2 <= len(subj.split()) <= 10) or not subj:
        return None
    if not re.match(r"^(the|a|an|this|these|those|its|their|our|we|it|all|each|both|[A-Z])", subj):
        return None
    # 去掉引导短语："In particular, the best model" -> "the best model"
    for lead in ("In particular, ", "For example, ", "However, ", "Moreover, ", "In contrast, ",
                 "For instance, ", "Additionally, ", "In addition, ", "Interestingly, ", "Notably, "):
        if subj.startswith(lead):
            subj = subj[len(lead):]
    return subj.strip(" ,;:") or None


def _clause_partition(sent):
    """在 CLAUSE_SPLIT 的边界上做 DP：找出"每段都自足"的最多段划分。

    比"所有段都自足才拆"宽松：像 "...ResNet50; it performs ..., but better on 90M+ subsets."
    里 "but better..." 不是自足段，不再因此整句放弃；可以保留成 [第一段, "it performs ... but better ..."]。
    返回 [(text, start, end)]；切不出 ≥2 段返回 []。
    """
    pos, pieces = 0, []
    for m in CLAUSE_SPLIT.finditer(sent):
        pieces.append((pos, m.start()))
        pos = m.end()
    pieces.append((pos, len(sent)))
    n = len(pieces)
    if n < 2:
        return []
    dp = {n: []}
    for i in range(n - 1, -1, -1):
        best = None
        for j in range(i + 1, n + 1):
            a, b = pieces[i][0], pieces[j - 1][1]
            text = sent[a:b].strip(" ,;")
            if j not in dp or not _self_contained(text):
                continue
            cand = [(text, a, b)] + dp[j]
            if best is None or len(cand) > len(best):
                best = cand
        if best is not None:
            dp[i] = best
    sol = dp.get(0) or []
    return sol if len(sol) >= 2 else []


def atomic_clauses(sentence):
    """把复合句拆成原子断言候选：[(text, parts_or_None, start, end)]。"""
    sent = sentence.strip()
    part = _clause_partition(sent)
    if part:
        return [(text, None, a, b) for text, a, b in part]
    if len(sent) < 110:
        return [(sent, None, 0, len(sent))]
    for m in CONJ_SPLIT.finditer(sent):
        if sent[:m.start()].count("(") != sent[:m.start()].count(")"):
            continue                                  # 括号内的 and 不拆
        left = sent[:m.start()].strip(" ,;")
        right = sent[m.end():].strip(" ,;")
        if len(left) < 35 or len(right) < 30:
            continue
        if not _self_contained(left):
            continue
        # 列表项（"1k classes and 1.3M images"）不拆
        if re.search(r"(?:^|\s)\d[\d.,]*\s*(?:[%x×]|classes?|images?|layers?|tokens?)$", left):
            continue
        if re.search(r"(?:classes?|images?|layers?|tokens?|parameters?|GPUs?|tasks?|examples?)\s*$", left):
            continue
        if _self_contained(right):
            out = [(left, None, 0, m.start()), (right, None, m.end(), len(sent))]
            return out
        if VERB_START.match(right):
            subj = _subject_of(left)
            if subj:
                text = subj + " " + right
                return [(left, None, 0, m.start()), (text, [subj, right], None, None)]
    return [(sent, None, 0, len(sent))]


def extract_claims(units, max_claims=20, min_score=0.4):
    cands = []
    for u in units:
        # 这几类"单元"是给检索用的取景窗，不是句子：表格数字窗口、无标点块切窗、
        # 以及文献区之后的附录/数据样本。从它们抽"断言"只会得到表格行和示例文本。
        if u.get("back_matter") or u.get("table_window") or u.get("chunk_window"):
            continue
        if re.search(r"acknowledg|author contribution", str(u.get("section") or ""), re.I):
            continue
        unit_caption = segments.is_caption(u["text"])
        for sent in split_sentences(u["text"]):
            if not is_claim_like(sent) or looks_citation(sent) or SAMPLE_LABEL.match(sent):
                continue
            if unit_caption or segments.is_caption(sent) or (
                    segments.has_numeric_run(sent) and not split_numbered_list(sent)):
                continue
            if segments.looks_like_toc(sent):
                continue
            # 列举句拆分：只接受含小数/百分数/F1 等指标项的列表，排除纯引文年份。
            # 需要关闭时设置 NANOPUB_ATOMIC_LISTS=0。
            enum_items = split_including_list(sent)
            if enum_items:
                for k, (text_i, st_i, en_i, _head) in enumerate(enum_items):
                    sc = score_claim(text_i, u.get("section", ""))
                    if sc < min_score:
                        continue
                    item = text_i[len(_head) + 1:] if text_i.startswith(_head + " ") else text_i
                    cands.append({"text": text_i, "source_span": u["id"], "section": u.get("section"),
                                  "clause_index": k, "clause_count": len(enum_items),
                                  "atomic_of": sent, "clause_start": st_i, "clause_end": en_i,
                                  "split_by": "including-list",
                                  "parts": [_head.strip(" ,;:"), item],
                                  "priority": sc + 0.04})
                continue
            numbered_items = split_numbered_list(sent)
            if numbered_items:
                for k, (text_i, st_i, en_i, _head) in enumerate(numbered_items):
                    sc = score_claim(text_i, u.get("section", ""))
                    if sc < min_score:
                        continue
                    item = (text_i[len(_head) + 1:]
                            if text_i.startswith(_head + " ") else text_i)
                    cands.append({"text": text_i, "source_span": u["id"], "section": u.get("section"),
                                  "clause_index": k, "clause_count": len(numbered_items),
                                  "atomic_of": sent, "clause_start": st_i, "clause_end": en_i,
                                  "split_by": "numbered-list",
                                  "parts": [_head.strip(" ,;:"), item],
                                  "priority": sc + 0.60})
                continue
            list_items = split_list_claims(sent) if os.environ.get("NANOPUB_ATOMIC_LISTS", "1") != "0" else []
            if list_items:
                for k, (text_i, st_i, en_i, _head) in enumerate(list_items):
                    sc = score_claim(text_i, u.get("section", ""))
                    if sc < min_score:
                        continue
                    cands.append({"text": text_i, "source_span": u["id"], "section": u.get("section"),
                                  "clause_index": k, "clause_count": len(list_items),
                                  "atomic_of": sent, "clause_start": st_i, "clause_end": en_i,
                                  "split_by": "list", "parts": [_head.strip(" ,;:"), sent[st_i:en_i].strip(" ,.;")],
                                  "priority": sc + 0.04})
                continue
            shared_items = split_shared_predicate(sent)
            if shared_items:
                for k, (text_i, st_i, en_i, _head) in enumerate(shared_items):
                    sc = score_claim(text_i, u.get("section", ""))
                    if sc < min_score:
                        continue
                    item = (text_i[len(_head) + 1:] if _head and text_i.startswith(_head + " ")
                            else None)
                    cands.append({"text": text_i, "source_span": u["id"], "section": u.get("section"),
                                  "clause_index": k, "clause_count": len(shared_items),
                                  "atomic_of": sent, "clause_start": st_i, "clause_end": en_i,
                                  "split_by": "shared-predicate",
                                  "parts": ([_head.strip(" ,;:"), item] if _head and item else None),
                                  "priority": sc + 0.05})
                continue
            both_items = split_both_respective(sent)
            if both_items:
                for k, (text_i, st_i, en_i, _head) in enumerate(both_items):
                    sc = score_claim(text_i, u.get("section", ""))
                    if sc < min_score:
                        continue
                    cands.append({"text": text_i, "source_span": u["id"], "section": u.get("section"),
                                  "clause_index": k, "clause_count": len(both_items),
                                  "atomic_of": sent, "clause_start": st_i, "clause_end": en_i,
                                  "split_by": "both-respective",
                                  "parts": _head if isinstance(_head, list) else None,
                                  "priority": sc + 0.06})
                continue
            clauses = atomic_clauses(sent)
            for k, (s, parts_k, st_k, en_k) in enumerate(clauses):
                first_c = re.match(r"[^A-Za-z\u4e00-\u9fff]*([A-Za-z\u4e00-\u9fff])", s)
                if ((first_c and first_c.group(1).islower() and not LEAD_ADV.match(s))
                        or ACK_NOISE.search(s) or REPEAT_NOISE.search(s)):
                    continue                      # 拆出来的子句也要过同样的噪声闸（"it performs…"）
                sc = score_claim(s, u.get("section", ""))
                if sc < min_score:
                    continue
                cands.append({"text": s, "source_span": u["id"], "section": u.get("section"),
                              "clause_index": k, "clause_count": len(clauses),
                              "atomic_of": sent if len(clauses) > 1 else None,
                              "clause_start": st_k, "clause_end": en_k,
                              "parts": parts_k,
                              "split_by": "shared_subject" if parts_k else "clause",
                              "priority": sc + (0.05 if len(clauses) > 1 else 0.0)})
    cands.sort(key=lambda c: -c["priority"])
    seen, out, seen_tok = set(), [], []
    for c in cands:
        key = re.sub(r"\W+", "", c["text"].lower())[:80]
        if key in seen:
            continue
        # 近重复：同一结论换个说法的两行（"best open 13B model" / "previous best 13B model"）
        # 逐字 key 挡不住，用词集合 Jaccard ≥ 0.85 收掉，避免同一断言占两个位置。
        toks = set(re.findall(r"[a-z0-9]+", c["text"].lower()))
        if toks and any(len(toks & prev) / len(toks | prev) >= 0.85 for prev in seen_tok):
            continue
        seen.add(key)
        seen_tok.append(toks)
        out.append(c)
        if len(out) >= max_claims:
            break
    return out
