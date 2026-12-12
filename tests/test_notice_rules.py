"""공지 목록만 읽고 잡히는 결함을 확인한다.

네트워크를 쓰지 않는다. 실제 공지 500건에서 찾은 모양을 그대로 흉내낸 자료로 돌린다.
흉내내는 것이 아니라 실제로 본 것을 줄여 적은 것이다.

저장소 루트에서 python -m unittest -v tests.test_notice_rules 으로 실행한다.
"""

import unittest
from datetime import timedelta

from tracky import notice_rules


def notice(notice_id, title, date, modified=None):
    return {
        "id": notice_id,
        "title": {"rendered": title},
        "date": date,
        "modified": modified or date,
        "link": f"https://example.invalid/{notice_id}/",
    }


class InternalCodeTests(unittest.TestCase):
    def test_internal_code_in_a_public_title_is_caught(self):
        """내부 코드가 공개 제목에 남은 것을 잡는지 본다.

        실제 공지 500건 중 열두 건이 이 상태로 올라가 있다. 같은 제목이 코드 없이
        올라간 공지도 따로 있어 코드 쪽이 실수라는 것을 알 수 있다.
        """
        found = notice_rules.check_internal_code([
            notice(1, "260723_DF [드림페스티벌] 디자이너 메시지 5", "2026-07-10T11:11:00"),
        ])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "내부 코드 노출")
        self.assertIn("260723_DF", found[0].detail)

    def test_clean_title_raises_no_finding(self):
        """같은 제목이 코드 없이 올라간 것은 걸리지 않는지 본다."""
        found = notice_rules.check_internal_code([
            notice(2, "[드림페스티벌] 디자이너 메시지 5", "2025-12-17T12:26:00"),
        ])
        self.assertEqual(found, [])

    def test_ordinary_dates_in_titles_are_not_mistaken_for_codes(self):
        """제목에 든 날짜나 숫자를 내부 코드로 잘못 보지 않는지 본다.

        공지 제목에는 날짜와 수량이 자주 들어간다. 그것까지 잡으면 헛경보가 쌓여
        진짜 코드가 묻힌다.
        """
        found = notice_rules.check_internal_code([
            notice(3, "[뽑기] 각성 디스토피아 등장!", "2026-12-10T16:02:38"),
            notice(4, "12월 홀리데이 스케줄 2026 안내", "2026-12-01T10:00:00"),
            notice(5, "최대 뽑기 티켓 14장 GET", "2026-11-19T10:00:00"),
        ])
        self.assertEqual(found, [])

    def test_file_name_in_a_title_is_caught(self):
        found = notice_rules.check_internal_code([
            notice(6, "이벤트 안내 banner_final.png", "2026-05-01T10:00:00"),
        ])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "파일 이름 노출")


class DuplicateTests(unittest.TestCase):
    def test_same_title_minutes_apart_is_caught(self):
        """같은 제목이 몇 분 간격으로 올라간 것을 잡는지 본다.

        실제로 결제 이벤트 공지가 1분 간격으로 네 건 올라가 있다.
        """
        found = notice_rules.check_duplicates([
            notice(11813, "결제 이벤트", "2026-09-30T11:29:00"),
            notice(11815, "결제 이벤트", "2026-09-30T11:30:00"),
            notice(11816, "결제 이벤트", "2026-09-30T11:31:00"),
        ])
        self.assertEqual(len(found), 2)
        self.assertIn("1분 전에 이미 올라갔습니다", found[0].detail)

    def test_recurring_event_months_apart_is_not_a_duplicate(self):
        """몇 달 간격으로 되풀이되는 행사 공지를 중복으로 보지 않는지 본다.

        제목만 세면 정상인 것까지 잡는다. 같은 행사가 해마다 열리기 때문이다.
        간격을 함께 보아야 한다.
        """
        found = notice_rules.check_duplicates([
            notice(3220, "[종료 임박] 데굴데굴 주사위 종료 임박!", "2025-06-05T10:27:00"),
            notice(6515, "[종료 임박] 데굴데굴 주사위 종료 임박!", "2026-02-19T11:35:00"),
            notice(11330, "[종료 임박] 데굴데굴 주사위 종료 임박!", "2026-09-07T08:40:00"),
        ])
        self.assertEqual(found, [])

    def test_the_first_posting_is_not_blamed(self):
        """먼저 올라간 것이 아니라 나중에 올라간 것을 짚는지 본다.

        고쳐야 하는 쪽은 나중에 올라간 것이다. 먼저 올라간 것을 짚으면 엉뚱한 공지를
        지우게 된다.
        """
        found = notice_rules.check_duplicates([
            notice(100, "재입고 안내", "2026-01-01T10:00:00"),
            notice(200, "재입고 안내", "2026-01-01T10:04:00"),
        ])
        self.assertEqual(found[0].notice_id, 200)
        self.assertIn("100번", found[0].detail)


class LateEditTests(unittest.TestCase):
    def test_autosave_within_a_minute_is_not_a_signal(self):
        """올린 직후 몇 초 차이를 사람의 수정으로 보지 않는지 본다.

        실제 공지 500건 중 69.8퍼센트가 1분 이내에 수정 시각이 찍힌다. 워드프레스가
        스스로 저장한 것이다. 이것을 신호로 보면 네 건에 세 건이 걸려 쓸모가 없다.
        """
        found = notice_rules.check_late_edits([
            notice(1, "[뽑기] 각성 디스토피아 등장!", "2026-12-10T16:02:38", "2026-12-10T16:02:41"),
        ])
        self.assertEqual(found, [])

    def test_edit_a_day_later_is_a_signal(self):
        """하루가 지나 고친 것은 신호로 보는지 본다.

        하루가 지났으면 게임 안내와 SNS는 이미 나간 뒤다. 같이 고쳐졌는지 봐야 한다.
        """
        found = notice_rules.check_late_edits([
            notice(2, "[종료 임박] 각성 디스토피아", "2026-12-08T16:04:18", "2026-12-11T16:04:18"),
        ])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "게시 후 수정")
        self.assertIn("3일", found[0].detail)

    def test_edit_within_the_same_day_is_not_a_signal(self):
        """같은 하루 안에 고친 것은 신호로 보지 않는지 본다.

        그날 안에 고친 것은 다른 자리가 아직 나가기 전일 수 있다. 문턱을 하루로 둔
        이유가 이것이다.
        """
        found = notice_rules.check_late_edits([
            notice(3, "[뽑기] 각성 디스토피아 등장!", "2026-12-10T16:02:38", "2026-12-11T14:32:38"),
        ])
        self.assertEqual(found, [])

    def test_scheduled_posting_is_not_a_signal(self):
        """예약 발행을 수정으로 보지 않는지 본다.

        실제 공지 500건 중 22건은 수정 시각이 게시 시각보다 빠르다. 미리 써 두고
        예약한 것이다. 간격이 음수라 문턱에 걸리지 않아야 한다.
        """
        found = notice_rules.check_late_edits([
            notice(3, "콜라보 이벤트 진행 중!", "2026-06-29T00:00:00", "2026-06-26T10:24:00"),
        ])
        self.assertEqual(found, [])


class SeparationTests(unittest.TestCase):
    def setUp(self):
        self.notices = [
            notice(1, "260723_DF [드림페스티벌] DAY1 재입고 예고", "2025-12-04T16:38:00"),
            notice(2, "결제 이벤트", "2026-09-30T11:29:00"),
            notice(3, "결제 이벤트", "2026-09-30T11:30:00"),
            notice(4, "[뽑기] 각성 디스토피아 등장!", "2026-12-07T16:02:38", "2026-12-11T14:32:38"),
            notice(5, "평범한 공지", "2026-11-01T10:00:00"),
        ]

    def test_defects_and_signals_are_kept_apart(self):
        """고쳐야 할 것과 훑어야 할 것을 갈라 두는지 본다.

        섞어서 한 더미로 보고하면 받는 사람이 무엇부터 할지 알 수 없다. 내부 코드가
        남은 것은 고치는 일이고 공지를 고친 것은 다른 자리를 보러 가는 일이다.
        """
        result = notice_rules.check_all(self.notices)
        self.assertEqual(len(result["defects"]), 2)
        self.assertEqual(len(result["signals"]), 1)
        self.assertEqual(result["checked"], 5)
        for item in result["defects"]:
            self.assertIn(item.rule, notice_rules.defect_rules)

    def test_summary_says_both_numbers(self):
        result = notice_rules.check_all(self.notices)
        lines = " ".join(notice_rules.summarise(result))
        self.assertIn("공지 5건", lines)
        self.assertIn("고쳐야 할 것 2건", lines)
        self.assertIn("1건", lines)

    def test_clean_list_says_nothing_to_fix(self):
        result = notice_rules.check_all([notice(9, "평범한 공지", "2026-11-01T10:00:00")])
        self.assertEqual(result["defects"], [])
        self.assertIn("고쳐야 할 것은 없습니다.", notice_rules.summarise(result))

    def test_finding_carries_the_link(self):
        """찾은 것이 공지 주소를 들고 다니는지 본다.

        보고를 받은 사람이 바로 가서 봐야 하므로 주소가 없으면 다시 찾아야 한다.
        """
        result = notice_rules.check_all(self.notices)
        for item in result["defects"]:
            self.assertTrue(item.link)


if __name__ == "__main__":
    unittest.main()
