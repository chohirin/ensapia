"""긴 공지 이미지에서 어느 자리가 바뀌었는지 가린다.

실제 공지 배너로 확인한 것에서 출발한다. 같은 뽑기 세트의 등장 공지와 종료 임박
공지를 견주면 바이트는 완전히 다르고 파일 크기도 다르다. 이미지 라이브러리에 통째로
물어도 전체가 달라졌다고 답한다. 그런데 눈으로 보면 오른쪽 위 배지 하나만 바뀌었고
나머지 그림은 같다.

차이를 재 보니 표본 픽셀의 99.1퍼센트가 차이 10 이하였고, 실제로 바뀐 배지 자리만
129 이상이었다. 작은 차이는 다시 저장하면서 생긴 잡음이다. 공지 이미지가 팔레트 모드
PNG라 같은 그림을 다시 저장해도 팔레트 순서와 양자화가 달라진다.

그래서 두 가지가 필요하다. 잡음 문턱을 두어 작은 차이를 무시하는 것과, 바뀐 자리를
칸으로 모아 사람이 읽을 수 있는 위치로 말하는 것이다. 통째로 같다 다르다만 답하면
이 경우에는 쓸모가 없다.

공지 본문에 글자가 없다는 것도 확인했다. 본문은 그림 한 장이고 아이템 이름, 기간,
확률이 전부 그림 안에 들어 있다. 그래서 공지를 승인 건에 잇는 열쇠는 제목과 이미지
주소에서 뽑는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image


# 이 값보다 작은 픽셀 차이는 다시 저장하면서 생긴 잡음으로 본다.
# 실제 공지 두 장을 견주어 정한 값이다. 표본의 99.1퍼센트가 차이 10 이하였고 실제
# 변경은 129 이상이었다. 그 사이를 넉넉히 잡는다.
noise_floor = 24

# 한 칸에서 문턱을 넘은 픽셀이 이 비율 이상이어야 그 칸이 바뀐 것으로 본다.
# 글자 테두리 한 줄만 흔들려도 칸이 바뀌었다고 하면 헛경보가 난다.
cell_change_ratio = 0.06

# 격자를 나누는 기준 칸 수. 세로로 긴 그림이므로 가로를 기준으로 잡고 세로는 비율대로
# 늘린다. 칸을 정사각에 가깝게 두어야 위치 설명이 한쪽으로 뭉개지지 않는다.
grid_columns = 12

# 바뀐 자리로 보고할 최소 칸 수. 한 칸짜리는 잡음이 뭉친 것일 수 있다.
min_region_cells = 2

# 제목에서 뽑는 공지 종류. 포켓트윈 공지가 실제로 쓰는 접두사다.
title_kind = re.compile(r"^\[([^\]]+)\]\s*")

# 이미지 주소에서 뽑는 날짜 묶음과 종류. 실제 주소가 /2026/12/1218_gacha/ 꼴이다.
path_group = re.compile(r"/(\d{4})/(\d{2})/(\d{3,4})_([a-z_]+)/", re.IGNORECASE)

# 파일 이름 끝에 붙는 되올림 번호. 261210_Schedule_info_coupon_2.png 의 2 다.
reupload_suffix = re.compile(r"_(\d+)\.(png|jpg|jpeg|gif|webp)$", re.IGNORECASE)


@dataclass(frozen=True)
class Region:
    """바뀐 자리 하나."""

    box: tuple[int, int, int, int]
    cells: int
    strength: int
    where: str
    share: float


@dataclass(frozen=True)
class RegionDiff:
    """두 공지 이미지를 견준 결과."""

    status: str
    size: tuple[int, int]
    regions: tuple[Region, ...]
    changed_cells: int
    total_cells: int
    noise_cells: int
    reason: str


@dataclass(frozen=True)
class NoticeKey:
    """공지를 승인 건에 잇는 열쇠. 본문에 글자가 없어 제목과 주소에서 뽑는다."""

    kind: str | None
    set_name: str
    date_code: str | None
    path_kind: str | None
    reupload: int | None


def _grid(width: int, height: int) -> tuple[int, int, int]:
    """격자의 칸 크기와 칸 수를 정한다. 칸을 정사각에 가깝게 둔다."""
    cell = max(1, width // grid_columns)
    return cell, max(1, width // cell), max(1, height // cell)


def _changed_flags(before: Image.Image, after: Image.Image) -> tuple[bytearray, int, int, int]:
    """픽셀마다 문턱을 넘는 차이가 있는지 표시한다.

    세 채널 중 가장 큰 차이를 쓴다. 한 채널만 크게 흔들려도 사람 눈에는 보인다.

    문턱 아래로 달라진 픽셀 수도 함께 센다. 바이트가 똑같은 것과 조금씩 다른 것은
    다른 상태다. 둘을 같은 말로 보고하면 다시 올린 적이 없다는 뜻인지 다시 올렸지만
    그림은 그대로라는 뜻인지 받는 사람이 알 수 없다.
    """
    left = before.convert("RGB").tobytes()
    right = after.convert("RGB").tobytes()
    width, height = before.size
    flags = bytearray(width * height)
    below = 0
    for index in range(width * height):
        base = index * 3
        gap = max(
            abs(left[base] - right[base]),
            abs(left[base + 1] - right[base + 1]),
            abs(left[base + 2] - right[base + 2]),
        )
        if gap >= noise_floor:
            flags[index] = min(255, gap)
        elif gap:
            below += 1
    return flags, width, height, below


def _group(cells: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """맞닿은 칸을 하나의 자리로 묶는다."""
    remaining = set(cells)
    groups = []
    while remaining:
        start = remaining.pop()
        batch = [start]
        edge = [start]
        while edge:
            col, row = edge.pop()
            for step in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                near = (col + step[0], row + step[1])
                if near in remaining:
                    remaining.remove(near)
                    batch.append(near)
                    edge.append(near)
        groups.append(batch)
    return groups


def where_text(box: tuple[int, int, int, int], size: tuple[int, int]) -> str:
    """바뀐 자리를 사람이 찾을 수 있는 말로 바꾼다.

    세로로 긴 그림이라 위아래를 삼등분하면 너무 거칠다. 위에서 몇 퍼센트 지점인지
    함께 적어야 스크롤해서 찾을 수 있다.
    """
    width, height = size
    middle_x = (box[0] + box[2]) / 2
    middle_y = (box[1] + box[3]) / 2
    side = "왼쪽" if middle_x < width / 3 else ("오른쪽" if middle_x > width * 2 / 3 else "가운데")
    percent = round(middle_y / height * 100)
    return f"위에서 {percent}% 지점의 {side}"


@dataclass(frozen=True)
class CellScan:
    """두 그림을 칸으로 갈라 센 결과.

    자리로 묶기 전의 날 것이다. 자리로 묶으면 혼자 떨어진 칸이 버려지는데 움직이는
    화면을 찾을 때는 그 한 칸도 알아야 해서 묶기 전 단계를 따로 내어 둔다.
    """

    changed: frozenset
    strengths: dict
    noise_cells: int
    below_floor: int
    cell: int
    columns: int
    rows: int
    size: tuple[int, int]


def changed_cells(before: Image.Image, after: Image.Image) -> CellScan:
    """같은 크기의 두 그림에서 달라진 칸을 센다."""
    flags, width, height, below_floor = _changed_flags(before, after)
    cell, columns, rows = _grid(width, height)

    changed = set()
    strengths = {}
    noise_cells = 0
    for row in range(rows):
        for col in range(columns):
            hits = 0
            peak = 0
            count = 0
            for y in range(row * cell, min(height, (row + 1) * cell)):
                base = y * width
                for x in range(col * cell, min(width, (col + 1) * cell)):
                    count += 1
                    value = flags[base + x]
                    if value:
                        hits += 1
                        peak = max(peak, value)
            if count and hits / count >= cell_change_ratio:
                changed.add((col, row))
                strengths[(col, row)] = peak
            elif hits:
                noise_cells += 1
    return CellScan(frozenset(changed), strengths, noise_cells, below_floor,
                    cell, columns, rows, (width, height))


def compare_images(before: Image.Image, after: Image.Image) -> RegionDiff:
    """두 공지 이미지를 칸으로 갈라 견준다."""
    if before.size != after.size:
        return RegionDiff("review", after.size, (), 0, 0, 0,
                          f"크기가 다릅니다. 전 {before.size[0]}x{before.size[1]},"
                          f" 후 {after.size[0]}x{after.size[1]}. 같은 자리끼리 견줄 수 없습니다.")

    scan = changed_cells(before, after)
    width, height = scan.size
    cell, columns, rows = scan.cell, scan.columns, scan.rows
    changed, strengths = scan.changed, scan.strengths
    noise_cells, below_floor = scan.noise_cells, scan.below_floor

    regions = []
    for batch in _group(changed):
        if len(batch) < min_region_cells:
            continue
        left = min(col for col, _ in batch) * cell
        top = min(row for _, row in batch) * cell
        right = min(width, (max(col for col, _ in batch) + 1) * cell)
        bottom = min(height, (max(row for _, row in batch) + 1) * cell)
        box = (left, top, right, bottom)
        regions.append(Region(
            box=box,
            cells=len(batch),
            strength=max(strengths[c] for c in batch),
            where=where_text(box, (width, height)),
            share=len(batch) / (columns * rows),
        ))
    regions.sort(key=lambda region: (-region.cells, region.box[1]))

    total = columns * rows
    if not regions:
        if changed or noise_cells or below_floor:
            share = (below_floor + noise_cells) and round(below_floor / (width * height) * 100, 1)
            reason = (f"바뀐 자리가 없습니다. 픽셀의 {share}퍼센트가 조금씩 다르지만 다시"
                      " 저장하면서 생긴 잡음 수준입니다. 공지 이미지가 팔레트 모드 PNG라"
                      " 같은 그림을 다시 저장해도 바이트는 달라집니다.")
        else:
            reason = "두 이미지가 완전히 같습니다. 바이트까지 같습니다."
        return RegionDiff("match", (width, height), (), 0, total, noise_cells, reason)

    covered = sum(region.cells for region in regions)
    if covered / total >= 0.5:
        status = "review"
        reason = (f"그림의 {round(covered / total * 100)}퍼센트가 바뀌었습니다. 같은 그림을"
                  " 손본 것이 아니라 다른 그림으로 보입니다. 사람이 봐야 합니다.")
    else:
        status = "changed"
        reason = f"{len(regions)}군데가 바뀌었습니다. 나머지 자리는 그대로입니다."
    return RegionDiff(status, (width, height), tuple(regions), covered, total, noise_cells, reason)


def compare_paths(before: str | Path, after: str | Path) -> RegionDiff:
    with Image.open(before) as left, Image.open(after) as right:
        return compare_images(left.convert("RGB"), right.convert("RGB"))


def subject_particle(word: str) -> str:
    """앞말 받침에 맞는 주격 조사를 고른다.

    자리 이름이 왼쪽, 가운데, 오른쪽으로 갈리는데 받침이 달라 조사도 달라진다.
    보고에 그대로 나가는 문장이라 어색하면 읽는 사람이 걸린다.
    """
    if not word:
        return "가"
    code = ord(word[-1]) - 0xAC00
    if 0 <= code <= 11171:
        return "이" if code % 28 else "가"
    return "가"


def describe(diff: RegionDiff) -> list[str]:
    """판정을 사람이 읽을 줄로 바꾼다."""
    lines = [diff.reason]
    for region in diff.regions:
        left, top, right, bottom = region.box
        lines.append(
            f"{region.where}{subject_particle(region.where)} 바뀌었습니다."
            f" 가로 {left}에서 {right}, 세로 {top}에서 {bottom} 자리입니다."
        )
    if diff.regions and (diff.noise_cells or "잡음" not in diff.reason):
        lines.append(
            f"그 밖의 자리에도 작은 픽셀 차이가 있지만 다시 저장하면서 생긴 잡음으로 보아"
            f" 넘겼습니다. 흔들린 칸은 {diff.noise_cells}칸입니다."
        )
    return lines


def notice_key(title: str, image_url: str | None = None) -> NoticeKey:
    """공지를 승인 건에 이을 열쇠를 뽑는다.

    공지 본문에 글자가 없다. 아이템 이름도 기간도 전부 그림 안에 있다. 글로 남아 있는
    것은 제목과 이미지 주소뿐이므로 거기서 뽑는다.
    """
    kind = None
    name = title.strip()
    found = title_kind.match(name)
    if found:
        kind = found.group(1).strip()
        name = name[found.end():].strip()
    name = re.sub(r"\s*(등장|등장!|오픈|시작)\s*!*$", "", name).strip()

    date_code = path_kind = reupload = None
    if image_url:
        group = path_group.search(image_url)
        if group:
            date_code = group.group(3)
            path_kind = group.group(4)
        again = reupload_suffix.search(image_url)
        if again:
            reupload = int(again.group(1))
    return NoticeKey(kind, name, date_code, path_kind, reupload)


def same_set(left: NoticeKey, right: NoticeKey) -> bool:
    """두 공지가 같은 세트를 가리키는지 본다.

    등장 공지와 종료 임박 공지는 종류가 다르지만 같은 세트다. 주소의 날짜 묶음이 같으면
    같은 세트로 본다. 날짜 묶음이 없으면 이름으로 견준다.
    """
    if left.date_code and right.date_code:
        return left.date_code == right.date_code
    return bool(left.set_name) and left.set_name == right.set_name
