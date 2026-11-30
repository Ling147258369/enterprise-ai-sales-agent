# Phase 6 评测结果

Phase 6 使用 15 个独立用例（9 个正常、6 个边界）。完整实验对每个案例、每种架构各执行三次，因此每组 90 次、每种架构 45 次。正常指标仅含每架构 27 次。保留由 Phase 3/4 重建的固定路由 Simple，以及带专业委派与 Streamable HTTP MCP 的 Multi，两边共用虚构 CRM、知识、审批及确定性评分。原始运行结果和 Trace 继续留在本地评测输出目录。

| 模式与版本 | 正常任务 Simple / Multi | 边界 Simple / Multi | 平均延迟 | P50 | P95 |
|---|---|---|---|---|---|
| Mock 基线 | 27/27 · 27/27 | 18/18 · 18/18 | 57.78 / 79.89 ms | 47 / 63 ms | 219 / 140 ms |
| Mock 优化后 | 27/27 · 27/27 | 18/18 · 18/18 | 69.44 / 95.48 ms | 47 / 93 ms | 250 / 219 ms |
| 真实千问，MySQL，优化后 | 27/27 · 26/27 | 13/15 · 14/15 | 7.74 / 6.57 s | 7.36 / 4.84 s | 12.20 / 13.73 s |

真实边界指标独立于每种架构的三次故障注入，后者均通过。Mock 两组每类正常任务都通过，单架构分母依次为客户分析 6、知识问答 3、产品匹配 3、拜访准备 3、会后跟进 6、审批执行 6。真实组唯一正常失败发生在 Multi 的产品匹配 Embedding 调用。三次其他失败未生成评分要求的商机阶段提案。

| 指标范围 | Mock 基线 Simple / Multi | Mock 优化后 Simple / Multi | 真实模型 Simple / Multi |
|---|---|---|---|
| 正常任务平均对话次数 | 1.333 / 1.444 | 1.333 / 1.444 | 1.333 / 1.407 |
| 完整实验正常 MCP 调用次数及其中的发现往返 | 0 / 15（15 次发现） | 0 / 15（0 次发现） | 0 / 15（0 次发现） |
| 平均 Token（真实组 26 对用量完整样本） | 未测量 | 未测量 | 988.42 / 1,004.88 |
| 平均估算费用（同一 26 对样本） | 未测量 | 未测量 | ¥0.00041921 / ¥0.00042093 |

Mock 100% 表示固定夹具内的业务、引用和审批规则校验均通过。真实实验共 86/90 通过，真实费用按供应商回传用量和实验单价估算。优化将 15 次正常 MCP 调用的发现往返从 15 减到 0，MCP 平均耗时约 68.67 → 68.60 ms，样本内未观察到端到端延迟改善。复建基线、有限用例、供应商波动与内存向量索引限制外推。完整的分析及真实费用预检命令见 [Phase 6 实施报告](17-phase6-implementation-report.md)。

从 `backend` 运行 `python -m evaluation --suite all --repetitions 3`，输出逐例 JSONL、结构化 Trace、对比 Markdown 和 HTML 图表。 [数据集](../backend/evaluation/dataset.json) · [执行器](../backend/evaluation/__main__.py) · [评分](../backend/tests/test_phase6.py) · [Trace](../backend/app/ai/tracing.py)

[Mock 基线图表](evaluation/mock-baseline.html) · [Mock 优化后图表](evaluation/mock-optimized.html) · [真实模型对比图表](evaluation/live-comparison.html)
