"""Run the release migration chain on a fresh disposable local database."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from backend.core.config import get_settings


def test_fresh_install_and_upgrade_round_trip():
    configured = make_url(get_settings().test_database_admin_url)
    assert configured.host in ("127.0.0.1", "localhost")
    assert configured.database and configured.database.endswith("_test")
    name = "gnapak_migration_test_" + secrets.token_hex(6)
    admin_url = configured.set(drivername="postgresql", database="postgres")
    target = configured.set(database=name)
    env = {**os.environ, "ALEMBIC_DATABASE_URL": target.render_as_string(hide_password=False)}
    root = Path(__file__).resolve().parents[2]
    with psycopg.connect(admin_url.render_as_string(hide_password=False), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            for revision in ("head", "0002_tasks", "head"):
                command = "downgrade" if revision == "0002_tasks" else "upgrade"
                result = subprocess.run([sys.executable, "-m", "alembic", command, revision], cwd=root, env=env, capture_output=True, text=True, timeout=120)
                assert result.returncode == 0, result.stderr
                with psycopg.connect(target.set(drivername="postgresql").render_as_string(hide_password=False)) as connection:
                    indexes = dict(connection.execute("SELECT indexname, indexdef FROM pg_indexes WHERE tablename IN ('memory_events', 'chunks')"))
                    # The original indexes must survive a downgrade; composite names cannot collide.
                    for table in ("memory_events", "chunks"):
                        assert f"ix_{table}_project_id" in indexes
                        assert (f"ix_{table}_project_record" in indexes) == (revision == "head")
                    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == ("0003_records_and_handover" if revision == "head" else revision)
        finally:
            # The only database this test can drop is the exact random name created above.
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
