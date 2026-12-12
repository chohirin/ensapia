"""검수용 빌드 없이 화면을 받아 오는 길을 확인한다."""

from pathlib import Path

import pytest
from PIL import Image

from tracky import device_capture
from tracky import screen_capture


def plain(color=(200, 180, 190), size=(240, 480)):
    return Image.new("RGB", size, color)


def with_patch(base, box, color):
    copy = base.copy()
    copy.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), color), (box[0], box[1]))
    return copy


def test_같은_화면_세_장이면_움직이는_자리가_없다():
    frame = plain()
    assert device_capture.moving_boxes([frame, frame.copy(), frame.copy()]) == ()


def test_프레임마다_달라지는_자리를_찾는다():
    base = plain()
    frames = [base,
              with_patch(base, (40, 60, 120, 160), (20, 20, 20)),
              base.copy()]
    boxes = device_capture.moving_boxes(frames, margin=0)
    assert boxes
    left, top, right, bottom = boxes[0]
    assert left <= 40 and top <= 60 and right >= 120 and bottom >= 160


def test_둘레를_한_칸_더_덮는다():
    base = plain()
    frames = [base, with_patch(base, (40, 60, 120, 160), (20, 20, 20))]
    tight = device_capture.moving_boxes(frames, margin=0)[0]
    wide = device_capture.moving_boxes(frames, margin=1)[0]
    assert wide[0] <= tight[0] and wide[2] >= tight[2]


def test_한_장이면_움직임을_판단하지_않는다():
    assert device_capture.moving_boxes([plain()]) == ()


def test_중앙값은_한_장만_흔들린_자리를_버린다():
    base = plain()
    흔들림 = with_patch(base, (10, 10, 50, 50), (0, 0, 0))
    steady = device_capture.steady_frame([base, 흔들림, base.copy()])
    assert steady.getpixel((20, 20)) == base.getpixel((20, 20))


def test_중앙값은_두_장이_같으면_그_값을_남긴다():
    base = plain()
    바뀜 = with_patch(base, (10, 10, 50, 50), (0, 0, 0))
    steady = device_capture.steady_frame([바뀜, 바뀜.copy(), base])
    assert steady.getpixel((20, 20)) == (0, 0, 0)


def test_프레임이_없으면_막는다():
    with pytest.raises(ValueError):
        device_capture.steady_frame([])


def test_기준_조각이_맞으면_같은_화면으로_본다():
    base = plain()
    box = (0, 0, 120, 120)
    ok, share = device_capture.confirm_anchor(base, base.crop(box), box)
    assert ok and share == 0


def test_기준_조각이_다르면_다른_화면으로_본다():
    base = plain()
    box = (0, 0, 120, 120)
    다른화면 = plain(color=(30, 90, 30))
    ok, share = device_capture.confirm_anchor(다른화면, base.crop(box), box)
    assert not ok and share > device_capture.anchor_share


def test_기준_조각_크기가_다르면_다른_화면으로_본다():
    base = plain()
    ok, share = device_capture.confirm_anchor(base, base.crop((0, 0, 60, 60)), (0, 0, 120, 120))
    assert not ok and share == 1.0


def test_좌표를_재지_않은_길은_돌지_않는다():
    routes = device_capture.load_routes()
    route = routes["game-closet-solo"]
    assert device_capture.missing_steps(route)
    with pytest.raises(ValueError) as 막힘:
        device_capture.take(device_capture.ScriptedShell([plain()]), route)
    assert "재어 넣어야" in str(막힘.value)


def test_좌표가_있으면_그_자리를_누르고_찍는다():
    frame = plain()
    shell = device_capture.ScriptedShell([frame, frame.copy(), frame.copy()])
    route = device_capture.Route(
        slot="게임-시험", label="시험", anchor=None, anchor_box=None,
        steps=(device_capture.Step("tap", (10, 20), "단추"),),
    )
    shot = device_capture.take(shell, route, frames=3)
    assert shell.taps == [(10, 20)]
    assert shot.frames == 3 and shot.steady and shot.moving == ()
    assert "멈춰 있는 화면" in shot.reason


def test_움직이는_화면은_자리와_함께_보고한다():
    base = plain()
    shell = device_capture.ScriptedShell([base,
                                          with_patch(base, (40, 60, 160, 200), (10, 10, 10)),
                                          base.copy()])
    route = device_capture.Route("게임-시험", "시험", (), None, None)
    shot = device_capture.take(shell, route, frames=3)
    assert shot.moving and not shot.steady
    lines = device_capture.describe(shot)
    assert any("스스로 움직입니다" in line for line in lines)
    assert any("확인 못 했다고" in line for line in lines)


def test_길_설명에_있는_화면은_캡처_규칙에도_있어야_한다():
    routes = device_capture.load_routes()
    screens = screen_capture.load_screens()
    for slot in routes:
        if slot.endswith("-solo"):
            continue
        assert slot in screens, slot


def test_선반_칸을_같은_간격으로_나눈다():
    boxes = screen_capture.grid_boxes((20, 100), (200, 220), (206, 240), 5, 3)
    assert len(boxes) == 15
    assert boxes[0] == (20, 100, 220, 320)
    assert boxes[1][0] - boxes[0][0] == 206
    assert boxes[5][1] - boxes[0][1] == 240


def test_화면_밖으로_나가는_칸은_잘라_내지_않는다():
    image = plain(size=(300, 300))
    boxes = screen_capture.grid_boxes((0, 0), (100, 100), (200, 200), 3, 3)
    pieces = screen_capture.cut_cells(image, boxes)
    assert set(pieces) == {0, 1, 3, 4}


def test_선반_자리는_아직_잰_값이_아니라고_적혀_있다():
    import json
    plan = json.loads(Path("mock/capture-plan.json").read_text(encoding="utf-8"))
    assert plan["shelf"]["measured"] is False
