# Phase 2 基础 CRM 实施报告

核验日期：2026-11-23。当前范围为 FR-01 和认证、权限、审计与工程支撑。Phase 3 及后续的模型、知识库、Agent 与审批功能尚未开发。

## 1. 开发完成情况

|工作|交付和核验范围|
|---|---|
|基础 CRM|客户、联系人、商机、沟通记录与跟进任务的查询、创建、修改、归档。商机和任务有独立状态转换接口。|
|认证及访问权限|Argon2 密码、服务端会话、HttpOnly Cookie、CSRF、登录限流、停用和会话撤销。销售和主管的数据在 SQL 查询中限定范围。管理员管理用户。|
|数据库|MySQL 8.0.37 初始迁移、只读连接检查、虚构演示数据和独立集成测试。|
|前端|React 工作台、登录、客户管理及详情、商机、任务、用户管理和后续功能说明。|
|开发设施|Python 与 npm 依赖锁、构建和测试命令、GitHub Actions 定义、安全检查、本机 MySQL 配置说明。|
|现有 MySQL80|已确认服务运行及 8.0.37 握手。用户常用实例缺少项目凭据，未认证，也未核验现有库和授权或写入数据。|

## 2. 实际代码结构

|位置|职责|
|---|---|
|[backend/app/main.py](../backend/app/main.py)、[api.py](../backend/app/api.py)|FastAPI 应用、请求标识、错误体和路由|
|[auth.py](../backend/app/auth.py)、[core](../backend/app/core)|会话、密码、配置与角色权限|
|[schemas.py](../backend/app/schemas.py)、[services.py](../backend/app/services.py)、[repositories.py](../backend/app/repositories.py)|输入模型、状态规则、事务和范围内查询|
|[models.py](../backend/app/models.py)、[db.py](../backend/app/db.py)、[初始迁移](../backend/alembic/versions/0001_crm.py)|MySQL ORM、连接管理、冻结的 Alembic DDL|
|[cli.py](../backend/app/cli.py)|连接检查、演示数据追加初始化|
|[frontend/src](../frontend/src)|同源 HTTP 客户端、查询缓存、受保护路由、页面和表单|
|[CI](../.github/workflows/crm-ci.yml)|构建、Lint、测试和文档安全检查|

## 3. MySQL

后端核验使用 CPython 3.12.14，前端使用 Node.js 22。测试与浏览器联调的进程未设置 LLM 变量。

在全新的独立数据目录和独立回环端口上，使用本机已安装的 MySQL 二进制运行 8.0.37。认证后执行 `SELECT VERSION()`。开发、迁移和测试分别使用独立账号。测试账号可见 `sales_copilot_test`，迁移账号可见 `sales_copilot`。应用连接时区为 `+00:00`，事务隔离为 READ COMMITTED，服务器默认 InnoDB 和 utf8mb4。执行 Alembic 后创建 `users`、`customers`、`contacts`、`opportunities`、`activities`、`tasks`、`audit_logs` 和 `auth_sessions`，以及 Alembic 自己的版本表。

UUID 列使用 ascii_bin，邮箱唯一约束使用 utf8mb4_0900_as_ci，表默认 utf8mb4_0900_ai_ci。商机金额使用 DECIMAL(18,2)，UTC 时间使用 DATETIME(6)，审计变更使用原生 JSON。客户范围、商机负责人/阶段、沟通历史和任务收件箱有索引。商机和沟通的联合外键约束阻止跨客户引用。任务审批标识保持空值，审计保留后续运行与审批标识。

演示初始化新增 5 个账号、5 个客户、5 个联系人、5 个商机、10 条沟通、5 条任务。第二次运行新增 0 行。两家“华星科技”具有不同 ID、行业及负责人。演示组织包含两个直属销售以及一个范围外销售，用于检查权限边界。

## 4. REST API

下表所有路径使用 `/api/v1` 前缀。对象 ID 使用完整 UUID。写请求依会话验证 CSRF，修改与归档携带版本。分页返回记录及下一页游标。

|资源|路径和方法|行为|
|---|---|---|
|状态|`GET /health`|进程存活|
|认证|`POST /auth/login`、`POST /auth/logout`、`GET /auth/me`、`POST /auth/permissions/check`|登录、退出、当前身份和界面能力提示|
|用户|`GET/POST /users`、`PATCH /users/{id}`|管理用户、直属主管、停用和密码重置|
|客户|`GET/POST /customers`、`GET/PATCH/DELETE /customers/{id}`|分页、搜索、负责人筛选、修改和归档|
|负责人|`GET /customers/owner-options`、`GET /customers/{id}/assignable-users`|授权范围的客户负责人及子记录可分派人员|
|联系人|`GET/POST /customers/{id}/contacts`、`GET/PATCH/DELETE /contacts/{id}`|查询、修改、归档客户联系人|
|商机|`GET/POST /opportunities`、`GET/PATCH/DELETE /opportunities/{id}`、`PATCH /opportunities/{id}/stage`|商机列表、修改、归档与阶段|
|沟通|`GET/POST /activities`、`GET/PATCH/DELETE /activities/{id}`|客户沟通和会议纪要|
|任务|`GET/POST /tasks`、`GET/PATCH/DELETE /tasks/{id}`、`PATCH /tasks/{id}/status`|手工任务、条件筛选与状态流转|

## 5. 前端

用户登录后按角色进入客户列表或用户管理。客户列表支持搜索、筛选和分页，详情分为联系人、商机、沟通和跟进任务。商机与任务拥有独立列表和对应流转操作。管理员管理用户。前端显示加载、空结果、请求错误、权限不足、版本冲突和提交结果。AI 能力页面说明开放阶段。

## 6. 已执行测试

|命令 / 场景|结果|
|---|---|
|`python -m alembic upgrade head --sql`|成功生成 MySQL DDL。|
|独立 MySQL 运行 `python -m alembic upgrade head`|测试和开发目标均迁移成功。一次性测试库也验证了 `downgrade base` 与重新升级。|
|隔离开发库运行 `python -m app.cli seed-demo` 两次|第一次新增 35 行，第二次新增 0 行。|
|Vite、Uvicorn 和隔离开发库的 HTTP 冒烟|通过。检查深链接 HTML 和代理、Cookie 登录、客户范围、创建/编辑/读取/归档、退出和退出后 401。|
|Playwright 驱动本机 Chrome|通过。使用隔离实例中的演示开发库验证登录、进入客户详情并读取联系人、新建/编辑客户、刷新后读取持久数据、推进商机阶段、完成任务和退出。|
|`python -m pytest -ra`|45 通过，0 失败，0 跳过。包含 11 项真实 MySQL 用例，其他 34 项为业务规则与 SQLite HTTP 契约用例。Starlette 测试客户端有一条 AnyIO 弃用提示。|
|`python -m ruff check backend`、`python -m pip check`|通过。|
|`npm run lint`、`npm test`、`npm run build`|通过。Vitest 8 通过，0 失败。覆盖登录/退出、客户加载/新建/编辑、商机阶段、任务状态和 403/409/网络错误。|
|`python scripts/check_design.py`、`python scripts/check_security.py`、`node --check docs/prototype/app.js`|通过。设计脚本检查 16 份文档和 16 幅 Mermaid 的基本结构。安全脚本无工作区密钥匹配，8 项 Git 忽略规则验证通过。|

## 7. 安全和验收边界

应用通过已忽略的根目录 `.env` 或进程变量配置，已检查前端源码和构建产物，未发现后端配置变量引用。模型密钥、数据库密码和会话密钥由后端处理。登录成功后只将会话原始值交给 HttpOnly Cookie，数据库保存摘要。CSRF 令牌在浏览器内存，写操作由服务端强制校验。限流以当前后端进程和来源 IP 为范围，适合本地及单进程演示，多实例部署需共享限流。数据库失败返回脱敏错误，审计与业务写入一起提交。

工作区未初始化 Git，跟踪、提交历史和 GitHub 远端密钥扫描均未验证。CI 已定义，GitHub 上的真实运行及日志尚未验证。现有 MySQL80 的账号、授权、已有数据和该实例的迁移仍需由用户在本机配置后核验。[配置说明](14-phase2-local-mysql.md)。

`npm audit` 与 `npm audit --omit=dev` 均报告两个与 React Router 6.30.6 相关的中等级别依赖条目，无高危或严重条目。当前工作台使用客户端渲染和固定导航路径。已保留通过构建与交互测试的版本，升级路由库时应复跑这些测试。

## 8. 与 Phase 1 的一致性

沿用客户归属、主管直属范围、管理员 CRM 隔离、货币、时区、业务实体、归档、版本和 MySQL 物理类型。阶段二补充受控的负责人选项和三个单条查询接口。审批和运行涉及的物理外键随对应阶段引入，当前数据库只接受人工任务来源。商机按 PRD 逐步推进，回退要求原因，终态重开要求主管与原因。任务可由待处理进入进行中，在进行中完成，待处理或进行中可取消。归档客户的历史在原权限下可读，写操作一律拒绝。

## 9. Phase 3 复用入口

后续工具可复用 `CRMService.get/list`、授权 `Repository`、`scope`、输入验证模型和业务字段序列化，以及客户、联系人、沟通和商机查询接口。演示初始化的稳定 UUID 提供同名消歧和范围撤销的样本。后续工具应在认证运行上下文中注入服务端 actor，沿用请求标识、授权与事务边界。
