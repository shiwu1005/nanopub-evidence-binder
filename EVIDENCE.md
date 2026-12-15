# 证据索引：评分维度 → 可核对的材料

这份文件只有一个作用：让评审不必通读全部文档，就能按题面的评分维度逐项找到证据，并且每条证据都能用仓库里的命令重跑。

## 1. 实际效果（40 分）

| 评分点 | 证据 | 怎么核对 |
|---|---|---|
| 任务完成度 15 | [EXAMPLES.md](./EXAMPLES.md) 三例（真实 PDF / 纯文本 / 证据不足） | 按文档里的命令重跑，比对 `result.json` |
| 结果正确性 15 | 72 条人工标注：TP 33 / FP 0 / FN 1 / TN 38，P=1.000 R=0.971 Acc=0.986；另做 20 条独立上下文模型盲评：与系统判定 20/20 一致、与 gold 19/20（唯一分歧 A12 见 RULES §2.22） | `python tests/evaluate.py`；盲评非人工，原始件见 `BLIND-REVIEW.json` |
| 结果完整性 5 | 每条断言带 `claim_id`/`status`/`confidence`/`confidence_basis`/`evidence[]`（含 `minimal_span`）/`atoms`/`subject`-`relation`-`object`/`checks`/`explain`；顶层有 `answers`/`qa_answers`/`sources`/`uncertainty`/`status_reason`/`change_records`/`contract_completeness`；`output_contract`（含嵌套 JSON Schema）字段同时写顶层和 `outputs`，缺项进 `agent_guidance`；字段契约见 `schema/record.schema.json` | `python tests/platform_contract.py` |
| 结果可核验性 5 | 证据带 `page` + `span_id` + `quote` + 最短充分片段 `minimal_span`（逐字子串）；`provenance.anchor` 同步记录页与块号；导出四段式 | [EXAMPLES.md](./EXAMPLES.md) 例 1 |

`tests/evaluate.py` 的合计行原文：`TOTAL n=72  tp=33 fp=0 fn=1 tn=38  precision=1.00 recall=0.97 acc=0.986`；置信区间：`95% Wilson: precision [0.90, 1.00]  recall [0.85, 0.99]`。

## 2. 使用增益（25 分）

同一读取器、同一组 72 条标注，**只用词面重合**（等于“不加载技能、直接看原文猜支持关系”）与**加载本技能**的对照。两者命令都在仓库里，一条命令复现：

| 口径 | 精确率 | 召回率 | 准确率 |
|---|---|---|---|
| 无方法基线（词面重合 ≥0.50 即判支持，`python scripts/baseline.py`） | 0.485 | 0.971 | 0.500 |
| 本技能七项检查（`python tests/evaluate.py`） | 1.000 | 0.971 | 0.986 |
| 差 | +0.515 | +0.000 | +0.486 |

基线召回与完整方法相同（都是 0.971），差别全在**精确率**：基线把 38 条“证据不足/与原文冲突”的断言全部判成支持，完整方法一条都没误判。这正是“加载技能后质量是否变好”的直接答案。

bench 级结构对照（`python scripts/baseline.py --bench <目录>`，详见 `BENCH.md`）：同一读取器、同一 6 篇 PDF，句子基线的篇均断言长度 216.4 → 本技能 186.7、近重复 1 → 0、带 `minimal_span` 0 → 71、带主体/关系/类型 0 → 120（SVO 三字段齐全 97）、带 `checks`/`confidence_basis` 0 → 120。**这是句子基线，不是平台的基础 Agent 对照**；平台对照由平台在固定案例上生成。

效率侧：72 条断言全流程 <1 秒，纯标准库、无模型调用（`python tests/evaluate.py` 末尾会打印耗时）；同一输入重复运行结果一致（`python tests/repeatability.py`）。

## 3. 创新增益（15 分）

七项检查逐项关掉后在 72 条标注上的变化（`python tests/ablation.py`）：

| 关掉的检查 | 精确率变化 | 召回率变化 | 准确率变化 |
|---|---|---|---|

| `no_numeric` | -0.302 | -0.089 | -0.222 |

| `no_unit_conversion` | -0.100 | -0.177 | -0.125 |

| `no_entity` | -0.132 | +0.000 | -0.069 |

| `no_clause` | -0.083 | +0.000 | -0.042 |

| `no_polarity` | -0.057 | +0.000 | -0.028 |

| `no_condition` | +0.000 | +0.000 | +0.000 |


说明与边界：

- 数值、单位、极性、实体、条件五项判定都是**规则**，同一输入必得同一判定，不依赖模型采样；`tests/mutation.py` 用 110 条数字变异 / 108 条否定 / 8 条单位 / 17 条对象替换（2026-12-15 运行）验证判定会跟着变；数字检出 108/110（0.982），其余三项 1.00。
- 保守面：`tests/robustness.py` 里 2 条改写对象或超出原文范围的反向用例必须判 `weak`；16 组“第一二名分差 <0.02”的近似候选，交换后判定翻转 0 次。
- 已知边界：不做跨论文推理、不解析图表内部数据、扫描版无文本层只给“无法判断 + 待人工”、标题与正文粘在同一行的个别情况仍可能被抽成断言。这些都写在 `RULES.md` 的失效模式一节，没有藏。

## 4. 可靠体验（10 分）

| 异常形态 | 技能行为 | 验证脚本 |
|---|---|---|
| 扫描版 / 无文本层 | 判 `insufficient` 并写明“无可抽取文本层”，不编造 | `tests/case_adapter.py`、`tests/degenerate.py` |
| 输入缺字段 / 坏 JSON / 空目录 | 不崩，`errors[]` 记录原因，其余材料继续处理 | `tests/case_adapter.py`、`tests/platform_contract.py` |
| 证据落在表格/图注 | 表格窗口单独处理，置信度上限 0.55 | `tests/mutation.py`、`RULES.md` 5.47 |
| 断言找不到支撑 | 判 `insufficient`，写入 `questions.md` 供人工确认 | [EXAMPLES.md](./EXAMPLES.md) 例 3 |
| 断言与证据冲突 | 报 `contradicted` 并给出冲突的数字/单位 | `tests/mutation.py`、`tests/smoke.py`（units_checks） |
| 重复运行 | 同一输入两次运行结果逐字节一致（时间戳除外） | `tests/repeatability.py` |
| 长文与多论文 | 单篇 6 万字、多论文一次输入都能出独立结果 | `tests/case_multi.py` |
| 未知输出契约 / 翻译 / 嵌套字段 | 契约字段逐项填，未知项写 `_not_produced`；翻译由执行模型生成并写 `translation_review`，脚本复核目标语言/占位符；`--agent-fields` overlay 后重跑并保留 `case_id`；没有假翻译 | `tests/platform_contract.py`（official_shape / overlay / translation_review_required） |
| 非 PDF 材料 / task.md 问题 | pptx/xlsx/html 用标准库读；task.md 问题/契约进入清单但不被当论文 | `tests/platform_contract.py`（material_formats / task_md_questions_only） |
| 问答候选排序 | 英文词 + 中文 2-gram 的本地 TF-IDF 余弦参与非数量型问题重排；数量型保留数字覆盖排序；`checks.qa_vector_mode=local-tfidf` | `tests/smoke.py`、`tests/cjk.py` |
| 证据范围 | `evidence_scope` 页码/章节实际过滤 span；`scope_reports` 记录 applied/kept/warning；`whole paper` 不过滤 | `tests/smoke.py` 的范围过滤检查、`tests/platform_contract.py` |

真论文跑测（`BENCH.md`）：6 篇 bench（120 条断言、120 条带页锚点、全部 `status=complete`、单篇 1.6–3.0 秒）＋ 3 篇留出集（BERT/ResNet/BatchNorm 各 20 条，标题与作者正确）；跨单栏/双栏、跨学科，同一套规则跑下来没有特例分支。

自检合计：`python tests/run_all.py` → **17/17 通过**；本文件所有数字都由上述脚本当场产出。

## 5. 生态贡献（10 分）

| 可复用材料 | 文件 |
|---|---|
| 用法与接口 | `SKILL.md`（何时用、怎么调、输入输出、失败处理，含完整「字段字典」表） |
| 抽取与判定规则 | `RULES.md`（阈值、七项检查、受控词表、失效模式） |
| 覆盖状态 | `RULES.md` 附录（74 种论文形态 × 覆盖/部分/未覆盖；原 `COVERAGE.md` 已并入） |
| 字段契约 | `schema/record.schema.json` |
| 受控词表 | `scripts/lexicon.json` |
| 标注数据 | `tests/gold.json`（7 组 72 条，可直接复用做评测） |
| 离线材料 | `tests/fixtures/`（5 篇公开论文摘录） |
| 示例输出 | `EXAMPLES.md`（三例 + 20 条断言样例集，每行带页码/最短片段/主体-关系-类型） |

GitHub：<https://github.com/shiwu1005/nanopub-evidence-binder>（MIT，未登录即可读）。公开仓库当前标签为 `v2.5`，
`main` 当前为 `b59828f`；本轮契约/输入健壮性改动在本地工作区，尚未推送，当前提交包取自工作区。
