# MySQL 8.0.37 数据模型设计

## Phase 5 持久化

沿用 MySQL 8.0.37 和现有迁移版本。Agent 委派进度、错误码、耗时和工具名称写入 `agent_runs.events`，业务输出保留在 `agent_runs.result`，成功读取写入 `audit_logs`。专业节点的临时结构化上下文随图执行结束释放。普通运行中断后遵循原有租约过期机制，用户可重新发起。

MCP 启用时，人工批准、审核版本和批准载荷先提交到 `approvals`。MCP 执行事务锁定会话、运行与审批，恢复原有 `workflow_checkpoints`，将 CRM 任务、执行结果和审计一起提交。审批已提交且服务断开时保留 `approved` 状态，使用相同预览确认可安全重试。已执行记录返回原结果。

## Phase 4 迁移 `0003_phase4`

|表|实际变更|
|---|---|
|`approvals`|每条建议一行。运行、目标客户和审批人外键。保存执行类型、目标及版本、原始建议、待审批参数、批准参数、变更前值、来源、状态、审批版本、有效期、执行结果。运行与序号组合唯一，幂等键唯一。建立发起人状态及到期索引。|
|`workflow_checkpoints`|以运行 UUID 为主键和外键。JSON 快照保存最新 LangGraph checkpoint、元信息和待写入项。|
|`agent_runs`|增加 `awaiting_approval` 状态。结构化拜访方案、纪要和邮件共用现有 `result` JSON，包含草稿版本和来源。|
|`tasks`|增加 `priority` 列及值域校验。AI 来源要求审批引用，任务与审批外键及原有审批项目唯一约束一起防重复。|
|`opportunities`|增加可空 `notes`，复用原有版本控制。|
|`audit_logs`|复用已有 run ID、approval ID、请求 ID、行为、结果及脱敏变更元数据。|

审批有效期 24 小时。普通草稿按运行结果保留时间处理，审批证据及结果作为审计历史保留。恢复点和关键状态使用同一事务。原有数据库通过 Alembic 增量升级。

## Phase 3 实际数据结构

Alembic `0002_phase3` 在 `0001_crm` 后创建两张 UTF-8 InnoDB 表，沿用现有 UUID 及 UTC 约定。

|表|主要字段|索引与生命周期|
|---|---|---|
|documents|id、name、file_type、size_bytes、sha256、uploaded_by、created_at、visibility、status、version、content_version、chunk_count、embedding_profile、embedding_model、embedding_dimension、lease_until、error_code、error_message|SHA-256 唯一约束去重。状态、可见范围及 profile 索引用于检索过滤。version 用于并发更新，content_version 对应 MongoDB 分块代次。|
|agent_runs|id、user_id、conversation_id、customer_id、intent、status、step、started_at、completed_at、model_name、token_usage、duration_ms、model_duration_ms、result、result_expires_at、error_code、error_message、events、lease_until|按所有者、对话和客户查询，按过期时间索引清理。事件仅存步骤、状态和已验证段落序号。|

MongoDB 集合 `document_chunks` 存储 `_id`、`document_id`、`name`、`text`、`page`、`section`、`chunk_index`、`version`、`profile`、`embedding_model`、`dimension` 和小端 float32 BSON Binary。profile 包含供应商、服务地址、模型、维度、是否显式请求维度及 revision 的摘要。

结果默认 7 天后停止返回。运行 `python -m app.ai.maintenance` 清理到期结果与失效执行，状态和统计元数据仍可查询。查看结果时重查 CRM 记录、知识文档和当前角色。

设计契约，未创建表或迁移。CRM主库固定MySQL 8.0.37 / InnoDB / utf8mb4；SQLAlchemy 2.x + PyMySQL + Alembic。UUID由应用生成，以CHAR(36)保存；时间使用DATETIME(6)，应用统一UTC读写，界面Asia/Shanghai，API RFC3339。金额DECIMAL(18,2)，币种固定CNY。单组织不加伪多租户隔离，后续新增 organizations/organization_id 及复合约束再迁移。

## Phase 1 规划参考

以下章节记录原设计及后续规划，Phase 3 的运行契约以上文为准。

## 1. 字段约定

以下每张表均继承：id CHAR(36) PK NOT NULL（默认服务生成）；created_at DATETIME(6) NOT NULL （应用写入当前UTC）；updated_at DATETIME(6) NOT NULL （应用写入当前UTC）（服务更新）。表中“—”表示无默认值，非自动推断；FK默认ON DELETE RESTRICT / ON UPDATE RESTRICT。JSON不替代核心关系约束。DATETIME(6)不带时区，不得依赖服务器本地时间；具体映射见第6节。

users/customers/contacts/opportunities/activities/tasks/documents 另含 version integer NOT NULL DEFAULT 1（CHECK >0）和 archived_at DATETIME(6) NULL DEFAULT NULL；users 使用 is_active 停用，不以归档代替会话撤销。approvals 自带 version。其他表不支持普通删除/更新接口。

字段标记：非空 N、可空 Y；默认值 NULL 表示允许空；所有未声明唯一的字段不唯一。外键 U 表示 users，C 表示 customers，O 表示 opportunities，A 表示 activities，R 表示 agent_runs，P 表示 approvals，D 表示 documents。

## users

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|email|varchar(254)|N|—|UNIQUE(email)；列COLLATE utf8mb4_0900_as_ci|登录标识|
|password_hash|text|N|—|—|Argon2哈希|
|display_name|varchar(80)|N|—|—|显示名|
|role|varchar(20)|N|'sales'|CHECK sales/manager/admin|角色|
|manager_id|CHAR(36)|Y|NULL|FK U.id; INDEX|直属主管，仅sales可设置，服务校验目标manager且非自身|
|is_active|Boolean → TINYINT(1)|N|true|CHECK is_active IN (0,1)|停用后会话失效|
|session_version|integer|N|1|CHECK >0|会话撤销版本|

## customers

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|name|varchar(200)|N|—|INDEX(name)，非唯一；表默认Unicode不区分大小写排序|客户名称|
|industry|varchar(80)|Y|NULL|—|行业|
|summary|text|Y|NULL|—|背景摘要|
|owner_id|CHAR(36)|N|—|FK U.id; INDEX(owner_id,archived_at)|权限归属|

## contacts

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|customer_id|CHAR(36)|N|—|FK C.id; INDEX|所属客户|
|name|varchar(100)|N|—|—|姓名|
|title|varchar(100)|Y|NULL|—|职务|
|email|varchar(254)|Y|NULL|—|联系方式，不做全局唯一|
|phone|varchar(40)|Y|NULL|—|可选电话|

## opportunities

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|customer_id|CHAR(36)|N|—|FK C.id; INDEX|客户|
|owner_id|CHAR(36)|N|—|FK U.id; INDEX(owner_id,stage)|负责人，必须有客户访问权|
|title|varchar(200)|N|—|—|商机名称|
|amount|DECIMAL(18,2)|N|0|CHECK >=0|预计金额，非已实现收益|
|currency|char(3)|N|'CNY'|CHECK CNY|币种|
|stage|varchar(24)|N|'needs_confirmed'|CHECK 阶段枚举|销售阶段|
|expected_close_date|date|Y|NULL|—|预计成交日期|

## activities

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|customer_id|CHAR(36)|N|—|FK C.id; INDEX(customer_id,occurred_at DESC)|客户|
|opportunity_id|CHAR(36)|Y|NULL|FK O.id|可选商机，必须同客户|
|created_by|CHAR(36)|N|—|FK U.id|记录人|
|type|varchar(20)|N|'meeting'|CHECK meeting/call/email/note|沟通类型|
|content|MEDIUMTEXT|N|—|CHECK CHAR_LENGTH(content) BETWEEN 1 AND 30000|纪要或沟通正文|
|occurred_at|DATETIME(6)|N|—|—|实际沟通时间|

## tasks

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|customer_id|CHAR(36)|N|—|FK C.id; INDEX|客户|
|opportunity_id|CHAR(36)|Y|NULL|FK O.id|可选同客户商机|
|source_activity_id|CHAR(36)|Y|NULL|FK A.id|同客户来源纪要；AI任务必填|
|title|varchar(200)|N|—|—|任务标题|
|description|text|Y|NULL|—|任务说明|
|assignee_id|CHAR(36)|N|—|FK U.id; INDEX(assignee_id,status,due_at)|负责人，必须可见该客户|
|created_by|CHAR(36)|N|—|FK U.id|实际操作发起人|
|due_at|DATETIME(6)|N|—|—|截止时间|
|status|varchar(20)|N|'open'|CHECK open/in_progress/done/cancelled|任务状态|
|origin|varchar(16)|N|'manual'|CHECK manual/ai_approved|来源|
|approval_id|CHAR(36)|Y|NULL|FK P.id|AI审批来源|
|approval_item_id|CHAR(36)|Y|NULL|UNIQUE(approval_id,approval_item_id)|审批项幂等键|

## documents

继承公共字段。**Phase 3逻辑实体，物理存储待选型**；以下为元数据落MySQL时的候选映射，Phase 2不迁移本表。原文/元数据/向量是否分离需另列ADR。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|name|varchar(255)|N|—|—|显示文件名|
|storage_key|varchar(255)|N|—|UNIQUE；ascii_bin|安全本地相对存储键，不直接暴露|
|mime_type|varchar(100)|N|—|—|允许TXT/PDF|
|size_bytes|bigint|N|—|CHECK 0<size<=10485760|大小|
|sha256|char(64)|N|—|active_sha256生成列唯一约束；见第6节|同内容去重|
|uploaded_by|CHAR(36)|N|—|FK U.id|管理员|
|status|varchar(20)|N|'uploaded'|CHECK uploaded/processing/ready/failed|处理状态|
|content_version|integer|N|1|CHECK >0|知识内容版本|
|embedding_profile|JSON|Y|NULL|—|provider/model/dimension/version|
|error_code|varchar(80)|Y|NULL|—|处理失败码|
|lease_until|DATETIME(6)|Y|NULL|INDEX(status,lease_until)|worker领取及崩溃回收|

## document_chunks

继承公共字段。**Phase 3逻辑实体，物理存储未定**；文本/定位类型仅是MySQL候选映射。不得把MySQL JSON或本机MongoDB当成已支持向量检索的证明。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|document_id|CHAR(36)|N|—|FK D.id; INDEX|原始文档|
|content_version|integer|N|—|UNIQUE(document_id,content_version,chunk_index)|内容版本|
|chunk_index|integer|N|—|CHECK >=0|分块顺序|
|content|text|N|—|—|检索原文|
|locator|JSON|N|—|—|PDF page_start/page_end 或TXT line_start/line_end|
|token_count|integer|N|—|CHECK >=0|片段长度|
|embedding|逻辑向量：float数组及profile；物理存储Phase 3待定|待定|—|不在MySQL创建向量列/索引|保留与chunk_id关联，不指定最终向量引擎|

## agent_runs

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|user_id|CHAR(36)|N|—|FK U.id; INDEX(user_id,created_at DESC)|发起人|
|conversation_id|CHAR(36)|N|—|INDEX(user_id,conversation_id)|客户端分组，服务验证归属|
|customer_id|CHAR(36)|Y|NULL|FK C.id|完成消歧后写入|
|intent|varchar(30)|N|—|CHECK 意图枚举|任务分类|
|user_query|text|N|—|CHECK 长度<=10000|用户输入|
|status|varchar(30)|N|'queued'|CHECK 运行状态枚举|运行状态|
|checkpoint_thread_id|CHAR(36)|N|—|UNIQUE；ascii_bin|等于run_id，持久化适配器见第2节|
|result|JSON|Y|NULL|—|结构化结果、来源ID，不作任务幂等依据|
|error|JSON|Y|NULL|—|可显示错误摘要|
|metrics|JSON|N|应用初始化空对象|—|调用数、usage、延迟、成本估算|
|events|JSON|N|应用初始化空数组|—|最多500条无敏感正文状态事件，seq原子递增|
|lease_until|DATETIME(6)|Y|NULL|INDEX(status,lease_until)|运行领取|
|started_at|DATETIME(6)|Y|NULL|—|开始|
|finished_at|DATETIME(6)|Y|NULL|—|结束|

## approvals

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|run_id|CHAR(36)|N|—|FK R.id; UNIQUE(run_id,action_seq)|来源运行|
|action_seq|integer|N|1|CHECK >0|run中的提案序号|
|requested_by|CHAR(36)|N|—|FK U.id|发起人，必须等于run.user_id|
|customer_id|CHAR(36)|N|—|FK C.id|提案客户|
|operation|varchar(40)|N|'create_followup_task'|CHECK allowlist|仅任务创建|
|payload|JSON|N|—|—|最多10项，item_id及任务字段；冻结快照|
|payload_hash|char(64)|N|—|—|规范JSON SHA256，服务生成|
|version|integer|N|1|CHECK >0|乐观锁及审批绑定|
|status|varchar(20)|N|'pending'|CHECK pending/succeeded/rejected/expired|审批执行原子状态|
|expires_at|DATETIME(6)|N|应用计算UTC now+24h|INDEX(status,expires_at)|期限|
|decided_by|CHAR(36)|Y|NULL|FK U.id|仅requested_by可决定|
|decided_at|DATETIME(6)|Y|NULL|—|决定时间|
|reason|text|Y|NULL|—|修改或拒绝理由|
|result|JSON|Y|NULL|—|task_ids及执行摘要|

## audit_logs

继承公共字段。

|字段|类型|可空|默认|键/约束/索引|业务意义|
|---|---|---|---|---|---|
|actor_id|CHAR(36)|Y|NULL|FK U.id|系统事件允许空|
|run_id|CHAR(36)|Y|NULL|FK R.id; INDEX|运行关联|
|approval_id|CHAR(36)|Y|NULL|FK P.id; INDEX|审批关联|
|entity_type|varchar(40)|N|—|—|如task/approval/customer|
|entity_id|CHAR(36)|Y|NULL|INDEX(entity_type,entity_id)|实体ID，跨表非FK|
|action|varchar(60)|N|—|—|created/updated/archived/approved/rejected等|
|request_id|CHAR(36)|N|—|INDEX|请求追踪|
|changes|JSON|N|应用初始化空对象|—|变更字段名、版本及脱敏值，不存纪要全文|
|outcome|varchar(20)|N|'success'|CHECK success/denied/failure|结果|

## 2. 额外支撑表与框架存储

认证采用 auth_sessions（id CHAR(36) PK；user_id CHAR(36) FK users 非空；token_hash char(64) UNIQUE 非空；csrf_hash char(64) 非空；session_version int 非空；expires_at DATETIME(6) 非空；revoked_at DATETIME(6) 可空；created_at/updated_at 同公共约定）。服务端仅保存会话 token 哈希，8小时固定有效，退出/用户停用撤销。INDEX(user_id,expires_at)。不是业务范围扩张。

**Phase 2 落地范围。** 初始迁移创建七张核心 CRM 表和现有的 `auth_sessions`。任务保留空审批字段及联合唯一索引，并通过阶段专用 CHECK 限制为人工来源。审计表预留可空运行与审批标识。待相应表落地后，再由后续迁移添加外键和 AI 来源约束。完整验证见 [阶段二报告](13-phase2-implementation-report.md)。

checkpoint持久化适配器在Phase 3确定，不依赖旧数据库专用saver，不假定存在官方MySQL saver。优先评估受维护的MySQL兼容实现；无合适实现时按BaseCheckpointSaver接口设计独立lg_checkpoint_*表，结构通过Alembic管理。必须验证pending writes、版本/线程隔离、interrupt/resume、崩溃与重复恢复，不能以单个JSON快照冒充完整实现。替代存储须另列ADR，不偷偷引入数据库依赖。运行删除需同步清理checkpoint。本次不建表。

## 3. ER 图

```mermaid
erDiagram
 users ||--o{ customers : owns
 users ||--o{ opportunities : responsible
 users ||--o{ tasks : assigned
 users ||--o{ agent_runs : initiates
 users ||--o{ auth_sessions : logs_in
 users o|--o{ users : manages
 customers ||--o{ contacts : has
 customers ||--o{ opportunities : has
 customers ||--o{ activities : has
 customers ||--o{ tasks : has
 opportunities o|--o{ activities : relates
 opportunities o|--o{ tasks : relates
 activities o|--o{ tasks : sources
 documents ||--o{ document_chunks : splits
 users ||--o{ documents : uploads
 agent_runs ||--o{ approvals : proposes
 approvals o|--o{ tasks : creates
 approvals o|--o{ audit_logs : audited
 agent_runs o|--o{ audit_logs : traced
 users o|--o{ audit_logs : acts
```

## 4. 跨字段约束、状态与权限

- tasks：origin=ai_approved 当且仅当 approval_id、approval_item_id 非空，且 source_activity_id 必填；manual 时审批字段均空。payload 中 item_id 唯一。审批项与 task 的客户/负责人/内容由服务从锁定快照复制。
- 子对象与 customer_id 的一致性使用复合 FK：opportunities 和 activities 增 UNIQUE(id,customer_id)；activities(opportunity_id,customer_id) 与 tasks(opportunity_id,customer_id)、tasks(source_activity_id,customer_id) 引用相应复合键。可选复合外键利用InnoDB含NULL时不检查该引用的行为，不在DDL声明MATCH子句以免影响referential action；customer_id仍非空。引用列长度/字符集/排序规则与父键相同；服务层仍校验同客户和归档状态。
- 名称/联系方式非唯一。名称B-tree支持等值/前缀检索；MVP小规模LIKE子串查询先扫描，不宣称普通索引加速任意子串。任务待办用联合索引(assignee_id,archived_at,status,due_at)，不使用部分索引。所有可写对象用version乐观锁，原子更新见第6节。
- 阶段：needs_confirmed 需求确认、solution 方案沟通、negotiation 商务谈判、won 成交、lost 失败；终态重开需主管 reason；任务 open/in_progress/done/cancelled；文档 ready 才可检索；运行状态见 Agent 设计。
- approval pending→succeeded/rejected/expired，没有对外“已批准未执行”状态；批准与执行同事务。写入失败仍 pending，可通过错误日志解释；已成功永不重执行。
- sales 查询 customer.owner_id=self；manager 查询 owner_id=self 或直属 sales.id；admin 无默认 CRM 范围。子表 JOIN customers 限定范围，任务分派不改变客户可见性；用户/文档/审计权限独立。
- 行锁顺序固定 approval→customer→相关活动→任务插入，减少死锁；任务批次与审批/audit 同事务；并发唯一冲突回读原执行结果。

## 5. 删除、保留与迁移

普通业务对象逻辑归档。归档客户同时禁止子对象新建和 AI 写回；历史审批只保留脱敏快照，访问仍受当前权限约束。归档后未处理提案失效；已经成功的任务不删除。用户只停用，避免破坏历史归属。

文档归档后立即从检索排除；后台在保留期限结束物理清理文件和chunks，但引用元数据可显示“来源已归档/移除”，不能伪装仍可打开。硬删只走管理员离线保留策略，按FK依赖顺序，不提供普通级联删除接口。审计追加不可修改；保留180天、运行及checkpoint30天是待确认演示策略。

未来多租户迁移：组织回填→外键加 organization_id→UNIQUE(org,id)及复合关联→服务作用域和文档索引隔离→应用层组织强制隔离及复合约束（MySQL无原生RLS）→越权测试通过后开放。当前单组织不得宣称具备多租户安全。

## 6. MySQL 物理约定与替代设计

### 字符集、主键和邮箱

- 正式业务表统一 ENGINE=InnoDB、CHARSET=utf8mb4、COLLATE=utf8mb4_0900_ai_ci。需要精确匹配的状态/代码列指定ascii_bin；所有UUID主键及对应外键统一CHAR(36) CHARACTER SET ascii COLLATE ascii_bin。应用生成小写标准连字符UUID，API仍按UUID格式校验，不依赖数据库生成主键。
- users.email使用VARCHAR(254) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_ci NOT NULL UNIQUE：大小写不敏感、重音敏感。应用去首尾空白并规范化后保存和查询；数据库唯一键兜底并发，不能只先查后插。归档/停用仍占用邮箱，避免身份复用。Phase 2验证大小写、Unicode及空白边界。
- 索引控制在InnoDB常见3072字节预算内；email最多254×4=1016字节。storage_key为VARCHAR(255)且ascii_bin；UUID复合索引用ascii。TEXT和JSON不直接建立普通唯一索引，不以唯一前缀索引冒充完整值唯一。

### 时间、金额、Boolean与JSON

- SQLAlchemy采用MySQL DATETIME(fsp=6)。API拒绝无时区业务时间，先转aware UTC，再剥离tzinfo写DATETIME；读取后显式附UTC再序列化RFC3339。不得把本地naive datetime默认为UTC。每个连接SET SESSION time_zone='+00:00'；会话配置不能替代应用转换。created_at/updated_at由应用UTC时钟写入，更新同事务维护。expected_close_date保持DATE日历语义。
- DECIMAL(18,2)映射Python Decimal，金额0至9999999999999999.99。禁止Float转换；输入超过两位小数或越界返回422，不依赖MySQL隐式四舍五入；API金额仍输出字符串。
- SQLAlchemy Boolean在MySQL实际为TINYINT(1)，不自动限制0/1；配合显式命名CHECK(is_active IN (0,1))和严格bool参数校验。
- JSON用于payload/result/error/metrics/events/changes/locator/profile等非关系结构。服务校验schema、大小及敏感字段；不对整列JSON建普通B-tree。默认空容器由应用生成，不使用裸字符串JSON server_default。审批哈希基于服务规范JSON，不使用数据库重新序列化的字节。JSON更新需赋新值或配置ORM mutable跟踪，避免原地修改漏写。
- 沟通正文允许30000字符，utf8mb4编码可能超过TEXT的65535字节，因此使用MEDIUMTEXT。其他TEXT字段如保留该类型，API需限制到65535 UTF-8字节以内或更小业务上限，超限422，不允许静默截断。

### 状态允许值与服务规则

统一VARCHAR + Pydantic允许值 + 命名CHECK（MySQL 8.0.37强制执行），不用难演进的原生ENUM：

|字段|允许值|
|---|---|
|users.role|sales / manager / admin|
|opportunities.stage|needs_confirmed / solution / negotiation / won / lost|
|tasks.status|open / in_progress / done / cancelled|
|tasks.origin|manual / ai_approved|
|documents.status|uploaded / processing / ready / failed|
|agent_runs.intent|crm_query / customer_analysis / rag_qa / visit_plan / meeting_followup|
|agent_runs.status|queued / running / awaiting_customer / awaiting_input / awaiting_approval / succeeded / failed / rejected / expired / cancelled|
|approvals.status|pending / succeeded / rejected / expired|
|audit_logs.outcome|success / denied / failure|

CHECK只保证值域。状态转移、终态重开、直属主管关系、负责人权限、跨客户关联和归档限制均由业务服务在同事务校验；必要时锁客户行，避免与归档/转交并发。复合FK和唯一约束只作补强，不能替代授权。

### 活跃文档唯一索引替代（Phase 3候选）

若documents元数据最终落MySQL，增加生成列active_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin GENERATED ALWAYS AS (CASE WHEN archived_at IS NULL THEN sha256 ELSE NULL END) STORED，UNIQUE(active_sha256)；sha256也用ascii_bin。生成列允许归档行返回NULL，MySQL唯一索引允许多个NULL，因而只限制活跃文档。不能用UNIQUE(sha256,archived_at)替代，因为活跃NULL仍可重复。此映射在实际选型后才经Alembic引入。

### 事务、幂等与乐观锁

- 每请求SQLAlchemy Session；PyMySQL为同步驱动，FastAPI使用同步路由/线程池执行DB操作，不能在async事件循环中直接阻塞调用。应用连接采用READ COMMITTED；审批FOR UPDATE按主键锁行。worker可用MySQL 8支持的SELECT ... FOR UPDATE SKIP LOCKED，并按领取条件/顺序建联合索引；短事务领取后再外调模型，租约回收须条件UPDATE核验当前持有者。
- 乐观锁更新：UPDATE ... SET version=version+1, updated_at=:utc WHERE id=:id AND version=:expected AND archived_at IS NULL，并带权限scope。影响行数0后，在同scope判断404或HTTP409。ORM对象flush可配置version_id_col；批量UPDATE必须手动添加版本条件及递增，不能假定ORM自动保护。
- 审批、tasks、audit及agent_run结果同事务，唯一(approval_id,approval_item_id)防重复；人工任务的审批字段均空允许多行。死锁1213/锁等待超时1205完整回滚，最多2次有界事务重试，重新复核权限/version；不重试非幂等外部副作用。1062唯一冲突映射特定409或既有批准结果，不泄露SQL和参数。

### Alembic与独立测试库

开发sales_copilot、测试sales_copilot_test，全部配置来自环境。所有表/索引/CHECK/FK/生成列通过Alembic管理，禁止create_all()。InnoDB DDL常发生隐式提交，不能假设DDL事务可回滚：迁移前确认目标、备份与数据保留，分步迁移并检验，再加约束。autogenerate后人工审核MySQL生成列、collation、默认值和约束；升级/降级只在独立测试库演练。

测试使用相同8.0.37引擎、sql_mode及独立账号，拒绝TEST_DATABASE_URL指向开发/生产库；清理只允许明确白名单测试库。当前无迁移文件，不创建任何实际表。详情见[数据库与密钥配置](11-database-security.md)。
