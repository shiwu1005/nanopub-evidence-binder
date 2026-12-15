# 示例输出（示例，不是正式案例结果）

本文件里的输出都由仓库脚本在公开材料上实际跑出，命令与输入哈希写在下面，可逐条重跑。**这些是示例，用来展示接口与字段，不是平台固定案例的答案。**

## 例 1：真实 PDF（arXiv:1706.03762，Transformer）

```bash
python scripts/run.py --text arXiv-1706.03762.pdf \
    --paper-id arXiv:1706.03762 --title "Attention Is All You Need" \
    --out out/ --mode extract --max-claims 5
```

| 项 | 值 |
|---|---|
| 输入 PDF | 2215244 字节 |
| SHA-256 | `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697` |
| 文本抽取层 | `pdftotext` |
| 用时 | 0.58 s |
| 断言 | 5 |

| # | 断言（截断） | 判定 | 置信 | 页码 | span | 最小片段（截断） |
|---|---|---|---|---|---|---|
| 1 | On the WMT 2014 English-to-French translation task, our… | `supported` | 0.85 | 1 | `b0009-s03` | On the WMT 2014 English-to-French translati… |
| 2 | On the WMT 2014 English-to-French translation task, our… | `supported` | 0.85 | 8 | `b0056-s02` | On the WMT 2014 English-to-French translati… |
| 3 | Our model achieves 28.4 BLEU on the WMT 2014 Englishto-… | `supported` | 0.85 | 1 | `b0009-s02` | Our model achieves 28.4 BLEU on the WMT 201… |
| 4 | While single-head attention is 0.9 BLEU worse than the … | `supported` | 0.85 | 9 | `b0064-s02` | - |
| 5 | For translation tasks, the Transformer can be trained s… | `supported` | 0.85 | 10 | `b0069-s01` | the Transformer can be trained significantl… |

第 1 条断言的 `result.json` 记录（字段未删，引文按 160 字符截断）：

```json
{
 "claim_id": "c001",
 "text": "On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature.",
 "status": "supported",
 "reason": "verbatim_source_sentence",
 "confidence": 0.85,
 "evidence": {
  "span_id": "b0009-s03",
  "page": 1,
  "section": "Abstract",
  "score": 1.0,
  "minimal_span": {
   "text": "On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs",
   "start": 0,
   "end": 170,
   "numbers_covered": true
  }
 },
 "checks": {
  "numbers_missing": [],
  "polarity_same": true,
  "unit_conflicts": [],
  "entity_missing": [],
  "overlap": 1.0,
  "margin": 0.0,
  "verbatim": true,
  "verbatim_parts": false,
  "minimal_span": true,
  "attributed_elsewhere": false
 }
}
```

同一条断言在 `nanopubs.jsonld` 里的 anchor：

```json
{
 "assertion": {
  "id": "c001",
  "text": "On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature.",
  "negated": false,
  "numbers": [
   "2014",
   "3.5",
   "41.8"
  ]
 },
 "anchor": {
  "span_id": "b0009-s03",
  "page": 1,
  "section": "Abstract"
 }
}
```

## 例 2：纯文本输入（Nature Photonics 摘录）

```bash
python scripts/run.py --text tests/fixtures/nphoton-default.txt \
    --paper-id 10.1038/nphoton.2010.40 --out out/ --mode extract --max-claims 6
```

| # | 断言（截断） | 判定 | 置信 | 页码 | span | 最小片段（截断） |
|---|---|---|---|---|---|---|
| 1 | Here, we report a simple vertical-incidence metal–graph… | `supported` | 0.85 | 1 | `b0002-s07` | Here, we report a simple vertical-incidence… |
| 2 | The flipping of the photocurrent polarity occurs at a g… | `supported` | 0.85 | 2 | `b0012-s01` | - |
| 3 | To study the spatially resolved photoresponse we use a … | `supported` | 0.85 | 4 | `b0025-s01` | - |
| 4 | A maximum external photoresponsivity of 6.1 mA W21 is a… | `supported` | 0.85 | 1 | `b0002-s03` | - |
| 5 | The frequency response (scattering parameter S21) was r… | `supported` | 0.85 | 4 | `b0025-s05` | - |

该次运行的 `warnings`（原文自带，如实记录）：

```json
[
 "10.1038/nphoton.2010.40 refers to supplementary/figure items 1 times; their content is not parsed",
 "10.1038/nphoton.2010.40: cut references from line 637, text layer (45 entries) (appendix kept)",
 "10.1038/nphoton.2010.40: 4 trailing block(s) marked as back matter (appendix/data samples) - not used for claim extraction"
]
```

## 例 3：证据不足时提问（ViT 摘录）

| # | 断言（截断） | 判定 | 置信 | 页码 | span | 最小片段（截断） |
|---|---|---|---|---|---|---|
| 1 | In particular, the best model reaches the accuracy of 8… | `supported` | 0.85 | None | `b0001-s02` | the best model reaches the accuracy of 88.5… |
| 2 | Second, we train our models on random subsets of 9M, 30… | `supported` | 0.85 | None | `b0004-s02` | we train our models on random subsets of 9M… |
| 3 | However, the picture changes if the models are trained … | `supported` | 0.85 | None | `b0003-s01` | the picture changes if the models are train… |
| 4 | The BiT CNNs outperform ViT on ImageNet, but with the l… | `supported` | 0.85 | None | `b0004-s01` | The BiT CNNs outperform ViT on ImageNet, bu… |
| 5 | Hybrids improve upon pure Transformers for smaller mode… | `supported` | 0.85 | None | `b0004-s01` | Hybrids improve upon pure Transformers for … |

`questions.md` 内容：

```markdown
# 需要人工确认的 0 条

这些问题来自规则触发，不是随机采样。回答后写进 `answers.json`，用 `--answers` 重新运行即可回填：断言判定标 `resolved_by: human`，元数据标来源 `human`。

没有需要人工确认的条目。
```

## 怎么重跑

```bash
curl -L -o arXiv-1706.03762.pdf https://arxiv.org/pdf/1706.03762
python scripts/run.py --text arXiv-1706.03762.pdf --paper-id arXiv:1706.03762 --out out/
python scripts/run.py --text tests/fixtures/nphoton-default.txt --paper-id 10.1038/nphoton.2010.40 --out out/
python scripts/run.py --text tests/fixtures/vit-excerpt.txt --paper-id arXiv:2010.11929 --out out/
```

产物：`result.json`（含 `answers`/`atoms`/`evidence[].minimal_span`）、`report.md`（带页码与最小片段）、`nanopubs.jsonld`（四段式）、`spans-*.jsonl`（块与句锚点）、`questions.md`。
