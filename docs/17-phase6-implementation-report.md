# Phase 6 实施报告

## 1. 阶段完成情况

已交付本地结构化追踪、双架构执行入口、六类版本化评测、确定性评分、回归命令和自动生成的对比报告。Mock 基线和优化后复测各执行 90 次，均通过。MCP 正常调用省去一次工具发现往返。此次样本的端到端延迟未见改善。

当前证据验证了固定夹具上的业务规则、审批保护和本机协议执行。已在独立 MySQL 8.0.37 上运行真实千问对比。正常案例中 Simple 通过 27/27，Multi 通过 26/27。差异来自一次 Embedding 调用失败。

## 2. 追踪系统架构

使用一套本地 JSON Span。每条记录含关联 ID、父节点、UTC 时间、耗时和执行状态。层级包含 Workflow、LangGraph 节点、Supervisor、专业 Agent、LLM、Embedding、CRM 与审批工具、MCP 和 RAG。MCP 区分初始化、执行、结果解码及诊断发现。RAG 记录查询字节数、Embedding 配置、Top-K、向量搜索子 Span，以及权限复核后可见的文档和片段 ID。审批继续执行可通过原运行 ID 关联，等待单独记录。

生产应用可设置 `AI_TRACE_DIRECTORY` 启用本地落盘。建议指向 Git 忽略的受控数据目录。输出包含内部 ID 和业务操作元数据，应按应用数据权限管理。Trace 使用只含元数据的调用点，省略原始问题、模型输入输出、工具参数、文档正文、API Key、数据库密码和认证凭据。LLM 和 Embedding 使用提供商回传的用量，字段缺失时报告不可用。评测按价格快照计算估算费用。金额仍可能因折扣和计费策略而变化。

## 3. 评测集设计

`phase6.1` 有 15 个案例，包含 9 个正常案例、6 个边界案例。其中 9 个标为 Smoke。涵盖客户分析、知识问答、客户与产品匹配、拜访准备、会议与会后跟进、审批和 CRM 写回。

CRM、知识文档和会议记录沿用 Phase 3 Atlas 与 Phase 4 私有化部署虚构夹具。每次运行重新载入同一业务数据，由 API 建立新客户与商机 ID。评分检查关键事实、引用种类和文档、结构化字段、拒答、禁止声明及拟议行动。审批使用实际接口和数据库状态验证批准、重放、拒绝、过期、越权和目标版本冲突。样本以精简核心集为主，联系人与风险专项、多文档召回、边界条件组合及人工抽样复核仍待覆盖。Phase 3/4 回归另有客户歧义、文档 ACL、审批和模型错误用例。

## 4. 对比实验配置

| 项目 | 配置 |
|---|---|
| Simple | 根据现有 Phase 3/4 源码和实施报告重建的独立 LangGraph。固定业务路由、CRM/RAG 直连、复用 Phase 4 销售图与审批。绑定客户的拜访请求可使用确定性识别。 |
| Multi | Phase 5 Supervisor 和三个专业 Agent，使用本机 Streamable HTTP MCP、同一 CRM 业务层、知识服务和审批。 |
| Git 与版本 | 工作区缺少 `.git`，无法核验分支、提交或原始基线。每个实验保存工作流、Agent、Prompt、夹具源码 SHA-256。 |
| 存储 | 每次运行独立临时 SQLite 和内存向量索引。同一用户角色、业务事实、权限规则和请求参数。测试器支持独立 MySQL，真实评测由临时 MySQL 8.0.37 启动器提供测试库。数据库回归状态见第 9 节。 |
| 模型 | 本次实测用固定 Mock 对话和二维向量。真实配置为 `qwen3.7-flash`、`qwen3.7-text-embedding-flash`，对话流式用量已启用，思考模式关闭。 |
| 软件 | Python 3.12.14、LangGraph 1.2.24、MCP SDK 1.30.0。精确依赖及参数见实验 `summary.json`。 |
| 重复次数 | 两种架构，15 个相同案例，各重复三次，单进程逐例执行。 |

Phase 1 规范与原型、Phase 2 CRM API 和 SQLAlchemy/Alembic、Phase 3 模型适配与知识引用、Phase 4 Checkpoint/Interrupt/Resume、Phase 5 Supervisor/MCP/白名单都以当前代码及已有测试为依据。历史实施报告用于解释重建边界。

## 5. 核心对比结果

完整 Mock 基线 `20261127T071428Z-1a8ef43d`。总体指标仅统计正常案例。延迟从后台工作流入口到终态，审批等待另计。

| 指标 | Simple | Multi | Multi − Simple |
|---|---:|---:|---:|
| 正常案例成功率 | 27/27 | 27/27 | 0 个百分点 |
| 简单正常案例成功率 | 15/15 | 15/15 | 0 个百分点 |
| 复杂正常案例成功率 | 12/12 | 12/12 | 0 个百分点 |
| 边界案例成功率 | 18/18 | 18/18 | 0 个百分点 |
| 平均延迟 | 57.78 ms | 79.89 ms | +22.11 ms |
| P50 延迟 | 47 ms | 63 ms | +16 ms |
| P95 延迟 | 219 ms | 140 ms | −79 ms |
| 平均模型调用 | 1.333 | 1.444 | +0.111 |
| 平均 Token / 单次成本 / 单个成功任务成本 | 不可用 | 不可用 | 不可用 |

六类正常案例通过情况均为两边一致。每种架构各通过客户分析 6 次、知识问答 3 次、产品匹配 3 次、拜访准备 3 次、会后跟进 6 次、审批执行 6 次。逐例结果、边界分组和可视化见 [基线报告](evaluation/mock-baseline.md) 与 [基线图表](evaluation/mock-baseline.html)。

## 6. 实验分析

两条路径在 Mock 上均通过全部复杂案例。所测 Multi 比 Simple 多 3 次模型调用，来自三次自然语言拜访的分类。明确意图的单步知识问答、CRM 原文查询和指定销售任务在这组夹具中无需新增模型调用。复杂拜访可以观测到三专业 Agent 委派。夹具结果不足以判断两种架构在真实模型下的质量差异。

Multi 基线记录 15 次 MCP 调用，工具发现平均耗时 11.53 ms。初始化平均 8.20 ms，工具执行平均 30.13 ms，外层 MCP 平均约 68.67 ms，包含连接管理和协议收尾。RAG 使用内存索引和 Mock Embedding，观测到的耗时在本机计时粒度内很小。这些数字只描述本机负载，无法外推至远程模型和 MongoDB。

## 7. 优化前后对比

已将正常 MCP 操作改为调用受白名单约束的已知工具，并按与服务端共享的 Pydantic 契约校验响应。保留协议初始化、显式发现、异常时对工具发布状态的检查和服务端鉴权。未改变 Prompt、RAG 参数和 CRM 权限。Embedding 适配器保留兼容端点、维度和归一化行为，并读取现有 SDK 的实际用量响应。

| 指标 | 优化前 | 优化后 |
|---|---:|---:|
| Multi 正常案例通过 | 27/27 | 27/27 |
| Multi 边界案例通过 | 18/18 | 18/18 |
| 15 次正常 MCP 调用中的工具发现往返 | 15 | 0 |
| MCP 平均耗时 | 68.67 ms | 68.60 ms |
| Simple 平均 / P50 / P95 | 57.78 / 47 / 219 ms | 69.44 / 47 / 250 ms |
| Multi 平均 / P50 / P95 | 79.89 / 63 / 140 ms | 95.48 / 93 / 219 ms |
| Multi 平均模型调用 | 1.444 | 1.444 |
| 单个成功任务成本 | 不可用 | 不可用 |

保留已验证减少往返的改动。两组的端到端均值都上升，MCP 整体均值几乎持平，样本未显示延迟收益。完整逐例结果和图表保存在单独目录。 [优化后报告](evaluation/mock-optimized.md) · [优化后图表](evaluation/mock-optimized.html)

## 8. 回归测试与复现

从 `backend` 使用项目 Python 虚拟环境执行。

```powershell
python -m evaluation --suite smoke
python -m evaluation --suite core
python -m evaluation --suite all --repetitions 3
python -m evaluation --suite all --case match-local --architecture multi
python -m pytest -ra
ruff check app mcp_server evaluation tests/test_phase6.py
```

- 2026-11-27，Mock Smoke 与核心回归各 18 通过、0 失败。
- 2026-11-27，Mock 完整基线和优化后复测分别 90 通过、0 失败。每个实验证据位于独立路径。已核对两次完整实验的 180 条运行记录、Trace 父子关联及凭据排查结果。
- 未配置独立库时，后端回归 74 通过、0 失败、44 跳过。43 项缺少 TEST_DATABASE_URL，1 项缺少 TEST_MONGODB_URL。Ruff 检查通过。

## 9. 成本与验收缺口

按 2026-11-27 千问 AI 平台公示原价，当前上下文范围内对话每百万输入/输出 Token 分别 ¥0.20 / ¥0.80，向量每百万输入 Token ¥0.125。剩余额度和账户优惠尚未核实。 [对话模型定价](https://platform.qianwenai.com/docs/models/qwen3-7-flash) · [向量模型定价](https://platform.qianwenai.com/docs/models/qwen3-7-text-embedding-flash)

| 真实实验 | 运行数 | 对话 / 向量调用预算 | 输入 / 输出 / 向量 Token 估算上限 | 原价预算估算 |
|---|---:|---:|---:|---:|
| Smoke | 18 | 34 / 16 | 557,056 / 78,200 / 32,768 | ¥0.1781 |
| 完整基线，三次重复 | 90 | 204 / 48 | 3,342,336 / 469,200 / 98,304 | ¥1.0561 |

该预算包括测试夹具的向量索引构建。真实实验只在价格配置、模型参数和已授权金额满足预算门槛时运行。费用字段为按用量估算，表达实际结算金额仍需账户账单。两类实验使用不同结果组。真实评测结果见本节。生产环境的优化前后数据未采集。

```powershell
python -m evaluation --mode live --suite smoke --preflight --prices evaluation/qwen-prices-2026-11-27.json
python -m evaluation --mode live --suite all --repetitions 3 --preflight --prices evaluation/qwen-prices-2026-11-27.json
```

真实执行在去掉 `--preflight` 后还需传入 `--approved-cost`。选择 `--database mysql` 需要配置专用 MySQL 测试库，测试框架校验 schema 名和独立账号。复建对照组、精简数据集、内存向量索引及模型服务波动均限制结论的适用范围。

### 已授权的独立 MySQL 实验

从项目根目录使用后端虚拟环境运行临时实例。启动器只监听本机，创建随机密码的独立测试账号，向子进程注入连接配置，命令完成后关闭实例。现有数据库和持久配置保持独立。

```powershell
backend/.venv-runtime/Scripts/python.exe scripts/run_phase6_isolated_mysql.py -- -m pytest -m mysql -ra
backend/.venv-runtime/Scripts/python.exe scripts/run_phase6_isolated_mysql.py -- -m evaluation --database mysql --mode live --suite all --repetitions 3 --approved-cost 1.06 --prices evaluation/qwen-prices-2026-11-27.json
```

真实 Smoke 使用 MySQL 8.0.37，18 次计划运行中 16 次通过。多 Agent 的无依据价格问答返回 `MODEL_FAILED`，Simple 的一条产品匹配在索引准备时失败，尚未进入工作流。报告保存了 17 条工作流记录，其中 2 条是刻意注入的模型超时。 [真实 Smoke 报告](evaluation/live-smoke.md)

完整对比在同一个实验进程中复用虚构知识文档的索引向量，各次查询仍实时调用千问 Embedding。这样两种架构起始于相同索引数据，并减少准备阶段的重复调用。真实模型数据和协议故障注入分别统计。

### 正常业务的真实模型结果

实验 `20261127T075628Z-daea227e` 使用已优化的 MCP 客户端。两种架构各有 27 次正常业务运行。同一用例和重复序号构成配对。

| 指标 | Simple | Multi |
|---|---:|---:|
| 正常任务成功 | 27/27（100%） | 26/27（96.3%） |
| 简单任务成功 | 15/15 | 15/15 |
| 复杂任务成功 | 12/12 | 11/12 |
| 平均延迟 | 7.74 s | 6.57 s |
| P50 延迟 | 7.36 s | 4.84 s |
| P95 延迟 | 12.20 s | 13.73 s |
| 平均对话调用 | 1.333 | 1.407 |
| 平均总 Token，26 对用量完整的样本 | 988.42 | 1,004.88 |
| 平均估算成本，26 对用量完整的样本 | ¥0.00041921 | ¥0.00042093 |
| 每成功任务的估算成本，全部正常案例 | ¥0.00041334 | 不可用 |

Multi 唯一一次正常任务失败发生在产品匹配的 Embedding 阶段，供应商用量缺失，故该次全量费用无法计算。用量完整的 26 对样本均成功，Multi 平均多用约 16.46 Token，估算费用约高 0.4%。费用按账面标价乘回传用量计算，包含任务中的查询向量，不含夹具索引准备。Multi 的平均和中位延迟较低，尾部 P95 较高。Multi 的 MCP 平均每任务约 40 ms，RAG 约 684 ms。Simple 的 RAG 约 539 ms。本轮数据未显示复杂任务成功率提升，也无法据单次服务错误归因于架构推理能力。 [真实模型报告](evaluation/live-comparison.md) · [真实模型图表](evaluation/live-comparison.html)

### 边界结果与费用覆盖

完整实验保存 90/90 条运行记录，86 次通过、4 次失败。真实边界案例中，Simple 通过 13/15，Multi 通过 14/15。各架构的 3 次故障注入均通过。3 次冲突场景失败是模型没有生成评分预期的商机阶段更新建议，未进入该建议的审批冲突测试。已有建议的冲突、并发和 CRM 写回路径在独立 MySQL 回归中通过。该回归 43 通过、0 失败。MongoDB 集成仍未验证。

真实分组中有 83/84 条运行的任务费用可计算，观测到的任务费用小计为 ¥0.03457。该小计包含有用量的业务失败和边界运行，夹具建索引与用量缺失的查询费用未计入。完整实验的工作流 Trace 共记录 116 次对话和 24 次查询向量调用，故障注入与建索引另计。已核对真实 Smoke 的 17 条记录和完整实验的 90 条记录，验证 Trace 关联及凭据排查。

## 10. Phase 7 准备情况

后端已具备离线回归入口和独立测试数据，仓库内有 CRM CI 工作流配置。技术文档、架构图和实验数据可用于准备后续演示。Phase 6 收尾时的工作区缺少 Git 元数据。后续阶段的本地验收与发布范围见 [Phase 7 实施报告](18-phase7-implementation-report.md)。
