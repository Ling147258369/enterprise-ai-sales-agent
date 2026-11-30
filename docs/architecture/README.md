# Sales Copilot AI 架构图

## 1. 系统总体

```mermaid
flowchart LR
 UI["React 工作台"] -->|"REST / SSE"| API["FastAPI"]
 API --> CRM["CRM Service"]
 CRM --> DB[("MySQL 8.0.37")]
 API --> G["LangGraph Supervisor"]
 G --> A["专业 Agent"]
 A --> MCP["本地工具或 MCP Server"]
 MCP --> CRM
 A --> RAG["Knowledge / RAG"]
 RAG --> DB
 RAG --> MONGO[("MongoDB 分块及向量")]
 G --> LLM["千问 Chat Completions"]
 RAG --> EMB["千问 Embedding"]
 API --> HITL["审批服务"]
 HITL --> DB
 HITL --> MCP
 G --> TRACE["结构化 Trace"]
 EVAL["Evaluation 测试执行器"] --> G
 TRACE --> EVAL
```

前端入口在 [App.tsx](../../frontend/src/App.tsx)，API 在 [main.py](../../backend/app/main.py)，数据模型在 [models.py](../../backend/app/models.py)。

## 2. Supervisor 委派

```mermaid
flowchart TD
 INPUT["问题与业务上下文"] --> ROUTE["意图路由，显式优先"]
 ROUTE --> S["Supervisor"]
 S -->|"按需"| C["Customer Insight"]
 S -->|"按需"| K["Product Knowledge"]
 S -->|"按需"| W["Sales Workflow"]
 C --> CRM["授权 CRM 工具"]
 K --> RAG["授权知识检索"]
 W --> TASK["拜访、会议、跟进图"]
 CRM --> RESULT["证据与结构化结果汇总"]
 RAG --> RESULT
 TASK --> RESULT
 RESULT --> OUT["回答、引用、提案或终态错误"]
```

[图编排](../../backend/app/ai/workflow.py)限定路径及错误处理，[专业任务与结果契约](../../backend/app/ai/specialists.py)统一状态事件。综合拜访可依次委派三类能力，明确单项请求走对应路径。SSE 由后端运行事件驱动。

## 3. MCP 调用

```mermaid
sequenceDiagram
 participant A as Agent
 participant C as MCP Client
 participant M as MCP Server
 participant S as CRM Service
 participant R as Repository
 participant D as MySQL
 A->>C: 固定工具名与结构化参数
 C->>M: Streamable HTTP 初始化
 opt 显式发现或诊断
 C->>M: list_tools
 M-->>C: 工具清单
 end
 C->>M: call_tool 与签名身份
 M->>M: 检查认证、可信会话及入参
 M->>S: 调用允许的 CRM 操作
 S->>R: 角色与记录范围校验
 R->>D: 参数化数据访问
 D-->>R: 查询或写入结果
 R-->>S: 业务记录
 S-->>M: 结构化结果
 M-->>C: MCP 响应
 C-->>A: 校验后的响应或分类错误
```

[客户端](../../backend/app/ai/mcp_client.py)检查白名单与响应类型，[服务端](../../backend/mcp_server/server.py)验证签名身份及当前会话，再复用 CRM 规则。Function Calling 给模型结构化工具描述。此处由应用决定工具，MCP 提供跨进程发现、认证和调用边界。

## 4. RAG

```mermaid
flowchart LR
 DOC["授权上传 PDF / Markdown / TXT"] --> P["解析与分块"]
 P --> EMB["Embedding 及 profile"]
 EMB --> STORE["MongoDB 版本化分块"]
 Q["问题 + 用户权限"] --> ACL["MySQL 可用文档与版本过滤"]
 Q --> V["查询向量"]
 V --> COS["余弦排序 / Top-K / 阈值"]
 ACL --> COS
 STORE --> COS
 COS --> CHECK["可见性复核"]
 CHECK --> LLM["受控证据上下文与生成"]
 LLM --> CITE["来源 ID 校验与定位或无依据回复"]
```

[Knowledge](../../backend/app/ai/knowledge.py)组织解析、处理和 ACL，[VectorStore](../../backend/app/ai/vector_store.py)实现查询。无可提取文字的 PDF 需 OCR。规模增大后应重新测量扫描和排序开销。

## 5. 审批与 CRM 写回

```mermaid
flowchart TD
 P["生成并校验行动提案"] --> I["Checkpoint + Interrupt"]
 I --> H{"人工决定"}
 H -->|"拒绝"| R["记录拒绝"]
 H -->|"批准有效预览"| RES["Resume"]
 H -->|"到期"| X["止步并记录状态"]
 RES --> C{"权限、幂等及记录版本"}
 C -->|"重复"| D["返回已保存结果"]
 C -->|"失效或冲突"| E["记录失败，必要时重新预览"]
 C -->|"可执行"| T["确定性 CRM 工具"]
 T -->|"成功"| DB["事务写回与审计"]
 T -->|"失败"| E
```

[工作流](../../backend/app/sales/workflows.py)、[持久化 checkpoint](../../backend/app/sales/checkpoints.py) 和 [审批服务](../../backend/app/sales/approvals.py)管理生成、决策、执行与恢复。

## 6. 双架构对照

```mermaid
flowchart LR
 CASE["同一评测用例与夹具"] --> SIMPLE["Simple LangGraph 固定路由"]
 CASE --> MULTI["Supervisor 按意图委派"]
 SIMPLE --> ST["直连 CRM / RAG"]
 MULTI --> MT["专业 Agent 与本机 MCP / RAG"]
 ST --> COMMON["共享模型配置、销售图、审批和评分"]
 MT --> COMMON
 COMMON --> OUT["逐例结果、Trace、分组比较"]
```

[Simple Workflow](../../backend/app/ai/simple_workflow.py)由 Phase 3/4 实现重建。 [评测执行器](../../backend/evaluation/__main__.py)使用相同业务事实与评分，两条路径的工具边界和路由有差异。

## 7. 销售业务闭环

```mermaid
flowchart LR
 C["查看客户与沟通事实"] --> A["客户分析"]
 K["产品知识与引用"] --> M["产品匹配"]
 A --> M
 M --> V["生成拜访方案"]
 V --> NOTE["销售记录会议纪要"]
 NOTE --> FOLLOW["跟进建议与草稿"]
 FOLLOW --> H["人审行动提案"]
 H --> T["CRM 任务或商机更新"]
 T --> MGR["主管查看共享进度"]
```
