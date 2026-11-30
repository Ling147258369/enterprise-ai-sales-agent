# 系统架构设计

## Phase 6 本地评测与追踪

评测执行器通过认证后的应用入口使用虚构 CRM 和知识夹具。Simple 使用独立条件状态图直连 CRM 与 RAG，Multi 使用现有 Supervisor、专业 Agent 与本机 MCP。两条路径复用 Phase 4 销售图、权限和审批机制。评测默认使用新建内存 SQLite 和内存向量索引，独立 MySQL 通过现有测试库守卫显式选择。

本地结构化 Trace 使用 `trace_id`、`span_id`、`parent_span_id` 关联工作流、节点、委派、模型、CRM 工具、MCP 和 RAG。审批另起 Trace，用运行 ID 关联等待和继续执行。应用可用 `AI_TRACE_DIRECTORY` 指定受控的本地目录。详见 [Phase 6 实施报告](17-phase6-implementation-report.md)。

## Phase 5 运行架构

```mermaid
flowchart LR
    UI[React 工作台] --> API[FastAPI Agent Runs]
    API --> S[LangGraph Supervisor]
    S --> C[客户洞察]
    S --> K[产品知识]
    S --> W[销售工作流]
    C --> M[CRM MCP Client]
    M -->|Streamable HTTP| MCP[独立 CRM MCP Server]
    MCP --> CRM[CRMService]
    CRM --> R[Repository]
    R --> DB[(MySQL 8.0.37)]
    K --> RAG[Knowledge 检索]
    RAG --> V[(现有 VectorStore)]
    W --> P[Phase 4 销售子图和提案]
    P --> A[人工批准]
    A -->|批准提交后| M
    MCP -->|恢复审批子图| CRM
    S -->|状态事件和引用| API
    API -->|SSE| UI
```

MCP 配置缺省时使用现有 CRM 只读和审批路径。启用后，MCP 端点故障会显式返回错误。读操作复用 CRMService，批准后的跟进任务调用同一套审批执行和 CRMService 写入逻辑。另见 [Phase 5 实施报告](16-phase5-implementation-report.md)。

## Phase 4 运行架构

请求沿用 FastAPI Cookie、CSRF、授权范围和 SSE。销售子图读取 CRM 和现有 MongoDB RAG，模型只生成计划、纪要和建议。保存建议时建立独立审批，并持久化 LangGraph 的中断点。审批中心把经过验证的决定交给恢复图，恢复图执行确定性的 CRM Service。

恢复点采用与 CRM 同实例的 MySQL 事务，以减少存储依赖并使审批、审计、执行结果及图状态一起提交。适配器针对当前同步线性审批图保存最新 checkpoint 与 pending writes。每个运行以 run ID 为 thread ID，同一运行的决定通过 MySQL 行锁串行。LangGraph 内部写入先暂存在当前调用内，经同一事务写回 MySQL。服务重启后新进程从库加载中断点。此适配器的契约限于本项目的同步图，需要在升级 LangGraph 或采用并行子图时重新验证。

生成仍复用 Phase 3 的 API 进程任务与租约。生成期间进程退出时，用户在租约到期后重新发起。已经进入待审批的运行可从 MySQL 继续。生产规模部署可另行评估持久化任务队列。详细结果见 [实施报告](15-phase4-implementation-report.md)。

## Phase 3 运行架构

FastAPI 沿用 CRM 的 Cookie、CSRF 和权限服务。LangGraph 调用确定性的 CRM 与检索工具，LangChain 连接后端配置的 Chat Completions 和 Embeddings API。模型接收筛选后的业务字段及片段，应用校验输出后通过 SSE 发布。运行状态及短期结果保存在 MySQL 8.0.37。

### 知识存储决策

本机 MongoDB 8.2.7 为 Windows 独立部署。隔离同版本进程执行 `$vectorSearch` 得到 `31082 SearchNotEnabled`。MySQL 保存文档元数据，MongoDB 的 `document_chunks` 集合持久化分块及归一化 float32 向量。MongoDB 用 `(document_id, version, profile)` 复合索引筛选，后端用 NumPy 对授权分块进行精确余弦排序。每次从持久化集合读取向量，成本随授权分块数线性增长。VectorStore 接口可适配 FAISS 等引擎，当前方案省去独立索引的双写与恢复环节。

MySQL 依据文档状态、角色可见范围与 embedding profile 筛选，向 MongoDB 只传授权文档和版本。结果返回前再次检查。原文件按 UUID 存于 `KNOWLEDGE_ROOT/uploads/`，默认为 `data/knowledge/uploads/`。处理任务验证文件格式，运行 18 秒有界解析进程，分块、嵌入并写入 MongoDB。只有相同内容版本仍处于 processing 且持有 MySQL 行锁时才能发布 ready。重处理先撤销旧版本检索资格，再重建该文档全部分块。永久删除依次处理 MongoDB 分块、原文件和元数据，清理失败可重试。

备份时暂停新写入和处理，再导出 MySQL、MongoDB 和原文件目录，使用同一批备份标识。恢复后抽查 SHA-256、ready 版本和分块计数。MongoDB 分块缺失或 profile 变更的文档可重新处理。数据库中断后核对元数据状态和文件 UUID，检查引用后清理孤立文件。

### 执行与恢复

Phase 3 使用 API 进程内后台任务和 MySQL 持久化事件、状态、结果及租约。SSE 可按最后事件序号重连，也可通过详情恢复结果。进程中断后，未完成运行在租约到期时可重新发起，文档可由管理员重新处理。下文持久 worker 和 checkpoint 属于后续阶段设计。

## Phase 1 规划参考

以下章节记录原设计及后续规划，Phase 3 的运行契约以上文为准。

状态：未来实现方案，不是当前已部署架构。[产品边界](00-product-baseline.md) 优先。个人开发者采用模块化单体，加一个复用同代码的后台 worker，不引入微服务、消息中间件或 Kubernetes。

## 1. 技术栈与分层

|层|选型|职责|
|---|---|---|
|前端|React + TypeScript + Vite、Ant Design|CRM、AI 对话、引用、审批、运行状态；ECharts 仅在基础商机概览有明确需求时使用|
|API|Python + FastAPI + Pydantic|Cookie 认证、参数、鉴权入口、统一错误、SSE|
|业务服务|Python 服务模块|Customer/Contact/Opportunity/Activity/Task/Approval/Knowledge/User Service；强制 scope、事务、审计|
|工作流|LangGraph|路由、状态、按需生成、interrupt/resume|
|工具|内部类型化函数|只调用业务服务；无模型直连 SQL|
|数据|MySQL 8.0.37 / InnoDB / utf8mb4；SQLAlchemy 2.x + PyMySQL + Alembic|CRM、运行、审批、审计；知识逻辑实体保留，RAG物理存储Phase 3待选；本次不迁移|
|文件|本地隔离卷|原始上传文档，DB 保存元数据与安全路径；不暴露任意路径|
|后台|单 worker 轮询数据库队列|处理文档和 queued runs；锁与租约防重复领取|
|LLM|可配置云端 adapter|模型/embedding 独立配置，结构化输出、超时、usage|
|工程|pytest、Docker Compose、GitHub Actions|未来测试、部署、CI；JSON日志，后续 Langfuse；MCP 后置|

## 2. 总体图

```mermaid
flowchart TB
 UI[React Web] --> API[FastAPI 认证 校验 SSE]
 API --> SVC[业务服务 权限 事务 审计]
 API --> RUN[运行队列与状态]
 RUN --> GRAPH[LangGraph Controller]
 GRAPH --> TOOLS[类型化内部工具]
 TOOLS --> SVC
 GRAPH --> AI[按需 AI 节点]
 AI --> ADAPTER[LLM 与 Embedding Adapter]
 SVC --> DB[(MySQL 8.0.37 CRM)]
 GRAPH --> CP[(checkpoint持久化适配器 待Phase 3验证)]
 SVC --> FILE[隔离文件卷]
 WORKER[后台 worker] --> RUN
 WORKER --> SVC
 ADAPTER --> CLOUD[配置的模型供应商]
```

LangGraph checkpoint持久化适配器在Phase 3确定并验证，不使用旧数据库专用saver，不假定框架自带官方MySQL实现。优先评估受维护MySQL兼容实现，否则按BaseCheckpointSaver协议设计独立lg_checkpoint_*表（Alembic管理），通过pending writes/版本/线程隔离/恢复契约测试后采用。替代存储须另列ADR，不偷偷新增数据库依赖。运行、审批仍由业务服务管理，Agent不持数据库会话；checkpoint账号限制到对应表。单体代码边界仍需测试，不能宣称已有进程级隔离。

## 3. CRM 查询时序（FR-01/02）

```mermaid
sequenceDiagram
 participant U as 用户
 participant A as API
 participant S as CustomerService
 participant D as MySQL
 U->>A: GET customers?q=华星
 A->>S: list(actor, filters)
 S->>D: 可见owner范围内参数化查询
 D-->>S: 分页客户
 S-->>A: DTO
 A-->>U: data 与 request_id
```

## 4. RAG 数据流（FR-03）

```mermaid
flowchart LR
 A[管理员上传] --> B[类型 大小 哈希校验]
 B --> C[隔离文件与 uploaded 文档]
 C --> D[后台提取与分块]
 D --> E[Embedding]
 E --> F[(知识与向量存储 Phase 3待选型)]
 Q[授权用户问题] --> G[Query embedding]
 G --> H[版本及状态过滤的向量检索]
 F --> H
 H --> I[编号证据与不可信文本边界]
 I --> J[生成并校验引用]
 J --> K[答案 原文定位 无证据提示]
```

默认分块约600 token、重叠100、top_k=5、候选20，仅为待调优假设。向量存储与索引在Phase 3能力验证后确定，不依赖CRM引擎提供向量检索。MongoDB仅候选，需核验Server版本、部署能力和额外搜索组件，同时比较其他方案；本机安装不等于具备所需能力。引用验证 chunk 必在检索集合且 document ready；数值事实仍需评测，不能只靠合法 ID 保证事实正确。embedding profile=(provider,model,dimension,version) 必须统一；变更按最终存储创建新集合/索引或重建整批，禁止混用维度。documents/document_chunks与引用逻辑不变；若元数据和向量分离，用版本状态机和可重试补偿清理，全部发布后才ready，不假定跨存储ACID事务。

## 5. 审批写入时序（FR-06）

```mermaid
sequenceDiagram
 participant G as LangGraph
 participant A as ApprovalService
 participant U as 用户
 participant T as TasksService
 participant D as MySQL
 G->>A: propose(typed tasks)
 A->>D: pending + version + hash
 G->>G: interrupt 并保存checkpoint
 U->>A: approve(id, version, hash)
 A->>D: BEGIN 与审批行锁
 A->>A: 核验身份 权限 期限 参数
 A->>T: create_approved_batch(transaction)
 T->>D: tasks 唯一约束 + audit
 A->>D: approval succeeded + run result + COMMIT
 A-->>U: 既定 task_ids
 A->>G: 安排 resume（只读结果）
 G-->>U: 执行总结
```

## 6. 运行、SSE 与故障边界

POST runs 返回202；worker 通过 MySQL 8支持的FOR UPDATE SKIP LOCKED 领取，lease_until 与 heartbeat 检测崩溃。只读生成可有限重试，写入由审批事务保证。run 的 events JSON 保存不含业务全文的状态事件，seq 单调递增并限500条；SSE 断线支持 Last-Event-ID。过旧游标返回 resync 事件及状态地址，客户端重新查询，不能假装完整回放。事件从已提交 DB 状态发布；人工等待释放 worker，checkpoint 持久化。审批成功而 resume 失败，succeeded 结果仍真实有效，后台可重新恢复总结。

## 7. 关键取舍（ADR）

|决策|原因|代价与控制|
|---|---|---|
|LangGraph|显式状态、条件边、人工中断恢复便于测试|版本接口变化，Phase 3 固定依赖版本并做恢复契约测试|
|MySQL 8.0.37|复用本机服务，InnoDB支持事务/行锁/FK；统一SQLAlchemy 2.x+PyMySQL|显式处理UUID/UTC/JSON/索引映射；RAG另选型，不以CRM能力推断向量检索能力|
|服务与 Agent 解耦|CRM 独立运行，权限不依赖 prompt|增加 DTO/工具封装，换取可测试边界|
|按需 AI|简单查询不浪费模型，多节点可组合|不能用“多 Agent 数量”代替业务价值；Phase 5 再比较收益|
|MCP 后置|内部契约稳定后封装协议|暂不演示外部互操作；避免同时调试业务和协议|
|Provider adapter|配置 provider/base_url/model/timeout/token预算与独立embedding profile|供应商结构化输出差异在 adapter 处理；密钥只在服务端环境|
|模块化单体|单人可实现、事务容易一致|后续扩容前需重新评估 worker 竞争与状态事件存储|

## 8. 未来目录与交付边界

Phase 2 再建 frontend/、backend/app/{api,services,models,schemas}/、backend/tests/、migrations/；Phase 3 加 workflows/、tools/、knowledge/；Phase 5 加 mcp/；Phase 6 评测代码见 `backend/evaluation/`。本段记录 Phase 1 的目录规划。

## 9. Phase 2 数据库与安全准备

优先本机MySQL 8.0.37，不安装新服务；开发sales_copilot与独立测试sales_copilot_test按目标核验后才创建。PyMySQL同步调用不得阻塞FastAPI异步事件循环；连接使用utf8mb4、UTC会话、READ COMMITTED、pool_pre_ping及受限连接池。凭据仅来自后端环境和被Git忽略的.env；迁移与运行账号分离，不使用root。详见[安全配置](11-database-security.md)。当前只读检查，无DDL或CRUD。
