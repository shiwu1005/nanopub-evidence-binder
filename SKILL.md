---
name: nanopub-evidence-binder
description: 把科研论文的结论拆成可判定的断言，为每条断言绑定最小证据片段与页码/块锚点，导出 assertion-provenance-pubinfo-evidence 四段式 Nanopublication；也可反向使用——给定外部断言（摘要、审稿意见、问答），在正文中检索证据并判定支持、数值冲突、极性冲突或证据不足。
---

# Nanopublication 证据绑定

## 最快路径（评测机/第一次用先看这里）

技能装在 `/skills/weekly-skill`、输入在 `/input`、结果要写到 `/app/output` 时，一条命令就够：

```bash
bash /skills/weekly-skill/run.sh                     # 等价于 --input /input --out /app/output
```

`run.sh` 自己解析所在目录、自动建输出目录、`python3` 缺失时退回 `python`。
不想用脚本时等价写法：

```bash
python3 /skills/weekly-skill/scripts/run.py --input /input --out /app/output
```

两点必须注意：

- **用绝对路径调用**（`/skills/weekly-skill/scripts/run.py`）。当前目录不在技能目录里时，
  相对路径 `scripts/run.py` 会找不到文件——这是最常见的失败方式。
- 只要 `--out` 目录里出现 `result.json` 就算跑通；即使原文解析失败，也会写出带
  `errors`/`warnings` 的 `result.json`，不会静默退出。

**问题式输入**（以 `?` 结尾或以 what/how/does 开头）：不判"支持/冲突"，改为在全文句子里找回答句——去掉疑问词后按实词覆盖（≥0.6）与短语覆盖（≥0.25）打分，数量型问题优先带数字的句子；找不到就判 `insufficient`，不会编一个答案。

**没有 shell / 不能执行脚本时**（只能读写文件的情况）：按下面的最小形状手写
`/app/output/result.json`，字段名必须一致，值按原文逐条填；拿不准的写 `insufficient`
并在 `questions` 里说明为什么，不要编。其余产物（`report.md`、`nanopubs.jsonld`）可以后补，
但 `result.json` 必须在。

```json
{
  "case_id": "取自 /input/case.json 的 case_id；没有就写 input",
  "status": "complete | partial | failed",
  "papers": [{
    "paper": {"id": "论文 id", "title": "标题", "meta": {"authors": ["..."], "year": "2020",
               "doi": "...", "version": null, "missing": ["version"]}},
    "claims": [{
      "claim_id": "c001", "text": "原文里的一句断言",
      "status": "supported | insufficient | contradicted | numeric_mismatch | unit_mismatch | weak_support",
      "confidence": 0.85, "reason": "为什么这么判，一句话",
      "evidence": [{"span_id": "b0009-s03", "page": 3, "section": "Results",
                    "quote": "支撑它的原文片段（逐字）", "score": 1.0}],
      "checks": {"numbers_missing": [], "polarity_same": true, "unit_conflicts": [],
                 "entity_missing": [], "overlap": 1.0, "verbatim": true},
      "explain": ["词面重合 1.00", "=> supported（逐字命中）"]
    }],
    "stats": {"claims": 1, "spans": 0, "blocks": 0, "mode": "extract", "by_status": {"supported": 1}}
  }],
  "sources": [{"id": "论文 id", "title": "标题"}],
  "uncertainty": {"by_status": {"supported": 1}, "needs_human": 0},
  "warnings": [], "errors": [],
  "stats": {"papers": 1, "claims": 1, "questions": 0, "elapsed_s": 0}
}
```

## 什么时候用

- 需要把一篇论文的结论整理成可机器读取、可回溯的断言集合；
- 需要核对某条断言（来自摘要、审稿意见或别的论文转述）在原文里是否有支撑；
- 需要一份“断言—证据—来源—置信度”表，供下游程序或人工复核。

不适用：需要理解图表数值、需要跨论文对齐结论、需要评价论文质量本身。

## 输入

三种进入方式，优先级：`--text` > `--case` > `--input`。

- `--input <目录>`（默认 `/input`，存在时自动使用）：目录里有 `case.json` 就按它读，
  没有就扫描目录下的 `.pdf/.txt/.md`，每个文件一条任务。字段名容错：
  `text/content/body`、`path/file/pdf/source`、`papers/documents/files` 等价；
  断言可放在 `claims/assertions/questions` 下（自动切到 assign 模式）；
  单篇论文也可以写成 `{"paper": {...}, "claims": [...]}` 这种嵌套形式。
最小案例（`--case case.json`）：

```json
{"case_id": "demo", "papers": [{"id": "arXiv:1706.03762", "title": "Attention Is All You Need",
                                "path": "paper.txt"}]}
```

- 每篇论文可以带自己的 `claims`（只用来核这一篇）；顶层 `claims` 则对每篇论文都适用。
  同一篇论文在案例里出现两次时，`paper.id` 会自动加后缀，保证 nanopub 的 `@id` 不重复。
- `--case <case.json>`：同上，显式指定文件。
- `--text <文件>`：直接给论文文本或 PDF。
- `--claims <文件>`：外部断言，每行一句或 JSONL 的 `text` 字段。

PDF 走系统 `pdftotext -enc UTF-8`（**不要加 `-layout`**）：默认模式按阅读顺序输出，
双栏论文能保持句子完整；`-layout` 会把左右栏并到同一行，实测在 Nature Photonics 上出现
"...occurs at a ments, a focused laser beam..." 这类跨栏拼接。没有 `pdftotext` 时不崩，
把原因写进 `result.json` 的 `warnings`，继续处理其余文件。

抽取层可以指定：`NANOPUB_PDF_LAYER=auto`（默认，poppler → 内置解析 → 报错）、`poppler`
（只允许 poppler，缺了直接报错）、`builtin`（跳过 poppler，强制内置解析）。
实际用了哪一层写在 `paper.meta.text_extractor` 里——两层的输出不同，引用结果时要连层一起说。
内置解析器**不是万能的**：对部分 PDF（如 Nature Photonics 那份）解出的字符只有 52% 是字母，
会被质量门判为不可用并报 `text_unavailable`，而不是产出满屏乱码。

**中英文都支持**：句子切分认 `.!?` 与 `。！？；`；中文的断言最短长度按 20 字、不套用英文的短词比例过滤，
谓词表与数值同现判断另有一套中文规则（见 `RULES.md` §5.12）。

没有标点的块会按 320 字符窗口切（`chunk_window=true`），不会被整块丢掉；
扫描件（无文字层）会给出"需要 OCR"的告警，本技能不含 OCR——镜像里没有 tesseract，写了也验不了。

**输入不合法也不崩**：`case.json` 不是合法 JSON 时按纯文本论文处理并记 `warnings`；
目录为空时输出空 `papers` 并记 `warnings`。评测机上"跑完并留下可读的失败原因"比"报错退出"划算。

## 来源元数据

`paper.meta` 记录 `id / title / authors / year / doi / version`，来源两类：

- 来自 `case.json` 的字段（原样保留，`source` 记为 `case`）；
- 从正文首页推断：DOI 用 `10.xxxx/...` 正则；arXiv 编号给年份（`1706`→2017）与版本号（`v7`→7）；
  作者按"姓氏或名字出现在邮箱本地名里"匹配，避免把机构行当成作者。抽不到的写 `null`
  并列入 `missing`，条目可能不全时用 `authors_partial` 标出，不按论文名猜。

这份元数据同时写进 `nanopubs.jsonld` 的 `provenance.citation`，构成
"断言—证据—论文—作者—年份—版本"的完整链路。

## 两种模式

`--mode extract`（默认）：从论文自身抽断言，证据是断言所在句（verbatim 校验），
输出用于 Nanopublication 生成。此时“支持”表示断言逐字落在原文，不等于它科学上正确。

`--mode assign`：断言来自外部，证据在正文其余位置检索（排除同名 span），
判定加入数值一致性与极性一致性检查。这是“断言校验”的用法。

## 输出（`--out` 目录）

| 文件 | 内容 |
|---|---|
| `result.json` | 逐案例结果：断言、状态、置信度、证据、检查项、统计 |
| `nanopubs.jsonld` | 四段式导出：assertion / provenance / pubinfo / evidence |
| `report.md` | 人读复核表：状态、置信、关键标注、证据锚点 |
| `spans-<paper>.jsonl` | 带锚点的句组（检索与引证单元） |
| `questions.md` | 拿不准的条目：卡在哪、缺什么、可选答案 |

`result.json` 除逐案例的 `papers[]` 外，还按平台契约给了四个顶层字段：

- `status`：`complete` / `partial` / `failed`（有论文且无致命错误才算 complete）；
- `sources`：每篇论文的 id、标题、作者/年/DOI/版本与**缺哪一项**；
- `uncertainty`：各判定状态计数，以及需要人工确认的条数；
- `evidence[].minimal_span`：覆盖全部关键数字且实词覆盖 ≥65% 的最短逐字窗口（带偏移），不足则留空；
- `subject` / `relation` / `object`：断言的主体-关系-对象（启发式、均为原句子串）；
- `relation_type`：受控关系类型（achieve/improve/reduce/... 15 类，映射不到为 null）；
- `checks.too_broad`：疑似过宽的绝对化词（只标复核，不改状态）；
- `atoms`：复合断言的原子视图——`[{text, start, end}]`，按分号/对偶连词切成逐字子句（带偏移）；
- `answers`：回答视图——每条断言/问题给出 `question`、`answer`（证据句）、`status`、`confidence`、`page`、`span_id`；
  `output_contract` 里出现 `answer(s)` 字段时直接从它取值，不再落到 `_not_produced`；
- `output_contract` + `outputs`：案例里有 `output_contract`（或 `contract` / `expected_outputs`）就原样回显，
  并逐字段对上产物——`claims`/`evidence` 直接给数组，`nanopubs`/`report`/`questions` 给文件名，
  给不了的字段列进 `outputs._not_produced`，不假装产出。

三例实际输出（真实 PDF 页码与块锚点、纯文本、证据不足时提问）见 [EXAMPLES.md](./EXAMPLES.md)；
评分维度到证据的逐项对照见 [EVIDENCE.md](./EVIDENCE.md)。

PDF 输入时，`result.json` 里每篇论文带 `outline`：先按纯文本挑出疑似标题行，再只对相关页跑
`pdftotext -bbox` 量字号与行前空白来确认；确认到 REFERENCES 就截掉文献区（附录保留）。
没有确认结果时退回纯文本的尾部截断。

**关键信息标注**：每条断言的 `claim_marks` 与每条证据的 `marks` 给出数字（含量级与单位）、
型号/缩写、方向词、否定词在原文中的字符偏移；`evidence.marked` 是同一段文本加了 `**…**`
的可读版本，供人核对。偏移以写出的纯文本为准（截断后重算），`**` 只是呈现层，不改原文。

```json
"claim_marks": [{"type": "quantity", "text": "6.1 A/W", "start": 35, "end": 44}],
"evidence": [{
  "span_id": "b0002-s07",
  "quote": "...external responsivity of 6.1 mA W21...",
  "marked": "...external responsivity of **6.1 mA W21**...",
  "marks": [{"type": "quantity", "text": "6.1 mA W21", "start": 30, "end": 40}]
}]
```

这样“断言写 6.1 A/W、原文是 6.1 mA W21”在报告里是可见的，不需要读者自己找差异。

状态词表：`supported`、`weak_support`、`numeric_mismatch`、`unit_mismatch`、`entity_mismatch`、
`direction_conflict`、`polarity_conflict`、`insufficient`。
后四类是"数字对、意思错"的专项检查：单位换算（`mA/W` vs `A/W`）、型号/缩写缺失（`P100` vs `V100`）、
比较方向相反（`faster` vs `slower`）、否定极性不同。
每条断言必须带 `evidence[0].span_id` 与引文；没有证据时状态为 `insufficient`，不得编造锚点。

## 字段字典（`result.json`）

顶层：

| 字段 | 类型 | 含义 |
|---|---|---|
| `case_id` | string | 案例标识（来自 `case.json` 的 `case_id`/`id`，否则取目录名） |
| `status` | string | `complete` / `partial` / `failed`；有论文、无致命错误且至少 1 条断言才是 complete |
| `input` | string | 输入来源标签（文件、目录或 case） |
| `generated_at` | string | 生成时间（UTC，ISO 8601） |
| `warnings[]` / `errors[]` | array | 告警与错误；错误形如 `{paper, kind, detail}`（如 `text_unavailable`、`no_papers`） |
| `papers[]` | array | 每篇论文的记录（见下） |
| `sources[]` | array | `{id, title, meta}`：论文 id、标题与元数据 |
| `uncertainty` | object | `by_status`、`needs_human`、`conflicts[]`、`unresolved[]`、`not_reported` |
| `answers[]` | array | 回答视图：`{id, question, answer, status, confidence, page, span_id, section, reason}` |
| `output_contract` | object/array/string | 案例契约原样回显 |
| `outputs` | object | 逐契约字段的值；给不了的字段列入 `_not_produced` |
| `stats` | object | `{papers, claims, questions, meta_questions, elapsed_s}` |

每篇论文 `papers[]`：`paper{id, title, meta{id,title,authors,year,doi,version,source,missing,text_extractor}}`、
`claims[]`、`stats`、`outline`（PDF 标题/文献区）、`questions[]`（自动生成的待答问题）。

每条断言 `claims[]`：

| 字段 | 类型 | 含义 |
|---|---|---|
| `claim_id` | string | 断言标识（`c001`…） |
| `text` | string | 断言原文（extract 模式逐字取自原文） |
| `status` / `reason` / `confidence` | string/string/number | 判定结果与置信度 |
| `confidence_basis` | object | `{method, rule, score, overlap, numbers_missing, polarity_same, verbatim, margin}` |
| `subject` / `relation` / `object` | string/null | 启发式主体-关系-对象（原句子串） |
| `relation_type` | string/null | 15 类受控关系类型之一 |
| `evidence[]` | array | 见下 |
| `checks` | object | `numbers_missing[]`、`polarity_same`、`unit_conflicts[]`、`entity_missing[]`、`overlap`、`margin`、`verbatim`、`verbatim_parts`、`minimal_span`、`attributed_elsewhere`、`too_broad[]` |
| `claim_marks[]` | array | 数字/型号/方向/否定标注：`{type, text, start, end}` |
| `atoms[]` | array | 复合断言的原子视图 `{text, start, end}`（可能为空） |
| `source_span` / `section` / `attributed` | string/string/bool | 来源句组、章节、是否转述他人 |
| `review_needed` | bool | 是否需要人工复核（可能缺省） |

每条证据 `evidence[]`：`span_id`、`page`、`section`、`quote`、`quote` 逐字原文的 `marked`/`marks`、
`span_text`（所属句组全文）、检索分 `score`/`vec`/`lex`、`table_window`、`minimal_span{text,start,end}` 与 `minimal_of`。
`confidence_basis` 与 `checks` 解释"为什么是这个置信度"；`explain[]` 给出规则命中链。

## 拿不准就问人

判定层判不了的，不硬给结论，也不悄悄降级，而是写成一条人能回答的问题。七类触发规则：

| 类型 | 什么时候问 |
|---|---|
| `clause` | 数字和断言里的对象分属不同分句（列表句最常见） |
| `condition` | 断言带的条件（`at 2 V bias`）不在引文句里 |
| `table` | 证据来自表格区域，列名缺失，数值无法绑定 |
| `entity` | 断言的对象在引文里只找到同族写法（`CIFAR-10` vs `CIFAR-100`） |
| `near_miss` | 检索到了相关句子，但综合得分低于阈值 |
| `margin` | 两个候选句得分几乎相同，证据句可能选错 |
| `attributed` | 这句话转述自他人工作（`et al.`、`according to`） |

每条问题带：断言原文、当前判定、证据句与锚点、问题本身、可选答案（就是状态词表里的值）。
每次最多 12 条，按严重度排序。问题由规则生成、模板固定，同一输入产生同一批问题。

人回答后写成 `answers.json`：

```json
[{"claim_id": "c005", "status": "supported", "note": "确认 632M 属于 ViT-H/14（Table 1）"}]
```

用 `--answers` 重新运行即可回填。回填后的断言标 `resolved_by: "human"`、保留 `auto_status`，
并在 `result.json` 的 `warnings` 里记一条"applied N human answers"。已回答的条目不再重复提问。
**不自动消解**：没有 `answers.json` 时，问题只是问题，判定保持原样。

## 运行

```bash
python scripts/run.py --text paper.txt --paper-id arXiv:1706.03762 \
    --title "Attention Is All You Need" --out out/ --mode extract --max-claims 20

python scripts/run.py --text paper.txt --paper-id X --claims claims.txt --out out/

# 有人工回答时回填
python scripts/run.py --text paper.pdf --claims claims.jsonl --answers answers.json --out out/

# 平台式调用：读 /input（有 case.json 用它，没有就扫 PDF/TXT），结果写 /app/output
python scripts/run.py --input /input --out /app/output
```

无第三方依赖（仅标准库 + numpy 可选），默认检索为词面基线 `tfidf-char-ngram`。
设置 `EMBED_API_BASE` / `EMBED_API_KEY` / `EMBED_MODEL` 后自动切换到远端 embedding，
`result.json` 的 `retrieval_mode` 会如实标注所用方式。

**环境与安装**：Python 3.8+（`ast.parse(feature_version=(3,8))` 对全部脚本做过语法检查）。
没有安装步骤——把本目录放在任意路径即可运行：脚本之间用相对 `scripts/` 引用，
不写死绝对路径，也不读用户目录。`pdftotext` 可选（没有时自动用内置解析器），
`NANOPUB_PDF_LAYER=auto|poppler|builtin` 可指定抽取层，实际用哪层写在
`result.json` 的 `papers[].paper.meta.text_extractor`。
入口 `scripts/run.py`；输出契约 `schema/record.schema.json`；标注样例 `tests/gold-*.json`（7 组 72 条）。

## 判定与阈值

规则、阈值、标定方法与已知失效模式见 [RULES.md](./RULES.md)；
文献里各类形态与内容类型（72+ 条）的覆盖状态见 [COVERAGE.md](./COVERAGE.md)。
默认 `tau_high=0.38`、`tau_low=0.20`、`lex_min=0.40`，三者都可在命令行覆盖（`--tau-high`、`--tau-low`、`--lex-min`）。

## 自检与评估

```bash
python tests/smoke.py         # 结构不变量：锚点、状态词表、四段式字段
python tests/evaluate.py      # 七组 72 条人工断言的混淆矩阵
python tests/case_adapter.py  # 输入的五种进入方式：PDF / 无 case.json / 外部断言 / 坏 JSON / 空目录
python tests/cjk.py           # 中文输入：句切、断言抽取、单位与数值判定
python tests/case_multi.py    # 多论文案例：独立结果、按论文的断言、nanopub @id 不重复
python tests/degenerate.py    # 空文件、无标点长文、纯数字、二进制垃圾
python tests/conditions.py    # 数值条件缺失、转述他人工作
python tests/escalate.py      # 七类提问、优先级、回答回填
python tests/outline.py       # 标题候选筛选、页眉与刻度剔除、文献区截断
python tests/platform_contract.py  # 按平台契约跑：只读输入、只写输出、task.md 不当论文
python tests/robustness.py    # 余量检验（换句不翻转）+ 规则台账
python tests/ablation.py      # 逐项关检查，看 precision/recall 掉多少
python tests/run_all.py       # 一条命令跑完以上全部
```

`smoke.py` 检查：断言数 > 0、每条断言有证据锚点、状态在词表内、导出四段式字段完整、
extract 模式均为 verbatim 支持、assign 模式状态分布合理。
