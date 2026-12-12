"""게임 화면 캡처를 전후로 견준다.

왜 캡처인가.

게임 안을 읽는 길은 둘이다. 하나는 검수용 빌드에 SDK를 넣어 오브젝트를 직접 묻는 것이고
다른 하나는 화면을 찍어 비교하는 것이다. 앞의 것이 정확하지만 빌드를 받아야 한다.
받을 수 없는 동안에는 뒤의 것으로 간다. 캡처는 누구나 지금 할 수 있다.

캡처가 쓸 만한가를 실제로 쟀다. 같은 옷장 화면에서 옷만 갈아입힌 캡처 두 장을 견주니
머리 영역은 문턱을 넘는 픽셀이 0.37퍼센트였고 몸통 영역은 34.22퍼센트였다. 아바타가
서 있는 자리와 자세가 캡처마다 고정이라는 뜻이다. 그래서 같은 화면의 전후 비교가
성립한다. 움직이는 게임이었다면 매번 다른 그림이 나와 비교할 수 없었을 것이다.

무엇을 빼고 봐야 하는가.

화면에는 내용과 무관하게 매번 달라지는 자리가 있다. 시계, 배터리, 재화 수량, 알림
점이다. 그대로 두면 캡처를 찍을 때마다 바뀌었다고 보고한다. 그래서 화면마다 보지 않을
띠를 정해 둔다.

캡처가 할 수 없는 것.

가려진 레이어는 캡처로도 못 본다. 겹쳐 누른 그림이라는 점은 같기 때문이다. 다만 이
게임은 아바타가 움직이지 않으므로 옷이 날려서 안쪽이 드러나는 일도 없다. 가림은 주로
아이템끼리 겹쳐 입을 때 생긴다. 겉옷을 입으면 안의 옷이 가려진다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from tracky import notice_region


# 화면마다 보지 않을 띠를 적은 자리.
catalog_path = Path(__file__).resolve().parents[1] / "mock" / "capture-screens.json"

# 두 캡처가 같은 화면인지 보는 기준. 보지 않을 띠를 뺀 자리에서 이 비율을 넘게 달라지면
# 다른 화면을 찍은 것으로 본다. 다른 화면끼리 견주어 놓고 전부 바뀌었다고 보고하면
# 받는 사람이 무엇을 봐야 할지 알 수 없다.
different_screen_share = 0.5


@dataclass(frozen=True)
class Screen:
    """한 화면의 캡처 규칙."""

    slot: str
    label: str
    ignore: tuple[tuple[int, int, int, int], ...] = ()
    note: str | None = None


@dataclass(frozen=True)
class CaptureDiff:
    """두 캡처를 견준 결과."""

    slot: str
    label: str
    status: str
    regions: tuple
    reason: str
    ignored: int
    lines: tuple[str, ...]


def load_screens(path: Path | str = catalog_path) -> dict[str, Screen]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    screens = {}
    for entry in payload["screens"]:
        screens[entry["slot"]] = Screen(
            slot=entry["slot"],
            label=entry["label"],
            ignore=tuple(tuple(box) for box in entry.get("ignore", ())),
            note=entry.get("note"),
        )
    return screens


def blank_out(image: Image.Image, boxes) -> Image.Image:
    """보지 않을 띠를 같은 색으로 덮는다.

    잘라내지 않고 덮는 이유는 자리를 그대로 두기 위해서다. 잘라내면 아래 내용이 위로
    밀려 올라가 바뀐 자리의 좌표가 어긋난다.
    """
    copy = image.convert("RGB").copy()
    if not boxes:
        return copy
    patch = Image.new("RGB", (1, 1), (0, 0, 0))
    for box in boxes:
        left, top, right, bottom = box
        width, height = max(0, right - left), max(0, bottom - top)
        if width and height:
            copy.paste(patch.resize((width, height)), (left, top))
    return copy


def compare(before: Image.Image, after: Image.Image, screen: Screen) -> CaptureDiff:
    """같은 화면의 캡처 두 장을 견준다."""
    if before.size != after.size:
        return CaptureDiff(
            screen.slot, screen.label, "review", (),
            f"캡처 크기가 다릅니다. 전 {before.size[0]}x{before.size[1]},"
            f" 후 {after.size[0]}x{after.size[1]}."
            " 다른 기기로 찍었거나 다른 화면을 찍은 것입니다.",
            len(screen.ignore),
            ("같은 기기에서 같은 화면을 찍어야 견줄 수 있습니다.",),
        )

    masked_before = blank_out(before, screen.ignore)
    masked_after = blank_out(after, screen.ignore)
    diff = notice_region.compare_images(masked_before, masked_after)

    covered = diff.changed_cells / diff.total_cells if diff.total_cells else 0
    if covered >= different_screen_share:
        status = "review"
        reason = (f"화면의 {round(covered * 100)}퍼센트가 다릅니다."
                  " 같은 화면을 찍은 것이 맞는지 봐야 합니다.")
    else:
        status = diff.status
        reason = diff.reason

    lines = list(notice_region.describe(diff))
    if screen.ignore:
        lines.append(
            f"매번 달라지는 자리 {len(screen.ignore)}곳은 덮고 보았습니다."
            " 시계와 재화 수량 같은 것입니다."
        )
    return CaptureDiff(screen.slot, screen.label, status, diff.regions, reason,
                       len(screen.ignore), tuple(lines))


def compare_paths(before: str | Path, after: str | Path, screen: Screen) -> CaptureDiff:
    with Image.open(before) as left, Image.open(after) as right:
        return compare(left.convert("RGB"), right.convert("RGB"), screen)


def grid_boxes(origin, size, pitch, columns: int, rows: int):
    """선반처럼 같은 간격으로 놓인 칸의 자리를 만든다.

    옷장 선반에는 아이템마다 마네킹 썸네일이 하나씩 놓인다. 회사가 올린 리소스 수정
    공지 두 건 가운데 하나가 섬네일 안에서 마네킹이 둘로 겹쳐 보이는 결함이었다.
    선반을 통째로 한 장으로 견주면 어느 아이템이 틀렸는지 알 수 없으므로 칸으로 갈라
    아이템마다 따로 견준다. 자리는 기기에서 재어 넣는다.
    """
    left, top = origin
    width, height = size
    step_x, step_y = pitch
    boxes = []
    for row in range(rows):
        for col in range(columns):
            x = left + col * step_x
            y = top + row * step_y
            boxes.append((x, y, x + width, y + height))
    return tuple(boxes)


def cut_cells(image: Image.Image, boxes):
    """칸마다 잘라 낸다. 이름은 자리 번호로 둔다."""
    pieces = {}
    for index, box in enumerate(boxes):
        if box[2] <= image.width and box[3] <= image.height:
            pieces[index] = image.crop(box)
    return pieces
