"""Phase 1 静态设计检查；不调用模型、不访问数据库、不执行业务测试。"""
from pathlib import Path
import re
import sys
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[1]
errors = []
files = [*sorted(ROOT.glob("README*.md")), *sorted((ROOT / "docs").rglob("*.md"))]
required = ["00-product-baseline.md", "01-PRD.md", "02-business-workflows.md",
            "03-architecture.md", "04-agent-design.md", "05-data-model.md",
            "06-api-tools.md", "07-ui-spec.md", "08-acceptance-roadmap.md",
            "09-consistency-report.md", "10-phase1-report.md"]
required += ["11-database-security.md", "12-database-adjustment-report.md"]
for name in required:
    if not (ROOT / "docs" / name).is_file():
        errors.append(f"缺文件：{name}")
links = 0
diagrams = 0
for path in files:
    text = path.read_text(encoding="utf-8")
    if text.count("```") % 2:
        errors.append(f"代码块未闭合：{path.name}")
    for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
        if re.match(r"https?://|#", target):
            continue
        target = target.split("#")[0]
        links += 1
        if not (path.parent / target).exists():
            errors.append(f"链接不存在：{path.name} → {target}")
    for block in re.findall(r"```mermaid\s*\n(.*?)```", text, re.S):
        diagrams += 1
        first = block.strip().splitlines()[0]
        if not re.match(r"flowchart (TD|TB|LR)|sequenceDiagram|erDiagram", first):
            errors.append(f"未知图类型：{path.name} / {first}")
        # ER图中的 o{ 是合法基数标记，不能按普通括号配对检查。
        if first.startswith("flowchart") and (block.count("[") != block.count("]") or block.count("{") != block.count("}")):
            errors.append(f"图括号不匹配：{path.name}")

for name in ["01-PRD.md", "08-acceptance-roadmap.md"]:
    text = (ROOT / "docs" / name).read_text(encoding="utf-8")
    for i in range(1, 7):
        if f"FR-{i:02}" not in text:
            errors.append(f"缺需求 FR-{i:02}：{name}")
model = (ROOT / "docs/05-data-model.md").read_text(encoding="utf-8")
for table in ["users", "customers", "contacts", "opportunities", "activities", "tasks",
              "documents", "document_chunks", "agent_runs", "approvals", "audit_logs"]:
    if f"## {table}\n" not in model:
        errors.append(f"缺核心表：{table}")

# 当前有效的设计不能重新引入旧技术依赖；调整报告允许说明历史差异。
for path in [ROOT / "README.md", *sorted((ROOT / "docs").glob("0[0-8]-*.md"))]:
    content = path.read_text(encoding="utf-8")
    if re.search(r"PostgreSQL|Postgres\b|pgvector|TIMESTAMPTZ|JSONB|pg_trgm|vector\(d\)", content, re.I):
        errors.append(f"有效设计仍含旧技术依赖，请人工复核：{path.name}")
for marker in ["MySQL 8.0.37", "InnoDB", "CHAR(36)", "DECIMAL(18,2)",
               "DATETIME(6)", "utf8mb4_0900_as_ci", "active_sha256", "PyMySQL"]:
    if marker not in model:
        errors.append(f"缺MySQL约定：{marker}")
env_example = ROOT / ".env.example"
if not env_example.is_file():
    errors.append("缺安全配置模板.env.example")
else:
    config = dict(line.split("=", 1) for line in env_example.read_text(encoding="utf-8").splitlines()
                  if line and not line.startswith("#") and "=" in line)
    for key in ["LLM_API_KEY", "EMBEDDING_API_KEY", "SESSION_SECRET", "CRM_MCP_SECRET"]:
        if config.get(key) != "":
            errors.append(f"模板敏感项必须为空：{key}")
    if not config.get("DATABASE_URL", "").startswith("mysql+pymysql://USER:PASSWORD@"):
        errors.append("模板DATABASE_URL必须使用明确占位值")

class LocalAssets(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("src", "href") and value and not value.startswith("#"):
                if re.match(r"https?://|//", value):
                    errors.append(f"原型有外部依赖：{value}")
                elif not (ROOT / "docs/prototype" / value).exists():
                    errors.append(f"原型资源缺失：{value}")

LocalAssets().feed((ROOT / "docs/prototype/index.html").read_text(encoding="utf-8"))
js = (ROOT / "docs/prototype/app.js").read_text(encoding="utf-8")
if re.search(r"\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket|new\s+EventSource", js):
    errors.append("原型存在网络调用，请人工复核")
print(f"Markdown 文件：{len(files)}；本地链接：{links}；Mermaid结构检查：{diagrams}幅")
print("注意：Mermaid仅检查类型、括号及代码块，不等于完整解析或渲染；未验证浏览器行为。")
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("PASS：文件、本地链接、需求编号、核心实体、资源依赖静态检查通过。")
