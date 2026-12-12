"""검사를 시작하는 시점을 정하고, 그 시점에 판정해도 되는지를 가린다.

아이템 변경은 한 시점에 끝나지 않는다. 디자인 승인, 자산 등록, 배포, 캐시 만료가
차례로 일어난다. 트리거를 하나로 잡으면 아직 당연히 반영되지 않은 구간에서
전부 미반영으로 보고하게 된다.

그래서 사건마다 검사하는 단계를 달리 두고, 반영 여부를 판정해도 되는 사건과
기준만 기록하는 사건을 나눈다.

캐시 유예를 두는 근거는 한 방향이다. 캐시는 오래된 내용을 내려주므로 실제보다
낡아 보이게 만든다. 반대로 실제보다 새로워 보이게 만들지는 않는다. 그래서
유예 구간에서는 미반영과 부분 반영만 보류하고, 반영 완료와 확인 필요는 그대로 둔다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


# 배포 후 노출면이 갱신되기를 기다리는 기본 시간. 실제 값은 조사로 확인해야 한다.
# 확인되지 않은 동안에는 이 값을 추정치로 쓰고, 보고에 추정임을 함께 적는다.
default_cache_grace = timedelta(minutes=30)

# 보류 상태의 이름. 판정이 아니라 아직 판정할 때가 아니라는 뜻이다.
held_status = "pending"

# 유예 구간에서 보류 대상이 되는 판정. 캐시가 만들어낼 수 있는 결과만 고른다.
held_from = ("mismatch", "partial")


@dataclass(frozen=True)
class Event:
    """검사를 시작하게 만든 사건."""

    name: str
    label: str
    stage: str
    judges_surfaces: bool
    note: str


# 사건 목록. judges_surfaces가 거짓이면 노출면 반영 여부를 판정하지 않는다.
events: dict[str, Event] = {
    "figma_approved_version_registered": Event(
        name="figma_approved_version_registered",
        label="승인 버전 등록",
        stage="기준 고정",
        judges_surfaces=False,
        note="이전 승인본과 현재 승인본을 기준으로 고정한다. 자산과 노출면은 아직 보지 않는다.",
    ),
    "asset_registered": Event(
        name="asset_registered",
        label="자산 등록",
        stage="승인본과 자산 대조",
        judges_surfaces=False,
        note="승인한 그림이 자산으로 올라갔는지 본다. 노출면은 아직 갱신될 때가 아니다.",
    ),
    "release_published": Event(
        name="release_published",
        label="배포 완료",
        stage="노출면 기준선 기록",
        judges_surfaces=True,
        note="노출면을 읽어 기록하지만 캐시 유예 안이면 미반영 판정을 보류한다.",
    ),
    "cache_window_passed": Event(
        name="cache_window_passed",
        label="캐시 유예 경과",
        stage="노출면 판정",
        judges_surfaces=True,
        note="유예가 지났으므로 미반영과 부분 반영을 그대로 보고한다.",
    ),
    "manual_recheck": Event(
        name="manual_recheck",
        label="수동 재검사",
        stage="노출면 판정",
        judges_surfaces=True,
        note="사람이 직접 눌러 다시 읽는다. 유예와 무관하게 판정한다.",
    ),
}


def resolve_event(name: str | None) -> Event:
    """사건 이름을 Event로 바꾼다. 모르는 이름이면 수동 재검사로 본다."""
    if name in events:
        return events[name]
    return events["manual_recheck"]


def _parse(moment: str | datetime | None) -> datetime | None:
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return moment
    try:
        return datetime.fromisoformat(moment)
    except ValueError:
        return None


@dataclass(frozen=True)
class Window:
    """캐시 유예 상태."""

    inside: bool
    known: bool
    grace: timedelta
    elapsed: timedelta | None
    reason: str


def cache_window(
    published_at: str | datetime | None,
    checked_at: str | datetime | None,
    grace: timedelta = default_cache_grace,
) -> Window:
    """배포 시각과 검사 시각을 비교해 아직 기다릴 구간인지 가린다."""
    published = _parse(published_at)
    checked = _parse(checked_at)
    if published is None or checked is None:
        return Window(
            inside=False,
            known=False,
            grace=grace,
            elapsed=None,
            reason="배포 시각을 알 수 없어 캐시 유예를 적용하지 않았습니다.",
        )
    if published.tzinfo is None or checked.tzinfo is None:
        published = published.replace(tzinfo=None)
        checked = checked.replace(tzinfo=None)
    elapsed = checked - published
    if elapsed < timedelta(0):
        return Window(
            inside=False,
            known=False,
            grace=grace,
            elapsed=elapsed,
            reason="검사 시각이 배포 시각보다 앞서 캐시 유예를 적용하지 않았습니다.",
        )
    minutes = int(grace.total_seconds() // 60)
    passed = int(elapsed.total_seconds() // 60)
    if elapsed < grace:
        return Window(
            inside=True,
            known=True,
            grace=grace,
            elapsed=elapsed,
            reason=(
                f"배포 후 {passed}분이 지났고 캐시 유예 {minutes}분 안입니다."
                " 미반영으로 보이는 위치는 아직 판정하지 않습니다."
            ),
        )
    return Window(
        inside=False,
        known=True,
        grace=grace,
        elapsed=elapsed,
        reason=f"배포 후 {passed}분이 지나 캐시 유예 {minutes}분을 넘겼습니다.",
    )


def apply_window(result: dict, event: Event, window: Window) -> dict:
    """한 위치의 판정에 사건과 캐시 유예를 적용한다. 원본은 바꾸지 않는다."""
    adjusted = dict(result)
    adjusted["event"] = event.label
    adjusted["stage"] = event.stage

    if not event.judges_surfaces:
        adjusted["judged_status"] = result["status"]
        adjusted["status"] = held_status
        adjusted["reason"] = (
            f"{event.label} 시점이라 노출면 반영 여부를 아직 판정하지 않습니다. {event.note}"
        )
        return adjusted

    if event.name == "release_published" and window.inside and result["status"] in held_from:
        adjusted["judged_status"] = result["status"]
        adjusted["status"] = held_status
        adjusted["reason"] = f"{window.reason} 원래 판정은 {result['reason']}"
        return adjusted

    if window.inside and result["status"] in held_from and event.name == "cache_window_passed":
        # 유예 안인데 유예 경과 사건이 들어온 경우다. 사건을 믿지 않고 시각을 믿는다.
        adjusted["judged_status"] = result["status"]
        adjusted["status"] = held_status
        adjusted["reason"] = (
            f"유예 경과로 들어왔지만 {window.reason} 원래 판정은 {result['reason']}"
        )
        return adjusted

    if not window.known and result["status"] in held_from:
        adjusted["cache_note"] = window.reason
    return adjusted
