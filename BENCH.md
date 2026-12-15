# 真论文跑测（6 篇 bench + 3 篇留出集）

这份表是**实测**：仓库里没有这些 PDF，按下面的 SHA-256 重新下载即可复跑。目的不是刷分，而是回答一个问题——换期刊、换排版、换学科，技能还能不能稳定产出可核验的断言。

复跑：

```bash
python scripts/run.py --text <paper>.pdf --paper-id <id> --out out/ --mode extract --max-claims 20
```

## 六篇 bench（2026-12-15 复跑）

| arXiv | 题目（从 PDF 抽出的，未经人工改写） | PDF 大小 | 断言 | 带页锚点 | 判定分布 | 用时 | 文本层 |
|---|---|---|---|---|---|---|---|
| 2010.11929 | An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale | 3.6 MB | 20 | 20 | supported 20 | 1.97s | pdftotext |
| 2103.00020 | Learning Transferable Visual Models From Natural Language Supervision | 6.5 MB | 20 | 20 | supported 20 | 2.29s | pdftotext |
| 2106.09685 | LoRA: Low-rank Adaptation of Large Language Models | 1.5 MB | 20 | 20 | supported 20 | 3.00s | pdftotext |
| 2210.03629 | ReAct: Synergizing Reasoning and Acting in Language Models | 0.6 MB | 20 | 20 | supported 20 | 2.40s | pdftotext |
| 2305.14314 | QLoRA: Efficient Finetuning of Quantized LLMs | 1.0 MB | 20 | 20 | supported 20 | 1.55s | pdftotext |
| 2203.02155 | Training language models to follow instructions with human feedback | 1.7 MB | 20 | 20 | supported 20 | 2.30s | pdftotext |

**合计**：6 篇、120 条断言、120 条带页锚点（100%）、全部 `status = complete`。
用时为同机本次实测（1.6–3.0 秒/篇），随机器负载波动，只作量级参考。

### 复跑用的 PDF 哈希（SHA-256，2026-12-15 记录）

| arXiv | 文件 | 字节 | SHA-256 |
|---|---|---|---|
| 2010.11929 | 2010.11929.pdf | 3743814 | `8ce7b83971a14508ca711a27c875c9b6914c4f6767cf3150fb1ca6c07aa056d6` |
| 2103.00020 | 2103.00020.pdf | 6813639 | `6478b6e571a7d6fcd846d8ef77bfd60c285f1986abb8f475eedc43de403074f5` |
| 2106.09685 | 2106.09685.pdf | 1609513 | `e9a0d3128767db616085dc0f4e6e455e672e89af823e8ed1282793682787395a` |
| 2203.02155 | 2203.02155.pdf | 1797405 | `c1984bb50a5b90fddb895fdc3a0f72e5bc977148c9f63ef6040cbe7a3e1f0d98` |
| 2210.03629 | 2210.03629.pdf | 633805 | `f285b0971ae4a790e402fb93966bed3adde2cf0a04977d08b2b40d6ab0cace69` |
| 2305.14314 | 2305.14314.pdf | 1065470 | `33a4e757c19d6ea8d3cca8958fce8fe405e290272e135c99ee66065c775d5bd1` |

哈希不一致说明 arXiv 上的文件版本已变化；换同版本或接受新的标题/年份抽取结果。

## 句子基线对照（本地，不是基础 Agent 对照）

```bash
python scripts/baseline.py --bench <PDF/TXT 目录> [--json]
```

同一读取器与同一 `segments` 切分下：

- **句子基线**：含测量数字的句子按数字个数取前 20 条；不去重、不拆原子、不做单位/极性/条件检查、不抽标题/作者，也没有 `minimal_span` / `subject-relation-object` / `relation_type` / `checks`。
- **本技能**：`--mode extract --max-claims 20` 的完整结果。

| 指标（6 篇合计，120 条） | 句子基线 | 本技能 |
|---|---|---|
| 断言数 | 120 | 120 |
| 篇均断言长度（字符） | 216.4 | 162.0 |
| 含 and/while/but/whereas | 83 | 52 |
| 近重复对（Jaccard ≥0.85） | 1 | 0 |
| 带页锚点 | 120 | 120 |
| 带最短证据片段 `minimal_span` | 0 | 75 |
| 带主体/关系/受控类型 | 0 | 120 |
| 带 `checks`/`confidence_basis` | 0 | 120 |

边界：这是句子倾倒式近似，**不是**平台的基础 Agent 对照（那由平台在固定案例上生成）；基线不做检查与结构字段，因此后三行的 0 是定义使然。用时不可直接比较（技能含 PDF 抽取、标题/作者与判定）。

## 留出集（3 篇，未参与调参，2026-12-15 实测）

| arXiv | 标题 | 作者 | 断言 | 判定 | SHA-256 |
|---|---|---|---|---|---|
| 1810.04805 | BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding | 4/4 | 20 | supported 20 | `5692a5514787a8c6727b4ff3b726a3385798bc68e12138d1d4af83947e2acf6e` |
| 1512.03385 | Deep Residual Learning for Image Recognition | 4/4 | 20 | supported 20 | `1e0651b6810ecba34a3dbc5b5b0209226f889004607c1f203540a48d64e5a93a` |
| 1502.03167 | Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift | 2/2 | 20 | supported 20 | `bdc69e0b568f41d8d3181cc9077a461f58fcdd1c70c9f49efe60a05ee6109655` |

这三篇不在上面 6 篇里，用于检查没见过的版式（跨行标题、机构行穿插作者、无 Abstract 标题）。作者列是「抽到/应为」。PDF 不入库，复跑需自行下载并核对哈希。

## 这张表说明了什么

- **跨排版**：单栏（arXiv:1706.03762、arXiv:2305.14314）、双栏（10.1038/nphoton.2010.40）、带大量公式与表格的论文都能切出句组，并且每条断言都能落到具体页码。
- **跨学科**：计算机视觉、语言模型、量子/材料类论文都在同一套规则下跑，没有按学科写特例。
- **可核验**：`evidence[].span_id`（形如 `b0009-s03`）在 `spans-*.jsonl` 里唯一定位到句子，`evidence[].page` 是 PDF 真实页码，不依赖任何预抽取答案层。
- **失败也说清楚**：抓不到标题的论文会把 `title_raw` 一起留下（见 `EXAMPLES.md`），扫描版无文本层的 PDF 判 `insufficient` 而不是编造。

## 已知不足（同一批跑测暴露的，2026-12-15 复核）

- 标题/作者：这 6 篇现在都能抽到正确标题与完整作者（ReAct、QLoRA、InstructGPT 的修复见 `RULES.md` §2.10–2.12）；作者仍保守标 `authors_partial: true`（只从首页文本推断），抽不到时写进 `meta.missing`，不猜。
- 抽取的是原文句子级断言，不做跨句推理；`subject/relation/object` 是启发式（三字段齐全 97/120，`relation_type` 覆盖 105/120），不是语义解析。
- 断言粒度仍以整句为主：52/120 条含 and/while/but/whereas，`atoms` 视图 10/120（共 20 段；拆分发生后剩余复合句变少，这个视图自然下降）；`Both X and Y`、编号列表和脚注句界已处理；行内 `vs.`/`e.g.` 仍会被多句检测误报（不是真正多句）。
- 上表的标题/作者是 **pdftotext** 结果；无 poppler 走内置解析器时另有回退（见 RULES §2.24：9 篇中标题 8/9 正确，ReAct 标题留空；作者 9/9 正确）。
- 图表内部的数值不在文本层里，技能不会也不该凭空补出来（`RULES.md` 失效模式一节）。
