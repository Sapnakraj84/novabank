import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from novabank.agent.gateway import ServicesGateway  # noqa: E402
from novabank.agent.runtime import BankingAgent  # noqa: E402
from novabank.agent.testing import ScriptedModel  # noqa: E402
from novabank.api.app import create_app  # noqa: E402
from novabank.config import Settings
from novabank.infra.clock import FixedClock  # noqa: E402
from novabank.infra.db import Database  # noqa: E402
from novabank.services.container import build_services  # noqa: E402
from novabank.uploads.storage import InMemoryFileStore  # noqa: E402

PW = "Pass@1234"


@pytest.fixture()
def clock():
    return FixedClock()


@pytest.fixture()
def settings(tmp_path):
    """SQLite by default. `TEST_DATABASE_URL=postgresql://... pytest` runs the whole suite on Postgres."""
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        Database(url).migrate(reset=True)  # clean schema per test
    return Settings(
        db_path=str(tmp_path / "t.db"), upload_dir=str(tmp_path / "up"), secret="test-secret", database_url=url
    )


@pytest.fixture()
def svc(settings, clock):
    return build_services(settings, clock=clock, store=InMemoryFileStore())


@pytest.fixture()
def client(svc):
    with TestClient(create_app(svc)) as c:
        yield c


@pytest.fixture()
def login(client):
    def _login(who="1001", pw=PW):
        r = client.post("/api/login", json={"login": who, "password": pw})
        assert r.status_code == 200, r.text
        return {"Authorization": "Bearer " + r.json()["token"]}

    return _login


@pytest.fixture()
def use_script(client, svc):
    """Install a scripted 'LLM' into the running app (real tools, real services, real guardrails)."""

    def _use(script):
        client.app.state.agent = BankingAgent(
            ScriptedModel(script=script), ServicesGateway(svc), svc.settings.agent, svc.audit
        )

    return _use


@pytest.fixture()
def balance(client):
    return lambda h: client.get("/api/me", headers=h).json()["balance"]
