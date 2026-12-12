"""기존 Slack 검수표의 일정 근거 수집과 위치별 배포 일정 갱신."""

import argparse
from datetime import datetime, timezone
import hashlib
from itertools import groupby
import json
import logging
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from tracky.figma_client import FigmaClient, FigmaError
from tracky.figma_watch import connection, get_value, set_value
from tracky.slack_publisher import SlackClient, SlackError, message_content, schedule_receipt
from tracky.tracky_agreement import Statement, link_sources, schedules_for, stored_schedules


def keychain(service, account):
    try:
        result = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service,
                                 "-a", account, "-w"], capture_output=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode().strip() if result.returncode == 0 else None


def collection_token(config):
    if "figma_keychain_account" in config:
        return keychain("ENSAPIA Tracky Figma", config["figma_keychain_account"])
    return os.getenv("FIGMA_TOKEN") or keychain("ENSAPIA Tracky Figma", "tracky-comments")


def pages(client, method, params, field):
    cursor = ""
    seen = set()
    while True:
        data = client.call(method, {**params, "limit": 100, "cursor": cursor})
        yield from data[field]
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            return
        if cursor in seen:
            raise SlackError("Slack 페이지 커서가 반복됩니다.")
        seen.add(cursor)


def channel_messages(client, channel, workspace_url, thread_reader=None):
    messages = {}
    for msg in pages(client, "conversations.history", {"channel": channel}, "messages"):
        messages[msg["ts"]] = msg
        if msg.get("reply_count"):
            params = {"channel": channel, "ts": msg["ts"]}
            for reply in pages(thread_reader or client, "conversations.replies", params, "messages"):
                messages[reply["ts"]] = reply
    for ts, msg in messages.items():
        msg["permalink"] = f"{workspace_url.rstrip('/')}/archives/{channel}/p{ts.replace('.', '')}"
        if msg.get("thread_ts") and msg["thread_ts"] != ts:
            msg["permalink"] += f"?thread_ts={msg['thread_ts']}&cid={channel}"
    return list(messages.values())


class EvidenceTable:
    """PR #9의 실제 게시 영수증과 전송 완료된 검사 순번으로 한 표를 찾는다."""

    def __init__(self, settings, directory, team, *, follow_publisher=False):
        self.settings = settings
        self.team = team
        self.channel = settings["channel"]
        self.database = (directory / settings["publisher_db"]).resolve()
        suffix = f".{self.channel}.slack.sqlite3"
        if not self.database.name.endswith(suffix):
            raise ValueError("채널 ID와 게시 DB 파일명이 다릅니다.")
        self.report_db = self.database.with_name(self.database.name[:-len(suffix)] + ".sqlite3")
        self.ts = settings.get("message_ts")
        if follow_publisher:
            if self.database.parent != directory.resolve() or self.report_db.resolve().parent != directory.resolve():
                raise ValueError("운영 검수 DB는 상태 디렉터리 안에 있어야 합니다.")
            return
        if not self.database.is_file() or not self.report_db.is_file():
            raise ValueError("기존 검사 DB와 게시 DB가 필요합니다.")
        with connection(self.database) as db:
            self.ts = get_value(db, "ts")
            permalink = urlsplit(get_value(db, "permalink") or "")
            if (not self.ts or self.ts != settings["message_ts"]
                    or permalink.path != f"/archives/{self.channel}/p{self.ts.replace('.', '')}"):
                raise ValueError("기존 Slack 게시 영수증을 확인할 수 없습니다.")
            self.report(db)

    @property
    def key(self):
        return self.team, self.channel, self.ts

    def report(self, db):
        sequence = get_value(db, "sequence")
        with connection(self.report_db) as reports:
            row = reports.execute("SELECT handoff FROM reports WHERE id=?", (sequence,)).fetchone()
        if not row:
            raise ValueError("게시한 검사 기록이 없습니다.")
        report = json.loads(row[0])
        if (report["file_key"], report["release_id"], report["item"]["id"], report["channel_id"]) != (
                self.settings["file"], self.settings["release"], self.settings["item"], self.channel):
            raise ValueError("검사 기록의 파일·배포·상품·채널이 설정과 다릅니다.")
        return report

    def read(self):
        with connection(self.database) as db:
            db.execute("BEGIN")
            data = get_value(db, "evidence") or {}
            return self.report(db), [Statement(**s) for s in data.get("records", [])], data.get(
                "unavailable", ["초기 수집 대기"])

    def collect(self, slack, figma, workspace_url, thread_reader=None):
        with connection(self.database) as db:
            revision = get_value(db, "evidence_revision") or 0
            report = self.report(db)
        failures, channels, comments = {}, {}, []
        try:
            comments = figma.get(figma.file_path + "/comments")["comments"]
        except (FigmaError, ValueError, KeyError, OSError) as exc:
            failures["figma"] = str(exc)
        for channel in self.settings["sources"]:
            try:
                channels[channel] = channel_messages(slack, channel, workspace_url, thread_reader)
            except (SlackError, ValueError, KeyError, OSError) as exc:
                failures[channel] = str(exc)
        records = link_sources(report, self.settings, comments, channels)
        with connection(self.database, write=True) as db:
            if (get_value(db, "evidence_revision") or 0) != revision:
                return
            old = get_value(db, "evidence") or {}
            # 조회 실패 시 기존 근거는 보존한다. 공용 검수표에는 합의 확인 불가로 표시한다.
            kept = [s for s in old.get("records", []) if s["source"] in failures]
            data = {"records": [s.record() for s in records] + kept, "unavailable": list(failures)}
            if (get_value(db, "source_errors") or {}) != failures:
                set_value(db, "source_errors", failures)
            if data != old:
                set_value(db, "evidence", data)
            set_value(db, "evidence_revision", revision + 1)

    def publish_notes(self, client, bot_user):
        with connection(self.database, write=True) as db:
            data = get_value(db, "evidence")
            if not data:
                return False
            report = self.report(db)
            schedules = stored_schedules(report, data)
            receipt = schedule_receipt(get_value(db, "sequence"), schedules)
            if receipt == get_value(db, "agreement_schedules"):
                return False
            # 응답 유실 후 재시도도 같은 블록 표식으로 대조한다.
            claim = get_value(db, "claim")["marker"]
            digest = hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()[:20]
            marker = f"{claim}-{get_value(db, 'sequence')}-evidence-{digest}"
            ts = get_value(db, "ts")
            history = client.call("conversations.history", {"channel": self.channel, "oldest": ts,
                                  "latest": ts, "inclusive": "true", "limit": 1})
            msg = next((m for m in history["messages"] if m["ts"] == ts), {})
            first = next(iter(msg.get("blocks", [])), {}).get("block_id", "")
            if msg.get("user") != bot_user or not (first == claim or first.startswith(claim + "-")):
                raise SlackError("원래 봇과 검수표 표식을 확인할 수 없습니다.")
            if marker != first:
                content = message_content(report, marker, schedules)
                client.call("chat.update", {"channel": self.channel, "ts": ts, **content}, write=True)
            set_value(db, "agreement_schedules", receipt)
            set_value(db, "agreement_update_at", datetime.now(timezone.utc).isoformat())
            return marker != first


def start_socket(bot, tables, app_token, refresh):
    from slack_sdk import WebClient
    from slack_sdk.socket_mode import SocketModeClient
    from slack_sdk.socket_mode.response import SocketModeResponse

    sources = {(table.team, channel) for table in tables for channel in table.settings["sources"]}
    socket = SocketModeClient(app_token=app_token, web_client=WebClient(token=bot.token))

    def receive(client, request):
        client.send_socket_mode_response(SocketModeResponse(envelope_id=request.envelope_id))
        if request.type == "events_api":
            event = request.payload.get("event", {})
            if event.get("type") == "message" and (request.payload.get("team_id"), event.get("channel")) in sources:
                refresh()

    socket.socket_mode_request_listeners.append(receive)
    socket.connect()
    return socket


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--once", action="store_true", help="한 번 수집하고 종료")
    parser.add_argument("--replay", action="store_true", help="저장된 근거만 시간순으로 로컬 재생")
    parser.add_argument("--apply", action="store_true", help="기존 검수표 특이사항 갱신")
    parser.add_argument("--follow-publisher", action="store_true", help="운영 게시 DB에 새 승인의 영수증이 생기면 추적")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    tables = [EvidenceTable(s, args.config.parent, config["team"], follow_publisher=args.follow_publisher) for s in config["tables"]]
    if len({t.key for t in tables}) != len(tables):
        parser.error("검수표 설정이 중복되었습니다.")
    if args.replay:
        if args.apply:
            parser.error("로컬 재생과 Slack 갱신은 동시에 사용할 수 없습니다.")
        for table in tables:
            report, records, failed = table.read()
            timeline = sorted(records, key=lambda s: (s.at, s.source, s.id))
            history = []
            print(report["release_id"], report["item"]["id"], "읽기 실패", failed)
            for key, utterance in groupby(timeline, key=lambda s: (s.at, s.source, s.id)):
                history.extend(utterance)
                print(key[0], schedules_for(report, history, failed))
        return
    if not os.getenv("SLACK_BOT_TOKEN") or not (args.once or os.getenv("SLACK_APP_TOKEN")):
        parser.error("SLACK_BOT_TOKEN이 필요하며 Socket Mode 실행 시 SLACK_APP_TOKEN도 필요합니다.")
    bot = SlackClient(os.environ["SLACK_BOT_TOKEN"])
    identity = bot.call("auth.test", {}, write=True)
    if not identity.get("bot_id") or identity["team_id"] != config["team"]:
        parser.error("Tracky 봇과 워크스페이스를 확인하세요.")
    token = collection_token(config)
    thread_token = os.getenv("TRACKY_SLACK_HISTORY_TOKEN")
    reader = SlackClient(thread_token) if thread_token else None
    if reader and reader.call("auth.test", {}, write=True)["team_id"] != config["team"]:
        parser.error("스레드 조회 계정의 워크스페이스가 다릅니다.")

    def poll():
        for table in tables:
            if args.follow_publisher:
                with connection(table.database) as db:
                    published = get_value(db, "sequence") or 0
                    if not get_value(db, "ts") or published <= (get_value(db, "deployment_floor") or 0):
                        continue
            figma = FigmaClient(table.settings["file"], token or "")
            table.collect(bot, figma, identity["url"], reader)
            updated = args.apply and table.publish_notes(bot, identity["user_id"])
            with connection(table.database, write=True) as db:
                if get_value(db, "evidence_error"):
                    set_value(db, "evidence_error", None)
            report, records, failed = table.read()
            print(report["release_id"], schedules_for(report, records, failed),
                  "읽기 실패", failed, "표 갱신", bool(updated), flush=True)

    if args.once:
        poll()
        return
    refresh = threading.Event()
    socket = start_socket(bot, tables, os.environ["SLACK_APP_TOKEN"], refresh.set)
    try:
        while True:
            refresh.clear()
            try:
                poll()
            except (SlackError, FigmaError, sqlite3.Error, OSError, ValueError) as exc:
                logging.warning("근거 수집·전달 재시도 · %s", type(exc).__name__)
                if len(tables) == 1:
                    with connection(tables[0].database, write=True) as db:
                        set_value(db, "evidence_error", str(exc))
                # 새 메시지가 도착해도 API가 요청한 재시도 대기는 지킨다.
                time.sleep(max(1, getattr(exc, "retry_after", 0)))
            refresh.wait(max(5, config.get("poll_seconds", 60)))
    except KeyboardInterrupt:
        pass
    finally:
        socket.close()


if __name__ == "__main__":
    main()
