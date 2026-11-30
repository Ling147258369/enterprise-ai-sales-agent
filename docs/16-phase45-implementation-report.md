# Phase 4.5 销售主管工作台

## 启动和访问

使用已有的根目录环境配置及 MySQL 8.0.37。开发库首次启用本阶段功能时，由迁移账号在 `backend` 目录执行 `.venv/Scripts/python -m alembic upgrade head`，然后按原有方式启动 FastAPI 和 Vite。运行账号需要新增 `sales_goals` 表的 SELECT、INSERT、UPDATE 权限。AI 工作流继续使用服务端已有配置。[本地运行](../README.md#本地运行) · [MySQL 授权](14-phase2-local-mysql.md)

```powershell
# 终端一，从项目根目录运行
cd backend
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log

# 终端二，从项目根目录运行
cd frontend
npm run dev
```

打开 [本地工作台](http://127.0.0.1:5173/)。使用管理员已创建的主管账号登录。独立的演示库可以执行 `.venv/Scripts/python -m app.cli seed-demo --confirm-demo-database`，再使用 `manager@sales-copilot.example.com` 及该库初次初始化时的演示密码登录。销售角色用 `sales1@sales-copilot.example.com`。主管默认进入 `/management`。

|入口|当前功能|
|---|---|
| `/` 的公共登录 | 58/42 分栏、Thinking Sphere、密码显示、记住账号、认证反馈 |
| `/management` 经营工作台 | 周、月、季度、年或自定义区间赢单与目标，当前商机和任务指标、阶段分布、成员排行、最近活动 |
| `/management/team` 销售团队 | Swipe Deck 和列表，实时成员概况、客户、联系人、商机、活动、任务和个人业绩 |
| `/customers` 客户管理 | 团队客户筛选、新建、分配与转交、归档、三栏客户详情、CRM 跟进和 AI 客户分析 |
| `/management/pool` 客户公海 | 显示待接入状态。现有客户必须有负责人，公海的领取、回收及流转规则需要独立确认 |
| `/opportunities` 商机管理 | 团队商机搜索、阶段、金额和风险筛选、详情，使用现有阶段转换与审计 |
| `/management/pipeline` 商机看板 | 按阶段分组的分页看板，支持按负责人筛选、查看详情和转到列表维护 |
| `/management/activities` 销售活动 | 拜访与沟通列表、分页日历、执行状态看板、跟进任务看板、真实纪要、时间线和刷新 |
| `/management/performance` 目标与业绩 | 团队与直属销售月度目标设置，版本校验、区间目标汇总、完成率和差距 |
| `/management/analytics` 经营分析 | 赢单趋势、阶段分布、行业分布、成员赢单额、赢单与输单、风险商机 |
| `/approvals` 审批中心 | 本人发起的 AI 人工确认、预览、意见、结果与审计；团队业务审批队列待接入 |
| `/workbench` AI 管理助手 | 复用执行历史、事件流、引用、客户分析、知识问答、拜访准备和销售跟进。顶部入口可带入当前客户 ID |

活动页与经营页采用现有 TanStack Query。成功写入后失效 `crm` 查询，页面挂载、窗口聚焦及前台每 12 秒同步，后台标签页停止定时刷新。活动页显示最后同步时间，并可手动刷新。

## 跨角色操作

1. 用两个浏览器会话分别登录销售人员与主管。销售打开自己客户的“沟通记录”，新建一条类型为“拜访计划”的记录。也可以从 AI 拜访方案点击“用此方案创建 CRM 拜访”，检查预填内容后保存。
2. 主管打开“销售活动”。两端可打开相同活动。销售使用“更新状态”开始拜访，再选择“已完成”并提交结果或纪要。主管保持在前台，等待轮询刷新，也可点“刷新”。
3. 销售点击“用此纪要整理跟进”，生成真实 AI 建议并确认任务。主管在活动详情的“关联后续任务”看到 AI 审批写回的记录。原 AI 会话、审批正文和人工确认仍按发起人授权。
4. 主管从“销售活动”打开“分配和管理任务”，为客户的合法负责人分派任务。销售打开“跟进任务”，更新执行状态。主管刷新后查看任务状态和统计。另一团队主管访问同一详情会收到 404。

## 数据和接口

- `0004_activity_progress` 为 `activities` 增加 `status`、`visit_result` 和拜访类型。历史沟通记录由数据库默认标为已发生。拜访开始和完成使用现有任务状态转换，完成时原计划与纪要分别保存。沟通记录更新和归档由记录创建者执行。
- `0005_sales_goals` 新建月度销售目标表，以主管、成员、月份约束唯一。主管本人的标识用于团队目标。目标写入使用版本校验，记录审计，直属团队之外的成员不能创建或读取。
- `GET /management/summary` 返回权限范围内的客户、行业、商机、任务和活动聚合。`GET /management/performance` 汇总所选区间内可核实的赢单、输单和目标。`PUT /management/goals/{member_id}/{month}` 设置月度目标。
- 主管可跨客户筛选 `GET /activities`。活动状态由 `PATCH /activities/{id}/status` 更新，`GET /activities/{id}/timeline` 提供最近 30 项审计事件。已有任务 API 可通过 `source_activity_id` 关联活动，商机 API 支持名称搜索和风险筛选。
- 月度与季度目标按完整且均已设置的月份汇总。赢单额以现处于赢单阶段且有阶段审计的商机金额计算，历史无阶段审计的记录仅显示在累计统计。风险定义为进行中且预计成交日期早于北京时间当天。销售收入及回款尚无数据源。
- 两个迁移支持空白的隔离测试库回滚。带有拜访或目标数据的库会拒绝相应回滚，避免丢失业务信息。

## 动效来源

已读取 DesignBookmark 的两个组件 HTML、各自的 CSS 和 JavaScript，以及共享 `tokens.css`、`base.css`、`motion.js`。组件文件没有标注许可证，共享目录的 `LICENSE` 和 `LICENSE.txt` 请求返回 404，站点条款页未找到适用于组件源码的许可证。项目按参考行为及公开参数独立编写 React、CSS 和 Canvas 实现，未引入第三方源码、示例素材或额外动效依赖。[Motion 展示](https://designbookmark.com/motion) · [Swipe Deck 源码入口](https://designbookmark.com/motion-src/swipe-deck/index.html) · [Thinking Sphere 源码入口](https://designbookmark.com/motion-src/thinking-sphere/index.html)

- **Swipe Deck** 位于销售团队的成员选择区。保留拖动 `900 / 50`、回弹 `280 / 16`、堆叠 `260 / 22`、抛出 `70 / 17` 的刚度与阻尼，以及 `110 px` 距离和 `700 px/s` 速度阈值。支持上下抓取改变旋转方向、触摸、方向键、按钮、分页圆点、搜索和列表模式。左右滑动分别切换到相邻成员，末尾停止。成员查询按成员 ID 区分缓存。
- **Thinking Sphere** 位于桌面登录页左栏。保留俯仰 `90 / 14`、悬停 `120 / 16`、避让 `200 / 26`、粒子变形 `72 / 11` 的刚度与阻尼。使用 840 枚 Canvas 2D 粒子实现呼吸、拖动旋转、悬停和向品牌字样 AI 的变形。画面以约 32 FPS 为上限，像素倍率上限为 2。隐藏页面、小屏和减少动态效果时停止循环，Canvas 初始化失败时显示静态球体。动效随登录反馈调整，表单独立响应。
- 指标过渡由项目 CSS 实现，进度、抽屉、弹窗、骨架屏和选项卡复用 Ant Design。

## 待接入及验收边界

- 客户公海、批量导入、客户来源、回款、平均销售周期，以及跨团队业务审批尚待接入。
- 商机看板为分页浏览。阶段调整在旧列表通过真实 API 和版本校验处理，看板拖拽尚未接入。
- AI 管理助手可以接收当前客户上下文，团队、销售成员及筛选区间的管理分析、经营简报与团队报告尚待开发。未分享的 AI 运行正文沿用 Phase 4 的个人访问边界。
- 活动日历和看板展示当前游标页。多团队组织模型扩展前，主管空间的团队范围为主管本人和有效直属销售。

## 文件清单

|区域|新增文件|修改文件|
|---|---|---|
|前端页面和布局|`pages/Management.tsx`、`management.css`|`App.tsx`、`main.tsx`、`pages/Login.tsx`、`pages/CustomerDetail.tsx`、`pages/EntityPage.tsx`、`pages/EntityEditor.tsx`、`pages/entityConfig.ts`、`pages/SalesWorkbench.tsx`、`pages/SalesWorkflow.tsx`|
|前端组件|`components/ThinkingSphere.tsx`、`components/SwipeDeck.tsx`、`components/spring.ts`、`components/ManagementSearch.tsx`|`components/SalesFields.tsx`、`components/SalesResults.tsx`、`api/client.ts`|
|后端应用|—|`api.py`、`repositories.py`、`services.py`、`schemas.py`、`models.py`、`cli.py`、`ai/crm_tools.py`、`sales/approvals.py`、`sales/workflows.py`|
|迁移|`0004_activity_progress.py`、`0005_sales_goals.py`|`backend/alembic/env.py`|
|测试和配置|`scripts/phase45_browser.cjs`、`data/run_phase45_browser_local.py`（当前工作区的隔离启动脚本）|`frontend/vite.config.ts`、`frontend/src/test/crm.test.tsx`、`backend/tests/test_api.py`、`backend/tests/test_phase4.py`、`backend/tests/test_mysql.py`|
|文档|`docs/16-phase45-implementation-report.md`|`README.md`、`docs/14-phase2-local-mysql.md`|

## 验证记录

|命令或环境|结果|
|---|---|
| 前端 `npm run build`、`npm run lint` | 类型检查、构建和 Lint 通过。Vite 仍报告入口包超过默认体积阈值。 |
| 前端 `npm test -- --maxWorkers=1` | 14 项通过。 |
| 隔离 MySQL 8.0.37 与 MongoDB 8.2.7 的 `python -m pytest -ra` | 77 项通过。包含独立销售与主管会话、跨团队拒绝、真实 MySQL 共享记录、目标、任务状态与 Phase 4 AI 审批回归。 |
| 隔离库迁移及 Vite → FastAPI → MySQL 冒烟 | 迁移可升级、在空测试数据时降级并重新升级。演示初始化可重复运行，CRM 认证、权限和写入检查通过。 |
| `backend/.venv-runtime/Scripts/python data/run_phase45_browser_local.py` 和 `scripts/phase45_browser.cjs` | 两个独立 Chrome 会话验证状态、轮询、刷新后纪要、主管分派、销售完成任务与主管指标。启用隔离知识库后，真实模型从已完成拜访生成任务，经销售确认写回后，主管通过自动刷新看到关联任务。成员键盘、拖拽切换、登录动效、减少动态效果、390 px 登录布局及浏览器运行错误检查通过。七张截图保存在 `data/phase45-screenshots/`。 |
| `backend/.venv-runtime/Scripts/python data/run_phase4_real_eval.py` | 真实 Chat 与 Embedding 探测、知识检索、客户分析、拜访、纪要提取及任务审批全部通过。重启后恢复待审批，任务写回只有一条且含操作审计。 |
| Ruff、`python scripts/check_design.py`、`python scripts/check_security.py` | 通过。工作区缺少 Git 元数据，因此无法检查已跟踪文件、提交历史和 CI 日志。 |
