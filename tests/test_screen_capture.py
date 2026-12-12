"""게임 화면 캡처를 전후로 견주는 것을 확인한다.

실제 캡처는 저장소에 담지 않는다. 게임 화면에도 회사 저작물이 들어 있다. 대신 실제
캡처로 잰 성질을 흉내낸 그림으로 돌린다.

흉내낼 성질은 셋이다. 아바타가 선 자리와 자세가 캡처마다 고정이라는 것, JPEG로 저장해
작은 잡음이 전체에 깔린다는 것, 재화 수량처럼 내용과 무관하게 매번 달라지는 자리가
있다는 것이다.

저장소 루트에서 python -m unittest -v tests.test_screen_capture 으로 실행한다.
"""

import json
import random
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tracky import screen_capture


def game_screen(outfit=(180, 60, 90), counter=0, seed=3):
    """옷장 화면을 흉내낸다. 선반 격자와 아래에 선 아바타다."""
    rng = random.Random(seed)
    image = Image.new("RGB", (1080, 2340), (250, 225, 235))
    px = image.load()
    # 선반 격자. 캡처마다 같은 자리에 있다
    for row in range(5):
        for col in range(5):
            x0, y0 = 40 + col * 200, 60 + row * 210
            tone = (200 + row * 8, 190 + col * 9, 215)
            for y in range(y0, y0 + 150):
                for x in range(x0, x0 + 150):
                    px[x, y] = tone
    # 아바타. 머리는 늘 같은 자리, 몸통만 옷 색을 따른다
    for y in range(1300, 1600):
        for x in range(430, 650):
            px[x, y] = (255, 228, 215)
    for y in range(1620, 1900):
        for x in range(420, 660):
            px[x, y] = outfit
    # 재화 줄. 내용과 무관하게 바뀐다
    for y in range(100, 190):
        for x in range(700 + counter * 30, 760 + counter * 30):
            px[x, y] = (40, 40, 40)
    return image


def jpeg_noise(image, amount=6, seed=5):
    """JPEG로 저장한 것처럼 작은 잡음을 전체에 깐다."""
    rng = random.Random(seed)
    copy = image.copy()
    px = copy.load()
    for y in range(0, copy.height, 2):
        for x in range(0, copy.width, 2):
            r, g, b = px[x, y]
            shift = rng.randint(-amount, amount)
            px[x, y] = (max(0, min(255, r + shift)),
                        max(0, min(255, g + shift)),
                        max(0, min(255, b + shift)))
    return copy


class ScreenCaptureTests(unittest.TestCase):
    def setUp(self):
        self.closet = screen_capture.Screen(
            slot="game-closet", label="옷장", ignore=((700, 100, 1080, 190),))
        self.base = game_screen()

    # 고정된 자세

    def test_same_screen_captured_twice_raises_no_finding(self):
        """같은 화면을 두 번 찍은 것을 바뀐 것으로 보지 않는지 본다.

        캡처마다 JPEG 잡음이 깔린다. 그것을 변경으로 보고하면 찍을 때마다 헛경보가 난다.
        """
        result = screen_capture.compare(self.base, jpeg_noise(self.base), self.closet)
        self.assertEqual(result.status, "match")
        self.assertEqual(result.regions, ())

    def test_outfit_change_is_found_at_the_body(self):
        """옷만 갈아입힌 것을 몸통 자리로 집어내는지 본다.

        실제 캡처로 재어 보니 머리 영역은 문턱을 넘는 픽셀이 0.37퍼센트였고 몸통은
        34.22퍼센트였다. 자세가 고정이라 바뀐 자리만 달라진다.
        """
        after = jpeg_noise(game_screen(outfit=(40, 40, 50)))
        result = screen_capture.compare(self.base, after, self.closet)
        self.assertEqual(result.status, "changed")
        self.assertEqual(len(result.regions), 1)
        left, top, right, bottom = result.regions[0].box
        self.assertLessEqual(top, 1620)
        self.assertGreaterEqual(bottom, 1890)
        self.assertLessEqual(left, 430)
        self.assertGreaterEqual(right, 650)

    def test_head_does_not_move_when_outfit_changes(self):
        """옷을 갈아입혀도 머리 자리가 바뀐 것으로 나오지 않는지 본다."""
        after = jpeg_noise(game_screen(outfit=(40, 40, 50)))
        result = screen_capture.compare(self.base, after, self.closet)
        for region in result.regions:
            self.assertGreater(region.box[3], 1600,
                               "머리 자리가 바뀐 것으로 나왔습니다")

    # 덮고 보는 자리

    def test_currency_row_is_covered(self):
        """재화 수량이 달라진 것을 변경으로 보고하지 않는지 본다.

        뽑기를 돌리면 수량이 바뀌는데 공지 내용과는 무관하다. 덮지 않으면 캡처를 찍을
        때마다 바뀌었다고 보고한다.
        """
        after = jpeg_noise(game_screen(counter=5))
        result = screen_capture.compare(self.base, after, self.closet)
        self.assertEqual(result.status, "match")

    def test_covering_is_said_out_loud(self):
        """무엇을 덮고 보았는지 보고에 적는지 본다.

        덮은 자리는 검사하지 않은 자리다. 적지 않으면 전부 확인한 것으로 읽힌다.
        """
        after = jpeg_noise(game_screen(outfit=(40, 40, 50)))
        result = screen_capture.compare(self.base, after, self.closet)
        self.assertTrue(any("덮고 보았습니다" in line for line in result.lines))

    def test_covering_does_not_shift_the_rest(self):
        """덮은 자리 때문에 나머지 좌표가 밀리지 않는지 본다.

        잘라내면 아래 내용이 위로 올라와 바뀐 자리의 좌표가 어긋난다. 덮어야 자리가
        그대로 남는다.
        """
        covered = screen_capture.blank_out(self.base, ((700, 100, 1080, 190),))
        self.assertEqual(covered.size, self.base.size)
        self.assertEqual(covered.getpixel((500, 1700)), self.base.getpixel((500, 1700)))
        self.assertEqual(covered.getpixel((800, 150)), (0, 0, 0))

    # 잘못 찍은 캡처

    def test_different_screen_asks_for_a_person(self):
        """다른 화면을 찍어 놓고 견주면 사람에게 넘기는지 본다.

        전부 바뀌었다고 보고하면 받는 사람이 무엇을 봐야 할지 알 수 없다.
        """
        other = Image.new("RGB", (1080, 2340), (10, 10, 40))
        result = screen_capture.compare(self.base, other, self.closet)
        self.assertEqual(result.status, "review")
        self.assertIn("같은 화면", result.reason)

    def test_different_device_size_is_refused(self):
        """다른 크기로 찍은 캡처를 견주지 않는지 본다.

        덮을 자리를 기기 해상도로 재어 두었으므로 크기가 다르면 엉뚱한 자리를 덮는다.
        """
        small = self.base.resize((540, 1170))
        result = screen_capture.compare(self.base, small, self.closet)
        self.assertEqual(result.status, "review")
        self.assertIn("크기가 다릅니다", result.reason)

    # 화면 목록

    def test_catalog_loads_the_real_screens(self):
        """적어 둔 화면 규칙을 읽는지 본다."""
        screens = screen_capture.load_screens()
        self.assertIn("game-closet", screens)
        self.assertIn("game-gacha-list", screens)
        self.assertTrue(screens["game-gacha-list"].ignore)

    def test_every_screen_says_why_it_covers(self):
        """덮는 자리가 있는 화면은 왜 덮는지 적어 두었는지 본다.

        적어 두지 않으면 나중에 그 띠가 무엇이었는지 아무도 모른다.
        """
        payload = json.loads(screen_capture.catalog_path.read_text(encoding="utf-8"))
        for entry in payload["screens"]:
            if entry.get("ignore"):
                self.assertTrue(entry.get("note"), f"{entry['slot']}에 설명이 없습니다")

    def test_channel_catalog_marks_what_is_text(self):
        """자리마다 무엇이 글이고 무엇이 그림인지 적어 두었는지 본다.

        같은 사실이 어떤 자리에서는 글이고 어떤 자리에서는 그림이다. 기간을 바꾸면 글인
        쪽은 쉽게 고쳐지고 그림인 쪽은 다시 그려야 해서 남는다. 그 구분이 없으면 어느
        자리를 더 봐야 하는지 알 수 없다.
        """
        path = Path(__file__).resolve().parents[1] / "mock" / "channels.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        slots = 0
        for channel in payload["channels"]:
            for surface in channel["surfaces"]:
                slots += 1
                self.assertIn(surface["observe"], {"api", "capture", "public-page"})
                self.assertTrue(surface["carries"])
                for value in surface["carries"].values():
                    self.assertIn(value, {"text", "image"})
        self.assertGreaterEqual(slots, 8)

    def test_period_is_text_in_game_and_image_on_the_homepage(self):
        """기간이 자리마다 다르게 담긴다는 것을 적어 두었는지 본다.

        이것이 어긋남이 숨는 자리다. 실제로 확인한 사실이므로 샘플에 남아 있어야 한다.
        """
        path = Path(__file__).resolve().parents[1] / "mock" / "channels.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        found = {}
        for channel in payload["channels"]:
            for surface in channel["surfaces"]:
                for field, kind in surface["carries"].items():
                    if "기간" in field:
                        found[surface["slot"]] = kind
        self.assertEqual(found.get("game-gacha-list"), "text")
        self.assertEqual(found.get("home-notice-detail"), "image")


if __name__ == "__main__":
    unittest.main()
