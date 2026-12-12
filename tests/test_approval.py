"""승인본 연결 지점과 확인 가능 여부 판단을 확인한다.

연동 구현은 차예린 담당이다. 이 테스트는 연동이 건넬 자료의 모양과, 받은 자료로
무엇을 판단하는지를 확인한다. 연동 자체를 호출하지 않으므로 네트워크를 쓰지 않는다.

저장소 루트에서 python -m unittest -v tests.test_approval 로 실행한다.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tracky import approval
from tracky import avatar_compose
from tracky import thumbnail_compare


repo_dir = Path(__file__).resolve().parents[1]


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.mock_dir = shutil.copytree(repo_dir / "mock", Path(temp_dir.name) / "mock")
        patcher = patch.object(thumbnail_compare, "mock_dir", self.mock_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.items = avatar_compose.read_items()
        self.previous = approval.from_sample(self.items, "mint-dress", version_label="승인 v1")

    def current(self, asset):
        return approval.from_sample(
            self.items, "mint-dress", asset=asset, version_label="승인 v2"
        )

    # 연동이 건네는 자료

    def test_payload_missing_fields_is_refused(self):
        """승인본이 불완전하면 멈추는지 본다.

        기준이 불완전한 채로 판정하면 무엇과 견주어 판정했는지 알 수 없게 된다.
        """
        for absent in approval.required_fields:
            payload = {
                "item_id": "mint-dress",
                "version_label": "승인 v2",
                "approved_at": "2026-12-10T09:00:00+09:00",
                "approver": "디자이너",
                "asset": "items/mint-dress.svg",
            }
            payload.pop(absent)
            with self.subTest(absent=absent):
                with self.assertRaises(ValueError) as caught:
                    approval.from_payload(payload)
                self.assertIn(absent, str(caught.exception))

    def test_payload_without_layers_splits_the_asset(self):
        """연동이 레이어를 주지 않으면 합성본을 쪼개 채우는지 본다."""
        made = approval.from_payload({
            "item_id": "mint-dress",
            "version_label": "승인 v2",
            "approved_at": "2026-12-10T09:00:00+09:00",
            "approver": "디자이너",
            "asset": "items/mint-dress.svg",
            "tints": {"base": "#7FE3C8", "shade": "#3E9E86"},
        })
        self.assertEqual(len(made.layers), len(self.previous.layers))
        self.assertEqual(made.tints["base"], "#7FE3C8")

    def test_payload_layer_count_mismatch_is_refused(self):
        """연동이 준 레이어 수가 자산과 다르면 멈추는지 본다."""
        with self.assertRaises(ValueError) as caught:
            approval.from_payload({
                "item_id": "mint-dress",
                "version_label": "승인 v2",
                "approved_at": "2026-12-10T09:00:00+09:00",
                "approver": "디자이너",
                "asset": "items/mint-dress.svg",
                "layers": [{"id": "only-one", "label": "하나뿐"}],
            })
        self.assertIn("확인해야", str(caught.exception))

    def test_payload_layer_labels_are_used(self):
        """연동이 준 레이어 이름을 쓰는지 본다. 디자이너가 붙인 이름이 더 쓸모 있다."""
        names = [f"디자인 레이어 {n}" for n in range(1, len(self.previous.layers) + 1)]
        made = approval.from_payload({
            "item_id": "mint-dress",
            "version_label": "승인 v2",
            "approved_at": "2026-12-10T09:00:00+09:00",
            "approver": "디자이너",
            "asset": "items/mint-dress.svg",
            "layers": [{"id": f"n{i}", "label": name} for i, name in enumerate(names)],
        })
        self.assertEqual([layer.label for layer in made.layers], names)

    # 확인 가능 여부

    def test_hidden_layer_change_is_not_verifiable(self):
        """가려진 레이어가 바뀌면 확인할 수 없다고 말하는지 본다."""
        plan = approval.plan(self.previous, self.current("items/cases/mint-dress-lining.svg"))
        self.assertFalse(plan.verifiable)
        self.assertEqual(len(plan.changes), 1, "끼어든 한 장만 보고해야 한다")
        self.assertEqual(plan.changes[0].kind, "더해짐")
        self.assertFalse(plan.changes[0].visible)
        self.assertEqual(plan.changes[0].pixels, 0)
        self.assertIn("skirt-lining", plan.changes[0].label)

    def test_visible_layer_change_is_verifiable(self):
        """보이는 레이어가 바뀌면 확인할 수 있다고 말하는지 본다."""
        plan = approval.plan(self.previous, self.current("items/cases/mint-dress-wide.svg"))
        self.assertTrue(plan.verifiable)
        self.assertEqual(len(plan.changes), 1)
        self.assertTrue(plan.changes[0].visible)
        self.assertGreater(plan.changes[0].pixels, 0)

    def test_identical_approvals_have_nothing_to_verify(self):
        plan = approval.plan(self.previous, self.current("items/mint-dress.svg"))
        self.assertEqual(plan.changes, ())
        self.assertFalse(plan.verifiable)
        self.assertIn("같아", plan.reason)

    # 판정에 반영

    def test_match_is_downgraded_when_a_change_cannot_be_checked(self):
        """확인할 수 없는 변경이 있으면 반영 완료를 유지하지 않는지 본다.

        반영 완료는 사람이 다시 보지 않게 만드는 유일한 판정이다. 확인하지 못한 채로
        그렇게 말하면 안 된다. 다만 미반영이라고 단정하지도 않는다.
        """
        plan = approval.plan(self.previous, self.current("items/cases/mint-dress-lining.svg"))
        result = approval.apply_plan(
            {"status": "match", "reason": "합성 결과가 승인본과 일치합니다.", "notes": []}, plan
        )
        self.assertEqual(result["status"], "review")
        self.assertNotEqual(result["status"], "mismatch")
        self.assertFalse(result["verifiable"])
        self.assertTrue(any("보이지 않습니다" in note for note in result["notes"]))

    def test_match_is_kept_when_every_change_can_be_checked(self):
        plan = approval.plan(self.previous, self.current("items/cases/mint-dress-wide.svg"))
        result = approval.apply_plan(
            {"status": "match", "reason": "합성 결과가 승인본과 일치합니다.", "notes": []}, plan
        )
        self.assertEqual(result["status"], "match")
        self.assertTrue(result["verifiable"])

    def test_plan_is_recorded_on_the_result(self):
        """무엇을 보고 그렇게 판정했는지 결과에 남기는지 본다."""
        plan = approval.plan(self.previous, self.current("items/cases/mint-dress-lining.svg"))
        result = approval.apply_plan({"status": "match", "reason": "", "notes": []}, plan)
        recorded = result["change_plan"]
        self.assertEqual(recorded["from"], "승인 v1")
        self.assertEqual(recorded["to"], "승인 v2")
        self.assertEqual(len(recorded["changes"]), 1)
        self.assertIn("visible", recorded["changes"][0])

    def test_apply_plan_does_not_change_the_original(self):
        plan = approval.plan(self.previous, self.current("items/cases/mint-dress-lining.svg"))
        original = {"status": "match", "reason": "그대로", "notes": []}
        approval.apply_plan(original, plan)
        self.assertEqual(original["status"], "match")
        self.assertEqual(original["notes"], [])


if __name__ == "__main__":
    unittest.main()
