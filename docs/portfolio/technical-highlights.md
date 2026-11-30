# 技术亮点

| 问题与选型 | 实现依据 | 验证证据与限制 |
|---|---|---|
| 一次请求可能涉及多个专业步骤，使用 LangGraph 条件路由 | [Supervisor](../../backend/app/ai/workflow.py)在显式意图、规则或模型分类后触发有限节点 | 评测覆盖单路与复杂任务，开放场景仍需扩充 |
| 需要可观察的专业委派，统一任务契约 | [AgentTask / AgentResult](../../backend/app/ai/specialists.py)统一运行状态、结果和证据 | Phase 5 MCP 集成核对完成步骤，协作范围由编排图限定 |
| 需要跨进程调用 CRM，使用 MCP | [客户端](../../backend/app/ai/mcp_client.py)、[服务端](../../backend/mcp_server/server.py)共享工具契约并绑定签名会话 | 隔离 MySQL 验证合理调用和越权拒绝，地址与签名密钥需正确配置 |
| 产品参数需要可追溯证据，使用授权 RAG | [文档服务](../../backend/app/ai/knowledge.py)、[向量库](../../backend/app/ai/vector_store.py)按角色、文档版本过滤和排序 | 正常检索及无依据路径有夹具，实际召回仍受文档质量与语料规模影响 |
| 写操作须审阅，使用人工审批 | [审批服务](../../backend/app/sales/approvals.py)校验提案、角色、版本和请求 | 测试覆盖批准、拒绝、重复与冲突，模型可能未生成预期提案 |
| 等待人审须可恢复，持久化 LangGraph 状态 | [Checkpoints](../../backend/app/sales/checkpoints.py)在 MySQL 保存图状态 | Phase 4 记录重启恢复；模型生成与执行的权限仍需在恢复时校验 |
| 多角色看到一致结果，复用 CRM 状态 | [API](../../backend/app/api.py)、[主管页面](../../frontend/src/pages/Management.tsx)按权限读取活动 | 隔离浏览器验证销售更新后主管同步，体验受网络与轮询周期影响 |
| 比较调用差异，统一双架构评测 | [执行器](../../backend/evaluation/__main__.py)与[追踪](../../backend/app/ai/tracing.py)保存来源、耗时及用量 | Mock 90/90 两组；发现往返减少，延迟收益仍待长期样本验证 |
