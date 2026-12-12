"""긴 공지 이미지에서 바뀐 자리를 가리는 것을 확인한다.

실제 공지 이미지는 회사 저작물이라 저장소에 담을 수 없다. 그래서 실제 이미지로 잰
성질을 흉내낸 그림을 만들어 돌린다. 흉내낼 성질은 두 가지다.

하나는 다시 저장하면서 생기는 잡음이다. 실제 두 공지를 견주니 표본의 99.1퍼센트가
차이 10 이하였고 실제 변경만 129 이상이었다. 작은 차이가 그림 전체에 깔린다.

둘은 실제 변경이 작다는 것이다. 702 x 2796 그림에서 바뀐 것은 오른쪽 위 배지
하나였다. 통째로 견주면 전체가 달라졌다고 나온다.

저장소 루트에서 python -m unittest -v tests.test_notice_region 으로 실행한다.
"""

import random
import unittest

from PIL import Image

from tracky import notice_region


def tall_banner(seed=7):
    """세로로 긴 공지 이미지를 흉내낸다. 실제와 같은 702 x 2796 으로 만든다."""
    rng = random.Random(seed)
    image = Image.new("RGB", (702, 2796))
    px = image.load()
    for y in range(image.height):
        for x in range(0, image.width, 2):
            # 분홍 계열 그라데이션에 자잘한 무늬를 얹는다
            red = 180 + (y * 7 // 100) % 60
            green = 60 + (x * 5 // 100) % 40
            blue = 120 + ((x + y) // 30) % 70
            for step in (0, 1):
                if x + step < image.width:
                    px[x + step, y] = (red, green, blue)
    for _ in range(400):
        cx, cy = rng.randrange(image.width), rng.randrange(image.height)
        for dy in range(-12, 12):
            for dx in range(-12, 12):
                x, y = cx + dx, cy + dy
                if 0 <= x < image.width and 0 <= y < image.height:
                    px[x, y] = (240, 200, 220)
    return image


def resaved(image, amount=9, seed=11):
    """같은 그림을 다시 저장한 것처럼 작은 잡음을 전체에 깐다."""
    rng = random.Random(seed)
    copy = image.copy()
    px = copy.load()
    for y in range(copy.height):
        for x in range(copy.width):
            r, g, b = px[x, y]
            px[x, y] = (
                max(0, min(255, r + rng.randint(-amount, amount))),
                max(0, min(255, g + rng.randint(-amount, amount))),
                max(0, min(255, b + rng.randint(-amount, amount))),
            )
    return copy


def with_badge(image, box=(540, 190, 660, 330), colour=(255, 255, 255)):
    """실제 배너의 배지처럼 한 자리만 확실히 바꾼다."""
    copy = image.copy()
    px = copy.load()
    for y in range(box[1], box[3]):
        for x in range(box[0], box[2]):
            px[x, y] = colour
    return copy


class NoticeRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.banner = tall_banner()

    # 잡음

    def test_resaved_image_raises_no_finding(self):
        """같은 그림을 다시 저장한 것을 바뀐 것으로 보지 않는지 본다.

        공지 이미지가 팔레트 모드 PNG다. 같은 그림을 다시 저장해도 팔레트 순서와
        양자화가 달라져 바이트가 통째로 달라진다. 그것을 변경으로 보고하면 공지를
        올릴 때마다 헛경보가 난다.
        """
        diff = notice_region.compare_images(self.banner, resaved(self.banner))
        self.assertEqual(diff.status, "match")
        self.assertEqual(diff.regions, ())
        self.assertIn("잡음", diff.reason)

    def test_whole_image_comparison_would_have_failed_here(self):
        """통째로 견주면 전체가 달라졌다고 나오는 상황인지 확인한다.

        이 테스트는 우리 코드가 아니라 전제를 확인한다. 전제가 깨지면 칸으로 가르는
        수고를 할 이유가 없어지므로 함께 박아 둔다.
        """
        from PIL import ImageChops

        noisy = resaved(self.banner)
        self.assertNotEqual(self.banner.tobytes(), noisy.tobytes())
        box = ImageChops.difference(self.banner, noisy).getbbox()
        self.assertEqual(box, (0, 0, 702, 2796))

    # 변경

    def test_badge_change_is_found_at_the_right_place(self):
        """한 자리만 바꾼 것을 그 자리로 집어내는지 본다."""
        after = with_badge(resaved(self.banner))
        diff = notice_region.compare_images(self.banner, after)
        self.assertEqual(diff.status, "changed")
        self.assertEqual(len(diff.regions), 1)
        left, top, right, bottom = diff.regions[0].box
        self.assertLessEqual(left, 540)
        self.assertGreaterEqual(right, 660)
        self.assertLessEqual(top, 190)
        self.assertGreaterEqual(bottom, 330)

    def test_change_is_described_by_where_a_person_can_find_it(self):
        """바뀐 자리를 사람이 찾아갈 수 있는 말로 적는지 본다.

        세로로 2796 픽셀인 그림에서 위쪽 오른쪽이라고만 하면 찾지 못한다. 위에서 몇
        퍼센트 지점인지 함께 적어야 스크롤해서 갈 수 있다.
        """
        after = with_badge(resaved(self.banner))
        diff = notice_region.compare_images(self.banner, after)
        lines = notice_region.describe(diff)
        self.assertTrue(any("오른쪽" in line for line in lines))
        self.assertTrue(any("%" in line for line in lines))
        self.assertTrue(any("잡음" in line for line in lines))

    def test_mostly_changed_image_asks_for_a_person(self):
        """그림 대부분이 바뀌면 다른 그림으로 보고 사람에게 넘기는지 본다.

        한 자리를 손본 것과 그림을 통째로 갈아 끼운 것은 다른 일이다. 둘을 같은 말로
        보고하면 받는 사람이 무엇을 확인해야 할지 알 수 없다.
        """
        other = tall_banner(seed=99)
        diff = notice_region.compare_images(self.banner, other)
        self.assertEqual(diff.status, "review")

    def test_different_size_is_not_compared(self):
        """크기가 다르면 같은 자리끼리 견줄 수 없다고 말하는지 본다."""
        diff = notice_region.compare_images(self.banner, self.banner.resize((351, 1398)))
        self.assertEqual(diff.status, "review")
        self.assertIn("크기가 다릅니다", diff.reason)

    def test_single_stray_cell_is_not_reported(self):
        """한 칸짜리 흔들림은 자리로 보고하지 않는지 본다.

        잡음이 한 칸에 뭉치면 문턱을 넘을 수 있다. 그것까지 보고하면 받는 사람이
        확인할 수 없는 줄이 쌓인다.
        """
        after = with_badge(self.banner, box=(100, 1000, 112, 1012))
        diff = notice_region.compare_images(self.banner, after)
        self.assertEqual(diff.regions, ())

    # 조사

    def test_subject_particle_follows_the_last_letter(self):
        """자리 이름 받침에 맞는 조사를 고르는지 본다."""
        self.assertEqual(notice_region.subject_particle("오른쪽"), "이")
        self.assertEqual(notice_region.subject_particle("왼쪽"), "이")
        self.assertEqual(notice_region.subject_particle("가운데"), "가")

    # 공지를 승인 건에 잇는 열쇠

    def test_key_comes_from_title_and_url(self):
        """본문에 글자가 없으므로 제목과 주소에서 열쇠를 뽑는지 본다.

        실제 공지 본문은 그림 한 장뿐이고 아이템 이름도 기간도 전부 그림 안에 있다.
        글로 남아 있는 것은 제목과 이미지 주소뿐이다.
        """
        key = notice_region.notice_key(
            "[뽑기] 각성 디스토피아 등장!",
            "https://app.example.invalid/content/uploads/2026/12/1218_gacha/261218_gacha_info.png",
        )
        self.assertEqual(key.kind, "뽑기")
        self.assertEqual(key.set_name, "각성 디스토피아")
        self.assertEqual(key.date_code, "1218")
        self.assertEqual(key.path_kind, "gacha")
        self.assertIsNone(key.reupload)

    def test_reupload_number_is_read(self):
        """파일 이름 끝 번호를 되올림 횟수로 읽는지 본다.

        같은 날짜 묶음에 뒷번호가 붙은 파일이 있으면 공지 이미지를 다시 올린 것이다.
        """
        key = notice_region.notice_key(
            "쿠폰 이벤트 안내",
            "https://app.example.invalid/content/uploads/2026/12/1210_coupon/261210_info_coupon_2.png",
        )
        self.assertEqual(key.reupload, 2)

    def test_appearance_and_ending_notices_are_one_set(self):
        """등장 공지와 종료 임박 공지를 같은 세트로 묶는지 본다.

        종류가 다르고 제목도 다르지만 같은 아이템 세트를 가리킨다. 따로 세면 한 세트에
        공지가 둘인 것을 모르고 서로 다른 건으로 본다.
        """
        base = "https://app.example.invalid/content/uploads/2026/12/1218_gacha/"
        opened = notice_region.notice_key("[뽑기] 각성 디스토피아 등장!", base + "261218_gacha_info.png")
        closing = notice_region.notice_key("[종료 임박] 각성 디스토피아", base + "261218_end_gacha_info.png")
        self.assertEqual(opened.set_name, closing.set_name)
        self.assertTrue(notice_region.same_set(opened, closing))

    def test_different_sets_are_not_merged(self):
        base = "https://app.example.invalid/content/uploads/2026/12/"
        one = notice_region.notice_key("[뽑기] 각성 디스토피아 등장!", base + "1218_gacha/261218_gacha_info.png")
        two = notice_region.notice_key("[뽑기] 스케이트 이브 등장!", base + "1214_gacha/261214_gacha_info.png")
        self.assertFalse(notice_region.same_set(one, two))


if __name__ == "__main__":
    unittest.main()
