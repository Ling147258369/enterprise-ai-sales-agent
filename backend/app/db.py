from datetime import datetime, timezone
from functools import lru_cache
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from app.core.config import settings
from app.core.exceptions import fail


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def make_engine(url):
    if not url or make_url(url).drivername != "mysql+pymysql":
        raise ValueError("Configure a mysql+pymysql database URL locally")
    url = make_url(url).update_query_dict({"charset": "utf8mb4"})
    engine = create_engine(
        url,
        isolation_level="READ COMMITTED",
        pool_pre_ping=True,
        pool_recycle=1800,
        hide_parameters=True,
        connect_args={"connect_timeout": 5, "read_timeout": 10, "write_timeout": 10},
    )

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION time_zone = '+00:00'")
            cursor.execute(
                "SET SESSION sql_mode = 'STRICT_TRANS_TABLES,NO_ZERO_DATE,NO_ZERO_IN_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'"
            )
            cursor.execute("SET SESSION innodb_lock_wait_timeout = 5")

    return engine


@lru_cache
def engine():
    return make_engine(settings().database_url)


@lru_cache
def sessions():
    return sessionmaker(bind=engine(), expire_on_commit=False)


def get_db():
    if not settings().database_url:
        fail(503, "SERVICE_UNAVAILABLE", "请先在本机配置数据库连接")
    with sessions()() as session:
        yield session
