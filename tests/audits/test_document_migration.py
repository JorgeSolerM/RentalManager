"""Document-only migration; independent row/schema oracle on synthetic SQLite."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = '8ef507a2bc67'
REVISION = '9fa618b3cd78'


def migrate(path, direction, revision, success=True):
    env = dict(os.environ, DATABASE_URL='sqlite:///' + path.as_posix(), ALEMBIC_REQUIRE_TEMPORARY_DATABASE='1')
    result = subprocess.run([sys.executable, '-m', 'alembic', direction, revision], cwd=ROOT, env=env, capture_output=True, text=True)
    assert (result.returncode == 0) == success, result.stderr


def snapshot(path):
    with sqlite3.connect(path) as db:
        objects = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE tbl_name NOT LIKE 'document_%' ORDER BY type,name").fetchall()
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'document_%' AND name!='alembic_version'")]
        rows = {name: db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in tables}
        assert db.execute('PRAGMA quick_check').fetchall() == [('ok',)]
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        return objects, rows


@pytest.mark.alembic_audit
def test_document_roundtrip_conserves_existing_schema_and_rows(tmp_path):
    path = tmp_path / 'document-migration.sqlite'
    migrate(path, 'upgrade', PREVIOUS)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO persons (full_name,active,verification_status,source) VALUES ('Persona sintética D2',1,'unverified','manual')")
    before = snapshot(path)
    migrate(path, 'upgrade', REVISION)
    assert snapshot(path) == before
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT version_num FROM alembic_version').fetchall() == [(REVISION,)]
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger' AND tbl_name LIKE 'document_%'").fetchone() == (11,)
    migrate(path, 'downgrade', PREVIOUS)
    assert snapshot(path) == before
    migrate(path, 'upgrade', REVISION)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO document_versions(kind,key,variant,language,version,title,category,payload,status,active) VALUES ('clause','demo','standard','es',1,'Sintético','demo','{}','draft',1)")
    migrate(path, 'downgrade', PREVIOUS, success=False)
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT version_num FROM alembic_version').fetchall() == [(REVISION,)]
        assert db.execute('SELECT count(*) FROM document_versions').fetchone() == (1,)
    assert snapshot(path) == before
