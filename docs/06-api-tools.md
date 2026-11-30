# REST API 与内部工具契约

## Phase 6 评测和 MCP 调用

架构选择仅由本地评测执行器传给后台 Runner。评测使用现有认证、运行和审批接口。MCP 客户端在正常调用中完成协议初始化，再按白名单调用已知工具，并用与服务端共享的结果模型校验响应。保留显式发现入口，以及工具协议返回异常时的发现检查。服务端继续核验身份、运行状态、参数和审批凭据。

Trace 不含原始请求体、工具参数、响应正文或认证凭据。审批和生成使用独立计时。命令和结果见 [Phase 6 实施报告](17-phase6-implementation-report.md)。

## Phase 5 MCP 和 Agent 事件

独立服务提供 `GET /health` 和 Streamable HTTP `/mcp`。官方 SDK 提供 `initialize`、`tools/list` 和 `tools/call`。调用端使用受众为 `sales-crm-mcp`、短时有效的服务端签名凭据，绑定用户会话、运行、对话、执行者和可选审批 ID。服务根据持久化会话与 CRM 权限确定访问范围。服务仅绑定本机，传输校验 Host 和 Origin。请求使用按主体固定窗口限流，工具响应与日志使用脱敏错误码。

| 工具 | 参数 |
| --- | --- |
| `crm_search_customers` | `name`，精确客户名称 |
| `crm_get_customer_profile` | `customer_id` |
| `crm_get_customer_context` | `customer_id`，可选 `selected`，含 `kind` 与 `id` |
| `crm_list_contacts`、`crm_list_opportunities`、`crm_list_activities`、`crm_list_tasks` | `customer_id`，可选 `limit` 与 `after` |
| `crm_get_contact_detail`、`crm_get_opportunity_detail`、`crm_get_activity_detail`、`crm_get_task_detail` | `identity` |
| `crm_create_followup_task_after_approval` | `approval_id`，仅审批执行节点可见和调用 |

成功返回结构化 `data`，业务失败返回 `status`、`error_code`、`message`。MCP 参数使用 UUID 和分页边界校验。运行详情返回 `agents`，SSE 新增 `agent` 事件，载荷含 `agent_name`、`status`、可选 `duration_ms`、`tool_name`、`evidence_count` 与 `error_code`。批准入口沿用原预览版本和载荷哈希。重试已批准的任务时传入原 `reviewed_version`。

## Phase 4 已实现 API

|方法与路径（前缀 `/api/v1`）|用途|
|---|---|
|`POST /agent/runs`|复用统一入口。新意图接受 `visit` 或 `followup`，可关联 `customer_id` 和 `opportunity_id`。跟进输入在 `meeting_content` 与 `activity_id` 中择一。|
|`GET /agent/runs`|可重复传入 `intent`，按授权客户、对话与游标查看历史。|
|`GET /agent/runs/{id}`、`GET /agent/runs/{id}/events`|查看运行与授权草稿。SSE 在等待人工审批时结束当前连接。|
|`GET /agent/runs/{id}/timeline`|查看持久化时间线及审批事件。|
|`PATCH /agent/runs/{id}/draft`|按 `version` 更新 `visit_plan` 或 `email_draft`。|
|`POST /agent/runs/{id}/regenerate`|从授权原始输入建立新运行。`?draft=email` 只重新生成邮件草稿。|
|`GET /approvals`、`GET /approvals/{id}`|状态、客户、操作类型及运行筛选。详情提供差异、来源、执行结果和审计。|
|`PATCH /approvals/{id}`|提交 `version` 和操作允许的 `parameters`，刷新审批预览。|
|`POST /approvals/{id}/approve`|提交 `version` 和 `payload_hash`，使用同一确认重试可返回已提交的执行结果。|
|`POST /approvals/{id}/reject`、`POST /approvals/{id}/cancel`|按版本拒绝或取消。拒绝时提供 `reason`。|

CRM 工具白名单包含创建跟进任务、更新商机阶段、更新商机备注、创建沟通记录。参数只从服务器审批记录解析，恢复调用由审批服务发起。401 用于登录失效，403 用于角色限制，404 隐藏不可访问对象，409 对应版本、状态及过期冲突，422 对应参数或缺少必填确认，429 对应工作台请求频率限制，503 对应暂不可用的服务。

## Phase 3 实际 API

沿用 `/api/v1`、Cookie 认证及 `X-CSRF-Token`。JSON 返回 `{data, request_id}`。不可访问的实体、文档、运行使用 404。

|方法及路径|行为|
|---|---|
|GET /ai/config|查看聊天模型、向量和知识库的配置状态。|
|POST /ai/config/check|管理员探测结构化生成、流式 Chat Completions 和向量维度。|
|POST /documents|管理员 multipart 上传 `file`、`visibility`，返回 202。|
|GET /documents|按角色可见范围分页，接受 `after`、`limit`。|
|GET /documents/{id}|查看状态、版本、错误与元数据。|
|POST /documents/{id}/reprocess|管理员传 `{version}`，重新提取和嵌入。|
|POST /documents/{id}/archive|管理员传 `{version}`，归档文档。|
|DELETE /documents/{id}|管理员传 `{version}`，永久删除已归档或清理中的文档。|
|GET /documents/{id}/chunks/{chunk_id}|传 `content_version` 查看授权原文。内容版本变更返回 410。|
|POST /knowledge/search|传 `{query, top_k?}` 查相关片段和分数。|
|POST /agent/runs|传 `query`、可选 `intent`、`customer_id`、`conversation_id`，返回 202。|
|GET /agent/runs|本人历史，支持 `customer_id`、`conversation_id`、`limit`、`after`。|
|GET /agent/runs/{id}|状态、耗时、Token、脱敏错误与结果快照。|
|POST /agent/runs/{id}/input|在待消歧状态传 `{customer_id}`。|
|POST /agent/runs/{id}/cancel|取消本人待执行、执行中或待选择的运行。|
|GET /agent/runs/{id}/events|SSE，支持 `Last-Event-ID` 或 `after`。|

SSE 发送 `status`、`progress`、`section`、`done` 与 `error`。段落事件带序号、文本及引用，结束事件返回当前授权下的快照。浏览器使用自动重连和执行详情恢复。

内部只读工具输入均为客户 UUID，actor 由会话注入。 `get_customer_profile` 返回客户档案；`list_customer_contacts`、`list_customer_opportunities`、`list_customer_activities`、`list_customer_tasks` 返回有界记录页；`get_customer_context` 汇总资料和来源版本。CRM 权限失败使用既有 403 或 404。

## Phase 1 规划参考

以下章节记录原设计及后续规划，Phase 3 的运行契约以上文为准。

仅设计，不实现。前缀 `/api/v1`；JSON snake_case；UUID；时间 RFC3339，金额返回十进制字符串。Cookie会话+写请求CSRF；除登录外均需活跃用户。actor由服务端注入。路径中的对象不可见等同404。响应对象不含密码、storage_key、向量或内部prompt。

## 1. 统一格式与类型

成功：`{"data":{},"request_id":"uuid"}`；分页：`{"data":{"items":[],"next_cursor":null},"request_id":"uuid"}`。默认limit=20，上限100，cursor是不透明服务端游标，排序created_at DESC,id DESC。创建201；启动任务202；归档200返回id/archived_at/version。PATCH必须version；GET详情返回version。错误：`{"error":{"code":"VERSION_CONFLICT","message":"数据已更新，请重新加载","details":{}},"request_id":"uuid"}`。

数据库映射已改为MySQL 8.0.37：API的UUID依然是标准字符串，数据库CHAR(36)；amount使用DECIMAL(18,2)/Python Decimal并输出字符串，输入多于两位小数或越界422；带时区时间转UTC写DATETIME(6)，读取附UTC。version条件更新冲突409；邮箱唯一冲突409 EMAIL_EXISTS，按大小写不敏感约束识别。跨客户外键、负责人权限和归档限制由服务校验，不向用户暴露驱动异常/SQL/连接串。RAG逻辑接口不因物理存储待选型而改变；响应、SSE、errors与工具结果禁止含任何密钥。

共同错误E：401 SESSION_REQUIRED、403 FORBIDDEN/CSRF_INVALID、404 NOT_FOUND、409 VERSION_CONFLICT、422 VALIDATION_ERROR、429 RATE_LIMITED、503 SERVICE_UNAVAILABLE；无权访问的业务对象一律404，角色级禁止用403。每个接口下列“错误”包含E中适用项及额外错误。无数据列表200空数组。未知字段422，不将原始异常返回客户端。

|DTO|字段|
|---|---|
|User|id,email,display_name,role,manager_id?,is_active,version（不返回password_hash）|
|Customer|id,name,industry?,summary?,owner_id,version,created_at,updated_at,archived_at?|
|Contact|id,customer_id,name,title?,email?,phone?,version,archived_at?|
|Opportunity|id,customer_id,owner_id,title,amount,currency,stage,expected_close_date?,version,archived_at?|
|Activity|id,customer_id,opportunity_id?,created_by,type,content,occurred_at,version,archived_at?|
|Task|id,customer_id,opportunity_id?,source_activity_id?,title,description?,assignee_id,created_by,due_at,status,origin,approval_id?,approval_item_id?,version,archived_at?|
|Document|id,name,mime_type,size_bytes,status,content_version,embedding_profile?,error_code?,version,created_at,archived_at?|
|Source|kind:crm/document,entity_type?,entity_id?,record_version?,document_id?,chunk_id?,content_version?,locator?,excerpt?|
|Run|id,conversation_id,customer_id?,intent,status,result?,error?,metrics,created_at,finished_at?（不含checkpoint正文）|
|Approval|id,run_id,customer_id,operation,payload,payload_hash,version,status,expires_at,reason?,result?|

字段默认值、范围、状态转换以 [数据模型](05-data-model.md) 与 [PRD](01-PRD.md) 为共同约束。需要理由的阶段转换 reason 仅进入audit，不是opportunities新字段。联系人和活动完整DTO仅对可读客户返回。API传入origin/approval_id/created_by一律拒绝；手工任务由服务设manual，AI来源仅审批执行器可设置。

## 2. 接口目录

权限简称：L活跃登录；CR客户可读；CW客户可写（sales本人/manager直属范围）；AD管理员；RO运行所属用户；AP审批发起人。引用角色不意味着跳过对象scope。

|方法 / 路径|用途|请求|响应 data|权限|需求|错误|
|---|---|---|---|---|---|---|
|`POST /auth/login`|登录|email,password|200 User；Set-Cookie|公开，限流|FR-01|401凭证错误；429|
|`POST /auth/logout`|撤销会话|CSRF|200 {logged_out:true}|L|FR-01|E|
|`GET /auth/me`|当前身份|无|User + csrf_token|L|FR-01|E|
|`POST /auth/permissions/check`|前端能力提示|action,entity_type,entity_id?|{allowed:boolean}；只作UI提示，操作仍鉴权|L|FR-01|E；不可见对象返回allowed=false|
|`GET /users`|用户管理列表|cursor,limit|分页User|AD|FR-01|E|
|`POST /users`|新建用户|email,display_name,password,role,manager_id?|201 User|AD|FR-01|E；409 EMAIL_EXISTS|
|`PATCH /users/{id}`|停用/编辑/重置密码|version,display_name?,is_active?,role?,manager_id?,password?|User；停用撤销会话|AD|FR-01|E；409仍有负责客户/最后管理员|
|`GET /customers`|客户列表/消歧|q?,owner_id?,cursor,limit|分页Customer（scope内）|CR|FR-01/02|E|
|`POST /customers`|新建客户|name,industry?,summary?,owner_id?|201 Customer|销售/主管|FR-01|E|
|`GET /customers/{id}`|客户详情|id|Customer|CR|FR-01/02|E|
|`PATCH /customers/{id}`|编辑/主管转交|version,name?,industry?,summary?,owner_id?|Customer|CW；转交限主管直属范围|FR-01|E；409转交使子对象负责人无权限|
|`DELETE /customers/{id}`|归档客户|version|归档结果|CW|FR-01|E|
|`GET /customers/{id}/contacts`|联系人列表|cursor,limit|分页Contact|CR|FR-01|E|
|`POST /customers/{id}/contacts`|新建联系人|name,title?,email?,phone?|201 Contact|CW|FR-01|E|
|`PATCH /contacts/{id}`|编辑联系人|version,name?,title?,email?,phone?|Contact|CW|FR-01|E|
|`DELETE /contacts/{id}`|归档联系人|version|归档结果|CW|FR-01|E|
|`GET /opportunities`|商机列表|customer_id?,stage?,owner_id?,cursor,limit|分页Opportunity|CR|FR-01|E|
|`POST /opportunities`|新建商机|customer_id,title,amount?,owner_id?,expected_close_date?|201 Opportunity；初始needs_confirmed|CW|FR-01|E|
|`GET /opportunities/{id}`|商机详情|id|Opportunity|CR|FR-01|E|
|`PATCH /opportunities/{id}`|修改基本资料|version,title?,amount?,owner_id?,expected_close_date?|Opportunity|CW|FR-01|E|
|`PATCH /opportunities/{id}/stage`|更新阶段|version,stage,reason?|Opportunity|CW；终态重开仅主管|FR-01|E；409 INVALID_TRANSITION|
|`DELETE /opportunities/{id}`|归档商机|version|归档结果|CW|FR-01|E|
|`GET /activities`|查询沟通|customer_id,type?,since?,cursor,limit|分页Activity|CR|FR-01/02|E|
|`POST /activities`|保存纪要/沟通|customer_id,opportunity_id?,type,content,occurred_at|201 Activity|CW|FR-01/05|E|
|`PATCH /activities/{id}`|编辑沟通|version,content?,type?,occurred_at?|Activity|CW|FR-01|E|
|`DELETE /activities/{id}`|归档沟通|version|归档结果；相关pending提案失效|CW|FR-01|E|
|`GET /tasks`|任务列表|customer_id?,assignee_id?,status?,due_before?,cursor,limit|分页Task|CR|FR-01/06|E|
|`POST /tasks`|手工新建任务|customer_id,title,description?,assignee_id,due_at,opportunity_id?,source_activity_id?|201 Task origin=manual|CW|FR-01|E|
|`PATCH /tasks/{id}`|修改标题/分派/截止|version,title?,description?,assignee_id?,due_at?|Task|CW|FR-01|E；409终态不可编辑|
|`PATCH /tasks/{id}/status`|任务状态|version,status|Task|CW|FR-01|E；409 INVALID_TRANSITION|
|`DELETE /tasks/{id}`|归档任务|version|归档结果|CW|FR-01|E|
|`GET /customers/{id}/assignable-users`|任务可选负责人|id|{items:[{id,display_name}]}，仅可访问此客户者|CW|FR-01/05|E|
|`POST /documents`|上传文档|multipart file|202 Document uploaded|AD|FR-03|E；413超限；415类型；409重复附现有id|
|`GET /documents`|文档列表|status?,cursor,limit|分页Document；销售仅ready未归档|L|FR-03|E|
|`GET /documents/{id}`|文档状态与信息|id|Document|AD或ready文档读取者|FR-03|E|
|`POST /documents/{id}/reprocess`|失败文档重处理|version|202 Document processing|AD|FR-03|E；409非failed|
|`DELETE /documents/{id}`|归档并停止检索|version|归档结果|AD|FR-03|E|
|`GET /documents/{id}/chunks/{chunk_id}`|引用原文定位|content_version|{document_id,chunk_id,content,locator,content_version}|L且ready未归档|FR-03/04|E；410来源版本已移除|
|`POST /knowledge/search`|检索不生成回答|query,top_k<=10|{items:[Source+score]}|L|FR-03|E；503 KNOWLEDGE_UNAVAILABLE|
|`POST /agent/runs`|启动工作流|intent?,query,conversation_id?,customer_id?,activity_id?,visit_date?,goal?|202 Run；缺intent时先分类|L且相关CR|FR-02/03/04/05|E；409 CONVERSATION_OWNERSHIP；422意图参数缺失|
|`GET /agent/runs`|历史执行结果|conversation_id?,cursor,limit|分页Run（只含所属运行）|RO|FR-02/04/05|E|
|`GET /agent/runs/{id}`|执行状态/最终结果|id|Run；重新校验结果CRM来源可见性|RO|FR-02/04/05/06|E|
|`GET /agent/runs/{id}/events`|SSE执行事件|Last-Event-ID?|text/event-stream，见下|RO|FR-02/04/05/06|E；连接前校验|
|`POST /agent/runs/{id}/input`|客户消歧/补日期人员|expected_status,customer_id? 或 task_suggestions/visit_date|202 Run|RO且重新CR/CW|FR-02/04/05|E；409非等待状态|
|`GET /approvals`|待审及历史|status?,cursor,limit|分页Approval|AP|FR-06|E|
|`GET /approvals/{id}`|预览/执行结果|id|Approval；复查客户可见性|AP且CR|FR-06|E|
|`PATCH /approvals/{id}`|修改任务提案|version,payload,reason?|Approval 新version/hash；只限pending|AP且CW|FR-06|E；409状态冲突|
|`POST /approvals/{id}/approve`|批准且原子执行|version,payload_hash|{approval_id,status:succeeded,task_ids,replayed}|AP且CW|FR-06|E；409版本/期限；422失效参数|
|`POST /approvals/{id}/reject`|拒绝|version,reason|Approval rejected|AP|FR-06|E；409已终态|
|`GET /audit-logs`|审计查看|approval_id?,entity_id?,cursor,limit|分页脱敏AuditLog|AD；发起人只可看自己审批关联摘要|FR-06|E|

### Phase 2 CRM 补充接口

CRM 列表、编辑表单与详情需要授权范围内的负责人名称和单条查询。阶段二补充 `GET /customers/owner-options`（销售本人，主管本人及直属销售）、`GET /contacts/{id}`、`GET /activities/{id}`、`GET /tasks/{id}`。阶段二新增的具体接口及安全边界见 [阶段二报告](13-phase2-implementation-report.md)。阶段和状态通过各自的转换接口修改，归档继续使用携带 JSON `version` 的 DELETE。

## 3. AI 与审批复杂示例

启动：
```json
{"intent":"meeting_followup","query":"根据纪要生成邮件草稿和任务建议","customer_id":"11111111-1111-4111-8111-111111111111","activity_id":"22222222-2222-4222-8222-222222222222"}
```

销售跟进输出示意（模拟数据；UUID仅为示例）：
```json
{
  "data": {
    "id":"33333333-3333-4333-8333-333333333333",
    "status":"awaiting_approval",
    "result": {
      "email_draft":{"subject":"华星科技需求沟通跟进","body":"您好，以下内容待销售核对后自行使用。"},
      "approval_id":"44444444-4444-4444-8444-444444444444"
    }
  },
  "request_id":"55555555-5555-4555-8555-555555555555"
}
```

审批 payload 的唯一格式，PATCH不得携带执行结果或身份：
```json
{
  "version":1,
  "payload": {
    "tasks":[{
      "item_id":"66666666-6666-4666-8666-666666666666",
      "customer_id":"11111111-1111-4111-8111-111111111111",
      "source_activity_id":"22222222-2222-4222-8222-222222222222",
      "title":"提供协同平台实施说明",
      "description":"以已发布产品资料为依据",
      "assignee_id":"77777777-7777-4777-8777-777777777777",
      "due_at":"2026-11-24T18:00:00+08:00"
    }]
  }
}
```

PATCH后重新GET预览并取得payload_hash；approve请求是 `{"version":2,"payload_hash":"服务端返回的64位sha256"}`。规范化规则：按键排序、UTF-8、无多余空格、保持数组顺序；批准hash只用于绑定预览，不能代替权限。重复批准相同已执行version/hash返回原task_ids与replayed=true，不同参数409。操作 ID 本身就是幂等作用域，不要求客户端随机幂等键控制是否重写。

run input只用于 awaiting_customer/awaiting_input：选择客户必须属于当前重新查询候选；task_suggestions走与审批相同schema，服务端建立提案。没有开放HTTP“任意工具执行”接口，也没有不受控Command resume入口。

拜访结果 `visit_plan` 字段固定为 customer_background, known_needs, opportunity_stage, visit_objectives, discussion_topics, suggested_questions, related_products, potential_objections, unknowns, sources。客户分析为 facts/needs/risks/unknowns/sources；问答为 answer/sources/insufficient_evidence。

## 4. SSE

```text
id: 12
event: run.status
data: {"run_id":"示例ID","seq":12,"status":"awaiting_approval","approval_id":"示例审批ID"}

```

事件类型 run.status、tool.started、tool.completed、generation.completed、approval.required、run.completed、run.failed、resync；状态事件不流出原始模型思考、隐藏prompt或工具敏感参数。15s heartbeat；断线重连携带Last-Event-ID。只发已提交事件，seq与events更新事务原子；超500条返回resync，要求GET当前状态。用户停用/权限变化时关闭流；最终生成内容通过GET run再次鉴权，不直接无限转发provider token。

## 5. 工具契约（内部，不是 MCP）

通用调用：`tool(params, runtime_context)`；runtime_context 的 actor/run_id/deadline 由控制器提供，不能出现在LLM可编辑schema。只读工具均无写入副作用、无需人工审批；其权限仍强制检查。

|名称|参数结构|返回结构/数据源|权限|错误|副作用/审批|
|---|---|---|---|---|---|
|get_customer_profile|{customer_id:UUID}|{customer:Customer,sources:[Source]} / CustomerService|CR|NOT_FOUND,TIMEOUT|只读/否|
|list_customer_contacts|{customer_id,cursor?,limit:20}|{items:[Contact],next_cursor,sources} / ContactService|CR|NOT_FOUND,VALIDATION_ERROR,TIMEOUT|只读/否|
|list_customer_activities|{customer_id,since?,cursor?,limit:20}|{items:[Activity],next_cursor,sources} / ActivityService|CR|同上|只读/否|
|list_customer_opportunities|{customer_id,stage?,cursor?,limit:20}|{items:[Opportunity],next_cursor,sources} / OpportunityService|CR|同上|只读/否|
|search_product_knowledge|{query:string,top_k:5}|{items:[{document_id,chunk_id,content_version,locator,excerpt,score}]} / KnowledgeService|L+ready文档|KNOWLEDGE_UNAVAILABLE,TIMEOUT|只读/否|
|create_followup_task|{approval_id:UUID,approval_item_id:UUID}|{task_id,status,replayed} / ApprovalService→TaskService|内部批准执行上下文+CW|APPROVAL_REQUIRED,VERSION_CONFLICT,NOT_FOUND|写入/是|

写工具只能在锁定审批事务内使用。模型不提供title/assignee等自由写参数；这些来自当前批准payload。对外提案不是写工具。MCP增强阶段仅适配此契约，同时保留认证、scope和审批，不将MCP当权限边界。
