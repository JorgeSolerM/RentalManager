"""Frozen documentary revision. These guards never touch economic tables."""
TABLES = ['document_versions', 'document_defaults', 'document_records', 'document_uses']
DDL = [
"""CREATE TABLE document_versions (
id INTEGER NOT NULL PRIMARY KEY, kind VARCHAR(12) NOT NULL CHECK(kind IN ('clause','family')),
key VARCHAR(60) NOT NULL, variant VARCHAR(60) NOT NULL, language VARCHAR(8) NOT NULL,
version INTEGER NOT NULL CHECK(version>0), title VARCHAR(180) NOT NULL, category VARCHAR(60) NOT NULL,
payload TEXT NOT NULL, status VARCHAR(12) NOT NULL CHECK(status IN ('draft','approved','retired')),
active BOOLEAN NOT NULL, source_id INTEGER REFERENCES document_versions(id) ON DELETE RESTRICT,
created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
UNIQUE(kind,key,variant,language,version))""",
"""CREATE TABLE document_defaults (id INTEGER NOT NULL PRIMARY KEY, family VARCHAR(60) NOT NULL,
scope VARCHAR(12) NOT NULL CHECK(scope IN ('general','property','room')), target INTEGER NOT NULL,
payload TEXT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
CHECK((scope='general' AND target=0) OR (scope!='general' AND target>0)))""",
"""CREATE TABLE document_records (id VARCHAR(36) PRIMARY KEY NOT NULL,
family_id INTEGER NOT NULL REFERENCES document_versions(id) ON DELETE RESTRICT,
booking_id INTEGER REFERENCES bookings(id) ON DELETE RESTRICT,
status VARCHAR(12) NOT NULL CHECK(status IN ('preview','issued')), snapshot TEXT NOT NULL,
sha256 VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, issued_at DATETIME)""",
"""CREATE TABLE document_uses (record_id VARCHAR(36) NOT NULL REFERENCES document_records(id) ON DELETE RESTRICT,
version_id INTEGER NOT NULL REFERENCES document_versions(id) ON DELETE RESTRICT, PRIMARY KEY(record_id,version_id))""",
]
GUARDS = [
"""CREATE TRIGGER doc_version_insert BEFORE INSERT ON document_versions WHEN NEW.status!='draft'
BEGIN SELECT RAISE(ABORT,'new document version must be draft'); END""",
"""CREATE TRIGGER doc_record_insert BEFORE INSERT ON document_records WHEN NEW.status!='preview' OR NEW.issued_at IS NOT NULL
BEGIN SELECT RAISE(ABORT,'new document must be preview'); END""",
"""CREATE TRIGGER doc_version_update BEFORE UPDATE ON document_versions WHEN NOT (
NEW.id IS OLD.id AND NEW.kind IS OLD.kind AND NEW.key IS OLD.key AND NEW.variant IS OLD.variant AND
NEW.language IS OLD.language AND NEW.version IS OLD.version AND NEW.title IS OLD.title AND
NEW.category IS OLD.category AND NEW.payload IS OLD.payload AND NEW.source_id IS OLD.source_id AND
NEW.created_at IS OLD.created_at AND OLD.status!='retired' AND
(NEW.status=OLD.status OR (OLD.status='draft' AND NEW.status IN ('approved','retired')) OR
(OLD.status='approved' AND NEW.status='retired')) AND (NEW.status!='retired' OR NEW.active=0))
BEGIN SELECT RAISE(ABORT,'document version immutable'); END""",
"""CREATE TRIGGER doc_record_update BEFORE UPDATE ON document_records WHEN NOT (
NEW.id IS OLD.id AND NEW.family_id IS OLD.family_id AND NEW.booking_id IS OLD.booking_id AND
NEW.snapshot IS OLD.snapshot AND NEW.sha256 IS OLD.sha256 AND NEW.created_at IS OLD.created_at AND
OLD.status='preview' AND NEW.status='issued' AND OLD.issued_at IS NULL AND NEW.issued_at IS NOT NULL AND
EXISTS(SELECT 1 FROM document_uses WHERE record_id=OLD.id) AND
NOT EXISTS(SELECT 1 FROM document_uses u JOIN document_versions v ON v.id=u.version_id
WHERE u.record_id=OLD.id AND (v.status!='approved' OR v.active!=1)))
BEGIN SELECT RAISE(ABORT,'document record immutable or not approved'); END""",
"""CREATE TRIGGER doc_use_insert BEFORE INSERT ON document_uses WHEN
NOT EXISTS(SELECT 1 FROM document_records WHERE id=NEW.record_id AND status='preview')
BEGIN SELECT RAISE(ABORT,'issued composition immutable'); END""",
]
for table in TABLES:
    GUARDS.append(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT,'document history protected'); END")
for table in ('document_defaults', 'document_uses'):
    GUARDS.append(f"CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT,'document history immutable'); END")


def install_guards(connection):
    for sql in GUARDS:
        connection.exec_driver_sql(sql)
