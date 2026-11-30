# Phase 3 实施报告

实施与本机验证日期为 2026-11-24。范围为 FR-02 AI 客户分析和 FR-03 企业产品知识库。

## 1. 完成情况

|需求|实现情况|
|---|---|
|FR-02 AI 客户分析|已接通登录用户的 CRM 查询服务，可按授权客户 ID 或精确名称读取档案、联系人、商机、沟通和任务。可见同名客户须选择。模型分析区分事实、推断和建议，CRM 摘要及引用可回到实际记录。|
|FR-03 企业产品知识库|已接通 PDF、Markdown 和 TXT 的上传、解析、分块、嵌入、向量检索、引用、重处理、归档和删除。管理操作要求管理员。销售和主管仅检索其角色可访问的当前文档版本。|
|综合分析|实现客户资料与产品证据的组合，产品匹配建议需要两类引用。无相关产品资料时明确说明证据不足。|
|模型与运行|已实现可配置的 OpenAI-compatible 模型适配层、管理员连接测试、LangGraph 条件路由、执行记录、校验后的 SSE 段落、取消和断线恢复。已探测真实供应商接口。|

## 2. 技术架构

LangChain 分别接入 Chat Completions 与 Embeddings。供应商、服务地址、模型、密钥、上下文预算和向量维度由后端环境配置。JSON 模式、流式用量回报及输出 Token 参数按供应商能力配置。后端连接检查使用固定输入，验证流式生成、结构化 JSON 和向量维度。

本机提供的 `qwen3.7-flash` 已通过真实 Chat Completions、JSON 模式、流式用量回报及关闭思考模式探测。长上下文探测实际接受 15,438 个输入 Token，供应商最大上下文仍以服务配置为准。一次无效模型探测返回 HTTP 404，错误对象具有 `message`、`type` 和 `code`。 `qwen3.7-text-embedding-flash` 实际输出 1024 维，已据实更新本地配置。探测使用合成文本。

LangGraph 按三种意图路由。已确认客户通过现有 CRM 服务和 Repository 读取。知识检索从 MySQL 取得授权版本，再在 MongoDB 取对应向量，由 NumPy 执行精确余弦 Top-K。模型只能看到应用传入的有界证据，事实必须逐字出现在实际来源，产品问答可返回依据不足。

本机 MongoDB 8.2.7 是 Windows 独立部署。隔离实例执行 `$vectorSearch` 返回 `31082 SearchNotEnabled`。当前实现使用持久化 MongoDB 分块及向量，检索层通过 VectorStore 接口接入。原始文件存于受控目录。版本发布、重建和备份策略见 [系统架构](03-architecture.md)。

## 3. API

|范围|已实现路径，前缀 /api/v1|
|---|---|
|模型|GET /ai/config，POST /ai/config/check|
|文档|GET、POST /documents；GET、DELETE /documents/{id}；POST /documents/{id}/reprocess；POST /documents/{id}/archive|
|检索与引用|POST /knowledge/search，GET /documents/{id}/chunks/{chunk_id}|
|执行|GET、POST /agent/runs；GET /agent/runs/{id}；GET /agent/runs/{id}/events；POST /agent/runs/{id}/input；POST /agent/runs/{id}/cancel|

参数、权限、错误和 SSE 契约见 [API 与工具](06-api-tools.md)。

## 4. 数据库变化

MySQL 迁移 `0002_phase3` 创建 `documents` 和 `agent_runs`。前者包括文件 Hash、上传人、权限、版本及处理状态。后者包括所有者、会话、意图、状态、模型、用量、耗时、脱敏错误和可恢复结果。结果正文默认可访问 7 天，部署时使用维护命令清理过期正文。

MongoDB 新增 `document_chunks` 及 `document_version_profile` 复合索引。MongoDB 不可访问或原文件缺失会产生可查询的处理失败状态。重新处理建立新内容版本，旧引用失效。永久删除清理原文件及分块。升级、隔离库降级及再次升级已执行。 [数据结构](05-data-model.md)

## 5. 前端

- AI 销售工作台支持五类快捷指令、对话和执行历史、同名消歧、实时进度、分段结果、取消和重连。右侧显示 CRM 概况及知识引用。
- 客户详情可携带客户 ID 发起分析，或查看该客户的执行历史。
- 知识库支持列表、详情、文档处理状态、来源定位及检索测试。管理账号可以上传、重处理、归档、永久删除并检查模型连接。

## 6. 测试结果

|命令或检查|结果|
|---|---|
|实施前 Phase 2 回归 `python -m pytest -ra`|隔离 MySQL 8.0.37，45 通过，0 失败。|
|Phase 3 `python -m pytest -ra`|隔离 MySQL 8.0.37 和 MongoDB 8.2.7，64 通过，0 失败，0 跳过。|
|Alembic 升级、测试库降级及再升级|通过。演示初始化重复运行无新增行。|
|Vite → FastAPI → MySQL 的 CRM 冒烟测试|通过登录、权限、CRUD 及退出。|
|Phase 3 HTTP 及 Chrome 冒烟测试|隔离 MySQL、MongoDB 和本机模型协议夹具。通过上传及索引、客户详情分析、综合查询、逐段 SSE、断线恢复、知识引用及 390px 布局检查。|
|前端 `npm test`|12 通过，0 失败。|
|前端 `npm run lint`、`npm run build`|通过。Vite 报告入口包大于默认告警阈值。|
|后端 `python -m ruff check backend`、`python -m pip check`|通过。|
|设计与安全脚本|本地链接及基础 Mermaid 结构通过。密钥工作区扫描和 Git 忽略规则通过。|

Phase 3 用例覆盖文件类型和大小、真实 PDF 页码、OCR 提示、分块、无效维度、MongoDB 持久化检索、Top-K、角色权限、重索引、删除、CRM 事实、超时、无效引用、取消、历史和 SSE。供应商协议测试驱动真实 LangChain 适配代码，对端使用本地协议夹具。

## 7. AI 评测

版本化评测集 `backend/tests/fixtures/phase3_eval.json` 包含产品部署、未知价格、CRM 需求及综合匹配四例。运行 `python -m pytest -k reproducible_fixture_evaluation -s -ra` 复测固定模型夹具。夹具的任务成功、意图及预期事实或拒答均为 4/4。两条有检索标注的用例中，文档级 Recall@5、Precision@5、MRR 均为 1.0。

真实供应商首轮评测为 1/4 任务成功，3/4 意图正确，平均耗时 30.43 秒，P95 为 47.14 秒，模型共报告 4,363 个聊天 Token。启用 JSON 模式、关闭思考并处理空客户名后，复测为 2/4 任务成功、4/4 意图正确，平均耗时 9.23 秒，P95 为 12.20 秒，聊天用量 1,270 Token。综合检索按工作流用近期沟通补充输入。

隔离诊断发现，模型有时会将多条事实改写成一句话，或省略匹配推断所依据的产品原文。现由服务端按来源渲染原文，补齐最近沟通及匹配推断引用的产品证据。无法验证的单段被省略并提示，整体结构或全部依据无效时记录失败。

真实模型复测可在专用演示库准备一条销售可见的「华星科技」客户及沟通文本「客户确认需要本地部署。」，再上传全员可见的 `atlas.txt`，文本为「Atlas 支持本地部署。」。在本地环境设置 `EVAL_LOGIN_EMAIL`、`EVAL_LOGIN_PASSWORD` 后，从 `backend` 执行 `python -m app.ai.evaluation`。输出包含逐例结果、运行模型、记录的耗时和用量。

## 8. API Key 安全

真实密钥仅由后端读取本地 `.env` 或部署环境，设置类型使用脱敏 SecretStr。工作期间发现模板内有非空模型密钥，已迁移到被 Git 忽略的本地 `.env` 并清空模板对应项。前端配置状态只包含布尔值，错误映射为脱敏错误码和说明。常规日志记录状态、耗时及错误类型，模型 tracing 已关闭。原始文件和索引缓存路径由 Git 忽略。

当前工作区没有 `.git`，可验证工作区文本及忽略匹配。Git 暂存区、可达历史和远端内容需在完整仓库检查。CI 已配置 `python scripts/check_security.py --require-history`。

## 9. 已知限制及未完成验收

- 真实供应商验证采用隔离数据库中的四例合成业务数据。结论限于该样本，生产分布效果、账单成本及服务最大上下文未测量。
- MongoDB 精确余弦排序随授权分块数量线性增长，当前面向小型知识库。扫描型 PDF 需先完成外部 OCR。
- 实时任务运行于 API 进程。断线可重连，进程中断后的待执行工作通过租约识别并由用户重试。数据清理通过维护命令运行。
- 聊天 Token 用量依赖供应商的流式用量回报。事实强制校验可引用原文，推断和建议的业务质量仍需人工抽查。
- 本机现有业务数据库和 Git 远端未用于验收。测试通过独立临时实例及虚构数据进行。

## 10. Phase 4 准备情况

已具备可复用的 CRM 只读上下文、来源校验、模型适配、工作流路由和 UI 执行入口，可作为拜访方案、纪要提取、邮件草稿及跟进任务建议的输入。人工审批、落库幂等性和写入副作用需在 Phase 4 独立设计、实现及验收。
