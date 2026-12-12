"""노출 위치 확장, 영역 분석, 레이어 비교, 검사 시점을 확인한다.

저장소 루트에서 python -m unittest -v tests.test_surface_scan 으로 실행한다.
"""

import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tracky import change_detail
from tracky import layer_compare
from tracky import review_inspection
from tracky import thumbnail_compare
from tracky import trigger


repo_dir = Path(__file__).resolve().parents[1]


class SurfaceScanTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.mock_dir = shutil.copytree(repo_dir / "mock", self.root / "mock")
        for module in (thumbnail_compare, review_inspection):
            patcher = patch.object(module, "mock_dir", self.mock_dir)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.expected = json.loads(
            (self.mock_dir / "expected.json").read_text(encoding="utf-8")
        )
        self.change = json.loads((self.mock_dir / "change.json").read_text(encoding="utf-8"))

    def write_sample(self, name, data):
        (self.mock_dir / name).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def read_sample(self, name):
        return json.loads((self.mock_dir / name).read_text(encoding="utf-8"))

    # 검사 위치 확장

    def test_every_listed_surface_is_inspected(self):
        """위치 수를 코드에 적지 않았는지 본다. 샘플에 적힌 만큼 검사해야 한다."""
        listed = [surface["slot"] for surface in self.read_sample("surfaces.json")["surfaces"]]
        self.assertGreater(len(listed), 2, "공지와 배너를 포함해 세 곳 이상이어야 한다")
        run = review_inspection.inspect_release()
        self.assertEqual([result["slot"] for result in run.results], listed)

    def test_added_surface_needs_no_code_change(self):
        """위치를 하나 더 넣어도 코드를 고치지 않고 검사되는지 본다."""
        locations = self.read_sample("surfaces.json")
        locations["surfaces"].append(
            {
                "slot": "event-popup",
                "label": "이벤트 팝업",
                "kind": "static",
                "owner": "@chohyerin",
                "observed_path": "observed/notice.svg",
                "rarity": "SR",
                "evidence_url": "https://mock.pokecolo-twin.example/popup",
            }
        )
        self.write_sample("surfaces.json", locations)
        run = review_inspection.inspect_release()
        self.assertIn("event-popup", [result["slot"] for result in run.results])
        added = next(r for r in run.results if r["slot"] == "event-popup")
        self.assertEqual(added["label"], "이벤트 팝업")
        self.assertEqual(added["status"], self.expected["area_analysis"]["notice"]["status"])

    def test_core_surface_absence_is_refused(self):
        """필수 위치가 빠지면 조용히 넘어가지 않고 멈추는지 본다."""
        locations = self.read_sample("surfaces.json")
        locations["surfaces"] = [
            s for s in locations["surfaces"] if s["slot"] != "shop-detail"
        ]
        self.write_sample("surfaces.json", locations)
        with self.assertRaises(ValueError) as caught:
            review_inspection.inspect_release()
        self.assertIn("shop-detail", str(caught.exception))

    def test_duplicate_slot_is_refused(self):
        locations = self.read_sample("surfaces.json")
        locations["surfaces"].append(dict(locations["surfaces"][0]))
        self.write_sample("surfaces.json", locations)
        with self.assertRaises(ValueError) as caught:
            review_inspection.inspect_release()
        self.assertIn("중복", str(caught.exception))

    # 영역 분석

    def test_area_analysis_matches_expected_status(self):
        """위치별 영역 분석 결과가 샘플의 기대값과 같은지 본다."""
        run = review_inspection.inspect_release()
        for result in run.results:
            expected = self.expected["area_analysis"][result["slot"]]
            with self.subTest(slot=result["slot"]):
                self.assertEqual(result["detail_status"], expected["status"])

    def test_area_analysis_says_where_and_what_colour(self):
        """설명이 위치와 색을 말하는지 본다. 다르다는 말만 하면 쓸 수 없다."""
        run = review_inspection.inspect_release()
        for result in run.results:
            expected = self.expected["area_analysis"][result["slot"]]
            joined = " ".join(result["lines"])
            with self.subTest(slot=result["slot"]):
                for piece in expected["lines_contain"]:
                    self.assertIn(piece, joined)
                self.assertIn("#", joined, "색 코드가 설명에 있어야 한다")
                self.assertTrue(
                    any(word in joined for word in ("왼쪽", "오른쪽", "가운데")),
                    "어느 자리인지 말해야 한다",
                )

    def test_partial_is_distinguished_from_review(self):
        """부분 반영이 확인 필요와 구별되는지 본다. 전체 픽셀 비교로는 둘이 같다."""
        run = review_inspection.inspect_release()
        notice = next(r for r in run.results if r["slot"] == "notice")
        self.assertEqual(notice["pixel_status"], "review")
        self.assertEqual(notice["detail_status"], "partial")
        self.assertIn("반영되고", notice["reason"])

    def test_area_analysis_agrees_with_whole_image_comparison(self):
        """두 방법이 반영 완료와 미반영에서는 같은 답을 내는지 본다.

        전체가 같으면 모든 칸이 같아야 하고, 전체가 이전본과 같으면 모든 칸이
        잔존이어야 한다. 이 불변식이 깨지면 영역 분석에 결함이 있다는 뜻이다.
        """
        previous, approved = self.change["previous_path"], self.change["approved_path"]
        for observed, expected in ((approved, "match"), (previous, "mismatch")):
            with self.subTest(observed=observed):
                detail = change_detail.analyse_paths(previous, approved, observed)
                self.assertEqual(detail.status, expected)

    def test_unchanged_area_change_is_reported(self):
        """바뀌지 않아야 할 자리가 바뀌면 반영 완료로 넘기지 않는지 본다."""
        approved = (self.mock_dir / self.change["approved_path"]).read_text(encoding="utf-8")
        stray = approved.replace('<rect width="256" height="256" fill="#F3F1FA"/>',
                                 '<rect width="256" height="256" fill="#F3F1FA"/>'
                                 '<rect x="8" y="8" width="24" height="24" fill="#00FF00"/>')
        self.assertNotEqual(approved, stray)
        path = "cases/stray.svg"
        (self.mock_dir / path).write_text(stray, encoding="utf-8")
        detail = change_detail.analyse_paths(
            self.change["previous_path"], self.change["approved_path"], path
        )
        self.assertEqual(detail.status, "review")
        self.assertTrue(any("무관" in note or "바뀌지 않아야" in note for note in detail.notes)
                        or any(area.state == "예상 밖 변경" for area in detail.areas))

    # 레이어 비교

    def test_hidden_layer_change_is_caught(self):
        """합성 결과가 같아도 레이어가 다르면 반영 완료를 유지하지 않는지 본다."""
        approved = self.change["approved_path"]
        self.assertEqual(thumbnail_compare.render_view(approved).tobytes(),
                         thumbnail_compare.render_view("cases/occluded.svg").tobytes(),
                         "합성 결과는 승인본과 같아야 한다")
        checked = layer_compare.check_hidden_change(approved, "cases/occluded.svg", True)
        self.assertTrue(checked["hidden"])
        self.assertIn("보이지 않는", checked["reason"])

    def test_offcanvas_is_caught_by_layer_comparison(self):
        """화면 밖 요소도 같은 방법으로 잡히는지 본다. 알려진 오판이었다."""
        checked = layer_compare.check_hidden_change(
            self.change["approved_path"], "cases/offcanvas.svg", True
        )
        self.assertTrue(checked["hidden"])

    def test_identical_copy_raises_no_alarm(self):
        """그림이 같은 복사본에 헛경보가 나지 않는지 본다."""
        checked = layer_compare.check_hidden_change(
            self.change["approved_path"], "cases/renamed.svg", True
        )
        self.assertFalse(checked["hidden"])
        self.assertTrue(checked["checked"])

    def test_layer_check_matches_expected_cases(self):
        """레이어 비교 기대값을 샘플에서 읽어 전부 확인한다."""
        cases = {
            name: case
            for name, case in self.expected["layer_check"].items()
            if not name.startswith("_")
        }
        self.assertTrue(cases)
        for name, case in cases.items():
            with self.subTest(case=name):
                checked = layer_compare.check_hidden_change(
                    self.change["approved_path"], case["observed_path"], True
                )
                self.assertEqual(checked["hidden"], case["hidden"])
                self.assertEqual(checked["checked"], case.get("checked", True))

    def test_broken_file_does_not_claim_a_layer_verdict(self):
        """레이어를 읽지 못하면 못 읽었다고 말하는지 본다. 통과로 넘기면 안 된다."""
        checked = layer_compare.check_hidden_change(
            self.change["approved_path"], "cases/broken.svg", True
        )
        self.assertFalse(checked["checked"])
        self.assertFalse(checked["hidden"])
        self.assertIn("확인하지 못했", checked["reason"])

    # 검사 시점

    def test_approval_event_does_not_judge_surfaces(self):
        """승인 버전 등록 시점에는 노출면을 판정하지 않는지 본다."""
        run = review_inspection.inspect_release(event_name="figma_approved_version_registered")
        for result in run.results:
            with self.subTest(slot=result["slot"]):
                self.assertEqual(result["status"], trigger.held_status)
                self.assertIn(result["judged_status"], ("match", "mismatch", "partial", "review"))

    def test_cache_window_holds_only_stale_looking_verdicts(self):
        """캐시 유예 안에서는 미반영만 보류하고 반영 완료는 그대로 두는지 본다.

        캐시는 오래된 내용을 내려주므로 실제보다 낡아 보이게 만든다. 반대로
        실제보다 새로워 보이게 만들지는 않는다. 그래서 반영 완료는 보류할 이유가 없다.
        """
        change = self.read_sample("change.json")
        change["published_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self.write_sample("change.json", change)
        run = review_inspection.inspect_release(event_name="release_published")
        self.assertTrue(run.window["inside"])
        by_slot = {result["slot"]: result for result in run.results}
        self.assertEqual(by_slot["shop-list"]["status"], trigger.held_status)
        self.assertEqual(by_slot["shop-list"]["judged_status"], "mismatch")
        self.assertEqual(by_slot["notice"]["status"], trigger.held_status)
        self.assertEqual(by_slot["notice"]["judged_status"], "partial")
        self.assertEqual(by_slot["shop-detail"]["status"], "match")
        self.assertEqual(by_slot["banner"]["status"], "review")

    def test_manual_recheck_judges_inside_the_cache_window(self):
        """사람이 직접 재검사하면 유예와 무관하게 판정하는지 본다."""
        change = self.read_sample("change.json")
        change["published_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self.write_sample("change.json", change)
        run = review_inspection.inspect_release(event_name="manual_recheck")
        self.assertTrue(run.window["inside"])
        by_slot = {result["slot"]: result for result in run.results}
        self.assertEqual(by_slot["shop-list"]["status"], "mismatch")
        self.assertNotIn("judged_status", by_slot["shop-list"])

    def test_unknown_publish_time_does_not_hold_but_says_so(self):
        """배포 시각을 모르면 보류하지 않고 모른다고 적는지 본다."""
        change = self.read_sample("change.json")
        change.pop("published_at", None)
        self.write_sample("change.json", change)
        run = review_inspection.inspect_release(event_name="release_published")
        self.assertFalse(run.window["known"])
        by_slot = {result["slot"]: result for result in run.results}
        self.assertEqual(by_slot["shop-list"]["status"], "mismatch")
        self.assertIn("알 수 없어", by_slot["shop-list"]["cache_note"])

    def test_grace_boundary(self):
        """유예 경계가 기대대로 동작하는지 본다."""
        published = datetime(2026, 12, 10, 9, 0)
        grace = timedelta(minutes=30)
        inside = trigger.cache_window(published, published + timedelta(minutes=29), grace)
        outside = trigger.cache_window(published, published + timedelta(minutes=31), grace)
        self.assertTrue(inside.inside)
        self.assertFalse(outside.inside)
        self.assertTrue(inside.known and outside.known)
        self.assertIn("29분", inside.reason)
        self.assertIn("31분", outside.reason)

    def test_unknown_event_falls_back_to_manual(self):
        self.assertEqual(trigger.resolve_event("never-heard-of-it").name, "manual_recheck")
        self.assertEqual(trigger.resolve_event(None).name, "manual_recheck")


if __name__ == "__main__":
    unittest.main()
