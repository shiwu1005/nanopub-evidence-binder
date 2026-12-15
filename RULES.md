# 判定规则与阈值

## 1. 结构：块 → 句组

- **块（block）**：按空行切分的段落级单元，保留章节名；有分页符时记录页码。
- **句组（span）**：块内 1–3 句、≤420 字符。检索与引证都在 span 上做，
  目的是让“最小证据片段”真的是片段，而不是整段。

锚点纪律：输入没有分页符时不写页码，`anchor_kind="block"`。宁可少一个字段，不推算页码。

## 2. 断言候选

一句话成为候选需同时满足：

1. 长度 45–480 字符；
2. 含断言性动词（is/are/show/achieve/improve/reduce/require/train… 或中文 达到/表明/提高/降低/优于）；
3. 不是图表标题、公式行、表格行（`|` ≥3、含 `=`、形如 `9Table 4`）；
4. 符号占比 ≤5%、数字占比 ≤18%、短词占比 ≤45%（过滤公式碎片和表头）。

优先级加分：测量型数字个数、比较/因果连接词、结果类章节；引言与背景类章节减分。
另有一条 2026-12-14 加的偏好：带指标/结果动词（accuracy、BLEU、top-1、achiev*、outperform* …）的句子 +0.5，
堆引文的句子（`et al.`、`(2018)` 这类）按出现次数每次 −0.4。六篇真论文跑测里，含指标断言的选取从 8/120 提到 18/120，
带引文的从 46/120 降到 24/120。小节标题也做字距合并（`C ONCLUSION` → `Conclusion`）。

## 3. 判定

### extract 模式（断言取自论文）

| 条件 | 状态 |
|---|---|
| 断言中的测量型数字均出现在原句 | `supported`（理由 `verbatim_source_sentence`） |
| 有数字不在原句 | `numeric_mismatch` |
| 断言不是该 span 的逐字子串 | `weak_support` |

此模式的“支持”只表示逐字落地，不表示结论正确。要与原文对照时请看证据引用。

### assign 模式（断言来自外部）

设 top1 分 `s1`、覆盖率 `lex`：

| 条件（按顺序） | 状态 |
|---|---|
| `s1 < tau_low` | `insufficient` |
| 测量型数字不在引文中 | `numeric_mismatch` |
| 同一数值的单位不同（例外见下） | `unit_mismatch` |
| 断言里的型号/缩写未出现在引文中 | `entity_mismatch` |
| 比较方向相反 | `direction_conflict` |
| 否定极性不同且 `lex ≥ 0.5` | `polarity_conflict` |
| `s1 ≥ tau_high` 且 `lex ≥ lex_min`（0.40） | `supported` |
| 其余 | `weak_support` |

**复合句拆分**：一句里用 `;` 或 `, whereas/while/and/but` 连接、且每一部分都自带主语与谓语时，
拆成多条断言（每条仍逐字来自原文）；任一部分不自足（缺主语、缺谓语、短于 35 字符）就保持整句，
避免拆出 `41.8 after ensembling` 这类没有主语的碎片。

**测量型数字**：小数、百分数、带单位的量、≥20 的整数。引用编号 `[13]`、公式序号、指数不参与比较。

**单位换算**：数字带单位时先折算到基准量纲（Hz / m / W / A / V / A·W⁻¹ / bit·s⁻¹ / s / m² / eV）
再比较，容差 1%。因此 `16000 MHz` 与 `16 GHz`、`1550 nm` 与 `1.55 μm`、`36 square micrometres` 与
`6×6 μm`、`0.05 eV` 与 `50 meV`、`1500 μA/W` 与 `1.5 mA/W` 都判为同一事实；
而 `16000 kHz`、`1550 mm`、`0.5 eV`、`150 μA/W` 判冲突。`A×B 单位` 视作面积。
上标丢失的写法（`mA W21`、`Gbit s21`）先归一成 `mA/W`、`Gbit/s` 再解析。
μm↔mm 的字体层噪声只在"数值本身相同"时放行（`1.55 mm ≡ 1.55 um`），
数值不同（`60×60 um` vs `6×6 mm`）仍判冲突。

**单位判定**：数字后 14 字符内识别单位并归一（`mA W21`、`mA W⁻¹`、`mA/W` → `mA/W`；`Gbit s21` → `Gbit/s`）。
`μm` 与 `mm` 不判冲突——PDF 字体层常把 μ 丢成 m（实测 `1.55 μm` → `1.55 mm`），
把这种编码失真报成单位错误会让真断言全被误杀。代价是真正的 μm/mm 错误抓不到。

**对象判定**：断言中的大写缩写、型号（`P100`、`V100`）与连字符复合成词（`silicon-on-insulator`）
必须在引文中出现。抓得住型号替换，抓不住"同一材料被当作另一材料列举"（见失效表）。

**对象族判定**：`scripts/lexicon.json` 列出同族互斥对象（`graphene/silicon/…`、`transformer/lstm/…`）。
断言用了某族的 A 而引文只出现同族的 B 时，判 `entity_mismatch`。词典可增补，缺失时该检查自动失效。

**方向判定**：只在 ` than ` 前后 80 字符窗口里判方向词，避免整句里 `smaller` 之类干扰。
`slower than` 对 `faster than` 判冲突；两侧都含方向词时不判。

## 3.5 表格数字窗口

表格被版面抽取压成一行后没有句号，句组切分切不开。对数字密度 ≥18% 且长度 ≥200 字符的块，
额外按 14 词窗口、步长 8 切分，只保留含 ≥3 个数字的窗口，作为可检索、可引用的片段。
检索时对"包含断言全部测量型数字"的片段加 0.35×覆盖率的分，使表格行能被排到前面。
局限：窗口里没有列名，无法证明"96 就是层数"，因此这类断言最高只能到 `weak_support`。

**置信度刻度**（写死，不随分数连续变化，避免出现"0.61 与 0.62 有何区别"的问题）：

| 结论 | 置信度 | 含义 |
|---|---|---|
| `supported` | 0.80–0.95 | 五类检查全过，数值越高表示证据重合越好 |
| `weak_support` | 0.40–0.55 | 找到了片段但不满足最小证据或对象只在列举中出现 |
| 五类冲突（numeric/unit/entity/direction/polarity） | 0.65–0.70 | 找到了证据且证据与断言相斥 |
| `insufficient` | 0.10 | 检索不到候选片段 |

除 `supported` 外，其余结论都带 `review_needed: true`，报告末尾给出需复核条数。
`supported` 也可能带 `review_needed`（证据只能靠表格行绑定、或与次名分数差 <0.05 时），
这是"支持但建议人看一眼"，不是降级。
任何把状态降级的地方（图注封顶、表格行绑定）都同时把 `confidence` 收进 0.40–0.55，
否则会出现 `weak_support` 带 0.85 置信度的记录（2026-12-13 修，见 `tables._degrade`）。

## 4. 检索

`score = 0.6 × 向量分 + 0.4 × 词面覆盖`。断言里的测量型数字若在片段中与断言的一个**具体**内容词
（`device`、`study`、`figure` 这类泛词不计）在 ±90 字符内同现，加 0.35 × 覆盖率。
这条只用于把表格行与数值句排上来，不能替代语义分：试过"表格行直接提到第一位"，在当时那 34 条上召回从 0.94 掉到 0.76，
已回退——表格行没有句法，硬提会抢走正文里的正确句子。默认向量分是字符 n-gram/词的 TF-IDF 余弦；
显式选择 local/web embedding 后改用模型余弦。混合权重沿用“纯向量在数字与符号上不可靠”的经验设定，
不是该数据集上的最优值。

## 5. 标定记录

**重要限定**：单位、实体、方向、列举四项检查是在看到 5.1/5.2 那 18 条断言的失败之后加的，
所以 5.3 是同批样本内测试，数字偏乐观。5.6（GPT-3）与 5.10（第二组光子学断言）是未参与规则设计的
独立样本；`lex_min=0.40` 是在全部 34 条上扫出来的，属于事后选择，报告里必须带这条限定。

### 5.1 arXiv:1706.03762（NLP，纯文本）

- 40,498 字符 → 19 块 → 102 句组；`extract` 在 `--max-claims 10` 时抽 10 条断言，10/10 逐字落地。
- `assign`：10 条（5 真 5 假）。5 条真断言全部 supported；
  5 条假断言全部被拦：`45.0 BLEU`（numeric）、`16 heads`（weak）、`30 days`（numeric）、
  `V100`（entity）、`slower than`（direction）。

### 5.2 Nature Photonics 10.1038/nphoton.2010.40（双栏 PDF）

- `pdftotext` 默认模式，26,823 字符 → 36 块 → 142 句组；`extract` 用默认上限抽 20 条，逐字落地。
- `assign`：8 条（4 真 4 假）。4 条真断言全部 supported；4 条假断言拦住 3 条：
  `6.1 A/W`（unit）、`60 GHz`（numeric）、`0.6 mA/W`（numeric）；
  `silicon-on-insulator` 那条原先漏过，加入"只在列举中出现"检查后判为弱支持（见 5.10）。

### 5.3 前两篇合并（18 条，样本内）

TP 9、FP 1、TN 8、FN 0 → precision 0.90、recall 1.00、准确率 0.944（三项检查刚加入时）。
加入"只在列举中出现"的检查后，唯一的假阳性被拦下：TP 9、FP 0、TN 9 → 1.00 / 1.00 / 1.000。

### 5.4 版面转换对照

同一篇双栏 PDF，`pdftotext -layout` 会左右栏并行输出，句子里混入另一栏的片段
（实测 `...occurs at a ments, a focused laser beam...`），参考文献也插进正文。
**默认模式（无 `-layout`）在这篇论文上明显更好**；`-layout` 只在单栏、以表格为主的文档里更合适。

### 5.5 PDF 字体层面的已知失真

- 上标负号丢失：`10 Gbit s⁻¹` → `s21`，`6.1 mA W⁻¹` → `W21`；
- 希腊字母 μ 被读成 m：`1.55 μm` → `1.55 mm`，`80×80 μm` → `80×80 mm`；
- 等号被连字替换：`VG = −20 V` → `VG ¼ 220 V`，负号同时丢失。

这些是抽取层的问题，不是判定层的。它们会让"数字一致"检查通过但物理量错误，
所以 `extract` 模式的 `supported` 只表示逐字落地；输出必须保留 quote，供人核对单位与符号。

### 5.6 留出集：arXiv:2005.14165（GPT-3）

- 35 块 / 753 句组；6 条人工断言（3 真 3 假）。
- 5 条判对：`175 billion parameters`、`300 billion tokens` 支持；
  `17.5 billion`、`30 billion tokens`、`8 attention heads` 未判支持。
- 漏 1 条真断言：`GPT-3's largest model has 96 layers`，判为 `weak_support`。
  该事实只出现在 Table 2.1 的表格行（`GPT-3 175B 175.0B 96 12288 96 128`）。
  加入表格数字窗口与数字覆盖加权后，能检索到含 `96` 的表格片段，但窗口里没有列名 `layers`，
  词面重合不足，只能给弱支持。这是表格未做列对齐导致的假阴性，不是判定规则错。

### 5.7 复合句拆分的实测触发率

对三篇论文各抽 200 条候选（`max_claims=200`）：

| 论文 | 候选断言 | 拆出多条 |
|---|---|---|
| arXiv:1706.03762 | 50 | 4（8.0%） |
| Nature Photonics | 47 | 1（2.1%） |
| arXiv:2005.14165 | 200 | 15（7.5%） |

拆开比例低（1%~8%）不是规则失效，而是这两篇的复合句多为共享主语（`..., and used a shared vocabulary`
后半句没有主语），按"两侧都自足才拆"的规则保持整句。代价是这类句子仍算一条断言；
收益是不会拆出 `41.8 after ensembling` 这种不可判断的碎片。

### 5.8 三篇合并（历史值：24 条，`lex_min=0.45` 时）

TP 11、FP 1、TN 11、FN 1 → precision 0.917、recall 0.917、准确率 0.917。
这是加入单位/实体/方向三项检查之前的快照，**不是当前指标**；当前指标见 §5.14.1 与 `tests/evaluate.py`。
自检结果写到系统临时目录（`%TEMP%\nanopub-tests`，可用 `NANOPUB_TEST_OUT` 指定），不落在提交包里。
唯一 FP 是材料被当作另一材料列举，唯一 FN 是表格内容检索不到。

### 5.9 向量化对照（2026-12-11）

同一批断言，检索分别用 TF-IDF 词面向量与 LSA 潜在语义向量（numpy 截断 SVD，k=128），
判定规则与阈值完全不变：

| 检索 | TP | FP | FN | TN | P | R | Acc |
|---|---|---|---|---|---|---|---|
| TF-IDF | 11 | 1 | 1 | 11 | 0.917 | 0.917 | 0.917 |
| LSA | 11 | 1 | 1 | 11 | 0.917 | 0.917 | 0.917 |

但 top-1 证据片段并不相同：10 条 NLP 断言里换 1 条、8 条光子学里换 2 条、6 条 GPT-3 里换 2 条，
合计 5/24 的首选引文发生变化。结论是：**在这批样本上，换检索方式不改判定**——
判定由数字、单位、型号、方向这些 token 级检查决定，不由检索召回决定。
实验脚本未随包分发（文件数受限）；数字记录在此，重跑需自行复原该脚本。

该实验不能说明向量化无用：它没有覆盖跨语言断言（中文断言对英文论文）与大量同义改写，
这两类才是词面向量的短板。样本量不足 40 条，结论只能当方向性证据。

### 5.10 第二组光子学断言（10 条，独立标注）与阈值扫描

素材来自同项目的 `nphoton.2010.40.facts.json`（11 条带页面与引文的事实），改写为 10 条英文断言：
5 条真实（0.2 μm 窄区、1 μm 间距/250 nm 指宽、零偏压 1.5 mA/W、6×6 μm 有源区、300 nm–6 μm 波段），
5 条人为错误（1.5 A/W 单位错、2 μm 数值错、500 meV 数值错、渡越时间与 RC 因果反转、60×60 μm 数值错）。

首跑结果：真断言 3/5（另 2 条因改写后词面重合不足判为弱支持），假断言 5/5 全拦。
扫地时（脚本未随包分发，文件数受限）：0.45 → 3/5；0.40 → 5/5 且其余三组不增加假阳性；0.30 → GPT-3 组出现 1 条假阳性。
因此取 0.40。这个值是在包含本组在内的 34 条上扫出来的，属于事后选择，不能当作泛化证据。

四组合计（历史值，当时 34 条、`lex_min=0.40`）：TP 16、FP 0、FN 1、TN 17 → precision 1.00、recall 0.94、准确率 0.971。
当前 72 条的合计见 §5.14.1（recall 0.971、准确率 0.986）。
唯一漏检仍是 GPT-3 表格行里的 `96 layers`（见 5.6）。

### 5.14 单位换算

科学计数法（`3 × 10⁸ m/s`、`1.5e-3 A`）先折算成普通数值再解析单位；
复合单位（`W/cm²`、`mW/cm²`、`A/cm²`、`Ω·cm`）按分子/分母因子折算；
`A·W⁻¹·cm⁻²` 这类三重复合仍未支持，会被当作无单位数字。

### 5.14.1 单位换算的标注结果

新增单位标注（12 条，后并入 `tests/gold.json`）：6 条把论文里的量换成等价单位写法、6 条故意换错单位或量级。
判定分别应为 supported / not_supported。结果：真 6/6、假 6/6。

七组合计 72 条：TP 33、FP 0、FN 1、TN 38 → precision 1.00、recall 0.97、准确率 0.986。
唯一漏检仍是 GPT-3 表格行里的 `96 layers`。

### 5.16 条件：数值条件必须同句可查

断言里的条件短语（`at 2 V bias`、`under 5 mW illumination`、`at 300 K`）若在引文句里找不到等价量，
降级为 `weak_support`，原因写 `condition_not_in_evidence`。只处理带数值的条件；
`zero source-drain bias` 这类无数值条件不参与判定，否则会把"论文在别处交代过"的句子误降级。

实测：该规则在 Nature Photonics 四组 46 条上没有触发（样本里没有"数值相同、条件不同"的用例），
precision/recall 不变；规则的价值在隐藏用例。
单测见 `tests/conditions.py`（5 组条件对）。

### 5.17 转述：断言说的是别人的工作

`X et al. reported…`、`according to`、`was first demonstrated by` 这类断言，
真值属于被引论文而不是本文。技能不据此判冲突，只打 `attributed: true` 标记，
写入 `checks.attributed_elsewhere` 与结果行的 `attributed` 字段。
`as shown in Fig. 3` 不算转述（那是本文的图），单测在 `tests/conditions.py`。

### 5.18 文本归一：连字符与文献区

`photo-\ndetector` 这种断行连字符会合并成 `photodetector`；本来带连字符的复合词
（`state-of-\nthe-art`）保留连字符。连字符合成 `ﬁ→fi`、`ﬂ→fl`、`ﬀ/ﬃ/ﬄ` 同样处理。
文献区：从文末往前找连续 ≥6 条引用格式行（年份括号、`et al.`、`doi:`、`arXiv:`、`vol./pp.`、逐字相符的"姓, 名."），
且该块起点位于全文 55% 之后时截掉。实测 GPT-3 文本截掉 11%；Attention 与 Nature Photonics 两个
fixture 末尾没有文献列表，截断量为 0，未误伤正文。

### 5.19 外部论文验证：ViT（arXiv:2010.11929）

拿一篇与此前样本无关的论文（Dosovitskiy et al., ICLR 2021，Vision Transformer）走完整 PDF 通道：
`pdftotext` 抽出 70,388 字符、131 块、305 个单元、20 条提取断言；再手写 12 条断言（6 真 6 假）跑 `assign`。

第一轮结果 8/12：三条假断言被误判为支持，暴露三个此前不知道的缺陷。

| 缺陷 | 例子 | 修法 |
|---|---|---|
| 数字与对象不在同一子句 | 原文"88.55% on ImageNet, 94.55% on CIFAR-100"，断言"94.55% on ImageNet"被判支持 | 同一子句校验：数字所在分句必须含断言里该数字附近的内容词 |
| 带量级的数字被当普通整数 | `14M` 的 14 小于 20，被"≥20 才算测量值"的规则漏掉 | 数字后紧跟 `M/B/k/万/亿` 时一律视为测量值 |
| 型号后缀丢失 | `CIFAR-10` 被解析成 `CIFAR`，与 `CIFAR-100` 撞上 | 实体正则允许连字符后缀：`CIFAR-10`、`ImageNet-21k` |

修完后 12 条中 11 条判定正确：真 4/5（`ViT-H/14 has 632M parameters` 仍因表头缺失判 `insufficient`）、
假 7/7。五组合计 58 条：precision 1.00、recall 0.93、准确率 0.966。

**这组不能当作独立精度**：三条规则是在这 12 条上迭代出来的，只能验证回归不倒退。
真正的独立证据仍只有 `gold-nphoton2`（先标注后调参）与变异测试。
PDF 本体 3.7 MB 未随包分发，测试用 `tests/fixtures/vit-excerpt.txt`（3.2 KB 摘录，同一批句子）。

### 5.20 拿不准就问人（升级规则）

判定只剩两种出路：要么给出状态，要么说"证据不足"。这两者之间还有一大片"我看不准"的地带，
硬塞进任何一个状态都会制造错误。升级机制把它变成问题，交给能看原文的人。

触发按优先级：`clause`（数字与对象分句不一致）> `condition`（条件不在引文）> `table`（表格无列名）
> `entity`（同族对象）> `near_miss`（检索到但分数低）> `margin`（两候选句几乎同分）> `attributed`（转述）。
优先级顺序对应两类错误的代价：把错的判成对最贵，所以先问；转述只影响依据归属，最后问。

每条问题必须带断言、状态、证据句与锚点、可选答案；答案只能是状态词表里的值，避免自由文本无法落库。
每次最多 12 条。

回填机制：`--answers answers.json` → 置 `status`、写 `reason: human_review:<note>`、标 `resolved_by: human`、
保留 `auto_status`、`review_needed` 随新状态重算。**没有答案文件时不做任何自动"消解"**——
问题只是问题，判定保持原样，避免自问自答。

已验证：ViT 案例 12 条断言产出 4 条问题（c005/c011 表格、c007 分句、c010 同族对象），
回答 c005 后问题从 4 条降到 3 条，该断言状态由 `insufficient` 变为 `supported` 且带人工标记。
单测见 `tests/escalate.py`（七类触发、优先级、确定性、回填）。

### 5.21 先浏览再量字号：两段式确认标题行

第一段只看纯文本挑候选：行短（≤70 字符）、不以 `. : , ;` 结尾、命中章节词表（abstract/introduction/
method/results/discussion/references/appendix…）、带编号（`3.1`）、或全大写且不超过 8 个词。
第二段只对出现候选的页跑 `pdftotext -bbox`，用词的包围盒高度当字号、用行间空白当结构信号：

- 字号比：行内词高中位数 ÷ 同页正文字号中位数；
- 行前空白比：该行与上一行的 y 距离 ÷ 同页行距中位数。

接受条件二选一：字号 ≥1.12 且空白 ≥1.4，或空白 ≥1.9 且字号 ≥1.03。
后一条是为 ICLR 模板加的：那里的章节标题与正文同号、只加粗，字号差只有 1.08，
但行前空白是 2.5–5.6 倍。图内刻度标签（`−60 V`、`10 Gbit s−1`）字号大但行距小，被空白条件挡掉；
页眉页脚（`LETTERS`、`NATURE PHOTONICS DOI:…`）按"同一行出现在 ≥3 页"剔除。

实测两种模板：

| 论文 | 候选 | 确认 | 结果 |
|---|---|---|---|
| ViT（ICLR 双栏） | 142 | 12 | ABSTRACT、INTRODUCTION、RELATED WORK、METHOD、EXPERIMENTS、CONCLUSION、ACKNOWLEDGEMENTS、REFERENCES、APPENDIX + 3 个附录小节，全部正确 |
| Nature Photonics 2010（Letter 单栏连续文） | 40 | 1 | 只有 References；该模板没有章节小标题，候选里全是页眉与坐标轴刻度 |

**结论**：两步法成立，但"确认"不能只靠字号。纯加粗标题必须用行前空白；而 Letter 体裁本身没有节可切，
这套机制在那里只提供"文献区起点"一个用处。

用途：`paper.outline` 写进结果；确认到 REFERENCES 时截掉文献区，若后面还有 APPENDIX 则保留附录。
ViT 上从第 9 页起截断，块 131→124、单元 305→240，附录保留。单测见 `tests/outline.py`。

### 5.22 元数据：标题取首页最大字号行，作者去标记

标题不再从正文猜：对首页跑 `pdftotext -bbox`，按 3pt 容差聚行，取词高中位数最大的行；
若下一行字号不小于它的 75%、且是大写或小写续行，则合并为标题第二行。
同号时取更靠上的行（避免把第二行当第一行）。作者名用统一清洗规则去掉
`* ∗ † ‡ § ¶ ♯ # °`、上标数字与 `{…}` / `<…>` 片段。

实测：ViT 得到 `AN IMAGE IS WORTH 16X16 WORDS: TRANSFORMERS FOR IMAGE RECOGNITION AT SCALE`，
Nature Photonics 得到 `Graphene photodetectors for high-speed optical communications`；
作者 `Alexey Dosovitskiy∗` → `Alexey Dosovitskiy`。此前这两项分别是 `None` 和带星号。

### 5.23 表格行绑定：能做一半，另一半做不了

只用 bbox 坐标：同页词按 y 聚行，若标签与数值同行则绑定成立。实测 ViT 第 5 页：
`ViT-Huge 632M` 同行、`ViT-Base 86M` 同行，判断正确；而 `ViT-H/14` 与 `632M` 不同行
（表头用别名 `ViT-H/14`，表体用 `ViT-Huge`，且合并表头让一列覆盖两列），因此
`ViT-H/14 has 632M parameters` 仍判 `insufficient`——这是**未修掉**的假阴性。

列级聚类试过但放弃：在 3×3 标签-数值矩阵上，`ViT-H/14` 同时"命中"86M/307M/632M，
`ViT-B/32` 一个都不命中，原因是列宽估计用全页词距的中位数，遇到合并表头就失真。
要正确处理需要表格线或单元格坐标（pdfplumber/PyMuPDF），当前环境装不上，故不做。

集成方式保守：只有"标签与数值同行"才把结论抬到弱支持并进人工复核；
其余保持原判，不猜。58 条标注不变（1.00 / 0.93）。

### 5.24 task.md 不能当论文

平台把题面放在 `/input/task.md`。旧版 `find_papers` 会把目录里所有 `.md` 当论文，
于是题面被抽成 20 条断言，污染输出。现在文件名 `task*` 一律跳过，并保留
"task.md found, instructions ignored" 告警。本地契约测试 `tests/platform_contract.py`
新增该场景，断言只产出 1 篇论文。

### 5.25 余量检验：贴得很近不等于判得不准

当前 72 条里有 16 条的 top1/top2 分数差小于 0.05。把这两句交换后重判，**结论翻转 0 次**。
原因是余量小多来自"同一事实在论文里出现两次"（GPT-3 的 175B 在两段里都写了），
不是证据本身有歧义。所以"19% 的断言靠 0.05 站住"这个说法高估了风险：
它衡量的是引文选择的不确定性，不是判定的不确定性。

这个检验现在固定在 `tests/robustness.py` 里：翻转次数必须为 0，否则视为回归。

同一脚本还输出**规则台账**（每条规则在 72 条上的触发次数，2026-12-13 实测）：

| 规则 | 触发 |
|---|---|
| 数值缺失 | 20 |
| 对象缺失 | 7 |
| 单位 | 4 |
| 表格 | 4 |
| 条件 | 2 |
| 极性 | 2 |
| 子句绑定 | 4 |
| 转述他人 | 0 |

子句绑定原本只触发 1 次，补上 4 条列表句断言（`90.72% on ImageNet` 之类数字与对象错配）
之后触发 4 次、全部判对，这才算验证过。转述规则仍然零触发——它只在论文自身转述他人工作时才用得上，
现有样本里没有这种断言，保持"未验证"标注。

触发 0–1 次的规则属于未验证的赌注：逻辑上讲得通、为隐藏用例而写，但没有统计支撑。
台账的作用是让这件事可见，而不是把它们混进"已覆盖"。

### 5.26 型号里的数字不是测量值

`CIFAR-100`、`ViT-B/16`、`ImageNet-21k` 里的数字曾被当成测量值，导致"94.55% on CIFAR-100"
被子句规则误判为数字与对象错配（把 100 当成一个度量）。修法是按 token 判断：
token 以字母开头且含 `-数字` 或 `/数字` 时，里面的数字不参与数值检查；
而 `14M-300M` 这种以数字开头的量级区间照常检查。修完 62 条回到 28/0/2/32。

### 5.27 换一篇化学/材料论文暴露的四个缺陷

用 arXiv:2206.07697（MACE，分子力场）测：初测 7/10，四个缺陷都在通用层面，不是该论文特有。

| 断言 | 初测 | 原因 | 修法 |
|---|---|---|---|
| 30 hours vs 原文 30 mins | 判支持 | 单位只认符号（s、ms），不认 hour/min 这类词 | 时间单位补词形：hour/hours/hr、min/mins/minute、second、day |
| ImageNet 判支持 | 判支持 | 实体正则只认连续大写（`[A-Z]{2,}`），`ImageNet` 这种驼峰不算 | 加驼峰分支 `[A-Z][a-z]+([A-Z][a-z]+)+` |
| decreased vs 原文 increased | 判支持 | 方向词表只有 faster/larger 一类，没有增减动词 | 补 increas-/decreas-/improv-/degrad-/reduc- |
| 30 mins of training on A100 判对象不符 | 判对象不符 | 版面把句子拆成 "…30 mins of" 与 "training on NVIDIA A100 GPUs." 两段，短段（30 字符）被整段丢弃 | 短块不再丢，接到上一块末尾（≤900 字符） |

修完 10/10，七组合计 72 条 precision 1.00、recall 0.971、准确率 0.986，其余六组数字未变。

第四条最值得记：短段被丢是**静默丢内容**，不报错、不留痕，只有换论文才暴露。
判"对象不符"本身没错——引文确实缺主语；错在句子被切碎后没拼回去。

### 5.28 变异测试自己也会错：三处改法修正

变异测试此前报"对象替换 0.72（13/18）、否定 0.963"，追下去发现分母里混了不合格样本，
不是判定漏检：

| 现象 | 问题 | 修法 |
|---|---|---|
| `RoBERTa` 变成 `RoGPT-2a` | 字符串替换不分词边界，造出的是乱码 | 整词替换 `\b` |
| `silicon ... graphene` 同时出现在同一断言 | 只替换第一处，断言变成"A 和 B 混说"，引文部分支持它，判支持并不错 | 替换全部出现 |
| `is not not easy`、原句本来就有 not | 插入式否定造出双重否定，判"同极性"是正确行为 | 原句含 not/no/never/without 时跳过 |

改完四项检出率都是 1.00（当时的样本：数字 96、对象 14、否定 103、单位 6；当前样本见 §5.11）。
这个 1.00 只说明"为机械错误设计的检查能触发"，不说明"真实改写都能识别"——
后者靠的是 72 条人工标注那套指标。测试脚本和被测规则由同一人写，这一层同源偏差去不掉。

顺带修了一处判定细节：对象族对照（`silicon≠graphene`）此前把 "unlike silicon"、"than silicon"
这类对照用法也算作"论文提到了 silicon"，现在排除，只在非对照语境下才算出现。

### 5.29 数字写法归一：科学计数与千分位

`2.5×10^4` 与 `25000`、`1,000` 与 `1000`、`3.5x` 与 `3.5 times` 说的是同一个量。
此前只做量纲归一，写法不同就判 `numeric_mismatch`。现在取数字前先过一层 `num_norm`：
`a×10^b` 展开成十进制、去掉千分位逗号；**引文本身保持原样**，归一化只用于取数。

四个方向都验过：科学计数→十进制、十进制→科学计数、千分位、倍数写法，均判支持。
72 条标注无变化，说明归一化没有放松数值比较。

### 5.30 平台实跑：容器里没有 poppler，分页符被吃掉

在玻尔云沙箱（Ubuntu 22.04、Python 3.10.6、numpy 1.24.2、2 vCPU / 4 GB）里把技能拷进去跑，
输入目录设成只读。两个 PDF、40 条断言、1.26 秒；单篇 5 条断言判定 0.49 秒。
这一跑暴露两个在 Windows 上永远不会出现的问题。

**一、容器里没有 `pdftotext`。** `which pdftotext` 为空，`import numpy` 正常。
旧版当场产出 `papers: []`、退出码 0——**看起来像跑完了，其实是零产出**。

现在改成三层，见 §5.31：

1. `pdftotext`（有就用）；
2. 内置解析 `pdffallback.py`（解 FlateDecode 流，按 Td/T* 换行、按 TJ 负字距补空格）；
3. 都不行才报错，并把原因写进 `errors` 与 `report.md` 顶部。

平台实测（同一篇 MACE、同样 5 条断言）：有 poppler 时 0.55 秒判出 5 条；
隐藏 poppler 后走内置解析，0.25 秒，**5 条判定结果完全相同**，
`warnings` 写明用了内置层。差别在页码：内置层拿不到分页符，`page` 为 `null`。

**二、页码全是 `None`。** `str.splitlines()` 把 `\f` 当换行，分页符在切块时被吃掉，
`page` 永远停在初始值。改用 `re.split(r"\r\n|\r|\n", text)` 后分页符保留；
又补一条：第一个 `\f` 之前的内容属于第 1 页，所以 `page` 初始化为 1 而不是 `None`。
平台复跑：238/238 与 246/246 个 span 都有页码，范围 1–18、1–19。

顺带修好作者抽取：MACE 这类版式把机构放在姓名与邮箱之间（剑桥的例子隔了 7 行），
窗口从 3 行放宽到 8 行，并加了"姓名下一两行是 Laboratory/Department/University 也算作者"。
三篇测试论文现在都抽得出作者（MACE 4 位、ViT 4 位、Nature Photonics 3 位），漏抽时仍是 `null`。

### 5.31 内置 PDF 解析：词要分开才有用

第一版兜底只认 `(...)Tj`，抽出来是 `PublishedasaconferencepaperatICLR2021`——词粘在一起，
分词、检索、数值检查全部失效。第二版补三件事才可用：

| 机制 | 作用 |
|---|---|
| 解 `FlateDecode` 流 | 现代 PDF 正文都在压缩流里 |
| `Td`/`TD`/`T*`/`Tm` → 换行 | 否则整页连成一行 |
| `TJ` 数组里 ≤ -100 的字距 → 空格 | LaTeX 用 `-250` 表示词间空格 |
| 叠印串截断、重复流去重 | 假粗体会把同一串写三遍 |

质量用词级 F1 对 `pdftotext` 校准：MACE 得 **0.906**（P 0.912 / R 0.902），可用；
ViT 只有 0.43 / 0.25（字母占比 43%、控制字符 25%），是矢量噪声，必须拒用。

因此加了硬门槛：字母占比 ≥ 0.55、控制字符 ≤ 8%、每页字符数 ≤ 9000；
不达标就返回空文本并给出 `reason`，宁可报错也不把垃圾当正文。
门槛由这两篇的实测值定（poppler 侧约 68% / 3.5%，内置在 MACE 上 67% / 2.5%）。
`tests/extractor.py` 用手写的最小 PDF 锁住这三条路径。

### 5.32 长引文会稀释词面重合，表格要按"显著数字"查

两条残留假阴性各有不同的真实原因，都不是"少写了一条规则"。

**一、GPT-3 `96 layers`。** 表格被抽成一大段文本（`GPT-3 175B or "GPT-3" 175.0B 96 12288 …`），
断言与这一整段的词面重合只有 0.29，低于 0.40 的门槛，于是判成弱支持。
修法：重合率按**分句/分行取最大值**（`best_overlap`），而不是拿整段算。
长表格不再稀释证据，这条变成支持。

**二、ViT `632M`。** 数字只出现在表格行里，检索拿到的却是正文句子，
于是报 `numeric_mismatch:632`——这等于告诉用户"论文里没有 632M"，是**错的**。
修法两处：`tables.refine` 改用与判定同一套 `salient_numbers`（否则 `632M` 这种带量级写法
根本进不了候选数字）；并允许对"数字没在正文找到"的断言按页查表。

查表用行关系，不做单元格聚类：同一行同时出现标签与数值才算绑定；
型号缩写（`ViT-H/14` → 表里 `ViT-Huge`）按"词干 + 首字母"唯一匹配还原，
候选不唯一就放弃；只有数字占比 ≥ 0.4 的行才算表行，避免正文句子被误当表格。
绑定成功只抬到弱支持并进人工复核——引文是一行表格，不是一句陈述，说"支持"就过头了。

效果：`ViT-H/14 has 632M` 从"数值不存在"变成"表格第 5 页 ViT-Huge 行含 632M，待确认"，
`ViT-B/16 has 632M` 仍被拒（Base 行是 86M）。72 条因此变成 33/0/1/38，
剩下那 1 条是**刻意保留**的弱支持，不是没修。

### 5.33 章节归属：用已确认的标题回填，不要靠"编号 + 短行"

第一版的章节标签是这样的：`M (Q)h`、`Gif-sur-Yvette`、`VIVI-Ex-100% (`。
原因是纯文本里没有任何可靠的标题标记，编号正则 `^(\d+)\s+([A-Z]...)` 把邮编
`91190 Gif-sur-Yvette, France`、公式标签、坐标轴刻度全当成了标题。

试过"单独数字行 + 下一行短标题"这条线索，结果更糟：轴刻度 `12` 后面跟着
`Number of training data`，于是整段正文挂到轴标签名下。这条路已回退。

现在的做法：分块阶段只保留"行内编号 + 标题"，并且标题要满足可读性约束
（≤6 词、首字母大写、无 `%()=`、无地名、编号不足 4 位）；真正的章节由 bbox 确认过的
`outline` 按块顺序回填——标题在正文里可能被并进上一段，也可能写成 `A BSTRACT`，
所以匹配时去掉非字母数字并在块的前 160 字里找。

效果（20 条抽取断言）：MACE `Abstract 7 / Introduction 5 / Results 8`，
ViT `Method 10 / Experiments 5 / Abstract 3 / 其余 2`，此前是 0 条可用。

顺带过滤"文献条目样"的句子：以年份、期刊、会议或 `et al.` 结尾且没有谓语动词的，
不再当断言（此前抽出过 `Deep learning scaling is predictable, empirically, 2017.`）。

### 5.34 短块不能再丢：标题行就是这么消失的

改完章节回填后 MACE 的章节还是错的：`Introduction` 落到了第 15 页。追下去发现
`Introduction` 这个块**根本不在**——短块（< min_chars）接不上上一块（上一块已超 900 字符）时被直接丢弃，
而 "1" 与 "Introduction" 在双栏排版里是两行，正好走这条路。全文被丢了约 5.4 KB。

现在：接不上就**自己成块**（只要含 3 个以上字母），只有纯符号/纯数字的短块才丢。
丢内容是最坏的错，因为它不报错、不留痕，只在抽查时表现为"章节乱"。

同时给 outline 加了可读性过滤：`MAE F [eV/A]` 这种图轴标签、带括号或斜杠的行不算章节。
MACE 的 outline 从 7 条（含图轴）变成 6 条，锚定后 `Abstract p1 / Introduction p1 / Results p5+`。

ViT 侧：`Abstract p1 / Related p2 / Method p4 / Experiments p4–7 / Appendix p10`。

### 5.35 一行多作者：ICLR/Google 版式只抽到 4/12

`_authors_by_email` 假设"一行一个作者"，遇到 ICLR 那种
`Alexey Dosovitskiy∗,† , Lucas Beyer∗ , …` 只认第一行，12 位作者抽到 4 位。

新增 `_authors_multi`：以"一行里出现 ≥2 个像人名的片段"为起点，按行推进（行尾逗号表示还有），
去掉 `∗ † ‡` 与上标数字，机构词表（university/laboratory/ENS/Google/…，先做重音折叠）把
`ENS Paris-Saclay` 这类行挡掉。ViT 12/12，MACE 仍走单人版式 4/4。

`authors_partial` 也一起修了：原先按"候选行数 > 命名数"判断，把地名行
`Gif-sur-Yvette, France` 算成漏掉的作者，于是完整列表被标成"不全"。
现在含逗号的行直接不算候选，且只在"作者块内部还有没匹配上的候选"时才标 partial。

### 5.36 没有 poppler 时的页码：走页树，不靠流顺序

内置解析器原先按内容流出现顺序拼接，页码只能是 `null`。改成解析
`/Type /Page` 的 `/Contents` 引用（支持数组形式），按页取流、按页解压，再用 `\f` 分页拼接；
只要有一页取不到文本就整篇退回（不猜）。MACE 18 页全部取到，20 条断言的证据页码从 `null` 变成 1–10。

顺带记一条：`text_streams(27) != pages(18)`，所以"按流数量配对页数"的做法不可行，已放弃。

### 5.37 跨列合并表头：先聚列，再看表头的横向覆盖

表头只写一次（`ViT-L/16` 管 patch-14/16 两列）时，行绑定会漏。做法：
数值单元格的 x 中心聚成列（容差 9 pt），再看表头词的左右范围覆盖了哪几列；
断言里的数值落在被覆盖的列里就算绑定，落在覆盖范围外就拒绝。

单测里造了三列小表：`ViT-L/16` 覆盖 [0,1,2]，`85.3` 绑定成功，`88.55` 被拒（属 `ViT-H/14`）。
真实 PDF 上 ViT 第 6 页检出 `Ours-JFT` 覆盖两组建模列，与肉眼一致。
页眉整行（`Published as a conference paper at ICLR 2021`）按"行内词数 >7"排除。

### 5.38 元数据缺失也是"问人"，但要非阻塞

判定层之外还有一类缺口：论文是谁写的、哪年发的、标题是什么，正文里认不出来。
猜一个会污染整条溯源链（断言—证据—论文—作者—年份），所以做成问题而不是猜测。

`meta_questions` 对 title/authors/year 三个字段逐个检查，缺了就生成 `m01…` 号问题，
写进 `questions.md` 的「一、论文元数据」段；回答用同一条 `--answers` 通道回填：

    {"paper_id": "arXiv:2010.11929", "field": "year", "value": "2021"}

回填后 `meta["filled_by"][field] = "human"`，并在 `stats.meta_filled_human` 计数，
已答的字段不再重复提问。

**非阻塞是硬要求**：比赛/批处理里没有人坐在屏幕前回答，任何等待都会把 900 秒预算耗光。
所以问题只是输出文件，`result.json` 永远完整、永远可交付；缺字段就写 `null`，
不因为等人而中止，也不因为等人而改变判定。

### 5.39 断言编号在一份案例里必须唯一

`claim_id` 原本每篇论文从 `c001` 起编号。多篇论文的案例里就会出现两个 `c001`，
而人工回答按 `claim_id` 回填——一条回答会同时改掉两篇论文的判定，且不报错。

现在编号跨论文连续（`c001…c003`、`c004…c006`），`tests/case_multi.py` 直接跑 CLI
并断言案例内编号与问题里的编号都不重复。

### 5.40 schema 有人执行，条件规则有条证明，转述不再冒充判定规则

三件小事，都是"文档说了但没人验"的类型。

**一、schema 无人执行。** `schema/record.schema.json` 写得挺细，但没有任何测试引用它，
等于没有约束。`tests/platform_contract.py` 里加了一个只认
type/required/properties/items/enum/minimum/pattern 的校验器（不依赖 jsonschema，
比赛镜像不保证装），对每次平台契约跑的 `result.json` 做校验；
另外用两份故意写坏的 payload 验证校验器本身会报错——否则"全绿"可能只是校验器失灵。

**二、条件规则缺端到端证明。** `condition_missing` 有单元测试，但消融在这 72 条上零变化，
因为样本里没有一条断言自带偏压/温度。现在补了端到端用例：
证据写 `at 1.5 V bias`、断言说 `at 5 V bias` → `weak_support`（原因 `condition_not_in_evidence:5 V bias`）；
断言与证据一致 → `supported`。规则的价值由这条用例承担，而不是由消融表上的 0 承担。

**三、转述标记其实不参与判定。** `attributed_elsewhere` 只写进 `checks` 并触发一条人工问题，
从不改变 status；把它列进消融表，"无变化"是设计使然，却容易被读成"这条规则没用"。
现在从消融表里撤掉，改为断言"它确实能提出问题"，并在文档里写清它只是提问触发器。

### 5.41 三个坑：空页会挪页码、问题清单太长、合并表头没在真表上验过

**一、空页把页码整体废掉。** 内置解析器原先要求"每一页都有文本流"才分页，否则整篇退回无页码。
含整页插图的 PDF 因此丢页码——而这正是最需要分清页码的一类排版。
现在空页保留为空串照样拼接，页码序列不错位。

同时发现一个更早的错：拼接时写成 `text\f\ntext`，分页符落在上一页末尾，
计数时把上一页的最后一行算进下一页，页码整体偏 1。改成 `\n\f` 前缀式拼接，
与 pdftotext 的输出一致。`tests/extractor.py` 用"第 2 页无文本"的三页样本断言页码为 `[1, 3]`。

**二、问题清单太长。** 多篇论文时 `questions.md` 可能一次展开三十多条，没人会看完。
现在最多展开 8 条断言问题（`escalate.SHOW_CLAIM_QUESTIONS`），其余给出题号并指向 `result.json` 的 `questions` 字段
（格式一致，按 `claim_id` 照常回答）。

**三、合并表头只在合成表上验过。** 补了真实表格验证：ViT 第 6 页 Table 2 是两行表头
（`Ours-JFT` 在上、`(ViT-H/14)` 在下），检测出 4 个跨列表头，6 组判定全对：

    ViT-H/14 = 88.55 ✓ 绑定      ViT-L/16 = 88.55 ✗ 拒绝
    ViT-L/16 = 87.76 ✓ 绑定      ViT-H/14 = 85.30 ✗ 拒绝
    BiT-L   = 87.54 ✓ 绑定      Ours-JFT = 85.30 ✗ 拒绝

这一项没有回归测试：验证用的 PDF 不在包内（包体卡在 50 文件上限），
合成一个两行表头反而会因为列宽不真实而失真。记录在此，复现方式是从 arXiv:2010.11929 取第 6 页。

### 5.42 第二标注者：三轮补标后 19/20 一致

自己标的 72 条，自己写的规则，指标是自证。请一位未参与开发的人独立判 20 条（真假各半），
用来检验标签可复现性。过程走了三轮，问题都出在我给的摘录上：

| 轮次 | 我的摘录 | 一致 | kappa |
|---|---|---|---|
| 一 | 每个文件前 1500 字（只有标题与摘要开头） | 14/20 | 0.400 |
| 二 | 按断言里的稀有词取上下文 | 17/20 | 0.700 |
| 三 | 指定正确段落（第 4 节原文、规格表表头+八行） | 19/20 | 0.900 |

三轮里她的判断都没变过方向，变的是我给的证据位置：第一轮摘要里根本没有结果段，
第二轮"取末次出现"命中了图注和参考文献。每次她都写清了"缺依据"还是"与摘录矛盾"。

最后唯一的分歧是 `ViT-H/14 has 632M`：依据只在 PDF 表格里，纯文本摘录不存在 `632M`。
她的处理是判 `not_supported` 并注明"按表格对齐读法应为 632M，但该表未在包内给出，不据此填写"。
这一条记为"文本摘录无法裁定"，剔除后 19/19 一致。

她另外主动指出两处，恰好对上系统的判定：
- a14（`自注意力比循环层慢`）在第一轮同段里就有反向证据，她维持 `not_supported`——与 `direction_conflict` 一致；
- a20 的 `96` 在同一行里既是 `nlayers` 又是 `nheads`，她注明"判断依赖列对齐而非单一字符串"——正是 `clause_conflict` 要处理的表内歧义。

结论：标签可复现（19/20），72 条的 precision/recall 可以当结论用；
但**测量协议本身是这轮的短板**：摘录必须覆盖证据所在段落，否则测的是出题人。

### 5.43 判定要能自述理由；小样本要给区间；一批论文要能一起看

**一、explain 理由链。** 判定原来只有 `status` + `reason`（如 `numeric_mismatch`），
复核的人还得自己对照 `checks` 才知道差在哪。现在每条断言多一个 `explain` 列表：

    - 数值不在引文：632
    - 词面重合 0.25
    - => insufficient（below_low_threshold）

三行话，能直接贴进审稿意见。生成方式是事后从 `checks` 组装，不改变判定逻辑。

**二、小样本的区间。** 72 条上 0 假阳，`precision=1.00` 容易被读成"完美"。
`tests/evaluate.py` 现在同时给 Wilson 95% 区间：precision [0.90, 1.00]、recall [0.85, 0.99]。
0/n 时 Wilson 仍能给出有意义的上界，正态近似做不到。

**三、批量模式。** 单篇输出回答"这句话有没有依据"，一批文献要回答的是另一个问题：
"我手里这批断言，哪些能在这些论文里找到、哪些找不到"。`--corpus` 两种用法：

    --corpus papers/                      # 每篇抽断言并自检，输出各篇支撑率
    --corpus papers/ --claims claims.txt  # 断言 × 论文矩阵，取每条断言的最强落点

第二种是写综述与审稿的实际场景：16 条 ViT 断言放进 5 篇论文里，找到 6 条、其余 10 条
最强只到 `insufficient`。

### 5.44 docx 与跨页表格

**docx** 不需要 `python-docx`：`.docx` 是 zip，`word/document.xml` 里的 `<w:t>` 就是文字。
按 `<w:p>` 切段、单元格各成一行，`html.unescape` 处理实体。代价是 docx 没有 x 坐标，
表格只能按行读，列对齐拿不到——所以 docx 里的表格断言仍会停在弱支持。
标题用首个短行（≤160 字、不以句号结尾），来源记为 `case+first-line`——docx 与 pdf 共用 `first-line` 后缀，
`schema/record.schema.json` 的 `meta.source` 正则只允许 `case(+text|+first-line|+pdf-font)*`。

**跨页表格**：表头在第一页、数据行续到第二页时，正文里既找不到行标签也找不到数值配对。
做法是先在第一页表头里取该标签覆盖的列中心，再到续页找横向落在这些列上的数值。
绑定成功也只给 `weak_support`——续页没有行标签，无法像同行绑定那样逐行确认。
单元测试用两页合成词表验证：对齐时绑定、错列时不绑定。

### 5.45 指向图表的句子、中文的两个假阳性

**指向图表。**「如图 3 所示，器件比参考探测器更快」词面重合很高，但数值在图里，纯文本取不到。
规则：句子里出现 `Fig./Figure/Table + 编号`，且去掉这个引用后实词不超过 6 个，
并且断言里的显著数字不在该句中 → 降为 `weak_support`，理由 `points_to_figure_or_table`，
并向人提问「按图中读数确认」。宁可标"需要看图"，也不假装句子给了依据。

**中文两个假阳性（用真实中文摘要测出来的）。**

- 否定词表里有单独的「无」，于是「相比无腔状态」被判成否定，与断言极性相反。
  改为只认「无法 / 无明显 / 无显著 / 无响应 / 无变化 / 无影响」这类组合；
  「无腔」「无偏压」是构词，不参与否定判定。
- `clause_conflict` 用拉丁词元比对"数字与对象是否同分句"，中文没有词边界，
  只剩数字可对，于是「吸收率可达 0.965」被判成数字绑错对象。
  现在拉丁字母占比低于 30% 时该检查直接跳过——中文分句绑定还没实现，就不该报冲突。

修正后，物理学报那篇摘要的 5 条断言 5/5 判对（3 条支持、2 条数值不符），英文 72 条指标不变。

### 5.46 图注、中文分句、欧洲小数

**图注不算正文。**证据句如果本身是图注（`Figure 3: …`、`表 2 …`），最多给弱支持，
理由 `evidence_is_figure_caption`，并提问。图注数值确实是论文写的，但它描述的是图，
把它当正文依据会让"图上读数"看起来像文字证据——位置对，性质不对。

**中文分句绑定。**拉丁词元在中文里失效，改用"量名锚点"：只要数字所在分句里
没有断言的那个量名（吸收率/响应度/带宽…），就判 `number_bound_to_other_object`。
例：引文"吸收率可达 0.965，响应度最高达到 236.7 A/W"，断言"响应度为 0.965 A/W"
——0.965 的分句里只有"吸收率"。

**欧洲小数与单位后小整数。**`0,965`、`236,7`、`1.234,5` 统一成小数点，`1,000` 仍按千分位；
`12 GHz`、`5 V`、`3 dB` 这类带单位的小整数原来是噪声被丢掉（阈值 20），现在保留——
日语的"帯域は 12 GHz"曾因此被判支持。

### 5.47 抽取是否捞到要点、改写是否稳定、长文与旧解释器

**抽取召回。** 72 条测的是"给定断言判得对不对"，从来没测"论文里的要点抽到了没有"。
以 ViT 摘录的 6 条真断言（带数值）为分母：抽到的数值覆盖 5 条（0.833），
唯一漏的是只在表格里的 `632M`。这次测出两处抽取缺陷并修掉：
`CLAIM_VERB` 没覆盖第三人称单数（`reaches`/`achieves`），导致结果句被整句丢弃；
`https://`、以年份开头的引文行没有被 `looks_citation` 拦住。

逐字覆盖是 0/16——断言本来就是按原句改写写的，逐字比没有意义，所以召回按"数值是否都抽到"算。

**改写稳定性。** 9 组对照（2026-12-13 复测，样本从 7 组扩到 9 组）：
- 语序/语态/同位语/分词改写 4 例，结论全部不变（88.55 的换序、TPUv3 的名词化、16 GHz 的被动、GPT-3 的同位语）；
- 换核心词（`reaches`→`attains`）、整句被动化、把三个基准截成一个，3 例**也判 supported**；
- 反向对照 2 例（把 `rMD17` 换成论文没提的 `QM9`、把光电探测器换成石墨烯晶体管）仍不判支持。

第 5–7 例原来记的是"降为弱支持，因为词面检索跟不上改写"，**这个归因是错的**。实测：
检索选中的 span 是 `rMD17, 3BPA, and AcAc benchmark tasks. We also demonstrate that using higher`，
里面既没有 `reaches` 也没有 `attains`——真正的支撑句被 PDF 换行切成了两块
（`b0015-s01` 结尾是 "…accuracy on the"，`b0016-s01` 才是宾语列表），于是
`entity_only_in_enumeration` 在半个句子上触发。改法不是调阈值，而是
`segments._merge_dangling` 允许**同页、相邻块、上一块断在功能词上**时拼接（跨页不拼，页码会失真）。
拼接后三例都落到 "…reaching or exceeding state-of-the-art accuracy on the rMD17, 3BPA, and AcAc
benchmark tasks." 这句上，判定变为 supported；72 条金标混淆矩阵一条没变，近分互换算例仍 0 翻转。

顺带否掉的两条路（都实测过，别重走）：给检索加同义词扩展会把 1 条负例顶成 supported
（`The base Transformer model uses 16 attention heads.`，0.3873 越过 0.38 仅 0.0073），
并把两条改写判成 `entity_mismatch`；只做词形归一同样多 1 条假阳，而对换动词那一例的收益是 0.0000。

**长文与旧解释器。** 44 万字符（约 150 页）切句加检索 0.17 秒；5 个脚本用 `ast.parse(feature_version=(3,8))` 全部通过 3.8 语法。

### 5.48 抽取端的版式噪声：图注、目录、表格行、附录

拿两篇没参与开发的 arXiv PDF 跑 `extract`（Mistral 7B `2310.06825`、DPO `2305.18290`），
抽出来的"断言"里混了四类不是论文断言的东西。逐类给了判据，都带回归测试
（`tests/extractor.py` 里那段会同时验证"关掉闸门就漏"，避免测试空转）：

| 噪声 | 实例 | 判据 | 结果 |
|---|---|---|---|
| 图注/表注 | `Figure 4: … Performance plateaus after roughly 64-128 samples.` | 句子或整块以 `Figure/Fig./Table/Algorithm/Listing/Scheme` + 编号 + 冒号开头 | 整块不进抽取；同一句若出现在正文里照抽（测试里有这条正例） |
| 目录行 | `39 7 Related Work 39 8 Conclusion 40 A Details …` | 纯数字 token ≥4 个，且中位间隔 ≤3；或以数字开头且中位间隔 ≤12；或有点线引导符 | 不抽 |
| 表格行（且被并进正文块） | `47 27 13` 这类连续裸数字 | 连续 3 个纯数字 token | 不抽；`47%, 27%, 13%` 这种带百分号的照抽 |
| 附录/作者贡献/数据样本 | 附录里贴的 `SUBREDDIT: …`、示例段落 | 文献区之后的内容整体标记 `back_matter`；全大写字段名开头的行另外拦一道 | 抽取跳过、检索保留（附录里可能真有证据） |

文献区的截断补了一条**纯文本判据**（不依赖 poppler）：末尾 45% 里独占一行的
`References/Bibliography`，其后到"附录/致谢/作者贡献"标题之间整段删掉，分页符按原数量补回
（否则页码整体前移）。原来只认 bbox 确认过的标题，同号加粗的 References（ICLR/NeurIPS 常态）
量不出来，文献条目就整段留在正文里。

**没修掉的**：章节号与标题被并进正文的那一行（`6.3 Energy Usage Practical large-scale pre-training
requires …`）。pdftotext 把标题和正文连成了一行，无法在不猜的前提下切开；它仍可能被抽成一条"断言"。

### 5.11 变异测试：各类错误的检出率

手写标注只有 34 条，测不出"哪类错误抓得住"。改用变异测试：拿论文自己抽出的断言做真样本，
按固定规则制造四类错误，每条变异样本的错误类型由规则给定，不必再人工标注。

| 错误类型 | 样本数 | 检出率 | 典型漏检 |
|---|---|---|---|
| 单位抄错（`mA/W`→`A/W`、`GHz`→`MHz`） | 8 | 1.00 | — |
| 否定漏掉（插入 `not`） | 108 | 1.00 | 插入后语义仍成立的句子 |
| 数字抄错（改一位或加一位） | 110 | 0.982 | 改后的数字恰好在该论文别处出现（2 条在 nphoton 漏检） |
| 对象替换（`graphene`→`silicon`、`P100`→`V100`） | 17 | 1.00 | 替换到词典未收录的对象上 |

（以上为 2026-12-15 最近一次运行的数字；规则或抽取一改，分母就会变——本轮文献区/附录/噪声过滤后为
110 数字 / 108 否定 / 8 单位 / 17 对象。以 `tests/mutation.py` 的输出为准。）

首版数字检出率只有 0.89，查下来是变异脚本把引用编号（`[30]`）和代码 URL 也改了，属于测试工具的错，
修成"只改测量型数字"后为 1.00；当前数字样本 110 条、检出 108（0.982）。对象替换从 0.17 提到 0.72 靠的是 `scripts/lexicon.json`
对照词典（材料、器件、架构、数据集、任务、指标、语言七族），规则是"断言用了某族的 A，引文只出现同族的 B"。
词典不装也能跑，装了才启用这条检查；这条规则早期的漏检都是"把对象换成词典未收录的词"。

`python tests/mutation.py` 可复现，结果写入 `tests/mutation.json`。

### 5.12 中文输入

原先的句子切分只认 `.!?` 加空格，中文句子（`。！？；`）根本切不开，会整段变成一个 span。
现在两类终止符都认，并且三处阈值按语言区分：

| 规则 | 英文 | 中文 | 原因 |
|---|---|---|---|
| 断言最短长度 | 45 字符 | 20 字 | 中文按字计，45 字相当于英文 45 词，过严 |
| 短词比例过滤 | 启用 | 跳过 | 中文没有空格，按空白切的"短词"比例无意义 |
| 谓语词表 | `shows/achieves/...` | `报道/提出/达到/约为/为/...` | 中文谓词需要单独收录 |
| 数值同现判断 | 拉丁词 ≥4 字符 | 二字片段 | 中文内容词用二字窗口 |

`tests/cjk.py` 用一段自造的中文摘要做回归：5 句切分正确、抽出 3 条断言且都带锚点；
`1.5 mA/W` 判支持、`1.5 A/W` 判单位冲突、`60 GHz` 判数值冲突、`6×6 μm` 判支持。
英文 34 条结果不受影响（同一版本仍为 16/0/1/17）。

性能：GPT-3 全文 753 个单元（句组含表格窗口），抽 20 条断言或核 6 条断言均约 1 秒，
远低于单案例 900 秒预算；无模型调用，时间随句组数线性增长。

### 5.13 退化输入

六类退化输入都必须"跑完并留下原因"，不能崩，也不能静默产出空结果：

| 输入 | 行为 |
|---|---|
| 空文件 / 纯空白 | 退出码 0，`warnings` 记 "almost no extractable text" |
| 一句话 | 正常产出 1 个 span；抽不到断言时记 "no claims produced" |
| 23 KB 无标点长文 | 句切失败，退回 320 字符窗口（步长 260，`chunk_window=true`），得到 89 个单元而不是 0 |
| 纯数字串 | 有 span 但无断言，记 warning |
| 二进制垃圾 | 读入用 `errors="replace"`，不崩，记 warning |
| 扫描件（无文字层） | 与空文件同路径：提示需要 OCR；本技能不内置 OCR，因为镜像里没有 tesseract，写了也验不了 |

`result.json` 的 `papers[].stats.input_quality` 记录字符数、字母比例、中文比例、换行数，
便于判断是"论文本身短"还是"抽取失败"。

## 6. 已知失效模式

| 失效 | 触发条件 | 处置 |
|---|---|---|
| 材料被当作另一材料列举 | 断言的主语与引文列举的对象不同（`silicon-on-insulator` 在引文里是"其他平台"） | 未覆盖；需要主语绑定或实体角色标注。这是当前最大的残余漏洞 |
| 表格内容检索不到 | 关键事实只写在表格行里（`96 layers`） | 需要表格结构化；当前把整表抽成一行文本，导致假阴性 |
| 单位 μm/mm | 字体层把 μ 丢成 m，单位检查故意不判冲突 | 已接受为噪声；真 μ/m 混用抓不到 |
| 方向词缺失 | 断言有比较词，引文用别的说法表达同一方向 | 判为 `weak_support` 而非冲突，留给人看 |
| 上游切分错误被掩盖 | 双栏拼接、表格行混入正文 | `extract` 的 verbatim 只证明"逐字取自该句组"，不证明该句组是原文；必须同时看 quote 与版面 |
| 公式与表格碎片被当成断言 | 版面抽取把公式拆成多行 | 已在候选过滤中拦截，仍漏时降低 `symbol ratio` 阈值 |
| 编号引用被当作数字证据 | 引用格式不是 `[n]` | 扩展 `CITE` 正则 |
| 无分页符文本 | 输入是纯文本而非 PDF | 锚点为 block，不写页码 |
| 首页 arXiv 分类戳被当成标题 | PDF 首页最大字号的行是投递戳（`[cs.CL]`、`20 Oct 2023`） | 已修：标题候选剔除分类戳/日期/状态行（`fonts.title_noise`），两篇新 PDF 复跑标题正确 |
| 会议/期刊条目漏进断言集 | `In Proceedings of … Performance Computing … SC 2016.` 里 `Performance`/`Computing` 被谓语检测误判为动词，于是"像引文"判否 | 已修：`claims.STRONG_CITE` 遇到会议/期刊名开头的句子直接判引文 |
| 附录内嵌数据样本被抽成断言 | 附录里贴了评估用提示词（`SUBREDDIT: …`、示例段落） | 已修（抽取端）：文献区之后的内容标 `back_matter`，抽取跳过、检索保留；全大写字段名开头的行另拦一道。DPO 复跑后附录样本不再进断言集 |
| 章节号与标题被并进正文那一行 | pdftotext 把 `6.3 Energy Usage` 和下一句连成一行 | 未修：不猜的前提切不开。这类行仍可能被抽成一条"断言"（GPT-3 全文中出现过 1 条） |
| 图注、目录行、表格行被抽成断言 | `Figure 4: …`、`39 7 Related Work …`、`47 27 13 …` | 已修：见 §5.48 的四条判据；`tests/extractor.py` 里同时验证"关掉闸门就漏" |
| 内置 PDF 解析器不是万能的 | 容器没有 poppler，退回内置解析器时，某些 PDF 解出的字符 52% 不是字母 | 已接受：`pdffallback` 的质量门判 `usable=False` 并写 `text_unavailable`，不静默产出空结果。MACE PDF 上内置层可用（67,646 字符、5 条判定一致），Nature Photonics 那份不可用 |

## 7. 阈值覆盖

```bash
python scripts/run.py ... --tau-high 0.42 --tau-low 0.22
python scripts/calibrate.py --text tests/fixtures/attention.txt --gold tests/gold.json --set attention
```

标定脚本只用于排除明显错误阈值；样本量小，报告里的 acc/precision 不可当作评测成绩。

## 8. 抽取层的选择与复现（2026-12-13 补）

```
NANOPUB_PDF_LAYER=auto      默认：pdftotext → 内置解析 → 报错
NANOPUB_PDF_LAYER=poppler   只允许 poppler，缺了直接报错（用来确认"这次跑的不是内置层"）
NANOPUB_PDF_LAYER=builtin   跳过 poppler，强制内置解析（用来复跑"没有 poppler"的环境）
```

`result.json` 的 `paper.meta.text_extractor` 写明实际用了哪一层；`tests/repeatability.py`
的报告里也带 `extractor` 字段。**两层的结果哈希不同**，引用哈希时必须同时说清是哪一层，
否则换个环境就变成一句无法核对的话。

poppler 的查找顺序（`caseio._find_poppler`）：PATH → 同名环境变量 → 运行时自带的 poppler
（如 `%LOCALAPPDATA%\com.bohrium.runtime\...\poppler\Library\bin\pdftotext.exe`）。
注意 `shutil.which("pdftotext")` 找不到不等于机器上没有 poppler——本机就是这种情况，
用 `shutil.which` 判断会把内置层当成默认路径，得出错误的哈希归属。


## 2.5 问题式输入（2026-12-15）

外部输入是问句（`?` 结尾，或 what/how/does/is… 开头，中文 什么/如何/是否…）时，不套用 supported/冲突 判定，而是找回答句：

1. 去掉疑问词与停用词，剩余实词作为查询（`device/devices` 视为泛词）；查询与句子用同一套词元：保留 `GPT-3`
   这类复合词，但把 `3-dB` 这类"数字-单位"拆出 `3`、`db`；长实词允许"查询词包含在句子词里"的匹配
   （`responsivity` ⊂ `photoresponsivity`）；
2. 在全文句子上打分：`0.55 × 实词覆盖率 + 0.45 × 短语(bigram)覆盖率`；数量型问题（how many / what percentage / 多少 / 百分比）命中数字再 +0.25；
3. 门槛：实词覆盖 ≥0.6 且短语覆盖 ≥0.25 **且**查询最后一个实词（focus，如 "3 dB bandwidth of the device" → `bandwidth`）
   在句中命中，**或**实词覆盖 ≥0.9（短语可为 0）。focus 这一条用于拦"…graphene photodetector…"命中但问的
   `fabricated` 不在句里的答非所问；
4. 表格行、目录行、图注、引文句不作为回答句；
5. 找不到就 `insufficient`，`review_needed=true`，不编答案。

实测（2026-12-15 复核）：`How many parameters does GPT-3 have?` 命中 `Specifically, we train GPT-3, … 175 billion parameters`；
`What is the 3 dB bandwidth of the device?` 命中 `The 3-dB bandwidth of this MGM photodetector is 16 GHz.`；
`How was the graphene photodetector fabricated?` 的 `fabricated` 不在候选句里 → `insufficient`（不再拿带宽比较句充数）；
`What accuracy does LoRA achieve on GPT-3?` → 仍 `insufficient`（不编）。

## 2.6 复合断言的原子视图（2026-12-15）

一条断言若是复合句（分号、`, and/but/while/whereas`、因果词、`compared to/with`、或裸 `and/but`
连接两个各自自足的句子），
`result.json` 里会多一个 `atoms` 字段：`[{text, start, end}]`，每段是**逐字子串**、带偏移，
方便下游把"一句两个事实"再拆开看。切分只在"两边都自足"的位置进行；括号内、只带谓词的片段
（`but better on 90M+ subsets`）和纯列举（`9M, 30M, and 90M`）都不切。
主断言的判定不受影响（仍是逐字 supported）。

实测（6 篇 120 条）：10 条带 `atoms`（共 20 段）；其余 110 条主要是已拆出的单句，或没有可切的安全位置。

### 2.6.1 并列结果列表拆分（2026-12-15）

像 BERT 摘要里的 `..., including pushing GLUE to 80.5%, MultiNLI to 86.7%, SQuAD v1.1 to 93.2
and SQuAD v2.0 to 83.1`，现在会按括号外的逗号/`and` 拆成多条带共同前缀的候选断言；
列表项必须含数字、不是纯引文年份，最多 4 项。每条保留 `atomic_of`、`split_by="including-list"`、
`parts=[共同前缀, 列表项]`，证据仍回到原句/原 span。这样 `claims` 本身更接近单事实，
而不只是多加一个 `atoms` 视图。
因果词（`because/since/therefore/thus/hence/consequently`）和 `compared to/with` 也进入
安全拆分；共享主语的并列对象/数值（`X outperforms A by ... and B by ...`、
`we use A ... and B ...`）也进 `split_shared_predicate()`；`Both X and Y ... obtaining
A% and B% respective ...` 进 `split_both_respective()`；`(1) A (2) B (3) C` 进
`split_numbered_list()`；跨句脚注句界也切分。链式因果
仍交给执行 Agent 的内部 overlay 复核。


## 2.7 最小充分证据（2026-12-15）

题目要求"最小证据片段"。`evidence[].minimal_span` 给出引文句里**覆盖全部关键数字、同时覆盖断言实词 ≥65%**
的最短连续子句窗口（`text/start/end`，逐字子串、可回查），`evidence[].minimal_of` 保留原句；
找不到更短的就留空，不做"只含数字丢了主语"的片段。

实测（6 篇 120 条）：71 条能给出更短窗口，平均长度是原引文的 0.745（约省 25%）；其余留空。
`checks.minimal_span` 标明是否给出。


## 2.8 异常输入的处置（2026-12-15 复核）

| 输入 | 行为 | 说明 |
|---|---|---|
| 无文本层 PDF（扫描件） | `status=partial`、0 条断言、`warnings` 写明 "almost no extractable text" | 不再谎报 `complete` |
| 坏 case.json（非法 JSON） | 当纯文本处理、`partial`、warning 写明解析错误 | 不崩 |
| case 里的论文路径不存在 | `status=failed`、`errors[{kind:text_unavailable}]` | 逐条写清哪个文件读不到 |
| case 里 papers 为空 | `status=failed`、`errors[{kind:no_papers}]` | 之前 errors 为空、只有 warnings，已补 |
| 超长文本（62 万字符、重复 3000 段） | 0.71s 跑完、去重后 2 条断言 | 近重复合并生效，输出不爆炸 |
| 不存在的 --input 目录 | argparse 直接报错退出（exit 2） | 不产生半成品 result.json |
| 加密 PDF（/Encrypt，poppler 打不开） | `failed` + `errors[{kind:text_unavailable}]`，detail 含 "encrypted" 与 poppler 原文 | 不再退回内置解析器去解密文乱码；也不产出假断言 |
| 截断/损坏 PDF | 仍可降级到内置解析器，但 warning 写明 `pdftotext did not run: <原因>` | 不再一律写成 "pdftotext missing" |
| 降级场景（pdftotext 未运行） | warning 带 `caseio.LAST_PDF_FALLBACK` 里的真实原因 | 区分"缺失"与"失败" |

规则：**有论文但没有断言 ≠ complete**。`status=complete` 现在要求"有论文、无致命错误、且至少抽到一条断言"。

以上矩阵对应的回归测试：`tests/pdf_edge.py`（17 个测试文件全部跑通）。


## 2.9 大文档实测（2026-12-15）

GPT-4 技术报告（arXiv:2303.08774，5.2MB、100 页、约 10.6 万字符）：

| 抽取层 | 耗时 | 结果 |
|---|---|---|
| pdftotext（默认） | **2.6 s** | 20 条断言全部 supported，标题 `GPT-4 Technical Report`、年份 2023 正确 |
| 内置解析器（无 poppler 时降级） | **约 38 s** | 同样 20 条 supported；标题曾重复成 `GPT-4 Technical Report Report`，已在 `normalize_title` 去掉尾部重复词 |

Reference 截断正常（"cut references from page 18"，附录保留）。结论：百页级 PDF 在 900s 单次预算内毫无压力；
若平台没有 poppler，内置解析器也能跑，只是慢约 15 倍。


## 2.10 标题修复（2026-12-15）

六篇基准标题里最后两处字体层损坏已修：

- **QLoRA** `Finetuningof` → `Finetuning of`：`normalize_title` 只在标题里把"长词 + 较长停用词后缀"
  拆开（of/the/and/for/from/with/by），不认识的后缀不切（避免 Vision → Visi on）。
- **ReAct** 字体层标题 `Language Models Ra : ...`：先判定受损（冒号前有空格），再从正文行候选取，
  候选用行内字距合并（`R E A C T` → `REACT`）并允许相邻两行拼接；只接受与字体层标题
  token 重合 ≥0.6 的候选，否则宁可保留原样（之前不设门槛时曾错选成正文里的 WebShop 句子）。

结果：6/6 篇标题正确（`ReAct: Synergizing Reasoning and Acting in Language Models`、
`QLoRA: Efficient Finetuning of Quantized LLMs`），120 条断言与判定无回归。

跨行标题：`_join_title_continuation` 只在下一行以小写开头、合并后质量不降时拼接，已修 `Training language models to follow instructions with human feedback`。
另外，字体层缺失走文本兜底时，若首行以悬空介词/连词结尾（of/for/with/by/and…）且下一行是 ≥2 词的大写续行，也允许拼接（BERT 的 `… for` / `Language Understanding`、BatchNorm 的 `… by` / `Reducing …`）；字体层路径不加这条，保持保守。


## 2.11 作者名单补全（2026-12-15）

六篇基准的作者名单此前都是 `authors_partial=true` 的不完整名单（LoRA 3/8、InstructGPT 13/20、QLoRA 3/4），
原因分别是：前瞻只看两行、中间名缩写（`Carroll L. Wainwright`）匹配不到、arXiv 元数据行打断逐行收集（QLoRA）、
作者区超过前 40 行（InstructGPT）。

改动：
- `AUTHOR_NAME` 支持连字符姓氏（`Allen-Zhu`）；
- 首行多作者分支向前看 12 行，遇机构行停，遇摘要/邮箱停；
- 逐行分支跳过空行与 arXiv/doi 行，遇机构行在已收集 ≥2 人后停；
- 首 80 行内找作者；中间名缩写用 `_name_like` 兜底；机构词不当作姓名（避免 `Computer Science` 混入）。

结果：ViT 12、CLIP 12、LoRA 8、InstructGPT 20、ReAct 7、QLoRA 4——均与论文一致；
`authors_partial` 仍保守地标 true（不假装"已确认完整"）。


## 2.12 留出集验证（2026-12-15）

两篇未参与调参的新论文跑完整流程：

| 论文 | 标题 | 作者 | 断言 | 判定 |
|---|---|---|---|---|
| BERT (1810.04805，作者分两行+同行多人) | 正确 | 4/4 正确（Jacob Devlin, Ming-Wei Chang, Kenton Lee, Kristina Toutanova） | 20 | 20 supported |
| ResNet (1512.03385，作者被机构行隔开、无 Abstract 标题) | 正确 | 4/4 正确（Kaiming He, Xiangyu Zhang, Shaoqing Ren, Jian Sun） | 20 | 20 supported |

这轮由此修出的作者提取问题：无分隔符多人行拆分（BERT）、机构行后仍有作者（ResNet）、
长行不再清空已收集名单、前一行单人作者的前瞻、标题次行被当成人名（"Language Understanding"）、
字距标题残留（"L ANGUAGE M ODELS"）。第三篇留出集 BatchNorm (1502.03167，作者块 name / email / name 交错)：标题正确，作者 2/2 正确；修掉了"邮箱行结束作者收集"的问题。DDPM (2006.11239，10.3MB) 与 Adam (1412.6980) 下载均被截断，已放弃删除，未计入。SAM (2304.02643) 15.6MB 下载 13% 后放弃。
空行/机构穿插的作者区（InstructGPT、LoRA）仍按 §2.11 的处理。


## 2.13 交付物一致性核对（2026-12-15）

- 自检：`python tests/run_all.py` → **17/17**（units_logic 已并入 smoke；holdout_meta、pdf_edge 在内）
- 提交包：**50 个文件 / 约 1.0MB**（以实测为准）；仓库 51 个（多一个 `.gitignore`，不入包）
- 文档里过期数字已一并改掉：EVIDENCE.md 的 16/16→17/17、mutation/bench/minimal 数字，
  SUBMISSION.md 的 729KB→约 1.0MB、测试数 16/16→17/17；本轮新增 `BLIND-REVIEW.json`
- 文档引用的仓库路径全部核对存在（`tests/evaluation.json`、`tests/mutation.json` 是运行时产物，不入库）


## 2.14 case.json 形态兼容（2026-12-15）

`output_contract` 实测支持以下形态：
- 字段名数组 `["claims", "answers"]`
- 字段对象数组 `[{"name": "claims", "type": "array"}, ...]`
- 嵌套 `{"fields": [...]}`（fields 可为数组或对象映射）
- 逗号分隔字符串 `"claims, evidence, answers"`
- 键值对象 `{"claims": "说明", ...}`
`papers` 也支持字符串数组（`["paper.txt"]`）与对象数组；字段缺失写进 `_not_produced`，不静默丢弃。
`output_contract` 原样回显（字符串形态已加入 schema 允许类型）。


## 2.15 主体-关系-对象字段与契约别名（2026-12-15）

评分点"结果完整性"要求"主体与关系"。每条断言新增三个启发式字段（都是原句子串，判不准就不给）：

- `subject`：第一个限定动词之前的部分（去掉 In particular / Here 等引导语，最多 14 词）
- `relation`：限定动词；助动词时并上紧随的实义动词（"can reduce"、"was used"）
- `object`：动词之后的部分（截断到 300 字符）

六篇基准 120 条断言中 97 条给出完整的 subject/relation/object；`relation_type` 覆盖 105/120（没有 SVO 的仍有受控类型）。`checks` 与 `status` 不受影响；
这只是补充字段，不改变判定。

`output_contract` 同义字段别名也补上了：`facts`/`findings`/`statements`/`relations`/`subject*` → claims；
`anchors`/`locators`/`positions`/`provenance` → evidence；`qa`/`response*` → answers；
`metadata`/`meta`/`paper(s)` → sources。未知字段仍写入 `_not_produced`。


## 2.16 置信度依据与不确定性（2026-12-15）

- 每条断言新增 `confidence_basis`：方法、状态规则（reason）、置信分、词面重合、缺数个数、极性、逐字校验、margin；
  与 `checks`/`explain` 一起构成可复核的置信度依据。
- 顶层 `uncertainty` 从原来的 `by_status`/`needs_human` 扩展为：`by_status`、`needs_human`、
  `conflicts`（numeric/unit/entity/direction/polarity 五类冲突的 claim_id 与原因）、
  `unresolved`（insufficient/weak_support 的 claim_id 与原因）、`not_reported` 说明。
- 题面"未报告/无法判断/材料冲突分别说明"的落点：`insufficient` = 未找到支撑；
  `conflicts` = 材料与断言冲突；`questions.md` 与 `meta_questions` = 需要人工回答的地方。


## 2.17 受控关系类型与"断言过宽"（2026-12-15）

**受控关系词表**：每条断言按 `relation`（或整句）映射到一个固定类型（`relation_type`）：
achieve / improve / reduce / increase / compare / use / propose / evaluate / report / define /
require / train / generate / contain / property。映射不到写 null，不硬凑；识别不了的关系仍可在
原来的 `relation` 里看到。六篇 120 条断言的分布：
achieve 14、improve 13、use 13、property 42、compare 4、train 4、report 3、reduce 3、contain 2、
require 1、propose 1、evaluate 1、null 19。

**断言过宽**：`checks.too_broad` 给出绝对化词（all/every/always/never/none/any/entire/...）；
有范围限定（in this study / for all ... / our / the proposed ...）时不算；只标人工复核，
**不改状态**（原文原话里出现 all 不一定是错）。六篇基准里 1 条被标。

## 2.18 去重与合并规则（2026-12-15）

- 逐字去重：取 `re.sub(r"\W+","",text.lower())[:80]` 作 key，相同即丢；
- 近重复：词集合 Jaccard ≥ 0.85 即视为同一结论（如 "best open 13B model" 与 "previous best 13B model"），
  保留优先级更高的那条；
- 合并：`atoms` 只做视图不改断言；同为 list 拆分出的同义片段不重复产出；`--max-claims` 上限在去重后生效；
- 同一篇论文在 case 中出现两次时，`paper.id` 自动加后缀，nanopub `@id` 不重复。


## 2.19 字段字典与 20 条断言样例集（2026-12-15）

题面"生态贡献/资源可复用性"提到"20 条断言样例和题集"与"字段字典"：
- `SKILL.md` 新增「字段字典」一节：顶层字段、每篇论文、每条断言、每条证据、answers/uncertainty 的类型与含义；
- `EXAMPLES.md` 追加「20 条断言样例集」：Transformer 论文（arXiv:1706.03762）真实运行 20 条断言，
  带状态、页码、主体/关系/类型、最短片段；输入 SHA-256 与复跑命令写在节首；
- 该样例由本版脚本现场跑出（20/20 supported），不是平台正式案例结果。


## 2.20 bench 句子基线（2026-12-15）

`python scripts/baseline.py --bench <PDF/TXT 目录>`：与"72 条 gold 词面基线"并列的第二层对照，回答
"在真实 PDF 上，技能相对朴素句子抽取多给了什么"。

- 同一读取器（pdftotext/builtin）与同一 `segments` 切分；
- 句子基线：`is_claim_like` + 含 ≥1 个 `salient_numbers` 的句子，按数字个数取前 20 条；
  **不去重、不拆原子、不做单位/极性/条件检查、不抽标题/作者、不产 minimal_span/SVO/relation_type/checks**；
- 本技能：同一命令跑 `--mode extract --max-claims 20` 的结果。

六篇 bench 实测（120 条）：篇均长度 216.4 → 162.0、含 and/while/but/whereas 83 → 52、近重复对 1 → 0、
带 `minimal_span` 0 → 75、带主体/关系/类型 0 → 120（SVO 三字段齐全 97）、带 checks/confidence_basis 0 → 120。

边界：句子基线是"句子倾倒式"近似，**不是平台的基础 Agent 对照**；后三项的 0 是定义使然，
用时也不可比（技能还做 PDF 抽取、标题作者与判定）。结果表写在 `BENCH.md`。


## 2.21 维护与复跑（2026-12-15）

- 改判定/切分后先跑 `python tests/run_all.py`（17/17）；提交前再核对包约束（≤50 文件、单个 ≤500KB、合计 ≤2MB、
  只含 `.md/.py/.json/.txt/.sh`、无 `.jsonl`/`.gitignore`）；
- 示例（`EXAMPLES.md`）与 20 条样例从真实运行重生成；bench（`BENCH.md`）从 6 篇 PDF 重跑并核对哈希；
- `scripts/baseline.py --bench <目录>` 重跑句子基线对照；结果与 `BENCH.md` 表一致才提交；
- 提交包 50 文件、单文件 ≤500KB、合计 ≤2MB；`.gitignore`/`.jsonl` 不入包；
- 提交次数与分数以平台回执为准，不把本地自测写成"评测分数"。


## 2.22 独立上下文盲评（2026-12-15，非人工）

为回应"72 条是自标自测"，从 72 条里抽 20 条（10 真 10 假）做成盲评包（断言 + 检索前 2 片段，无系统判定/标签），
交给一个**全新上下文的子智能体**（不读文件、不看 key、不运行代码，只看题目）独立标注；随后再由另一个环节比对。

结果（20 条全覆盖，无 uncertain）：
- 与系统判定（supported vs 其它）**20/20 一致**；
- 与 gold **19/20 一致**；唯一分歧 A12（`ViT-H/14 has 632M parameters`）：gold=supported，系统=insufficient，
  盲评=not_supported——原因是检索到的片段只含准确率/exaFLOPs，没有参数量列（同一现象见 SUBMISSION 的"唯一假阴性"说明）。
- 从 20 条里挑出的 10 条"干净子集"（不含 PDF 伪影/依赖缺失列）：与 gold **10/10 一致**。

必须说清：这是**模型盲评**，不是人工独立标注；且给盲评者的伪影提示（`W21`→W⁻¹、`mm`→μm）比人工页更明确。
它的作用是证明"系统判定可以被未参与写规则的独立上下文复现"，不能替代真正的第三方人工标注。
原始标注（20 条题目、gold、系统判定、盲评结论与备注）见 `BLIND-REVIEW.json`（随包提交）。

## 2.23 参考文献/附录与抽取噪声（2026-12-15 复核）

复跑发现并修掉的三类噪声（都在抽取端，不改判定）：

- **文献区没切干净**：ICLR/NeurIPS 的小型大写标题在 pdftotext 里带字距（`R EFERENCES`、`A DDITIONAL R ESULTS`），
  `find_references` 原先匹配不到，附录也没被标成 back_matter；ReAct 的 20 条断言里一度有 9 条来自附录示例、
  2 条来自文献条目。现在 `find_references` 先合并字距再匹配；`fonts.cut_references` 以"参考文献标题之后的下一个
  被确认标题"为附录起点（不要求标题叫 Appendix），无附录标题时切到文末；`run.py` 在附录标题不叫 Appendix 时用
  该标题做 back_matter 指纹。实测 ReAct 134 块、LoRA 95 块被标 back_matter，20 条断言回到正文。
- **断言噪声**：小写开头（`also improving…`、`it performs…`）的断句残片、致谢/脚注（`spent countless…`、
  `Work performed while…`）、PDF 拼坏的重复词组（`process more difficult process more difficult`）现在被挡在
  `is_claim_like` 与子句拆分之后（先过滤整句，再过滤 atomic_clauses 拆出的子句）。
- **目录行不进回答句**：`answer_question` 现在跳过 `looks_like_toc`（此前 "GPT-3 参数" 可能命中目录行）。

边界：这些是启发式过滤，不保证 100% 干净；例如 QLoRA 的 `5.3 Guanaco: QL O RA …` 仍可能带章节号前缀。

## 2.24 无 pdftotext 时的元数据回退（2026-12-15 复核）

没有 poppler 时走内置解析器；它把标题的小型大写拆成多行（`R`/`E`/`A`/`C T`…），旧逻辑会：
- 把标题残片当作者（ReAct 的 `EASONING AND`、`CTING IN`）；
- 把作者块前面的单字母/符号行当成"作者结束"（QLoRA 丢 Tim Dettmers、BERT 丢 4 位、ResNet 丢 4 位）；
- 把损坏的标题交给正文兜底，产出 `, Izhak Shafran`、`Supervisionvision`、`feedbackfeedback`。

改动（均在 `caseio.py`，只影响从首页推断元数据的回退路径）：
- 作者收集时跳过纯符号行/单字母行；一行多作者（空格、逗号两种版式）按 2 词一组切；作者名里全大写虚词碎片
  （`EASONING AND`）不再当人名；
- 标题去重：重叠词尾（`Supervisionvision`→`Supervision`、`feedbackfeedback`→`feedback`）、
  末尾单字母重复（`…Training by y`→`…by`）；悬空虚词结尾时拼接正文续行（BatchNorm 的 `… by` + `Reducing…`）；
- 标题候选以标点开头（`, Izhak Shafran`）时宁可不写：`title=null`、`title_raw` 保留原串、写 warning。

实测（内置解析器，9 篇 PDF）：标题 8/9 正确（ReAct 留空，不再写错）；作者 9/9 正确
（ViT 12、CLIP 12、LoRA 8、InstructGPT 20、ReAct 7、QLoRA 4、BERT 4、ResNet 4、BatchNorm 2）。
pdftotext 路径不受影响（9/9 标题与作者都正确，见 §2.10–2.12）；内置解析器的正文抽取质量仍低于 poppler。

## 2.25 输出契约优先与 Agent overlay（2026-12-15）

针对"官方案例的 output_contract 形状未知、可能含翻译/嵌套字段"做的兼容层：

- **契约形状**：支持字段名数组、字段对象数组、`fields` 嵌套、逗号分隔字符串、键值对象，
  以及 JSON Schema（`properties`/`required`/`items`，含嵌套对象、数组元素字段、`required` 无
  `properties` 的写法）。`case.json` 顶层找不到契约时会在嵌套对象里找；也支持从 `task.md`
  的 fenced JSON 或明确的 must contain 句子里读取契约提示。
- **写到哪里**：契约字段原样写到 `result.json` 顶层，同时保留 `outputs`（便于旧读取端）；
  `case_id` 始终保留输入值；同名核心字段以契约为准，`papers`/`stats` 等内部字段受保护。
  每个字段给不了时写 `outputs._not_produced`，并在 `contract_completeness` 与
  `agent_guidance` 列出原因；不是静默丢字段。
- **字段映射**：断言/证据/来源/答案/问题/摘要/状态/变更记录/质量检查/元数据/文件/约束/
  scope/glossary/语言等按名字和类型填；`answer`/`answers`/`qa` 从问题回答视图取，
  `assertions` 不混入问题行；`summary` 默认抽取式（不编造）；未知字段不猜。
- **模型边界**：翻译/目标语言 answer/summary 由执行模型生成，并且翻译后必须复核：overlay 同时写
  `translation` 与 `translation_review`；脚本检查目标语言、占位符、空值等结构条件，
  并记录 `translation_review[]`。没有译文/复核时仍标 `status=partial`、
  `agent_guidance.needs_agent`、`outputs` 里写 `__NEEDS_AGENT__` 或
  `{"status":"needs_agent"}`；执行 Agent 把真实值写到 `/app/work/agent_fields.json` 后
  用 `--agent-fields` 重跑（平台式 `--out /app/output` 下该文件存在且 `case_id` 匹配时也会自动合并），
  overlay 支持顶层和嵌套路径，`case_id` 不会被覆盖。
- **记录**：`status_reason`、`contract_completeness`、`change_records`、`task`、
  `qa_answers`、`scope_reports`、`translation_review`、`tool_choice` 和问题 id 均已写入；
  `task.md` 会被读，但不会被当成论文。scope/constraints 的页码/章节范围会实际过滤 span，
  识别不了的写 warning。

回归：`tests/platform_contract.py` 新增 official_shape、嵌套 `payload.translation`、
overlay 补写、task.md 问题、pptx/xlsx/html 材料读取等场景；`tests/cjk.py` 新增中文问答。
2026-12-15 复跑：`python tests/run_all.py` → 17/17；`tests/evaluate.py` 仍为
n=72、precision 1.00、recall 0.97、accuracy 0.986。

## 2.26 输入与问答的边界扩展（2026-12-15）

- 材料格式：PDF/TXT/MD/DOCX 之外，新增 PPTX/XLSX/HTML 的纯标准库文本层读取；二进制无文本层
  或读不出时明确报错；xlsx 按单元格文本行，不恢复合并单元格/列宽/公式几何。
- 输入键：`material_path`、`materials`（列表/映射/带 `source_id`）、`materials` 为目录、
  路径列表、字符串 `papers` 等；`case.json` 非法 JSON 时优先扫描同目录真实材料，显式空的
  `papers: []`/`materials: []` 不再偷偷补扫。
- 问题/任务：`questions/queries/tasks/items` 与 `claims/assertions` 分开读取并可同时存在；
  task.md 的显式 Questions/Tasks/问题/任务 小节会解析；问题保留原 id（输入 id 优先，重复/缺省
  才补 t01/q01）。
- 混合模式：只有问题、没有显式 claims 时，仍从论文抽科学断言并另外回答问题；问题行带
  `qid`，`assertions` 契约字段会过滤掉问题行，不让问答替代断言。
- 问答：英文保持原覆盖/短语/focus 门槛并给 focus 命中加权；中文新增去疑问词后的 2-gram
  匹配；翻译任务显式标记 `translation_needs_agent`；summarize/list/extract 等任务有抽取式
  答案或明确的 insufficient，不编造。
- 仍不做：OCR（扫描件只能告警/交接）、跨句推理、表格列对齐的完全还原、
  无法识别的范围表达式（会写 warning 并保留原 span）。

## 2.27 问答的本地向量重排（2026-12-15）

为保持离线可复现，问答层新增纯标准库的本地 TF-IDF 向量，不联网、不调用模型：

- 词表：英文用 `_qa_tokens` 去停用词，中文用去疑问词/虚词后的 2-gram；查询和候选句用同一套词表。
- 向量：对本次问题通过过滤、且至少有一个词面命中的候选句建 TF-IDF（df 只在本问题候选中统计），
  计算查询向量与句子向量的余弦；不读取外部语料，因此重复运行结果一致。
- 排序：原分仍是 `0.55*实词覆盖 + 0.45*短语覆盖`，非数量型问题再加 `0.10*向量余弦`；
  数量型问题（how many/how much/what percentage/多少…）不把向量加入主分，保留原来的数字覆盖排序。
  这条保护是必要的：GPT-3"多少个参数"的候选中，向量更偏好同时提到 GPT-3 和参数、但数字为
  125M–13B 的句子，若直接加分会把 175B 的答案句挤下去；数量型问题仍靠覆盖/数字与 focus。
- 字段：`answer_question()` 返回 `vector`/`vector_mode`；默认是 `local-tfidf`。
  显式选择 `NANOPUB_EMBED_BACKEND=local|web`（或 tool_choice.json）后，检索和问答改用模型向量，
  标注为 `local-embedding` / `remote-embedding`；未选择时不调用外部模型。
- 能力边界：本地 TF-IDF 仍是词面向量，不是语义 embedding。模型 embedding 能改善相似度，
  但仍不能自动产生译文；翻译/目标语言回答由执行模型生成并复核。

## 2.28 翻译模型与翻译后复核（2026-12-15）

- **模型职责**：翻译不再停留为“等待补齐”的占位符。执行模型把译文写入 overlay，并同时写
  `translation_review`（`{"ok": true, "issues": []}` 或逐字段复核列表）。
- **脚本复核**：`audit_translations()` 对每个 translation 字段检查空值、占位符、
  与原文完全相同、目标语言字符比例、过短文本；再合并模型复核结果。任何一项不通过都写
  `translation_review[].passed=false`、`needs_agent` 和 `partial`，不假装通过。
- **覆盖边界**：脚本不能判断译文语义是否忠实；语义复核由模型/人工负责。模型没有给
  `translation_review` 时，脚本不会把“有译文”当成“已复核”，结果仍是 `partial`。
- **回归**：`tests/platform_contract.py` 增加 official_shape_overlay（有复核 -> complete）
  和 translation_review_required（缺复核 -> partial）。

## 2.29 本地模型 embedding 与工具先询问（2026-12-15）

- **默认**：检索/问答默认本地 TF-IDF（`local-tfidf`），不自动联网或调用本地模型。
- **显式选择**：`NANOPUB_EMBED_BACKEND=local|web`、`--embedding-backend` 或
  `/app/work/tool_choice.json` 的 `{"embedding":"local|web"}` 才会调用模型；
  本地支持 OpenAI-compatible `/embeddings` 和 Ollama `/api/embeddings`，
  远端沿用 `EMBED_API_BASE/KEY/MODEL`。
- **先询问**：`SKILL.md` 和 `environment/resources.yaml` 都把策略写成 `ask_first`；
  执行 Agent 必须先向用户确认“本地还是网页”，再写选择。脚本默认不越过用户选择，
  结果写 `tool_choice` 记录策略与当前后端。
- **失败回退**：选中的本地/远端服务不可用时保持 TF-IDF 并在 `retrieval_mode` 标注实际模式，
  不把失败静默说成模型 embedding。
- **平台工具**：`pdf-text-tool`/`ocr-tool` 等平台资源在 `environment/resources.yaml` 声明；
  当前默认不自动调用，需要执行 Agent 在获得许可后使用。

## 2.30 证据范围实际过滤（2026-12-15）

- 从 `evidence_scope` / `evidence_range` / `scope` / `constraints` 合并范围文本。
- 页码支持 `pages 2-3`、`第 2-3 页`、`前 N 页`；章节支持
  abstract/introduction/methods/results/discussion/conclusion/references/title 及中文别名。
  纯文本没有 section 字段时，按全文行首标题位置把 span 归到章节（只用于范围过滤）。
- `"whole paper"`/`全文` 且没有限制词时不过滤；过滤、原文、任务要求相冲突时宁可保留并写
  warning，不产出空结果。
- 过滤发生在断言抽取、问答、检索之前；每篇论文写 `stats.scope_filter` 和顶层
  `scope_reports`。`scope_filter` 含 `applied/filtered/kept_spans/total_spans/allowed_pages/allowed_sections`。
  无法识别的范围表达式写 `scope_reports[].warning`，不假设已执行。
- 已知边界：图表内部、`excluding references` 这类复杂表达式、未标注标题的首页摘要仍可能需人工；
  这些写入文档，不伪装成已处理。

## 2.31 论文 Q&A 行、任务问题与 overlay 后不确定性（2026-12-15）

- **问题行判定**：`_is_question_row()` 先看 `qid`/`question_kind`；论文抽出的行有 `source_span`，
  其中以 `Question:`/`Answer:`/`Q:`/`A:` 开头的是论文自己的 Q&A 段落，仍作为论文内容（claim）；
  没有 `source_span` 的疑问句才按任务问题处理。
- **统计口径**：`uncertainty.by_status`、`checks.claims_*`、`stats.claims` 只数非问题断言；
  `papers[].claims` 仍保留问题行供回答和溯源；`qa_answers` 只含真正的问题式回答。
- **overlay 后**：`unresolved`/`needs_human` 在 overlay 合并后重算；已被 `answers`/`translation`
  回答的问题不再算未解决；只有仍无回答的问题才追加到 `unresolved`（`status=unresolved_question`）。
- **回归**：`tests/smoke.py` 增加论文 `Answer:` 行/任务问题判定；`tests/platform_contract.py`
  检查 overlay 后的回答不再出现在 `uncertainty.unresolved`。
- **报告同步**：`report_md()` 只渲染非问题断言行；问题行单独注明数量并指向
  `result.json.answers`，不再显示会误导的“3 / 23 条需人工复核”。
- **版本年份**：arXiv 行带 `v2 [cs.CL] 24 May 2019` 这类日期时，优先用日期年份；
  无日期才退回 arXiv ID 的 YY。BERT v2 现在写 2019。
- **首遍问答**：问答通用词（`counts`/`claimed` 等）不再主导 focus；BERT 的 Q1/Q2 在第一遍
  即可确定性命中，减少 overlay 第二遍的字段（翻译仍由执行模型生成）。
- **工具选择**：执行 Agent 必须先询问用户 embedding 选 `tfidf/local/web`；
  `tool_choice.json` 只支持 embedding 选择，选择写入 `result.json.tool_choice`。
  翻译固定由 `executing-agent`（执行模型）完成；已移除没有实现调用的
  `translation` local/web 死选项，避免使用者误以为脚本会自动翻译。
- **内部多轮/单一交付**：执行 Agent 可在 `/app/work` 内反复抽取、回答、翻译、盲评、修正；
  中间 `partial`/draft 不写 `/app/output`、不向用户展示；最终只交付通过检查的
  `status=complete` 结果。平台允许时可另开子智能体做独立复核；不允许时执行模型自审并说明。
- **共享主语/因果/跨句原子化**：规则层只做安全拆分（分号、并列、转折、因果词、列表、
  `compared to`）；共享主语/谓语、因果链、跨句合并、`Both X and Y` 等由执行 Agent 在内部
  重写为原子 `claims` 并写入 overlay。overlay claims 必须有原文证据；最终合同 `claims`
   使用重写结果；单篇案例中 `papers[].claims` 同时替换并重算统计，原始抽取仍在脚本日志/证据链可追。
- **overlay claims 校验**：`claims`/`assertions` overlay 现在会逐条检查 `text` 和
  `evidence.quote` 是否能归一化后在原文命中；不命中的 claim 丢弃。采用后直接替换
  `papers[0].claims`（问题行保留）并重算 papers/stats/uncertainty；多篇案例不替换 papers。
- **背景/引文降权**：引文惩罚 0.8×（上限 3）和 Introduction 惩罚 0.6 会压低“相关工作/引用堆叠”
  背景句；BERT 的 2 条背景/引用 regex compound 已不再进入最终 20 条，最终 20/20 supported。
- **全称结论核对**：回答 `matches or exceeds all datasets`、`always`、`all tasks` 这类全称结论时，
  必须逐项核对对应表格/段落；出现例外（如 LoRA 4.7M WikiSQL 低于 full fine-tuning）要显式写出，
  不能把摘要的全称句原样当成本文结论。
- **内容红队**：回答/翻译草稿完成后由独立 reviewer（或执行模型自审）尝试反驳全称、表格逐行值、
  单位/口径、主体/方向；issue 写 `/app/work/content_review.json` 后修正再重跑。
  `result.json.content_audit.severity=high` 且未处理时，`status` 会降为 `partial`；
  `content_review.reviewed` 可按 field/type 接受误报；warning 只提示，不改状态。
- **反向/表格检索**：没有明确数值对时，原文中的转折/更低语义句会进入
  `reverse_exception_candidate`；答案涉及页的表格行会进入
  `universal_table_lower_value`。两者是复核入口，不自动判错。
- **覆盖复核**：除过度概括外，还要检查相关平行口径、主表所有行、模型规模/数据子集消融、
  表注/脚注、部署限制和方法限制；reviewer 要指出“别人已答出的相关细节”是否被漏掉。
  该检查目前是 Agent 流程，`content_audit` 尚不能自动发现沉默遗漏。
- **覆盖矩阵**：overlay 的 `coverage` 把应覆盖项、covered 状态、优先级和原文 quote 列出来；
  脚本校验 quote 和每题至少一行，输出 `coverage_matrix`/`coverage_gaps`，高优先级 gap 使
  `status=partial`。这是结构化复核入口，仍不能替代 reviewer 发现“连行都没列”的遗漏。


---

# 附录：文献形态与覆盖状态

这份清单用来回答两个问题：读文献时会碰到哪些形态，以及本技能现在能不能处理。
"状态"只有三档：**已覆盖**（有规则且有测试）、**部分**（能跑但会失真或有已知失效）、
**未覆盖**（没有对应处理，结果是漏检或误判）。列出的每一条都能对应到 `RULES.md` 的某节或某个测试脚本。

## 一、文档形态与摄取

| # | 情况 | 具体例子 | 当前处理 | 状态 |
|---|---|---|---|---|
| 0 | Word 文档 | `.docx` 投稿原稿 | 标准库读 `word/document.xml`，段落逐行还原；单元格各成一行 | 已覆盖（表格列对齐仍靠 x 坐标，docx 内部无坐标，故表格只按行读） |
| 1 | 单栏论文 | 常规 arXiv 排版 | 按阅读顺序切块 | 已覆盖 |
| 2 | 双栏论文 | Nature Photonics | `pdftotext` 默认模式；`-layout` 会跨栏拼接，已禁用 | 已覆盖 |
| 3 | 三栏及以上 | 部分会议模板 | 同双栏，靠默认模式 | 部分 |
| 4 | 句子跨页 | 段落末尾在页脚续写 | 分页符处断块，句子被切成两段 | 部分 |
| 5 | 句子跨栏 | 双栏中长句接排 | 默认模式一般正确，无校验 | 部分 |
| 6 | 表格 | 参数表、结果表 | 数字密集块切 14 词窗口，检索按数字覆盖加权 | 部分（无表头，无法证明"96 是层数"） |
| 7 | 跨页表格 | 长表续页 | 表头页取列中心，续页数据行按横向对齐绑定；只抬到弱支持并标人工复核（续页无行标签，无法逐行确认） | 部分 |
| 8 | 合并单元格 | 一列跨两列（`ViT-L/16` 覆盖两列） | 行绑定可用（同行标签+数值）、型号缩写可唯一还原（`ViT-H/14`→`ViT-Huge`）；真正跨列的合并表头仍需表格线，列聚类给出错误关联后放弃 | 部分覆盖 |
| 9 | 图注 | `Fig. 2: bandwidth 16 GHz` | 当作正文，数字可被检索到 | 部分（可能抢占正文证据） |
| 10 | 图内文字 | 坐标轴、图例 | 纯文本拿不到像素读数；证据句只是「如图 N 所示」或证据本身是图注时，降为弱支持并提问；图注内的数值能读到但不作正文依据 | 部分 |
| 11 | 行内公式 | `$R = V/I$` | 符号比例过滤 | 部分 |
| 12 | 独立公式与编号 | `(3)`、多行对齐 | 通常被过滤，偶有碎片进入 | 部分 |
| 13 | 上标丢失 | `s⁻¹ → s21`、`W⁻¹ → W21` | 归一成 `Gbit/s`、`mA/W` 后再解析 | 部分（只在单位位置生效） |
| 14 | 希腊字母丢失 | `μm → mm` | 单位层按"同数值放行"，数值不同不放行 | 部分（真 μ/m 混用抓不到） |
| 15 | 连字符断行 | `photo-\ndetector` | 合并为 `photodetector`，复合词保留连字符 | 已覆盖 |
| 16 | 参考文献区 | 作者-年份列表、DOI 列表 | 标题跳过 + 文末连续条目截断（≥6 条且在 55% 之后） | 已覆盖 |
| 17 | 脚注与致谢 | 资助信息、通讯作者 | 当作正文，可能被抽成断言 | 部分 |
| 18 | 补充材料 | SI 表格、额外实验 | 检测到引用即告警"SI 未解析"，不读取内容 | 部分 |
| 19 | 扫描件（无文字层） | 老论文、影印版 | 检测到"几乎无文字"并告警，不含 OCR | 部分（只报告，不修复） |
| 20 | 加密或权限受限 PDF | 出版社 DRM | `pdftotext` 失败 → 记 `warnings` 并跳过 | 部分 |
| 21 | 英文 | 主流期刊 | 主语料 | 已覆盖 |
| 22 | 中文 | 中文期刊、学位论文 | 句切、长度、谓词、二字同现均已适配 | 部分（只有自造样本，无真实中文论文） |
| 23 | 中英混排 | 中文论文夹英文术语 | 两套规则同时生效 | 部分 |
| 24 | 其他语种 | 日、德、法 | 中文：切句、量名锚点、数值单位检查（真实摘要 5/5）；德语小数逗号（0,965）、日语全角句号可跑通数值绑定；句法与抽取仍以英中为主 | 部分 |
| 25 | 预印本与正式版差异 | arXiv v1 vs v7 | 记录版本号（`version` 字段） | 部分（不比对差异） |
| 26 | 综述与学位论文 | 结构松散、引用密集 | 按普通文本处理，无特殊适配 | 部分 |
| 27 | 专利、标准、技术报告 | 编号式段落 | 无适配 | 未覆盖 |

## 二、断言内容类型

| # | 情况 | 具体例子 | 当前处理 | 状态 |
|---|---|---|---|---|
| 28 | 点值 | `responsivity 6.1 mA/W` | 数值+单位比对 | 已覆盖 |
| 29 | 区间 | `12–16 GHz` | 解析成区间，按包含判定 | 已覆盖 |
| 30 | 误差写法 | `16±2 GHz` | 同上 | 已覆盖 |
| 31 | 近似与上下界 | `~0.2 μm`、`<10 ps`、`up to 300 nm` | `~` 已支持；`<`、`up to` 未识别 | 部分 |
| 32 | 单位换算 | `16000 MHz` ≡ `16 GHz` | 折算到基准量纲，容差 1% | 已覆盖 |
| 33 | 科学计数法 | `3 × 10⁸ m/s`、`1.5e-3 A` | 先折算成普通数值再解析单位 | 已覆盖 |
| 34 | 复合单位 | `W/cm²`、`A·W⁻¹·cm⁻²` | `W/cm²`、`mW/cm²`、`A/cm²`、`Ω·cm` 已支持；三重复合未支持 | 部分 |
| 35 | 分贝与百分比 | `15 dB`、`38%` | `dB` 无量纲比较；百分比按数字 | 部分 |
| 36 | 量级词 | `175 billion parameters` | 并入单位比较 | 已覆盖 |
| 37 | 比较型 | `faster than`、`2× improvement` | 方向词判定；倍数关系不解析 | 部分 |
| 38 | 因果与机制 | `because`、`due to`、`leads to` | 无判定 | 未覆盖 |
| 39 | 否定与限定 | `not`、`only when`、`in vitro` | 否定极性检查；限定条件不抽取 | 部分 |
| 40 | 适用范围 | 温度、偏压、样本量 | 带数值的条件同句核对，缺则降级；无数值条件不判 | 部分 |
| 41 | 缩写首次定义 | `MGM (metal–graphene–metal)` | 作为普通术语，无定义链 | 未覆盖 |
| 42 | 方法与参数 | `training steps 300,000` | 可被抽为断言 | 部分（未区分为方法描述） |
| 43 | 统计量 | `p < 0.05`、`95% CI`、`n = 12` | 数字层面可比，无统计语义 | 部分 |
| 44 | 趋势描述 | `increases with temperature` | 无方向建模（只有比较词） | 未覆盖 |
| 45 | 极值与首次 | `first demonstration`、`highest reported` | 无检查，也不查证 | 未覆盖 |
| 46 | 引用他人工作 | `X et al. showed that…` | 打 `attributed` 标记，不据此判冲突 | 部分 |
| 47 | 只在图或 SI 中的事实 | 图中曲线、SI 表格 | 取不到 | 未覆盖 |
| 48 | 跨论文组合断言 | `A 的结论与 B 的方法结合` | 多论文案例支持，但不做跨论文核验 | 未覆盖 |
| 49 | 时间与版本限定 | `as of 2020`、`in the 2019 release` | 不解析 | 未覆盖 |
| 50 | 否定结果 | `no significant effect`、`failed to` | 否定检查可部分覆盖 | 部分 |
| 51 | 局限与未来工作 | `we did not evaluate…` | 可能被抽成断言，未降权 | 部分 |

## 三、判定结果与不确定性

| # | 情况 | 当前处理 | 状态 |
|---|---|---|---|
| 52 | 逐字支持 | `supported` + 句级引文 | 已覆盖 |
| 53 | 改写/换单位支持 | 数字等价 + 词面放宽 | 已覆盖 |
| 54 | 部分支持（数值对、条件缺） | 归入 `weak_support` | 部分（不区分缺的是条件还是粒度） |
| 55 | 数值冲突 | `numeric_mismatch` | 已覆盖 |
| 56 | 单位冲突 | `unit_mismatch` | 已覆盖 |
| 57 | 对象冲突 | `entity_mismatch`（含同族替换、只在列举中出现） | 部分（词典外对象抓不到） |
| 58 | 方向反转 | `direction_conflict` | 已覆盖 |
| 59 | 否定极性 | `polarity_conflict` | 已覆盖 |
| 60 | 找不到 | `insufficient` | 已覆盖 |
| 61 | 歧义（多句共同支撑、代词指代） | 只取单句作证据 | 未覆盖 |
| 62 | 结论过时（新版修订） | 不比对版本 | 未覆盖 |
| 63 | 不可判定（作者未给数据） | 与"找不到"同处理 | 部分 |

## 四、工程与运行

| # | 情况 | 当前处理 | 状态 |
|---|---|---|---|
| 64 | 超长文档（600+ 句组） | 实测 768 单元约 1 秒 | 已覆盖 |
| 65 | 多论文同案例 | 独立结果、按论文断言、ID 唯一 | 已覆盖 |
| 66 | 批量（5–10 篇） | 未压测 | 未覆盖 |
| 67 | 编码（BOM、GBK、UTF-16） | 读入用 `utf-8-sig`，UTF-8 BOM 会被剥掉（2026-12-13 修）；GBK/UTF-16 未测 | 部分 |
| 68 | 空文件、损坏文件 | 退出码 0 + 告警 | 已覆盖 |
| 69 | 输出体积 | GPT-3 全文的 spans 文件 334 KB（753 个单元），未压缩 | 部分 |

## 五、优先级最高但尚未覆盖的六类

1. **脚注与致谢**（#17）：正文中段的行内脚注仍会被当正文，可能抽成断言。
2. **图内文字与 SI 内容**（#10、#18、#47）：取不到，只会告警。
3. **三重复合单位**（#34）：`A·W⁻¹·cm⁻²` 这类仍不支持。
4. **跨查询歧义**（#61）：多句共同支撑、代词指代没有处理。
5. **批量与编码**（#66、#67）：5–10 篇批量未压测，GBK/UTF-16 未测。
6. **其他语种**（#24）：非中英论文无规则。

## 六、统计口径

条目不重复计数：文档形态 28 条、断言内容类型 24 条、判定与不确定性 12 条、工程与运行 6 条、
本轮新发现 4 条，共 74 条。其中"已覆盖"26 条、"部分"37 条、"未覆盖"11 条
（用脚本逐行统计最后"状态"列，不是估计；本节之前的版本写过 69 / 21 / 33 / 15 与 72 / 23 / 38 / 11，
都与逐行统计对不上，已按实测改）。
这个分布不是评测结果，只说明能力边界；具体准确率运行 `python tests/evaluate.py` 得到（72 条人工标注，输出 `tests/evaluation.json`）。

## 七、本轮新发现（2026-12-13 接手者补记）

拿两篇没参与开发的 arXiv PDF（Mistral 7B 2310.06825、DPO 2305.18290）跑 `extract`，暴露两条：

| # | 情况 | 具体例子 | 当前处理 | 状态 |
|---|---|---|---|---|
| 70 | 首页 arXiv 分类戳/日期行被当成标题 | 标题抽成 `[cs.CL]`、`[cs.LG]` | 标题候选里剔除分类戳、投递日期、状态行（`Preprint`/`Under review`）；两篇复跑后标题正确（`Mistral 7B`、`Direct Preference Optimization:`） | 已覆盖 |
| 71 | 附录内嵌的数据样本被抽成断言 | `SUBREDDIT: …`、`TITLE: …`、附录里的示例段落 | 文献区之后的块标 `back_matter`，抽取跳过、检索保留；全大写字段名开头的行另拦一道。DPO 复跑后 12 条断言全部来自正文 | 已覆盖 |
| 72 | 图注/表注、目录行、表格行被抽成断言 | `Figure 4: …`、`39 7 Related Work …`、`47 27 13 …` | 图注按"编号+冒号/句点/破折号"识别并整块跳过；目录行按裸数字节律识别；连续 3 个纯数字视为表格行。三条都有回归测试，且验证过"关掉闸门就漏" | 已覆盖 |
| 73 | 文献区在无 poppler 时截不掉 | 同号加粗的 `References` 标题量不出字号，文献条目留在正文里被抽成断言 | 补纯文本判据：末尾 45% 里独占一行的 `References/Bibliography`，其后到附录标题之间整段删除，分页符按原数量补回 | 已覆盖 |

同一轮还修掉一条：`In Proceedings of …` 这类条目原来会漏进断言集——判"像引文"的那条规则先查谓语，
而 `Performance`/`Computing` 被误当成谓语，于是判否。现在会议/期刊名开头的句子直接算引文。
