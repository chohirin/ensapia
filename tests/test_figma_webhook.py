"""Figma 알림을 실제 HTTP로 받아 감시기가 바로 검사하는지 본다. Figma 응답만 대역이다."""

import json
import threading
import time
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tracky import figma_webhook
from tracky.figma_webhook import FigmaWebhook, WebhookError, hook_path
from tests.test_figma_watch import ApprovalTest as Base, approval, page


class WebhookTest(Base):
    # 부모의 테스트는 test_figma_watch가 돌린다. 준비 과정만 빌려 쓴다.
    def setUp(self):
        super().setUp()
        self.hook = FigmaWebhook(self.watch, "test-only", self.root, port=0, public_url="https://hook.example")
        self.calls = []
        self.hook.request = self.figma
        self.addCleanup(self.hook.close)

    def figma(self, method, url, body=None):
        self.calls.append((method, url, body))
        return {"id": "77"}

    def post(self, path=hook_path, **event):
        event.setdefault("passcode", self.hook.passcode)
        url = f"http://127.0.0.1:{self.hook.server.server_port}{path}"
        try:
            with urlopen(Request(url, data=json.dumps(event).encode(), method="POST"), timeout=5) as response:
                return response.status
        except HTTPError as error:
            return error.code

    def approve(self, **changes):
        event = dict(event_type="FILE_VERSION_UPDATE", file_key="file", label="승인/v3", version_id="3")
        return self.post(**{**event, **changes})

    def test_approval_is_inspected_without_waiting(self):
        self.hook.start()
        stop = threading.Event()
        worker = threading.Thread(target=self.watch.run, args=(stop, 3600), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(stop.set)
        self.until(lambda: self.watch.view()[1])
        self.api.live_pages.append(page(3))
        self.api.revision += 1
        self.api.versions.insert(0, approval(3))
        self.assertEqual(self.approve(), 200)
        self.until(lambda: self.watch.results_after(0))
        self.assertEqual(self.watch.results_after(0)[0]["approved"]["label"], "승인/v3")

    def until(self, ready):
        limit = time.monotonic() + 20
        while not ready():
            self.assertLess(time.monotonic(), limit, "제때 검사하지 않았다")
            time.sleep(0.05)

    def test_only_genuine_approvals_wake_the_watch(self):
        self.hook.start()
        self.assertEqual(self.approve(passcode="wrong"), 400)
        self.assertEqual(self.post(path="/review"), 404)
        self.assertFalse(self.watch.push_ready)
        for other in ({"label": "초안"}, {"label": None}, {"file_key": "other"}, {"event_type": "FILE_UPDATE"}):
            self.assertEqual(self.approve(**other), 200)
        self.assertFalse(self.watch._wake.is_set())
        self.assertEqual(self.post(event_type="PING"), 200)
        self.assertTrue(self.watch.push_ready)
        self.assertEqual(self.approve(), 200)
        self.assertTrue(self.watch._wake.is_set())

    def test_registers_once_and_cleans_up(self):
        self.hook.state.write_text('{"id": "old"}', encoding="utf-8")
        self.assertTrue(self.hook.start())
        self.hook.close()
        self.hook.webhook_ids = []
        self.assertEqual([(method, url.rsplit("/", 1)[1]) for method, url, _ in self.calls],
                         [("DELETE", "old"), ("POST", "webhooks"), ("DELETE", "77")])
        body = self.calls[1][2]
        self.assertEqual((body["context"], body["context_id"], body["endpoint"]),
                         ("file", "file", "https://hook.example" + hook_path))
        self.assertFalse(self.hook.state.exists())

    def test_failure_keeps_polling(self):
        with patch.object(self.hook, "request", side_effect=WebhookError("HTTP 403")):
            self.assertFalse(self.hook.start())
        self.hook.public_url = None
        with patch.object(figma_webhook.shutil, "which", return_value=None):
            with self.assertRaisesRegex(WebhookError, "cloudflared"):
                self.hook.open_tunnel()
        self.assertFalse(self.watch.push_ready)


for name in [name for name in dir(Base) if name.startswith("test_")]:
    setattr(WebhookTest, name, None)
del Base
