"""Database access layer.

Primary implementation: SQLAlchemy (works with SQLite, PostgreSQL, SQL Server, MySQL by changing the URL).
Fallback: plain sqlite3 (only used if SQLAlchemy is not installed; same interface, SQLite URLs only).
"""
import re
import sqlite3
import pandas as pd


def split_statements(script: str):
    """Split a .sql file into single statements (comment lines removed)."""
    lines = [ln for ln in script.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def clean_params(rows):
    """pandas NA/NaN -> None so every driver can bind the values."""
    return [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in rows]


class SqlAlchemyDB:
    backend = "sqlalchemy"

    def __init__(self, url):
        from sqlalchemy import create_engine, text
        self._text = text
        self.engine = create_engine(url)

    def execute(self, sql, params=None):
        with self.engine.begin() as conn:
            conn.execute(self._text(sql), params or {})

    def executemany(self, sql, rows):
        if rows:
            with self.engine.begin() as conn:
                conn.execute(self._text(sql), clean_params(rows))

    def scalar(self, sql, params=None):
        with self.engine.connect() as conn:
            return conn.execute(self._text(sql), params or {}).scalar()

    def read(self, sql, params=None):
        with self.engine.connect() as conn:
            return pd.read_sql_query(self._text(sql), conn, params=params)

    def write(self, df, table, if_exists="append"):
        df.to_sql(table, self.engine, if_exists=if_exists, index=False, chunksize=5000)

    def run_script(self, path):
        """Run all statements of a .sql file in ONE transaction."""
        with open(path, encoding="utf-8") as fh:
            statements = split_statements(fh.read())
        with self.engine.begin() as conn:
            for stmt in statements:
                conn.execute(self._text(stmt))

    def close(self):
        """Release all pooled connections (needed on Windows before deleting a SQLite file)."""
        self.engine.dispose()


class SqliteDB:
    backend = "sqlite3 (fallback)"

    def __init__(self, url):
        path = re.sub(r"^sqlite:///", "", url)
        self.conn = sqlite3.connect(path)

    def execute(self, sql, params=None):
        with self.conn:
            self.conn.execute(sql, params or {})

    def executemany(self, sql, rows):
        if rows:
            with self.conn:
                self.conn.executemany(sql, clean_params(rows))

    def scalar(self, sql, params=None):
        return self.conn.execute(sql, params or {}).fetchone()[0]

    def read(self, sql, params=None):
        return pd.read_sql_query(sql, self.conn, params=params)

    def write(self, df, table, if_exists="append"):
        df.to_sql(table, self.conn, if_exists=if_exists, index=False, chunksize=5000)

    def run_script(self, path):
        with open(path, encoding="utf-8") as fh:
            statements = split_statements(fh.read())
        with self.conn:  # one transaction
            for stmt in statements:
                self.conn.execute(stmt)

    def close(self):
        self.conn.close()


def connect(url="sqlite:///warehouse.db"):
    try:
        return SqlAlchemyDB(url)
    except ImportError:
        return SqliteDB(url)
