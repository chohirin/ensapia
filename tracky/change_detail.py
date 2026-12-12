"""변경 내용을 영역 단위로 분석해 무엇이 어디서 어떻게 바뀌었는지 설명한다.

지금까지의 비교는 이미지 전체가 같은지만 보았다. 그래서 세 가지를 말할 수 없었다.
어디가 바뀌었는지, 어떻게 바뀌었는지, 일부만 바뀐 것인지.

이 모듈은 이미지를 격자로 쪼개 칸마다 따로 판정한다. 칸 하나는 이전 승인본과
현재 승인본과 실제 관측본 셋을 비교해 네 가지 중 하나가 된다.

    무관      두 승인본이 같은 칸. 이번 변경과 상관없는 자리다.
    반영      변경 대상인데 관측본이 현재 승인본과 같다.
    잔존      변경 대상인데 관측본이 이전 승인본과 같다.
    불일치    변경 대상인데 어느 승인본과도 다르다.

칸별 결과를 모으면 전체 상태가 나온다. 전부 반영이면 반영 완료, 전부 잔존이면
구버전 잔존, 섞여 있으면 부분 반영이다. 부분 반영은 기존 비교로는 나올 수 없던
상태이며 미처 바꾸지 못한 부분이 남은 경우에 해당한다.
"""

from __future__ import annotations

import colorsys
from collections import Counter, deque
from dataclasses import dataclass

from PIL import Image

from tracky.thumbnail_compare import is_raster, render_image, thumbnail_size


# 격자 한 칸의 한 변. 256을 16으로 나누어 16x16, 모두 256칸이 된다.
# 칸을 더 잘게 쪼개면 위치를 더 정확히 말하지만 작은 흔들림에도 칸이 켜진다.
cell_size = 16

# 다른 도구가 그린 그림을 견줄 때 봐주는 범위. 달빛 모자 세 버전을 Figma가 뽑은 PNG와 우리가
# 그린 SVG로 견주어 쟀다. 차이는 테두리에만 있었고 가장 큰 값이 40이었다. 8을 넘는 픽셀은
# 한 칸(256픽셀)에 많아야 17개였다. 그래서 두 가지를 함께 본다. 크게 다른 픽셀이 조금이라도
# 있거나, 살짝 다른 픽셀이 넓게 깔려 있으면 다른 칸이다. 뒤의 것은 색을 살짝 바꾼 경우를 잡는다.
strong_gap, strong_pixels = 48, 2
soft_gap, soft_share = 8, 24 / 256

# 대표 색을 고를 때 세는 픽셀 수 상한. 큰 영역에서 색을 세는 비용을 막는다.
color_sample_limit = 4000


@dataclass(frozen=True)
class Cell:
    """격자 한 칸의 판정. col과 row는 칸 좌표이고 box는 픽셀 좌표다."""

    col: int
    row: int
    box: tuple[int, int, int, int]
    role: str
    state: str


@dataclass(frozen=True)
class Area:
    """붙어 있는 칸들을 하나로 묶은 영역. 사람에게 한 덩어리로 보고한다.

    left와 right의 뜻은 state에 따라 다르다. 반영된 영역이면 바뀌기 전과 후의 색이고,
    그 밖의 영역이면 승인본의 색과 실제 관측된 색이다. 문장은 describe가 맞춰 쓴다.
    """

    state: str
    box: tuple[int, int, int, int]
    cells: int
    where: str
    left: str
    right: str


@dataclass(frozen=True)
class Detail:
    """영역 분석 결과 전체."""

    status: str
    reason: str
    cells: tuple[Cell, ...]
    areas: tuple[Area, ...]
    counts: dict[str, int]
    notes: tuple[str, ...]


def _cells(size: int, step: int) -> list[tuple[int, int, tuple[int, int, int, int]]]:
    """이미지를 격자로 나눈 칸 목록을 만든다. 끝자리는 남는 만큼만 잡는다."""
    grid = []
    for row, top in enumerate(range(0, size, step)):
        for col, left in enumerate(range(0, size, step)):
            box = (left, top, min(left + step, size), min(top + step, size))
            grid.append((col, row, box))
    return grid


def _crop_bytes(image: Image.Image, box: tuple[int, int, int, int]) -> bytes:
    return image.crop(box).tobytes()


def cells_match(left: bytes, right: bytes) -> bool:
    """다른 도구가 그린 두 칸이 같은 그림인지 본다. 테두리의 작은 차이는 봐준다."""
    if left == right:
        return True
    strong = soft = 0
    for start in range(0, len(left), 4):
        gap = max(abs(left[start + channel] - right[start + channel]) for channel in range(4))
        strong += gap > strong_gap
        soft += gap > soft_gap
    return strong <= strong_pixels and soft <= soft_share * (len(left) // 4)


def images_match(left: Image.Image, right: Image.Image) -> bool:
    """다른 도구가 그린 두 그림이 모든 칸에서 같은지 본다."""
    return all(cells_match(_crop_bytes(left, box), _crop_bytes(right, box))
               for _, _, box in _cells(left.width, cell_size))


def color_name(pixel: tuple[int, ...]) -> str:
    """색 하나를 한국어 이름으로 바꾼다. 정확한 색이 아니라 읽을 이름을 주는 것이 목적이다."""
    if len(pixel) == 4 and pixel[3] < 16:
        return "투명"
    red, green, blue = (value / 255 for value in pixel[:3])
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    if value < 0.18:
        return "검정"
    if saturation < 0.12:
        return "흰색" if value > 0.85 else "회색"
    degree = hue * 360
    bands = (
        (15, "빨강"),
        (45, "주황"),
        (70, "노랑"),
        (160, "초록"),
        (195, "청록"),
        (255, "파랑"),
        (285, "남색"),
        (320, "보라"),
        (361, "분홍"),
    )
    for upper, name in bands:
        if degree < upper:
            return name
    return "빨강"


def color_text(pixel: tuple[int, ...] | None) -> str:
    """대표 색을 이름과 코드로 함께 적는다. 이름만으로는 미세한 차이를 구별할 수 없다."""
    if pixel is None:
        return "확인 불가"
    if len(pixel) == 4 and pixel[3] < 16:
        return "투명"
    code = "#{:02X}{:02X}{:02X}".format(*pixel[:3])
    return f"{color_name(pixel)} {code}"


def area_name(box: tuple[int, int, int, int], size: int) -> str:
    """영역의 중심을 보고 어디쯤인지 한국어로 말한다."""
    center_x = (box[0] + box[2]) / 2 / size
    center_y = (box[1] + box[3]) / 2 / size
    if center_x < 1 / 3:
        column = "왼쪽"
    elif center_x > 2 / 3:
        column = "오른쪽"
    else:
        column = "가운데"
    if center_y < 1 / 3:
        line = "위"
    elif center_y > 2 / 3:
        line = "아래"
    else:
        line = "중간"
    if column == "가운데" and line == "중간":
        return "가운데"
    return f"{column} {line}"


def _pixels(image: Image.Image, box: tuple[int, int, int, int]) -> list[tuple[int, ...]]:
    """영역의 픽셀을 네 칸씩 끊어 목록으로 만든다. RGBA 이미지만 받는다."""
    raw = image.crop(box).tobytes()
    return [tuple(raw[start : start + 4]) for start in range(0, len(raw), 4)]


def _dominant(image: Image.Image, box: tuple[int, int, int, int], mask: list[bool] | None):
    """영역에서 가장 많이 나온 색을 고른다. mask가 있으면 켜진 자리만 센다."""
    pixels = _pixels(image, box)
    if mask is not None:
        pixels = [pixel for pixel, flag in zip(pixels, mask) if flag]
    if not pixels:
        return None
    if len(pixels) > color_sample_limit:
        stride = len(pixels) // color_sample_limit + 1
        pixels = pixels[::stride]
    return Counter(pixels).most_common(1)[0][0]


def _group(cells: list[Cell]) -> list[list[Cell]]:
    """붙어 있는 칸을 한 덩어리로 묶는다. 같은 상태의 칸끼리만 묶는다."""
    index = {(cell.col, cell.row): cell for cell in cells}
    seen: set[tuple[int, int]] = set()
    groups = []
    for key, cell in index.items():
        if key in seen:
            continue
        queue = deque([key])
        seen.add(key)
        group = []
        while queue:
            col, row = queue.popleft()
            group.append(index[(col, row)])
            for next_col, next_row in (
                (col + 1, row),
                (col - 1, row),
                (col, row + 1),
                (col, row - 1),
            ):
                neighbour = index.get((next_col, next_row))
                if neighbour is None or (next_col, next_row) in seen:
                    continue
                if neighbour.state != cell.state:
                    continue
                seen.add((next_col, next_row))
                queue.append((next_col, next_row))
        groups.append(group)
    return groups


def _bounds(group: list[Cell]) -> tuple[int, int, int, int]:
    return (
        min(cell.box[0] for cell in group),
        min(cell.box[1] for cell in group),
        max(cell.box[2] for cell in group),
        max(cell.box[3] for cell in group),
    )


def _difference_flags(
    left: Image.Image, right: Image.Image, box: tuple[int, int, int, int]
) -> list[bool]:
    """영역 안에서 두 이미지가 서로 다른 자리만 참으로 표시한다.

    대표 색을 고를 때 이 표시를 쓴다. 영역 전체에서 색을 세면 배경색이 1등이 되어
    무엇이 달라졌는지 말해주지 못한다. 달라진 자리만 세야 설명이 된다.
    """
    return [a != b for a, b in zip(_pixels(left, box), _pixels(right, box))]


def analyse_images(
    previous: Image.Image,
    approved: Image.Image,
    observed: Image.Image,
    size: int = thumbnail_size,
    step: int = cell_size,
    same=bytes.__eq__,
) -> Detail:
    """세 이미지를 격자로 비교해 칸별 판정과 전체 상태를 만든다.

    same은 두 칸이 같은지 보는 함수다. 기본은 바이트가 똑같아야 같다. 다른 도구가 그린
    그림을 견줄 때만 cells_match를 넘긴다.
    """
    cells: list[Cell] = []
    for col, row, box in _cells(size, step):
        before = _crop_bytes(previous, box)
        after = _crop_bytes(approved, box)
        actual = _crop_bytes(observed, box)
        if same(before, after):
            role = "무관"
            state = "유지" if same(actual, after) else "예상 밖 변경"
        else:
            role = "변경 대상"
            if same(actual, after):
                state = "반영"
            elif same(actual, before):
                state = "잔존"
            else:
                state = "불일치"
        cells.append(Cell(col, row, box, role, state))

    counts = Counter(cell.state for cell in cells)
    target = [cell for cell in cells if cell.role == "변경 대상"]
    stray = [cell for cell in cells if cell.state == "예상 밖 변경"]
    notes: list[str] = []

    if not target:
        status = "review"
        reason = "두 승인본이 모든 영역에서 같아 무엇이 바뀌어야 하는지 확인할 수 없습니다."
    else:
        reflected = [cell for cell in target if cell.state == "반영"]
        remained = [cell for cell in target if cell.state == "잔존"]
        unknown = [cell for cell in target if cell.state == "불일치"]
        if unknown:
            status = "review"
            reason = (
                f"변경 대상 {len(target)}칸 중 {len(unknown)}칸이 두 승인본 어느 쪽과도 달라"
                " 사람 확인이 필요합니다."
            )
        elif remained and reflected:
            status = "partial"
            reason = (
                f"변경 대상 {len(target)}칸 중 {len(reflected)}칸만 반영되고"
                f" {len(remained)}칸은 이전 승인본으로 남아 있습니다."
            )
        elif remained:
            status = "mismatch"
            reason = f"변경 대상 {len(target)}칸 전체가 이전 승인본으로 남아 있습니다."
        else:
            status = "match"
            reason = f"변경 대상 {len(target)}칸 전체가 현재 승인본과 일치합니다."

    if stray:
        notes.append(
            f"두 승인본이 같은 자리 {len(stray)}칸이 관측본에서 달라졌습니다."
            " 이번 변경과 무관한 자리의 변화입니다."
        )
        if status == "match":
            status = "review"
            reason = (
                "변경 대상은 모두 반영되었지만 바뀌지 않아야 할 자리가 달라져"
                " 사람 확인이 필요합니다."
            )

    areas: list[Area] = []
    for group in _group([cell for cell in cells if cell.state != "유지"]):
        state = group[0].state
        box = _bounds(group)
        if state == "반영":
            # 의도한 변경이 들어간 자리다. 바뀌기 전과 후의 색을 보여준다.
            mask = _difference_flags(previous, approved, box)
            left = _dominant(previous, box, mask)
            right = _dominant(approved, box, mask)
        elif state == "잔존":
            # 바뀌어야 하는 자리인데 안 바뀌었다. 승인본의 색과 실제 색을 나란히 둔다.
            mask = _difference_flags(previous, approved, box)
            left = _dominant(approved, box, mask)
            right = _dominant(observed, box, mask)
        else:
            # 불일치와 예상 밖 변경. 어긋난 자리만 보고 승인본과 실제를 비교한다.
            mask = _difference_flags(approved, observed, box)
            left = _dominant(approved, box, mask)
            right = _dominant(observed, box, mask)
        areas.append(
            Area(
                state=state,
                box=box,
                cells=len(group),
                where=area_name(box, size),
                left=color_text(left),
                right=color_text(right),
            )
        )
    areas.sort(key=lambda area: area.cells, reverse=True)

    return Detail(
        status=status,
        reason=reason,
        cells=tuple(cells),
        areas=tuple(areas),
        counts=dict(counts),
        notes=tuple(notes),
    )


def analyse_paths(previous_path, approved_path, observed_path) -> Detail:
    """mock 폴더 기준 경로 세 개를 렌더링해 영역 분석을 수행한다."""
    return analyse_images(
        render_image(previous_path),
        render_image(approved_path),
        render_image(observed_path),
        same=cells_match if is_raster(observed_path) else bytes.__eq__,
    )


def describe(detail: Detail, limit: int = 3) -> tuple[str, ...]:
    """영역 분석을 사람이 읽는 문장으로 바꾼다. 큰 영역부터 limit개까지 적는다."""
    lines = [detail.reason]
    for area in detail.areas[:limit]:
        width = area.box[2] - area.box[0]
        height = area.box[3] - area.box[1]
        head = f"{area.where} 영역 {width}x{height} 픽셀"
        if area.state == "반영":
            lines.append(f"{head}이 {area.left}에서 {area.right}로 바뀌었습니다.")
        elif area.state == "잔존":
            lines.append(
                f"{head}이 바뀌지 않았습니다."
                f" 승인본은 {area.left}인데 실제는 {area.right}입니다."
            )
        elif area.state == "불일치":
            lines.append(
                f"{head}이 승인본과 다릅니다."
                f" 승인본은 {area.left}인데 실제는 {area.right}입니다."
            )
        else:
            lines.append(
                f"{head}은 바뀌지 않아야 하는데 달라졌습니다."
                f" 승인본은 {area.left}인데 실제는 {area.right}입니다."
            )
    remaining = len(detail.areas) - limit
    if remaining > 0:
        lines.append(f"같은 종류의 영역이 {remaining}곳 더 있습니다.")
    lines.extend(detail.notes)
    return tuple(lines)
