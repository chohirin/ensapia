"""Figma/Slack API 경계와 PR #9 게시 DB를 포함한 배포 일정 회귀 검사."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

from tracky.figma_watch import connection, set_value
from tracky.slack_publisher import SlackError, message_content
from tracky.tracky_agreement import conclusion, identifies, link_sources, schedules_for
from tracky_evidence import EvidenceTable, channel_messages, start_socket


def comment(cid, text, user, parent="", node="card"):
    return {"id": cid, "parent_id": parent, "created_at": f"2026-12-11T01:00:0{cid}Z",
            "user": {"id": user, "handle": "디자인" + user}, "message": text, "client_meta": {"node_id": node}}


def message(ts, user, text, **fields):
    return {"ts": ts, "text": text, "user": user, "permalink": "https://test.slack.com/" + ts, **fields}


class AgreementTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.settings = {"team": "T", "channel": "CDEV", "message_ts": "101.123",
                         "publisher_db": "watch.CDEV.slack.sqlite3", "file": "file", "release": "day-hat",
                         "item": "hat", "figma_nodes": ["card"], "sources": {"CP": "private", "CH": "public"},
                         "owners": {"shop-list": {"slack": "list"}, "shop-detail": {"figma": "design",
                                    "slack": "detail"}}}
        self.report = {"release_id": "day-hat", "channel_id": "CDEV", "file_key": "file",
                       "item": {"name": "모자", "id": "hat"}, "approved": {"node_id": "thumb",
                       "url": "https://www.figma.com/file/file", "label": "v3"}, "checked_at": "검사시각",
                       "change_summary": "보라 → 주황", "total": 2, "counts": {"match": 0, "mismatch": 2,
                       "review": 0}, "rows": [dict(slot=slot, label=label, owner="운영자", status="mismatch",
                       reason="이전 승인본과 일치합니다.", evidence_url="https://example.com/sample") for
                       slot, label in [("shop-list", "상점 목록"), ("shop-detail", "상점 상세")]]}
        self.comments = [comment("1", "이번 배포는 목록부터 적용하고, 상세는 다음 배포로 미루면 어떨까요?", "writer"),
                         comment("2", "상세 담당입니다. 상세는 다음 배포로 확정합니다.", "design", "1")]
        self.channels = {"CP": [message("1796997980.000001", "list", "day-hat의 hat 상점 목록은 이번 배포로 확정합니다.")],
                         "CH": [message("1796998075.000001", "detail", "상점 상세도 이번 배포로 전달합니다. "
                                        "<https://www.figma.com/design/file/name?node-id=card#1|댓글>"),
                                message("1796998139.000002", "detail", "인계를 정정합니다. 상세는 다음 배포입니다.",
                                        thread_ts="1796998075.000001")]}
        with connection(self.directory / "watch.sqlite3", write=True) as db:
            db.execute("CREATE TABLE reports(id INTEGER PRIMARY KEY, handoff TEXT)")
            db.execute("INSERT INTO reports VALUES(1,?)", (json.dumps(self.report),))
        with connection(self.directory / self.settings["publisher_db"], write=True) as db:
            db.execute("CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT)")
            for k, v in {"ts": "101.123", "sequence": 1, "claim": {"marker": "inspection-marker"},
                         "permalink": "https://test.slack.com/archives/CDEV/p101123"}.items():
                set_value(db, k, v)
        self.table = EvidenceTable(self.settings, self.directory, "T")

    def records(self):
        return link_sources(self.report, self.settings, self.comments, self.channels)

    def test_timeline_and_correction(self):
        records = self.records()
        notes = schedules_for(self.report, records[:-1], [])
        self.assertEqual(notes, {"shop-list": "이번 배포 확정", "shop-detail": "일정 상충, 담당자 확인 필요"})
        self.assertEqual(schedules_for(self.report, records, [])["shop-detail"], "다음 배포 확정 (이번 배포에서 정정)")
        self.assertEqual(records[-1].corrects, self.channels["CH"][0]["ts"])
        self.channels["CH"].reverse()
        self.assertEqual(self.records(), records)

    def test_exact_links_fallback_and_owner(self):
        self.assertFalse(identifies("day-hat", self.report))
        self.assertFalse(identifies("hat", self.report))
        self.assertFalse(identifies("other-day-hat hat", self.report))
        self.assertTrue(identifies("day-hat 모자", self.report))
        self.channels["CH"][0]["text"] = "day-hat hat 상세 이번 배포 전달 https://www.figma.com/file/other#1"
        self.assertFalse(any(s.source == "CH" for s in self.records()))
        self.channels["CP"][0]["user"] = "visitor"
        self.assertEqual(next(s.kind for s in self.records() if s.source == "CP"), "제안")

    def test_unthreaded_correction_requires_explicit_target(self):
        parent, correction = self.channels["CH"]
        del correction["thread_ts"]
        self.assertFalse(any(s.corrects for s in self.records()))
        self.settings["correction_parents"] = {"CH": {correction["ts"]: parent["ts"]}}
        self.assertEqual(self.records()[-1].corrects, parent["ts"])
        correction["user"] = "visitor"
        self.assertFalse(any(s.corrects for s in self.records()))

    def test_pagination_and_thread_collection(self):
        fake = MagicMock()
        parent, reply = self.channels["CH"]
        fake.call.side_effect = [{"messages": [{**parent, "reply_count": 1}],
                                  "response_metadata": {"next_cursor": "next"}},
                                 {"messages": [parent, reply]}, {"messages": [reply]}]
        result = channel_messages(fake, "CH", "https://test.slack.com/")
        self.assertEqual(len(result), 2)
        self.assertIn("thread_ts=", result[-1]["permalink"])
        self.assertEqual(fake.call.call_args_list[-1].args[1]["cursor"], "next")

    def test_existing_report_receipt_is_required(self):
        from review_server import resume_report
        watch = MagicMock(database=self.table.report_db, channel_id="CDEV")
        watch.results_after.return_value = [dict(self.report, sequence=1)]
        resume_report(watch, self.table.ts)
        with self.assertRaises(ValueError):
            resume_report(watch, "102.000001")

    def test_schedule_cells_and_same_message_after_lost_ack(self):
        slack = MagicMock()
        with connection(self.table.database, write=True) as db:
            set_value(db, "evidence", {"records": [s.record() for s in self.records()], "unavailable": []})
        msg = {"ts": self.table.ts, "user": "BOT", "blocks": [{"block_id": "inspection-marker-1"}]}
        calls = []
        def call(method, params, **kwargs):
            calls.append(method)
            if method == "conversations.history":
                return {"messages": [msg]}
            self.assertEqual(method, "chat.update")
            self.assertEqual(params["ts"], self.table.ts)
            msg.update(params)
            raise SlackError("응답 유실")
        slack.call.side_effect = call
        with self.assertRaises(SlackError):
            self.table.publish_notes(slack, "BOT")
        again = EvidenceTable(self.settings, self.directory, "T")
        self.assertFalse(again.publish_notes(slack, "BOT"))
        self.assertFalse(again.publish_notes(slack, "BOT"))
        self.assertEqual(calls.count("chat.update"), 1)
        self.assertIn("반영 완료 0/2", msg["text"])
        self.assertEqual(self.table.read()[0], self.report)

        rows = next(b["rows"] for b in msg["blocks"] if b["type"] == "table")
        self.assertEqual([c["text"] for c in rows[0]], ["위치", "담당자", "이미지 반영", "관측 근거·일정"])
        self.assertEqual(rows[2][2]["text"], "미반영")
        parts = rows[2][3]["elements"][0]["elements"]
        self.assertEqual("".join(p["text"] for p in parts),
                         "관측  이전 승인본과 일치합니다.\n일정  다음 배포 확정 (이번 배포에서 정정)")
        self.assertEqual(parts[0]["url"], self.report["rows"][1]["evidence_url"])
        for record in self.records():
            self.assertNotIn(record.text, json.dumps(msg, ensure_ascii=False))
            self.assertNotIn(record.url, json.dumps(msg, ensure_ascii=False))

    def test_older_layout_is_updated_even_with_unchanged_schedule(self):
        with connection(self.table.database, write=True) as db:
            set_value(db, "evidence", {"records": [], "unavailable": ["figma"]})
            set_value(db, "agreement_schedules", {r["slot"]: "합의 확인 불가" for r in self.report["rows"]})
        slack = MagicMock()
        slack.call.return_value = {"messages": [{"ts": self.table.ts, "user": "BOT",
                                   "blocks": [{"block_id": "inspection-marker-1"}]}]}
        self.assertTrue(self.table.publish_notes(slack, "BOT"))
        self.assertFalse(self.table.publish_notes(slack, "BOT"))
        self.assertEqual([c.args[0] for c in slack.call.call_args_list], ["conversations.history", "chat.update"])

    def test_correction_uses_last_effective_handoff_for_the_same_slot(self):
        handoff, correction = [s for s in self.records() if s.source == "CH" and s.slot == "shop-detail"]
        reverse = replace(correction, id="later", at="2027-01-01", schedule="이번 배포", corrects=correction.id)
        final = replace(correction, id="latest", at="2027-01-02", corrects=handoff.id)
        self.assertEqual(conclusion([reverse, handoff, correction]), "이번 배포 확정 (다음 배포에서 정정)")
        self.assertEqual(conclusion([final, reverse, handoff, correction]), "다음 배포 확정 (이번 배포에서 정정)")
        self.assertEqual(conclusion([handoff]), "이번 배포 인계")
        self.assertEqual(conclusion([replace(correction, corrects=""), handoff]), "일정 상충, 담당자 확인 필요")

    def test_observation_versions_and_uncertain_results(self):
        report = {**self.report, "previous": {"label": "승인/v2"},
                  "approved": {**self.report["approved"], "description": "몸통 색을 진보라 #3B2E6E에서 주황 #FF5A36으로 변경"}}
        row = report["rows"][0]
        for status, reason, expected in [
            ("mismatch", "실제 썸네일의 픽셀이 이전 승인본과만 일치합니다.", "진보라 v2 썸네일이 남아 있음"),
            ("match", "실제 썸네일의 픽셀이 현재 승인본과 일치합니다.", "주황 v3 승인 썸네일이 보임"),
            ("partial", "일부 칸만 반영됐습니다.", "일부 칸만 반영됐습니다."),
            ("review", "관측 이미지를 읽을 수 없습니다.", "관측 이미지를 읽을 수 없습니다."),
        ]:
            with self.subTest(status=status):
                report["rows"] = [dict(row, status=status, reason=reason)]
                msg = message_content(report, "id")
                self.assertIn("관측  " + expected + "\n일정  합의 확인 불가", msg["text"])

    def test_socket_receives_source_messages_without_writing(self):
        bot, refresh = MagicMock(), MagicMock()
        with patch("slack_sdk.socket_mode.SocketModeClient") as factory:
            socket = factory.return_value
            socket.socket_mode_request_listeners = []
            start_socket(bot, [self.table], "test-app", refresh)
            receive, = socket.socket_mode_request_listeners
            for team, channel, kind in [("T", "CP", "message"), ("T", "CH", "message"),
                                        ("T", "CDEV", "message"), ("other", "CP", "message"),
                                        ("T", "CP", "reaction_added")]:
                request = MagicMock(type="events_api", envelope_id="example")
                request.payload = {"team_id": team, "event": {"type": kind, "channel": channel}}
                receive(socket, request)
            self.assertEqual(socket.send_socket_mode_response.call_count, 5)
            self.assertEqual(refresh.call_count, 2)
            bot.call.assert_not_called()

    def test_collection_failure_and_recovery_preserves_evidence_and_inspection(self):
        slack, figma = MagicMock(), MagicMock()
        failed = set()
        def fetch(method, params):
            self.assertEqual(method, "conversations.history")
            if params["channel"] in failed:
                raise SlackError("not_in_channel")
            return {"messages": self.channels[params["channel"]]}
        slack.call.side_effect = fetch
        figma.get.return_value = {"comments": self.comments}
        self.table.collect(slack, figma, "https://test.slack.com/")
        _, saved, failures = self.table.read()
        self.assertFalse(failures)
        self.assertEqual(saved[-1].kind, "정정")
        failed.add("CP")
        self.table.collect(slack, figma, "https://test.slack.com/")
        report, saved, failures = self.table.read()
        self.assertEqual(failures, ["CP"])
        self.assertEqual(set(schedules_for(report, saved, failures).values()), {"합의 확인 불가"})
        self.assertTrue(any(s.source == "CP" for s in saved))
        failed.clear()
        self.table.collect(slack, figma, "https://test.slack.com/")
        self.assertEqual(self.table.read()[0], self.report)
        self.assertFalse(self.table.read()[2])

    def test_ambiguous_or_late_schedule(self):
        self.channels["CP"][0]["text"] = "day-hat hat 상점 목록 다음 배포는 미확정입니다."
        self.assertFalse(any(s.source == "CP" for s in self.records()))
        parent, correction = self.channels["CH"]
        latest = {**correction, "ts": "1796998199.100001", "text": "정정합니다. 상세는 이번 배포입니다."}
        self.channels["CH"] = [latest, correction, parent]
        # 실제 마지막 정정은 Figma 확답과 다시 상충한다.
        self.assertIn("일정 상충", schedules_for(self.report, self.records(), [])["shop-detail"])
