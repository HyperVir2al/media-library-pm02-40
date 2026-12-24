import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.db import connect, DEFAULT_DB, SCHEMA

PROFILES = [
    ("U1", "Ассистент монтажа", "assistant"),
    ("U2", "Монтажёр", "editor"),
    ("U3", "Редактор медиатеки", "librarian"),
    ("U4", "Выпускающий редактор", "publisher"),
]

PROJECTS = [
    ("PR1", "Учебный проект", ["X", "Y", "Z"]),
    ("PR2", "Рекламный ролик", ["X", "Y", "Z"]),
]


def create(path):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = connect(path)
    with conn:
        with open(SCHEMA, encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.executemany("INSERT INTO profile (code, name, role) VALUES (?, ?, ?)", PROFILES)
        for code, name, folders in PROJECTS:
            cur = conn.execute("INSERT INTO project (code, name) VALUES (?, ?)", (code, name))
            for folder in folders:
                conn.execute(
                    "INSERT INTO folder (project_id, code, name) VALUES (?, ?, ?)",
                    (cur.lastrowid, folder, folder),
                )
    conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    if os.path.exists(args.db):
        if not args.reset:
            sys.exit("База уже существует: " + args.db)
        os.remove(args.db)
    create(args.db)
    print("База создана:", args.db)


if __name__ == "__main__":
    main()
