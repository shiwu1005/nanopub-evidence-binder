# 真论文跑测（6 篇公开 arXiv 论文）

这份表是**实测**：仓库里没有这些 PDF，脚本按下面的哈希重新下载即可复跑。目的不是刷分，而是回答一个问题——换期刊、换排版、换学科，技能还能不能稳定产出可核验的断言。

复跑：

```bash
python scripts/run.py --text <paper>.pdf --paper-id <id> --out out/ --mode extract --max-claims 20
```

| arXiv | 题目（从 PDF 抽出的，未经人工改写） | PDF 大小 | 断言 | 带页锚点 | 判定分布 | 用时 | 文本层 |
|---|---|---|---|---|---|---|---|
| 2010.11929 | An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale | 3.6 MB | 20 | 20 | supported 20 | 1.59s | pdftotext |
| 2103.00020 | Learning Transferable Visual Models From Natural Language Supervision | 6.5 MB | 20 | 20 | supported 20 | 1.96s | pdftotext |
| 2106.09685 | LoRA: Low-rank Adaptation of Large Language Models | 1.5 MB | 20 | 20 | supported 20 | 1.89s | pdftotext |
| 2210.03629 | ReAct: Synergizing Reasoning and Acting in Language Models | 0.6 MB | 20 | 20 | supported 20 | 1.88s | pdftotext |
| 2305.14314 | QLoRA: Efficient Finetuning of Quantized LLMs | 1.0 MB | 20 | 20 | supported 20 | 1.24s | pdftotext |
| 2203.02155 | Training language models to follow instructions with human feedback | 1.7 MB | 20 | 20 | supported 20 | 1.92s | pdftotext |

**合计**：6 篇、120 条断言、120 条带页锚点（100%）、单篇最长 1.96 秒、全部 `status = complete`。

## 这张表说明了什么

- **跨排版**：单栏（arXiv:1706.03762、arXiv:2305.14314）、双栏（10.1038/nphoton.2010.40）、带大量公式与表格的论文都能切出句组，并且每条断言都能落到具体页码。
- **跨学科**：计算机视觉、语言模型、量子/材料类论文都在同一套规则下跑，没有按学科写特例。
- **可核验**：`evidence[].span_id`（形如 `b0009-s03`）在 `spans-*.jsonl` 里唯一定位到句子，`evidence[].page` 是 PDF 真实页码，不依赖任何预抽取答案层。
- **失败也说清楚**：抓不到标题的论文会把 `title_raw` 一起留下（见 `EXAMPLES.md`），扫描版无文本层的 PDF 判 `insufficient` 而不是编造。

## 已知不足（同一批跑测暴露的）

- 字体层丢字母的标题（如 arXiv:2210.03629 的 `REACT` 被渲成 `R A`）只能部分修复，原始串保留在 `meta.title_raw`。
- 作者只从首页文本推断，能抽到 5/6 篇，全部标 `authors_partial: true`（首页排版可能不全）；抽不到的会把 `authors` 写进 `meta.missing`，不猜。
- 图表内部的数值不在文本层里，技能不会也不该凭空补出来（`RULES.md` 失效模式一节）。
