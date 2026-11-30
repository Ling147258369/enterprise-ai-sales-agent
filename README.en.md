# Sales Copilot AI

**Enterprise AI Sales and Customer Management Agent**

[简体中文](README.md)

React · TypeScript · FastAPI · MySQL · MongoDB · LangGraph · Multi-Agent · MCP · RAG · Human-in-the-loop

A personal B2B sales prototype that connects customer history and opportunities in a lightweight CRM to product knowledge, visit preparation, meeting follow-ups, and human-approved CRM writes. Managers see progress on the same records in a dedicated workspace.

![Sales workspace using fictional records](docs/screenshots/02-sales-workbench.png)

## Capabilities

| Workflow | Implementation |
|---|---|
| CRM and collaboration | Login, accounts, contacts, opportunities, activities, tasks, individual performance, direct reports, and audit records |
| Customer analysis and product matching | Role-scoped CRM facts and product retrieval with navigable citations |
| Visits and follow-ups | Visit plans, structured meeting notes, email drafts, and action proposals |
| Approval and writeback | Inspect, edit, approve, or reject an action with idempotency and version checks |
| Observability | Backend SSE progress, structured tracing, and comparative evaluation |

## Architecture

```mermaid
flowchart LR
 UI["React / Vite"] -->|"REST / SSE"| API["FastAPI"]
 API --> CRM["CRM services"] --> DB[("MySQL 8.0.37")]
 API --> G["LangGraph Supervisor"]
 G --> A["Three specialists, delegated as needed"]
 A --> MCP["MCP or in-process tools"] --> CRM
 A --> RAG["Permission-filtered retrieval"] --> MONGO[("MongoDB")]
 G --> LLM["Qwen chat model"]
 RAG --> EMB["Embeddings"]
 API --> H["Human approval"] --> CRM
 G --> T["Tracing and evaluation"]
```

React, Ant Design, and TanStack Query power the workspaces. FastAPI, Pydantic, SQLAlchemy, and Alembic support the business APIs and storage. The Supervisor delegates to Customer Insight, Product Knowledge, and Sales Workflow. The evaluation also runs a Simple Workflow that calls business tools directly.

[Seven architecture and workflow diagrams](docs/architecture/README.md) · [Product requirements](docs/01-PRD.md) · [System design](docs/03-architecture.md)

## Product walkthrough

[Sign-in](docs/screenshots/01-login.png) · [Manager dashboard](docs/screenshots/03-manager-dashboard.png) · [AI assistant](docs/screenshots/04-ai-assistant.png) · [Customer details](docs/screenshots/05-customer-detail.png) · [Opportunity board](docs/screenshots/06-opportunities.png) · [Gallery](docs/screenshots/README.md) · [Walkthrough script](docs/portfolio/demo-script.md)

## Run locally on Windows

Use Python 3.12, Node.js 22, and MySQL 8.0.37. Follow the [local setup guide](docs/local-development.md) to configure the app, migration, and test accounts on isolated databases and create a local `.env` from the example. From the project root, run the backend and frontend in separate terminals.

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

Open the [workspace](http://127.0.0.1:5173/). For AI retrieval, configure MongoDB, Chat Completions, and the embedding provider. To enable MCP, configure the same signing secret on both processes and run `.venv/Scripts/python -m uvicorn mcp_server.server:create_app --factory --host 127.0.0.1 --port 8765` in the backend directory. Sign in as the demo administrator and index the [fictional Atlas guide](examples/knowledge/atlas.md). Without provider credentials, use the seeded CRM, static prototype, screenshots, or fixture-based tests in `backend` with `python -m evaluation --suite smoke` and `python -m pytest -ra`.

## Example prompts

- From the fictional 华星科技 account, summarize its recent needs and open questions using CRM history.
- Ask which deployment options Atlas supports and open the source citation.
- Ask for a visit agenda and pilot acceptance questions based on that customer's needs and the Atlas guide.
- Paste fictional meeting notes requesting on-premises deployment and technical documents, then review the proposed follow-up task.

## Evaluation and security

Phase 6 uses 15 distinct cases. The mock baseline and optimized run each passed all 90 planned executions. In the historical Qwen evaluation, Simple passed 27/27 normal tasks and Multi passed 26/27. The MCP change reduced tool discovery round trips. The measured samples showed no end-to-end latency improvement. [Evaluation evidence](docs/evaluation.md)

The CRM and knowledge APIs enforce role and record scope. MCP verifies signed sessions and restricts callable tools. Writes go through human approval, version and idempotency checks, and audit logging. Generated citations are checked against supplied evidence. [Security](SECURITY.md)

## Scope and license

This is a local portfolio prototype. Some manager analytics extensions are incomplete, and the live evaluation used a limited sample. The project license is pending owner confirmation. [Implementation report](docs/18-phase7-implementation-report.md) · [Portfolio](docs/portfolio/project-overview.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)
