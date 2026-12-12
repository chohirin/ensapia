"""같은 경로로 재검사할 때 화면과 저장된 검사 이력을 함께 확인한다."""

import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tracky import review_inspection
from tracky import thumbnail_compare
from tracky.review_history import record_inspection
from tracky.review_ui import render_review


class ReviewPage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.images = []
        self.cards = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img":
            self.images.append(urlsplit(attrs["src"]))
        if tag == "article":
            self.cards.append(attrs["id"])


class RecheckTest(unittest.TestCase):
    def test_images_and_history_follow_each_inspection(self):
        with tempfile.TemporaryDirectory() as temp:
            samples = shutil.copytree(review_inspection.mock_dir, Path(temp) / "mock")
            database = Path(temp) / "history.sqlite3"
            with patch.object(review_inspection, "mock_dir", samples), \
                 patch.object(thumbnail_compare, "mock_dir", samples):
                # 검사 위치 수와 기대 판정을 코드에 적지 않고 샘플에서 읽는다.
                # 위치를 늘릴 때 이 테스트를 고치지 않아도 되게 한다.
                expected_by_slot = review_inspection.read_sample("expected.json")["area_analysis"]
                slots = [s["slot"] for s in review_inspection.read_sample("surfaces.json")["surfaces"]]
                item_count = len(review_inspection.read_sample("shop-catalog.json")["items"])
                figures_per_card = 3

                stamps = []
                for approved, replaced in (("hat-v1.svg", "mismatch"), ("hat-v2.svg", "match")):
                    shutil.copyfile(samples / approved, samples / "observed/shop-list.svg")
                    run = review_inspection.inspect_release()
                    history = record_inspection(run, database)
                    page = ReviewPage(render_review(run, history))
                    stamps.append(run.checked_at)
                    self.assertEqual([row[0] for row in history], stamps[::-1])
                    self.assertEqual(history[0][1], run.results)
                    expected = [
                        replaced if slot == "shop-list" else expected_by_slot[slot]["status"]
                        for slot in slots
                    ]
                    self.assertEqual([r["status"] for r in run.results], expected)
                    self.assertEqual(page.cards, slots)
                    self.assertEqual(
                        len(page.images), figures_per_card * len(slots) + item_count
                    )
                    for url in page.images:
                        self.assertEqual(parse_qs(url.query), {"t": [run.checked_at]})
                    self.assertEqual([u.path for u in page.images].count("/mock/observed/shop-list.svg"), 2)
                self.assertNotEqual(*stamps)
                self.assertEqual(history[1][1][0]["status"], "mismatch")
                self.assertIn("이전 승인본", history[1][1][0]["reason"])
