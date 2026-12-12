"""아바타에 아이템을 입힌 상태에서 일어나는 사고를 확인한다.

저장소 루트에서 python -m unittest -v tests.test_avatar_compose 로 실행한다.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tracky import avatar_compose
from tracky import layer_compare
from tracky import thumbnail_compare


repo_dir = Path(__file__).resolve().parents[1]

# 자산에 적어 둔 임시 색. 색 파라미터가 들어오지 않으면 이 색이 그대로 보인다.
placeholder_colour = (154, 160, 166)


def _opaque_colours(image):
    """불투명한 픽셀의 색만 모은다. 네 칸씩 끊어 읽는다."""
    raw = image.tobytes()
    return {
        tuple(raw[i : i + 3])
        for i in range(0, len(raw), 4)
        if raw[i + 3] > 200
    }


class AvatarComposeTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.mock_dir = shutil.copytree(repo_dir / "mock", Path(temp_dir.name) / "mock")
        patcher = patch.object(thumbnail_compare, "mock_dir", self.mock_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.items = avatar_compose.read_items()
        self.cases = json.loads(
            (self.mock_dir / "worn-cases.json").read_text(encoding="utf-8")
        )["cases"]

    # 합성 자체

    def test_background_stays_transparent(self):
        """아이템이 겹쳐지려면 배경이 투명해야 한다. 불투명 배경은 아이템이 아니다."""
        image, _ = avatar_compose.render_worn(self.items)
        for corner in ((1, 1), (254, 1), (1, 254), (254, 254)):
            with self.subTest(corner=corner):
                self.assertEqual(image.getpixel(corner)[3], 0)

    def test_every_item_contributes_layers_in_order(self):
        """아이템이 order 순서대로 쌓이는지 본다. 순서가 틀리면 가리는 관계가 달라진다."""
        composition = avatar_compose.compose(self.items)
        sources = [layer.source for layer in composition.layers]
        self.assertEqual(sources[0], self.items["avatar"]["asset"])
        expected = [self.items["avatar"]["asset"]] + [
            worn["asset"] for worn in sorted(self.items["worn"], key=lambda w: w["order"])
        ]
        self.assertEqual(list(dict.fromkeys(sources)), expected)

    def test_colour_comes_from_parameters_not_from_the_asset(self):
        """색이 자산이 아니라 파라미터에서 오는지 본다. 자산에 색이 박혀 있으면 안 된다."""
        composition = avatar_compose.compose(self.items)
        tinted = [layer for layer in composition.layers if layer.tint_slot]
        self.assertTrue(tinted)
        dress = next(w for w in self.items["worn"] if w["item_id"] == "mint-dress")
        body = next(layer for layer in tinted if layer.layer_id == "skirt-body")
        self.assertEqual(body.tint_colour, dress["tint"]["base"])
        self.assertFalse(composition.missing_tints)

        image, _ = avatar_compose.render_worn(self.items)
        colours = _opaque_colours(image)
        self.assertNotIn(placeholder_colour, colours, "임시 색이 화면에 남으면 안 된다")

    # 사고 재현

    def test_worn_cases_match_expected_signatures(self):
        """샘플에 적힌 사고마다 자산과 색과 합성이 기대대로 갈리는지 본다."""
        for name, case in self.cases.items():
            with self.subTest(case=name):
                changed = avatar_compose.apply_change(self.items, case["change"])
                result = avatar_compose.compare_worn(self.items, changed)
                expect = case["expect"]
                self.assertEqual(bool(result["asset_changed"]), expect["asset_changed"])
                self.assertEqual(result["tint_changed"], expect["tint_changed"])
                self.assertEqual(result["composite_changed"], expect["composite_changed"])
                self.assertEqual(result["missing_tint"], expect["missing_tint"])

    def test_hidden_change_is_not_reported_as_fine(self):
        """합성 결과가 같아도 입력이 바뀌었으면 통과로 넘기지 않는지 본다.

        이것이 가려진 변경이다. 겹쳐 누른 결과만 비교하는 방법으로는 잡을 수 없다.
        """
        case = self.cases["hidden_lining"]
        changed = avatar_compose.apply_change(self.items, case["change"])
        result = avatar_compose.compare_worn(self.items, changed)
        self.assertFalse(result["composite_changed"], "합성 결과는 같아야 한다")
        self.assertTrue(result["asset_changed"], "자산은 달라야 한다")
        self.assertEqual(result["status"], "review")
        self.assertIn("가려", result["reason"])

    def test_missing_tint_shows_the_placeholder_colour(self):
        """색을 못 입히면 자산의 임시 색이 실제로 화면에 나오는지 본다."""
        case = self.cases["tint_missing"]
        changed = avatar_compose.apply_change(self.items, case["change"])
        image, composition = avatar_compose.render_worn(changed)
        self.assertTrue(composition.missing_tints)
        colours = _opaque_colours(image)
        self.assertIn(placeholder_colour, colours)
        result = avatar_compose.compare_worn(self.items, changed)
        self.assertEqual(result["status"], "review")
        self.assertIn("임시 색", result["reason"])

    def test_no_change_is_reported_as_same(self):
        """아무것도 바꾸지 않았는데 헛경보가 나지 않는지 본다."""
        result = avatar_compose.compare_worn(self.items, self.items)
        self.assertEqual(result["status"], "same")
        self.assertFalse(result["asset_changed"])
        self.assertFalse(result["tint_changed"])
        self.assertFalse(result["composite_changed"])

    # 레이어 비교와의 연결

    def test_layer_comparison_finds_the_inserted_lining(self):
        """끼어든 속단 레이어를 레이어 비교가 집어내는지 본다."""
        diff = layer_compare.compare_layers(
            "items/mint-dress.svg", "items/cases/mint-dress-lining.svg"
        )
        self.assertFalse(diff.same)
        self.assertEqual(diff.right_count, diff.left_count + 1)
        self.assertIn("끼어들었습니다", diff.reason)

    def test_layer_comparison_is_quiet_on_the_same_asset(self):
        diff = layer_compare.compare_layers("items/mint-dress.svg", "items/mint-dress.svg")
        self.assertTrue(diff.same)


if __name__ == "__main__":
    unittest.main()
