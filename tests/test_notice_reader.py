"""공지 읽기와 공지 변화 감지를 확인한다.

이 테스트는 네트워크를 쓰지 않는다. 읽기 함수를 주입해 가짜 응답으로 돌린다.
외부 사이트가 바뀌거나 느려도 테스트가 흔들리면 안 되기 때문이다.

저장소 루트에서 python -m unittest -v tests.test_notice_reader 로 실행한다.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import notice_reader


class FakeResponse:
    """urlopen 이 돌려주는 응답을 흉내낸다."""

    def __init__(self, body, headers=None):
        self.body = body
        self.headers = headers or {}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeServer:
    """조건부 요청에 답하는 서버를 흉내낸다. 받은 요청 머리를 기록해 둔다.

    이 서버는 캐시 동작을 확인하기 위한 것이다. 가진 표식이 지금 파일과 맞으면 304로
    답하고 아니면 내용을 내려 준다. 실제 CloudFront 가 하는 것과 같은 규칙이다.
    """

    def __init__(self, body, etag):
        self.body = body
        self.etag = etag
        self.requests = []

    def serve(self, url, timeout=15.0, etag=None, since=None):
        self.requests.append({"etag": etag, "since": since})
        if etag is not None and etag == self.etag:
            raise HTTPError(url, 304, "Not Modified", {}, None)
        return FakeResponse(self.body, {"ETag": self.etag, "Last-Modified": "Thu, 10 Dec 2026 06:56:57 GMT"})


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

    # 캐시와 덮어쓰기

    def test_cached_image_is_asked_again_with_its_mark(self):
        """캐시가 있어도 서버에 다시 묻는지, 물을 때 가진 표식을 보내는지 본다.

        캐시가 있다고 그냥 넘기면 같은 주소에 덮어쓴 변경을 영원히 놓친다. 그 경우가
        이 도구가 잡아야 하는 것이므로 캐시는 묻지 않을 이유가 되지 못한다.
        """
        server = FakeServer(b"banner bytes", '"aaa111"')
        with patch.object(notice_reader, "_get", server.serve):
            first = notice_reader.observe_image(gacha_image)
            second = notice_reader.observe_image(gacha_image)
        self.assertEqual(len(server.requests), 2)
        self.assertIsNone(server.requests[0]["etag"])
        self.assertEqual(server.requests[1]["etag"], '"aaa111"')
        self.assertEqual(first.digest, second.digest)
        self.assertIsNone(second.error)

    def test_unchanged_server_answers_from_cache_without_bytes(self):
        """서버가 안 바뀌었다고 답하면 캐시로 같은 해시를 내는지 본다."""
        server = FakeServer(b"banner bytes", '"aaa111"')
        with patch.object(notice_reader, "_get", server.serve):
            first = notice_reader.observe_image(gacha_image)
            second = notice_reader.observe_image(gacha_image)
        self.assertEqual(second.digest, first.digest)
        self.assertEqual(second.size, len(b"banner bytes"))

    def test_overwrite_at_the_same_url_is_caught_though_cached(self):
        """주소가 그대로인데 내용만 바뀐 것을 캐시가 있어도 잡는지 본다.

        고치기 전에는 캐시를 먼저 읽고 끝내서 이 경우를 놓쳤다. 주소가 열쇠라 주소가
        같으면 캐시가 계속 맞았기 때문이다.
        """
        server = FakeServer(b"first version", '"aaa111"')
        with patch.object(notice_reader, "_get", server.serve):
            before = notice_reader.observe_image(gacha_image)
            server.body, server.etag = b"overwritten version", '"bbb222"'
            after = notice_reader.observe_image(gacha_image)
        self.assertNotEqual(before.digest, after.digest)
        self.assertEqual(after.size, len(b"overwritten version"))

    def test_read_failure_is_not_answered_from_cache(self):
        """서버를 못 읽었을 때 캐시로 답하지 않고 못 읽었다고 적는지 본다.

        지금 상태를 모르는 것과 안 바뀐 것은 다르다. 캐시로 답하면 읽지도 못한 것을
        확인한 것처럼 보고하게 된다.
        """
        server = FakeServer(b"banner bytes", '"aaa111"')
        with patch.object(notice_reader, "_get", server.serve):
            notice_reader.observe_image(gacha_image)

        def refuse(url, timeout=15.0, etag=None, since=None):
            raise URLError("connection refused")

        with patch.object(notice_reader, "_get", refuse):
            result = notice_reader.observe_image(gacha_image)
        self.assertIsNone(result.digest)
        self.assertIn("URLError", result.error)

    def test_one_off_failure_is_retried_before_reporting(self):
        """한 번 실패한 읽기를 다시 시도하는지 본다.

        실제로 돌려 보니 멀쩡한 주소가 가끔 한 번 실패했다. 그 한 번을 못 읽었다고
        보고하면 사람이 가서 확인하는데 실제로는 아무 문제가 없다.
        """
        calls = []

        def flaky(url, timeout=15.0, etag=None, since=None):
            calls.append(url)
            if len(calls) == 1:
                raise URLError("timed out")
            return FakeResponse(b"banner bytes", {"ETag": '"aaa111"'})

        with patch.object(notice_reader, "_get", flaky):
            result = notice_reader.observe_image(gacha_image)
        self.assertEqual(len(calls), 2)
        self.assertIsNone(result.error)
        self.assertEqual(result.size, len(b"banner bytes"))

    def test_missing_image_is_not_retried(self):
        """404 는 다시 묻지 않고 한 번에 끝내는지 본다.

        서버가 없다고 답한 것은 다시 물어도 같다. 되풀이해서 묻는 것은 상대 서버에
        실례이고 결과도 달라지지 않는다.
        """
        calls = []

        def missing(url, timeout=15.0, etag=None, since=None):
            calls.append(url)
            raise HTTPError(url, 404, "Not Found", {}, None)

        with patch.object(notice_reader, "_get", missing):
            result = notice_reader.observe_image(gacha_image)
        self.assertEqual(len(calls), 1)
        self.assertIn("404", result.error)


if __name__ == "__main__":
    unittest.main()
