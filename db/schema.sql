PRAGMA foreign_keys = ON;

BEGIN;

CREATE TABLE schema_version (
    number INTEGER NOT NULL
);

INSERT INTO schema_version (number) VALUES (1);

CREATE TABLE migration (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE setting (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT INTO setting (name, value) VALUES ('fault', '');
INSERT INTO setting (name, value) VALUES ('hide_response', '0');

CREATE TABLE profile (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('assistant', 'editor', 'librarian', 'publisher'))
);

CREATE TABLE project (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

CREATE TABLE folder (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE (project_id, code)
);

CREATE TABLE batch (
    id INTEGER PRIMARY KEY,
    number TEXT NOT NULL UNIQUE,
    date TEXT NOT NULL
);

CREATE TABLE file (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project(id),
    folder_id INTEGER NOT NULL REFERENCES folder(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE,
    bytes INTEGER NOT NULL CHECK (bytes >= 0),
    batch_id INTEGER REFERENCES batch(id),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('imported', 'active', 'archived')),
    UNIQUE (project_id, code),
    UNIQUE (folder_id, name),
    CHECK (name LIKE '_%.%' AND substr(name, -1, 1) <> '.')
);

CREATE TABLE plan (
    id INTEGER PRIMARY KEY,
    number TEXT NOT NULL UNIQUE,
    project_id INTEGER NOT NULL REFERENCES project(id),
    kind TEXT NOT NULL CHECK (kind IN ('move', 'rename', 'undo')),
    status TEXT NOT NULL CHECK (status IN ('sent', 'returned', 'approved', 'accepted', 'conflict', 'rejected', 'applied', 'cancelled')),
    decision TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    author_id INTEGER NOT NULL REFERENCES profile(id),
    created_at TEXT NOT NULL
);

CREATE TABLE plan_change (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plan(id),
    file_id INTEGER NOT NULL REFERENCES file(id),
    old_folder_id INTEGER NOT NULL REFERENCES folder(id),
    new_folder_id INTEGER NOT NULL REFERENCES folder(id),
    old_name TEXT NOT NULL,
    new_name TEXT NOT NULL,
    conflict INTEGER NOT NULL DEFAULT 0 CHECK (conflict IN (0, 1)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0)
);

CREATE TABLE revision (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plan(id),
    version INTEGER NOT NULL,
    payload TEXT NOT NULL,
    author_id INTEGER NOT NULL REFERENCES profile(id),
    created_at TEXT NOT NULL,
    UNIQUE (plan_id, version)
);

CREATE TABLE decision (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plan(id),
    base_version INTEGER NOT NULL,
    result TEXT NOT NULL,
    reason TEXT,
    author_id INTEGER NOT NULL REFERENCES profile(id),
    created_at TEXT NOT NULL
);

CREATE TABLE command (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    profile_id INTEGER NOT NULL REFERENCES profile(id),
    kind TEXT NOT NULL,
    body TEXT NOT NULL,
    response TEXT,
    moment TEXT NOT NULL
);

CREATE TABLE event (
    id INTEGER PRIMARY KEY,
    moment TEXT NOT NULL,
    profile_id INTEGER NOT NULL REFERENCES profile(id),
    kind TEXT NOT NULL,
    object TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    old_state TEXT,
    new_state TEXT,
    reason TEXT
);

CREATE TABLE import_run (
    id INTEGER PRIMARY KEY,
    file_name TEXT NOT NULL,
    profile_id INTEGER NOT NULL REFERENCES profile(id),
    accepted INTEGER NOT NULL,
    skipped INTEGER NOT NULL,
    reason TEXT,
    moment TEXT NOT NULL
);

CREATE TABLE snapshot (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('filter', 'release')),
    filter TEXT NOT NULL,
    content TEXT NOT NULL,
    profile_id INTEGER NOT NULL REFERENCES profile(id),
    created_at TEXT NOT NULL
);

CREATE INDEX file_folder ON file (folder_id);
CREATE INDEX change_plan ON plan_change (plan_id);
CREATE INDEX revision_plan ON revision (plan_id);
CREATE INDEX decision_plan ON decision (plan_id);
CREATE INDEX event_object ON event (object, object_id);
CREATE INDEX event_time ON event (moment, id);
CREATE INDEX plan_project ON plan (project_id);

COMMIT;
