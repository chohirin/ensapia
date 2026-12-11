"""공지 읽기와 공지 변화 감지를 확인한다.

이 테스트는 네트워크를 쓰지 않는다. 읽기 함수를 주입해 가짜 응답으로 돌린다.
외부 사이트가 바뀌거나 느려도 테스트가 흔들리면 안 되기 때문이다.

저장소 루트에서 python -m unittest -v test_notice_reader 로 실행한다.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import notice_reader


def notice_payload(notice_id, title, published, modified, image_urls):
    body = "".join(f'<img src="{url}" alt="">' for url in image_urls)
    return {
        "id": notice_id,
        "date": published,
        "modified": modified,
        "title": {"rendered": title},
        "link": f"https://example.invalid/{notice_id}/",
        "content": {"rendered": body},
    }


class FakeSite:
    """공개 목록과 이미지를 흉내낸다. 이미지 내용을 바꿔 가며 상황을 만든다."""

    def __init__(self, notices, images):
        self.notices = notices
        self.images = images
        self.image_reads = []

    def fetch(self, url):
        return self.notices

    def download(self, url):
        self.image_reads.append(url)
        if url not in self.images:
            raise FileNotFoundError(url)
        return self.images[url], "Thu, 10 Dec 2026 06:56:57 GMT"


gacha_image = "https://app.example.invalid/content/uploads/2026/12/1218_gacha/261218_gacha_info.png"
later_image = "https://app.example.invalid/content/uploads/2026/12/1220_gacha/261220_gacha_info.png"


class NoticeReaderTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        patcher = patch.object(notice_reader, "cache_dir", self.root / "cache")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.record_path = self.root / "notice-records.json"

        self.site = FakeSite(
            notices=[
                notice_payload(1, "[뽑기] 각성 디스토피아 등장!",
                               "2026-12-10T16:02:38", "2026-12-10T16:02:41", [gacha_image]),
                notice_payload(2, "쿠폰 이벤트 안내",
                               "2026-12-09T10:40:56", "2026-12-09T14:22:46", []),
            ],
            images={gacha_image: b"first version of the banner",
                    later_image: b"a different banner entirely"},
        )

    def read(self):
        return notice_reader.read_notices(
            limit=5, fetch=self.site.fetch, download=self.site.download
        )

    def snapshot(self, notices, checked_at):
        return notice_reader.save_records(notices, self.record_path, checked_at)

    # 읽기

    def test_notice_and_image_are_read(self):
        notices = self.read()
        self.assertEqual(len(notices), 2)
        first = notices[0]
        self.assertEqual(first.title, "[뽑기] 각성 디스토피아 등장!")
        self.assertEqual(len(first.images), 1)
        self.assertEqual(first.images[0].url, gacha_image)
        self.assertEqual(first.images[0].size, len(b"first version of the banner"))
        self.assertIsNotNone(first.images[0].digest)

    def test_proxy_prefix_is_stripped(self):
        """중간 서비스를 거친 주소에서 원본 주소를 꺼내는지 본다.

        같은 그림이 중간 서비스 주소와 원본 주소로 두 번 들어오면 서로 다른 이미지로
        세어 버린다. 주소를 원본으로 맞춰야 같은 것을 같다고 말할 수 있다.
        """
        proxied = "https://i0.wp.com/app.example.invalid/x.png?ssl=1"
        self.assertEqual(notice_reader._origin(proxied), "https://app.example.invalid/x.png")

    def test_unreadable_image_is_recorded_not_skipped(self):
        """이미지를 읽지 못하면 조용히 넘기지 않고 못 읽었다고 적는지 본다."""
        self.site.notices.append(
            notice_payload(3, "깨진 이미지", "2026-12-08T09:00:00", "2026-12-08T09:00:00",
                           ["https://app.example.invalid/missing.png"])
        )
        notices = self.read()
        broken = next(n for n in notices if n.notice_id == 3)
        self.assertIsNone(broken.images[0].digest)
        self.assertIn("FileNotFoundError", broken.images[0].error)

    # 기록

    def test_record_holds_no_image_bytes(self):
        """저장소에 남기는 기록에 그림이 들어가지 않는지 본다.

        저장소가 공개이므로 회사의 공지 이미지를 커밋하면 저작물을 다시 배포하는 것이 된다.
        기록에는 주소와 해시와 시각만 남아야 한다.
        """
        record = self.snapshot(self.read(), "2026-12-10T18:00:00+09:00")
        raw = self.record_path.read_bytes()
        self.assertNotIn(b"first version of the banner", raw)
        image = record["notices"]["1"]["images"][0]
        self.assertEqual(set(image), {"url", "digest", "size", "last_modified", "error"})

    # 변화 감지

    def test_overwritten_image_at_the_same_url_is_caught(self):
        """같은 주소인데 내용이 바뀐 경우를 잡는지 본다. 덮어쓴 것이다."""
        before = self.snapshot(self.read(), "2026-12-10T18:00:00+09:00")
        self.site.images[gacha_image] = b"a corrected version of the banner"
        after = notice_reader.save_records(
            self.read(), self.root / "after.json", "2026-12-10T19:00:00+09:00"
        )
        findings = notice_reader.compare_records(before, after)
        kinds = [finding["kind"] for finding in findings]
        self.assertIn("이미지 덮어쓰기", kinds)
        overwritten = next(f for f in findings if f["kind"] == "이미지 덮어쓰기")
        self.assertIn(gacha_image, overwritten["reason"])

    def test_replaced_image_url_is_caught(self):
        """공지가 다른 주소의 이미지를 가리키게 된 경우를 잡는지 본다."""
        before = self.snapshot(self.read(), "2026-12-10T18:00:00+09:00")
        self.site.notices[0] = notice_payload(
            1, "[뽑기] 각성 디스토피아 등장!",
            "2026-12-10T16:02:38", "2026-12-11T09:00:00", [later_image]
        )
        after = notice_reader.save_records(
            self.read(), self.root / "after.json", "2026-12-11T09:10:00+09:00"
        )
        kinds = [finding["kind"] for finding in notice_reader.compare_records(before, after)]
        self.assertIn("이미지 교체", kinds)
        self.assertIn("이미지 제거", kinds)
        self.assertIn("공지 수정", kinds)

    def test_new_and_removed_notices_are_caught(self):
        before = self.snapshot(self.read(), "2026-12-10T18:00:00+09:00")
        self.site.notices = [
            notice_payload(3, "새 이벤트", "2026-12-11T10:00:00", "2026-12-11T10:00:00", [])
        ]
        after = notice_reader.save_records(
            self.read(), self.root / "after.json", "2026-12-11T10:05:00+09:00"
        )
        findings = notice_reader.compare_records(before, after)
        kinds = {finding["kind"] for finding in findings}
        self.assertIn("새 공지", kinds)
        self.assertIn("공지 내려감", kinds)

    def test_unchanged_site_raises_no_finding(self):
        """아무것도 바뀌지 않았는데 헛경보가 나지 않는지 본다."""
        before = self.snapshot(self.read(), "2026-12-10T18:00:00+09:00")
        after = notice_reader.save_records(
            self.read(), self.root / "after.json", "2026-12-10T19:00:00+09:00"
        )
        self.assertEqual(notice_reader.compare_records(before, after), [])

    def test_first_run_has_nothing_to_compare(self):
        empty = notice_reader.load_records(self.root / "does-not-exist.json")
        after = self.snapshot(self.read(), "2026-12-10T18:00:00+09:00")
        findings = notice_reader.compare_records(empty, after)
        self.assertTrue(all(finding["kind"] == "새 공지" for finding in findings))


if __name__ == "__main__":
    unittest.main()
