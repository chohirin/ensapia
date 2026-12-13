"""실제 승인 감시/검수/전달 저장소에 Figma와 Slack 응답 대역을 연결한다."""

import io
import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tracky.figma_client import FigmaClient
from tracky.figma_watch import ApprovalWatch
from tracky.review_inspection import mock_dir
from tracky.review_ui import render_watch
from tracky.slack_publisher import SlackClient, SlackError, SlackPublisher
from tests.test_figma_watch import FigmaTransport, approval, page


class SlackTransport:
    def __init__(self):
        self.message = None
        self.calls = []
        self.fail_post = None
        self.fail_permalink = False
        self.history = True

    def __call__(self, request, timeout):
        url = urlsplit(request.full_url)
        assert url.netloc == "slack.com" and url.scheme == "https"
        assert request.get_header("Authorization") == "Bearer test-only"
        method = url.path.rsplit("/", 1)[-1]
        params = json.loads(request.data) if request.data else {
            key: values[0] for key, values in parse_qs(url.query).items()}
        if method != "auth.test":
            assert params["channel"] == "CDEV"
        self.calls.append(method)
        result = {"ok": True}
        if method == "auth.test":
            result.update(user_id="U_BOT", bot_id="B_APP")
        elif method == "conversations.history":
            if not self.history:
                result.update(ok=False, error="not_in_channel")
            else:
                result["messages"] = [self.message] if self.message else []
        elif method == "chat.postMessage":
            if self.fail_post == "rejected":
                result.update(ok=False, error="missing_scope")
            else:
                self.message = dict(params, ts="100.001", user="U_BOT")
                if self.fail_post == "lost":
                    raise TimeoutError()
                result.update(channel="CDEV", ts="100.001")
        elif method == "chat.update":
            assert params["ts"] == self.message["ts"]
            self.message.update(params)
        elif method == "chat.getPermalink":
            if self.fail_permalink:
                raise TimeoutError()
            result["permalink"] = "https://example.slack.com/archives/CDEV/p100001"
        else:
            raise AssertionError(method)
        response = io.BytesIO(json.dumps(result).encode())
        response.headers = {"X-OAuth-Scopes": "chat:write,groups:history"}
        return response


class SlackDeliveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        samples = shutil.copytree(mock_dir, base / "samples")
        self.surfaces = json.loads((samples / "surfaces.json").read_text(encoding="utf-8"))["surfaces"]
        for surface in self.surfaces:
            shutil.copyfile(samples / "hat-v2.svg", samples / surface["observed_path"])
        self.figma = FigmaTransport()
        client = FigmaClient("file", "test")
        client.read = self.figma.read
        self.watch = ApprovalWatch(client, "file", json.loads((samples / "change.json").read_text()),
                                   base / "state", samples, prefix="승인/", card_name="item:moonlight-hat",
                                   layer_name="thumbnail", channel_id="CDEV")
        self.slack = SlackTransport()
        patcher = patch("tracky.slack_publisher.urlopen", side_effect=self.slack)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watch.poll()
        self.publisher = self.restart()

    def restart(self):
        return SlackPublisher(self.watch, SlackClient("test-only"))

    def approve(self):
        self.figma.versions.insert(0, approval(3))
        self.watch.poll()

    def test_approval_posts_table_once_and_recheck_updates_same_message(self):
        self.figma.live_pages.append(page(3))
        self.figma.revision += 1
        self.watch.poll()
        self.publisher.poll()
        self.assertIn("v3 · 승인 대기", render_watch(self.watch))
        total = len(self.surfaces)
        self.assertIn(f"관측 이미지 일치 {total}/{total}", render_watch(self.watch))
        self.assertNotIn("chat.postMessage", self.slack.calls)
        self.approve()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: self.restart().poll(), range(2)))
        self.assertEqual(self.slack.calls.count("chat.postMessage"), 1)
        rows = next(b["rows"] for b in self.slack.message["blocks"] if b["type"] == "table")
        self.assertEqual([("".join(e["text"] for e in r[0]["elements"][0]["elements"]), r[2]["text"])
                          for r in rows[1:]],
                         [(f"[{surface['label']}] 달빛 모자", "❌ 미반영") for surface in self.surfaces])
        self.assertIn(f"반영 완료 0/{total}", self.slack.message["text"])
        self.assertIn("version-id=3", self.slack.message["text"])
        self.watch.poll()
        self.restart().poll()
        self.assertEqual(self.slack.calls.count("chat.update"), 0)
        for surface in self.surfaces:
            shutil.copyfile(self.watch.mock_dir / "cases/unrelated.svg",
                            self.watch.mock_dir / surface["observed_path"])
        self.watch.recheck()
        self.publisher.poll()
        self.assertEqual(self.slack.calls.count("chat.postMessage"), 1)
        self.assertEqual(self.slack.calls.count("chat.update"), 1)
        self.assertIn(f"반영 완료 {total}/{total}", self.slack.message["text"])
        status = self.publisher.status()
        self.assertEqual(status["sequence"], 2)
        self.assertIn(status["permalink"], render_watch(self.watch, status))

    def test_lost_response_reconciles_before_more_posts(self):
        self.approve()
        self.slack.fail_post = "lost"
        with self.assertRaises(SlackError):
            self.publisher.poll()
        self.slack.fail_post = None
        self.publisher = self.restart()
        self.publisher.poll()
        self.assertEqual(self.publisher.status()["sequence"], 1)
        self.assertEqual(self.slack.calls.count("chat.postMessage"), 1)

    def test_rejected_post_retries_and_missing_permalink_does_not_repost(self):
        self.approve()
        self.slack.fail_post = "rejected"
        with self.assertRaisesRegex(SlackError, "missing_scope"):
            self.publisher.poll()
        self.assertEqual(self.publisher.status()["sequence"], 0)
        self.slack.fail_post = None
        self.slack.fail_permalink = True
        with self.assertRaisesRegex(SlackError, "chat.getPermalink"):
            self.publisher.poll()
        self.assertEqual(self.publisher.status()["sequence"], 1)
        self.slack.fail_permalink = False
        self.restart().poll()
        self.assertEqual(self.slack.calls.count("chat.postMessage"), 2)
        self.assertIsNotNone(self.publisher.status()["permalink"])

    def test_preflight_requires_channel_membership(self):
        self.slack.history = False
        with self.assertRaisesRegex(SlackError, "not_in_channel"):
            self.publisher.poll()
        self.assertFalse(self.publisher.status()["ready"])
        self.assertNotIn("chat.postMessage", self.slack.calls)


def test_owner_cell_mentions_known_people_and_keeps_others():
    from tracky.slack_publisher import korean_time, owner_cell
    cell = owner_cell("@paekseunghoon @unknown", {"@paekseunghoon": "U0GACHA"})["elements"][0]["elements"]
    assert cell == [{"type": "user", "user_id": "U0GACHA"}, {"type": "text", "text": " @unknown"}]
    assert korean_time("2026-12-13T06:51:55.834148+00:00") == "2026-12-13 15:51"
