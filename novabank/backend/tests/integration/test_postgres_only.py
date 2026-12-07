"""Needs a real Postgres: TEST_DATABASE_URL=postgresql://... pytest tests/integration/test_postgres_only.py"""

import os
import subprocess
import sys

import pytest

from novabank.agent.gateway import ServicesGateway
from novabank.agent.runtime import BankingAgent
from novabank.agent.testing import KeywordModel
from novabank.infra.checkpointer import checkpointer_factory

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


def test_migrate_cli_is_idempotent_and_creates_chat_memory_tables(settings):
    env = {**os.environ, "DATABASE_URL": URL, "NOVABANK_ENV": "development"}
    for _ in range(2):
        r = subprocess.run([sys.executable, "-m", "novabank.migrate"], env=env, capture_output=True, text=True)
        assert r.returncode == 0 and "migrated postgres" in r.stdout, r.stderr
    import psycopg

    with psycopg.connect(URL) as c:
        tables = {r[0] for r in c.execute("select tablename from pg_tables where schemaname='public'")}
    assert {"customers", "txns", "fraud_alerts", "checkpoints", "checkpoint_writes"} <= tables


def test_chat_memory_survives_a_new_instance(svc):
    """Two serverless instances: the second must see the first one's conversation."""
    a_saver = checkpointer_factory(URL)()
    a_saver.setup()  # in production this is done by `python -m novabank.migrate` in CI
    a = BankingAgent(KeywordModel(), ServicesGateway(svc), checkpointer=a_saver)
    a.run(1001, "thread-1", "what is my balance?")
    b_saver = checkpointer_factory(URL)()  # fresh pool, as a cold-started instance would have
    assert list(b_saver.list({"configurable": {"thread_id": "1001:thread-1"}}))
    b = BankingAgent(KeywordModel(), ServicesGateway(svc), checkpointer=b_saver)
    r = b.run(1001, "thread-1", "and my loan eligibility?")
    assert r.reply
