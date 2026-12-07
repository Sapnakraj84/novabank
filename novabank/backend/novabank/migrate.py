"""Schema migration entry point, run from CI/CD (not at app start):  python -m novabank.migrate

Idempotent. Also creates the LangGraph chat-memory tables. Never seeds demo data.
"""

from __future__ import annotations

import sys

from .config import Settings
from .infra.db import Database


def main() -> int:
    s = Settings.from_env()
    target = s.database_url or s.db_path
    Database(target).migrate()
    if s.database_url:
        from langgraph.checkpoint.postgres import PostgresSaver

        with PostgresSaver.from_conn_string(s.database_url) as saver:
            saver.setup()
    print(f"migrated {'postgres' if s.database_url else target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
