"""Local database preflight and additive fictional data setup."""
import argparse
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hasher
from app.db import make_engine
from app.models import Activity, Contact, Customer, Opportunity, Task, User


def seed_demo(db: Session, password: str):
    if not 12 <= len(password) <= 256:
        raise ValueError("DEMO_PASSWORD must contain 12 to 256 characters")
    created = {}

    def add(model, key, **fields):
        identity = str(uuid5(NAMESPACE_URL, f"sales-copilot/demo-v1/{model.__tablename__}/{key}"))
        existing = db.get(model, identity)
        if existing:
            if model is User and existing.email != fields["email"]:
                raise ValueError("A demo user ID already belongs to a different identity")
            return identity
        if model is User:
            if db.scalar(select(User.id).where(User.email == fields["email"])):
                raise ValueError("A demo email is already in use")
            fields["password_hash"] = hasher.hash(password)
        db.add(model(id=identity, **fields))
        db.flush()
        created[model.__tablename__] = created.get(model.__tablename__, 0) + 1
        return identity

    users = [
        ("admin", "系统管理员", "admin", None),
        ("manager", "周岚", "manager", None),
        ("sales1", "沈青", "sales", "manager"),
        ("sales2", "林卓", "sales", "manager"),
        ("outside", "许安", "sales", None),
    ]
    identities = {}
    for key, name, role, manager in users:
        identities[key] = add(User, key, email=f"{key}@sales-copilot.example.com",
                              display_name=name, role=role, manager_id=identities.get(manager))
    customers = [
        ("software", "华星科技", "企业软件", "计划整合跨部门协作与项目文档。", "sales1", "solution"),
        ("industrial", "华星科技", "工业制造", "正评估产品资料和设备售后协作流程。", "sales2", "negotiation"),
        ("equipment", "远川设备", "工业设备", "需要在两个区域试点实施服务。", "sales1", "won"),
        ("consulting", "明榆咨询", "技术咨询", "初步讨论项目交付与权限管理。", "manager", "needs_confirmed"),
        ("separate", "栖原物流", "物流服务", "由非直属销售跟进的独立样本。", "outside", "lost"),
    ]
    for number, (key, name, industry, summary, owner, stage) in enumerate(customers):
        owner_id = identities[owner]
        client = add(Customer, key, name=name, industry=industry, summary=summary, owner_id=owner_id)
        add(Contact, key, customer_id=client, name=f"项目联络人 {number + 1}", title="业务负责人",
            email=f"{key}@customer.example.com")
        opportunity = add(Opportunity, key, customer_id=client, owner_id=owner_id, title="协同平台与实施评估",
                          stage=stage, amount=Decimal("120000.50") + 30000 * number,
                          expected_close_date=date(2026, 12, 18))
        occurred = datetime(2026, 11, 18, 2, 30) + timedelta(days=number)
        activity = add(Activity, key, customer_id=client, opportunity_id=opportunity, created_by=owner_id,
                       type="meeting", occurred_at=occurred,
                       content=f"参会：客户业务负责人、澄远企业服务客户经理。\n"
                               f"现状：{summary}\n目标：梳理试点流程和可衡量的验收指标。\n"
                               "共识：先确认试点部门与权限边界，预算仍待确认。\n"
                               "行动：销售提交试点方案，客户列出关键流程和技术对接人。")
        add(Activity, key + "-call", customer_id=client, created_by=owner_id, type="call",
            occurred_at=occurred + timedelta(hours=3), content="电话确认资料接收和下一次会议时间。")
        if key == "equipment":
            add(Activity, key + "-visit", customer_id=client, opportunity_id=opportunity,
                created_by=owner_id, type="visit", status="done", occurred_at=occurred + timedelta(days=1),
                content="拜访试点团队，确认两个区域的实施范围与验收负责人。",
                visit_result="先在一个区域试点，客户将提供现场验收负责人名单。")
        add(Task, key, customer_id=client, opportunity_id=opportunity, source_activity_id=activity,
            title="提交试点方案", description="覆盖试点范围、用户权限及验收清单。", assignee_id=owner_id,
            created_by=owner_id, due_at=occurred + timedelta(days=7),
            status="done" if stage == "won" else "open", origin="manual")
    return created


def check_database(url, show_grants=False):
    with make_engine(url).connect() as db:
        version, engine, charset, collation, mode, zone, isolation = db.exec_driver_sql(
            "SELECT VERSION(), @@default_storage_engine, @@character_set_server, @@collation_server,"
            " @@global.sql_mode, @@session.time_zone, @@transaction_isolation"
        ).one()
        print(f"Version={version}; engine={engine}; charset={charset}; collation={collation}")
        print(f"Global SQL mode={mode}; connection time zone={zone}; isolation={isolation}")
        print("Visible databases:", ", ".join(db.exec_driver_sql("SHOW DATABASES").scalars()))
        tables = db.exec_driver_sql(
            "SELECT TABLE_SCHEMA, TABLE_NAME, ENGINE, TABLE_COLLATION FROM information_schema.TABLES"
            " WHERE TABLE_SCHEMA IN ('sales_copilot','sales_copilot_test')"
            " ORDER BY TABLE_SCHEMA, TABLE_NAME"
        )
        for row in tables:
            print(" | ".join(str(value) for value in row))
        grants = list(db.exec_driver_sql("SHOW GRANTS FOR CURRENT_USER").scalars())
        def sanitized(value):
            return value.split(" IDENTIFIED ", 1)[0]
        print(f"Grant entries inspected: {len(grants)}")
        if show_grants:
            for grant in grants:
                print(sanitized(grant))
        if version != settings().mysql_expected_version:
            raise ValueError("Unexpected MySQL version")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check-db", "seed-demo"])
    parser.add_argument("--target", choices=["development", "test", "migration"], default="development")
    parser.add_argument("--show-grants", action="store_true")
    parser.add_argument("--confirm-demo-database", action="store_true",
                        help="Confirm the target database is dedicated to fictional demo data")
    args = parser.parse_args()
    conf = settings()
    url = {"development": conf.database_url, "test": conf.test_database_url,
           "migration": conf.migration_database_url}[args.target]
    if not url:
        parser.exit(2, "Missing local database URL for selected target. See README.md.\n")
    try:
        expected = "sales_copilot_test" if args.target == "test" else "sales_copilot"
        if make_url(url).database != expected:
            parser.exit(2, "Database name does not match the selected target.\n")
        if args.command == "check-db":
            check_database(url, args.show_grants)
            return
        if args.target == "migration" or conf.app_env == "production":
            parser.exit(2, "Demo seed requires a development or test target.\n")
        if not args.confirm_demo_database:
            parser.exit(2, "Use --confirm-demo-database only with a dedicated demo database.\n")
        if not conf.demo_password:
            parser.exit(2, "Configure DEMO_PASSWORD locally.\n")
        with Session(make_engine(url)) as db, db.begin():
            version = db.connection().exec_driver_sql("SELECT VERSION()").scalar()
            revision = db.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
            if version != conf.mysql_expected_version or revision != "0006_sales_preferences":
                raise ValueError("Unexpected server version or missing CRM migration")
            created = seed_demo(db, conf.demo_password)
        print("Demo rows created:", created)
    except Exception as error:
        parser.exit(2, f"{args.command} failed ({type(error).__name__}). Verify local configuration and privileges.\n")


if __name__ == "__main__":
    main()
