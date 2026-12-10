"""배포와 아이템별로 검사 시각 및 두 위치의 결과를 함께 기록한다."""

import json
import sqlite3
from contextlib import closing


def record_inspection(inspection, database_path):
    release_id = inspection.change["release_id"]
    item_id = inspection.change["item"]["id"]
    results = json.dumps(inspection.results, ensure_ascii=False)
    with closing(sqlite3.connect(database_path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS inspections (
                id INTEGER PRIMARY KEY,
                release_id TEXT NOT NULL,
                item_id TEXT NOT NULL,
                checked_at TEXT NOT NULL,
                results TEXT NOT NULL
            )
        """)
        db.execute(
            "INSERT INTO inspections (release_id, item_id, checked_at, results) VALUES (?, ?, ?, ?)",
            (release_id, item_id, inspection.checked_at, results),
        )
        rows = db.execute(
            "SELECT checked_at, results FROM inspections "
            "WHERE release_id = ? AND item_id = ? ORDER BY id DESC",
            (release_id, item_id),
        )
        return [(checked_at, json.loads(data)) for checked_at, data in rows]
