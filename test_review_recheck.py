"""같은 경로로 재검사할 때 화면과 저장된 검사 이력을 함께 확인한다."""

import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import review_inspection
import thumbnail_compare
from review_history import record_inspection
from review_ui import render_review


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
                stamps = []
                for approved, expected in (("hat-v1.svg", "mismatch"), ("hat-v2.svg", "match")):
                    shutil.copyfile(samples / approved, samples / "observed/shop-list.svg")
                    run = review_inspection.inspect_release()
                    history = record_inspection(run, database)
                    page = ReviewPage(render_review(run, history))
                    stamps.append(run.checked_at)
                    self.assertEqual([row[0] for row in history], stamps[::-1])
                    self.assertEqual(history[0][1], run.results)
                    self.assertEqual([r["status"] for r in run.results], [expected, "match"])
                    self.assertEqual(page.cards, ["shop-list", "shop-detail"])
                    self.assertEqual(len(page.images), 12)
                    for url in page.images:
                        self.assertEqual(parse_qs(url.query), {"t": [run.checked_at]})
                    self.assertEqual([u.path for u in page.images].count("/mock/observed/shop-list.svg"), 2)
                self.assertNotEqual(*stamps)
                self.assertEqual(history[1][1][0]["status"], "mismatch")
                self.assertIn("이전 승인본", history[1][1][0]["reason"])
