# 示例输出（示例，不是正式案例结果）

本文件里的每一段输出都由本仓库的脚本在公开材料上实际跑出来，命令与输入哈希都写在下面，可以逐条重跑核对。**这些是示例，用来展示接口与字段，不是平台固定案例的答案。**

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
| 用时 | 0.82 s |
| 断言数 | 5 |

| # | 断言（截断） | 判定 | 置信度 | 证据页 | span | 引文（截断） |
|---|---|---|---|---|---|---|
| 1 | On the WMT 2014 English-to-French translation task, our model e… | `supported` | 0.85 | 1 | `b0009-s03` | On the WMT 2014 English-to-French translation task, our… |
| 2 | On the WMT 2014 English-to-French translation task, our big mod… | `supported` | 0.85 | 8 | `b0056-s02` | On the WMT 2014 English-to-French translation task, our… |
| 3 | Our model achieves 28.4 BLEU on the WMT 2014 Englishto-German t… | `supported` | 0.85 | 1 | `b0009-s02` | Our model achieves 28.4 BLEU on the WMT 2014 Englishto-… |
| 4 | We used a vocabulary of 16K tokens for the WSJ only setting and… | `supported` | 0.85 | 9 | `b0066-s03` | We used a vocabulary of 16K tokens for the WSJ only set… |
| 5 | We performed only a small number of experiments to select the d… | `supported` | 0.85 | 9 | `b0066-s03` | We performed only a small number of experiments to sele… |

上面第 1 条断言在 `result.json` 里的完整记录（字段未删，只有引文按 160 字符截断）：

```json
{
 "claim_id": "c001",
 "text": "On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature.",
 "source_span": "b0009-s03",
 "section": "Abstract",
 "status": "supported",
 "reason": "verbatim_source_sentence",
 "confidence": 0.85,
 "evidence": {
  "span_id": "b0009-s03",
  "page": 1,
  "section": "Abstract",
  "score": 1.0,
  "lex": 1.0,
  "vec": 0.0,
  "quote": "On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on…"
 },
 "checks": {
  "numbers_missing": [],
  "polarity_same": true,
  "unit_conflicts": [],
  "entity_missing": [],
  "overlap": 1.0,
  "margin": 0.0,
  "verbatim": true,
  "attributed_elsewhere": false
 },
 "explain": [
  "词面重合 1.00",
  "=> supported（verbatim_source_sentence）"
 ]
}
```

要点：`evidence[].page` 是 PDF 真实页码，`span_id`（形如 `b0009-s03`）能在 `spans-*.jsonl` 里唯一定位到句子，`provenance.anchor` 同时带页与块号——复核的人不必重新读全文，照着页号和块号就能回到原文位置。

## 例 2：纯文本输入（Nature Photonics 摘录，单位与数值判定）

```bash
python scripts/run.py --text tests/fixtures/nphoton-default.txt \
    --paper-id 10.1038/nphoton.2010.40 --title "A graphene-based broadband optical modulator" \
    --out out/ --mode extract --max-claims 6
```

| # | 断言（截断） | 判定 | 置信度 | 证据页 | span | 引文（截断） |
|---|---|---|---|---|---|---|
| 1 | After the photocurrent generation mechanism was clarified using… | `supported` | 0.85 | 2 | `b0012-s04` | After the photocurrent generation mechanism was clarifi… |
| 2 | To study the spatially resolved photoresponse we use a set-up c… | `supported` | 0.85 | 4 | `b0025-s01` | To study the spatially resolved photoresponse we use a … |
| 3 | Here, we report a simple vertical-incidence metal–graphene–meta… | `supported` | 0.85 | 1 | `b0002-s07` | Here, we report a simple vertical-incidence metal–graph… |
| 4 | In these measurements, a focused laser beam (He–Ne laser; wavel… | `supported` | 0.85 | 2 | `b0011-s01` | In these measurements, a focused laser beam (He–Ne lase… |
| 5 | The flipping of the photocurrent polarity occurs at a gate bias… | `supported` | 0.85 | 2 | `b0012-s01` | The flipping of the photocurrent polarity occurs at a g… |

该次运行的 `warnings`（原文自带、技能如实记录而不是掩盖）：

```json
[
 "10.1038/nphoton.2010.40 refers to supplementary/figure items 1 times; their content is not parsed",
 "10.1038/nphoton.2010.40: cut references from line 637, text layer (45 entries) (appendix kept)",
 "10.1038/nphoton.2010.40: 4 trailing block(s) marked as back matter (appendix/data samples) - not used for claim extraction"
]
```

## 例 3：证据不足时提问，而不是编造结论（ViT 摘录）

| # | 断言（截断） | 判定 | 置信度 | 证据页 | span | 引文（截断） |
|---|---|---|---|---|---|---|
| 1 | In particular, the best model reaches the accuracy of 88.55% on… | `supported` | 0.85 | None | `b0001-s02` | In particular, the best model reaches the accuracy of 8… |
| 2 | Second, we train our models on random subsets of 9M, 30M, and 9… | `supported` | 0.85 | None | `b0004-s02` | Second, we train our models on random subsets of 9M, 30… |
| 3 | However, the picture changes if the models are trained on large… | `supported` | 0.85 | None | `b0003-s01` | However, the picture changes if the models are trained … |
| 4 | Large Transformer-based models are often pre-trained on Noisy S… | `supported` | 0.85 | None | `b0001-s03` | Large Transformer-based models are often pre-trained on… |
| 5 | The BiT CNNs outperform ViT on ImageNet, but with the larger da… | `supported` | 0.85 | None | `b0004-s01` | The BiT CNNs outperform ViT on ImageNet, but with the l… |

当某条断言在原文里找不到足够证据时，技能把它写成问题而不是判定，`questions.md` 的内容：


```markdown
# 需要人工确认的 2 条

这些问题来自规则触发，不是随机采样。回答后写进 `answers.json`，用 `--answers` 重新运行即可回填：断言判定标 `resolved_by: human`，元数据标来源 `human`。

## 一、论文元数据（1 条）

这些字段没能从正文可靠识别。留空不影响判定结果，只影响溯源链的完整度；但请不要猜：错的作者比没有作者更难发现。

### p1-m01 · arXiv:2010.11929 · 论文元数据缺失

- 问题：这篇论文的作者列表没能从正文可靠识别，请提供。
- 现在识别到：（空）
- 填写格式：按署名顺序，用逗号分隔；不确定的用 ? 标注
- 回填写法：`{"paper_id": "arXiv:2010.11929", "field": "authors", "value": "…"}`

## 二、断言判定（1 条）

### p1（1 条）

| 题号 | 断言 | 当前判定 | 类型 | 问题 |
|---|---|---|---|---|
| p1-q01 | Large Transformer-based models are often pr… | supported | 这句话转述自他人工作 | 这句话是在转述他人工作（et al. / according to）。是否要追… |

### 细节（按优先级前 1 条）

#### p1-q01 · c004 · 这句话转述自他人工作

- 断言：Large Transformer-based models are often pre-trained on Noisy Student (Xie et al., 2020), which is a large EfficientNet trained using semi-supervised learning on ImageNet and JFT300M with the labels removed.
- 当前判定：supported
- 证据：`Large Transformer-based models are often pre-trained on Noisy Student (Xie et al., 2020), which is a large EfficientNet trained using semi-supervised learning o`（b0001-s03）
- 问题：这句话是在转述他人工作（et al. / according to）。是否要追查被引论文，而不是以本文为依据？
- 可选答案：supported / weak_support / insufficient
```

## 怎么重跑

```bash
# 三个例子的输入都在仓库里；PDF 需要自己下载（哈希见例 1）
curl -L -o arXiv-1706.03762.pdf https://arxiv.org/pdf/1706.03762
python scripts/run.py --text arXiv-1706.03762.pdf --paper-id arXiv:1706.03762 --out out/
python scripts/run.py --text tests/fixtures/nphoton-default.txt --paper-id 10.1038/nphoton.2010.40 --out out/
python scripts/run.py --text tests/fixtures/vit-excerpt.txt --paper-id arXiv:2010.11929 --out out/
```

产物：`result.json`（机器读，字段见 `schema/record.schema.json`）、`report.md`（人读复核表）、`nanopubs.jsonld`（四段式）、`spans-*.jsonl`（块与句的锚点）、`questions.md`（待人工确认的问题）。
