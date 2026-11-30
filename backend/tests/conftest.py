from contextlib import contextmanager
from pathlib import Path
from secrets import token_urlsafe

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.auth import _attempts
from app.core.config import settings
from app.db import get_db, make_engine
from app.main import app
from app.models import Base

BACKEND = Path(__file__).resolve().parents[1]


@compiles(MEDIUMTEXT, "sqlite")
def compile_sqlite_text(_type, _compiler, **_kwargs):
    return "TEXT"


@pytest.fixture
def sqlite_engine():
    """Temporary database for HTTP contracts only; exercised separately from MySQL DDL."""
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False, "autocommit": False},
    )

    @event.listens_for(engine, "connect")
    def configure(connection, _record):
        connection.autocommit = True
        connection.execute("PRAGMA foreign_keys = ON")
        connection.autocommit = False
        connection.create_collation("ascii_bin", lambda a, b: (a > b) - (a < b))
        connection.create_collation(
            "utf8mb4_0900_as_ci",
            lambda a, b: (a.casefold() > b.casefold()) - (a.casefold() < b.casefold()),
        )
        connection.create_function("CHAR_LENGTH", 1, len, deterministic=True)

    try:
        with engine.begin() as connection:
            for table in Base.metadata.sorted_tables:
                connection.execute(CreateTable(table))
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def mysql_engine():
    """Use only the explicitly selected test schema and let Alembic vet its contents."""
    configuration = settings()
    url = configuration.test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL is not configured")

    try:
        parsed = make_url(url)
        development = make_url(configuration.database_url) if configuration.database_url else None
    except (SQLAlchemyError, ValueError):
        pytest.fail("Invalid database configuration", pytrace=False)
    if parsed.drivername != "mysql+pymysql" or parsed.database != "sales_copilot_test":
        pytest.fail("Tests require mysql+pymysql and the sales_copilot_test schema", pytrace=False)
    if development and parsed.username == development.username:
        pytest.fail("Tests must use an account separate from the development account", pytrace=False)

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ALEMBIC_DATABASE_URL", url)
        config = Config(str(BACKEND / "alembic.ini"))
        try:
            command.upgrade(config, "head")
        except Exception as exc:
            pytest.fail(f"Test database migration failed ({type(exc).__name__})", pytrace=False)

    engine = make_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def isolate_login_attempts():
    _attempts.clear()
    yield
    _attempts.clear()


@pytest.fixture
def clients(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", token_urlsafe(40))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    settings.cache_clear()

    @contextmanager
    def attached_to(connection):
        def override_db():
            with Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        try:
            with TestClient(app) as client:
                yield client
        finally:
            app.dependency_overrides.pop(get_db, None)

    yield attached_to
    settings.cache_clear()


@pytest.fixture(params=["sqlite_engine", pytest.param("mysql_engine", marks=pytest.mark.mysql, id="mysql")])
def contract_db(request):
    """The same HTTP contract suite runs with the real MySQL migration when configured."""
    engine = request.getfixturevalue(request.param)
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()

