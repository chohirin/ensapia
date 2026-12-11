"""배포와 아이템별로 검사 시각 및 두 위치의 결과를 함께 기록한다."""

import json
import sqlite3
from contextlib import closing


def record_inspection(inspection, database_path, include_evidence=False):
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
        cursor = db.execute(
            "INSERT INTO inspections (release_id, item_id, checked_at, results) VALUES (?, ?, ?, ?)",
            (release_id, item_id, inspection.checked_at, results),
        )
        db.execute("CREATE TABLE IF NOT EXISTS inspection_evidence "
                   "(inspection_id INTEGER PRIMARY KEY, traces TEXT NOT NULL)")
        if inspection.traces:
            db.execute("INSERT INTO inspection_evidence VALUES (?, ?)",
                       (cursor.lastrowid, json.dumps(inspection.traces, ensure_ascii=False)))
        if include_evidence:
            rows = db.execute(
                "SELECT checked_at, results, traces FROM inspections "
                "LEFT JOIN inspection_evidence ON inspections.id = inspection_evidence.inspection_id "
                "WHERE release_id = ? AND item_id = ? ORDER BY id DESC", (release_id, item_id))
            return [(stamp, json.loads(data), json.loads(traces or "{}")) for stamp, data, traces in rows]
        rows = db.execute(
            "SELECT checked_at, results FROM inspections "
            "WHERE release_id = ? AND item_id = ? ORDER BY id DESC",
            (release_id, item_id),
        )
        return [(checked_at, json.loads(data)) for checked_at, data in rows]
