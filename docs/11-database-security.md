# MySQL 本地环境与密钥安全配置

版本1.1 · 2026-11-19 · 仅设计和安全模板，不开发CRM、不建库/建表/迁移、不调用模型。实际核验结果见[调整报告](12-database-adjustment-report.md)。

## 1. 已确认技术基线

CRM采用MySQL 8.0.37、InnoDB、utf8mb4、表默认utf8mb4_0900_ai_ci；users.email单列utf8mb4_0900_as_ci唯一约束。FastAPI、SQLAlchemy 2.x、PyMySQL、Alembic。CHAR(36)应用UUID、DECIMAL(18,2)、DATETIME(6) UTC、原生JSON、SQLAlchemy Boolean映射TINYINT(1)+CHECK。完整字段及替代索引见[数据模型](05-data-model.md)。

优先连接本机127.0.0.1:3306，不安装新服务，不接管或删除已有库。建议开发sales_copilot、测试sales_copilot_test。MongoDB不进入Phase 2，Phase 3再核验版本、部署和搜索组件；RAG最终向量引擎、文档/分块物理存储及LangGraph checkpoint适配器均未指定，逻辑实体和引用能力保持。

## 2. 连接核验流程（只读优先）

先确认服务与端口，再通过后端环境或本机客户端安全输入凭据；不能在聊天、命令参数、日志或README粘贴真实密码。当前环境未提供凭据，因此只接收了服务握手，未认证、未执行SQL。后续可在本机使用mysql客户端的交互密码提示（仅本机输入，不回传密码）执行以下只读SQL；也可由后端从环境加载连接，错误输出必须脱敏。

```sql
SELECT VERSION(), @@version_comment, @@port;
SELECT @@default_storage_engine, @@character_set_server,
       @@collation_server, @@sql_mode, @@session.time_zone;
SELECT CURRENT_USER();
SHOW GRANTS FOR CURRENT_USER;
SELECT SCHEMA_NAME, DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME
FROM information_schema.SCHEMATA
WHERE SCHEMA_NAME IN ('sales_copilot', 'sales_copilot_test');
SELECT TABLE_SCHEMA, TABLE_NAME, ENGINE, TABLE_COLLATION
FROM information_schema.TABLES
WHERE TABLE_SCHEMA IN ('sales_copilot', 'sales_copilot_test');
```

SHOW GRANTS结果仅本机审阅，不直接粘贴到公开报告。表存在不能说明无数据；information_schema的InnoDB行数估计也不能证明表为空。发现同名库/表先停止任何初始化，确认归属、备份和数据保留，再制定显式迁移策略。未有凭据不能声称权限足够或库不存在。握手版本仍需在认证后用SELECT VERSION()复核。

SQL模式至少包含STRICT_TRANS_TABLES、NO_ENGINE_SUBSTITUTION，不依赖静默截断；避免为项目改坏现有MySQL全局设置。每个应用连接设置time_zone='+00:00'、utf8mb4，必要的隔离级别READ COMMITTED使用连接级配置。表ENGINE和collation通过迁移明确声明，不假设server默认已满足要求。

## 3. 账号与迁移权限

|用途|范围|权限原则|
|---|---|---|
|运行账号|仅sales_copilot业务表|SELECT/INSERT/UPDATE；按保留清理需要授予指定表DELETE；audit_logs只SELECT/INSERT，不UPDATE/DELETE；无DDL、无全局权限|
|迁移账号|仅目标开发库|显式DDL权限CREATE/ALTER/DROP/INDEX/REFERENCES及迁移确需的DML；不授GRANT OPTION、FILE、SUPER等全局权限|
|测试账号|仅sales_copilot_test|测试迁移及清理所需权限；禁止访问开发库；运行凭据不被测试复用|
|checkpoint账号（Phase 3）|仅最终确定的checkpoint表|按持久化协议最小权限，不访问客户业务表|

以上为未来授权设计，本次没有创建账户或授权。优先使用已有合适非root账户；不足时由本机管理员按最小权限配置。建库是后续明确步骤，不借“检查连接”自动执行。DDL隐式提交，Alembic前需目标确认、备份、测试库演练与恢复方案；不能用create_all()或无条件DROP DATABASE。

## 4. 本地.env与后端配置契约

1. 从根目录[.env.example](../.env.example)复制为.env，只在本机编辑真实值；.env不加密，应限制本机文件访问，不放共享/公开同步目录。
2. 后续后端用pydantic-settings读取环境，显式指定本地.env；进程环境优先于文件，环境文件不是任意脚本，不执行内容。Phase 2才实现该模块，本次模板不代表已有加载能力。
3. DATABASE_URL、TEST_DATABASE_URL使用mysql+pymysql方言，charset=utf8mb4；MIGRATION_DATABASE_URL单独配置，迁移进程取用，运行进程不持有DDL密码。URL包含特殊字符时正确编码，或用SQLAlchemy URL.create从分项环境变量构造，禁止手工拼接。
4. 校验URL方言、库名/主机白名单、非占位密码、配置完整性；测试目标必须是独立允许的测试库，禁止开发/测试URL同目标。LLM配置在Phase 2可空，不能为无AI功能的CRM启动强制要求Key。
5. SESSION_SECRET本机生成至少32字节密码学随机值；不提交，不打印；轮换后撤销旧会话。不用示例固定串当真实值。
6. 日志不打印settings、os.environ、完整URL、请求鉴权头、API Key或数据库参数；SQLAlchemy echo=False、hide_parameters=True，异常只输出分类码/request_id，保留的堆栈也必须先脱敏。连接池设置pool_pre_ping、合理pool_recycle（低于服务端wait_timeout）、连接数/超时；同步PyMySQL调用放同步路由/线程池。

当前.env.example的USER/PASSWORD等都是明确占位值；LLM_KEY等真实值全部空。本次未创建含凭据的.env，不安装数据库或驱动，不运行付费API。

## 5. 前后端与第三方安全边界

LLM API Key、数据库密码、Session Secret、第三方Token、未来MCP凭据只在后端环境或机密管理系统。禁止出现在React代码、浏览器存储、VITE_*（Vite公开变量会编译进前端）、网络响应、SSE、测试fixture、日志、异常页、文档、Docker镜像层或Git提交。浏览器只调用FastAPI；后端代理模型请求并检查权限/预算，绝不把Key返回前端。供应商base_url要受控，不能接受客户端随意指定以防凭据发往恶意主机。

## 6. Git与GitHub检查

[.gitignore](../.gitignore)覆盖根目录与嵌套.env/.env.*、*.pem、*.key，同时允许.env.example。忽略规则不影响已跟踪文件，不清除Git历史，也不阻止强制git add -f；必须配合检查。

上传前运行 `python scripts/check_security.py`，该脚本只输出文件/行号/风险类别，不输出命中正文或密钥；扫描为启发式，不能证明不存在任意格式秘密。扫描工作区文本、已跟踪文件，以及当前本地仓库所有可达历史blob；没有仓库时明确跳过跟踪/历史。忽略规则在临时空仓库用Git真实匹配验证，不初始化本项目仓库。脚本不自动删除、取消跟踪或改写历史。

需要在本机逐项检查：

1. 跟踪文件：不应包含真实.env、私钥、证书私钥、数据库转储或机密文件；.env.example只允许占位/空值。
2. 本地扫描：包括本地被忽略的.env；若其含真实值属于预期本地配置，不应打印内容，但必须确认它未被跟踪。本地扫描命中不能直接断言密钥已泄露。
3. 历史：扫描本地所有可达分支/标签blob；浅克隆、未获取远程分支、reflog、LFS、发布附件和CI产物不包含在保证内。发布前需获取授权范围内完整历史并另查远端Secret Scanning。
4. 忽略规则：根/嵌套.env和.env.local、*.key/*.pem被忽略，根/嵌套.env.example允许跟踪。
5. Docker Compose（尚无配置）：未来使用环境变量引用，不硬编码Key/password；只把需要的后端变量传给后端，前端不得挂载.env，构建上下文用.dockerignore排除秘密；不输出展开后的docker compose config。
6. CI（尚无配置/日志）：使用GitHub Secrets，不开set -x，不dump环境，不上传.env/数据库转储；审查工作流与实际运行日志，包括失败路径。掩码只是补充，不是日志安全证明。

若.env已被跟踪，先本机备份，再对明确路径执行git rm --cached（保留本地文件），并审核历史；本次无Git仓库，因此无取消跟踪操作。若真实密钥曾进入提交，应立即撤销或轮换，再规划git-filter-repo等历史清理及协作同步，检查远端分支、PR、fork、缓存和构建产物；不能仅删文件就宣称泄露已解决。历史改写需单独审阅执行范围，当前不执行。

## 7. 进入Phase 2的条件

静态设计可进入实现：字段类型、索引、权限、事务、API409语义均明确。执行数据库迁移前仍必须完成认证连接、实际权限、同名库/数据保留、服务端配置、独立测试库/账号及备份确认。模型/RAG和checkpoint持久化选型不是Phase 2依赖，留待Phase 3，不为此引入MongoDB。
