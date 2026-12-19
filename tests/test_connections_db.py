"""platform.connect keeps connections for the next block (skipped without
TEST_DATABASE_URL): one transaction per block as before, fewer connections."""

import psycopg
import pytest
from psycopg.rows import dict_row

from nexpatch_app import platform


def backend(conn) -> int:
    return conn.execute("SELECT pg_backend_pid()").fetchone()[0]


def test_the_next_block_gets_the_same_connection(database_url):
    with platform.connect() as conn:
        first = backend(conn)
    with platform.connect() as conn:
        assert backend(conn) == first


def test_a_block_commits_or_rolls_back_as_before(database_url):
    with platform.connect() as conn:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS t (n int)")
        conn.execute("DELETE FROM t")
    with pytest.raises(RuntimeError), platform.connect() as conn:
        conn.execute("INSERT INTO t VALUES (1)")
        raise RuntimeError("the block failed")
    with platform.connect() as conn:  # the same session: the temp table is still there
        assert conn.execute("SELECT count(*) FROM t").fetchone()[0] == 0
        conn.execute("INSERT INTO t VALUES (2)")
    with platform.connect() as conn:
        assert conn.execute("SELECT n FROM t").fetchall() == [(2,)]


def test_what_a_block_set_on_the_connection_does_not_carry_over(database_url):
    with platform.connect() as conn:
        conn.row_factory = dict_row
        conn.autocommit = True
    with platform.connect() as conn:
        assert conn.execute("SELECT 1 AS one").fetchone() == (1,)
        assert conn.autocommit is False


def test_at_most_the_limit_waits_idle(database_url, monkeypatch):
    monkeypatch.setenv("DB_IDLE_CONNECTIONS", "1")
    with platform.connect() as a, platform.connect() as b:
        pids = {backend(a), backend(b)}
    with platform.connect() as a, platform.connect() as b:
        again = {backend(a), backend(b)}
    assert len(pids & again) == 1  # one was kept, the other closed


def test_a_closed_connection_is_replaced(database_url):
    with platform.connect() as conn:
        first = backend(conn)
        conn.close()
    with platform.connect() as conn:
        assert backend(conn) != first


def test_a_connection_the_database_dropped_is_checked_and_replaced(database_url, monkeypatch):
    monkeypatch.setattr(platform, "DB_CHECK_AFTER_SECONDS", 0.0)
    with platform.connect() as conn:
        dropped = backend(conn)
    with psycopg.connect(database_url, autocommit=True) as killer:  # not one of the kept
        killer.execute("SELECT pg_terminate_backend(%s)", (dropped,))
    with platform.connect() as conn:  # the kept ones are checked; the dropped one goes
        assert conn.execute("SELECT 1").fetchone() == (1,)
        assert backend(conn) != dropped


def test_a_failed_commit_raises_and_drops_the_connection(database_url):
    with platform.connect() as conn:
        conn.execute(
            "CREATE TEMP TABLE IF NOT EXISTS d (n int UNIQUE DEFERRABLE INITIALLY DEFERRED)"
        )
        conn.execute("DELETE FROM d")
    with pytest.raises(Exception, match="unique"), platform.connect() as conn:
        first = backend(conn)
        conn.execute("INSERT INTO d VALUES (1), (1)")  # fails only at commit
    with platform.connect() as conn:
        assert backend(conn) != first
