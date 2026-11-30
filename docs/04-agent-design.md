# Agent 工作流设计

## Phase 6 对照状态图

Simple 在明确任务类型或绑定客户的拜访请求下执行确定性路由，直接使用现有 CRM、知识服务和 Phase 4 销售图。Multi 继续承担生产入口，保留现有分类、调度和三次委派上限。对照组为依据现有代码和阶段文档重建的 Phase 3/4 工作流。工作区缺少 Git 元数据，历史状态图的逐行一致性无法验证。

在相同权限和虚构数据下分别生成工作流、节点、Supervisor、专业 Agent、模型与工具 Trace。RAG 仅记录查询字节数、配置和授权后命中的文档及片段 ID。

## Phase 5 Supervisor 与委派

```mermaid
flowchart TD
    Q[认证后的请求] --> I[Supervisor 路由]
    I -->|CRM| C[客户洞察]
    I -->|知识问答| K[产品知识]
    I -->|明确的销售工作流| S[销售工作流]
    C -->|综合匹配或自然语言拜访| K
    C -->|客户分析| V[汇总与校验]
    K -->|协作拜访| S
    K -->|产品问答或匹配| V
    S -->|Phase 4 结构校验| O[返回销售产物或等待审批]
    V --> F[返回答案与引用]
```

| 执行者 | 能力范围 |
| --- | --- |
| 客户洞察 | CRM MCP 只读工具 |
| 产品知识 | 按用户权限检索知识库 |
| 销售工作流 | Phase 4 销售子图，生成产物、邮件草稿与待审批提案 |
| Supervisor | 路由、委派、整合与输出校验 |
| 审批执行节点 | 单个批准记录绑定的 CRM MCP 跟进任务工具 |

一次执行最多委派 3 个专业 Agent，单个 Agent 最多执行 1 次，无自动委派重试。图递归上限为 12，Phase 4 结构化生成保持原有的一次格式修复。Agent 时限默认 120 秒，外部模型调用使用剩余预算和供应商超时中的较小值。MCP 默认 15 秒并对整个协议交换设置时限。CRM 和 RAG 内容只作为证据输入，输出校验保留事实、推断和引用。发生错误时记录 Agent 状态并终止当前执行。

## Phase 4 路由、恢复和工具

统一入口保留客户分析、知识问答及综合查询，新增 `visit_preparation`、`meeting_summary`、`sales_followup`、`email_draft`、`action_proposal`。专用表单明确指定意图及客户时跳过模型分类。存在同名客户时继续使用授权候选选择流程。

生成节点使用 Pydantic 结构和一次格式修复重试。CRM 与会议事实、产品引用须匹配现有来源。推断、建议和未知字段分开呈现。负责人及截止时间缺少逐字证据时留空。邮件采用受控文本和基于纪要的语境选择，收件人只从当前可读 CRM 联系人中解析。

审批子图在 `wait_for_approval` 调用 `interrupt()`。授权接口锁定运行和审批记录后创建内部 `Command(resume=approval_id)`。决定节点从服务端读取批准内容、审核身份、来源版本、资源版本和幂等记录。一次恢复处理一项决定，仍有 pending 时再次中断。审批校验失败会回滚 CRM 副作用并记录失败原因。瞬时数据库或审计写入失败会回滚当前决定和恢复点，可用原预览重试。

## Phase 3 已实现工作流

`SalesAgentState` 维护用户、对话、运行、问题、意图、客户、上下文、知识片段及结果。状态位于单次 LangGraph 执行内。MySQL `agent_runs` 负责状态与结果恢复。同名客户选择只暂存授权候选，选定后从已确认客户重新进入工作流。

|意图|节点路径|
|---|---|
|customer_analysis|classify_intent → resolve_customer → load_customer_context → prepare_context → generate_answer → validate_answer → finalize_response|
|knowledge_qa|classify_intent → retrieve_knowledge → prepare_context → generate_answer → validate_answer → finalize_response|
|combined_query|读取客户上下文后检索知识，再生成和校验结果。|

自然语言分类采用结构化 JSON。客户名必须逐字出现在问题中，CRM 服务只在权限内查找精确名称，多条候选由销售选择。直接使用客户 ID 同样要通过鉴权。工具分别读取客户档案、联系人、商机、沟通和任务，并计算最近沟通时间和商机数量。联系人邮箱及电话留在 CRM。销售和主管继承现有本人及团队权限。

用户问题、CRM 内容及检索文档在独立 JSON 消息中传入。模型没有可执行工具。生成采用可逐段解析的结构化 JSON。事实可用来源和原文编号由服务器填入正文，直接摘录也须逐字匹配原文。产品问答可引用事实和说明资料不足。推断与建议独立标记，产品匹配使用 CRM 和知识来源。引用校验覆盖结构、权限、来源版本及逐字摘录。建议质量及证据充分性通过评测检查。

每条通过校验的段落立即进入 SSE。单段校验失败时省略该段并提示，整体结构损坏时执行失败。涉及多条来源的事实由后端展示对应原文。工作流保留最新沟通及匹配结论引用的产品原文。CRM 查询成功而模型失败时可保留授权摘要。模型 API 跟踪关闭，普通日志记录能力、耗时、状态和脱敏错误码。

LangGraph Workflow Controller + Deterministic Tools + On-demand AI Capabilities。设计不是实现；不要求请求逐一通过多个 Agent。

## Phase 1 规划参考

以下章节记录原设计及后续规划，Phase 3 的运行契约以上文为准。

## 1. Controller 与状态

入口优先接受显式 intent（UI 快捷操作）；明确的 CRM 查询用规则及参数路由。仅含糊自然语言使用一次轻量分类调用，失败要求用户选择。所有模型调用受同一预算约束。controller 负责分类、消歧、条件边、状态、结果校验、异常、interrupt/resume。

下列为契约草图，不是可执行工作流：

```python
class SalesAgentState(TypedDict):
    run_id: str
    user_id: str                  # 由会话生成，仅作追踪；权限每次重新解析
    conversation_id: str          # 同一会话只允许所属用户读取
    user_query: str
    intent: Literal['crm_query','customer_analysis','rag_qa','visit_plan','meeting_followup']
    customer_id: str | None
    customer_candidates: list[dict]  # 仅限可见摘要
    customer_context: dict          # 带对象id、version、来源
    retrieved_documents: list[dict] # document_id/chunk_id/version/locator/text
    analysis_result: dict | None
    generated_content: dict | None
    pending_action: dict | None     # approval_id/version/hash，无执行授权凭据
    approval_status: str | None
    execution_result: dict | None
    errors: Annotated[list[dict], operator.add]
    status: str
    llm_calls: int
    input_tokens: int
    output_tokens: int
    deadline_at: str
```

仅 errors 使用 append reducer，其他字段默认覆盖；不无限累加原文/messages。独立 run 用 thread_id=run_id，conversation_id 仅用于用户历史分组。checkpoint 包含敏感上下文，按运行所属用户鉴权、限制保存期限。恢复时不能信任 state.user_id 的历史权限。传入 runtime context 的 Actor 由服务器解析，工具参数不暴露 actor_id。

数据库调整后CRM/审批/审计使用MySQL 8.0.37；checkpoint持久化适配器在Phase 3验证，不能沿用旧数据库专用saver，也不假定官方提供MySQL实现。优先评估受维护兼容实现，否则按BaseCheckpointSaver协议适配并由Alembic管理独立表；恢复、pending writes、版本和线程隔离必须验证。向量存储独立待选型，不改变工具契约或本文件条件工作流。LLM Key仅在后端环境，绝不传入state、checkpoint、前端或普通日志。

run 状态：queued、running、awaiting_customer、awaiting_input、awaiting_approval、succeeded、failed、rejected、expired、cancelled。人工等待不占主动计算90秒预算；恢复分配剩余计算预算，不重置调用额度。

## 2. 工具约束

所有工具输入使用 Pydantic，禁止额外字段；输出有限字段及 sources；错误为 code/message/retryable/request_id，不带 SQL 或密钥。客户子对象继承客户权限；所有查询在 DB 查询阶段过滤，不是先取全量再遮挡。

|工具|输入|输出|错误 / 权限 / 副作用|
|---|---|---|---|
|get_customer_profile|customer_id UUID|customer DTO+source|404不可见；客户可读；只读|
|list_customer_contacts|customer_id,cursor?,limit<=100|items,next_cursor|404/422；客户可读；只读|
|list_customer_activities|customer_id,since?,cursor?,limit|沟通DTO/来源|404/422；客户可读；只读|
|list_customer_opportunities|customer_id,stage?,cursor?,limit|商机DTO/来源|404/422；客户可读；只读|
|search_product_knowledge|query<=2000,top_k<=10|chunks/document_id/locator/score|KNOWLEDGE_UNAVAILABLE或空集；活跃用户+ready文档；只读|
|create_followup_task|approval_id,approval_item_id|task_id,status,replayed|APPROVAL_REQUIRED/409/404；仅服务执行器、当前批准参数；写入、必须审批|

客户消歧由 CustomerService.search_visible_candidates 内部函数完成，不授权模型模糊匹配后任意选取。create_followup_task 不接收自由任务正文；它从锁定的审批快照取参数，内部批准执行上下文只能由 ApprovalService 构造。批次内循环调用共享同一事务，不允许工具自行 commit。更多 JSON 契约见 [06](06-api-tools.md)。

## 3. 按需 AI 能力

|能力|输入|结构化输出|调用场景|
|---|---|---|---|
|Customer Analysis|CRM上下文|facts[],needs[],risks[],unknowns[],sources[]|客户分析|
|Sales Strategy|需求、商机、知识|matches[],goals[],objections[],unknowns[]|拜访需复杂匹配时；简单时与下一节点合并|
|Visit Plan Generation|上下文及匹配|十字段 visit_plan 与引用|拜访准备|
|Meeting Follow-up|纪要、用户指定日期/人员|needs,decisions,email_draft,task_suggestions|会后跟进|

提示词边界：系统规则与检索文本分隔；产品资料和纪要都是数据，不具备工具授权。结构化 JSON 经 schema 校验，引用 ID 必须属于已取证据。高风险事实显示原文便于人工复核。没有无限自主循环或任意代码执行。

## 4. 六类状态图

### 4.1 简单 CRM 查询
```mermaid
flowchart LR
 A[开始与鉴权] --> B[确定性意图]
 B --> C[消歧客户]
 C --> D[确定性工具]
 D --> E[格式化结果]
 E --> F[完成 无LLM]
```

### 4.2 客户分析
```mermaid
flowchart TD
 A[分析意图] --> B{客户唯一}
 B -->|否| C[interrupt 等待选择]
 C --> D[校验选择并重新鉴权]
 B -->|是| D
 D --> E[CRM工具收集]
 E --> F[Customer Analysis]
 F --> G[校验结构与来源]
 G --> H[完成或明确降级]
```

### 4.3 RAG 问答
```mermaid
flowchart LR
 A[问题] --> B[权限与ready过滤]
 B --> C[检索]
 C --> D{证据充分}
 D -->|否| E[说明无法回答]
 D -->|是| F[基于证据生成]
 F --> G[引用校验]
 G --> H[答案与原文入口]
```

### 4.4 拜访方案
```mermaid
flowchart LR
 A[确认客户 日期] --> B[CRM上下文]
 B --> C[产品检索]
 C --> D[按需Sales Strategy]
 D --> E[Visit Plan Generation]
 E --> F[十字段及引用校验]
 F --> G[完成]
```

### 4.5 纪要跟进
```mermaid
flowchart TD
 A[授权会议纪要] --> B[Meeting Follow-up]
 B --> C[草稿与任务建议]
 C --> D{参数完整}
 D -->|否| E[interrupt 等待补充]
 E --> C
 D -->|是| F[创建pending审批]
 F --> G[interrupt 等待人工]
```

### 4.6 审批与恢复
```mermaid
flowchart TD
 A[awaiting_approval] --> B{人工决定}
 B -->|修改| C[新version与hash并重新预览]
 C --> A
 B -->|拒绝| D[rejected]
 B -->|过期| E[expired]
 B -->|批准| F[服务事务鉴权与幂等执行]
 F --> G{事务成功}
 G -->|否| H[pending与可重试错误]
 H --> A
 G -->|是| I[持久化succeeded及task_ids]
 I --> J[Command resume 只读结果]
 J --> K[总结]
```

LangGraph interrupt 节点恢复时可能从节点开头重新执行。中断前不产生不可幂等业务副作用；pending approval 建立采用 UNIQUE(run_id, action_seq)，重复返回同一条。批准事务先提交，Command(resume=...) 只载入审批 ID，再从服务读可信结果，不能让客户端 resume 内容授权写入。用户选择/补充通过 run input API；拒绝与过期同步 run 状态。

## 5. 安全、重试与回退

|风险|强制措施|
|---|---|
|越权|每工具服务端 Actor/scope、客户及子对象一致性校验；不能只靠 prompt|
|参数污染|Pydantic extra=forbid、UUID/enum/长度校验，服务补权限上下文|
|注入|检索/纪要隔离为不可信数据；无任意网络、SQL、shell 工具；不允许文档改变审批与权限|
|幻觉|事实/推断分离，引用集合校验、缺失声明，失败降级|
|超时|工具5s/检索10s/LLM30s/run主动90s；最多4次LLM含分类与修复|
|重试|只读瞬时错误最多2次，退避0.5s/1s；LLM最多1次重试且计预算；非瞬时不重试|
|重复写入|审批版本/hash、行锁、唯一约束、同事务审计，不依赖图“恰好一次”|
|恢复失效|展示数据库最终结果；checkpoint失败只影响总结，不能重复建任务|
|数据外发|发模型前最小化字段，移除联系方式/秘密；真实企业接入前确认数据处理政策|
|日志泄露|只记工具名/ID/耗时/错误码/usage，不默认记录完整prompt和纪要|

测试需覆盖工具参数伪造、跨客户 activity_id、撤权后恢复、拒绝后重放及恶意资料。评测计划见 [08](08-acceptance-roadmap.md)。
