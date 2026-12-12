"""검수용 빌드 없이 게임 화면을 받아 온다.

왜 이 모듈이 생겼는가.

게임 안의 오브젝트를 직접 묻는 길은 SDK를 넣은 검수용 빌드를 받아야 열린다. 빌드는
허락이 필요하고 허락은 받을 수 없다. 그래서 허락이 필요 없는 것만으로 같은 일을 어디까지
할 수 있는지 다시 짰다. 쓰는 것은 스토어에 올라와 있는 그 앱과 안드로이드가 원래 주는
명령 둘이다.

    adb exec-out screencap -p      지금 화면을 그림으로 받는다
    adb shell input tap x y        화면을 누른다

이 둘은 운영체제가 개발자에게 주는 기능이고 앱을 고치지도 뜯지도 않는다. 자산 묶음을
풀거나 통신을 가로채는 길도 있지만 쓰지 않는다. 그쪽은 약관을 건드리고 검수 도구가
가져도 되는 권한을 넘는다.

빌드 없이 못 하던 두 가지를 어떻게 메우는가.

첫째는 가림이다. 겉옷에 덮인 속옷은 화면에 안 나오니 그림으로는 확인할 수 없었다.
빌드 대신 옷장을 쓴다. 옷장에서 그 아이템만 입히고 덮는 것을 벗기면 가려질 레이어가
그대로 화면에 나온다. 보이게 만들어 놓고 찍는 것이다. 승인본도 같은 조합으로 렌더해
견준다. 사람이 손으로 하던 일을 좌표 순서로 적어 두면 늘 같은 조합이 나온다.

둘째는 움직임이다. 옷장에서는 아바타가 가만히 서 있는 것을 쟀지만 걷거나 다른 화면에서는
움직일 수 있다. 움직이는 자리를 전후로 견주면 매번 바뀌었다고 나온다. 그래서 찍기 전에
같은 화면을 연달아 여러 장 찍어 프레임끼리 견준다. 아무것도 건드리지 않았는데 달라진
칸이 움직이는 자리다. 그 자리는 전후 비교에서 덮고 보고, 덮었다는 사실과 자리를 함께
적는다. 움직이는 자리에 변경이 걸려 있으면 반영 완료라고 말하지 않는다. 확인 못 한 것을
확인했다고 적지 않는 것이 이 도구의 전제다.

기기가 없어도 돌아간다. 화면을 주는 쪽을 갈라 두어 기록된 캡처를 순서대로 돌려주는
껍데기로 같은 판정을 돌릴 수 있다.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops

from tracky import notice_region


# 같은 화면을 몇 장 연달아 찍어 움직이는 자리를 찾을지. 셋이면 중앙값을 바로 구할 수 있다.
# 중앙값은 한 장이 흔들려도 가운데 값이 살아남으므로 흔들린 프레임에 끌려가지 않는다.
probe_frames = 3

# 움직이는 자리를 덮을 때 둘레로 더 덮을 칸 수. 움직임은 경계에서 번지므로 칸 하나를
# 더 덮는다. 더 덮으면 볼 자리가 줄어드는 손해가 있어 하나로 둔다.
moving_margin = 1

# 기준 조각이 맞는지 보는 문턱. 이 비율을 넘게 달라지면 다른 화면으로 본다.
anchor_share = 0.1

# 누른 뒤 화면이 바뀌기를 기다리는 시간.
tap_wait = 1.2

plan_path = Path(__file__).resolve().parents[1] / "mock" / "capture-plan.json"


@dataclass(frozen=True)
class Step:
    """화면으로 가는 한 걸음."""

    kind: str
    where: tuple[int, int] | None
    label: str


@dataclass(frozen=True)
class Route:
    """한 화면까지 가는 길과 그 화면을 알아보는 기준 조각."""

    slot: str
    label: str
    steps: tuple[Step, ...]
    anchor: str | None
    anchor_box: tuple[int, int, int, int] | None
    note: str | None = None


@dataclass(frozen=True)
class Shot:
    """한 화면에서 받아 온 것."""

    slot: str
    image: Image.Image
    moving: tuple[tuple[int, int, int, int], ...]
    frames: int
    confirmed: bool | None
    reason: str

    @property
    def steady(self) -> bool:
        return not self.moving


class AdbShell:
    """실제 기기나 에뮬레이터에 붙는다."""

    def __init__(self, serial: str | None = None, binary: str = "adb"):
        self.serial = serial
        self.binary = binary

    def _args(self, *rest: str) -> list[str]:
        head = [self.binary]
        if self.serial:
            head += ["-s", self.serial]
        return head + list(rest)

    def screencap(self) -> Image.Image:
        done = subprocess.run(self._args("exec-out", "screencap", "-p"),
                              capture_output=True, check=True)
        return Image.open(BytesIO(done.stdout)).convert("RGB")

    def tap(self, x: int, y: int) -> None:
        subprocess.run(self._args("shell", "input", "tap", str(x), str(y)),
                       capture_output=True, check=True)

    def wait(self, seconds: float = tap_wait) -> None:
        time.sleep(seconds)


class ScriptedShell:
    """받아 둔 캡처를 순서대로 돌려준다.

    기기가 없어도 판정하는 쪽을 돌려 볼 수 있어야 한다. 누르는 명령은 받아만 두고
    아무것도 하지 않는다.
    """

    def __init__(self, images):
        self.images = [Image.open(item).convert("RGB") if isinstance(item, (str, Path))
                       else item.convert("RGB") for item in images]
        self.taps: list[tuple[int, int]] = []
        self.index = 0

    def screencap(self) -> Image.Image:
        if not self.images:
            raise RuntimeError("돌려줄 캡처가 없습니다.")
        image = self.images[min(self.index, len(self.images) - 1)]
        self.index += 1
        return image

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))

    def wait(self, seconds: float = tap_wait) -> None:
        return None


def load_routes(path: Path | str = plan_path) -> dict[str, Route]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    routes = {}
    for entry in payload["routes"]:
        steps = tuple(
            Step(kind=step.get("kind", "tap"),
                 where=tuple(step["at"]) if step.get("at") else None,
                 label=step.get("label", ""))
            for step in entry.get("steps", ())
        )
        box = entry.get("anchor_box")
        routes[entry["slot"]] = Route(
            slot=entry["slot"],
            label=entry["label"],
            steps=steps,
            anchor=entry.get("anchor"),
            anchor_box=tuple(box) if box else None,
            note=entry.get("note"),
        )
    return routes


def steady_frame(frames) -> Image.Image:
    """여러 장에서 흔들림에 덜 끌려가는 한 장을 만든다.

    세 장이면 픽셀마다 가운데 값을 고른다. 가운데 값은 max(min(a,b), min(b,c), min(a,c))
    으로 구할 수 있어 픽셀을 하나씩 돌지 않아도 된다. 한 장뿐이면 그 장을 그대로 쓴다.
    """
    frames = list(frames)
    if not frames:
        raise ValueError("프레임이 없습니다.")
    if len(frames) == 1:
        return frames[0]
    if len(frames) == 2:
        return frames[0]
    first, second, third = frames[0], frames[1], frames[2]
    return ImageChops.lighter(
        ImageChops.lighter(ImageChops.darker(first, second),
                           ImageChops.darker(second, third)),
        ImageChops.darker(first, third),
    )


def moving_boxes(frames, margin: int = moving_margin):
    """아무것도 건드리지 않았는데 달라진 자리를 찾는다.

    연달아 찍은 프레임끼리 견준다. 사람이 아무 조작도 하지 않은 사이에 달라진 칸이면
    그 자리는 게임이 스스로 움직이는 자리다. 깜빡이는 효과, 돌아가는 연출, 흐르는
    글자가 여기 걸린다.
    """
    frames = list(frames)
    if len(frames) < 2:
        return ()

    moving = set()
    cell = columns = rows = 0
    for index in range(len(frames) - 1):
        before, after = frames[index], frames[index + 1]
        if before.size != after.size:
            continue
        scan = notice_region.changed_cells(before, after)
        cell, columns, rows = scan.cell, scan.columns, scan.rows
        moving |= set(scan.changed)
    if not moving or not cell:
        return ()

    grown = set()
    for col, row in moving:
        for dx in range(-margin, margin + 1):
            for dy in range(-margin, margin + 1):
                near = (col + dx, row + dy)
                if 0 <= near[0] < columns and 0 <= near[1] < rows:
                    grown.add(near)

    width, height = frames[0].size
    boxes = []
    for batch in notice_region._group(grown):
        left = min(col for col, _ in batch) * cell
        top = min(row for _, row in batch) * cell
        right = min(width, (max(col for col, _ in batch) + 1) * cell)
        bottom = min(height, (max(row for _, row in batch) + 1) * cell)
        boxes.append((left, top, right, bottom))
    boxes.sort(key=lambda box: (box[1], box[0]))
    return tuple(boxes)


def confirm_anchor(image: Image.Image, anchor: Image.Image,
                   box: tuple[int, int, int, int]) -> tuple[bool, float]:
    """찍은 화면이 찍으려던 화면인지 본다.

    좌표를 눌러 화면을 옮기므로 한 번 어긋나면 그 뒤로 전부 엉뚱한 화면을 찍는다.
    그걸 모르고 견주면 다 바뀌었다고 보고한다. 그래서 화면마다 그 화면에만 있는 조각을
    기준으로 두고 그 자리만 맞춰 본다. 조각은 아바타가 아니라 화면 틀에서 고른다.
    아바타는 옷을 갈아입으면 달라지기 때문이다.
    """
    piece = image.crop(box)
    if piece.size != anchor.size:
        return False, 1.0
    scan = notice_region.changed_cells(piece, anchor.convert("RGB"))
    total = scan.columns * scan.rows
    share = len(scan.changed) / total if total else 0.0
    return share <= anchor_share, share


def missing_steps(route: Route) -> tuple[str, ...]:
    """좌표를 아직 재지 않은 걸음을 모은다.

    누를 자리는 기기 해상도마다 다르다. 적어 둔 좌표를 다른 기기에서 그냥 쓰면 엉뚱한
    데를 누른다. 그래서 재지 않은 걸음은 빈 자리로 두고 돌리기 전에 막는다. 아무 데나
    눌러 놓고 찍은 캡처로 판정하는 것이 가장 나쁘다.
    """
    return tuple(step.label for step in route.steps
                 if step.kind == "tap" and not step.where)


def take(shell, route: Route, frames: int = probe_frames,
         anchor_dir: Path | str | None = None) -> Shot:
    """길을 따라 화면으로 가서 찍는다."""
    waiting = missing_steps(route)
    if waiting:
        raise ValueError(
            f"{route.label} 화면으로 가는 좌표가 아직 없습니다: {', '.join(waiting)}."
            " 기기에서 눌러 보고 재어 넣어야 합니다."
        )
    for step in route.steps:
        if step.kind == "tap" and step.where:
            shell.tap(*step.where)
            shell.wait()
        elif step.kind == "wait":
            shell.wait()

    shots = [shell.screencap() for _ in range(max(1, frames))]
    moving = moving_boxes(shots)
    image = steady_frame(shots)

    confirmed = None
    reason = f"{route.label} 화면을 {len(shots)}장 찍었습니다."
    if route.anchor and route.anchor_box and anchor_dir:
        anchor_file = Path(anchor_dir) / route.anchor
        if anchor_file.exists():
            with Image.open(anchor_file) as piece:
                confirmed, share = confirm_anchor(image, piece, route.anchor_box)
            if not confirmed:
                reason = (f"{route.label} 화면이 아닙니다. 기준 조각이"
                          f" {round(share * 100)}퍼센트 다릅니다. 누르는 좌표가"
                          " 어긋났거나 중간에 안내 창이 떴을 수 있습니다.")
    if moving:
        reason += f" 스스로 움직이는 자리 {len(moving)}곳을 찾았습니다."
    else:
        reason += " 프레임끼리 달라진 자리가 없어 멈춰 있는 화면입니다."
    return Shot(route.slot, image, moving, len(shots), confirmed, reason)


def describe(shot: Shot) -> list[str]:
    """찍은 결과를 사람이 읽을 줄로 바꾼다."""
    lines = [shot.reason]
    if shot.confirmed is False:
        lines.append("이 캡처로는 판정하지 않습니다. 길을 다시 맞춰야 합니다.")
        return lines
    for box in shot.moving:
        where = notice_region.where_text(box, shot.image.size)
        lines.append(
            f"{where}{notice_region.subject_particle(where)} 스스로 움직입니다."
            f" 가로 {box[0]}에서 {box[2]}, 세로 {box[1]}에서 {box[3]} 자리는 덮고 봅니다."
        )
    if shot.moving:
        lines.append(
            "덮은 자리에 바뀐 레이어가 걸려 있으면 반영되었다고 말하지 않고"
            " 확인 못 했다고 적습니다."
        )
    return lines
