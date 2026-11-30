# Sales Copilot AI

**企业级 AI 销售与客户管理智能体**

Enterprise AI Sales and Customer Management Agent · [English](README.en.md)

React · TypeScript · FastAPI · MySQL · MongoDB · LangGraph · Multi-Agent · MCP · RAG · Human-in-the-loop

Sales Copilot AI 是一个面向 B2B 销售的个人应用原型。销售人员从轻量 CRM 获取客户历史和商机事实，从企业知识库取得产品依据，生成拜访和会后跟进建议，再由人确认需要写回的任务。主管可以在自己的工作台查看同一业务记录的进展。

![销售个人工作台，显示虚构销售记录](docs/screenshots/02-sales-workbench.png)

## 核心功能

| 场景 | 实现 |
|---|---|
| CRM 与协作 | 登录、客户、联系人、商机、活动、任务、个人业绩、直属团队和审计记录 |
| 客户分析与产品匹配 | 按角色读取 CRM 证据，结合企业知识检索，显示可定位的事实来源 |
| 拜访与跟进 | 生成拜访方案、结构化会议纪要、邮件草稿及行动提案 |
| 审批与写回 | 审阅及修改提案，批准或拒绝，以幂等和版本校验控制写入 |
| 可观察性 | 后端 SSE 执行状态、结构化 Trace、双架构自动化评测 |

## 架构

```mermaid
flowchart LR
 UI["React / Vite"] -->|"REST / SSE"| API["FastAPI"]
 API --> CRM["CRM 服务"] --> DB[("MySQL 8.0.37")]
 API --> G["LangGraph Supervisor"]
 G --> A["按需委派三个专业 Agent"]
 A --> MCP["MCP 或进程内 CRM 工具"] --> CRM
 A --> RAG["权限过滤与向量检索"] --> MONGO[("MongoDB")]
 G --> LLM["千问模型"]
 RAG --> EMB["Embedding"]
 API --> H["人工审批"] --> CRM
 G --> T["Trace / Evaluation"]
```

React、Ant Design 和 TanStack Query 组织工作台及服务端状态。FastAPI、Pydantic、SQLAlchemy 和 Alembic 管理业务 API 与存储。Supervisor 按任务委派 Customer Insight、Product Knowledge、Sales Workflow；评测可选择直连业务工具的 Simple Workflow。未知业务事实需人工核实。

[七张架构与流程图](docs/architecture/README.md) · [PRD](docs/01-PRD.md) · [系统设计](docs/03-architecture.md) · [Agent 设计](docs/04-agent-design.md)

## 产品截图与演示

[登录](docs/screenshots/01-login.png) · [主管工作台](docs/screenshots/03-manager-dashboard.png) · [AI 助手](docs/screenshots/04-ai-assistant.png) · [客户详情](docs/screenshots/05-customer-detail.png) · [商机看板](docs/screenshots/06-opportunities.png) · [截图与说明](docs/screenshots/README.md) · [演示分镜](docs/portfolio/demo-script.md)

## Windows 快速启动

需要 Python 3.12、Node.js 22 和 MySQL 8.0.37。先按 [完整启动指南](docs/local-development.md) 克隆或切换至本项目、准备专用演示库并填写根目录 `.env`。以下命令从项目根目录开始，在独立终端启动服务。

```powershell
cd backend
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.lock
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.cli seed-demo --confirm-demo-database
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
cd frontend
npm ci
npm run dev
```

打开 [应用](http://127.0.0.1:5173/)。AI 检索需要 MongoDB、Chat Completions 和 Embedding 配置。启用 MCP 时，在 `backend` 运行 `.venv/Scripts/python -m uvicorn mcp_server.server:create_app --factory --host 127.0.0.1 --port 8765`，为两个服务填写相同的 MCP 签名配置。用管理员账号上传并索引 [虚构 Atlas 资料](examples/knowledge/atlas.md)。无模型密钥可浏览 CRM、静态原型和已有截图，也可在 `backend` 执行 `python -m evaluation --suite smoke` 或 `python -m pytest -ra` 运行固定夹具。

## 试用提问

- 客户详情「AI 客户分析」中输入“根据华星科技的历史沟通总结需求和待确认问题”。
- 上传 Atlas 资料后提问“Atlas 支持哪种部署方式？请引用来源”。
- 生成拜访方案时输入“结合华星科技的需求和 Atlas 本地部署能力，准备议程与试点验收问题”。
- 在会后跟进页面粘贴“客户希望本地部署，请三个工作日内提供技术资料，预算待确认”，检查建议后审批。

## 评测与安全

Phase 6 包含 15 个独立案例。Mock 基线与优化后各执行 90 次，两种架构均通过全部固定夹具。历史真实千问正常任务 Simple 27/27、Multi 26/27。优化减少了已知工具的发现往返，本机样本未显示端到端延迟改善。 [评测详情](docs/evaluation.md)

角色与记录级授权覆盖 CRM 与知识来源。MCP 使用签名会话与工具白名单。写入经过人工审批、版本与幂等校验并记录审计。模型接收受限证据，结果引用需通过校验。 [安全说明](SECURITY.md)

## 范围与授权

当前为本地运行的个人项目原型。主管经营分析等部分扩展入口尚未完成，真实模型结果来自有限样本。 [验收与已知限制](docs/18-phase7-implementation-report.md) · [作品集](docs/portfolio/project-overview.md)

项目许可证由所有者确认。 [第三方资源](THIRD_PARTY_NOTICES.md)
