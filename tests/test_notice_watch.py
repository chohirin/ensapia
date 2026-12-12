"""공지 감시가 변화를 짚어 검수 인계와 Slack 메시지까지 싣는지 확인한다. 네트워크는 쓰지 않는다."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from PIL import Image

import notice_reader
from tracky import notice_watch
from tests import test_slack_publisher
from tracky.review_ui import render_history, render_watch


banner_url = "https://app.example.invalid/2026/12/1218_gacha/info.png"


def png(box=None):
    image = Image.new("RGB", (240, 960), (180, 60, 120))
    if box:
        image.paste((255, 255, 255), box)
    raw = io.BytesIO()
    image.save(raw, "PNG")
    return raw.getvalue()


def notice(notice_id, published, title="[뽑기] 세트 등장!", url=None):
    body = f'<img src="{url}">' if url else ""
    return {"id": notice_id, "date": published, "modified": published, "title": {"rendered": title},
            "link": f"https://example.invalid/{notice_id}", "content": {"rendered": body}}


class Response(io.BytesIO):
    def __init__(self, body, etag):
        super().__init__(body)
        self.headers = {"ETag": etag}


class NoticeFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.body, self.down = png(), False
        self.posts = [notice(2, "2026-12-10T10:00:00", url=banner_url), notice(1, "2026-12-09T10:00:00", "다른 공지")]
        for target, name, value in ((notice_reader, "cache_dir", self.root / "cache"),
                                    (notice_reader, "_get", self.serve)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.watch = notice_watch.NoticeWatch(self.root / "state", limit=2, fetch=lambda url: self.posts)

    def serve(self, url, timeout=15.0, etag=None, since=None):
        if self.down:
            raise URLError("timed out")
        current = str(hash(self.body))
        if etag == current:
            raise HTTPError(url, 304, "Not Modified", {}, None)
        return Response(self.body, current)


class NoticeWatchTest(NoticeFixture):
    def kinds(self):
        return [change["kind"] for change in self.watch.check()]

    def test_first_run_is_a_baseline(self):
        self.assertEqual(self.kinds(), [])
        self.assertEqual(self.kinds(), [])

    def test_overwrite_says_where_it_changed(self):
        """덮어쓴 뒤에도 이전 그림이 남아 어디가 바뀌었는지 말하는지 본다."""
        self.watch.check()
        self.body = png((160, 80, 240, 160))
        change, = self.watch.check()
        self.assertEqual(change["kind"], "이미지 덮어쓰기")
        self.assertIn("위에서 12% 지점의 오른쪽", " ".join(change["lines"]))

    def test_small_overwrite_is_not_called_unchanged(self):
        self.watch.check()
        self.body = png((100, 500, 103, 503))
        change, = self.watch.check()
        self.assertIn("눈으로 확인", " ".join(change["lines"]))

    def test_read_failure_is_not_a_change_and_change_during_outage_is_kept(self):
        self.watch.check()
        self.down = True
        self.assertEqual(self.kinds(), [])
        self.assertEqual(len(self.watch.latest()["unreadable"]), 1)
        self.down, self.body = False, png((160, 80, 240, 160))
        self.assertEqual(self.kinds(), ["이미지 덮어쓰기"])
        self.assertEqual(self.watch.latest()["unreadable"], [])

    def test_notice_pushed_out_of_the_list_is_not_a_takedown(self):
        self.watch.check()
        self.posts = [notice(3, "2026-12-11T10:00:00"), self.posts[0]]
        self.assertEqual(self.kinds(), ["새 공지"])
        # 최근 공지가 내려가면 범위 밖에 있던 옛 공지가 다시 들어온다.
        self.posts = [self.posts[1], notice(1, "2026-12-09T10:00:00", "다른 공지")]
        self.assertEqual(self.kinds(), ["공지 내려감"])

    def test_list_failure_keeps_last_changes_and_says_so(self):
        self.watch.check()
        self.watch.fetch = lambda url: (_ for _ in ()).throw(URLError("down"))
        stop = Event()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()):
            self.watch.run(stop, 60)
        lines = " ".join(notice_watch.summary_lines(self.watch.latest()))
        self.assertIn("조회에 실패", lines)
        self.assertIn("최근 공지 2건", lines)


class NoticeDeliveryTest(NoticeFixture):
    """공지 변화가 승인 검수와 같은 Slack 메시지에 실리는 끝에서 끝까지의 흐름."""

    def setUp(self):
        super().setUp()
        self.flow = test_slack_publisher.SlackDeliveryTest()
        self.flow.setUp()
        self.addCleanup(self.flow.doCleanups)

    def texts(self):
        return [block["text"]["text"] for block in self.flow.slack.message["blocks"]
                if block["type"] == "section"]

    def test_notice_change_updates_the_same_message(self):
        flow = self.flow
        flow.watch.notice_watch = self.watch
        self.watch.on_change = flow.watch.recheck
        self.watch.check()
        flow.approve()
        flow.publisher.poll()
        self.assertIn("달라진 공지가 없습니다", self.texts()[-1])

        self.body = png((160, 80, 240, 160))
        stop = Event()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()):
            self.watch.run(stop, 60)
        flow.publisher.poll()
        self.assertEqual(flow.slack.calls.count("chat.postMessage"), 1)
        self.assertEqual(flow.slack.calls.count("chat.update"), 1)
        self.assertIn("이미지 덮어쓰기", self.texts()[-1])
        self.assertIn("판정과 별개", self.texts()[-1])
        self.assertIn("이미지 덮어쓰기", render_watch(flow.watch))
        # 실제 공지가 바뀌어도 샘플 아이템의 판정 수는 그대로다.
        report = flow.watch.results_after(1)[0]
        self.assertEqual(report["counts"]["mismatch"], len(flow.surfaces))

    def test_without_notice_watch_message_is_unchanged(self):
        self.flow.approve()
        self.flow.publisher.poll()
        self.assertFalse(any("공식 사이트" in text for text in self.texts()))

    def test_partial_is_counted_and_explained_in_slack(self):
        """일부만 바뀐 위치가 집계에서 사라지지 않고 남은 자리를 말하는지 본다."""
        flow = self.flow
        flow.approve()
        samples = flow.watch.mock_dir
        approved = flow.watch.results_after(0)[0]["approved"]["path"]
        previous = flow.watch.results_after(0)[0]["previous"]["path"]
        half = notice_half(samples, previous, approved)
        (samples / flow.surfaces[2]["observed_path"]).write_text(half, encoding="utf-8")
        flow.watch.recheck()
        flow.publisher.poll()
        flow.publisher.poll()
        self.assertIn("부분 반영 1", flow.slack.message["text"])
        self.assertTrue(any("바뀌지 않았습니다" in text for text in self.texts()))


def notice_half(samples, previous, approved):
    """왼쪽 절반은 새 승인본, 오른쪽 절반은 이전 승인본인 그림을 만든다."""
    from base64 import b64encode
    from tracky.thumbnail_compare import render_image
    mixed = render_image(samples / previous)
    mixed.paste(render_image(samples / approved).crop((0, 0, 128, 256)), (0, 0))
    raw = io.BytesIO()
    mixed.save(raw, "PNG")
    data = b64encode(raw.getvalue()).decode()
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            f'<image width="256" height="256" href="data:image/png;base64,{data}"/></svg>')


class OldHistoryTest(unittest.TestCase):
    def test_history_saved_before_surfaces_grew_still_renders(self):
        surfaces = {"shop-list": {"label": "상점 목록"}, "notice": {"label": "공지"}}
        old = [("2026-12-11T01:26:08+09:00", [{"slot": "shop-list", "status": "match", "reason": "일치"}])]
        self.assertIn("검사 안 함", render_history(old, surfaces))


if __name__ == "__main__":
    unittest.main()
