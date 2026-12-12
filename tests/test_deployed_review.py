import base64
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tracky.deployed_exports import OldExport, RemoteExports, validate
from deployed_review import TeamHandler
from tracky.figma_client import FigmaClient
from tracky.figma_watch import ApprovalWatch, connection, set_value
from tracky.review_inspection import mock_dir
from tracky.slack_publisher import SlackClient, SlackPublisher
from tests.test_slack_publisher import SlackTransport
from tests.test_unity_watch import FakeUnity, TwoVersions, hat
from tracky_status import read_status, record_issue
from tracky.tracky_env import load_env
from unity_transfer import pack, upload


class RemoteExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.unity = FakeUnity(self.project)
        self.unity.export(list=hat(3), detail=hat(2))
        path = self.unity.folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["exported_at"] = "2020-01-02T00:00:00+00:00"
        path.write_text(json.dumps(manifest))

    def payload(self):
        return pack(self.unity.folder, "moonlight-hat")

    def test_two_images_are_from_one_save(self):
        manifest, blobs = validate(self.payload(), "moonlight-hat")
        rows = {s["slot"]: s for s in manifest["items"][0]["surfaces"]}
        self.assertEqual(blobs[rows["shop-list"]["image"]], hat(3))
        self.assertEqual(blobs[rows["shop-detail"]["image"]], hat(2))

    def test_same_save_can_gain_a_catalog_without_changing_images(self):
        from notice_agent import read_game
        state = self.project / "remote"
        inbox = RemoteExports(state, Mock(change={"item": {"id": "moonlight-hat"}}))
        legacy = self.payload()
        path = self.unity.folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["items"][0].update(name="달빛 모자", rarity="슈퍼레어", price=480)
        manifest["items"].append(dict(item_id="sky-glasses", name="하늘 안경", rarity="노멀", price=80))
        path.write_text(json.dumps(manifest))
        with patch.object(RemoteExports, "apply"):
            inbox.accept(legacy)
            inbox.accept(self.payload())
            inbox.accept(legacy)
            game, _ = read_game(state)
            self.assertEqual(game["하늘안경"]["price"], 80)
            self.assertEqual(len(list((inbox.manifest.parent / "images").glob("*.png"))), 2)

    def test_partial_or_changed_export_is_not_sent(self):
        (self.unity.folder / "images/moonlight-hat-shop-detail.png").write_bytes(hat(3))
        with self.assertRaises(ValueError):
            self.payload()

    def test_invalid_bundle_cannot_replace_a_verified_pair(self):
        bundle = json.loads(self.payload())
        bundle["images"]["shop-detail"] = bundle["images"]["shop-list"]
        with self.assertRaises(ValueError):
            validate(json.dumps(bundle), "moonlight-hat")
        bundle = json.loads(self.payload())
        bundle["manifest"]["items"][0]["surfaces"].pop()
        with self.assertRaises(ValueError):
            validate(json.dumps(bundle), "moonlight-hat")

    def test_insecure_remote_origin_rejected_before_upload(self):
        with self.assertRaises(ValueError):
            upload("http://review.example", "test", self.payload())

    def test_retry_and_stale_save_survive_reopening_the_inbox(self):
        watch = Mock(change={"item": {"id": "moonlight-hat"}})
        state = self.project / "remote"
        first = self.payload()
        with patch.object(RemoteExports, "apply"):
            inbox = RemoteExports(state, watch)
            inbox.accept(first)
            committed = inbox.manifest.read_bytes()
            restarted = RemoteExports(state, watch)
            restarted.accept(first)
            self.assertEqual(restarted.manifest.read_bytes(), committed)
            stale = json.loads(first)
            stale["manifest"]["exported_at"] = "2020-01-01T00:00:00+00:00"
            with self.assertRaises(OldExport):
                restarted.accept(json.dumps(stale))
            self.assertEqual(restarted.manifest.read_bytes(), committed)

    def test_distinct_saves_are_inspected_and_only_a_healthy_repeat_is_silent(self):
        state = self.project / "remote"
        samples = shutil.copytree(mock_dir, state / "samples")
        client = FigmaClient("file", "test")
        client.read = TwoVersions().read
        watch = ApprovalWatch(client, "file", json.loads((samples / "change.json").read_text()),
                              state, samples, prefix="승인/", card_name="item:moonlight-hat",
                              layer_name="thumbnail", channel_id="CDEV")
        watch.poll()
        inbox = RemoteExports(state, watch)
        slack = SlackTransport()
        publisher = SlackPublisher(watch, SlackClient("test-only"), quiet_repeats=True)
        table = {"publisher_db": publisher.database.name, "channel": "CDEV", "message_ts": "100.001",
                 "item": "moonlight-hat"}
        (state / "tracky.json").write_text(json.dumps({"tables": [table]}))
        with patch("tracky.slack_publisher.urlopen", side_effect=slack), patch("tracky.slack_publisher.stored_schedules",
                return_value={"shop-list": "이번 배포 확정", "shop-detail": "다음 배포 확정"}):
            def save(day, detail):
                self.unity.export(list=hat(2), detail=hat(detail))
                bundle = json.loads(self.payload())
                bundle["manifest"]["exported_at"] = f"2020-01-{day:02d}T00:00:00+00:00"
                raw = json.dumps(bundle).encode()
                inbox.accept(raw)
                publisher.poll()
                return raw

            save(1, 2)
            second = save(2, 2)
            self.assertIn("검수 완료 · 변동 없음 · 이상 없음 | Slack 알림 생략", read_status(state)[0])
            self.assertEqual(publisher.status()["sequence"], 1)
            inbox.accept(second)
            publisher = SlackPublisher(watch, SlackClient("test-only"), quiet_repeats=True)
            publisher.poll()
            self.assertEqual(len(watch.results_after(0)), 2)
            self.assertEqual(slack.calls.count("chat.update"), 0)
            save(3, 1)
            self.assertIn("기존 Slack 표 갱신", read_status(state)[0])
            self.assertIn("미반영", read_status(state)[0])
            self.assertEqual(slack.calls.count("chat.update"), 1)
            record_issue(watch.database, "Unity 수신", "image hash mismatch")
            self.assertIn("Unity 수신 실패 · image hash mismatch", read_status(state)[-1])
            with connection(publisher.database, write=True) as db:
                set_value(db, "error", "chat.update · not_in_channel")
            self.assertIn("Slack 전달 확인 실패 · chat.update", read_status(state)[-1])
            inbox.manifest.unlink()
            self.assertIn("입력 대기", read_status(state)[0])

    def test_dotenv_keeps_platform_values_and_does_not_evaluate_shell(self):
        dotenv = self.project / ".env"
        dotenv.write_text("TRACKY_X=local\nTRACKY_Y=$literal\n")
        with patch.dict(os.environ, {"TRACKY_ENV_FILE": str(dotenv), "TRACKY_X": "platform"}, clear=True):
            load_env()
            self.assertEqual(os.environ["TRACKY_X"], "platform")
            self.assertEqual(os.environ["TRACKY_Y"], "$literal")


class TeamAccessTests(unittest.TestCase):
    def setUp(self):
        self.handler = object.__new__(TeamHandler)
        self.handler.server = Mock()
        self.handler.server.app.origin = "https://review.example"
        self.handler.server.app.passwords = {"viewer": "read", "operator": "write", "upload": "transfer"}
        self.handler.send_error = Mock()

    def request(self, path, username, password, origin):
        self.handler.path = path
        credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.handler.headers = {"Authorization": "Basic " + credentials, "Origin": origin}
        self.handler.do_POST()
        self.handler.send_error.assert_called_once_with(404 if path == "/review" else 403)
        self.handler.server.watch.recheck.assert_not_called()
        self.handler.server.app.exports.accept.assert_not_called()

    def test_viewer_cannot_trigger_reinspection(self):
        self.request("/review", "viewer", "read", self.handler.server.app.origin)

    def test_cross_origin_operator_request_is_rejected(self):
        self.request("/review", "operator", "write", "https://unrelated.example")

    def test_browser_operator_cannot_submit_unity_upload(self):
        self.request("/unity/export", "operator", "write", self.handler.server.app.origin)
