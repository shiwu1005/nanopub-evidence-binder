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

**问题和任务分开处理**：case.json / task.md 里的 `questions`/`tasks` 先走问答/任务分支，论文本身仍抽科学断言；只有问题、没有显式 `claims` 时，仍从论文抽断言（用于 assertions/nanopublication），不会只输出问句。

**需要模型判断的字段**：翻译、目标语言不是原文语言的答案/摘要、开放问题，由执行模型完成判断。
翻译由执行模型生成，并且**翻译后必须复核**：overlay 同时写 `translation` 和 `translation_review`
（示例：`{"ok": true, "issues": []}`）；脚本还会检查目标语言、占位符、空值等结构条件。
缺译文或复核时字段会出现在 `result.json.agent_guidance.needs_agent`；执行 Agent 把值写成
`/app/work/agent_fields.json` 后重跑：

```bash
python3 /skills/weekly-skill/scripts/run.py --input /input --out /app/output \
  --agent-fields /app/work/agent_fields.json
```

overlay 支持顶层/嵌套字段（如 `payload.translation`）；`case_id` 永远保留原值。不补写时字段会明确写
`__NEEDS_AGENT__`（字符串）或 `{"status": "needs_agent"}`，并置 `status=partial`，不会假装已经翻译/回答。
平台式运行（`--out /app/output`）下，若 `/app/work/agent_fields.json` 已存在且其中的 `case_id` 与输入
匹配，没有显式 `--agent-fields` 也会自动合并；`case_id` 不匹配则忽略并写 warning。
翻译的最小 overlay 形态：
`{"payload":{"translation":"<译文>"},"translation_review":{"ok":true,"issues":[]}}`。
**推荐的一次完成路径**：如果题目要求翻译/开放问答，执行 Agent 先读 `/input/task.md` 和论文，
把 `answers`、`translation`、`translation_review` 预先写进 `agent_fields.json`，再**一次性**运行
`--agent-fields`，结果直接是 `complete`；不需要先跑一遍产生 `partial`。
只有无法预判字段、需要先看 `agent_guidance` 时，才走“第一遍 → 补写 overlay → 重跑”的兼容路径。

**内部多轮、单一交付**：执行 Agent 可以在内部反复做“抽取 → 回答/翻译 → 独立复核 → 修正”，
但中间结果只写 `/app/work/`（例如 `/app/work/draft`），不要写 `/app/output`。
只有最终通过检查的结果才写到 `/app/output`；用户只看到最终结论，不应该看到中间的
`partial`、草稿、待办字段或审阅过程。最终交付前至少检查：
`status=complete`、`contract_completeness.missing=[]`、`needs_agent=[]`、
`translation_review` 全部 `passed=true`、`content_audit` 中没有未复核的 high issue，
且没有 `__NEEDS_AGENT__` 占位符。
如果平台允许子智能体，翻译/断言复核可另开一个盲评子智能体；不允许时由执行模型自审，
并在 `report.md` 如实写明。

**断言原子化复核（机器规则拆不动时的内部步骤）**：规则层会安全地拆分号、并列/转折、因果、
`including`/指标列表、`compared to` 等模式；遇到共享主语、共享谓语、因果链、跨句合并或
`Both X and Y` 仍读成一条的情况，执行 Agent 在内部把 claims 重写为可独立判断的原子断言，
写入 `agent_fields.json` 的 `claims`（契约字段叫 `assertions` 时用 `assertions`；字段与提取结果相同，每条必须有 `text`、`status`、
`confidence`、`evidence`）。只允许拆分/改写原文已有事实，不能新增数字或结论；证据必须能回到
原文页码和引文。最终 `claims` 以 overlay 为准；单篇案例中脚本也会替换 `papers[0].claims`，
多篇案例保留脚本抽取结果供追溯。

**内容红队复核（回答/翻译完成后的内部步骤）**：不要只检查格式。执行 Agent 应把当前
`answers`、`claims`、`translation` 和原文交给一个独立上下文的 reviewer，要求它尝试反驳，
重点查：
- `all`、`every`、`always`、`never`、`matches or exceeds`、`on par` 等全称结论；
- 全称结论附近是否有更低的行值/例外，尤其是表格中的逐行数字；
- 数值单位、训练步数、模型规模、数据子集等口径是否一致；
- 主体/关系方向是否反了，证据是否只支持了 claim 的一部分。

reviewer 的 issue 写到 `/app/work/content_review.json`；执行 Agent 修正后再重跑。最终
`result.json` 的 `content_audit` 为空，或每条都已在答案/报告里明确处理。平台允许子智能体时
另开盲评 reviewer；不允许时由执行模型按同一清单自审，并在 `report.md` 如实写明。

高置信 issue 是 `severity=high`（例如全称附近直接出现更低数值）；未处理时脚本会把
`status` 降为 `partial` 并要求复核。修复答案后重跑即可；如确认是误报，在 overlay 写：

```json
{"content_review": {"reviewed": [
  {"field": "answers.Q2", "type": "universal_with_lower_value",
   "resolution": "已核对原文，确认没有例外"}
]}}
```

`content_audit` 还会带 `warning` 级别的反向检索候选（原文转折/更低语义句）和表格行扫描
候选（答案涉及页存在更低数值行）；这两个是复核入口，不自动改 claim 状态。

覆盖矩阵可在 overlay 里写成 `coverage`/`coverage_matrix`，每行是一个应覆盖项：

```json
{"coverage": [
  {"question": "Q1", "item": "Table 1 Average 82.1 vs official 80.5",
   "covered": true, "priority": "high",
   "evidence": [{"quote": "Table 1 ... Average ...", "page": 6}]}
]}
```

脚本会校验 `covered=true` 行的 quote、检查每个问题是否至少有一行，并输出
`coverage_matrix` / `coverage_gaps`；`priority=high` 的 gap 会把 `status` 降为 `partial`。
`covered=false` 必须给出 `reason`，不能把缺失项悄悄删掉。

**答案覆盖复核（防“答对但漏关键细节”）**：内容红队只抓过度概括还不够。回答每个问题前，
执行 Agent 应核对并补充与问题相关的关键细节，除非明确与问题无关：
- 同一指标是否有不同口径：摘要/正文/不同表格，例如官方 GLUE 80.5 与 Table 1 Average 82.1
  （WNLI 被排除）、7.7 个百分点与 4.5%/7.0%；
- 主表是否有多行/多规模：例如 LoRA Table 4 的 4.7M 与 37.7M 行，不能只报其中一行；
- 模型规模/数据子集/消融是否改变结论：例如 ImageNet 最深 152 层与 CIFAR 的 1202 层；
- 表注/脚注/部署或实现限制：例如 WikiSQL ±0.5% 波动、35MB 只是 LoRA 权重而基座仍需要 350GB、
  25% 训练加速与吞吐 43.1 vs 32.5 tokens/s 不是同一口径；
- 方法限制、失败情形、未来工作是否限制题目答案。

覆盖复核的 reviewer 要尝试指出“基线已经答出、当前答案没答出的相关细节”；确认相关后补入，
不相关则不要为了长而堆数字。`content_audit` 抓不到这类遗漏，必须靠这一步。

**工具与模型选择**：默认只用本地 TF-IDF 向量和执行模型，不自动出网、不自动调用本地模型。
执行 Agent 必须先询问用户，把选择写进 `/app/work/tool_choice.json`，例如
`{"embedding": "local"}`，或传 `--embedding-backend`：

- `embedding`: `tfidf`（默认）/ `local` / `web`；
- 翻译固定由 `executing-agent`（执行模型自己）完成，不提供本地/网页翻译后端选项。

脚本不会越过这个选择自动调用未选后端；`result.json.tool_choice` 记录本次选择。
翻译由执行模型生成后写进 overlay；脚本不会偷偷调用翻译模型。

**问题式输入**（以 `?` 结尾、以 what/how/does 等开头，或"总结/列出/翻译"这类任务祈使句）：
不判"支持/冲突"，改为在全文句子里找回答句——英文用实词覆盖（≥0.6）+ 短语覆盖（≥0.25）+ focus 命中，
中文用去疑问词后的 2-gram 覆盖；数量型问题优先带数字的句子；找不到就判 `insufficient`。中文问题不需要
英文问句的模板也能命中（`tests/cjk.py` 有回归）。
对论文里的全称结论（如 "matches or exceeds ... on all datasets"、"always"、"all tasks"），回答时要
逐项核对同一段/表格中的数字；有例外就明确指出，不要把摘要的全称句原样当成已证实结论。
候选句还会用**本地 TF-IDF 向量**（英文词 + 中文 2-gram，零依赖、不出网）重排；显式选择 local/web
embedding 时改用模型向量，否则保持本地 TF-IDF。非数量型问题向量权重 0.10，数量型问题保留数字覆盖
排序以避免把 175B 这类答案挤掉。问答结果的 `checks.qa_vector_mode` 会如实写
`local-tfidf` / `local-embedding` / `remote-embedding`；词面模式不是语义 embedding。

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
  没有就扫描目录下的 `.pdf/.txt/.md/.docx/.pptx/.xlsx/.html/.csv`，每个文件一条任务。字段名容错：
  `text/content/body/passage/abstract`、`path/file/pdf/material_path/source`、
  `papers/documents/files/materials` 等价；`materials` 可以是列表、`{id: path}` 映射，
  或带 `source_id` 的条目；`task.md` 现在会被读（不当论文），显式的 Questions/Tasks/问题/任务
  小节会进入问题清单，fenced JSON 里的 `output_contract` 也会作为契约提示。
  断言可放在 `claims/assertions` 下（assert 模式）；`questions/queries/tasks` 是问题/任务，
  两者可以同时出现。单篇论文也可以写成 `{"paper": {...}, "claims": [...]}` 这种嵌套形式。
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
- `--agent-fields <json>`：执行 Agent 补写的契约字段（翻译、目标语言答案等）；可多次重跑，
  `case_id` 保留，其余字段按 overlay 覆盖。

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

**输入不合法也不崩**：`case.json` 不是合法 JSON 时优先扫描同目录的真实材料；没有材料才把原文当纯文本。
显式写 `papers: []` / `materials: []` 时不会偷偷补扫目录，而是产出空结果并记 `no_papers`。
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

**问题 + 断言同时出现**：`questions/queries/tasks` 的问题走问答分支，`claims/assertions`
仍走校验分支。**只有问题、没有显式 claims** 时，仍从论文抽科学断言（`extract` 分支）并另外回答问题；
因此 `assertions`/`nanopublications` 不会退化成一组问句。问题行带 `qid`，可从 `answers` 关联回输入。

## 输出（`--out` 目录）

| 文件 | 内容 |
|---|---|
| `result.json` | 逐案例结果：断言、状态、置信度、证据、检查项、统计 |
| `nanopubs.jsonld` | 四段式导出：assertion / provenance / pubinfo / evidence |
| `report.md` | 人读复核表：状态、置信、关键标注、证据锚点 |
| `spans-<paper>.jsonl` | 带锚点的句组（检索与引证单元） |
| `questions.md` | 拿不准的条目：卡在哪、缺什么、可选答案 |

`result.json` 除逐案例的 `papers[]` 外，还按平台契约给了核心顶层字段。**契约优先**：
`case.json` / `task.md` 声明的 `output_contract` 字段会同时写到顶层（名字原样、嵌套结构原样）
和 `outputs` 下；契约字段名与我们的核心字段同名时（如 `answers`/`status`/`sources`），
顶层使用契约形状，`outputs` 保留同一份值，`case_id` 始终是输入值。

- `status`：`complete` / `partial` / `failed`（有论文且无致命错误才算 complete）；
- `status_reason`：为什么是这个状态（读取失败、缺断言、契约字段需 Agent 补写、未回答问题等）；
- `sources`：每篇论文的 id、标题、作者/年/DOI/版本与**缺哪一项**；
- `uncertainty`：各判定状态计数，以及需要人工确认的条数；
- `change_records`：抽取、契约填充、overlay 合并记录（不含模型调用）；
- `contract_completeness`：契约字段的 `fields / produced / missing / needs_agent`；
- `agent_guidance`：需要执行 Agent 补写的字段、未回答问题、`--agent-fields` 用法与源码片段；
- `evidence[].minimal_span`：覆盖全部关键数字且实词覆盖 ≥65% 的最短逐字窗口（带偏移），不足则留空；
- `subject` / `relation` / `object`：断言的主体-关系-对象（启发式、均为原句子串）；
- `relation_type`：受控关系类型（achieve/improve/reduce/... 15 类，映射不到为 null）；
- `checks.too_broad`：疑似过宽的绝对化词（只标复核，不改状态）；
- 问题式回答的 `checks.qa_vector` / `checks.qa_vector_mode`，以及 `answers[].qa_vector` /
  `qa_vector_mode`：本地 TF-IDF 向量分与来源（`local-tfidf`）；非数量型问题参与排序。
- `atoms`：复合断言的原子视图——`[{text, start, end}]`，按分号/对偶连词切成逐字子句（带偏移）；
- `answers`：回答视图——每条断言/问题给出 `question`、`answer`（证据句）、`status`、`confidence`、`page`、`span_id`；
  问题行的 `kind=question`、保留输入 `qid`；`qa_answers` 只放问题式回答（不含自动生成的 open_question）。
- `questions` / `task`：case.json 或 task.md 给出的问题/任务，及 task.md 的路径、字节数和契约来源。
- `output_contract` + `outputs`：案例里有 `output_contract`（或 `contract` / `expected_outputs` /
  `output_schema` / 嵌套 `fields`）就原样回显；支持 string、字段名数组、字段对象数组、
  普通字段映射和 JSON Schema（含嵌套 `properties` / `required` / `items`）。能确定性给的给值
  （断言、证据、来源、答案、状态、变更记录、元数据、文件等），给不了的字段写
  `outputs._not_produced` 并在 `agent_guidance` 说明，不假装产出。
  契约里出现 `answer`/`answers` 时从问题回答视图取值，不再落到 `_not_produced`。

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
| `status` | string | `complete` / `partial` / `failed`；有论文、无致命错误、至少 1 条断言且契约字段全部产出/无需 Agent 才是 complete |
| `status_reason` | string | 状态原因：读取错误、无断言、契约字段需 Agent、未回答问题等 |
| `input` | string | 输入来源标签（文件、目录或 case） |
| `generated_at` | string | 生成时间（UTC，ISO 8601） |
| `warnings[]` / `errors[]` | array | 告警与错误；错误形如 `{paper, kind, detail}`（如 `text_unavailable`、`no_papers`） |
| `papers[]` | array | 每篇论文的记录（见下） |
| `sources[]` | array | `{id, title, meta}`：论文 id、标题与元数据 |
| `uncertainty` | object/array | `by_status`、`needs_human`、`conflicts[]`、`unresolved[]`、`not_reported`；按科学断言行统计，问题行不计入 `by_status`，未回答问题进入 `unresolved` |
| `answers[]` | array/object | 回答视图：`{id, qid, kind, question, answer, status, confidence, page, span_id, section, reason}`；问题式回答另有 `qa_vector`/`qa_vector_mode`；契约声明同名时按契约 |
| `qa_answers[]` | array | 只含 `kind=question` 的问题式回答，不含自动生成的 open_question |
| `questions[]` | array | case.json/task.md 的问题/任务，保留 `id` |
| `task` | object | task.md 的路径、字节数、问题、契约来源；不当论文 |
| `constraints[]` / `scope[]` | array | 案例约束与证据范围；页码/章节范围会实际过滤，识别不了的写 warning |
| `scope_reports[]` | array | 每篇论文的 `applied/filtered/kept_spans/allowed_pages/allowed_sections/warning` |
| `translation_review[]` | array | 译文复核：`field/passed/checks/issues/model_review`；缺复核时 `passed=false` |
| `content_audit[]` | array | 内容红队提示：全称结论附近出现更低比较数值等风险；需复核，不自动改 claim 状态 |
| `coverage_matrix[]` / `coverage_gaps[]` | array | 覆盖复核矩阵及未覆盖项；`covered=true` 必须有原文 quote，高优先级 gap 使 status=partial |
| `content_review` | object | overlay 里的复核结果；`reviewed[]` 按 field/type 接受或解释审计 issue |
| `tool_choice` | object | 工具策略：`ask_first`；`translation`=`executing-agent`；`embedding`=`local-tfidf/local/web`；含 `embedding_options` |
| `language` | object | source/target language 等案例字段（原样记录） |
| `glossary` | object/array | 案例术语表（原样记录） |
| `change_records[]` | array | 抽取/契约/overlay 处理记录 |
| `contract_completeness` | object | `fields`、`produced`、`missing`、`needs_agent` |
| `agent_guidance` | object | 需要 Agent 补写的字段、未回答问题、overlay 重跑命令；没有缺口时不出现 |
| `output_contract` | object/array/string | 案例契约原样回显 |
| `outputs` | object | 逐契约字段的值；给不了的字段列入 `_not_produced` |
| `stats` | object | `{papers, claims, questions, meta_questions, elapsed_s}`；`claims` 只数非问题断言，`papers[].claims` 仍保留问题行供回答/溯源 |

每篇论文 `papers[]`：`paper{id, title, meta{id,title,authors,year,doi,version,source,missing,text_extractor}}`、
`claims[]`、`stats`、`outline`（PDF 标题/文献区）、`questions[]`（自动生成的待答问题）。

每条断言 `claims[]`：

| 字段 | 类型 | 含义 |
|---|---|---|
| `claim_id` | string | 断言标识（`c001`…） |
| `text` | string | 断言文本（extract 模式通常逐字取自原文；`including-list`/共享主语/编号列表拆出的部分由共同前缀+原文片段组成） |
| `status` / `reason` / `confidence` | string/string/number | 判定结果与置信度 |
| `confidence_basis` | object | `{method, rule, score, overlap, numbers_missing, polarity_same, verbatim, margin}` |
| `subject` / `relation` / `object` | string/null | 启发式主体-关系-对象（原句子串） |
| `relation_type` | string/null | 15 类受控关系类型之一 |
| `evidence[]` | array | 见下 |
| `checks` | object | `numbers_missing[]`、`polarity_same`、`unit_conflicts[]`、`entity_missing[]`、`overlap`、`margin`、`verbatim`、`verbatim_parts`、`minimal_span`、`attributed_elsewhere`、`too_broad[]`；问题式回答另有 `qa_vector`、`qa_vector_mode` |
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

# 执行 Agent 补写翻译/目标语言答案后重跑（overlay 只覆盖给出的字段）
python scripts/run.py --input /input --out /app/output \
    --agent-fields /app/work/agent_fields.json
```

无第三方依赖（纯标准库），默认检索为词面基线 `tfidf-char-ngram`。
显式选择本地 embedding：`NANOPUB_EMBED_BACKEND=local`，并配置
`NANOPUB_LOCAL_EMBED_BASE`（OpenAI-compatible /v1 或 Ollama）与
`NANOPUB_LOCAL_EMBED_MODEL`；显式选择远端：`NANOPUB_EMBED_BACKEND=web`，并配置
`EMBED_API_BASE` / `EMBED_API_KEY` / `EMBED_MODEL`。也可写
`/app/work/tool_choice.json` 或传 `--embedding-backend`。未选择时不会自动调用外部工具；
`result.json` 的 `retrieval_mode` 会如实标注所用方式。

**环境与安装**：Python 3.8+（`ast.parse(feature_version=(3,8))` 对全部脚本做过语法检查）。
没有安装步骤——把本目录放在任意路径即可运行：脚本之间用相对 `scripts/` 引用，
不写死绝对路径，也不读用户目录。`pdftotext` 可选（没有时自动用内置解析器），
`NANOPUB_PDF_LAYER=auto|poppler|builtin` 可指定抽取层，实际用哪层写在
`result.json` 的 `papers[].paper.meta.text_extractor`。
资源入口清单是 `environment/resources.yaml`。
入口 `scripts/run.py`；输出契约 `schema/record.schema.json`；标注样例 `tests/gold.json`（7 组 72 条）。

## 已知边界（2026-12-15）

- **翻译/目标语言输出**：翻译由执行模型生成；overlay 必须同时给 `translation` 和
  `translation_review`。脚本会复核目标语言、占位符、空值等结构条件；没有译文/复核时结果是
  `partial` 并带明确原因，不会把原文当译文，也不会编造译文。语义忠实度仍由执行模型/复核人负责。
- **问答向量**：默认本地 TF-IDF/中文 2-gram 向量重排（`qa_vector_mode=local-tfidf`），
  零依赖、不出网；显式选择 local/web embedding 后改用模型向量（`local-embedding` /
  `remote-embedding`）。未选模型时仍是词面向量，不解决同义改写/跨语言翻译。
- **证据范围**：`evidence_scope` / `constraints` 中的页码和章节范围会实际过滤 span/断言/问答；
  `"whole paper"`/`全文` 不过滤。识别不了的范围不假装执行：写 `scope_reports` 的 warning，
  并保留原 span；图表内部和"排除某节"这类复杂范围仍需人工/Agent 处理。
- **扫描件/图片**：本技能不内置 OCR；无文字层的 PDF 会给出 `text_unavailable`/`needs OCR`
  警告。有平台 OCR / 文本工具时，先把材料转成文本或先在 agent 侧读取，再让本技能处理。
- **Office/HTML**：`.docx/.pptx/.xlsx/.html` 只用标准库取文本层（xlsx 按单元格文本行，不能恢复
  合并单元格/列宽/公式几何）；PDF 仍优先用 poppler，缺 poppler 时用内置解析器并标注来源。
- **未知契约字段**：不认识的字段不会被编造成内容，而是写入 `outputs._not_produced` 和
  `agent_guidance`；`agent_guidance` 给出的字段路径可直接作为 overlay 的嵌套键。
- **平台资源**：`interface-example` / `execution-contract` 由评测平台提供，不随本包提交。
  本技能按运行时的 `case.json`、`task.md` 和 `output_contract` 自适应，不依赖固定文件路径。

## 判定与阈值

规则、阈值、标定方法与已知失效模式见 [RULES.md](./RULES.md)；
文献里各类形态与内容类型（72+ 条）的覆盖状态见 [RULES.md 附录](./RULES.md)。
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
