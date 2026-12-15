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


## 20 条断言样例集（arXiv:1706.03762，真实运行）

输入为 Transformer 论文 PDF（2215244 字节，SHA-256 `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697`）；命令：

```bash
python scripts/run.py --text arXiv-1706.03762.pdf --paper-id arXiv:1706.03762 \
    --title "Attention Is All You Need" --out out/ --mode extract --max-claims 20
```

| # | 状态 | 页码 | 断言（截断） | 主体 / 关系 / 类型 | 最短证据片段（截断） |
|---|---|---|---|---|---|
| c001 | `supported` | 1 | On the WMT 2014 English-to-French translation task, our model e… | train | On the WMT 2014 English-to-French translation… |
| c002 | `supported` | 8 | On the WMT 2014 English-to-French translation task, our big mod… | On the WMT 2014 English-to-French translation… | On the WMT 2014 English-to-French translation… |
| c003 | `supported` | 1 | Our model achieves 28.4 BLEU on the WMT 2014 Englishto-German t… | Our model / achieves / achieve | Our model achieves 28.4 BLEU on the WMT 2014 … |
| c004 | `supported` | 9 | While single-head attention is 0.9 BLEU worse than the best set… | While single-head attention / is 0.9 / proper… | - |
| c005 | `supported` | 10 | For translation tasks, the Transformer can be trained significa… | For translation tasks, the Transformer / can … | the Transformer can be trained significantly … |
| c006 | `supported` | 9 | We used a vocabulary of 16K tokens for the WSJ only setting and… | We / used / use | - |
| c007 | `supported` | 9 | We performed only a small number of experiments to select the d… | We / performed | We performed only a small number of experimen… |
| c008 | `supported` | 10 | In contrast to RNN sequence-to-sequence models [37], the Transf… | to RNN sequence-to-sequence models [37], the … | the Transformer outperforms the BerkeleyParse… |
| c009 | `supported` | 10 | On both WMT 2014 English-to-German and WMT 2014 English-to-Fren… | On both WMT 2014 English-to-German and WMT 20… | - |
| c010 | `supported` | 7 | For English-French, we used the significantly larger WMT 2014 E… | For English-French, we / used / use | we used the significantly larger WMT 2014 Eng… |
| c011 | `supported` | 2 | Recent work has achieved significant improvements in computatio… | Recent work / has achieved / achieve | Recent work has achieved significant improvem… |
| c012 | `supported` | 2 | In the Transformer this is reduced to a constant number of oper… | In the Transformer this / is reduced / reduce | albeit at the cost of reduced effective resol… |
| c013 | `supported` | 9 | Furthermore, RNN sequence-to-sequence models have not been able… | Furthermore, RNN sequence-to-sequence models … | RNN sequence-to-sequence models have not been… |
| c014 | `supported` | 9 | We also trained it in a semi-supervised setting, using the larg… | use | - |
| c015 | `supported` | 13 | process more difficult process more difficult registration or o… | property | - |
| c016 | `supported` | 1 | Lukasz and Aidan spent countless long days designing various pa… | propose | - |
| c017 | `supported` | 1 | at Google Brain. ‡ Work performed while at Google Research. | at Google Brain. ‡ Work / performed | greatly improving results and massively accel… |
| c018 | `supported` | 2 | also improving model performance in case of the latter. | also / improving | while also improving model performance in cas… |
| c019 | `supported` | 1 | Experiments on two machine translation tasks show these models … | Experiments on two machine translation tasks … | - |
| c020 | `supported` | 2 | The Transformer allows for significantly more parallelization a… | The Transformer / allows | - |

完整 20 条（含 checks、confidence_basis、atoms、evidence 全文）在 `result.json` 的 `papers[0].claims`。本样例用于展示字段与粒度，不是平台正式案例结果。
