# CodeGraph-RAG

[English README](README.md) · [中文快速上手](快速上手.md) · [实验设计](docs/protocol.md) · [逐题数据](results/metrics.csv) · [离线实验报告](results/report.html)

## 1. 项目要解决什么问题？

当 AI 编程助手需要修改 C++ 项目中的某个函数时，只提供这个函数本身往往不够；但把整个项目都发给模型，又会浪费上下文，甚至引入无关信息。**怎样在有限的上下文预算内，挑选最有参考价值的其他函数？**

CodeGraph-RAG 针对已有 C++ 函数和一条维护需求，分别利用文本相关性、函数调用关系及二者的融合来检索相关函数，生成可以检查和复制的 Markdown 代码上下文。它是一个小型检索实验项目，而不是已经训练好的大语言模型或自动修复系统。

## 2. 快速运行

在已准备好的 Windows 项目目录双击 **run_demo.cmd**。脚本使用本地虚拟环境重复执行评测并打开离线报告。不希望打开浏览器时使用 `run_demo.cmd --no-open`；也可以直接打开 [results/report.html](results/report.html) 查看已有实验。

对于新下载的项目，在项目根目录打开 PowerShell，使用 Python 3.11 或更高版本（原项目在 3.13 上测试）：

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m unittest discover -s tests -v
& $py -m codegraph benchmark
& $py -m codegraph.report
```

Linux 或 macOS 使用 `python3 -m venv .venv` 创建虚拟环境，再把上述模块命令的 Python 路径改成 `.venv/bin/python`。安装结束后，实验可以离线运行，不需要 GPU 或 API Key。检索程序读取 C++ 源文件，不会编译或执行其中的代码。

## 3. 实际例子：运费计算

假设我们想检查运费计算中的小计和偏远地区附加费。首先列出样例中的函数，然后查询目标函数：

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m codegraph list examples/shipping
& $py -m codegraph query examples/shipping total_price --issue "Which functions set the subtotal and the remote fee?" --method hybrid --k 3 --budget 1600
```

查看 [实际查询输出](results/example-query.md) 和 [C++ 源代码](examples/shipping/shipping.cpp)。

对于目标函数 `total_price`，调用结构可以表示为：

```text
total_price
├── subtotal_price
│   ├── billable_weight ── dim_weight
│   ├── remote_fee
│   └── pickup_fee
└── tax_amount
    ├── subtotal_price
    └── tax_rate
```

目标函数直接调用 `subtotal_price` 和 `tax_amount`，而 `remote_fee` 位于更深一层。最终融合查询返回 `subtotal_price`、`tax_amount` 和 `remote_fee` 的定义，并附带源文件和位置。这些函数与维护需求相关，但不需要把所有函数都送给模型。

命令中的 `--method hybrid` 选择融合方法；`--k 3` 表示最多额外选三个支持函数；`--budget 1600` 表示最多使用 1,600 个额外源码字符。查询始终保留目标函数。

也可以将目标目录替换为自己的 C++ 项目目录，并使用 `list` 查出目标函数的名称或 ID，再执行 `query`。单次查询不需要人工标注参考答案。保留完整的函数定义，因此预算不足时会跳过放不下的候选项。

## 4. 技术架构与检索算法

- **代码索引**（[index.py](codegraph/index.py)）：通过 Tree-sitter C++ 语法树抽取源码和头文件中的自由函数定义，并解析命名空间内能够明确确定的直接调用关系（包括跨文件调用）。每个函数是一个图节点；调用者到被调用者是一条有向边。
- **BM25 文本检索**（[retrieval.py](codegraph/retrieval.py)）：利用维护问题和目标函数中的文本来搜索源代码，并将 camelCase、snake_case 等标识符拆成词项，按词频、相关性及文本长度评分。适合从关键词寻找相关函数，即使它们不在同一个调用图连通分量中。
- **调用图检索**：用广度优先搜索（BFS），同时沿调用边和反向调用边检索与目标相近的函数。距离越短排名越靠前，并使用已访问集合防止在环中循环。
- **Hybrid 排名融合**：结合 BM25 与调用图两份候选排名。对于候选函数在某份榜单中的排名 `r`（从 1 开始），累加 `1 / (60 + r)`；在两份榜单中均出现的候选有两项得分。相同得分时按源码路径、行号和 ID 排序。
- **上下文选择**：从高到低按排名选取最多 k 个完整支持函数，遇到放不下的候选就跳过。预算只统计额外支持函数的源码字符，不包含目标函数、文件标签及 Markdown 代码围栏；字符数只是上下文大小的近似指标，不等于真实模型 Token 数。
- **评测**（[bench.py](codegraph/bench.py)）：与预先固定的参考相关函数集合比较。仅目标函数（target-only）作为对照，其支持函数命中数必然为零。实验没有调用大语言模型，检索指标不能直接代表生成代码或修复 Bug 的成功率。

## 5. 评测设计及结果

三个合成 C++ 项目共有 30 个函数定义、28 条有向调用边，包含 15 条维护问题。每种方法使用相同问题、目标函数和最多三个额外支持函数，在三个字符预算下比较。

**Recall@3（召回率）** 衡量所选最多三个支持函数找回了参考相关函数的比例。例如参考集合中有三个函数，命中两个，召回率为 2/3 ≈ 66.7%。下表是 15 个问题的平均召回率，而不是代码生成正确率。

| 额外源码字符预算 | BM25 | 调用图 | Hybrid | 逐题结果 |
|---:|---:|---:|---:|---|
| 400 | **68.9%** | 60.0% | 67.8% | [CSV](results/400/metrics.csv) |
| 800 | 75.6% | 66.7% | **82.2%** | [CSV](results/800/metrics.csv) |
| 1,600 | 75.6% | 66.7% | **82.2%** | [CSV](results/metrics.csv) |

默认实验实际最大额外上下文为 668 个字符，所以 800 和 1,600 字符预算的结果一致。对比默认预算，BM25 的 MRR（Mean Reciprocal Rank，平均倒数排名）略高，0.867 对比 Hybrid 的 0.856。这说明 BM25 平均找到第一个参考函数的位置稍早，而 Hybrid 整体找回更多参考函数。样本较小，只能作为示例性的初步观察。

**具体案例：**

- Library · `daily_fee`：修改每日费用会影响三个调用该函数的函数。调用图和 Hybrid 都找到了全部三个参考函数，BM25 只找到了一个。
- Shipping · `pickup_fee`：有用的类比函数在与目标不连通的快递定价组件中。BM25 找到了两者，而图检索无法到达；融合方法也没有将两者排进前三。

复现更低字符预算的实验，分别保存到不同目录：

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m codegraph benchmark --budget 400 --out results/400
& $py -m codegraph benchmark --budget 800 --out results/800
```

阅读 [离线报告](results/report.html) 时，先读 Issue（维护需求），尝试独立挑选相关函数，再对照 Gold（参考函数集合）和 Reason（标注理由），最后比较不同检索方法的 Hit 与 Miss。

## 6. 文件导航

| 文件或目录 | 内容 |
|---|---|
| [README.md](README.md) | 英文项目说明 |
| [快速上手.md](快速上手.md) | 中文运行、阅读代码与自己做实验的指南 |
| [codegraph/index.py](codegraph/index.py) | 语法解析、函数索引、调用图 |
| [codegraph/retrieval.py](codegraph/retrieval.py) | BM25、BFS、融合排序及预算选择 |
| [codegraph/bench.py](codegraph/bench.py) | 维护问题评测与指标 |
| [examples/](examples/) | 独立的 C++ 示例项目及标注问题 |
| [tests/](tests/) | 自动化测试 |
| [docs/protocol.md](docs/protocol.md) | 实验设计与评价协议 |
| [results/](results/) | 逐题评测、查询样例及网页报告 |

## 7. 局限性与下一步

本项目使用小型、人工标注参考集合的合成任务，不能直接推广到大型真实代码库。目标函数现有代码中本来就可能包含被调用函数名；源码顺序会影响部分同排名候选；BM25 可能偏向使用相同标识符词汇的问题。

解析器只支持 C++ 的一部分，没有完整实现类型解析、宏展开和动态分派。实验中应避免含糊的重载并尽量使用可区分的函数名。

如果想独立扩展实验，可以在 `examples/` 下加入新项目，准备 UTF-8 编码的 `cases.json` 数组，为每题保存 target、issue、gold 支持函数名称和 reason。参考集合应该在运行检索之前定义，并与送入检索的需求文本保持分离。

进一步可以增加真实开源项目、比较更大规模样本、真实 Token 预算，以及在控制模型、提示词和计算预算的前提下，为生成补丁运行测试。不过当前版本还未完成这些实验，不能声称提升了大模型代码修复成功率。

**开发说明：** 本项目由 Codex 与 DeepSeek Harness 协作实现，包括合成用例与验证。它是代码上下文检索试验，不是训练出的语言模型，也不宣称已复现任何研究论文。展示项目时应如实区分工具生成的工作和自己理解、复现、修改及验证的部分。
