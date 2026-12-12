"""Figma 응답만 대역으로 바꾸고 승인 SVG, SQLite, 화면과 인계는 실제 경로로 검증한다."""

import json
import io
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from tracky.figma_client import FigmaClient, FigmaError
from tracky.figma_watch import ApprovalWatch
from tracky.review_inspection import mock_dir
from tracky.review_ui import render_watch
from review_server import ReviewHandler


def page(version):
    return {"id": f"{version}:1", "type": "CANVAS", "name": f"v{version}", "children": [
        {"id": f"{version}:2", "type": "FRAME", "name": "item:moonlight-hat", "children": [
            {"id": f"{version}:3", "type": "FRAME", "name": "thumbnail"}
        ]}
    ]}


def approval(version):
    return {"id": str(version), "label": f"승인/v{version}", "user": {"id": "42"},
            "created_at": f"2026-12-10T10:{version:02d}:00Z", "description": f"시안 {version}"}


class FigmaTransport:
    def __init__(self):
        self.live_pages = [page(1), page(2)]
        self.documents = {2: [page(1), page(2)], 3: [page(1), page(2), page(3)]}
        self.versions = [approval(2), approval(1)]
        self.revision = 2
        self.exports = []
        self.fail_export = False

    def read(self, url, authenticated):
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        if parts.hostname == "assets.example":
            assert not authenticated
            return (mock_dir / {"2": "hat-v2.svg", "3": "cases/unrelated.svg"}[parts.path[1:]]).read_bytes()
        assert authenticated and parts.hostname == "api.figma.com"
        if parts.path.endswith("/versions"):
            data = {"versions": self.versions}
        elif parts.path.endswith("/meta"):
            data = {"file": {"version": str(self.revision), "last_touched_at": str(self.revision)}}
        elif parts.path == "/v1/files/file":
            pages = (self.documents[int(query["version"][0])] if "version" in query else self.live_pages)
            data = {"document": {"children": pages}}
        elif parts.path == "/v1/images/file":
            if self.fail_export:
                raise FigmaError("HTTP 429", retry_after=120)
            version = query["version"][0]
            assert query["format"] == ["svg"] and query["ids"] == [f"{version}:3"]
            self.exports.append(version)
            data = {"images": {query["ids"][0]: "https://assets.example/" + version}}
        else:
            raise AssertionError(url)
        return json.dumps(data).encode()


class ApprovalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.samples = shutil.copytree(mock_dir, self.root / "samples")
        # 위치 수를 적지 않고 샘플 목록에서 읽는다. 시작 상태는 모든 위치가 v2다.
        surfaces = json.loads((self.samples / "surfaces.json").read_text(encoding="utf-8"))["surfaces"]
        self.slots = [surface["slot"] for surface in surfaces]
        for surface in surfaces:
            shutil.copyfile(self.samples / "hat-v2.svg", self.samples / surface["observed_path"])
        self.change = json.loads((self.samples / "change.json").read_text())
        self.api = FigmaTransport()
        self.client = FigmaClient("file", "test-only")
        self.client.read = self.api.read
        self.watch = self.restart()

    def restart(self):
        return ApprovalWatch(self.client, "file", self.change, self.root / "state", self.samples,
                             prefix="승인/", card_name="item:moonlight-hat", layer_name="thumbnail",
                             approver_id="42", channel_id="CDEV")

    def test_detect_then_approve_recheck_and_restart(self):
        self.watch.poll()
        self.assertEqual(self.api.exports, ["2"])
        self.assertEqual(self.watch.results_after(0), [])
        self.api.live_pages.append(page(3))
        self.api.revision += 1
        self.watch.poll()
        self.assertIn("v3 · 승인 대기", render_watch(self.watch))
        self.api.versions[:0] = [dict(approval(3), user={"id": "other"}), dict(approval(3), label="초안")]
        self.watch.poll()
        self.assertEqual(self.watch.results_after(0), [])

        self.api.versions.insert(0, approval(3))
        self.watch = self.restart()
        self.watch.poll()
        report, = self.watch.results_after(0)
        self.assertEqual({k: n for k, n in report["counts"].items() if n}, {"mismatch": len(self.slots)})
        self.assertEqual([row["slot"] for row in report["rows"]], self.slots)
        self.assertEqual((report["previous"]["id"], report["approved"]["id"]), ("2", "3"))
        self.assertIn("node-id=3%3A3", report["approved"]["url"])
        self.assertEqual(report["channel_id"], "CDEV")
        self.assertEqual(report["action"], "publish")
        self.assertEqual(self.api.exports, ["2", "3"])
        self.assertIn("v3 · 승인됨", render_watch(self.watch))
        self.assertIn('method="post"', render_watch(self.watch))
        current = self.samples / report["approved"]["path"]
        for count, slot in enumerate(reversed(self.slots), start=1):
            shutil.copyfile(current, self.samples / "observed" / (slot + ".svg"))
            self.watch.recheck()
            update, = self.watch.results_after(report["sequence"])
            self.assertEqual((update["action"], update["counts"]["match"]), ("update", count))
            self.assertEqual(update["approved"], report["approved"])
            report = update
        self.watch = self.restart()
        self.watch.poll()
        self.assertEqual(self.watch.results_after(report["sequence"]), [])
        self.assertIn(f"{len(self.slots)} / {len(self.slots)}", render_watch(self.watch))
        self.assertEqual((self.samples / "hat-v2.svg").read_bytes(), (mock_dir / "hat-v2.svg").read_bytes())

    def test_http_routes_render_without_duplicate_and_explicitly_recheck(self):
        def request(method, path):
            stream = Mock()
            stream.makefile.return_value = io.BytesIO(
                f"{method} {path} HTTP/1.0\r\nHost: localhost\r\n\r\n".encode())
            with patch.object(ReviewHandler, "log_message"):
                ReviewHandler(stream, ("localhost", 10000), SimpleNamespace(watch=self.watch))
            return b"".join(call.args[0] for call in stream.sendall.call_args_list)

        self.watch.poll()
        self.api.versions.insert(0, approval(3))
        self.watch.poll()
        self.assertIn(b"200 OK", request("GET", "/review"))
        self.assertIn(b"200 OK", request("GET", "/review"))
        reports = request("GET", "/integration/results?after=0").split(b"\r\n\r\n", 1)[1]
        report, = json.loads(reports)
        asset = request("GET", "/mock/" + report["approved"]["path"])
        self.assertEqual(asset.split(b"\r\n\r\n", 1)[1], (mock_dir / "cases/unrelated.svg").read_bytes())
        self.assertIn(b"303 See Other", request("POST", "/review"))
        update, = json.loads(request("GET", "/integration/results?after=1").split(b"\r\n\r\n", 1)[1])
        self.assertEqual((update["action"], update["sequence"]), ("update", 2))

    def test_ambiguous_target(self):
        self.watch.poll()
        self.api.documents[3][-1]["children"].append(page(3)["children"][0])
        self.api.versions.insert(0, approval(3))
        self.watch.poll()
        report, = self.watch.results_after(0)
        self.assertIn("2개", report["approved"]["input_error"])
        self.assertEqual(report["counts"]["review"], len(self.slots))
        self.assertEqual(self.api.exports, ["2"])

    def test_without_page_list_only_approvals_read_file_content(self):
        self.watch.list_pages = False
        with patch.object(self.client, "pages") as pages, patch.object(self.client, "revision") as revision:
            for _ in range(3):
                self.watch.poll()
                self.api.revision += 1
            self.api.versions.insert(0, approval(3))
            self.watch.poll()
            pages.assert_not_called()
            revision.assert_not_called()
        self.assertEqual(self.api.exports, ["2", "3"])
        self.assertEqual(len(self.watch.results_after(0)), 1)

    def test_quota_exhausted_uses_kept_approval(self):
        self.watch.poll()
        # 다른 폴더에서 새로 시작해도 받아 둔 승인본이 있으면 파일 내용 조회 없이 검사한다.
        fresh = self.root / "fresh"
        shutil.copytree(self.root / "state" / "approved-versions", fresh / "approved-versions")
        with patch.object(self.client, "pages", side_effect=FigmaError("HTTP 429", 300000)) as pages,                 patch.object(self.client, "thumbnail", side_effect=FigmaError("HTTP 429", 300000)):
            watch = ApprovalWatch(self.client, "file", self.change, fresh, self.samples, prefix="승인/",
                                  card_name="item:moonlight-hat", layer_name="thumbnail", approver_id="42")
            watch.poll()
            self.api.revision += 1
            watch.poll()
            self.assertEqual(watch.view()[1]["label"], "승인/v2")
            pages.assert_called_once()
            self.api.versions.insert(0, approval(3))
            stop = Event()
            with patch.object(stop, "wait", side_effect=lambda _: stop.set()) as wait:
                watch.run(stop, 1)
            wait.assert_called_once_with(600)

    def test_retry_after_export_failure_without_consuming_approval(self):
        self.watch.poll()
        self.api.versions.insert(0, approval(3))
        self.api.fail_export = True
        stop = Event()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()) as wait:
            self.watch.run(stop, 1)
        wait.assert_called_once_with(120)
        self.assertIn("확인 필요", render_watch(self.watch))
        self.assertEqual(self.watch.results_after(0), [])
        self.api.fail_export = False
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: self.restart().poll(), range(2)))
        report, = self.watch.results_after(0)
        self.assertEqual(report["counts"]["mismatch"], len(self.slots))
        (self.samples / "observed/shop-detail.svg").unlink()
        self.watch.recheck()
        self.assertEqual(self.watch.results_after(report["sequence"])[0]["counts"]["review"], 1)

    def test_baseline_export_retry_preserves_approval_arriving_during_outage(self):
        self.api.fail_export = True
        with self.assertRaises(FigmaError):
            self.watch.poll()
        self.api.live_pages.append(page(3))
        self.api.revision += 1
        self.api.versions.insert(0, approval(3))
        self.api.fail_export = False
        self.watch = self.restart()
        self.watch.poll()
        self.assertIn("v3 · 승인 대기", render_watch(self.watch))
        self.watch.poll()
        report, = self.watch.results_after(0)
        self.assertEqual((report["previous"]["id"], report["approved"]["id"]), ("2", "3"))

    def test_version_pagination_until_cursor(self):
        client = FigmaClient("file", "test-only")
        batches = [{"versions": [approval(5)], "pagination": {"next_page": "https://api.figma.com/page2"}},
                   {"versions": [approval(4), approval(3), approval(2)]}]
        with patch.object(client, "get", side_effect=batches) as get:
            fresh = client.approvals("승인/", "42", approval(3))
        self.assertEqual([v["id"] for v in fresh], ["4", "5"])
        self.assertEqual(get.call_count, 2)

    def test_token_only_attached_to_figma_api(self):
        client = FigmaClient("file", "test-only")
        with patch("tracky.figma_client.urlopen") as opener:
            for url, auth in (("https://api.figma.com/v1/files/file", True),
                              ("https://assets.example/export.svg", False)):
                client.read(url, auth)
                request = opener.call_args.args[0]
                self.assertEqual(request.get_header("X-figma-token"), "test-only" if auth else None)
                self.assertNotIn("X-figma-token", request.headers)
            with self.assertRaises(FigmaError):
                client.read("https://assets.example/versions", True)
            opener.side_effect = HTTPError("https://api.figma.com", 429, "", {"Retry-After": "125"}, None)
            with self.assertRaises(FigmaError) as failure:
                client.read("https://api.figma.com/test", True)
            self.assertEqual(failure.exception.retry_after, 125)
            self.assertIn("/test", str(failure.exception))
            self.assertIn("KST", str(failure.exception))
