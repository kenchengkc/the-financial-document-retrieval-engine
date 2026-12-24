import tomllib
from collections.abc import Generator
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api.app import main
from apps.api.app.db import get_db_session
from apps.api.app.models import Chunk, Company

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_health_returns_ok() -> None:
    client = TestClient(main.create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_railway_checks_database_once_before_serving_health_probes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RAILWAY_SERVICE_ID", "test-service")
    engine = MagicMock()
    monkeypatch.setattr(main, "get_engine", lambda: engine)
    app = main.create_app()

    def unexpected_session() -> None:
        pytest.fail("Liveness probes must not open a database session")

    app.dependency_overrides[get_db_session] = unexpected_session
    with TestClient(app) as client:
        connection = engine.connect.return_value.__enter__.return_value
        connection.exec_driver_sql.assert_called_once_with("SELECT 1")
        for _ in range(3):
            assert client.get("/health").status_code == 200

    engine.connect.assert_called_once_with()
    connection.exec_driver_sql.assert_called_once_with("SELECT 1")


def test_railway_blocks_startup_when_database_check_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RAILWAY_SERVICE_ID", "test-service")
    engine = MagicMock()
    monkeypatch.setattr(main, "get_engine", lambda: engine)
    connection = engine.connect.return_value.__enter__.return_value
    connection.exec_driver_sql.side_effect = RuntimeError("database unavailable")

    with pytest.raises(RuntimeError, match="database unavailable"), TestClient(main.create_app()):
        pytest.fail("The API must not serve traffic before the database is ready")


def test_readiness_returns_ok_when_database_is_available() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
    )
    app = main.create_app()

    def override_db_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    client = TestClient(app)

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_returns_503_when_database_is_unavailable() -> None:
    app = main.create_app()

    class FailingSession:
        def execute(self, statement: object) -> None:
            del statement
            raise RuntimeError("database unavailable")

    def override_db_session() -> Generator[Session, None, None]:
        yield cast(Session, FailingSession())

    app.dependency_overrides[get_db_session] = override_db_session
    client = TestClient(app)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "database unavailable"}


def test_vercel_demo_database_initialization_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
    )
    monkeypatch.setattr(main, "get_engine", lambda: engine)

    main._initialize_demo_database()
    main._initialize_demo_database()

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Company)) == 1
        assert (session.scalar(select(func.count()).select_from(Chunk)) or 0) > 0


def test_railway_separates_schema_migration_from_traffic_admission() -> None:
    config = tomllib.loads((REPO_ROOT / "railway.toml").read_text())

    deploy = config["deploy"]
    assert deploy["preDeployCommand"] == "alembic upgrade head"
    assert "scripts.research.refresh_research_console_metrics" not in deploy["preDeployCommand"]
    assert deploy["healthcheckPath"] == "/health"
    assert "alembic" not in deploy["startCommand"]
    assert "uvicorn" in deploy["startCommand"]
    assert deploy["startCommand"].startswith("sh -c ")
    assert "${PORT:-8000}" in deploy["startCommand"]
