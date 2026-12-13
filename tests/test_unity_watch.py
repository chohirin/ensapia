"""Unity가 내보낸 그림이 검수와 Slack 메시지까지 이어지는지 본다. Unity와 네트워크는 쓰지 않는다.

그림은 연습용 Unity 프로젝트에 실제로 들어 있는 PNG를 쓴다. Figma가 뽑은 것이라 우리가 SVG를
그린 결과와 테두리가 조금 다르다. 그 차이를 봐주면서 진짜 변경은 잡는지가 핵심이다.
"""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from PIL import Image

from tracky import review_inspection
from tracky.figma_client import FigmaClient
from tracky.figma_watch import ApprovalWatch
from tracky.review_inspection import mock_dir
from tracky.review_ui import render_watch
from tracky.slack_publisher import SlackClient, SlackPublisher
from tests.test_figma_watch import FigmaTransport, page
from tests.test_slack_publisher import SlackTransport
from unity_watch import UnityWatch, prepare_samples


hats = Path(__file__).resolve().parents[1] / "unity-shop" / "Assets" / "Items" / "moonlight-hat"


def hat(version):
    # v1은 Unity 상점에 두지 않는다. 판정 확인에만 쓴다.
    return (mock_dir / "cases/figma-hat-v1.png" if version == 1
            else hats / f"moonlight-hat-v{version}.png").read_bytes()


class FakeUnity:
    """ShopExporter가 남기는 것과 같은 모양의 파일을 쓴다."""

    def __init__(self, project):
        self.folder = project / "Exports" / "shop"
        (self.folder / "images").mkdir(parents=True)

    def export(self, **pictures):
        surfaces = []
        for name, raw in pictures.items():
            slot = "shop-" + name
            image = f"images/moonlight-hat-{slot}.png"
            (self.folder / image).write_bytes(raw)
            surfaces.append({"slot": slot, "asset_path": f"Assets/Items/{slot}.png", "tint": "#FFFFFFFF",
                             "image": image, "sha256": hashlib.sha256(raw).hexdigest(), "error": ""})
        (self.folder / "manifest.json").write_text(json.dumps({
            "format": 1, "project": "t", "unity_version": "t", "exported_at": "2026-12-11T23:00:00+09:00",
            "items": [{"item_id": "moonlight-hat", "name": "달빛 모자", "surfaces": surfaces}]}), encoding="utf-8")


class TwoVersions(FigmaTransport):
    """v1과 v2가 승인된 Figma. 감시를 켜기 전에 이미 둘 다 승인되어 있다."""

    def __init__(self):
        super().__init__()
        self.documents[1] = [page(1)]

    def read(self, url, authenticated):
        parts = urlsplit(url)
        if parts.hostname == "assets.example":
            name = {"1": "hat-v1.svg", "2": "hat-v2.svg"}[parts.path[1:]]
            return (mock_dir / name).read_bytes()
        return super().read(url, authenticated)


class UnityFlowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.unity = FakeUnity(self.root / "project")
        self.samples = prepare_samples(mock_dir, self.root / "samples").resolve()
        client = FigmaClient("file", "test")
        client.read = TwoVersions().read
        self.watch = ApprovalWatch(client, "file", json.loads((self.samples / "change.json").read_text(encoding="utf-8")),
                                   self.root / "state", self.samples, prefix="승인/",
                                   card_name="item:moonlight-hat", layer_name="thumbnail", channel_id="CDEV")
        self.slack = SlackTransport()
        patcher = patch("tracky.slack_publisher.urlopen", side_effect=self.slack)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.restart()

    def restart(self):
        self.source = UnityWatch(self.root / "project", self.samples, "moonlight-hat",
                                 on_change=self.watch.observation_changed)
        self.watch.unity_watch = self.source
        self.publisher = SlackPublisher(self.watch, SlackClient("test-only"))

    def statuses(self):
        table = next(b["rows"] for b in self.slack.message["blocks"] if b["type"] == "table")
        return [row[2]["text"].split(" ", 1)[-1] for row in table[1:]]

    def step(self):
        self.source.step()
        self.publisher.poll()

    def test_unity_change_reaches_the_same_slack_message(self):
        self.unity.export(list=hat(1), detail=hat(1))
        self.source.step()
        self.assertEqual(self.watch.results_after(0), [], "승인 기준을 읽기 전에는 검사하지 않는다")
        self.watch.poll()
        self.step()
        self.assertEqual(self.statuses(), ["미반영", "미반영"])

        self.unity.export(list=hat(2), detail=hat(1))
        self.step()
        self.assertEqual(self.statuses(), ["반영 완료", "미반영"])
        self.unity.export(list=hat(2), detail=hat(2))
        self.step()
        self.assertEqual(self.statuses(), ["반영 완료", "반영 완료"])
        self.assertEqual((self.slack.calls.count("chat.postMessage"), self.slack.calls.count("chat.update")), (1, 2))
        self.assertIn("Unity", json.dumps(self.slack.message["blocks"], ensure_ascii=False))
        self.assertIn("observed/shop-list.png", render_watch(self.watch))

        self.restart()
        self.step()
        self.assertEqual(self.slack.calls.count("chat.update"), 2, "그대로면 다시 켜도 알리지 않는다")

    def test_unreadable_export_becomes_review_not_old_verdict(self):
        self.watch.poll()
        self.unity.export(list=hat(2), detail=hat(2))
        self.step()
        (self.unity.folder / "images" / "moonlight-hat-shop-list.png").write_bytes(b"half")
        self.step()
        self.assertEqual(self.statuses(), ["확인 필요", "반영 완료"])

    def test_failed_inspection_is_retried(self):
        self.watch.poll()
        self.unity.export(list=hat(1), detail=hat(1))
        self.source.on_change = lambda: (_ for _ in ()).throw(ValueError("잠깐 실패"))
        with self.assertRaises(ValueError):
            self.source.step()
        self.restart()
        self.step()
        self.assertEqual(self.statuses(), ["미반영", "미반영"])


class LabelTest(unittest.TestCase):
    def test_live_labels_name_the_gacha_screen(self):
        """시연 자료의 위치 이름은 그대로 두고, Unity 검사용 복사본만 앱 화면 이름을 쓴다."""
        with tempfile.TemporaryDirectory() as temp:
            samples = prepare_samples(mock_dir, Path(temp) / "s")
            surfaces = json.loads((samples / "surfaces.json").read_text(encoding="utf-8"))["surfaces"]
        self.assertEqual([s["label"] for s in surfaces], ["뽑기 목록", "뽑기 상세"])
        original = json.loads((mock_dir / "surfaces.json").read_text(encoding="utf-8"))["surfaces"]
        self.assertEqual(original[0]["label"], "상점 목록")


class ToleranceTest(unittest.TestCase):
    """승인본은 SVG, 관측본은 다른 도구가 그린 PNG일 때의 판정."""

    def verdict(self, raw):
        with tempfile.TemporaryDirectory() as temp:
            samples = prepare_samples(mock_dir, Path(temp) / "s").resolve()
            for name in ("hat-v1.svg", "hat-v2.svg"):
                (samples / name).write_bytes((mock_dir / name).read_bytes())
            for slot in ("shop-list", "shop-detail"):
                (samples / "observed" / f"{slot}.png").write_bytes(raw)
            return review_inspection.inspect_release(None, samples).results[0]["status"]

    def edited(self, change):
        image = Image.open(io.BytesIO(hat(2))).convert("RGBA")
        change(image)
        raw = io.BytesIO()
        image.save(raw, "PNG")
        return raw.getvalue()

    def test_renderer_difference_is_forgiven(self):
        self.assertEqual([self.verdict(hat(v)) for v in (1, 2, 3)], ["mismatch", "match", "review"])

    def test_slight_recolour_is_not_forgiven(self):
        """모자 몸통 색을 열두 단계만 옮긴다. 눈으로는 거의 같지만 승인한 색이 아니다."""
        def recolour(image):
            pixels = image.load()
            for y in range(256):
                for x in range(256):
                    if pixels[x, y] == (0x3B, 0x2E, 0x6E, 255):
                        pixels[x, y] = (0x3B + 12, 0x2E, 0x6E, 255)
        self.assertEqual(self.verdict(self.edited(recolour)), "review")

    def test_small_mark_is_not_forgiven(self):
        self.assertEqual(self.verdict(self.edited(lambda i: i.paste((255, 0, 0, 255), (200, 40, 202, 42)))), "review")


if __name__ == "__main__":
    unittest.main()
