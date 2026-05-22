# Protein Design Agent

> 用 AI 设计蛋白质——就像用 Photoshop 画图，只不过画布是分子，画笔是深度学习。

## 这是什么？

**蛋白质**是生命体内最重要的"分子机器"——抗体帮你抵抗病毒，胰岛素调节血糖，胶原蛋白支撑皮肤。传统上，科学家要花几年时间在实验室里试错才能改造一个蛋白质。

**这个项目**让你用 AI 在电脑上设计全新的蛋白质。它集成了 2024 年诺贝尔化学奖得主 David Baker 实验室的整套工具链，把蛋白质设计变成了一个自动化的流水线。

```
你的想法  →  AI 生成骨架  →  AI 填氨基酸  →  AI 验证结构  →  排名出结果
  🧠           🦴              🧬              🔬              📊
```

## 30 秒看懂核心概念

| 概念 | 一句话解释 | 类比 |
|------|-----------|------|
| **蛋白质** | 一串氨基酸折叠成的 3D 形状 | 乐高拼成的机器人 |
| **骨架 (Backbone)** | 蛋白质的"骨架"，决定形状 | 机器人的金属框架 |
| **序列 (Sequence)** | 20 种氨基酸排成的链 | 乐高积木的颜色顺序 |
| **折叠 (Folding)** | 氨基酸链自发卷成特定形状 | 弹簧松开后自动弹回原形 |
| **设计 (Design)** | 找到能稳定折叠成目标形状的序列 | 找到唯一能拼出机器人的积木组合 |

## 工作流程

整个流水线分为四个步骤，前一步的输出是下一步的输入：

```
   RFdiffusion          ProteinMPNN          AlphaFold           筛选与排名
  ┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
  │ 从噪声中生成  │ ──▶ │ 为骨架设计   │ ──▶ │ 验证序列能否 │ ──▶ │ 过滤坏的    │
  │ 蛋白质骨架   │     │ 最优氨基酸序列│     │ 正确折叠     │     │ 排序好的    │
  └─────────────┘     └─────────────┘     └─────────────┘     └─────────────┘
     造骨架               填序列              验结构              选优
```

### 第一步：生成骨架

RFdiffusion 像一个"AI 雕刻家"。它从一团随机噪声开始，一步步去噪，最终生成一个结构合理的蛋白质骨架。你可以指定：

- **无条件生成** — "随便捏一个合理的蛋白质形状"
- **结合体设计** — "捏一个能牢牢粘在某靶点上的蛋白质"（比如设计抗病毒药物）
- **酶设计** — "捏一个能催化化学反应的蛋白质"

### 第二步：设计序列

ProteinMPNN 像一个"填字游戏 AI"。它拿到骨架后，反推：什么样的氨基酸序列会折叠成这个形状？每种骨架会生成多个序列变体，就像同一个模具可以浇铸不同材料。

### 第三步：验证结构

AlphaFold 是 2024 年诺贝尔化学奖的核心技术。它像一个"预言家"——拿到序列后预测它会折叠成什么形状，然后和原版骨架对比：

- **pLDDT**（越高越好）：AI 对自己预测的自信程度
- **RMSD**（越低越好）：预测结构与原版骨架的偏差，单位是埃（1Å = 0.1 纳米）
- **i_pTM**（越高越好）：结合体设计中，两个蛋白贴得有多紧

### 第四步：筛选排名

就像一个严格的评委，综合所有指标给每个设计打分，淘汰不合格的，留下最优解。

## 安装与运行

### 环境准备

- **Python 3.8+**（推荐 3.10）
- GPU 可选——没有 GPU 也能用**模拟模式**（dry-run）体验完整流程

### 安装

```bash
# 克隆项目
git clone <repo-url> protein-design-agent
cd protein-design-agent

# 安装（可编辑模式，方便改代码）
pip install -e .
```

### 10 秒体验（无需 GPU）

```bash
# 生成 10 个单体蛋白设计，模拟模式
protein-design run monomer --num-designs 10 --dry-run --verbose
```

你会看到 4 个阶段依次执行，最后输出排名前 5 的设计。整个过程不到 10 秒。

### 常用命令

```bash
# 看看有哪些配置模板
protein-design config templates

# 查看 binder 模板的默认参数
protein-design config show --template binder

# 创建一个新项目
protein-design scaffold binder --name my_first_binder

# 检查 GPU 和工具的安装状态
protein-design tools check

# 分析一个 PDB 结构文件
protein-design analyze design_output/best_design.pdb

# 启动 Web 界面
protein-design serve --port 8080
# 然后打开 http://localhost:8080
```

### 真实 GPU 运行（需安装外部工具）

```bash
# 结合体设计：针对新冠病毒刺突蛋白设计结合体
protein-design run binder \
  --target spike_rbd.pdb \
  --hotspots "A:319,A:453,A:501" \
  --num-designs 200

# 酶设计
protein-design run enzyme --target motif.pdb

# 大量单体设计
protein-design run monomer --num-designs 500 --length 80-120
```

## Python SDK

```python
from protein_design import ProteinDesignSDK

sdk = ProteinDesignSDK(workspace="./my_designs")

# 模拟模式快速测试
result = sdk.design.monomer(num_designs=10, dry_run=True)

# 查看结果
print(result.report)
for d in result.passed_designs[:5]:
    print(f"  {d.sequence_design.backbone.design_id}: "
          f"score={d.total_score:.3f}, pLDDT={d.validation.plddt:.1f}")

# 分析 PDB 结构
metrics = sdk.analyze.pdb("output/design_001.pdb", reference="backbone.pdb")
print(f"pLDDT: {metrics['mean_plddt']:.1f}")

# 查看工具状态
print(sdk.tools.check_all())
```

## 评分说明

每个设计会被综合评分（0-1 分）。不同任务看重不同的指标：

| 任务类型 | 最看重什么 | 为什么 |
|----------|-----------|--------|
| **结合体** | pLDDT + i_pTM | 既要折叠正确，又要贴紧靶点 |
| **酶** | pLDDT + RMSD | 活性位点的结构精度至关重要 |
| **单体** | pLDDT + RMSD | 单纯看折叠得好不好 |

### 质量门槛

| 指标 | 合格线 | 含义 |
|------|--------|------|
| pLDDT | > 80 | AI 认为结构可靠 |
| RMSD | < 2.0 Å | 与原设计偏差小于 0.2 纳米 |
| i_pTM | > 0.5 | 两个蛋白质确实有相互作用（仅结合体） |
| PAE | < 10 Å | 结构预测的不确定性在合理范围内 |

## 项目结构

```
protein-design-agent/
├── protein_design/
│   ├── core/               # 数据模型、配置、异常
│   │   ├── types.py        # 核心类型：任务、骨架、序列、验证结果
│   │   ├── config.py       # 三层配置：默认值 → YAML → 环境变量
│   │   ├── constants.py    # 枚举、默认阈值、评分权重
│   │   └── events.py       # 流水线事件系统
│   ├── config/templates/   # YAML 预设模板
│   │   ├── binder.yaml     # 结合体设计
│   │   ├── enzyme.yaml     # 酶设计
│   │   └── monomer.yaml    # 单体设计
│   ├── pipeline/           # DAG 流水线引擎
│   │   ├── engine.py       # 流水线、阶段、循环规则
│   │   ├── state.py        # 断点续传
│   │   └── steps.py        # 阶段工厂函数
│   ├── tools/              # 外部工具封装
│   │   ├── rfdiffusion.py  # RFdiffusion 骨架生成
│   │   ├── proteinmpnn.py  # ProteinMPNN 序列设计
│   │   ├── alphafold.py    # AlphaFold 结构验证
│   │   ├── analysis.py     # 结构分析：RMSD, pLDDT, TM-score
│   │   ├── pdb_generator.py    # 模拟模式的结构生成器
│   │   ├── biophysical.py      # 物化性质预测（溶解度、稳定性等）
│   │   └── base.py         # 工具基类 + 诊断函数
│   ├── agents/             # 流水线各阶段的执行代理
│   │   ├── backbone_agent.py    # 骨架生成代理
│   │   ├── sequence_agent.py    # 序列设计代理
│   │   ├── validation_agent.py  # 结构验证代理
│   │   ├── screening_agent.py   # 筛选排名代理
│   │   └── orchestrator.py      # 总协调器（LLM 可选）
│   ├── utils/              # PDB 解析、序列分析工具
│   ├── cli.py              # 命令行入口
│   ├── sdk.py              # Python SDK
│   └── server.py           # FastAPI Web 服务
├── test_runner.py          # 测试套件
└── README.md
```

## 外部工具要求

| 工具 | 用途 | 需要 GPU | 安装 |
|------|------|----------|------|
| RFdiffusion | 骨架生成 | 是 (8-24 GB) | `github.com/RosettaCommons/RFdiffusion` |
| ProteinMPNN | 序列设计 | 否 | `github.com/dauparas/ProteinMPNN` |
| AlphaFold2/3 | 结构验证 | 是 (16-48 GB) | `github.com/google-deepmind/alphafold3` |

**不需要安装任何工具也能用！** 模拟模式（`--dry-run`）会生成逼真的合成数据，适合学习和测试。

## 参考论文

- Watson, J.L., et al. (2023). *De novo design of protein structure and function with RFdiffusion.* Nature, 620, 1089–1100.
- Dauparas, J., et al. (2022). *Robust deep learning–based protein sequence design using ProteinMPNN.* Science, 378, 49–56.
- Jumper, J., et al. (2021). *Highly accurate protein structure prediction with AlphaFold.* Nature, 596, 583–589.
- Abramson, J., et al. (2024). *Accurate structure prediction of biomolecular interactions with AlphaFold 3.* Nature, 630, 493–500.

## 常见问题

**Q: 我需要懂编程才能用吗？**
A：命令行模式只需要会敲命令。如果你会用 Python，SDK 提供了更灵活的控制。

**Q: 我没有 GPU 怎么办？**
A：模拟模式（`--dry-run`）不需要任何外部工具或 GPU，可以走完完整流程。当然，生成的结果只供测试，不能用于实际实验。

**Q: 生成的结果真的能用吗？**
A：模拟模式不行。真实 GPU 模式下，AI 设计的蛋白质需要在实验室中合成和验证。Baker 实验室有很多成功案例——但科学探索本身就有失败率。

**Q: 设计一个蛋白质要多久？**
A：模拟模式几秒钟。真实模式取决于设计数量，几百个设计的完整流程通常需要几小时到一天。

## 许可证

MIT License
