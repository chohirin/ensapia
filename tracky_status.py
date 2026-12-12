"""Read the deployed inspection and Slack receipts over SSH."""

import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tracky.figma_watch import connection, get_value, set_value
from tracky.review_ui import status_labels


def record_issue(database, stage, reason=None):
    key = "issue_" + stage
    with connection(database, write=True) as db:
        if (get_value(db, key) or {}).get("reason") != reason:
            value = {"at": datetime.now(timezone.utc).isoformat(), "reason": reason} if reason else None
            set_value(db, key, value)


def kst(stamp):
    return datetime.fromisoformat(stamp).astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S KST")


def read_status(directory):
    directory = directory.resolve()
    table, = json.loads((directory / "tracky.json").read_text())["tables"]
    slack = (directory / table["publisher_db"]).resolve()
    suffix = "." + table["channel"] + ".slack.sqlite3"
    if slack.parent != directory or not slack.name.endswith(suffix):
        raise ValueError("기존 검수표의 저장소 경로를 확인하세요")
    reports = slack.with_name(slack.name[:-len(suffix)] + ".sqlite3")
    with closing(sqlite3.connect(reports.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS slack", (slack.as_uri() + "?mode=ro",))
        db.execute("BEGIN")
        sequence, raw = db.execute("SELECT id,handoff FROM reports ORDER BY id DESC LIMIT 1").fetchone() or (0, "{}")
        report = json.loads(raw)
        issues = [(k[6:], json.loads(v)) for k, v in db.execute(
            "SELECT key,value FROM main.state WHERE key GLOB 'issue_*' AND value != 'null' ORDER BY key")]
        receipts = {k: json.loads(v) for k, v in db.execute(
            "SELECT key,value FROM slack.state WHERE key IN "
            "('ts','sequence','delivery','error','evidence','evidence_error','source_errors','agreement_update_at','deployment_floor')")}
    if "deployment_floor" not in receipts and receipts.get("ts") != table.get("message_ts"):
        raise ValueError("원본 Slack 메시지의 영수증을 확인하세요")
    item = report.get("item", {}).get("name") or table["item"]
    manifest = directory / "Exports/shop/manifest.json"
    lines = []
    floor = receipts.get("deployment_floor")
    if floor is not None and sequence <= floor:
        lines.append(f"{item} | 새 Figma 검수 승인 대기 · 이전 검사 {sequence}건")
    if not manifest.is_file() and not report.get("waiting_for_unity"):
        lines.append(f"{item} | 입력 대기 · Unity 저장본 수신 전 | Slack 전송 대상 없음")
    elif manifest.is_file():
        received = json.loads(manifest.read_text())["exported_at"]
        if (report.get("unity") or {}).get("exported_at") != received:
            lines.append(f"[{kst(received)}] {item} | Unity 저장본 수신 · 검수 대기 | Slack 전송 대기")
    if report:
        receipt = receipts.get("delivery") or {}
        action = receipt.get("action") if receipt.get("sequence") == sequence else None
        outcomes = {"posted": "Slack 신규 게시", "updated": "기존 Slack 표 갱신", "skipped": "Slack 알림 생략",
                    "awaiting_approval": "새 승인에서 Slack 표 게시 대기"}
        slack_state = outcomes.get(action, "Slack 전송 확인됨" if receipts.get("sequence") == sequence else "Slack 전송 대기")
        if action == "skipped":
            result = "검수 완료 · 변동 없음 · 이상 없음"
        else:
            rows = ", ".join(f"{r['label']} {status_labels[r['status']]}" for r in report["rows"])
            prefix = "Unity 저장본 대기" if report.get("waiting_for_unity") else (
                "검수 완료" if report.get("unity") else "이관한 검수 기록")
            result = f"{prefix} · {rows}"
        lines.append(f"[{kst(report['checked_at'])}] {item} | {result} | {slack_state}")
        approved = report.get("approved") or {}
        if approved.get("input_error"):
            lines.append(f"{item} | 승인 이미지 조회 실패 · {approved['input_error']}")
        surfaces = (report.get("unity") or {}).get("surfaces", {})
        for row in report["rows"]:
            failed = surfaces.get(row["slot"], {}).get("error")
            if failed:
                lines.append(f"{item} | {row['label']} Unity 내보내기 실패 · {failed}")
            elif row["status"] in ("review", "pending"):
                lines.append(f"{item} | {row['label']} 판정 확인 필요 · {row['reason']}")
    for stage, failure in issues:
        lines.append(f"[{kst(failure['at'])}] {item} | {stage} 실패 · {failure['reason']}")
    if receipts.get("agreement_update_at"):
        lines.append(f"[{kst(receipts['agreement_update_at'])}] {item} | 기존 Slack 표 일정 갱신 확인")
    for key, stage in (("error", "Slack 전달 확인"), ("evidence_error", "합의 수집·표 갱신")):
        if receipts.get(key) and not (key == "evidence_error" and floor is not None and sequence <= floor):
            lines.append(f"{item} | {stage} 실패 · {receipts[key]}")
    unavailable = (receipts.get("evidence") or {}).get("unavailable", [])
    for source in unavailable:
        reason = (receipts.get("source_errors") or {}).get(source, "출처를 읽을 수 없습니다")
        lines.append(f"{item} | 합의 수집 실패 · {source} · {reason}")
    return lines


if __name__ == "__main__":
    try:
        print("\n".join(read_status(Path(sys.argv[1]).resolve())))
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError) as exc:
        sys.exit(f"상태 조회 실패 · {exc}")
