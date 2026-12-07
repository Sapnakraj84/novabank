"""LangGraph chat-memory saver backed by Postgres (lazy: nothing is imported or opened until first chat)."""

from __future__ import annotations


def checkpointer_factory(database_url: str | None):
    """Chat memory in Postgres when a database URL is set, so threads survive across serverless instances."""
    if not database_url:
        return lambda: None
    cache: list = []

    def make():
        if not cache:
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(
                database_url,
                min_size=1,
                max_size=4,
                kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
            )
            cache.append(PostgresSaver(pool))  # type: ignore[arg-type]
        return cache[0]

    return make
