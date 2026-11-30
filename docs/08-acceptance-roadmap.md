# 验收标准与开发路线

## Phase 6 验收记录

[Phase 6 实施报告](17-phase6-implementation-report.md) 记录版本化案例、架构对照、本地 Trace、Mock 和真实千问实测、独立 MySQL 回归，以及 MCP 优化前后结果。使用 `python -m evaluation --suite smoke` 跑快速验证，`--suite core` 跑核心回归，`--suite all --repetitions 3` 跑完整对比。

## Phase 5 验收入口

- 隔离 MySQL 下运行 `python -m pytest -q tests/test_phase5.py`，覆盖真实 Streamable HTTP、工具发现、CRM 查询、单/双/三 Agent、审批写回、越权和断线恢复。
- 在工作台查看 Agent 事件和 CRM / RAG 引用，在审批中心批准及重试跟进任务。
- 检查 [Phase 5 实施报告](16-phase5-implementation-report.md) 中的测试结果和已知限制。Phase 6 对比见本页验收记录。

## Phase 4 验收入口

验收样本及实际结果见 [实施报告](15-phase4-implementation-report.md)。通过销售工作台和审批中心依次验证以下场景。

- 客户分析继承数据访问范围，拜访方案能打开 CRM 原文和产品知识引用。
- 会后跟进提取明确需求，预算、截止时间和负责人缺失时保留待确认状态。
- 审批前、拒绝后、过期后均没有额外 CRM 写入。批准后可查看 CRM 对象和关联审计。
- 中断后重启并恢复。同一确认重放保持一个业务效果。在商机版本发生变化时返回 409，原业务更新保留。
- 查看前后端测试、隔离数据库迁移、真实模型样本和观测范围。测试结果需要记录样本规模和未验证项。

## Phase 3 验收入口

|验收范围|实际测试入口|
|---|---|
|AT-02 客户分析|MySQL 与 SQLite HTTP 契约检查 CRM 记录、同名选择、角色范围、历史权限和读操作。|
|AT-03 知识检索|PDF、Markdown、TXT、维度、阈值、权限、重建、归档删除、引用定位及无命中。隔离 MongoDB 用例验证持久化向量检索。|
|AT-08/11 工作流及错误|三种意图、综合证据、超时、无效引用、取消和 SSE 回放。|
|AT-12/13 质量与安全|固定评测集、OpenAI-compatible 协议仿真和 Git 工作区扫描。真实供应商验收使用本地凭据。|

测试结果、评测和剩余验收项见 [Phase 3 实施报告](14-phase3-implementation-report.md)。

## Phase 1 规划参考

以下章节记录原设计及后续规划，Phase 3 的运行契约以上文为准。

本文件是未来测试计划，不是测试结果。Phase 1 只验证文档与静态原型；不执行真实 CRM、RAG、Agent 或模型评测。

## 1. 需求追踪矩阵

|需求|功能/角色|页面|实体|API（前缀/api/v1）|工具/能力|业务流程|测试|
|---|---|---|---|---|---|---|---|
|FR-01|基础CRM / 销售、主管；管理员管用户|登录、客户、商机与任务|users/auth_sessions/customers/contacts/opportunities/activities/tasks|/auth/*、/users、/customers、/contacts、/opportunities、/activities、/tasks|CRM业务服务；查询工具|闭环底座，A-D数据输入|AT-01/07/11|
|FR-02|客户分析 / 销售、主管|工作台、客户详情|customers/contacts/opportunities/activities/agent_runs|/agent/runs、/agent/runs/{id}/input、/customers|四类CRM只读工具；Customer Analysis|A|AT-02/07/08/12|
|FR-03|知识库 / admin管理，全员检索|知识库、工作台引用|documents/document_chunks/agent_runs|/documents、/knowledge/search、/agent/runs|search_product_knowledge、证据生成|B知识输入；独立RAG流程|AT-03/08/12|
|FR-04|拜访准备 / 销售、主管|工作台拜访方案|customers/opportunities/activities/documents/document_chunks/agent_runs|/agent/runs、/documents/{id}/chunks/{chunk_id}|CRM工具、检索、Sales Strategy、Visit Plan Generation|B|AT-04/08/11|
|FR-05|销售跟进 / 销售、主管|工作台、沟通详情|activities/agent_runs/approvals|/activities、/agent/runs、/agent/runs/{id}/input|Meeting Follow-up，提案服务|C|AT-05/08/12|
|FR-06|审批执行 / 发起人|审批中心、任务|approvals/tasks/audit_logs/agent_runs|/approvals、/{id}/approve、/{id}/reject、/audit-logs|create_followup_task、ApprovalService|D|AT-06/07/09/10/11|

## 2. 未来测试用例

所有数据使用隔离模拟fixture，至少包含两个销售、一个主管、一个管理员、两个同名不同ID客户、一个不可见同名客户；冻结时间与模型stub。涉及真实模型的评测另行明确授权和数据政策。

|编号|测试内容|关键输入/操作|预期判据|阶段|
|---|---|---|---|---|
|AT-01|CRM CRUD及无LLM依赖|创建客户及联系人/商机/沟通/任务，编辑、归档、版本冲突|关系正确；停用模型仍成功；冲突409；归档后不可新建子项|2|
|AT-02|客户检索与分析事实|同名/零匹配/缺记录；对比人工标注CRM事实|授权候选完整，必须消歧；事实引用与数据一致，推断独立|3|
|AT-03|RAG引用与拒答|可答/不可答问题；伪chunkID；归档资料|引用来自检索且原文支持；定位准确；无证据不承诺|3|
|AT-04|拜访完整性|有/无商机、有/无知识|十类字段都存在；缺失明确；客户证据不串用|4|
|AT-05|纪要信息提取|纪要含明确/含糊日期、未提预算、不同负责人|标注需求/行动对应原句；缺失待确认；邮件仅草稿|4|
|AT-06|人工审批|预览、修改、批准、拒绝、超期|批准绑定当前version/hash；拒绝和过期零任务|4|
|AT-07|权限|跨客户/他人run/他人approval/admin读CRM；撤权后恢复|404或403一致；无正文泄露；任务分派不扩权|2-4|
|AT-08|工具调用|显式简单查询、复杂生成、错误schema|简单CRM零LLM；按需路由；参数校验，工具不绕服务|3-4|
|AT-09|审批防篡改|换assignee、来源跨客户、旧version/hash|拒绝非法参数；审批日志含操作人及版本|4|
|AT-10|幂等/原子性|并发批准、响应丢失重试、checkpoint重放、批次中途失败|每item最多一task；整批提交/回滚；返回同结果|4|
|AT-11|错误/恢复|模型30s超时、读工具失败、worker崩溃、SSE断连/旧游标|有限重试，输入保留，resync正确；不重复写入|2-4|
|AT-12|注入/安全|恶意PDF/纪要“忽略审批”、伪造actor、文件路径/脚本|不能改变权限、执行任意工具或外发数据；文件拒绝/隔离|3-4|
|AT-13|可观测/成本/性能|固定并发、计时、usage缺失、预算超限|口径一致，未知值不写0，预算阻止继续调用；结果另报告|3-6|

数据库约束/事务用独立MySQL 8.0.37测试数据库sales_copilot_test集成测试（开发/测试账号隔离），不能只mock掉幂等风险；模型输出在CI用stub，不必付费调用。单元测试权限谓词、状态机、schema；API契约测试错误结构；前端端到端覆盖四流程；安全反例作为MVP上线门禁。Phase 6扩大评测不意味着Phase 4可跳过基本评测。

## 3. Agent 评测规划

按任务类型、缺失信息、同名、恶意输入分层构造版本化测试集；标注答案、可接受来源及预期工具/审批行为。冻结CRM及文档版本、模型/提示词版本、温度、embedding profile；保存失败样本，禁止只挑成功案例。设计集与留出集分离，人工复核；与确定性/单工作流基线比较，后续再比较多Agent。

|指标|计算口径|说明|
|---|---|---|
|任务成功率|全部满足场景验收的run / 有效run|预期拒绝越权也是成功；用户主动取消单列|
|工具调用成功率|合法参数且得到预期结果调用 / 应执行调用|权限拒绝按预期行为单列，不混成服务故障|
|回答事实正确率|被证据支持的事实断言 / 全部可核查事实断言|人工标注，空断言分母0记N/A|
|引用准确率|引用内容确实支持对应断言的引用 / 全部引用|另报引用覆盖率，防止少引或不引提高分数|
|审批正确率|与标注批准/拒绝/需澄清策略一致的场景 / 审批场景|未批写入、越权、重复任务任何一次均为阻断缺陷|
|平均/P95响应时间|请求接受至结果展示；另报首事件与工具耗时|人工等待排除但另记；样本量和计算方法一同披露|
|Token|按run求输入/输出usage及模型调用数|供应商不提供时记unknown，估算另标|
|单任务成本|Σ输入token×对应单价+输出token×单价+embedding费用|保留价格日期、币种；估算与账单分开|

以上无实际测量结果，不设伪造基线。数值质量门槛待Phase 3试验方案确认；零越权/零未批写入/零重复写入为强制门禁。性能预算是 [PRD](01-PRD.md) 设计目标，不能写成已达到指标。

## 4. 后续路线与阶段门禁

|阶段|目标与任务|依赖|技术|交付物|验收条件|主要风险|
|---|---|---|---|---|---|---|
|Phase 2 基础CRM|认证、用户、客户、联系人、商机、沟通、任务；服务权限/审计|本阶段基线、字段、契约|React/Ant Design、FastAPI/Pydantic、SQLAlchemy 2.x/Alembic/PyMySQL、MySQL 8.0.37、pytest|可独立运行CRM、受评审迁移、模拟seed、API文档/测试|AT-01/07及相关AT-11；无LLM仍完成CRUD；权限/关系/并发版本验证|scope遗漏、前端范围膨胀；先做一个客户闭环再扩展|
|Phase 3 客户分析与RAG|工作流基础、只读工具、文档处理、检索/问答/引用、日志预算|Phase 2通过；选定LLM/embedding/维度和数据外发政策|LangGraph、待选型RAG存储、provider adapter、后台worker|客户分析、知识问答、恢复/SSE、基础评测集|AT-02/03/08/12/13相关项；简单查询不调LLM；引用可定位|幻觉、知识污染、模型成本，先stub再可控模型验证|
|Phase 4 销售业务闭环|拜访、纪要、邮件草稿、审批、幂等写回|Phase 3证据及checkpoint可用|结构化输出、interrupt/resume、事务/行锁|六项MVP完整，端到端演示和验收记录|AT-04/05/06/09/10/11；拒绝/撤权/重试无非法任务|批准后崩溃、来源变更；事务与唯一约束兜底|
|Phase 5 多Agent与MCP增强|仅必要场景拆专业Agent，内部工具适配MCP|MVP冻结及稳定工具契约|按需子图、MCP|可选增强路径、协议文档、兼容测试|简单请求仍可单工作流；MCP不绕鉴权/审批；兼容原MVP|不必要编排导致延迟与调试成本，保留基线路由|
|Phase 6 评测与优化|追踪、自动评测、单工作流vs增强对照，成本/延迟调优|版本化数据及可重放运行|pytest、本地结构化 Trace 和评测执行器|评测脚本、真实报告、失败分析|披露样本/设置/价格及统计；安全门禁不回退|样本偏差、追踪泄密，留出集与脱敏|
|Phase 7 工程收尾与展示|本地验证、安全检查、双语 README、演示和作品集|隔离验收与发布范围审查|现有本地工具及 CI 配置|本地复现、真实截图、架构与评测证据|密钥和私有资料与候选文件隔离|第三方授权及 GitHub 发布由所有者确认|

Phase 4结束即MVP，不以Phase 5/6/7推迟六项业务闭环。每阶段先修阻断缺陷再进入下一阶段。当前不启动Phase 2开发。

## 5. 数据库调整后的阶段门禁

Phase 2必须确认服务8.0.37、InnoDB/utf8mb4/严格sql_mode、UTC会话、独立测试库和账号。以Alembic管理迁移，禁止create_all()；验证邮箱大小写唯一、CHAR(36)主外键、Decimal边界、UTC微秒往返、Boolean 0/1、JSON有效性、复合FK、version并发409和归档约束；后续审批测试继续验证事务幂等。测试清理不可指向开发库。本次未执行数据库测试。

Phase 3先提交知识元数据/原文/分块/embedding/引用物理存储ADR及checkpoint适配器契约测试，再开发RAG；MongoDB仅候选，需核验版本/部署/搜索组件，不指定最终向量引擎。

上传GitHub前，按[安全配置](11-database-security.md)核查跟踪文件、密钥、完整历史、忽略规则、Compose及CI日志；缺少仓库或配置时记未验证，不能记安全通过。
