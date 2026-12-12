"""레이어를 하나씩 떼어 비교해 합성 결과에 묻힌 변경을 찾는다.

포켓트윈의 아이템은 한 장이 아니다. 앞머리는 네 겹, 눈은 다섯 겹까지 겹쳐 그린다.
겹쳐 누른 결과만 비교하면 뒤 레이어가 바뀌어도 앞 레이어가 덮은 자리는 똑같이 나온다.
바뀌었는데 안 바뀐 것으로 보고하게 된다.

이 모듈은 레이어를 한 장씩만 남겨 따로 렌더링하고 그 결과를 비교한다.
합성이 같은데 레이어가 다르면 가려진 변경이 있다는 근거다.

샘플은 SVG이므로 최상위 그리기 요소 하나를 레이어 한 장으로 본다.
실제 게임에서는 자산 파이프라인이 가진 레이어가 그 자리에 들어간다.
쪼개는 대상이 바뀌어도 한 장씩 떼어 비교한다는 방법은 그대로 쓴다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from io import BytesIO
from xml.etree import ElementTree

from PIL import Image, ImageOps
from resvg_py import svg_to_bytes

from tracky import thumbnail_compare
from tracky.thumbnail_compare import thumbnail_size


svg_namespace = "http://www.w3.org/2000/svg"

# 그림을 그리지 않고 다른 요소가 참조하는 요소들. 레이어로 세지 않고 모든 레이어에 함께 넣는다.
support_tags = ("defs", "style", "metadata", "title", "desc")

# 레이어 설명에 적을 속성. 무엇이 달라졌는지 짚을 때 쓴다.
described_attributes = ("fill", "stroke", "cx", "cy", "r", "rx", "ry", "width", "height", "transform")


@dataclass(frozen=True)
class Layer:
    """레이어 한 장."""

    index: int
    tag: str
    label: str
    digest: str
    blank: bool


@dataclass(frozen=True)
class LayerDiff:
    """두 그림의 레이어 비교 결과."""

    same: bool
    reason: str
    left_count: int
    right_count: int
    changed: tuple[int, ...]
    added: tuple[Layer, ...]
    removed: tuple[Layer, ...]
    notes: tuple[str, ...]
    # same, inserted, dropped, mixed 중 하나다. 끼어들거나 빠지면 뒤쪽 레이어가
    # 전부 밀려 모두 달라진 것처럼 보이므로, 소비하는 쪽이 이것을 보고 구분해야 한다.
    shape: str = "mixed"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def apply_tint(element, tints: dict[str, str]) -> None:
    """data-tint가 붙은 레이어의 색을 파라미터로 바꾼다.

    색은 자산에 박혀 있지 않고 런타임에 입힌다. 자산에 적힌 색은 임시값이다.
    색을 입히기 전에 그림을 재면 색변경 레이어들이 모두 같은 임시색이라
    서로를 가린 것처럼 보인다. 그래서 재기 전에 반드시 색을 입힌다.
    """
    slot = element.get("data-tint")
    if slot is None:
        return
    colour = tints.get(slot)
    if colour is None:
        return
    for node in element.iter():
        if node.get("fill") is not None:
            node.set("fill", colour)
        if node.get("stroke") is not None:
            node.set("stroke", colour)


def _label(element) -> str:
    """레이어를 사람이 알아볼 짧은 설명으로 바꾼다."""
    parts = [element.get("id") or _local(element.tag)]
    role = element.get("data-role") or element.get("data-part")
    if role:
        parts.append(f"[{role}]")
    for name in described_attributes:
        value = element.get(name)
        if value:
            parts.append(f"{name}={value}")
    path = element.get("d")
    if path:
        parts.append("d=" + (path[:20] + "..." if len(path) > 20 else path))
    if len(element):
        parts.append(f"자식 {len(element)}개")
    return " ".join(parts)


def _render(svg_text: str, resources_dir) -> Image.Image:
    png = svg_to_bytes(
        svg_string=svg_text,
        resources_dir=str(resources_dir),
        width=thumbnail_size,
        height=thumbnail_size,
        dpi=96,
    )
    with Image.open(BytesIO(png)) as image:
        return ImageOps.pad(
            image.convert("RGBA"), (thumbnail_size, thumbnail_size), color=(0, 0, 0, 0)
        )


def read_layers(path) -> tuple[Layer, ...]:
    """SVG를 레이어로 쪼개 한 장씩 렌더링한 결과를 돌려준다."""
    ElementTree.register_namespace("", svg_namespace)
    # mock_dir은 호출 시점에 읽는다. 값으로 가져오면 테스트가 경로를 바꿔치기해도
    # 이 모듈만 예전 폴더를 계속 보게 되고, 바뀐 파일이 아닌 옛 파일로 판정한다.
    image_path = thumbnail_compare.mock_dir / path
    root = ElementTree.fromstring(image_path.read_text(encoding="utf-8-sig"))
    support = [child for child in root if _local(child.tag) in support_tags]
    drawables = [child for child in root if _local(child.tag) not in support_tags]

    layers = []
    for index, element in enumerate(drawables):
        single = ElementTree.Element(root.tag, dict(root.attrib))
        for helper in support:
            single.append(helper)
        single.append(element)
        rendered = _render(
            ElementTree.tostring(single, encoding="unicode"), image_path.parent
        )
        raw = rendered.tobytes()
        layers.append(
            Layer(
                index=index,
                tag=_local(element.tag),
                label=_label(element),
                digest=hashlib.sha256(raw).hexdigest(),
                blank=not any(raw[3::4]),
            )
        )
    return tuple(layers)


def _render_subset(path, skip: int | None, tints: dict[str, str] | None = None) -> Image.Image:
    """레이어 하나를 빼고 나머지를 겹쳐 그린다. skip이 None이면 전부 그린다."""
    ElementTree.register_namespace("", svg_namespace)
    image_path = thumbnail_compare.mock_dir / path
    root = ElementTree.fromstring(image_path.read_text(encoding="utf-8-sig"))
    support = [child for child in root if _local(child.tag) in support_tags]
    drawables = [child for child in root if _local(child.tag) not in support_tags]

    rebuilt = ElementTree.Element(root.tag, dict(root.attrib))
    for helper in support:
        rebuilt.append(helper)
    for index, element in enumerate(drawables):
        if index == skip:
            continue
        if tints:
            apply_tint(element, tints)
        rebuilt.append(element)
    return _render(ElementTree.tostring(rebuilt, encoding="unicode"), image_path.parent)


def contribution(path, index: int, tints: dict[str, str] | None = None) -> int:
    """레이어 하나가 겹쳐 누른 결과에 몇 픽셀을 바꾸는지 센다.

    0이면 그 레이어는 이 그림에서 보이지 않는다. 뒤 레이어에 완전히 가려졌거나
    화면 밖에 있거나 비어 있다. 보이지 않는 레이어가 바뀌면 겹쳐 누른 결과를
    아무리 정밀하게 비교해도 그 변경은 잡을 수 없다.
    """
    whole = _render_subset(path, None, tints).tobytes()
    without = _render_subset(path, index, tints).tobytes()
    return sum(
        1
        for start in range(0, len(whole), 4)
        if whole[start : start + 4] != without[start : start + 4]
    )


@dataclass(frozen=True)
class Visibility:
    """레이어 하나가 이 그림에서 보이는지에 대한 판단."""

    index: int
    label: str
    pixels: int
    visible: bool
    reason: str


def visibility(path, index: int, tints: dict[str, str] | None = None) -> Visibility:
    """레이어가 이 그림에서 보이는 자리인지 판단한다.

    tints를 주면 색을 입힌 뒤에 잰다. 색변경 레이어가 있는 자산은 반드시 주어야 한다.
    """
    layers = read_layers(path)
    layer = layers[index]
    pixels = contribution(path, index, tints)
    if pixels > 0:
        return Visibility(index, layer.label, pixels, True,
                          f"이 그림에서 {pixels}픽셀을 차지합니다.")
    if layer.blank:
        return Visibility(index, layer.label, 0, False,
                          "혼자 그려도 아무것도 나오지 않습니다. 화면 밖이거나 비어 있습니다.")
    return Visibility(index, layer.label, 0, False,
                      "혼자 그리면 보이지만 겹치면 앞 레이어에 완전히 가려집니다.")


def visibility_map(path, tints: dict[str, str] | None = None) -> tuple[Visibility, ...]:
    """모든 레이어에 대해 보이는지를 판단한다."""
    return tuple(
        visibility(path, index, tints) for index in range(len(read_layers(path)))
    )


def compare_layers(approved_path, observed_path) -> LayerDiff:
    """승인본과 관측본의 레이어를 순서대로 비교한다."""
    left = read_layers(approved_path)
    right = read_layers(observed_path)
    shared = min(len(left), len(right))
    changed = tuple(
        index for index in range(shared) if left[index].digest != right[index].digest
    )
    added = tuple(right[shared:])
    removed = tuple(left[shared:])
    notes: list[str] = []

    if not changed and not added and not removed:
        return LayerDiff(
            same=True,
            reason=f"레이어 {len(left)}장이 모두 승인본과 같습니다.",
            left_count=len(left),
            right_count=len(right),
            changed=(),
            added=(),
            removed=(),
            notes=(),
            shape="same",
        )

    # 레이어가 한 장 끼어들거나 빠지면 그 뒤가 전부 밀려 모두 다른 것처럼 보인다.
    # 밀린 것인지 먼저 확인하면 설명이 훨씬 짧아진다.
    first = changed[0] if changed else shared
    left_digests = [layer.digest for layer in left]
    right_digests = [layer.digest for layer in right]
    if len(right) == len(left) + 1 and left_digests[first:] == right_digests[first + 1 :]:
        inserted = right[first]
        hidden = " 이 레이어는 혼자 그리면 아무것도 보이지 않습니다." if inserted.blank else ""
        return LayerDiff(
            same=False,
            reason=(
                f"레이어 {len(left)}장 사이 {first + 1}번째 자리에 한 장이 끼어들었습니다."
                " 뒤쪽 레이어는 그대로 밀렸습니다."
            ),
            left_count=len(left),
            right_count=len(right),
            changed=(first,),
            added=(inserted,),
            removed=(),
            notes=(f"끼어든 레이어는 {inserted.label}입니다.{hidden}",),
            shape="inserted",
        )
    if len(left) == len(right) + 1 and left_digests[first + 1 :] == right_digests[first:]:
        dropped = left[first]
        return LayerDiff(
            same=False,
            reason=(
                f"승인본의 {first + 1}번째 레이어가 실제에서 빠졌습니다."
                " 뒤쪽 레이어는 그대로 당겨졌습니다."
            ),
            left_count=len(left),
            right_count=len(right),
            changed=(first,),
            added=(),
            removed=(dropped,),
            notes=(f"빠진 레이어는 {dropped.label}입니다.",),
            shape="dropped",
        )

    pieces = []
    if changed:
        pieces.append(f"{len(changed)}장이 다릅니다")
        for index in changed[:3]:
            notes.append(
                f"{index + 1}번째 레이어가 다릅니다."
                f" 승인본은 {left[index].label}, 실제는 {right[index].label}입니다."
            )
    if added:
        pieces.append(f"{len(added)}장이 더 있습니다")
        for layer in added[:3]:
            hidden = " 이 레이어는 혼자 그리면 아무것도 보이지 않습니다." if layer.blank else ""
            notes.append(f"실제에만 있는 레이어입니다. {layer.label}.{hidden}")
    if removed:
        pieces.append(f"{len(removed)}장이 빠졌습니다")
        for layer in removed[:3]:
            notes.append(f"승인본에만 있는 레이어입니다. {layer.label}.")

    return LayerDiff(
        same=False,
        reason=f"레이어를 한 장씩 비교했습니다. {', '.join(pieces)}.",
        left_count=len(left),
        right_count=len(right),
        changed=changed,
        added=added,
        removed=removed,
        notes=tuple(notes),
        shape="mixed",
    )


def check_hidden_change(approved_path, observed_path, composite_same: bool) -> dict:
    """합성 결과와 레이어 비교를 맞춰 보고 가려진 변경인지 가린다.

    composite_same은 합성 결과가 승인본과 같은지다. 전체 픽셀 비교의 결과를 그대로 넣는다.
    합성이 같은데 레이어가 다르면 보이지 않는 자리에 차이가 있다는 뜻이다.
    이때 반영 완료를 유지하지 않고 확인 필요로 내린다. 다만 이전 승인본 잔존이라고
    단정하지는 않는다. 보이지 않는 차이를 찾은 것이지 무엇인지 안 것은 아니다.
    """
    try:
        diff = compare_layers(approved_path, observed_path)
    except (OSError, ValueError, ElementTree.ParseError) as error:
        return {
            "checked": False,
            "hidden": False,
            "reason": f"레이어를 쪼개 읽을 수 없어 가려진 변경을 확인하지 못했습니다. {error}",
            "notes": [],
        }

    hidden = composite_same and not diff.same
    if hidden:
        reason = (
            "합성 결과는 현재 승인본과 같지만 레이어를 한 장씩 비교하면 다릅니다."
            " 보이지 않는 자리에 차이가 있어 확인이 필요합니다."
        )
    elif composite_same:
        reason = "합성 결과와 레이어가 모두 승인본과 같습니다."
    else:
        reason = f"합성 결과가 이미 승인본과 다릅니다. {diff.reason}"
    return {
        "checked": True,
        "hidden": hidden,
        "reason": reason,
        "layer_counts": [diff.left_count, diff.right_count],
        "notes": list(diff.notes),
    }
