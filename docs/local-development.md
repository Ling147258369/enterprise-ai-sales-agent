# Windows 本地运行

需要 Python 3.12、Node.js 22、Git 和 MySQL Server 8.0.37。MongoDB 用于知识分块和向量，基础 CRM 可独立运行。项目依赖锁定在 [requirements.lock](../backend/requirements.lock) 和 [package-lock.json](../frontend/package-lock.json)。LangGraph 1.2.24、MCP SDK 1.30.0、PyMySQL 与 PyMongo 随后端锁安装。

```powershell
git clone <已确认的-GitHub-URL> Sales-Copilot-AI
cd Sales-Copilot-AI
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
cd backend
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.lock
```

仓库地址确认前，可从已有项目目录开始。按 [MySQL 账号和权限说明](14-phase2-local-mysql.md) 为演示实例准备 `sales_copilot` 库，并为自动化测试准备独立实例或专用 `sales_copilot_test` 库。使用 `DATABASE_URL` 配置运行账号，`MIGRATION_DATABASE_URL` 配置迁移账号，`TEST_DATABASE_URL` 配置独立测试账号。连接串凭据支持 URL 编码。已有业务库由其维护者管理，演示数据使用独立实例。以独立随机值填写 `SESSION_SECRET` 和 12–256 字符的 `DEMO_PASSWORD`。

```powershell
# backend，确认指向演示实例后执行
.venv/Scripts/python -m app.cli check-db --target migration
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.cli check-db --target development
.venv/Scripts/python -m app.cli seed-demo --confirm-demo-database
```

Alembic 当前 head 为 `0006_sales_preferences`。种子脚本按稳定 ID 新增虚构角色、客户、联系人、商机、拜访、会议纪要和任务。重复运行保留已存在记录，账号冲突时回滚。用 `sales1@sales-copilot.example.com`、`manager@sales-copilot.example.com` 或 `admin@sales-copilot.example.com` 及首次初始化的本地密码登录，也可用当前域的短账号。已有演示账号可沿用其原完整邮箱。审批记录由演示流程中的真实提案和用户决策生成。

## AI、知识库与 MCP

在根目录本机环境配置 Chat Completions 和 Embedding 的供应商、地址、模型和密钥。千问 DashScope 官方兼容接口可选 `dashscope`，自定义兼容地址可配置 `LLM_BASE_URL` 和 `EMBEDDING_BASE_URL`。依据实际 Embedding 模型填写维度，配置独立的 `MONGODB_URL` 和 `MONGODB_DATABASE`。文档原件默认进入 `data/knowledge/uploads/`。管理员通过知识库「测试连接」，上传 [虚构产品资料](../examples/knowledge/atlas.md)，等待「可检索」，再试「Atlas 支持哪种部署方式？」。已存在的同一份资料可继续使用。上传和索引会调用已配置的 Embedding 服务。

启用 MCP 时设置 `CRM_MCP_URL=http://127.0.0.1:8765/mcp`，在两端共享同一个独立随机 `CRM_MCP_SECRET`。另开 PowerShell，在 `backend` 执行：

```powershell
.venv/Scripts/python -m uvicorn mcp_server.server:create_app --factory --host 127.0.0.1 --port 8765
```

在 [MCP 健康检查](http://127.0.0.1:8765/health) 查看启动状态。不启用 MCP 时将 URL 留空，应用可使用进程内 CRM 工具。

## 启动

```powershell
# backend
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
# 另开终端，从项目根目录开始
cd frontend
npm ci
npm run dev
```

打开 [工作台](http://127.0.0.1:5173/) 或 [API 文档](http://127.0.0.1:8000/docs)。Vite 默认代理 `/api` 至本机 8000。遇到登录问题可以先查看迁移和演示账号状态，遇到 409 时刷新记录后重试。

## 无 API Key 和自动化验证

从 [静态原型](prototype/index.html) 可查看 Phase 1 交互。全栈 CRM 可用演示库启动。Mock 模型是测试与评测入口的固定夹具，常规前端启动不会自动切入 Mock。

```powershell
# backend
.venv/Scripts/python -m pytest -m "not mysql and not mongo" -ra
.venv/Scripts/python -m pytest -ra
.venv/Scripts/python -m evaluation --suite smoke
.venv/Scripts/python -m evaluation --suite all --repetitions 3
# frontend
npm run lint
npm test
npm run build
# 项目根目录
backend/.venv/Scripts/python -m ruff check backend
python scripts/check_design.py
python scripts/check_security.py --require-history
```

完整 pytest 仅使用明确配置的独立库执行对应集成项。MongoDB 测试读取当前终端的 `TEST_MONGODB_URL`，测试在该实例中创建并删除随机命名的夹具库。Windows 已安装指定 MySQL 服务端二进制时，可用 `backend/.venv/Scripts/python scripts/run_phase6_isolated_mysql.py -- -m pytest -m mysql -ra` 启动一次性测试实例。真实评测的费用预检见 [Phase 6 报告](17-phase6-implementation-report.md)。

### 可选浏览器验收

在已初始化、可写的专用演示实例上启动前后端。现有浏览器脚本会新增或更新虚构商机、拜访和任务。通过项目根目录的 PowerShell 运行：

```powershell
npm install --prefix data/browser-tools playwright
$env:PHASE45_PLAYWRIGHT = (Resolve-Path data/browser-tools/node_modules/playwright).Path
$env:PHASE45_FRONTEND = 'http://127.0.0.1:5173'
$env:PHASE45_CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
Set-Item -Path Env:DEMO_PASSWORD -Value ([System.Net.NetworkCredential]::new('', (Read-Host '当前隔离演示库的密码' -AsSecureString)).Password)
$env:PHASE45_REAL_AI = '0'
$env:PHASE46_BROWSER = '1'
try { node scripts/phase45_browser.cjs } finally { Remove-Item Env:DEMO_PASSWORD }
```

使用实际 Chrome 路径。脚本分别以销售和主管登录，核对活动状态、纪要与任务，测试商机拖拽和 Swipe Deck。此入口默认使用 CRM 流程。无 API Key 的 AI 流程可使用上述 Mock 自动化评测。
