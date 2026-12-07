"""Postgres adapter: makes a psycopg connection look like the sqlite3 connection the repositories use.

Repositories keep one SQL dialect (`?` placeholders, `rowid` tie-breaker); this wrapper translates at the edge.
Row access works by name or position, like sqlite3.Row.
"""

from __future__ import annotations

import re

import psycopg

_PLACEHOLDER = re.compile(r"\?")
_ROWID = re.compile(r"\browid\b")


class Row(dict):
    """dict row that also supports row[0] (sqlite3.Row compatibility)."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    cols = [c.name for c in cursor.description or []]

    def make(values):
        return Row(zip(cols, values, strict=True))

    return make


class PgConn:
    dialect = "postgres"

    def __init__(self, url: str, write: bool):
        self.write = write
        # prepare_threshold=None: safe behind Neon's transaction-mode pooler (no server-side prepared statements)
        self._conn = psycopg.connect(url, autocommit=False, prepare_threshold=None, row_factory=_row_factory)
        self._conn.read_only = not write

    def execute(self, sql: str, params=()):
        sql = _ROWID.sub("seq", _PLACEHOLDER.sub("%s", sql))
        return self._conn.execute(sql, tuple(params))

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()
