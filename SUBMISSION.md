# SUBMISSION

## 公开仓库（提交的作品链接）

**<https://github.com/shiwu1005/nanopub-evidence-binder>**

- 仓库根目录就是本作品根目录（`SKILL.md`、`RULES.md`、`scripts/`、`tests/`、`schema/` 全部在根下），
  无需再进子目录；第一行链接同时写在根目录 `GITHUB_URL.txt`。
- 公开可见、无需登录：2026-12-13 用未登录会话核对过仓库页返回 200（不是私有库）。
- 许可 MIT；最新标签 `v2.5`；提交包取自 `main` 的最新提交（`v2.5` 之后的提交尚未推送、未打新标签）；完整 git 历史在 `main`。
- 克隆：`git clone https://github.com/shiwu1005/nanopub-evidence-binder.git`

## 好任务：断言级的证据绑定，而不是又一份摘要

科研阅读的常见产物是摘要、笔记、问答，它们共同的弱点是：读者无法判断哪一句有原文支撑、支撑到哪一段。
把论文结论拆成可判真假的断言，为每条断言绑定最小证据片段与锚点，才能让下游程序与审稿人逐条复核。
本作品针对的是这条链路上的三个具体失败：断言粒度过粗（整段塞进一个字段）、证据片段过大（整节当引文）、
来源不可回溯（给了论文名却指不到段落）。

## 好作品：两种模式、一套结构

`nanopub-evidence-binder` 把论文切成带锚点的块与句组，再做两件事：

- `extract`：从论文自身抽断言，证据绑定到断言原句，导出 assertion / provenance / pubinfo / evidence 四段式，
  用于生成可机器读取的 Nanopublication；
- `assign`：给定外部断言（摘要、审稿意见、转述），在正文中检索最小证据片段并判定
  `supported / weak_support / numeric_mismatch / unit_mismatch / entity_mismatch / direction_conflict / polarity_conflict / insufficient`。

对象族：`scripts/lexicon.json` 收录材料、器件、架构、数据集、任务、指标、语言七族互斥词，
断言用 A 族某词而引文只出现同族 B 词时判冲突；词典可增补，缺失时该检查自动失效。

判定不只看相似度：测量型数字与**单位**必须一致，型号/缩写必须出现在引文中，比较方向不能相反，
否定极性必须一致，覆盖率不足则降级为弱支持；找不到证据时状态为 `insufficient`，不编造锚点。
判定所依据的数字、型号、方向、否定词都带字符偏移写进 `claim_marks` / `evidence.marks`，
`evidence.marked` 给出加粗版本，复核者不必回原文比对。检索为 0.6 向量 + 0.4 词面的混合打分，
无第三方依赖，配置 `EMBED_API_BASE` 后自动切换到 embedding，并在结果里标注所用方式。

断言粒度：一句话里用 `;` 或 `, whereas/while/and/but` 连接、且两侧各自带主语与谓语时拆成多条断言，
每条仍逐字取自原文；任一侧不自足就保持整句，避免拆出无法判断的碎片。六篇基准 120 条断言中，
13 条带 `atoms` 视图（共 26 段）；74 条仍含 and/while/but/whereas（多为共享主语或列举，按规则不拆）。
这一取舍写在 `RULES.md` §5.7/§2.6。

表格：对数字密度 ≥18% 的块额外切 14 词数字窗口，检索时对"包含断言全部测量型数字"的片段加权，
使表格行可检索、可引用。局限是窗口内没有列名，列对齐未做。

来源链路：`paper.meta` 记录 id / 标题 / 作者 / 年份 / DOI / 版本，写进 `nanopubs.jsonld` 的
`provenance.citation`。元数据要么来自案例字段，要么从首页推断（DOI 正则、arXiv 编号给年份与版本、
作者按邮箱本地名匹配），抽不到的写 `null` 并列入 `missing`，不按论文名猜。

语言：中英文都支持。中文按字计断言长度（20 字）、不套用英文的短词比例过滤，谓词表与数值同现判断各有中文规则；
`tests/cjk.py` 用自造中文摘要做回归（句切、抽取、单位与数值判定）。单篇 753 句组的论文（GPT-3 全文）处理约 1 秒。

拿不准就问人：七类触发（分句错配、条件缺失、表格无列名、同族对象、分数不足、候选同分、转述他人），
产出 `questions.md`，人工回答后 `--answers` 回填，标 `resolved_by: human` 并保留 `auto_status`；不自动消解。

章节归属：用 bbox 确认过的标题按块顺序回填（标题常被并进上一段或写成小型大写），
伪标题（邮编行、公式标签、坐标轴刻度）在分块阶段就被挡掉；抽取时会过滤文献条目样句子。

来源元数据：标题取首页字号最大的行（支持两行标题），作者名去掉星号/剑号/上标数字，一行多作者的版式按行推进（ViT 12/12、MACE 4/4）；
`/input/task.md` 一律不当论文，避免题面被抽成断言。

表格：按 bbox 行关系判断"标签与数值是否同一行"，同行才抬到弱支持并进人工复核；
合并表头（一列覆盖两列）无法还原，`ViT-H/14` 与 `632M` 仍判 `insufficient`——这条假阴性没有修掉。

平台实跑（玻尔云沙箱，Ubuntu 22.04 / Python 3.10.6 / numpy 1.24.2 / 2 vCPU / 4 GB）：
两篇 PDF、40 条断言、1.26 秒；238/238 与 246/246 个 span 带页码；输入目录只读。
一条 `--corpus` 命令可把一批论文放在一起看（支撑率汇总，或"断言 × 论文"矩阵）。
容器默认没有 `pdftotext`：缺它时自动落到内置解析器（解压缩流、按字距补空格，
对 pdftotext 的词级 F1 为 0.906），在 MACE 上抽出同样的 5 条判定；内置层按 `/Type /Page` 页树取页码，不是 null（见 `RULES.md` §5.36），但对部分 PDF 会被质量门拒用（解出字符里字母不足，直接报 `text_unavailable`）。
两层都不可用时 `result.json` 写 `errors`、`report.md` 顶部说明原因，不再静默产出 0 篇论文。注意这是通用云沙箱，不是赛道隐藏用例的运行环境。

版面结构：PDF 输入先按纯文本挑疑似标题行，再只对相关页跑 `pdftotext -bbox` 量字号与行前空白确认；
ICLR 模板 12 个章节标题全部正确（含同号加粗、只能靠行前空白区分的那类），
确认到 References 即截断文献区并保留附录（ViT：块 131→124、单元 305→240）。

文本归一：断行连字符合并（`photo-\ndetector`）、连字符合成（`ﬁ→fi`）、文末文献区截断；
带数值的实验条件（`at 2 V bias`）必须在引文句里可查，否则降级；
`X et al.` 这类转述打 `attributed` 标记而不判冲突。

多论文：一个案例里可以有多篇论文，每篇可带自己的 `claims`（只核这一篇），顶层 `claims` 对所有论文生效；
每篇独立产出结果，`nanopubs.jsonld` 的 `@id` 形如 `urn:nanopub:<case>:<paper>:<claim>`，同篇重复出现会自动加后缀。

输入适配：`--input /input` 在没有 `case.json` 时扫描目录里的 PDF/TXT/MD/DOCX（docx 用标准库解 zip，不装依赖）；`case.json` 字段名容错
（`text/content/body`、`path/file/pdf`、`papers/documents/files`），断言放在 `claims/assertions/questions`
下自动切到 assign 模式；坏 JSON 与空目录都只记 `warnings` 并产出可读结果，不报错退出。

交付物：`SKILL.md`、`RULES.md`（规则、阈值、失效模式）、`schema/record.schema.json`、
`scripts/` 下 11 个脚本（切分、检索、判定、输入适配、单位、字体、表格、内置 PDF 兜底、提问回填、运行入口、阈值校准）
加一份对象族词表 `lexicon.json`、`tests/` 下 17 个自检脚本与 7 组标注（72 条）、5 份论文文本夹具。

## 好效果：七组 72 条人工断言

**先看最直接的一条对照**（两条命令都能重跑，数字当场产出）：

| 口径 | 精确率 | 召回率 | 准确率 |
|---|---|---|---|
| 无方法基线：只按词面重合 ≥0.50 判支持（`python scripts/baseline.py`，等于"不加载技能"） | 0.485 | 0.971 | 0.500 |
| 本技能：七项检查（`python tests/evaluate.py`） | **1.000** | 0.971 | **0.986** |
| 差 | **+0.515** | +0.000 | **+0.486** |

召回一样，差别全在精确率——基线把 38 条"证据不足 / 与原文冲突"的断言全部判成支持，本技能一条都没误判。
逐项关掉七项检查的消融（`python tests/ablation.py`）：`no_numeric` 精确率 −0.302、`no_unit_conversion` −0.100、
`no_entity` −0.132、`no_clause` −0.083、`no_polarity` −0.057，说明每项检查都在承重。

三例实际输出（真实 PDF 页码、纯文本、证据不足）见 [EXAMPLES.md](./EXAMPLES.md)；
评分维度到证据的对照表见 [EVIDENCE.md](./EVIDENCE.md)。

| 论文 | 断言 | 结果 |
|---|---|---|
| arXiv:1706.03762（纯文本） | 10（5 真 5 假） | 真 5/5 支持；假 5/5 拦住（数值、弱支持、型号、方向） |
| Nature Photonics 10.1038/nphoton.2010.40（双栏 PDF） | 8（4 真 4 假） | 真 4/4 支持；假 4/4 拦住（单位、数值；材料列举条在加入"只在列举中出现就降级"后拦下） |
| arXiv:2005.14165 GPT-3（留出集） | 6（3 真 3 假） | 真 3/3 支持；假 3/3 拦住（表格行里的 `96 layers` 判弱支持，方向正确） |
| Nature Photonics 第二组（独立标注） | 10（5 真 5 假） | 真 5/5 支持；假 5/5 拦住（单位、数值×2、因果反转、数值） |
| Nature Photonics 单位换算 12 条 | 12（6 真 6 假） | 真 6/6 支持（换等价单位写法不被误判）；假 6/6 拦住 |
| ViT arXiv:2010.11929（外部论文） | 16（7 真 9 假） | 真 6/7 支持（`ViT-H/14 has 632M parameters` 判 `insufficient`，即唯一假阴性）；假 9/9 拦住 |
| MACE arXiv:2206.07697（化学/材料） | 10（4 真 6 假） | 真 4/4 支持、假 6/6 拦住；暴露时间单位词形、驼峰实体、增减动词、短段丢弃四个缺陷，修后补入 |

合并 72 条：precision 1.00、recall 0.97、准确率 0.986（TP 33 / FP 0 / FN 1 / TN 38），
可用 `python tests/evaluate.py` 复现。

两点必须说明：

- 单位、型号、方向、列举四项检查是在看到前两篇的失败之后加的，前两篇属于**同批样本内测**，数字偏乐观；
  GPT-3 与第二组光子学断言是独立样本，但 `lex_min=0.40` 是在包含它们的 34 条上扫出来的，属于事后选择。
- 唯一假阴性来自表格：`ViT-H/14 has 632M parameters` 里的 `632M` 只写在表格行里，表头用 `ViT-H/14`、
  表体用 `ViT-Huge`，合并表头跨两列，最高只能判 `insufficient`。另一条同源问题是 GPT-3 的 `96 layers`：
  它是假断言，被正确判为弱支持（未误报成数值冲突）。
  原先唯一假阳性来自"材料被当作另一材料列举"（引文里 SOI 是作为另一类平台提到），
加入"只在列举中出现就降级"的检查后已被拦下，现在没有假阳性。这两条都写进了 `RULES.md`。

**版面转换**：`pdftotext -layout` 在这篇双栏论文上产生跨栏拼接（`...occurs at a ments, a focused laser beam...`），
默认模式明显更好，已写进 `SKILL.md`。字体层失真（`s⁻¹`→`s21`、`μ`→`m`、`=`→`¼`）会让数字一致检查通过
但物理量错，因此输出必须保留 quote。

**变异测试**（`tests/mutation.py`）：拿论文自身断言制造四类错误，测各类检出率——
数字 108/110（0.982，2 条在 nphoton 漏检）、单位 8/8（1.00）、否定 108/108（1.00）、对象替换 17/17（1.00）。
对象替换首版只有 0.17，加入对照词典后提到 0.72，剩余漏检是替换到词典未收录的对象上。

**重复性**：同一输入连跑 3 次，`result.json` 去掉时间戳后的内容哈希一致
（`extract-arxiv` 案例 `328e9c849e123c98`；PDF + 外部断言案例 `assign-pdf` `a993c69e068c468e`，
Windows 10 / Python 3.10 / pdftotext / `NANOPUB_PDF=<QLoRA 2305.14314.pdf>`，2026-12-15 复跑确认）。
**哈希绑定到具体提交**：改一处判定或切分就会变，所以这里同时给出 PDF 文件名；仓库不含 PDF，换一篇论文哈希就不同。
两条案例都要一份论文 PDF（仓库不放 PDF：提交包只收文本），用 `NANOPUB_PDF=<路径>` 或把 PDF
放进 `tests/fixtures/` 即可复现；缺 PDF 时该案例跳过，原因写进输出。
**报告里带 `extractor` 字段说明实际用了哪一层**——poppler 与内置解析器（`NANOPUB_PDF_LAYER=builtin`）
的哈希不同，引用哈希时必须连层一起说。
本技能不调用模型，没有随机项，这是设计结果，不是调出来的。

**尚未完成、不能声称的**：与基础 Agent 的同案例对照（平台会做）、三个官方固定案例上的运行、
表格列对齐、断言粒度的全面原子化（仍以整句为主）。以上数字来自本地自测，不构成评测成绩。
另附 `BLIND-REVIEW.json`：20 条独立上下文模型盲评（与系统判定 20/20 一致、与 gold 19/20）；
这是模型复核，不是人工标注。

## 最小调用示例

```bash
# 平台式：读 /input（有 case.json 用它，没有就扫 PDF/TXT），写 /app/output
python scripts/run.py --input /input --out /app/output
```

示意输出（**示例**，取自同批本地运行的 `report.md`，非平台运行结果；同样的表已放进 `README.md`）：

```json
{"papers": 1, "claims": 8, "elapsed_s": 0.3}
```

`result.json` 里每条断言形如：

```json
{"claim_id": "c005", "text": "The detector achieves an external responsivity of 6.1 A/W.",
 "status": "unit_mismatch", "reason": "unit_differs:6.1A/W≠mA/W", "confidence": 0.62,
 "evidence": [{"span_id": "b0002-s07", "quote": "...external responsivity of 6.1 mA W21...",
               "marked": "...**6.1 mA W21**...", "page": 3}],
 "checks": {"numbers_missing": [], "unit_conflicts": ["6.1A/W≠mA/W"]}}
```

## 已知缺口（未完）

1. 表格列对齐：数字窗口能取到表格行，但窗口里没有列名，`96 layers` 这类断言最高只能到弱支持；
2. 主语绑定：断言的主语与引文列举的对象不同时（SOI 作为另一类平台）判不出冲突；
3. 官方固定案例上的实跑：输入适配已就绪，仍未在平台给的 3 个案例上跑过（本地只用模拟的 `case.json` 验过契约）。
4. 公开仓库已建并推送（`main` 已包含本轮提交；见文首链接与 `GITHUB_URL.txt`）；仓库内 51 个文件（提交包 50 个，另有 `.gitignore` 不入包）。
5. 断言粒度：以句子为单位，复合句视自足程度拆分（`atoms` 视图 13/120）；不做跨句推理。

## 提交包的形式约束（平台预检口径）

平台预检按文件类型收包，实测**拒收 `.jsonl` 与 `.gitignore`**（返回 "unsupported Skill resource"），
其余 `.md` / `.py` / `.json` / `.txt` 通过。因此：

- 7 组标注数据用 `.json`（对象数组）而不是 `.jsonl`；读取端 `segments.load_rows` 两种都吃，
  运行产物里的 `spans-*.jsonl` 不受影响（那是输出，不随包提交）；
- `.gitignore` 只留在仓库里，不进提交包；
- 提交包 = 仓库 `main` 除 `.gitignore` 外的 **50 个文件**，单个 ≤500KB、合计约 0.9MB（题面限 50 个 / 2MB）。

## 打包前自检（给复核的人）

```bash
python tests/run_all.py      # 17/17
rm -f tests/evaluation.json tests/mutation.json   # 自检产物，已 gitignore，勿随包提交
find . -type f -not -path './.git/*' -not -path '*/__pycache__/*' -not -name '.gitignore' | wc -l   # 应为 50
```


## 版本与维护

- **版本**：公开仓库 `main` 已包含本次提交（精确哈希随提交回执记录）；最新标签仍为 `v2.5`，
  GitHub 链接与提交包一致。
- **环境**：Python 3.8+、只用标准库；PDF 需要 poppler 的 `pdftotext`（缺失时自动降级到内置解析器，
  并在 `papers[].paper.meta.text_extractor` 写明）；不调用模型，无随机项。
- **改规则之后**：更新 `RULES.md` 的标定记录 → `python tests/run_all.py`（17/17）→ 核对包约束
  （≤50 文件、单个 ≤500KB、合计 ≤2MB、只含 `.md/.py/.json/.txt/.sh`、无 `.jsonl`/`.gitignore`）
  → 重建 zip 并记录 SHA-256，再决定是否提交（提交需逐次确认）。
- **复现**：bench / 留出集的 PDF 不入库，按 `BENCH.md` 里的 SHA-256 下载；示例与 20 条样例的复跑命令在
  `EXAMPLES.md`，bench 与句子基线在 `BENCH.md`。
- **反馈与维护**：GitHub 仓库链接（`GITHUB_URL.txt`）的 Issues；改动以 git 历史与 `RULES.md` 标定记录为准。
- **限制**：见 `RULES.md` 失效模式与上面「已知缺口」；`tests/evaluate.py` 的 72 条为自标自测，
  不等于平台评测分数。
- **包约束**：≤50 个文本文件、单个 ≤500KB、合计 ≤2MB、无符号链接；`.gitignore` 与 `.jsonl` 不入包。
