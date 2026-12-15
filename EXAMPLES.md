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
| 用时 | 1.01 s |
| 断言 | 5 |

| # | 断言（截断） | 判定 | 置信 | 页码 | span | 最小片段（截断） |
|---|---|---|---|---|---|---|
| c001 | On the WMT 2014 English-to-French translation task,… | `supported` | 0.85 | 1 | `b0009-s03` | On the WMT 2014 English-to-French trans… |
| c002 | On the WMT 2014 English-to-French translation task,… | `supported` | 0.85 | 8 | `b0056-s02` | On the WMT 2014 English-to-French trans… |
| c003 | Our model achieves 28.4 BLEU on the WMT 2014 Englis… | `supported` | 0.85 | 1 | `b0009-s02` | Our model achieves 28.4 BLEU on the WMT… |
| c004 | While single-head attention is 0.9 BLEU worse than … | `supported` | 0.85 | 9 | `b0064-s02` | - |
| c005 | For translation tasks, the Transformer can be train… | `supported` | 0.85 | 10 | `b0069-s01` | the Transformer can be trained signific… |

第 1 条断言的 `result.json` 记录（字段未删）：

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
  "attributed_elsewhere": false,
  "too_broad": []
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
| c001 | Here, we report a simple vertical-incidence metal–g… | `supported` | 0.85 | 1 | `b0002-s07` | Here, we report a simple vertical-incid… |
| c002 | The flipping of the photocurrent polarity occurs at… | `supported` | 0.85 | 2 | `b0012-s01` | - |
| c003 | To study the spatially resolved photoresponse we us… | `supported` | 0.85 | 4 | `b0025-s01` | - |
| c004 | A maximum external photoresponsivity of 6.1 mA W21 … | `supported` | 0.85 | 1 | `b0002-s03` | - |
| c005 | The frequency response (scattering parameter S21) w… | `supported` | 0.85 | 4 | `b0025-s05` | - |
| c006 | Recent photocurrent generation experiments in graph… | `supported` | 0.85 | 1 | `b0002-s06` | - |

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
| c001 | In particular, the best model reaches the accuracy … | `supported` | 0.85 | None | `b0001-s02` | the best model reaches the accuracy of … |
| c002 | Second, we train our models on random subsets of 9M… | `supported` | 0.85 | None | `b0004-s02` | we train our models on random subsets o… |
| c003 | However, the picture changes if the models are trai… | `supported` | 0.85 | None | `b0003-s01` | the picture changes if the models are t… |
| c004 | The BiT CNNs outperform ViT on ImageNet, but with t… | `supported` | 0.85 | None | `b0004-s01` | The BiT CNNs outperform ViT on ImageNet… |
| c005 | Hybrids improve upon pure Transformers for smaller … | `supported` | 0.85 | None | `b0004-s01` | Hybrids improve upon pure Transformers … |

`questions.md` 内容：

```markdown
# 需要人工确认的 1 条

这些问题来自规则触发，不是随机采样。回答后写进 `answers.json`，用 `--answers` 重新运行即可回填：断言判定标 `resolved_by: human`，元数据标来源 `human`。

## 一、论文元数据（1 条）

这些字段没能从正文可靠识别。留空不影响判定结果，只影响溯源链的完整度；但请不要猜：错的作者比没有作者更难发现。

### p1-m01 · arXiv:2010.11929 · 论文元数据缺失

- 问题：这篇论文的标题没能从正文可靠识别，请提供。
- 现在识别到：（空）
- 填写格式：从首页抄一行完整标题
- 回填写法：`{"paper_id": "arXiv:2010.11929", "field": "title", "value": "…"}`
```

## 怎么重跑

```bash
curl -L -o arXiv-1706.03762.pdf https://arxiv.org/pdf/1706.03762
python scripts/run.py --text arXiv-1706.03762.pdf --paper-id arXiv:1706.03762 --out out/
python scripts/run.py --text tests/fixtures/nphoton-default.txt --paper-id 10.1038/nphoton.2010.40 --out out/
python scripts/run.py --text tests/fixtures/vit-excerpt.txt --paper-id arXiv:2010.11929 --out out/
```

产物：`result.json`（含 `answers`/`atoms`/`evidence[].minimal_span`）、`report.md`（带页码与最小片段）、`nanopubs.jsonld`（四段式）、`spans-*.jsonl`（块与句锚点）、`questions.md`。


## 20 条断言样例集（arXiv:1706.03762，真实运行）

输入为 Transformer 论文 PDF（2215244 字节，SHA-256 `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697`）；命令：

```bash
python scripts/run.py --text arXiv-1706.03762.pdf --paper-id arXiv:1706.03762 \
    --title "Attention Is All You Need" --out out/ --mode extract --max-claims 20
```

| # | 状态 | 页码 | 断言（截断） | 主体 / 关系 / 类型 | 最短证据片段（截断） |
|---|---|---|---|---|---|
| c001 | `supported` | 1 | On the WMT 2014 English-to-French translation tas… | train | On the WMT 2014 English-to-French transla… |
| c002 | `supported` | 8 | On the WMT 2014 English-to-French translation tas… | On the WMT 2014 English-to-French translati… | On the WMT 2014 English-to-French transla… |
| c003 | `supported` | 1 | Our model achieves 28.4 BLEU on the WMT 2014 Engl… | Our model / achieves / achieve | Our model achieves 28.4 BLEU on the WMT 2… |
| c004 | `supported` | 9 | While single-head attention is 0.9 BLEU worse tha… | While single-head attention / is 0.9 / prop… | - |
| c005 | `supported` | 10 | For translation tasks, the Transformer can be tra… | For translation tasks, the Transformer / ca… | the Transformer can be trained significan… |
| c006 | `supported` | 9 | We used a vocabulary of 16K tokens for the WSJ on… | We / used / use | - |
| c007 | `supported` | 9 | We performed only a small number of experiments t… | We / performed | We performed only a small number of exper… |
| c008 | `supported` | 10 | In contrast to RNN sequence-to-sequence models [3… | to RNN sequence-to-sequence models [37], th… | the Transformer outperforms the BerkeleyP… |
| c009 | `supported` | 10 | On both WMT 2014 English-to-German and WMT 2014 E… | On both WMT 2014 English-to-German and WMT … | - |
| c010 | `supported` | 7 | For English-French, we used the significantly lar… | For English-French, we / used / use | we used the significantly larger WMT 2014… |
| c011 | `supported` | 2 | Recent work has achieved significant improvements… | Recent work / has achieved / achieve | Recent work has achieved significant impr… |
| c012 | `supported` | 2 | In the Transformer this is reduced to a constant … | In the Transformer this / is reduced / redu… | albeit at the cost of reduced effective r… |
| c013 | `supported` | 9 | Furthermore, RNN sequence-to-sequence models have… | Furthermore, RNN sequence-to-sequence model… | RNN sequence-to-sequence models have not … |
| c014 | `supported` | 9 | We also trained it in a semi-supervised setting, … | use | - |
| c015 | `supported` | 1 | Experiments on two machine translation tasks show… | Experiments on two machine translation task… | - |
| c016 | `supported` | 2 | The Transformer allows for significantly more par… | The Transformer / allows | - |
| c017 | `supported` | 8 | This hurts perplexity, as the model learns to be … | This hurts perplexity, as the model learns … | as the model learns to be more unsure, bu… |
| c018 | `supported` | 8 | For the base models, we used a single model obtai… | For the base models, we / used / use | For the base models, we used a single mod… |
| c019 | `supported` | 8 | We estimate the number of floating point operatio… | We estimate the number of floating point op… | the number of GPUs used, and an estimate … |
| c020 | `supported` | 9 | We further observe in rows (C) and (D) that, as e… | We further observe in rows (C) and (D) that… | bigger models are better, and dropout is … |

完整 20 条（含 checks、confidence_basis、atoms、evidence 全文）在 `result.json` 的 `papers[0].claims`。本样例用于展示字段与粒度，不是平台正式案例结果。
