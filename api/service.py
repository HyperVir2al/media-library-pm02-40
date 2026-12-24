import csv
import io
import json
import traceback

from common import rules
from common.db import now, rows, transaction
from common.errors import ApiError

KINDS = {
    "create_case": {"assistant"},
    "revise_case": {"assistant"},
    "edit_case": {"editor", "librarian"},
    "review": {"editor", "librarian"},
    "decide": {"publisher"},
    "apply": {"editor", "librarian"},
    "import": {"librarian"},
    "save_filter": {"editor", "librarian", "publisher"},
    "setting": {"librarian"},
}
IMPORT_HEADER = ["file", "folder", "name", "bytes"]
CURRENT = "c.revision = (SELECT MAX(revision) FROM plan_change WHERE plan_id = pl.id)"
FILE_SORTS = {
    "code": ("f.code", "f.id"),
    "name": ("f.name", "f.id"),
    "bytes": ("f.bytes", "f.id"),
    "path": ("fo.code", "f.name"),
}
EVENT_SORTS = {"moment": ("e.moment", "e.id"), "id": ("e.id", "e.id")}
CASE_SORTS = {"number": ("pl.id", "pl.id"), "version": ("pl.version", "pl.id"), "created": ("pl.created_at", "pl.id")}
RELEASE_SORTS = {"code": ("s.id", "s.id")}
FILTER_FIELDS = ("project", "folder", "ext", "min", "max")
OWN_EVENTS = ("created", "revised", "returned", "rejected", "applied")
OWN_DECISIONS = ("returned", "rejected", "applied")


def one(conn, sql, params, message):
    row = conn.execute(sql, params).fetchone()
    if row is None:
        raise ApiError(404, message)
    return dict(row)


def profile_of(conn, code):
    return one(conn, "SELECT * FROM profile WHERE code = ?", (code,), f"Профиль не найден: {code}")


def project_of(conn, code):
    return one(conn, "SELECT * FROM project WHERE code = ?", (code,), f"Проект не найден: {code}")


def log_event(conn, profile_id, kind, entity, entity_id, old_state=None, new_state=None, reason=None):
    conn.execute(
        "INSERT INTO event (moment, profile_id, kind, object, object_id, old_state, new_state, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (now(), profile_id, kind, entity, entity_id, old_state, new_state, reason),
    )


def get_setting(conn, name):
    return conn.execute("SELECT value FROM setting WHERE name = ?", (name,)).fetchone()["value"]


def paging(query, default=20, largest=200):
    try:
        number = int(query.get("page") or 1)
        size = int(query.get("size") or default)
    except ValueError:
        raise ApiError(400, "Страница и размер должны быть целыми числами")
    if number < 1 or not 1 <= size <= largest:
        raise ApiError(400, f"Неверный номер страницы или размер (от 1 до {largest})")
    return number, size


def cut(items, number, size):
    start = (number - 1) * size
    return {"rows": items[start:start + size], "total": len(items), "page": number, "pages": -(-len(items) // size)}


def order_by(query, variants, default):
    asked = query.get("sort") or default
    name = asked.lstrip("-")
    if name not in variants:
        raise ApiError(400, "Неизвестная сортировка: " + name)
    direction = "DESC" if asked.startswith("-") else "ASC"
    primary, secondary = variants[name]
    return f"{primary} {direction}, {secondary} ASC"


def status(conn):
    command = conn.execute("SELECT code, kind, moment FROM command ORDER BY id DESC LIMIT 1").fetchone()
    refusal = conn.execute(
        "SELECT e.moment, e.reason, pf.code AS author FROM event e JOIN profile pf ON pf.id = e.profile_id "
        "WHERE e.kind = 'refused' ORDER BY e.moment DESC, e.id DESC LIMIT 1"
    ).fetchone()
    return 200, {
        "service": "ok",
        "schema": conn.execute("SELECT MAX(number) AS n FROM schema_version").fetchone()["n"],
        "last_command": dict(command) if command else None,
        "last_refusal": dict(refusal) if refusal else None,
        "settings": {r["name"]: r["value"] for r in conn.execute("SELECT * FROM setting")},
    }


def refs(conn):
    projects = []
    for p in rows(conn.execute("SELECT * FROM project ORDER BY id")):
        projects.append({
            "code": p["code"],
            "name": p["name"],
            "folders": [f["code"] for f in conn.execute("SELECT code FROM folder WHERE project_id = ? ORDER BY id", (p["id"],))],
        })
    profiles = [{k: r[k] for k in ("code", "name", "role")} for r in conn.execute("SELECT * FROM profile ORDER BY id")]
    return 200, {"projects": projects, "profiles": profiles}


def old_paths(conn):
    sql = (
        "SELECT c.file_id, fo.code AS old_folder, c.old_name FROM plan_change c "
        "JOIN plan pl ON pl.id = c.plan_id JOIN folder fo ON fo.id = c.old_folder_id "
        f"WHERE pl.status = 'applied' AND {CURRENT} ORDER BY pl.id"
    )
    return {r["file_id"]: f"{r['old_folder']}/{r['old_name']}" for r in conn.execute(sql)}


def file_rows(conn, query):
    sql = (
        "SELECT f.id, f.code, f.name, f.bytes, f.status, p.code AS project, fo.code AS folder, fo.id AS folder_id "
        f"FROM file f JOIN project p ON p.id = f.project_id JOIN folder fo ON fo.id = f.folder_id "
        f"ORDER BY {order_by(query, FILE_SORTS, 'path')}"
    )
    for name in ("min", "max"):
        if query.get(name):
            try:
                query[name] = int(query[name])
            except ValueError:
                raise ApiError(400, f"Размер должен быть целым числом (байты)", field=name)
    old = old_paths(conn)
    items = []
    for r in rows(conn.execute(sql)):
        try:
            key = rules.key_of(r["name"])
        except rules.RuleError:
            key = ""
        r.update(ext=key, path=f"{r['folder']}/{r['name']}", old_path=old.get(r["id"]))
        if query.get("project") and r["project"] != query["project"]:
            continue
        if query.get("folder") and r["folder"] != query["folder"]:
            continue
        if query.get("ext") and key != str(query["ext"]).lower():
            continue
        if query.get("status") and r["status"] != query["status"]:
            continue
        if query.get("min") is not None and r["bytes"] < query["min"]:
            continue
        if query.get("max") is not None and r["bytes"] > query["max"]:
            continue
        text = (query.get("q") or "").strip().lower()
        if text and text not in r["code"].lower() and text not in r["name"].lower() and text not in r["path"].lower():
            continue
        items.append(r)
    return items


def list_files(conn, query):
    items = file_rows(conn, query)
    number, size = paging(query)
    return 200, cut(items, number, size)


def summary(conn, query):
    project = project_of(conn, query.get("project"))
    files = rows(conn.execute("SELECT name, bytes FROM file WHERE project_id = ?", (project["id"],)))
    keys = rules.summary([f["name"] for f in files]) or []
    sizes = {}
    for f in files:
        key = rules.key_of(f["name"])
        sizes[key] = sizes.get(key, 0) + f["bytes"]
    return 200, {
        "project": project["code"],
        "total": len(files),
        "bytes": sum(f["bytes"] for f in files),
        "groups": [{"ext": key, "count": count, "bytes": sizes[key]} for key, count in keys],
        "text": rules.describe(keys),
    }


def duplicates(conn, query):
    project = project_of(conn, query.get("project"))
    sql = (
        "SELECT f.id, f.code, f.name, f.bytes, fo.code AS folder FROM file f JOIN folder fo ON fo.id = f.folder_id "
        "WHERE f.project_id = ? ORDER BY lower(f.name), f.bytes, fo.code, f.code"
    )
    groups, index = [], {}
    for r in rows(conn.execute(sql, (project["id"],))):
        group = index.get((r["name"].lower(), r["bytes"]))
        if group is None:
            group = {"name": r["name"].lower(), "bytes": r["bytes"], "paths": []}
            index[(group["name"], group["bytes"])] = group
            groups.append(group)
        group["paths"].append({"file": r["code"], "path": f"{r['folder']}/{r['name']}"})
    return 200, {"project": project["code"], "groups": [g for g in groups if len(g["paths"]) > 1]}


def current_changes(conn, plan_id):
    sql = (
        "SELECT c.*, f.code AS file_code, f.bytes, f.status AS file_status, f.folder_id AS current_folder_id, "
        "f.name AS current_name, fo.code AS old_folder, fn.code AS new_folder, cf.code AS current_folder "
        "FROM plan_change c JOIN plan pl ON pl.id = c.plan_id "
        "JOIN file f ON f.id = c.file_id JOIN folder fo ON fo.id = c.old_folder_id "
        "JOIN folder fn ON fn.id = c.new_folder_id JOIN folder cf ON cf.id = f.folder_id "
        f"WHERE pl.id = ? AND {CURRENT} ORDER BY c.id"
    )
    return rows(conn.execute(sql, (plan_id,)))


def change_view(c):
    return {
        "file": c["file_code"],
        "old_folder": c["old_folder"],
        "old_name": c["old_name"],
        "folder": c["new_folder"],
        "name": c["new_name"],
        "bytes": c["bytes"],
        "conflict": c["conflict"],
        "current_folder": c["current_folder"],
        "current_name": c["current_name"],
        "diverged": int(c["current_folder_id"] != c["old_folder_id"] or c["current_name"] != c["old_name"] or c["file_status"] == "archived"),
    }


def allowed_actions(state, role):
    if role == "assistant":
        return ["revise"] if state == "returned" else []
    if role in ("editor", "librarian"):
        table = {"sent": ["edit", "return", "approve", "reject"], "conflict": ["edit", "return", "approve", "reject"], "accepted": ["apply", "reject"]}
        return table.get(state, [])
    if role == "publisher":
        return ["accept", "return"] if state == "approved" else []
    return []


def state_of(plan):
    return {"caseId": plan["number"], "version": plan["version"], "status": plan["status"]}


def role_of(conn, code):
    row = conn.execute("SELECT role FROM profile WHERE code = ?", (code,)).fetchone()
    return row["role"] if row else ""


def list_cases(conn, query):
    sql = (
        "SELECT pl.id, pl.number, pl.kind, pl.status, pl.version, pl.decision, pl.created_at, "
        "pr.code AS project, pf.code AS author, pf.name AS author_name, "
        f"(SELECT count(*) FROM plan_change c WHERE c.plan_id = pl.id AND {CURRENT}) AS items, "
        f"(SELECT count(*) FROM plan_change c WHERE c.plan_id = pl.id AND c.conflict = 1 AND {CURRENT}) AS conflicts "
        "FROM plan pl JOIN project pr ON pr.id = pl.project_id JOIN profile pf ON pf.id = pl.author_id "
        f"ORDER BY {order_by(query, CASE_SORTS, '-number')}"
    )
    role = role_of(conn, query.get("role") or "")
    author = query.get("role") if role == "assistant" else query.get("author")
    text = (query.get("q") or "").strip()
    items = []
    for r in rows(conn.execute(sql)):
        if author and r["author"] != author:
            continue
        if query.get("project") and r["project"] != query["project"]:
            continue
        if query.get("status") and r["status"] != query["status"]:
            continue
        if query.get("kind") and r["kind"] != query["kind"]:
            continue
        if text:
            hit = conn.execute(
                "SELECT 1 FROM plan_change c JOIN file f ON f.id = c.file_id WHERE c.plan_id = ? AND f.code = ? LIMIT 1",
                (r["id"], text),
            ).fetchone()
            if text.lower() not in r["number"].lower() and not hit:
                continue
        r["actions"] = allowed_actions(r["status"], role)
        items.append(r)
    number, size = paging(query)
    return 200, cut(items, number, size)


def case_details(conn, number, role_code):
    plan = one(
        conn,
        "SELECT pl.*, pr.code AS project, pf.code AS author, pf.name AS author_name, pf.role AS author_role "
        "FROM plan pl JOIN project pr ON pr.id = pl.project_id JOIN profile pf ON pf.id = pl.author_id WHERE pl.number = ? OR pl.id = ?",
        (number, number),
        f"Дело не найдено: {number}",
    )
    role = role_of(conn, role_code or "")
    if role == "assistant" and plan["author"] != role_code:
        raise ApiError(403, "Дело создано другим профилем")
    plan_id = plan["id"]
    revisions = rows(conn.execute(
        "SELECT r.version, r.payload, r.created_at, pf.code AS author FROM revision r JOIN profile pf ON pf.id = r.author_id "
        "WHERE r.plan_id = ? ORDER BY r.version", (plan_id,)))
    for r in revisions:
        r["payload"] = json.loads(r["payload"])
    decisions = rows(conn.execute(
        "SELECT d.id, d.base_version, d.result, d.reason, d.created_at, pf.code AS author, pf.name AS author_name "
        "FROM decision d JOIN profile pf ON pf.id = d.author_id WHERE d.plan_id = ? ORDER BY d.id", (plan_id,)))
    events = rows(conn.execute(
        "SELECT e.id, e.moment, e.kind, e.old_state, e.new_state, e.reason, pf.code AS author, pf.name AS author_name "
        "FROM event e JOIN profile pf ON pf.id = e.profile_id WHERE e.object = 'plan' AND e.object_id = ? ORDER BY e.moment, e.id",
        (plan_id,)))
    if role == "assistant":
        events = [e for e in events if e["kind"] in OWN_EVENTS]
        decisions = [d for d in decisions if d["result"] in OWN_DECISIONS]
    actions = allowed_actions(plan["status"], role)
    return 200, {
        "caseId": plan["number"],
        "project": plan["project"],
        "kind": plan["kind"],
        "status": plan["status"],
        "decision": plan["decision"],
        "version": plan["version"],
        "author": plan["author"],
        "author_name": plan["author_name"],
        "created_at": plan["created_at"],
        "items": [change_view(c) for c in current_changes(conn, plan_id)],
        "revisions": revisions,
        "decisions": decisions,
        "events": events,
        "actions": actions,
    }


def list_events(conn, query):
    where, params = ["1 = 1"], []
    for column in ("kind", "object"):
        if query.get(column):
            where.append(f"e.{column} = ?")
            params.append(query[column])
    if query.get("profile"):
        where.append("pf.code = ?")
        params.append(query["profile"])
    text = (query.get("q") or "").strip()
    if text:
        like = f"%{text}%"
        where.append(
            "(e.reason LIKE ? OR e.new_state LIKE ? OR e.old_state LIKE ? "
            "OR (e.object = 'plan' AND e.object_id IN (SELECT id FROM plan WHERE number LIKE ?)) "
            "OR (e.object = 'file' AND e.object_id IN (SELECT c.file_id FROM plan_change c JOIN plan p ON p.id = c.plan_id WHERE p.number LIKE ?)))"
        )
        params += [like, like, like, like, like]
    sql = (
        "SELECT e.id, e.moment, e.kind, e.object, e.object_id, e.old_state, e.new_state, e.reason, pf.code AS author, pf.name AS author_name "
        f"FROM event e JOIN profile pf ON pf.id = e.profile_id WHERE {' AND '.join(where)} ORDER BY {order_by(query, EVENT_SORTS, 'moment')}"
    )
    items = rows(conn.execute(sql, params))
    number, size = paging(query)
    return 200, cut(items, number, size)


def releases(conn, query):
    sql = (
        "SELECT s.code, s.created_at, s.filter, pf.code AS author, pf.name AS author_name "
        f"FROM snapshot s JOIN profile pf ON pf.id = s.profile_id WHERE s.kind = 'release' ORDER BY {order_by(query, RELEASE_SORTS, '-code')}"
    )
    text = (query.get("q") or "").strip().lower()
    items = []
    for s in rows(conn.execute(sql)):
        s["filter"] = json.loads(s["filter"])
        if text and text not in s["code"].lower() and text not in s["filter"].get("caseId", "").lower():
            continue
        items.append(s)
    number, size = paging(query)
    return 200, cut(items, number, size)


def release(conn, code):
    s = one(
        conn,
        "SELECT s.*, pf.code AS author, pf.name AS author_name FROM snapshot s JOIN profile pf ON pf.id = s.profile_id "
        "WHERE s.code = ? AND s.kind = 'release'", (code,), f"Выпуск не найден: {code}")
    s["filter"] = json.loads(s["filter"])
    s["content"] = json.loads(s["content"])
    return 200, s


def report_rows(conn, query):
    conflicts = {}
    for r in conn.execute(
        "SELECT fn.code AS folder, c.new_name, count(*) AS n FROM plan_change c JOIN folder fn ON fn.id = c.new_folder_id "
        f"JOIN plan pl ON pl.id = c.plan_id WHERE c.conflict = 1 AND {CURRENT} GROUP BY fn.code, c.new_name"
    ):
        key = (r["folder"], rules.key_of(r["new_name"]))
        conflicts[key] = conflicts.get(key, 0) + r["n"]
    groups, index = [], {}
    for f in file_rows(conn, query):
        key = (f["folder"], f["ext"])
        if key not in index:
            index[key] = len(groups)
            groups.append({"folder": f["folder"], "ext": f["ext"], "count": 0, "bytes": 0, "renamed": 0, "conflicts": conflicts.get(key, 0)})
        g = groups[index[key]]
        g["count"] += 1
        g["bytes"] += f["bytes"]
        renamed = f["old_path"] and f["old_path"].rsplit("/", 1)[-1] != f["name"]
        g["renamed"] += int(bool(renamed))
    return sorted(groups, key=lambda g: (g["folder"], g["ext"]))


def report(conn, query):
    code = (query.get("saved") or "").strip()
    if code:
        s = one(conn, "SELECT * FROM snapshot WHERE code = ? AND kind = 'filter'", (code,), f"Снимок отбора не найден: {code}")
        data = {"code": code, "saved_at": s["created_at"], "filter": json.loads(s["filter"]), "rows": json.loads(s["content"])}
    else:
        data = {"code": None, "saved_at": now(), "filter": {k: query[k] for k in FILTER_FIELDS if query.get(k)}, "rows": report_rows(conn, query)}
    data["text"] = rules.describe([(g["ext"], g["count"]) for g in data["rows"]]) if data["rows"] else "нет"
    return 200, data


def export_csv(conn, query):
    _, data = report(conn, query)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(["folder", "extension", "count", "bytes", "renamed", "conflicts"])
    for g in data["rows"]:
        writer.writerow([g["folder"], g["ext"], g["count"], g["bytes"], g["renamed"], g["conflicts"]])
    return 200, out.getvalue().encode("utf-8"), "text/csv; charset=utf-8"


def build_positions(conn, project, items):
    if not isinstance(items, list) or not items:
        raise ApiError(400, "Передайте хотя бы одну позицию", field="items")
    files, occupied = {}, {}
    for r in conn.execute("SELECT * FROM file WHERE project_id = ? ORDER BY id", (project["id"],)):
        record = dict(r)
        files[record["code"]] = record
        occupied[(record["folder_id"], record["name"].lower())] = record
    folder_codes = {r["id"]: r["code"] for r in conn.execute("SELECT * FROM folder WHERE project_id = ?", (project["id"],))}
    folders = {code: fid for fid, code in folder_codes.items()}
    positions, used = [], set()
    for n, item in enumerate(items):
        label = f"items[{n}]"
        if not isinstance(item, dict) or any(k not in item for k in IMPORT_HEADER):
            raise ApiError(400, "Неполные данные позиции", field=label)
        target_id = folders.get(str(item["folder"]))
        if target_id is None:
            raise ApiError(422, f"Папка не найдена в проекте: {item['folder']}", field=label + ".folder")
        record = files.get(str(item["file"]))
        if record is None:
            raise ApiError(422, f"Файл не найден в проекте: {item['file']}", field=label + ".file")
        if record["code"] in used:
            raise ApiError(400, "Файл повторяется в заявке", field=label + ".file")
        used.add(record["code"])
        if record["status"] == "archived":
            raise ApiError(422, "Файл в архиве", field=label + ".file")
        name = item["name"]
        try:
            rules.key_of(name)
        except rules.RuleError:
            raise ApiError(422, "Неверное имя: нужна точка не в начале и не в конце", field=label + ".name")
        size = item["bytes"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ApiError(400, "Размер должен быть целым неотрицательным числом (байты)", field=label + ".bytes")
        key = (target_id, name.lower())
        rival = occupied.get(key)
        conflict = int(rival is not None and rival["id"] != record["id"])
        positions.append({
            "file": record["code"],
            "file_id": record["id"],
            "old_folder": folder_codes[record["folder_id"]],
            "old_folder_id": record["folder_id"],
            "old_name": record["name"],
            "folder": item["folder"],
            "folder_id": target_id,
            "name": name,
            "bytes": size,
            "conflict": conflict,
            "occupied_by": rival["code"] if conflict else None,
            "changed": int(target_id != record["folder_id"] or name != record["name"]),
        })
        occupied[key] = record
    return positions


def position_view(p):
    return {k: p[k] for k in ("file", "old_folder", "old_name", "folder", "name", "bytes", "conflict", "occupied_by", "changed")}


def save_positions(conn, plan_id, positions, revision):
    conn.executemany(
        "INSERT INTO plan_change (plan_id, file_id, old_folder_id, new_folder_id, old_name, new_name, conflict, revision) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(plan_id, p["file_id"], p["old_folder_id"], p["folder_id"], p["old_name"], p["name"], p["conflict"], revision) for p in positions],
    )


def save_revision(conn, plan_id, version, body, author_id):
    conn.execute(
        "INSERT INTO revision (plan_id, version, payload, author_id, created_at) VALUES (?, ?, ?, ?, ?)",
        (plan_id, version, json.dumps(body, ensure_ascii=False), author_id, now()),
    )


def load_plan(conn, case_id):
    return one(
        conn,
        "SELECT pl.*, pr.code AS project_code FROM plan pl JOIN project pr ON pr.id = pl.project_id WHERE pl.number = ?",
        (case_id,), f"Дело не найдено: {case_id}",
    )


def check_version(plan, version):
    if version != plan["version"]:
        raise ApiError(409, "Основание устарело, обновите данные", current=state_of(plan))


def transition(conn, plan, profile, kind, new_status, reason=None):
    version = plan["version"] + 1
    conn.execute(
        "INSERT INTO decision (plan_id, base_version, result, reason, author_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (plan["id"], plan["version"], new_status, reason, profile["id"], now()),
    )
    log_event(conn, profile["id"], kind, "plan", plan["id"], plan["status"], new_status, reason)
    conn.execute("UPDATE plan SET status = ?, decision = ?, version = ? WHERE id = ?", (new_status, new_status, version, plan["id"]))
    return version


def case_result(plan, version, state, changes):
    return {"caseId": plan["number"], "version": version, "status": state, "items": changes}


def create_case(conn, profile, body):
    project = project_of(conn, body.get("project"))
    positions = build_positions(conn, project, body.get("items"))
    number = conn.execute("SELECT 'PL-' || printf('%04d', COALESCE(MAX(id), 0) + 1) AS n FROM plan").fetchone()["n"]
    plan_id = conn.execute(
        "INSERT INTO plan (number, project_id, kind, status, author_id, created_at) VALUES (?, ?, 'move', 'sent', ?, ?)",
        (number, project["id"], profile["id"], now()),
    ).lastrowid
    save_positions(conn, plan_id, positions, 1)
    save_revision(conn, plan_id, 1, body, profile["id"])
    log_event(conn, profile["id"], "created", "plan", plan_id, None, "sent")
    return case_result({"number": number}, 1, "sent", [position_view(p) for p in positions])


def revise_case(conn, profile, body):
    plan = load_plan(conn, body.get("caseId"))
    if plan["author_id"] != profile["id"]:
        raise ApiError(403, "Исправлять дело может только его автор")
    check_version(plan, body.get("version"))
    if plan["status"] != "returned":
        raise ApiError(409, "Дело не возвращено на исправление", current=state_of(plan))
    positions = build_positions(conn, {"id": plan["project_id"]}, body.get("items"))
    version = plan["version"] + 1
    save_positions(conn, plan["id"], positions, version)
    save_revision(conn, plan["id"], version, body, profile["id"])
    conn.execute("UPDATE plan SET version = ?, status = 'sent', decision = NULL WHERE id = ?", (version, plan["id"]))
    log_event(conn, profile["id"], "revised", "plan", plan["id"], "returned", "sent")
    return case_result(plan, version, "sent", [position_view(p) for p in positions])


def edit_case(conn, profile, body):
    plan = load_plan(conn, body.get("caseId"))
    check_version(plan, body.get("version"))
    if plan["status"] not in ("sent", "conflict"):
        raise ApiError(409, "Дело уже передано дальше", current=state_of(plan))
    positions = build_positions(conn, {"id": plan["project_id"]}, body.get("items"))
    version = plan["version"] + 1
    save_positions(conn, plan["id"], positions, version)
    save_revision(conn, plan["id"], version, body, profile["id"])
    conn.execute("UPDATE plan SET version = ? WHERE id = ?", (version, plan["id"]))
    log_event(conn, profile["id"], "edited", "plan", plan["id"], plan["status"], plan["status"])
    return case_result(plan, version, plan["status"], [position_view(p) for p in positions])


def review(conn, profile, body):
    plan = load_plan(conn, body.get("caseId"))
    check_version(plan, body.get("version"))
    if plan["status"] not in ("sent", "conflict"):
        raise ApiError(409, "Дело не ждёт проверки", current=state_of(plan))
    action = body.get("action")
    if action not in ("return", "approve", "reject"):
        raise ApiError(400, "Неизвестное действие", field="action")
    reason = (body.get("reason") or "").strip()
    if action != "approve" and not reason:
        raise ApiError(400, "Укажите причину", field="reason")
    if action == "approve":
        clashes = [c["file_code"] for c in current_changes(conn, plan["id"]) if c["conflict"]]
        if clashes:
            raise ApiError(422, "Есть конфликты имён, исправьте их или верните дело", conflicts=clashes)
    new_status = {"return": "returned", "approve": "approved", "reject": "rejected"}[action]
    version = transition(conn, plan, profile, new_status, new_status, reason or None)
    return case_result(plan, version, new_status, [change_view(c) for c in current_changes(conn, plan["id"])])


def check_manifest(conn, plan, manifest, flat):
    if not isinstance(manifest, list) or not manifest:
        raise ApiError(400, "Манифест пуст", field="manifest")
    changes = {c["file_code"]: c for c in current_changes(conn, plan["id"])}
    entries, missing, seen = [], [], set()
    for code in manifest:
        change = changes.get(str(code))
        if change is None or change["file_code"] in seen:
            missing.append(str(code))
            continue
        seen.add(change["file_code"])
        entries.append({
            "file": change["file_code"],
            "old_path": f"{change['old_folder']}/{change['old_name']}",
            "path": f"{change['new_folder']}/{change['new_name']}",
            "bytes": change["bytes"],
            "conflict": 0,
        })
    if missing:
        raise ApiError(422, "В манифесте недоступные позиции", unavailable=missing)
    if flat:
        names = {}
        for e in entries:
            names.setdefault(e["path"].split("/", 1)[1].lower(), []).append(e["file"])
        clashes = sorted({code for codes in names.values() if len(codes) > 1 for code in codes})
        for e in entries:
            if e["file"] in clashes:
                e["conflict"] = 1
        if clashes:
            raise ApiError(422, "Совпали имена при экспорте в одну папку", conflicts=clashes, manifest=entries)
    return entries


def decide(conn, profile, body):
    plan = load_plan(conn, body.get("caseId"))
    check_version(plan, body.get("version"))
    if plan["status"] != "approved":
        raise ApiError(409, "Дело не передано в сборку", current=state_of(plan))
    action = body.get("action")
    if action == "return":
        reason = (body.get("reason") or "").strip()
        if not reason:
            raise ApiError(400, "Укажите причину возврата", field="reason")
        version = transition(conn, plan, profile, "returned", "conflict", reason)
        return case_result(plan, version, "conflict", [change_view(c) for c in current_changes(conn, plan["id"])])
    if action != "accept":
        raise ApiError(400, "Неизвестное действие", field="action")
    manifest = check_manifest(conn, plan, body.get("manifest"), bool(body.get("flat")))
    version = transition(conn, plan, profile, "accepted", "accepted")
    code = conn.execute("SELECT 'R-' || printf('%04d', COALESCE(MAX(id), 0) + 1) AS n FROM snapshot WHERE kind = 'release'").fetchone()["n"]
    conn.execute(
        "INSERT INTO snapshot (code, kind, filter, content, profile_id, created_at) VALUES (?, 'release', ?, ?, ?, ?)",
        (code, json.dumps({"caseId": plan["number"], "version": version}), json.dumps(manifest, ensure_ascii=False), profile["id"], now()),
    )
    return {"caseId": plan["number"], "version": version, "status": "accepted", "release": code, "items": manifest}


def apply_case(conn, profile, body):
    plan = load_plan(conn, body.get("caseId"))
    check_version(plan, body.get("version"))
    if plan["status"] != "accepted":
        raise ApiError(409, "Сборка ещё не приняла дело", current=state_of(plan))
    changes = current_changes(conn, plan["id"])
    moved = [c["file_code"] for c in changes if change_view(c)["diverged"]]
    if moved:
        raise ApiError(409, "Записи изменились после проверки, обновите данные", diverged=moved, current=state_of(plan))
    busy = {}
    for r in conn.execute("SELECT f.id, f.code, f.folder_id, f.name FROM file f WHERE f.project_id = ?", (plan["project_id"],)):
        busy[(r["folder_id"], r["name"].lower())] = r["code"]
    clashes = []
    for c in changes:
        key = (c["new_folder_id"], c["new_name"].lower())
        if key in busy and busy[key] != c["file_code"]:
            clashes.append(c["file_code"])
    if clashes:
        raise ApiError(409, "Имена заняты после проверки, верните дело", conflicts=clashes, current=state_of(plan))
    fault = get_setting(conn, "fault")
    for n, c in enumerate(changes):
        conn.execute("UPDATE file SET folder_id = ?, name = ? WHERE id = ?", (c["new_folder_id"], c["new_name"], c["file_id"]))
        log_event(conn, profile["id"], "moved", "file", c["file_id"], f"{c['current_folder']}/{c['current_name']}", f"{c['new_folder']}/{c['new_name']}")
        if n == 0 and fault == "apply":
            raise RuntimeError("Учебный сбой после первой записи")
    version = transition(conn, plan, profile, "applied", "applied")
    return case_result(plan, version, "applied", [change_view(c) for c in current_changes(conn, plan["id"])])


def parse_import(conn, project, text):
    if not isinstance(text, str) or not text.strip():
        raise ApiError(400, "Файл пуст или не передан", field="file")
    reader = csv.reader(io.StringIO(text), delimiter=";")
    header = next(reader, None)
    if header is None:
        raise ApiError(400, "Файл пуст или не передан", field="file")
    if [h.strip().lower() for h in header] != IMPORT_HEADER:
        raise ApiError(400, "Неверный заголовок, ожидается file;folder;name;bytes", field="file")
    folders = {r["code"]: r["id"] for r in conn.execute("SELECT * FROM folder WHERE project_id = ?", (project["id"],))}
    existing = {r["code"]: dict(r) for r in conn.execute(
        "SELECT f.*, fo.code AS folder FROM file f JOIN folder fo ON fo.id = f.folder_id WHERE f.project_id = ?", (project["id"],))}
    busy = {(r["folder_id"], r["name"].lower()): r["code"] for r in existing.values()}
    items, errors, lines = [], [], {}
    for row in reader:
        number = reader.line_num
        if not row or not any(cell.strip() for cell in row):
            continue
        item = {"line": number, "file": "", "folder": "", "name": "", "bytes": 0, "exists": False, "record_id": None}
        items.append(item)
        if len(row) != len(IMPORT_HEADER):
            errors.append({"line": number, "field": None, "reason": f"Ожидается {len(IMPORT_HEADER)} поля, получено {len(row)}"})
            continue
        code, folder_code, name, size = row
        item.update(file=code, folder=folder_code, name=name)
        problem = False
        if not code.strip():
            errors.append({"line": number, "field": "file", "reason": "Пустой код файла"})
            problem = True
        elif code in lines:
            errors.append({"line": number, "field": "file", "reason": f"Код уже есть в строке {lines[code]}"})
            problem = True
        else:
            lines[code] = number
        if not size.strip().isdigit():
            errors.append({"line": number, "field": "bytes", "reason": "Размер должен быть целым неотрицательным числом"})
            problem = True
        else:
            item["bytes"] = int(size)
        try:
            rules.key_of(name)
        except rules.RuleError:
            errors.append({"line": number, "field": "name", "reason": "В имени нет точки" if "." not in name else "Точка стоит в начале или в конце имени"})
            problem = True
        if problem:
            continue
        target = folders.get(folder_code)
        if target is None:
            errors.append({"line": number, "field": "folder", "reason": f"Папка не найдена в проекте: {folder_code}"})
            continue
        record = existing.get(code)
        if record is not None:
            if (record["folder"], record["name"], record["bytes"]) == (folder_code, name, item["bytes"]):
                item.update(exists=True, record_id=record["id"])
            else:
                errors.append({"line": number, "field": "file", "reason": f"Код {code} уже есть с другими данными (запись {record['id']})"})
            continue
        key = (target, name.lower())
        if key in busy:
            errors.append({"line": number, "field": "name", "reason": f"Имя занято файлом {busy[key]}"})
        busy[key] = code
    try:
        keys = rules.summary([i["name"] for i in items]) if not errors else None
    except rules.RuleError:
        keys = None
    return {
        "rows": items,
        "errors": errors,
        "keys": keys,
        "text": rules.describe(keys),
        "total": len(items),
        "new": sum(1 for i in items if not i["exists"]),
        "skipped": sum(1 for i in items if i["exists"]),
    }


def preview_import(conn, body):
    if not isinstance(body, dict):
        raise ApiError(400, "Тело запроса должно быть объектом")
    project = project_of(conn, body.get("project"))
    return 200, parse_import(conn, project, body.get("text"))


def run_import(conn, profile, body):
    project = project_of(conn, body.get("project"))
    parsed = parse_import(conn, project, body.get("text"))
    if parsed["errors"]:
        first = parsed["errors"][0]
        where = f"строка {first['line']}" + (f", поле {first['field']}" if first["field"] else "")
        raise ApiError(422, f"Файл отклонён целиком: {where}: {first['reason']}", errors=parsed["errors"])
    if not parsed["rows"]:
        raise ApiError(422, "В файле нет записей")
    new_items = [i for i in parsed["rows"] if not i["exists"]]
    skipped = len(parsed["rows"]) - len(new_items)
    folder_ids = {r["code"]: r["id"] for r in conn.execute("SELECT * FROM folder WHERE project_id = ?", (project["id"],))}
    moment = now()
    batch = None
    if new_items:
        number = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM batch").fetchone()["n"]
        batch = f"IMP-{number:04d}"
        batch_id = conn.execute("INSERT INTO batch (number, date) VALUES (?, ?)", (batch, moment[:10])).lastrowid
        fault = get_setting(conn, "fault")
        for item in new_items:
            conn.execute(
                "INSERT INTO file (project_id, folder_id, code, name, bytes, batch_id, status) VALUES (?, ?, ?, ?, ?, ?, 'imported')",
                (project["id"], folder_ids[item["folder"]], item["file"], item["name"], item["bytes"], batch_id),
            )
            if fault == "import":
                raise RuntimeError("Учебный сбой после первой записи")
    run_id = conn.execute(
        "INSERT INTO import_run (file_name, profile_id, accepted, skipped, moment) VALUES (?, ?, ?, ?, ?)",
        (body.get("fileName") or "", profile["id"], len(new_items), skipped, moment),
    ).lastrowid
    log_event(conn, profile["id"], "import", "import", run_id, None, f"принято {len(new_items)}, пропущено {skipped}")
    return {"batch": batch, "accepted": len(new_items), "skipped": skipped, "keys": parsed["keys"], "text": parsed["text"]}


def save_filter(conn, profile, body):
    flt = body.get("filter")
    if not isinstance(flt, dict):
        raise ApiError(400, "Передайте отбор", field="filter")
    clean = {k: flt[k] for k in FILTER_FIELDS if flt.get(k) not in (None, "")}
    data = report_rows(conn, clean)
    code = conn.execute("SELECT 'SN-' || printf('%04d', COALESCE(MAX(id), 0) + 1) AS n FROM snapshot WHERE kind = 'filter'").fetchone()["n"]
    moment = now()
    conn.execute(
        "INSERT INTO snapshot (code, kind, filter, content, profile_id, created_at) VALUES (?, 'filter', ?, ?, ?, ?)",
        (code, json.dumps(clean, ensure_ascii=False), json.dumps(data, ensure_ascii=False), profile["id"], moment),
    )
    return {"code": code, "saved_at": moment, "filter": clean, "rows": data}


def set_setting(conn, profile, body):
    name, value = body.get("name"), str(body.get("value") or "")
    options = {"fault": ("", "import", "apply"), "hide_response": ("0", "1")}
    if name not in options or value not in options[name]:
        raise ApiError(400, "Неизвестная настройка или значение", field="name")
    conn.execute("UPDATE setting SET value = ? WHERE name = ?", (value, name))
    log_event(conn, profile["id"], "setting", "setting", 0, None, f"{name}={value}")
    return {"name": name, "value": value}


HANDLERS = {
    "create_case": create_case,
    "revise_case": revise_case,
    "edit_case": edit_case,
    "review": review,
    "decide": decide,
    "apply": apply_case,
    "import": run_import,
    "save_filter": save_filter,
    "setting": set_setting,
}


def refuse(conn, request, err):
    if not isinstance(request, dict):
        return
    profile = conn.execute("SELECT * FROM profile WHERE code = ?", (request.get("author"),)).fetchone()
    if profile is None:
        return
    body = request.get("body")
    body = body if isinstance(body, dict) else {}
    with transaction(conn):
        if request.get("kind") == "import":
            conn.execute(
                "INSERT INTO import_run (file_name, profile_id, accepted, skipped, reason, moment) VALUES (?, ?, 0, 0, ?, ?)",
                (body.get("fileName") or "", profile["id"], err.message, now()),
            )
        log_event(conn, profile["id"], "refused", "command", 0, None, None, err.message)


def run_command(conn, request):
    if not isinstance(request, dict):
        raise ApiError(400, "Тело запроса должно быть объектом")
    code, kind = request.get("commandId"), request.get("kind")
    if not isinstance(code, str) or not code.strip():
        raise ApiError(400, "Не задан код команды", field="commandId")
    if kind not in KINDS:
        raise ApiError(400, "Неизвестная команда", field="kind")
    profile = profile_of(conn, request.get("author"))
    fingerprint = json.dumps(request, sort_keys=True, ensure_ascii=False)
    body = request.get("body")
    if not isinstance(body, dict):
        body = {}
    try:
        if profile["role"] not in KINDS[kind]:
            raise ApiError(403, "Роль не может выполнять эту команду")
        with transaction(conn):
            stored = conn.execute("SELECT * FROM command WHERE code = ?", (code,)).fetchone()
            if stored is not None:
                if stored["body"] != fingerprint:
                    raise ApiError(409, "Команда с этим кодом уже принята с другими данными", commandId=code)
                return 200, dict(json.loads(stored["response"]), repeated=True)
            result = HANDLERS[kind](conn, profile, body)
            conn.execute(
                "INSERT INTO command (code, profile_id, kind, body, response, moment) VALUES (?, ?, ?, ?, ?, ?)",
                (code, profile["id"], kind, fingerprint, json.dumps(result, ensure_ascii=False), now()),
            )
        if kind != "setting" and get_setting(conn, "hide_response") == "1":
            raise ApiError(503, "Ответ скрыт (учебный режим). Повторите отправку с тем же кодом команды")
    except Exception as exc:
        error = exc if isinstance(exc, ApiError) else ApiError(500, "Технический сбой: " + type(exc).__name__)
        if not isinstance(exc, ApiError):
            traceback.print_exc()
        refuse(conn, request, error)
        raise error from None
    return 200, result
