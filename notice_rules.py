"""공지 목록 자체에서 눈에 띄는 결함을 가린다.

그림을 보기 전에 글만 보고도 잡히는 것이 있다. 실제 공지 500건을 훑어 세 가지를
찾았고 셋 다 지금 공개 사이트에 살아 있다. 만들어 낸 사례가 아니다.

하나는 내부 코드가 공개 제목에 남은 것이다. 제목 앞에 캠페인 코드가 붙은 채로 올라간
공지가 있다. 같은 제목이 코드 없이 올라간 공지도 따로 있어서 코드 쪽이 실수라는 것을
알 수 있다.

둘은 같은 제목이 몇 분 간격으로 여러 번 올라간 것이다. 몇 달 간격으로 되풀이되는 행사
공지는 정상이지만 1분 간격으로 같은 제목이 두 번 올라간 것은 중복 게시다.

셋은 올린 뒤 하루가 지나 고친 것이다. 이것은 결함이 아니라 신호다. 다른 자리를
훑어야 한다는 뜻이다.

셋을 결함과 신호로 갈라 둔다. 섞으면 보고가 쓸모없어진다. 실제로 수정 시각만 보고
전부 모았더니 500건 중 134건이 걸렸다. 네 건에 한 건꼴이면 아무도 보지 않는다.

수정 간격을 재어 문턱을 잡았다.

    1분 이내      69.8퍼센트   워드프레스가 스스로 저장한 것이다
    1시간 이내    79.2퍼센트
    24시간 이내   85.0퍼센트
    7일 이내      91.4퍼센트

1분 이내가 일흔 퍼센트다. 사람이 고친 것이 아니다. 하루를 넘긴 것만 신호로 본다.
하루가 지났으면 다른 노출면은 이미 나간 뒤이기 때문이다.

이 셋은 그림을 내려받지 않고 목록만 읽어도 잡힌다. 값이 싸고 확실하다. 그림 비교는
그다음이다.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta


# 공개 제목에 남으면 안 되는 내부 코드. 여섯 자리 숫자에 밑줄과 짧은 알파벳이 붙은 꼴이다.
# 실제로 260723_DF 가 붙은 공지가 열두 건 올라가 있다.
internal_code = re.compile(r"\b\d{6}_[A-Za-z]{1,6}\b")

# 파일 이름이 그대로 제목에 들어간 경우.
file_name = re.compile(r"\b[\w-]+\.(png|jpg|jpeg|gif|psd|ai|zip)\b", re.IGNORECASE)

# 이 시간 안에 같은 제목이 또 올라오면 중복 게시로 본다. 되풀이되는 행사 공지는 보통
# 몇 달 간격이므로 하루로 끊으면 섞이지 않는다.
duplicate_window = timedelta(hours=24)

# 올린 뒤 이 시간을 넘겨 고치면 다른 자리를 훑어야 하는 신호로 본다. 실제 공지 500건의
# 수정 간격을 재어 정했다. 1분 이내가 69.8퍼센트인데 그것은 워드프레스가 스스로 저장한
# 것이다. 하루를 넘긴 것은 15퍼센트이고 그때는 다른 노출면이 이미 나간 뒤다.
edit_grace = timedelta(hours=24)

# 결함인 규칙과 신호인 규칙을 갈라 둔다. 결함은 고쳐야 하는 것이고 신호는 다른 자리를
# 봐야 한다는 뜻이다. 섞어서 한 더미로 보고하면 받는 사람이 무엇부터 할지 알 수 없다.
defect_rules = ("내부 코드 노출", "파일 이름 노출", "중복 게시")
signal_rules = ("게시 후 수정",)


@dataclass(frozen=True)
class Finding:
    """공지 하나에서 찾은 것."""

    rule: str
    notice_id: int
    title: str
    when: str
    detail: str
    link: str | None = None


def _clean(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def _moment(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def check_internal_code(notices) -> list[Finding]:
    """내부 코드나 파일 이름이 공개 제목에 남았는지 본다.

    고치는 비용이 거의 없는데 그대로 두면 이용자가 보는 자리에 내부 표기가 남는다.
    """
    findings = []
    for notice in notices:
        title = _clean(notice["title"]["rendered"])
        code = internal_code.search(title)
        name = file_name.search(title)
        if code:
            findings.append(Finding(
                "내부 코드 노출", notice["id"], title, notice["date"],
                f"제목에 내부 코드 {code.group(0)} 가 남아 있습니다."
                " 공개 제목에 들어갈 표기가 아닙니다.",
                notice.get("link"),
            ))
        elif name:
            findings.append(Finding(
                "파일 이름 노출", notice["id"], title, notice["date"],
                f"제목에 파일 이름 {name.group(0)} 가 들어 있습니다.",
                notice.get("link"),
            ))
    return findings


def check_duplicates(notices, window: timedelta = duplicate_window) -> list[Finding]:
    """같은 제목이 짧은 간격으로 여러 번 올라갔는지 본다.

    되풀이되는 행사 공지는 몇 달 간격이라 정상이다. 몇 분 간격으로 같은 제목이 올라간
    것만 중복 게시로 본다. 간격을 보지 않고 제목만 세면 정상인 것까지 잡는다.
    """
    groups = defaultdict(list)
    for notice in notices:
        title = _clean(notice["title"]["rendered"])
        moment = _moment(notice["date"])
        if moment:
            groups[title].append((moment, notice))

    findings = []
    for title, entries in groups.items():
        entries.sort(key=lambda pair: pair[0])
        for (earlier, first), (later, second) in zip(entries, entries[1:]):
            gap = later - earlier
            if gap <= window:
                minutes = round(gap.total_seconds() / 60)
                findings.append(Finding(
                    "중복 게시", second["id"], title, second["date"],
                    f"같은 제목이 {minutes}분 전에 이미 올라갔습니다."
                    f" 먼저 올라간 것은 {first['id']}번입니다.",
                    second.get("link"),
                ))
    return findings


def check_late_edits(notices, grace: timedelta = edit_grace) -> list[Finding]:
    """올린 뒤 한참 지나 고친 공지를 가린다.

    고친 것 자체는 잘못이 아니므로 결함이 아니라 신호로 둔다. 공지를 고치면 그 공지가
    가리키던 다른 자리도 같이 고쳐졌는지 봐야 한다. 게임 안내와 SNS는 따로 올라가므로
    같이 고쳐지지 않는다.

    수정 시각이 게시 시각보다 빠른 공지가 500건 중 22건 있다. 예약 발행이다. 간격이
    음수가 되므로 문턱에 걸리지 않고 저절로 빠진다.
    """
    findings = []
    for notice in notices:
        published = _moment(notice["date"])
        modified = _moment(notice.get("modified", ""))
        if not published or not modified:
            continue
        gap = modified - published
        if gap > grace:
            hours = gap.total_seconds() / 3600
            span = f"{round(hours, 1)}시간" if hours < 48 else f"{round(hours / 24)}일"
            findings.append(Finding(
                "게시 후 수정", notice["id"], _clean(notice["title"]["rendered"]),
                notice["date"],
                f"올린 지 {span} 뒤에 고쳤습니다. 이 공지가 가리키는 게임 안내와"
                " SNS도 같이 고쳐졌는지 봐야 합니다.",
                notice.get("link"),
            ))
    return findings


def check_all(notices) -> dict:
    """모두 본 뒤 결함과 신호로 갈라 돌려준다."""
    found = check_internal_code(notices) + check_duplicates(notices) + check_late_edits(notices)
    found.sort(key=lambda item: item.when, reverse=True)
    return {
        "defects": [item for item in found if item.rule in defect_rules],
        "signals": [item for item in found if item.rule in signal_rules],
        "checked": len(notices),
    }


def summarise(result: dict) -> list[str]:
    """찾은 것을 보고에 쓸 줄로 바꾼다."""
    defects, signals = result["defects"], result["signals"]
    lines = [f"공지 {result['checked']}건을 보았습니다."]
    if not defects:
        lines.append("고쳐야 할 것은 없습니다.")
    else:
        counts = defaultdict(int)
        for item in defects:
            counts[item.rule] += 1
        lines.append(f"고쳐야 할 것 {len(defects)}건입니다.")
        for rule, count in sorted(counts.items(), key=lambda pair: -pair[1]):
            lines.append(f"  {rule} {count}건")
    if signals:
        lines.append(
            f"다른 자리를 훑어야 하는 공지가 {len(signals)}건입니다."
            " 올린 뒤 하루가 지나 고친 것들입니다."
        )
    return lines
