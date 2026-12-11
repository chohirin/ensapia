"""Figma/Slack API 경계와 PR #9 게시 DB를 포함한 근거 조회 회귀 검사."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from figma_watch import connection, set_value
from slack_publisher import SlackError
from tracky_agreement import identifies, link_sources, notes_for
from tracky_evidence import EvidenceTable, channel_messages, visible_records
from tracky_modal import EvidenceModal, start_socket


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
        notes = notes_for(self.report, records[:-1], [])
        self.assertEqual(notes, ["상점 목록 · 이번 배포 확정", "상점 상세 · 일정 상충, 담당자 확인 필요"])
        self.assertEqual(notes_for(self.report, records, [])[-1], "상점 상세 · 다음 배포 확정")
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

    def test_write_read_separation_acl_and_redaction(self):
        records = self.records()
        with connection(self.table.database, write=True) as db:
            set_value(db, "evidence", {"records": [s.record() for s in records], "unavailable": []})
        slack = MagicMock()
        slack.call.return_value = {"members": ["full"]}
        by_id = {c["id"]: c for c in self.comments}
        def oauth(team, user, key):
            return by_id if user == "full" else {}
        ui = EvidenceModal([self.table], slack, oauth)
        def answer(slot, user):
            body = {"team": {"id": "T"}, "user": {"id": user}, "view": {
                "private_metadata": json.dumps(["T", "CDEV", self.table.ts, user]), "state": {"values": {
                    "location": {"slot": {"selected_option": {"value": slot}}},
                    "question": {"ask": {"value": "왜 일정 상충인가요?"}}}}}}
            return json.dumps(ui.answer(body), ensure_ascii=False)
        full, limited = answer("shop-detail", "full"), answer("shop-detail", "limited")
        self.assertIn("다르게 전달", full)
        for secret in ["디자인design", self.comments[1]["message"], "www.figma.com", "10:00:02"]:
            self.assertIn(secret, full)
            self.assertNotIn(secret, limited)
        self.assertIn("열람 가능한 근거만으로", limited)
        self.assertIn("다음 배포", limited)
        self.assertNotIn(self.channels["CP"][0]["permalink"], answer("shop-list", "limited"))
        self.assertIn(self.channels["CP"][0]["permalink"], answer("shop-list", "full"))
        self.assertTrue(all(call.args[0] == "conversations.members" for call in slack.call.call_args_list))

    def test_closed_on_source_or_membership_failure(self):
        records = self.records()
        slack = MagicMock()
        slack.call.side_effect = SlackError("권한 없음")
        result = visible_records(self.table, "user", "shop-list", records, ["figma"], slack, None)
        self.assertEqual(result, [])
        self.assertTrue(all("합의 확인 불가" in note for note in notes_for(self.report, records, ["CP"])))

    def test_shortcut_context_and_same_message_after_lost_ack(self):
        slack = MagicMock()
        ui = EvidenceModal([self.table], slack)
        def open_for(team, ts):
            ui.open({"team": {"id": team}, "channel": {"id": "CDEV"}, "message": {"ts": ts},
                     "user": {"id": "U"}, "trigger_id": "trigger"})
            return slack.call.call_args.args[1]["view"]
        self.assertIn("submit", open_for("T", self.table.ts))
        self.assertNotIn("submit", open_for("T", "other"))
        self.assertNotIn("submit", open_for("other", self.table.ts))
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

    def test_socket_shortcut_and_private_submission_ack(self):
        bot = MagicMock()
        bot.token = "test"
        with patch("slack_sdk.socket_mode.SocketModeClient") as factory:
            socket = factory.return_value
            socket.socket_mode_request_listeners = []
            start_socket(bot, [self.table], "test-app")
            socket.connect.assert_called_once()
            receive, = socket.socket_mode_request_listeners
            request = MagicMock(type="interactive", envelope_id="envelope")
            request.payload = {"type": "message_action", "callback_id": "tracky_evidence",
                               "team": {"id": "T"}, "channel": {"id": "CDEV"},
                               "message": {"ts": self.table.ts}, "user": {"id": "U"}, "trigger_id": "trigger"}
            receive(socket, request)
            view = bot.call.call_args.args[1]["view"]
            self.assertEqual(bot.call.call_args.args[0], "views.open")
            self.assertIsNone(socket.send_socket_mode_response.call_args.args[0].payload)
            request.payload = {"type": "view_submission", "team": {"id": "T"}, "user": {"id": "U"},
                               "view": {**view, "id": "V", "state": {"values": {
                                   "location": {"slot": {"selected_option": {"value": "shop-detail"}}},
                                   "question": {"ask": {"value": "왜 일정 상충인가요?"}}}}}}
            receive(socket, request)
            self.assertEqual(socket.send_socket_mode_response.call_args.args[0].payload["response_action"], "update")
            self.assertEqual([c.args[0] for c in bot.call.call_args_list], ["views.open", "views.update"])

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
        self.assertTrue(any(s.source == "CP" for s in saved))
        failed.clear()
        self.table.collect(slack, figma, "https://test.slack.com/")
        self.assertEqual(self.table.read()[0], self.report)
        self.assertFalse(self.table.read()[2])

    def test_two_registered_tables_and_workspace_scoped_oauth(self):
        import shutil
        other_dir = self.directory / "other"
        other_dir.mkdir()
        for p in self.directory.glob("*.sqlite3"):
            shutil.copy(p, other_dir / p.name)
        other_settings = {**self.settings, "message_ts": "102.123", "release": "release-two"}
        with connection(other_dir / other_settings["publisher_db"], write=True) as db:
            set_value(db, "ts", "102.123")
            set_value(db, "permalink", "https://test.slack.com/archives/CDEV/p102123")
        with connection(other_dir / "watch.sqlite3", write=True) as db:
            db.execute("update reports set handoff=?", (json.dumps({**self.report, "release_id": "release-two"}),))
        other = EvidenceTable(other_settings, other_dir, "T")
        slack = MagicMock()
        ui = EvidenceModal([other, self.table], slack)
        for tab in [other, self.table]:
            ui.open({"team": {"id": "T"}, "channel": {"id": "CDEV"}, "message": {"ts": tab.ts},
                     "user": {"id": "U"}, "trigger_id": "trigger"})
            view = slack.call.call_args.args[1]["view"]
            self.assertIn(tab.settings["release"], view["blocks"][0]["text"]["text"])
            self.assertEqual(json.loads(view["private_metadata"]), [*tab.key, "U"])

    def test_ambiguous_or_late_schedule(self):
        self.channels["CP"][0]["text"] = "day-hat hat 상점 목록 다음 배포는 미확정입니다."
        self.assertFalse(any(s.source == "CP" for s in self.records()))
        parent, correction = self.channels["CH"]
        latest = {**correction, "ts": "1796998199.100001", "text": "정정합니다. 상세는 이번 배포입니다."}
        self.channels["CH"] = [latest, correction, parent]
        # 실제 마지막 정정은 Figma 확답과 다시 상충한다.
        self.assertIn("일정 상충", notes_for(self.report, self.records(), [])[-1])
