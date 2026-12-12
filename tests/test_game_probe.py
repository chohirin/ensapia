"""게임 안의 아바타를 읽어 승인본과 대조하는 것을 확인한다.

이 테스트는 게임도 네트워크도 쓰지 않는다. 받아 둔 장면 기록으로 돌린다. 검수용
빌드가 없는 동안에도 판정하는 코드를 고치고 확인할 수 있어야 하기 때문이다.

가장 중요한 것은 가려진 레이어를 잡는지다. 겉감에 완전히 덮이는 속단을 구버전으로
두면 겹쳐 누른 그림은 승인본과 똑같이 나온다. 그림만 보는 방법으로는 영원히 알 수
없는 경우인데 이름으로 보면 잡힌다.

저장소 루트에서 python -m unittest -v tests.test_game_probe 으로 실행한다.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tracky import game_probe


scene_path = Path(__file__).resolve().parents[1] / "mock" / "scenes" / "worn-scene.json"

approved_dress = (
    ("skirt-shade", "mint_dress_skirt_shade_v2"),
    ("skirt-lining", "mint_dress_skirt_lining_v2"),
    ("skirt-body", "mint_dress_skirt_body_v2"),
    ("bodice", "mint_dress_bodice_v2"),
    ("lace", "mint_dress_lace_v2"),
)


class GameProbeTests(unittest.TestCase):
    def setUp(self):
        self.probe = game_probe.RecordedProbe(scene_path)

    # 읽기

    def test_disabled_layer_is_not_counted_as_worn(self):
        """꺼져 있는 레이어를 입은 것으로 세지 않는지 본다.

        뽑기 연출용 반짝임처럼 평소에는 꺼져 있는 오브젝트가 아바타에 붙어 있다. 그것을
        입은 것으로 세면 승인본에 없는 레이어가 있다고 보고하게 된다.
        """
        reading = self.probe.read("뽑기")
        names = [layer.name for layer in reading.worn()]
        self.assertIn("skirt-body", names)
        self.assertNotIn("effect-sparkle", names)

    def test_layers_come_back_in_drawing_order(self):
        """레이어가 그리는 순서대로 오는지 본다. 앞뒤가 섞이면 가림 판단이 뒤집힌다."""
        reading = self.probe.read("뽑기")
        orders = [layer.order for layer in reading.worn()]
        self.assertEqual(orders, sorted(orders))

    def test_unknown_screen_says_what_is_there(self):
        """없는 화면을 물으면 무엇이 있는지 알려 주는지 본다."""
        with self.assertRaises(KeyError) as caught:
            self.probe.read("없는화면")
        self.assertIn("뽑기", str(caught.exception))

    # 대조

    def test_occluded_stale_layer_is_caught(self):
        """가려진 레이어에 남은 구버전을 잡는지 본다.

        이것이 이 모듈을 만든 이유다. 속단은 겉감에 완전히 덮여 겹쳐 누른 그림에
        한 픽셀도 드러나지 않는다. 그림을 아무리 정밀하게 비교해도 알 수 없다.
        이름으로 보면 v1 이 그대로 붙어 있는 것이 바로 보인다.
        """
        reading = self.probe.read("뽑기")
        result = game_probe.compare_worn(approved_dress, reading)
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual(len(result["wrong"]), 1)
        name, want, got = result["wrong"][0]
        self.assertEqual(name, "skirt-lining")
        self.assertEqual(want, "mint_dress_skirt_lining_v2")
        self.assertEqual(got, "mint_dress_skirt_lining_v1")

    def test_avatar_layers_are_not_reported_as_mismatch(self):
        """검사 대상이 아닌 아바타 레이어를 어긋난 것으로 보고하지 않는지 본다.

        승인 건은 원피스 하나인데 아바타에는 몸통과 머리와 구두와 리본이 함께 붙어
        있다. 전부 견주면 보고 열두 줄 중 열한 줄이 쓸모없는 줄이 된다.
        """
        reading = self.probe.read("뽑기")
        result = game_probe.compare_worn(approved_dress, reading)
        self.assertEqual(result["extra"], [])
        self.assertIn("hair-back", result["unrelated"])
        self.assertIn("shoe-body", result["unrelated"])
        self.assertTrue(any("무관" in line for line in result["lines"]))

    def test_matching_screen_says_hidden_layers_were_checked(self):
        """다 맞을 때 가려진 레이어까지 봤다고 말하는지 본다.

        그림 비교로는 할 수 없던 말이다. 무엇을 확인했는지 분명히 적어야 이 판정을
        믿고 직접 확인을 건너뛸 수 있다.
        """
        reading = self.probe.read("상점상세")
        result = game_probe.compare_worn(approved_dress, reading)
        self.assertEqual(result["status"], "match")
        self.assertTrue(any("가려진" in line for line in result["lines"]))

    def test_missing_layer_is_caught(self):
        """승인본에 있는 레이어가 게임에 없으면 잡는지 본다."""
        reading = self.probe.read("상점상세")
        extended = approved_dress + (("skirt-frill", "mint_dress_skirt_frill_v2"),)
        result = game_probe.compare_worn(extended, reading)
        self.assertEqual(result["status"], "mismatch")
        self.assertIn("skirt-frill", result["missing"])

    def test_leftover_layer_of_the_same_item_asks_for_a_person(self):
        """같은 아이템의 레이어가 승인본보다 하나 더 붙어 있으면 사람에게 넘기는지 본다.

        이전 버전의 레이어가 지워지지 않고 남은 모습이다. 더 붙어 있는 것이 잘못인지
        승인본이 덜 적힌 것인지는 그림만으로 가릴 수 없다.
        """
        reading = self.probe.read("상점상세")
        shorter = approved_dress[:-1]
        result = game_probe.compare_worn(shorter, reading)
        self.assertEqual(result["status"], "review")
        self.assertIn("lace", result["extra"])
        self.assertTrue(any("남은 것일 수 있습니다" in line for line in result["lines"]))

    def test_asset_prefix_is_found_from_approved_names(self):
        """자산 이름에서 아이템 앞머리를 뽑는지 본다."""
        head = game_probe.asset_prefix([asset for _, asset in approved_dress])
        self.assertEqual(head, "mint_dress_")

    def test_single_approved_layer_still_has_a_prefix(self):
        """승인본 레이어가 한 장일 때도 앞머리가 나오는지 본다.

        공통 앞머리를 구하는 코드는 둘 이상을 견주게 되어 있다. 한 장이면 견줄 상대가
        없어 이름 전체가 앞머리가 되는데 그대로 두면 자기 자신 말고는 아무것도 이
        아이템의 레이어로 보지 못한다.
        """
        head = game_probe.asset_prefix(["mint_dress_bodice_v2"])
        self.assertEqual(head, "mint_dress_bodice_")

    # 전후 비교

    def test_two_readings_are_compared(self):
        """같은 아이템을 두 화면에서 읽어 견주는지 본다."""
        result = game_probe.compare_readings(self.probe.read("상점상세"), self.probe.read("뽑기"))
        self.assertEqual(result["status"], "changed")
        kinds = {change["layer"]: change["kind"] for change in result["changes"]}
        self.assertEqual(kinds.get("skirt-lining"), "달라짐")

    def test_same_reading_twice_raises_no_finding(self):
        """같은 것을 두 번 읽으면 달라진 것이 없다고 하는지 본다."""
        result = game_probe.compare_readings(self.probe.read("뽑기"), self.probe.read("뽑기"))
        self.assertEqual(result["status"], "same")

    # 기록

    def test_reading_is_saved_and_read_back(self):
        """읽은 장면을 남기고 다시 읽어 같은 것이 나오는지 본다.

        다음 검사의 비교 기준이 되므로 남긴 것과 읽은 것이 어긋나면 안 된다.
        """
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "scene.json"
            original = self.probe.read("뽑기")
            game_probe.save_reading(original, target)
            again = game_probe.RecordedProbe(target).read("뽑기")
            self.assertEqual([layer.name for layer in again.worn()],
                             [layer.name for layer in original.worn()])
            self.assertEqual([layer.sprite for layer in again.worn()],
                             [layer.sprite for layer in original.worn()])

    def test_record_carries_where_it_came_from(self):
        """기록이 출처를 함께 들고 다니는지 본다.

        게임에서 읽은 것인지 손으로 만든 것인지 구분되지 않으면 본보기 결과를 실제
        게임 상태로 보고하게 된다.
        """
        reading = self.probe.read("뽑기")
        self.assertIn("기록", reading.source)
        result = game_probe.compare_worn(approved_dress, reading)
        self.assertIn("기록", result["source"])

    def test_sample_record_matches_the_item_sample(self):
        """장면 기록의 레이어 이름이 아이템 샘플과 맞는지 본다.

        둘이 어긋나면 기록은 통과하는데 실제 자산과는 이어지지 않는 상태가 된다.
        """
        payload = json.loads(scene_path.read_text(encoding="utf-8"))
        names = {layer["name"] for layer in payload["screens"]["상점상세"]["layers"]}
        dress = (Path(__file__).resolve().parents[1] / "mock" / "items" / "mint-dress.svg").read_text(encoding="utf-8")
        for name in names:
            if name == "skirt-lining":
                continue  # 끼워 넣은 사례 파일에만 있다
            self.assertIn(f'id="{name}"', dress)


if __name__ == "__main__":
    unittest.main()
