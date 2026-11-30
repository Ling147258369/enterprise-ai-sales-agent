# Phase 2 本机 MySQL 配置

先确认 MySQL80 的端口和版本，并让本机数据库管理员检查已有同名库及数据归属。用 MySQL 客户端的交互密码提示连接，或在项目根目录的被忽略配置文件中设置连接变量。真实凭据留在本机。

```sql
SELECT VERSION(), CURRENT_USER(), @@global.sql_mode, @@global.time_zone;
SHOW DATABASES;
SHOW GRANTS FOR CURRENT_USER;
SELECT TABLE_SCHEMA, TABLE_NAME, ENGINE, TABLE_COLLATION
FROM information_schema.TABLES
WHERE TABLE_SCHEMA IN ('sales_copilot', 'sales_copilot_test');
```

空结果可能表示当前账号不可见。用适当的管理员账号确认数据库存在性、表和视图归属以及备份。有其他项目对象或来源不明的表时，先处理归属和备份，再运行迁移。MySQL DDL 会隐式提交，失败时应检查已创建对象，按备份或批准过的修复方案恢复。

## 初始化专用库与账号

以下命令由本机管理员按需执行。示例中的帐号名称是假名，以已创建的专用用户替换。分别为三个账号配置独立密码，运行与测试不共用账号。有同名库或账号时先核对权限，不覆盖已有授权或密码。

```sql
CREATE DATABASE IF NOT EXISTS sales_copilot
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS sales_copilot_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

-- 授予已准备好的迁移账号和独立测试账号必要权限。
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON sales_copilot.* TO 'crm_migrate'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON sales_copilot_test.* TO 'crm_test'@'127.0.0.1';
```

迁移成功后，为运行账号仅配置表级权限。以下配置同时支持本地演示数据初始化。

```sql
GRANT SELECT, INSERT, UPDATE ON sales_copilot.users TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.customers TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.contacts TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.opportunities TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.activities TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.tasks TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.auth_sessions TO 'crm_app'@'127.0.0.1';
GRANT INSERT, SELECT ON sales_copilot.audit_logs TO 'crm_app'@'127.0.0.1';
GRANT SELECT ON sales_copilot.alembic_version TO 'crm_app'@'127.0.0.1';
```

升级到 Phase 3 的 `0002_phase3` 后，为同一运行账号添加以下表级授权。

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON sales_copilot.documents TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.agent_runs TO 'crm_app'@'127.0.0.1';
```

升级到 Phase 4 的 `0003_phase4` 后，运行账号需读写审批和恢复点。

```sql
GRANT SELECT, INSERT, UPDATE ON sales_copilot.approvals TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.workflow_checkpoints TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.sales_goals TO 'crm_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON sales_copilot.sales_preferences TO 'crm_app'@'127.0.0.1';
```

分别将运行、迁移和测试账号的连接写入 `DATABASE_URL`、`MIGRATION_DATABASE_URL` 和 `TEST_DATABASE_URL`。连接串使用 `mysql+pymysql` 方言，指定 `charset=utf8mb4`，密码中的 URL 保留字符需编码。迁移账号凭据只对本地迁移进程开放，部署运行进程时只注入运行变量。

## 连接检查

在后端工作目录运行 `python -m app.cli check-db --target migration --show-grants` 查看实际版本、服务端字符集、SQL 模式、会话 UTC、隔离级别和可见库表。对测试目标使用 `--target test`，对运行目标使用 `--target development`。授权输出仅在本机查阅。初始迁移发现未知对象或部分 DDL 时会停止。

如果出现 1045，核对账号的 host 绑定和密码的 URL 编码。1049 表示目标库不存在或当前连接配置指向错误库。1030、1142 等错误应先核对数据库可用性及角色授权。开发环境的前端与后端使用同源代理，`COOKIE_SECURE=false` 只用于本机 HTTP。详情见 [README](../README.md)。
