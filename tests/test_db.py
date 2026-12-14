import pytest

from nexpatch_app import db, platform


def _files(tmp_path, *names):
    for name in names:
        (tmp_path / name).write_text("SELECT 1;")
    return tmp_path


def test_files_in_order(tmp_path):
    _files(tmp_path, "0002_b.sql", "0001_a.sql", "README.md")
    assert [p.name for p in db.migration_files(tmp_path)] == ["0001_a.sql", "0002_b.sql"]


def test_no_folder(tmp_path):
    assert db.migration_files(tmp_path / "nope") == []


def test_bad_names(tmp_path):
    _files(tmp_path, "1_a.sql")
    with pytest.raises(db.MigrationError, match="0001_what"):
        db.migration_files(tmp_path)


def test_duplicate_numbers(tmp_path):
    _files(tmp_path, "0001_a.sql", "0001_b.sql")
    with pytest.raises(db.MigrationError, match="share a number"):
        db.migration_files(tmp_path)


def test_pending(tmp_path):
    files = db.migration_files(_files(tmp_path, "0001_a.sql", "0002_b.sql"))
    assert [p.name for p in db.pending({"0001_a.sql"}, files)] == ["0002_b.sql"]


def test_migrate_applies_each_file_once(database_url, tmp_path):
    (tmp_path / "0001_t.sql").write_text("CREATE TABLE kit_t (id int);")
    with platform.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS kit_t, schema_migrations")
    with platform.connect() as conn:
        assert db.migrate(conn, tmp_path) == ["0001_t.sql"]
    with platform.connect() as conn:
        assert db.migrate(conn, tmp_path) == []
        conn.execute("DROP TABLE kit_t, schema_migrations")


def test_a_failing_migration_applies_nothing(database_url, tmp_path):
    (tmp_path / "0001_t.sql").write_text("CREATE TABLE kit_u (id int);")
    (tmp_path / "0002_bad.sql").write_text("THIS IS NOT SQL;")
    with platform.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS kit_u, schema_migrations")
    with pytest.raises(Exception), platform.connect() as conn:  # noqa: B017
        db.migrate(conn, tmp_path)
    with platform.connect() as conn:
        exists = conn.execute("SELECT to_regclass('kit_u')").fetchone()[0]
    assert exists is None
