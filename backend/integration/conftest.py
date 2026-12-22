import os
import secrets
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from fastapi.testclient import TestClient
from alembic.config import Config
from alembic import command
from backend.app.main import create_app


@pytest.fixture(scope="session")
def service():
    url = os.getenv("NEXUS_TEST_ADMIN")
    if not url:
        pytest.skip("use disposable PostgreSQL with NEXUS_TEST_ADMIN")
    admin = create_engine(url)
    password = secrets.token_hex(24)
    with admin.begin() as conn:
        if conn.scalar(
            text(
                "select to_regclass('public.runs') is not null or exists(select from pg_roles where rolname='nexus_app')"
            )
        ):
            pytest.fail("requires fresh test cluster")
        conn.exec_driver_sql(f"create role nexus_app login password '{password}'")
    os.environ["MIGRATION_URL"] = url
    command.upgrade(Config("backend/alembic.ini"), "head")
    runtime = make_url(url).set(username="nexus_app", password=password)
    token = secrets.token_hex(32)
    with TestClient(
        create_app(runtime, token), headers={"Authorization": "Bearer " + token}
    ) as client:
        yield client
    admin.dispose()


@pytest.fixture
def run(service):
    api = "/api/v1"
    scenario = service.post(api + "/scenarios", json={"name": secrets.token_hex(8)})
    assert scenario.status_code == 201, scenario.text
    result = service.post(api + "/runs", json={"scenario_id": scenario.json()["id"]})
    assert result.status_code == 201, result.text
    return api + "/runs/" + result.json()["id"]
