# nanopub-evidence-binder

把论文结论拆成可判真假的断言，为每条断言绑定最小证据片段与锚点，导出可机器读取的
Nanopublication 四段式。面向"读论文时无法核验哪一句有原文支撑"的问题。

- 输入：PDF / Word（`.docx`）/ 纯文本 / 平台给出的 `case.json`（字段名容错）
- 两种模式：`extract`（从论文自身抽断言）与 `assign`（校验外部断言）
- 判定：数字、单位、型号、比较方向、否定极性五类检查，状态词表见 `RULES.md`
- 不调用模型、无随机项：同一输入三次运行结果逐字节一致
- 中英文都支持；单篇论文（686 句组）处理约 1 秒

## 快速开始

```bash
python scripts/run.py --text paper.txt --paper-id arXiv:1706.03762 --out out/
python scripts/run.py --input /input --out /app/output        # 平台式调用
python scripts/run.py --text paper.pdf --claims claims.txt --out out/   # 断言校验
python scripts/run.py --corpus papers/ --out out/                       # 一批论文，看每篇的支撑率
python scripts/run.py --corpus papers/ --claims claims.txt --out out/   # 一批论文，看哪条断言能找到依据
```

输出：`result.json`（断言与证据）、`nanopubs.jsonld`（四段式）、`report.md`（人读复核表）、
`spans-*.jsonl`（带锚点的句组）；批量模式输出 `corpus.md`（表格）与 `corpus.json`（机器读）。
每条判定附 `explain` 理由链（哪条规则触发、数值与词面重合各是多少），可直接贴进复核意见。

## 自检

```bash
python tests/smoke.py          # 结构不变量
python tests/evaluate.py       # 三篇论文 24 条人工断言的混淆矩阵
python tests/case_adapter.py   # 五种输入进入方式
python tests/repeatability.py  # 同一输入三次运行的一致性
python tests/cjk.py            # 中文输入
python tests/case_multi.py     # 多论文案例
python tests/degenerate.py     # 退化输入不崩
python tests/units_logic.py    # 单位换算对照
python tests/conditions.py     # 条件与转述
python tests/escalate.py       # 提问与回答回填
python tests/outline.py        # 标题候选与文献区截断
python tests/platform_contract.py  # 平台契约：只读输入、task.md 排除
python tests/robustness.py     # 余量检验 + 规则台账
python tests/run_all.py        # 一次跑完全部自检
```

## 目录

| 路径 | 内容 |
|---|---|
| `SKILL.md` | 用途、输入、模式、输出、运行方式 |
| `RULES.md` | 切分与判定规则、阈值、标定记录、失效模式 |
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
| `tests/` | 自检脚本、标注数据、示例输出 |

## 已知限制

表格只做数字窗口、不做列对齐；断言主语与引文列举对象不同的情况判不出冲突；
`extract` 模式的 `supported` 只表示逐字落地，不表示结论在科学上成立。详见 `RULES.md` §6。

## 许可

MIT（若需其他许可请改本文件）。
