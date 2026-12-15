# nanopub-evidence-binder

公开仓库：<https://github.com/shiwu1005/nanopub-evidence-binder>（MIT 许可，最新标签 `v2.5`，`v1.0`–`v1.2` 为早期版本；无需登录即可浏览与克隆：
`git clone https://github.com/shiwu1005/nanopub-evidence-binder.git`）

把论文结论拆成可判真假的断言，为每条断言绑定最小证据片段与锚点，导出可机器读取的
Nanopublication 四段式。面向"读论文时无法核验哪一句有原文支撑"的问题。

- 输入：PDF / `.docx` / `.pptx` / `.xlsx` / HTML / 纯文本 / 平台给出的 `case.json`（字段名容错）；
  `task.md` 会被读作任务来源，不当论文
- 两种模式：`extract`（从论文自身抽断言）与 `assign`（校验外部断言）
- 契约优先：`output_contract` 字段（支持嵌套 JSON Schema）同时写到 `result.json` 顶层与 `outputs`；
  模型字段（翻译等）用 `--agent-fields` overlay 补写，未补写会明确标 `needs_agent`/`partial`
- 问答：候选句用本地 TF-IDF 向量（英文词 + 中文 2-gram，零依赖、不出网）重排；
  `checks.qa_vector_mode=local-tfidf`，是词面向量；显式选择 local/web embedding 时改用模型向量。
- 翻译：执行模型生成译文并写 `translation_review`；脚本复核目标语言/占位符/空值。
- 证据范围：`evidence_scope` 的页码/章节范围实际过滤断言与问答；识别不了的写 warning。
- 工具：默认不自动调用模型/网络；需要本地/网页模型时先询问用户并显式选择。
- 判定：数字、单位、型号、比较方向、否定极性五类检查，状态词表见 `RULES.md`
- 默认不调用模型、无随机项：同一输入三次运行结果逐字节一致；模型/外部工具必须显式选择
- 中英文都支持；单篇论文（GPT-3 全文 753 个单元）处理约 1 秒

## 快速开始

```bash
python scripts/run.py --text paper.txt --paper-id arXiv:1706.03762 --out out/
python scripts/run.py --input /input --out /app/output        # 平台式调用
python scripts/run.py --input /input --out /app/output --agent-fields work/agent_fields.json  # 补写翻译/答案
python scripts/run.py --text paper.pdf --claims claims.txt --out out/   # 断言校验
python scripts/run.py --corpus papers/ --out out/                       # 一批论文，看每篇的支撑率
python scripts/run.py --corpus papers/ --claims claims.txt --out out/   # 一批论文，看哪条断言能找到依据
```

输出：`result.json`（断言与证据，含 `subject`/`relation`/`object`/`relation_type`、`checks.too_broad`、`answers` / `atoms` / `evidence[].minimal_span`）、`nanopubs.jsonld`（四段式）、`report.md`（人读复核表）、
`spans-*.jsonl`（带锚点的句组）；批量模式输出 `corpus.md`（表格）与 `corpus.json`（机器读）。
`result.json` 另有 `status_reason`、`qa_answers`、`questions`、`task`、`change_records`、
`contract_completeness`、`agent_guidance`，以及按案例契约填出的顶层字段。
每条判定附 `explain` 理由链（哪条规则触发、数值与词面重合各是多少），可直接贴进复核意见。

## 自检

```bash
python tests/smoke.py          # 结构不变量
python tests/evaluate.py       # 七组 72 条人工断言的混淆矩阵
python tests/case_adapter.py   # 五种输入进入方式
python tests/repeatability.py  # 同一输入三次运行的一致性
python tests/cjk.py            # 中文输入
python tests/case_multi.py     # 多论文案例
python tests/degenerate.py     # 退化输入不崩
python tests/holdout_meta.py   # 留出集元数据回归（BERT/ResNet/BatchNorm）
python tests/pdf_edge.py       # 扫描件/加密/截断 PDF 与坏 case.json
python tests/conditions.py     # 条件与转述
python tests/escalate.py       # 提问与回答回填
python tests/outline.py        # 标题候选与文献区截断
python tests/platform_contract.py  # 平台契约：只读输入、task.md 排除
python tests/robustness.py     # 余量检验 + 规则台账
python tests/run_all.py        # 一次跑完全部自检
```

需要 PDF 的两档（`case_adapter` 的 A 档、`repeatability` 的 PDF 案例）用 `NANOPUB_PDF=<路径>`
或把 PDF 放进 `tests/fixtures/` 启用，任何一篇论文 PDF 都行——A 档校验的是"抽到的 DOI/年份/作者
确实出现在正文里"，不写死某一篇。仓库不含 PDF（提交包只收文本文件），缺 PDF 时自动跳过并把原因
写进输出的 `skipped` 里，不伪装成通过。没有 `pdftotext` 时自动落到内置解析器，
`result.json` 的 `papers[].paper.meta.text_extractor` 字段会写明用的是哪一层。

## 目录

| 路径 | 内容 |
|---|---|
| `SKILL.md` | 用途、输入、模式、输出、运行方式 |
| `environment/resources.yaml` | 资源入口：入口脚本、随包文件、运行时、I/O、工具先询问策略与包约束 |
| `RULES.md` | 切分与判定规则、阈值、标定记录、失效模式 |
| `SUBMISSION.md` | 作品说明（好任务/好作品/好效果）、已知缺口、版本与维护 |
| `BLIND-REVIEW.json` | 20 条独立上下文模型盲评的原始记录（非人工） |
| `schema/record.schema.json` | `result.json` 的结构约束 |
| `scripts/segments.py` | 块与句组切分、表格数字窗口 |
| `scripts/retrieve.py` | 混合检索（0.6 向量 + 0.4 词面 + 数字覆盖加权） |
| `scripts/claims.py` | 断言抽取、复合句拆分、五类检查、标注层 |
| `scripts/units.py` | 量纲换算：等价单位写法判同一事实 |
| `scripts/escalate.py` | 拿不准就提问，人工回答后回填 |
| `scripts/fonts.py` | 两段式标题确认、标题识别、文献区截断 |
| `scripts/tables.py` | 表格行绑定（保守） |
| `scripts/caseio.py` | 输入适配与来源元数据 |
| `scripts/run.py` | 运行入口与导出 |
| `scripts/baseline.py` | 无方法基线：72 条 gold 上的词面重合基线，以及 `--bench` 的句子基线（用于量“使用增益”） |
| `tests/` | 17 个自检脚本、7 组标注（72 条，`tests/gold.json`）、5 份论文文本夹具 |
| `EXAMPLES.md` | 三例实际输出（真实 PDF 页码 / 纯文本 / 证据不足），含可重跑命令 |
| `EVIDENCE.md` | 评分维度 → 证据对照表，每条都指到可重跑的脚本 |
| `BENCH.md` | 6 篇真实 arXiv PDF 的跑测：断言数、页锚点、判定分布、耗时 |

## 使用增益（可复现对照）

同一组 72 条人工标注、同一个读取器，只把七项检查去掉（等于"不加载技能，直接按词面重合猜"）：

| 口径 | 精确率 | 召回率 | 准确率 |
|---|---|---|---|
| 无方法基线（`python scripts/baseline.py`） | 0.485 | 0.971 | 0.500 |
| 本技能（`python tests/evaluate.py`） | 1.000 | 0.971 | 0.986 |

召回相同，差别全在精确率：基线把 38 条"证据不足 / 与原文冲突"的断言全判成支持，本技能一条没误判。

## 示例输出（**示例**，取自同批本地运行，不是平台正式案例结果）

完整三例（含真实 PDF 的页码与块锚点）见 [EXAMPLES.md](./EXAMPLES.md)；下面是同一批本地运行的压缩版。

`python scripts/run.py --text paper.txt --claims claims.txt --out out/` 生成的 `report.md`：

| # | 状态 | 置信 | 关键标注 | 断言 | 证据 |
|---|---|---|---|---|---|
| c001 | supported | 0.94 | 10 Gbit/s | The graphene photodetector is used in a 10 Gbit/s optical data link. | b0017-s03 |
| c002 | supported | 0.92 | 6.1 mA/W、1.55 μm | A maximum external responsivity of 6.1 mA/W is achieved at a wavelength of 1.55 μm. | b0002-s03 |
| c004 | supported | 0.91 | 3 dB、16 GHz | The photodetector has a 3 dB bandwidth of 16 GHz. | b0016-s03 |
| c005 | unit_mismatch | 0.70 | 6.1 A/W | The detector achieves an external responsivity of 6.1 A/W. | b0002-s07 |
| c006 | numeric_mismatch | 0.70 | 60 GHz | The device operates at a bandwidth of 60 GHz. | b0016-s03 |
| c007 | weak_support | 0.45 | - | The photodetector is based on a silicon-on-insulator waveguide. | b0002-s02 |

（上表摘自 nphoton 案例 8 条中的 6 条；状态计数
`{"supported": 4, "unit_mismatch": 1, "numeric_mismatch": 2, "weak_support": 1}`，
需人工复核 5/8。完整报告字段与 `result.json` 一一对应。）

## 已知限制

表格只做数字窗口、不做列对齐；断言主语与引文列举对象不同的情况判不出冲突；
`extract` 模式的 `supported` 只表示逐字落地，不表示结论在科学上成立。
翻译/目标语言答案需要执行 Agent 用 `--agent-fields` 补写并写 `translation_review`；
语义忠实度仍需模型/人工复核。`evidence_scope` 的页码/章节范围已实际过滤，复杂表达式会写警告；
扫描件不内置 OCR。详见 `RULES.md` §6 与 `SKILL.md` 的已知边界。

## 许可

MIT（若需其他许可请改本文件）。
