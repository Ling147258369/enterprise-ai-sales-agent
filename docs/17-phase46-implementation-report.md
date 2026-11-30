# Phase 4.6 销售人员工作空间

## 启动

原有环境继续由服务端读取。使用迁移账号执行 `alembic upgrade head`，将开发库升级至 `0006_sales_preferences`。应用账号需能读取及写入新增的 `sales_preferences` 表。[本地运行](../README.md#本地运行) · [MySQL 最小授权](14-phase2-local-mysql.md)

```powershell
# 后端，从项目根目录执行
cd backend
.venv-runtime/Scripts/python -m alembic upgrade head
.venv-runtime/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 前端，另开终端并从项目根目录执行
cd frontend
npm run dev
```

打开 [本地工作台](http://127.0.0.1:5173/)，使用自己的销售账号。已初始化的隔离演示库可用 `sales1@sales-copilot.example.com` 和初始化时配置的演示密码。主管和管理员仍分别使用原有入口。

## 页面

|路由|已接入|
|---|---|
|`/sales/dashboard`|登录默认页。个人 KPI、快速创建、今日待办与拜访、逾期风险、最近动态、AI 今日计划和昨日复盘|
|`/sales/ai-assistant`|三栏 AI 工作台、六个能力入口、事件流、业务及文档引用、历史搜索、归档、恢复、从个人列表删除、Phase 4 人工确认入口|
|`/sales/customers`|客户列表和卡片、搜索、行业筛选、同名提示、客户详情、关联联系人、商机、沟通、任务及 AI 分析|
|`/sales/opportunities`|商机指标、列表和阶段看板、日期与金额筛选、审计时间线、移卡与键盘可用的阶段控件|
|`/sales/activities`|真实活动的列表、日历和时间线、筛选、开始拜访、提交纪要、生成并应用方案、关联后续任务及轮询同步|
|`/sales/tasks`|今天、待办、已完成和逾期筛选、列表和日历、优先级、来源、完成反馈与审计|
|`/sales/knowledge`|现有 RAG 检索及引用、文档名称搜索、收藏、最近浏览和针对指定文档的 AI 问答|
|`/sales/performance`|个人目标、实际赢单、赢输单统计、成交记录、月度趋势、商机阶段分布和 AI 商机复盘|

## 数据、组件和权限

- `SalesLayout` 只挂载在销售角色的路由。顶部通过同一 `SalesWorkbench` 渲染全局抽屉，保留旧书签及审批、拜访和跟进流程。界面使用 Ant Design、TanStack Query 和轻量 CSS 动效，响应 `prefers-reduced-motion`。Phase 4.5 的主管动效保持原入口。
- `SalesDashboard`、`SalesRecords` 和 `SalesPipeline` 共享现有 CRM 记录、筛选、版本和阶段规则。活动页面每 12 秒在前台刷新。写入后使 CRM 查询失效。看板在 API 成功后更新位置，失败时保留原阶段。
- `GET /sales/summary` 提供个人活动、任务、客户和商机统计。 `GET /sales/performance` 复用赢单及输单的阶段审计，并仅返回当前主管设置给本人的目标。统计口径为北京时间。未成交金额仅出现在商机指标中。
- `GET /sales/context/{kind}/{id}` 验证记录和客户归属。创建 AI 执行时再校验实体与客户是否一致，加载证据和发布结果时继续校验访问范围。个人计划和复盘从当前销售的真实 CRM 记录读取，生成内容按来源校验。
- `GET /tasks/{id}/timeline` 和 `GET /opportunities/{id}/timeline` 复用审计。新增任务完成反馈保存在同一状态事件。既有 CRM 列表 API 新增部分筛选，产品搜索及文档问答继续使用同一 RAG。
- 新迁移仅为收藏、最近浏览和会话可见状态新增 `sales_preferences`，按账号、资源类型及资源 ID 区分。归档与删除保留既有审批和业务审计。销售只读负责的客户、商机、分配给自己的任务与本人活动，管理员不能调用销售私有接口。主管仍能查看授权团队的同一条共享记录。

## 端到端体验

1. 从「我的客户」新建客户及联系人，再在「我的商机」创建商机并推进阶段。
2. 在「拜访与跟进」创建拜访，打开活动详情并点「AI 拜访准备」。查看生成方案，通过「确认并应用到这次拜访」打开预填表单，保存后再更新活动状态。
3. 完成拜访时提交纪要，从详情打开「分析纪要并生成跟进」。在 Phase 4 确认页检查提案并确认写回，再在个人任务和活动详情查看结果。主管在其授权范围内看到相同 ID 的记录。
4. 在 AI 助手打开历史、归档和恢复。知识库可打开文档、收藏或点击「问这份资料」。全局助手使用当前已验证的业务记录。

## 当前边界

- 客户等级、客户生命周期、正式客户来源、企业规模、企业联系方式及主要联系人标记仍缺持久化字段。批量导入和 AI 提取后写入待接入。现有简介和联系人字段可正常使用。
- 报价记录、取消商机、合同及回款仍缺数据模型。业绩的 AI 入口分析当前商机样本，实际业绩金额由审计聚合。历史补录赢单仍然需要可核实的阶段事件。
- 活动日历查询所选月份，展示当前游标页。状态已完成的拜访必须同时提交结果，因此无单独「已完成、待补纪要」流程。活动尚无独立联系人字段。
- 产品分类仍缺业务分类字段，页面显示实际文件类型。AI 会话搜索按当前历史页的类型或时间筛选。会话删除是个人列表移除，审计和独立执行链接仍受原权限控制。
- 现有服务按可验证段落流式输出，业务写入通过原审批页确认。销售助手不提供任意附件上传，RAG 文档上传由管理员控制。
- 通知铃铛打开待确认事项，专用通知中心与个人系统设置尚未接入。

## 新增和修改位置

|范围|文件|
|---|---|
|新增销售页面和样式|`frontend/src/pages/SalesLayout.tsx`、`SalesDashboard.tsx`、`SalesPipeline.tsx`、`SalesRecords.tsx`、`sales.css`|
|复用页面与组件|`frontend/src/App.tsx`、`api/ai.ts`、`pages/CustomerDetail.tsx`、`EntityPage.tsx`、`EntityEditor.tsx`、`entityConfig.ts`、`KnowledgeLibrary.tsx`、`SalesWorkbench.tsx`、`SalesWorkflow.tsx`、`components/ManagementSearch.tsx`、`SalesResults.tsx`|
|后端|`backend/app/api.py`、`models.py`、`repositories.py`、`schemas.py`、`services.py`、`cli.py`、`ai/api.py`、`ai/contracts.py`、`ai/crm_tools.py`、`ai/knowledge.py`、`ai/runs.py`、`ai/workflow.py`、`sales/workflows.py`|
|迁移|`backend/alembic/env.py`、`backend/alembic/versions/0006_sales_preferences.py`|
|回归|`frontend/src/test/crm.test.tsx`、`backend/tests/test_api.py`、`backend/tests/test_mysql.py`、`scripts/phase45_browser.cjs`、`data/run_phase3_isolated.py`|

## 验收

|命令或环境|实际结果|
|---|---|
|`npm run build`、`npm run lint`|类型检查、构建和 Lint 通过。Vite 仍报告入口包超过默认体积阈值。|
|`npm test -- --maxWorkers=1`|14 项通过。|
|隔离 MySQL 8.0.37、MongoDB 8.2.7 · `backend/.venv-runtime/Scripts/python data/run_phase3_isolated.py`|79 项通过。覆盖 Phase 3/4、主管跨角色联动、本人目标、同客户下他人商机和任务访问拒绝、AI 上下文越权拒绝。空隔离测试库迁移降级及重新升级通过。|
|隔离 Chrome · `backend/.venv-runtime/Scripts/python data/run_phase3_isolated.py phase46`|8 个销售页面、客户和联系人新建、AI 抽屉业务上下文、商机真实拖拽写入、390 px 工作台无横向溢出、主管页面与控制台检查通过。|
|隔离 Chrome 与真实模型|个人计划带 CRM 引用、按实体发起客户分析、会话归档和恢复、知识收藏与最近浏览、拜访方案应用到已有活动、纪要生成任务并确认写回、主管自动读取均通过。|
|Ruff、`scripts/check_design.py`、`scripts/check_security.py`、浏览器脚本语法检查|通过。当前工作区缺少 Git 元数据，无法核对 Git 历史。|

八张截图保存在 `data/phase46-screenshots/`。这些验收运行使用隔离的演示记录。现有开发库可按上文升级。
