"""공식 정보 사이트에서 공지를 읽고 공지 이미지가 바뀌었는지 가린다.

조사 결과 포켓트윈의 공지는 앱 없이 읽을 수 있다. 공식 정보 사이트가 워드프레스로
운영되고 공개 목록을 제공하며, 공지 본문에 공지 이미지 주소가 들어 있다. 유니티
빌드나 앱 분해가 필요하지 않다.

이미지는 저장소에 담지 않는다. 저장소가 공개이므로 회사의 공지 이미지를 커밋하면
저작물을 다시 배포하는 것이 된다. 검수에 필요한 것은 그림이 아니라 그림이 바뀌었는지
여부이므로, 주소와 해시와 시각만 기록한다. 내려받은 파일은 저장소 밖에 캐시한다.

수집 정책도 확인했다. 대상 사이트의 robots.txt는 관리자 경로만 막고 사이트 지도를
공개한다. 공개된 공지 목록을 읽는 것은 막혀 있지 않다. 그래도 한 번에 많이 읽지 않는다.

캐시를 먼저 보고 끝내지는 않는다. 공지 이미지는 같은 주소에 덮어쓰이는 경우가 있어서
캐시가 있다고 넘기면 그 변경을 영원히 놓친다. 대신 가진 ETag를 함께 보내 서버에게
바뀌었는지 묻는다. 안 바뀌었으면 서버가 304로 답하고 바이트는 오지 않으므로 캐시를
쓰면서도 변경을 놓치지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError


# 공식 정보 사이트의 공개 공지 목록이다.
notice_api = "https://pockettwin-info.com/wp-json/wp/v2/posts"

# 한 번에 읽는 공지 수. 많이 읽을 이유가 없다.
default_limit = 10

# 이미지 한 장을 읽어 보는 횟수. 실제로 돌려 보니 멀쩡한 주소가 가끔 한 번 실패한다.
# 그 한 번을 못 읽었다고 보고하면 사람이 가서 확인하는데 실제로는 아무 문제가 없다.
read_attempts = 2

# 요청을 보낼 때 밝히는 이름. 사람을 식별하는 정보를 넣지 않는다.
client_name = "pokecolo-twin-inspection-agent/0.1"

# 내려받은 이미지를 두는 자리. 저장소 안이지만 무시 목록에 올린다.
cache_dir = Path(__file__).resolve().parent / ".notice-cache"

# 저장소에 남기는 기록. 주소와 해시와 시각만 들어간다.
record_path = Path(__file__).resolve().parent / "mock" / "notice-records.json"

# 이미지 주소를 거치는 중간 서비스. 원본 주소를 꺼내 쓴다.
proxy_prefix = re.compile(r"^https?://i\d\.wp\.com/")

# 이미지를 못 읽었을 때 붙이는 이름. 내용이 바뀐 것과 섞이면 안 된다.
unreadable_kind = "이미지 확인 불가"

image_pattern = re.compile(r'<img[^>]+src="([^"]+)"')


@dataclass(frozen=True)
class NoticeImage:
    """공지에 실린 이미지 한 장의 관측 기록. 그림 자체는 담지 않는다."""

    url: str
    digest: str | None
    size: int | None
    last_modified: str | None
    error: str | None = None


@dataclass(frozen=True)
class Notice:
    """공지 한 건."""

    notice_id: int
    title: str
    published: str
    modified: str
    link: str
    images: tuple[NoticeImage, ...]


def _origin(url: str) -> str:
    """중간 서비스를 거친 주소에서 원본 주소를 꺼낸다."""
    stripped = proxy_prefix.sub("", url.split("?")[0])
    if stripped.startswith("http"):
        return stripped
    return "https://" + stripped


def _get(url: str, timeout: float = 15.0, etag: str | None = None, since: str | None = None):
    """주소를 읽는다. 가진 표식을 함께 보내면 서버가 안 바뀌었을 때 304로 답한다."""
    headers = {"User-Agent": client_name}
    if etag:
        headers["If-None-Match"] = etag
    if since:
        headers["If-Modified-Since"] = since
    request = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(request, timeout=timeout)


def fetch_json(url: str, timeout: float = 15.0):
    with _get(url, timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_notices(limit: int = default_limit, fetch=fetch_json) -> tuple[dict, ...]:
    """공개 목록에서 공지를 읽는다. 본문과 시각만 받아 온다."""
    fields = "id,date,modified,title,link,content"
    return tuple(fetch(f"{notice_api}?per_page={limit}&_fields={fields}"))


def _strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def _cache_paths(origin: str) -> tuple[Path, Path]:
    """주소 하나에 딸린 캐시 파일과 표식 파일의 자리를 돌려준다."""
    key = hashlib.sha256(origin.encode("utf-8")).hexdigest()[:24]
    return cache_dir / (key + ".bin"), cache_dir / (key + ".json")


def archive_path(digest: str) -> Path:
    """내용별 보관 자리. 주소별 캐시는 덮어쓰이므로 이전 그림은 여기서만 찾을 수 있다."""
    return cache_dir / "by-digest" / (digest + ".bin")


def _archive(raw: bytes) -> str:
    """받은 그림을 내용별로 보관하고 해시를 돌려준다."""
    digest = hashlib.sha256(raw).hexdigest()
    path = archive_path(digest)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return digest


def read_archive(digest: str | None) -> bytes | None:
    if not digest or not archive_path(digest).exists():
        return None
    return archive_path(digest).read_bytes()


def _read_marks(stamp: Path) -> dict:
    if not stamp.exists():
        return {}
    try:
        return json.loads(stamp.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def observe_image(url: str, download=None) -> NoticeImage:
    """이미지가 바뀌었는지 서버에 물어 해시와 크기와 갱신 시각을 기록한다.

    캐시가 있어도 그냥 믿지 않는다. 가진 ETag를 보내 바뀌었는지 묻고, 서버가 304로
    답할 때만 캐시를 쓴다. 캐시만 보면 같은 주소에 덮어쓴 변경을 놓치는데 그것이
    이 도구가 잡아야 하는 경우다. 그림 자체는 저장소 밖에 둔다.
    """
    origin = _origin(url)
    cached, stamp = _cache_paths(origin)
    if download is not None:
        try:
            raw, last_modified = download(origin)
        except Exception as error:  # 주입한 읽기가 실패해도 검사를 멈추지 않는다
            return NoticeImage(origin, None, None, None, f"{type(error).__name__}: {error}")
        return NoticeImage(origin, hashlib.sha256(raw).hexdigest(), len(raw), last_modified)

    marks = _read_marks(stamp)
    raw = last_modified = etag = None
    for attempt in range(read_attempts):
        try:
            with _get(origin, etag=marks.get("etag"), since=marks.get("last_modified")) as response:
                raw = response.read()
                last_modified = response.headers.get("Last-Modified")
                etag = response.headers.get("ETag")
            break
        except HTTPError as error:
            if error.code == 304 and cached.exists():
                # 서버가 안 바뀌었다고 답했다. 캐시를 쓰되 판정 근거는 서버의 답이다.
                raw = cached.read_bytes()
                return NoticeImage(origin, _archive(raw), len(raw), marks.get("last_modified"))
            # 서버가 답은 했다. 404 나 403 은 다시 물어도 같으므로 한 번에 끝낸다.
            return NoticeImage(origin, None, None, None, f"HTTPError: {error}")
        except (URLError, OSError) as error:
            # 닿지 못한 경우만 다시 시도한다. 캐시가 있어도 그것으로 답하지 않는다.
            # 지금 상태를 모르는 것과 안 바뀐 것은 다르다.
            if attempt + 1 >= read_attempts:
                return NoticeImage(origin, None, None, None, f"{type(error).__name__}: {error}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(raw)
    stamp.write_text(
        json.dumps({"url": origin, "etag": etag, "last_modified": last_modified},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    return NoticeImage(
        url=origin,
        digest=_archive(raw),
        size=len(raw),
        last_modified=last_modified,
    )


def read_notices(limit: int = default_limit, fetch=fetch_json, download=None) -> tuple[Notice, ...]:
    """공지를 읽고 각 공지의 이미지를 관측한다."""
    notices = []
    for item in fetch_notices(limit, fetch):
        html = item.get("content", {}).get("rendered", "")
        images = tuple(
            observe_image(url, download) for url in image_pattern.findall(html)
        )
        notices.append(
            Notice(
                notice_id=item["id"],
                title=_strip_tags(item["title"]["rendered"]),
                published=item["date"],
                modified=item["modified"],
                link=item["link"],
                images=images,
            )
        )
    return tuple(notices)


def load_records(path: Path = record_path) -> dict:
    if not path.exists():
        return {"_comment": "", "checked_at": None, "notices": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def build_record(notices, checked_at: str | None = None, limit: int | None = None) -> dict:
    """관측 기록을 만든다. 이미지는 담지 않고 주소와 해시와 시각만 담는다.

    limit은 몇 건까지 읽으려 했는지다. 목록이 꽉 찼으면 그 뒤는 안 읽은 것이므로, 비교할 때
    밀려난 공지와 내려간 공지를 가르는 데 쓴다.
    """
    return {
        "_comment": (
            "공식 정보 사이트에서 읽은 공지의 관측 기록이다. 공지 이미지 자체는 담지 않는다."
            " 저장소가 공개이므로 회사의 공지 이미지를 커밋하지 않는다. 검수에 필요한 것은"
            " 그림이 아니라 그림이 바뀌었는지이므로 주소와 해시와 시각만 남긴다."
        ),
        "checked_at": checked_at or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "limit": limit,
        "notices": {
            str(notice.notice_id): {
                "title": notice.title,
                "published": notice.published,
                "modified": notice.modified,
                "link": notice.link,
                "images": [asdict(image) for image in notice.images],
            }
            for notice in notices
        },
    }


def write_record(record: dict, path: Path = record_path) -> None:
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_records(notices, path: Path = record_path, checked_at: str | None = None,
                 limit: int | None = None) -> dict:
    """관측 기록을 저장소에 남긴다."""
    record = build_record(notices, checked_at, limit)
    write_record(record, path)
    return record


def keep_last_read(before: dict, after: dict) -> dict:
    """이번에 못 읽은 이미지는 지난번에 읽은 값을 남긴 기록을 돌려준다."""
    kept = json.loads(json.dumps(after))
    for notice_id, notice in kept["notices"].items():
        known = {image["url"]: image
                 for image in before.get("notices", {}).get(notice_id, {}).get("images", [])
                 if image.get("digest")}
        notice["images"] = [image if image.get("digest") else known.get(image["url"], image)
                            for image in notice["images"]]
    return kept


def _beyond_window(record: dict, published: str) -> bool:
    """그 시각의 공지가 기록이 읽은 범위 밖인지 본다. 목록이 꽉 찼을 때만 범위 밖이 생긴다."""
    notices, limit = record.get("notices", {}), record.get("limit")
    if not limit or len(notices) < limit:
        return False
    return published < min(notice["published"] for notice in notices.values())


def compare_records(before: dict, after: dict) -> list[dict]:
    """두 관측 기록을 비교해 공지와 공지 이미지의 변화를 가린다.

    공지 이미지는 날짜별 폴더로 주소가 나뉘므로 새 이미지는 새 주소를 받는다. 그래서
    주소가 바뀌었는지와 같은 주소의 내용이 바뀌었는지를 나누어 본다. 같은 주소인데
    해시가 다르면 덮어쓴 것이고, 주소가 통째로 바뀌면 다른 이미지로 갈아 끼운 것이다.
    """
    old, new = before.get("notices", {}), after.get("notices", {})
    findings = []
    for notice_id, now in new.items():
        was = old.get(notice_id)
        if was is None:
            if _beyond_window(before, now["published"]):
                continue  # 새로 올라온 것이 아니라 전에 읽지 않은 범위에 있던 공지다
            findings.append({
                "notice_id": notice_id,
                "kind": "새 공지",
                "title": now["title"],
                "reason": f"전에 없던 공지입니다. 게시 {now['published']}.",
            })
            continue
        if was["modified"] != now["modified"]:
            findings.append({
                "notice_id": notice_id,
                "kind": "공지 수정",
                "title": now["title"],
                "reason": f"수정 시각이 {was['modified']}에서 {now['modified']}로 바뀌었습니다.",
            })
        old_images = {image["url"]: image for image in was.get("images", [])}
        new_images = {image["url"]: image for image in now.get("images", [])}
        for url, image in new_images.items():
            previous = old_images.get(url)
            if previous is None:
                findings.append({
                    "notice_id": notice_id,
                    "kind": "이미지 교체",
                    "title": now["title"],
                    "reason": f"공지가 새 주소의 이미지를 가리킵니다. {url}",
                })
            elif not image.get("digest"):
                findings.append({
                    "notice_id": notice_id,
                    "kind": unreadable_kind,
                    "title": now["title"],
                    "reason": f"이미지를 읽지 못해 바뀌었는지 모릅니다. {url} {image.get('error')}",
                })
            elif not previous.get("digest"):
                continue  # 지난번에 못 읽었다. 견줄 기준이 없으므로 바뀌었다고 말하지 않는다
            elif previous["digest"] != image["digest"]:
                findings.append({
                    "notice_id": notice_id,
                    "kind": "이미지 덮어쓰기",
                    "title": now["title"],
                    "reason": (
                        f"같은 주소인데 내용이 바뀌었습니다. {url}"
                        f" 해시가 {str(previous.get('digest'))[:12]}에서"
                        f" {str(image.get('digest'))[:12]}로 바뀌었습니다."
                    ),
                    "before_digest": previous["digest"],
                    "after_digest": image["digest"],
                })
        for url in old_images.keys() - new_images.keys():
            findings.append({
                "notice_id": notice_id,
                "kind": "이미지 제거",
                "title": now["title"],
                "reason": f"공지가 더 이상 이 이미지를 가리키지 않습니다. {url}",
            })
    for notice_id, was in old.items():
        if notice_id not in new and not _beyond_window(after, was["published"]):
            findings.append({
                "notice_id": notice_id,
                "kind": "공지 내려감",
                "title": was["title"],
                "reason": "목록에서 사라졌습니다. 기간이 끝났거나 내려간 것입니다.",
            })
    return findings


if __name__ == "__main__":
    import sys

    count = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    before = load_records()
    notices = read_notices(count)
    after = save_records(notices, limit=count)
    print(f"공지 {len(notices)}건을 읽었습니다. 기록은 {record_path.name}에 남겼습니다.")
    for notice in notices:
        print(f"  {notice.published[:16]}  {notice.title[:44]}")
        for image in notice.images:
            if image.error:
                print(f"      읽지 못함 {image.error}")
            else:
                print(f"      {image.size:>7}바이트  {image.digest[:12]}  {image.url.rsplit('/', 1)[-1]}")
    changes = compare_records(before, after)
    print()
    if not changes:
        print("지난 기록과 견주어 달라진 것이 없습니다." if before.get("notices") else "첫 관측이라 견줄 기록이 없습니다.")
    for change in changes:
        print(f"  [{change['kind']}] {change['title'][:40]}")
        print(f"      {change['reason']}")
