import argparse
import json
import os
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.db import connect, DEFAULT_DB

WORDS = [
    "Intro", "Sunset", "City", "Studio", "Voice", "Opening", "Banner", "Logo",
    "Scene", "Take", "Demo", "Trailer", "Night", "Morning", "Bridge", "Poster",
    "Menu", "Frame", "Interview", "Titles",
]
EXTS = ["JPG", "jpeg", "PNG", "mp4", "MOV", "wav", "RAW", "GIF"]
REASONS_RETURN = [
    "Укажите папку назначения",
    "Размер не совпадает с текущей записью",
    "Исправьте имя, расширение менять нельзя",
]
REASONS_REJECT = [
    "Файл уже перемещён другим делом",
    "Состав подборки дублирует выпуск",
]

STEPS = {
    "sent": [],
    "approved": [("editor", "approved", "sent", "approved")],
    "accepted": [
        ("editor", "approved", "sent", "approved"),
        ("publisher", "accepted", "approved", "accepted"),
    ],
    "applied": [
        ("editor", "approved", "sent", "approved"),
        ("publisher", "accepted", "approved", "accepted"),
        ("editor", "applied", "accepted", "applied"),
    ],
    "returned": [("editor", "returned", "sent", "returned")],
    "revised": [
        ("editor", "returned", "sent", "returned"),
        ("assistant", "revised", "returned", "sent"),
    ],
    "rejected": [("editor", "rejected", "sent", "rejected")],
    "conflict": [
        ("editor", "approved", "sent", "approved"),
        ("publisher", "returned", "approved", "conflict"),
    ],
}
DIRTY = {"returned", "rejected", "sent"}

SETS = {
    "small": {
        "files": 10,
        "batches": 1,
        "positions": 2,
        "scenarios": ["applied", "returned", "sent", "approved"],
    },
    "mass": {
        "files": 120,
        "batches": 4,
        "positions": 3,
        "scenarios": ["applied"] * 16 + ["returned"] * 5 + ["revised"] * 3
        + ["sent"] * 4 + ["approved"] * 5 + ["rejected"] * 3
        + ["accepted"] * 3 + ["conflict"],
    },
}


def load_refs(conn):
    projects = [dict(r) for r in conn.execute("SELECT * FROM project ORDER BY id")]
    folders = {}
    for row in conn.execute("SELECT * FROM folder ORDER BY id"):
        folders.setdefault(row["project_id"], []).append(dict(row))
    profiles = {r["role"]: r["id"] for r in conn.execute("SELECT * FROM profile")}
    return projects, folders, profiles


def add_files(conn, rnd, projects, folders, profiles, count, batches, first):
    files = []
    used = set()
    for n in range(1, count + 1):
        project = rnd.choice(projects)
        folder = rnd.choice(folders[project["id"]])
        while True:
            name = f"{rnd.choice(WORDS)}_{rnd.randint(1, 99)}.{rnd.choice(EXTS)}"
            if (folder["id"], name.lower()) not in used:
                used.add((folder["id"], name.lower()))
                break
        files.append({
            "code": f"F{n}",
            "project_id": project["id"],
            "folder_id": folder["id"],
            "name": name,
            "bytes": rnd.choice([rnd.randint(200, 90000), rnd.randint(100000, 9000000)]),
            "status": rnd.choices(["active", "imported", "archived"], [70, 25, 5])[0],
        })
    conn.executemany(
        "INSERT INTO file (project_id, folder_id, code, name, bytes, status) "
        "VALUES (:project_id, :folder_id, :code, :name, :bytes, :status)",
        files,
    )
    size = count // batches
    extra = count % batches
    start = 0
    for i in range(batches):
        end = start + size + (1 if i < extra else 0)
        group = files[start:end]
        start = end
        moment = first + timedelta(minutes=15 * i)
        cur = conn.execute(
            "INSERT INTO batch (number, date) VALUES (?, ?)",
            (f"B-{i + 1:03d}", moment.date().isoformat()),
        )
        for f in group:
            conn.execute("UPDATE file SET batch_id = ? WHERE code = ?", (cur.lastrowid, f["code"]))
        run = conn.execute(
            "INSERT INTO import_run (file_name, profile_id, accepted, skipped, moment) VALUES (?, ?, ?, 0, ?)",
            (f"batch_{i + 1:03d}.csv", profiles["librarian"], len(group), moment.isoformat()),
        )
        conn.execute(
            "INSERT INTO event (moment, profile_id, kind, object, object_id, new_state) VALUES (?, ?, 'import', 'import', ?, ?)",
            (moment.isoformat(), profiles["librarian"], run.lastrowid, f"принято {len(group)}, пропущено 0"),
        )
    return files


def pick_name(rnd, f, target, occupied, by_folder, dirty):
    if dirty and by_folder.get(target["id"]) and rnd.random() < 0.6:
        return rnd.choice(by_folder[target["id"]])["name"]
    if (target["id"], f["name"].lower()) not in occupied and rnd.random() < 0.7:
        return f["name"]
    ext = f["name"].rsplit(".", 1)[1]
    for _ in range(20):
        name = f"{rnd.choice(WORDS)}_{rnd.randint(1, 99)}.{ext}"
        if (target["id"], name.lower()) not in occupied:
            return name
    return f["name"]


def insert_case(conn, rnd, number, project, scenario, positions, moment, profiles):
    steps = STEPS[scenario]
    status = steps[-1][3] if steps else "sent"
    cur = conn.execute(
        "INSERT INTO plan (number, project_id, kind, status, decision, version, author_id, created_at) "
        "VALUES (?, ?, 'move', ?, ?, ?, ?, ?)",
        (number, project["id"], status, status if steps else None, 1 + len(steps), profiles["assistant"], moment),
    )
    plan_id = cur.lastrowid
    items = [{"file": p["file"]["code"], "folder": p["target"]["code"], "name": p["new_name"], "bytes": p["file"]["bytes"]} for p in positions]
    payload = json.dumps({"project": project["code"], "items": items}, ensure_ascii=False)
    for version in [1] + ([3] if scenario == "revised" else []):
        conn.execute(
            "INSERT INTO revision (plan_id, version, payload, author_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (plan_id, version, payload, profiles["assistant"], moment),
        )
    for p in positions:
        conn.execute(
            "INSERT INTO plan_change (plan_id, file_id, old_folder_id, new_folder_id, old_name, new_name, conflict) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (plan_id, p["file"]["id"], p["file"]["folder_id"], p["target"]["id"], p["file"]["name"], p["new_name"], p["conflict"]),
        )
    conn.execute(
        "INSERT INTO event (moment, profile_id, kind, object, object_id, new_state) VALUES (?, ?, 'created', 'plan', ?, 'sent')",
        (moment, profiles["assistant"], plan_id),
    )
    version = 1
    for role, kind, old_state, new_state in steps:
        reason = None
        clashes = [p for p in positions if p["conflict"]]
        flat = [p["file"]["code"] for p in positions if sum(1 for q in positions if q["new_name"].lower() == p["new_name"].lower()) > 1]
        if kind == "returned" and role == "publisher":
            reason = "Конфликт имён при сведении папок в одну: " + ", ".join(flat)
        elif kind == "returned" and clashes:
            reason = f"Конфликт имён в папке {clashes[0]['target']['code']}: имя занято файлом {clashes[0]['occupied_by']}"
        elif kind == "returned":
            reason = rnd.choice(REASONS_RETURN)
        elif kind == "rejected":
            reason = rnd.choice(REASONS_REJECT)
        if role != "assistant":
            conn.execute(
                "INSERT INTO decision (plan_id, base_version, result, reason, author_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (plan_id, version, new_state, reason, profiles[role], moment),
            )
        conn.execute(
            "INSERT INTO event (moment, profile_id, kind, object, object_id, old_state, new_state, reason) VALUES (?, ?, ?, 'plan', ?, ?, ?, ?)",
            (moment, profiles[role], kind, plan_id, old_state, new_state, reason),
        )
        version += 1
    return status


def add_cases(conn, rnd, files, projects, folders, profiles, scenarios, max_positions, first):
    pool = {}
    for f in files:
        if f["status"] != "archived":
            pool.setdefault(f["project_id"], []).append(f)
    for group in pool.values():
        rnd.shuffle(group)
    occupied = {(f["folder_id"], f["name"].lower()): f["code"] for f in files}
    by_folder = {}
    for f in files:
        by_folder.setdefault(f["folder_id"], []).append(f)
    by_id = {p["id"]: p for p in projects}
    stats = {}
    for i, scenario in enumerate(scenarios):
        free = [p for p, group in pool.items() if group]
        if not free:
            break
        project_id = rnd.choice(free)
        count = min(rnd.randint(1, max_positions), len(pool[project_id]))
        chosen = pool[project_id][:count]
        del pool[project_id][:count]
        positions = []
        for f in chosen:
            target = rnd.choice([x for x in folders[f["project_id"]] if x["id"] != f["folder_id"]])
            new_name = pick_name(rnd, f, target, occupied, by_folder, scenario in DIRTY)
            positions.append({"file": f, "target": target, "new_name": new_name, "conflict": 0, "occupied_by": None})
        if scenario == "conflict" and len(positions) > 1:
            first_pos, second = positions[0], positions[1]
            others = [x for x in folders[project_id] if x["id"] not in (first_pos["target"]["id"], second["file"]["folder_id"])]
            second["target"] = rnd.choice(others)
            second["new_name"] = first_pos["new_name"]
        for p in positions:
            key = (p["target"]["id"], p["new_name"].lower())
            same = [q for q in positions if (q["target"]["id"], q["new_name"].lower()) == key]
            if key in occupied and occupied[key] != p["file"]["code"]:
                p["conflict"] = 1
                p["occupied_by"] = occupied[key]
            elif len(same) > 1:
                p["conflict"] = 1
                p["occupied_by"] = next(q["file"]["code"] for q in same if q is not p)
        status = insert_case(
            conn, rnd, f"PL-{i + 1:04d}", by_id[project_id], scenario, positions,
            (first + timedelta(minutes=11 * i)).isoformat(), profiles,
        )
        if status == "applied":
            for p in positions:
                f = p["file"]
                del occupied[(f["folder_id"], f["name"].lower())]
                by_folder[f["folder_id"]].remove(f)
                conn.execute("UPDATE file SET folder_id = ?, name = ? WHERE id = ?", (p["target"]["id"], p["new_name"], f["id"]))
                f["folder_id"] = p["target"]["id"]
                f["name"] = p["new_name"]
                occupied[(p["target"]["id"], p["new_name"].lower())] = f["code"]
                by_folder[p["target"]["id"]].append(f)
        stats[scenario] = stats.get(scenario, 0) + 1
    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=SETS)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--db", default=DEFAULT_DB)
    args = parser.parse_args()
    conn = connect(args.db)
    if conn.execute("SELECT count(*) FROM file").fetchone()[0]:
        sys.exit("База не пустая. Сначала выполните: python db/init_db.py --reset")
    config = SETS[args.mode]
    rnd = random.Random(args.seed)
    projects, folders, profiles = load_refs(conn)
    zone = timezone(timedelta(hours=3))
    with conn:
        files = add_files(
            conn, rnd, projects, folders, profiles,
            config["files"], config["batches"], datetime(2026, 12, 1, 8, 0, tzinfo=zone),
        )
        for f in files:
            f.update(dict(conn.execute("SELECT id, batch_id FROM file WHERE code = ?", (f["code"],)).fetchone()))
        stats = add_cases(
            conn, rnd, files, projects, folders, profiles, config["scenarios"], config["positions"],
            datetime(2026, 12, 2, 9, 0, tzinfo=zone),
        )
    print("Набор:", args.mode, "начальное число:", args.seed)
    print("Файлы:", len(files), "дела:", sum(stats.values()), stats)
    print("Событий:", conn.execute("SELECT count(*) FROM event").fetchone()[0])
    conn.close()


if __name__ == "__main__":
    main()
