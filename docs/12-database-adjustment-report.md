# 数据库技术栈调整与安全配置报告

2026-11-19 · 设计修订1.1。执行范围：数据库技术方案、文档、环境只读核验及安全模板；不实现Phase 2业务、不执行建库/建表/迁移、账户授权或真实LLM调用。

## 1. 调整结果

CRM主库已统一为MySQL 8.0.37 / InnoDB / utf8mb4，SQLAlchemy 2.x + PyMySQL + Alembic；默认表排序utf8mb4_0900_ai_ci，邮箱列utf8mb4_0900_as_ci。UUID为应用生成CHAR(36)、金额DECIMAL(18,2)、时间DATETIME(6) UTC、结构数据使用JSON。六项MVP、API业务语义、LangGraph+确定性工具+按需能力、审批与幂等原则保持不变。

当前有效设计不再依赖PostgreSQL、pgvector、其原生类型/索引或专用checkpoint saver；本报告中的旧名称仅用于说明迁移差异。MongoDB不进入Phase 2，也未被指定为最终RAG引擎。documents/document_chunks及原文/分块/embedding/引用逻辑保留，物理方案Phase 3能力评估后确定。

## 2. 本机MySQL只读检查

|检查项|实际结果|边界|
|---|---|---|
|服务|MySQL80 Running；MySQL57 Stopped|不启停或修改任何服务|
|本机连接|127.0.0.1:3306收到MySQL协议握手|仅TCP可达，未完成账户认证|
|握手版本|8.0.37|未登录执行SELECT VERSION()，后续认证后复核|
|客户端|已定位本机MySQL Server 8.0的bin/mysql.exe|PATH未发现mysql；无需安装新数据库|
|连接凭据|当前进程未发现相关数据库/模型/Session配置变量，工作区没有本地.env|未搜索或输出用户其他位置保存的秘密|
|驱动|当前Python未安装PyMySQL|只规定未来驱动，本次不安装依赖|
|账户权限|尚未验证|缺少本地连接凭据，未认证、未执行SHOW GRANTS|
|开发/测试库及已有数据|尚未验证|不能据此声称sales_copilot不存在或为空；没有删除、覆盖或初始化|
|实际engine/collation/sql_mode|尚未验证|设计明确要求不等于服务器已经配置好|

未要求用户在聊天中提供密码。后续在本机.env或环境变量配置，再按[安全配置](11-database-security.md)进行只读核验。本次没有执行SQL，也没有建立正式应用连接。

## 3. 关键兼容差异与替代

|旧设计依赖/风险|MySQL替代与原因|
|---|---|
|数据库原生UUID|全部主外键CHAR(36) ascii_bin，应用UUID；API UUID字符串不变|
|numeric(14,2)|DECIMAL(18,2)+Python Decimal；API字符串，拒绝超精度/越界，禁止Float|
|TIMESTAMPTZ|DATETIME(6)不携带时区，应用aware UTC转换与读回附UTC；连接time_zone='+00:00'|
|JSONB|原生JSON仅非关系结构；应用初始化默认容器与schema校验；哈希仍按应用规范JSON|
|Boolean存储|SQLAlchemy Boolean→TINYINT(1)，显式CHECK 0/1|
|lower(email)唯一|邮箱列大小写不敏感、重音敏感collation+普通UNIQUE；应用规范化，数据库防并发重复|
|活跃文档部分唯一索引|若元数据落MySQL，active_sha256生成列+UNIQUE，归档返回NULL；不使用错误的(sha256,archived_at)唯一键|
|TEXT唯一索引|storage_key限长VARCHAR(255) ascii_bin；checkpoint_thread_id改CHAR(36)；不依赖前缀唯一|
|正文30000字符TEXT|utf8mb4可能超65535字节，活动content用MEDIUMTEXT，其他TEXT设字节上限|
|原生向量/HNSW/pg_trgm|不带入CRM MySQL设计；向量检索Phase 3选型，客户名称MVP普通前缀索引/小规模子串扫描|
|专用checkpoint saver/schema|Phase 3选MySQL兼容持久化适配器，验证BaseCheckpointSaver协议及恢复，不宣称官方MySQL实现已存在|
|事务/锁|InnoDB、业务READ COMMITTED、FOR UPDATE、MySQL 8支持SKIP LOCKED；死锁/超时完整回滚有界重试|
|乐观锁|version条件UPDATE+递增；冲突409，批量更新手动保证version条件|
|可回滚DDL假设|MySQL DDL隐式提交，Alembic先测试库演练和备份；禁止create_all()替代迁移|
|复合FK/MATCH|列类型/长度/collation一致；不声明MATCH子句，服务校验同客户/权限/归档|
|原生RLS规划|未来组织隔离靠服务scope与复合约束，不能宣称MySQL有原生RLS|

若RAG元数据和向量分离，发布ready使用版本状态机/补偿，不假定分布式ACID；审批任务写回仍在MySQL一个事务内，不受未来向量引擎选择影响。

## 4. 修改与新增文件

|文件|改动|
|---|---|
|[README](../README.md)|技术栈/架构图改MySQL；新增配置、RAG策略和安全导航|
|[00 产品基线](00-product-baseline.md)|记录正式数据库决策、密钥边界及A-07待选型|
|[01 PRD](01-PRD.md)|数据库兼容、测试与安全约束，不改六功能|
|[02 业务流程](02-business-workflows.md)|参与组件统一MySQL|
|[03 架构](03-architecture.md)|图/时序/ADR、checkpoint替代、RAG与连接方案|
|[04 Agent设计](04-agent-design.md)|持久化适配器门禁及Key不入state/checkpoint|
|[05 数据模型](05-data-model.md)|全部字段、排序/索引/约束、UTC/Decimal、事务与Alembic适配|
|[06 API工具](06-api-tools.md)|数据库映射与409/422语义、驱动异常脱敏；路径不变|
|[08 验收路线](08-acceptance-roadmap.md)|MySQL独立测试库、类型/并发测试、Phase 3选型门禁|
|[09 一致性检查](09-consistency-report.md)|标明当前修订与历史检查边界|
|[10 阶段报告](10-phase1-report.md)|数据库总结同步、指向本报告|
|[11 数据库安全配置](11-database-security.md)|新增连接只读清单、账号/迁移/测试库、Key/Git安全方案|
|[12 调整报告](12-database-adjustment-report.md)|新增本报告|
|[.gitignore](../.gitignore)|补全嵌套.env、私钥忽略与模板例外|
|[.env.example](../.env.example)|新增MySQL开发/测试占位URL及空密钥配置|
|[check_design.py](../scripts/check_design.py)|加入MySQL技术一致性、模板空值及新文档检查|
|[check_security.py](../scripts/check_security.py)|新增不输出密钥正文的工作区/可达Git历史启发式扫描及真实Git忽略规则测试|

静态原型、UI规范、原有Word文件未改变。临时修订脚本已移除，不保留含旧技术设计的可重复改写脚本。

## 5. 安全检查结果

- .env.example只包含USER/PASSWORD、TEST_USER/TEST_PASSWORD占位值；LLM_API_KEY、SESSION_SECRET及第三方/MCP Token为空；没有新增含真实凭据的.env。
- Git实际忽略规则验证：根/嵌套.env和.env.*、*.pem/*.key被忽略；根/嵌套.env.example允许跟踪，8项均通过。验证使用临时空Git元数据，不初始化本工作区。
- 工作区启发式密钥扫描未发现匹配项；只输出数量/文件/行号/类别，不输出密钥或命中正文；不代表无任意格式秘密的绝对保证。
- 本工作区没有Git仓库（含父目录解析也未找到），因此跟踪文件、提交历史、远程与GitHub Secret Scanning未验证；没有需要执行的取消跟踪或历史改写操作。
- 当前无Docker Compose、CI工作流/运行日志；不能声称其敏感信息检查通过。未来上传前须按安全清单核验真实文件与日志。
- 未发现已提交密钥的证据，也不能在没有历史时证明历史安全；若后续发现泄露，必须立即撤销/轮换并清理历史，不能仅删除文件。

## 6. 一致性检查与未完成事项

已执行 `python scripts/check_design.py`：14份中文入口/设计文档、82个本地链接、16幅Mermaid基础结构通过；11核心逻辑实体、FR-01至06、MySQL类型约定及环境模板空值检查通过。`node --check docs/prototype/app.js`通过。`python scripts/check_security.py`扫描22个UTF-8文本文件，匹配项0，8项忽略规则验证通过。当前有效设计全文搜索已移除旧主库/向量依赖；API语义及Agent原则保留。Mermaid仅基础结构检查，没有完整解析/渲染；原型未改动，不重报未执行的浏览器验证。

未完成：MySQL身份认证、SELECT VERSION复核、账号权限、同名库/表/数据保留、实际服务器配置、独立测试库/账号、迁移演练和数据库集成测试；原因是无本地连接凭据且本次不实施开发。Git历史与Compose/CI实际日志也无对应对象可验证。没有调用模型、向量检索或MongoDB，不声称这些功能已实现。

## 7. Phase 2准备结论

**设计与安全模板已具备进入基础CRM开发的条件；数据库运行环境只完成服务/握手版本核验。** 开始任何迁移或写入前，应本机配置凭据并完成只读检查、权限/同名数据确认及测试库隔离。RAG与checkpoint选型留在Phase 3，不阻塞Phase 2；本次没有提前实现CRUD、认证、React或迁移。
