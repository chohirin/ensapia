"""아바타에 아이템을 입혀 한 장으로 합성한다.

실제 게임의 구조를 따른다. 아이템 자산에는 최종 색이 들어 있지 않고, 색은 런타임에
파라미터로 입힌다. 조사한 내용에 따르면 포켓트윈은 색 두 개를 셰이더에 넘겨 보간해
입히며, 아이템 하나가 여러 레이어다.

그래서 합성 결과는 두 가지 입력에서 나온다.

    자산    레이어의 모양. 파일에 들어 있다.
    색      레이어에 입힐 색. items.json의 파라미터에 들어 있다.

이 구분이 판정에서 중요하다. 색만 바뀐 변경은 자산 파일을 비교해도 잡히지 않고,
자산만 바뀐 변경은 색 파라미터를 비교해도 잡히지 않는다. 둘을 따로 보아야 한다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from io import BytesIO
from xml.etree import ElementTree

from PIL import Image, ImageOps
from resvg_py import svg_to_bytes

from tracky import thumbnail_compare
from tracky.thumbnail_compare import thumbnail_size


svg_namespace = "http://www.w3.org/2000/svg"

# data-tint 자리에 색이 주어지지 않았을 때 쓰는 색. 자산에 적혀 있는 값을 그대로 둔다.
# 색을 입히지 못했다는 사실이 화면에 드러나야 하므로 눈에 띄는 색으로 덮지 않는다.
keep_asset_colour = None


@dataclass(frozen=True)
class WornLayer:
    """합성에 들어간 레이어 한 장의 기록."""

    source: str
    layer_id: str
    role: str
    tint_slot: str | None
    tint_colour: str | None
    asset_digest: str


@dataclass(frozen=True)
class Composition:
    """합성 결과와 그 근거."""

    svg: str
    layers: tuple[WornLayer, ...]
    missing_tints: tuple[str, ...]
    asset_digests: dict[str, str]
    tint_digest: str


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def read_items(name: str = "items.json") -> dict:
    return json.loads(
        (thumbnail_compare.mock_dir / name).read_text(encoding="utf-8")
    )


def _apply_tint(element, tints: dict[str, str], slot: str) -> None:
    """레이어와 그 자식들의 fill을 색 파라미터로 바꾼다."""
    colour = tints.get(slot)
    if colour is None:
        return
    for node in element.iter():
        if node.get("fill") is not None:
            node.set("fill", colour)
        if node.get("stroke") is not None:
            node.set("stroke", colour)


def compose(items: dict | None = None) -> Composition:
    """아바타와 착용 아이템을 그리는 순서대로 쌓아 한 장의 SVG를 만든다."""
    ElementTree.register_namespace("", svg_namespace)
    items = items if items is not None else read_items()

    root = ElementTree.Element(
        f"{{{svg_namespace}}}svg",
        {
            "viewBox": f"0 0 {thumbnail_size} {thumbnail_size}",
            "width": str(thumbnail_size),
            "height": str(thumbnail_size),
        },
    )
    layers: list[WornLayer] = []
    missing: list[str] = []
    digests: dict[str, str] = {}

    sources = [items["avatar"]] + sorted(items["worn"], key=lambda worn: worn["order"])
    for source in sources:
        asset = source["asset"]
        raw = (thumbnail_compare.mock_dir / asset).read_bytes()
        digests[asset] = hashlib.sha256(raw).hexdigest()
        tints = source.get("tint") or {}
        parsed = ElementTree.fromstring(raw.decode("utf-8-sig"))
        for child in parsed:
            if _local(child.tag) in ("defs", "style", "metadata", "title", "desc"):
                root.append(child)
                continue
            slot = child.get("data-tint")
            if slot is not None and slot not in tints:
                missing.append(f"{asset} 의 {child.get('id') or _local(child.tag)} ({slot})")
            if slot is not None:
                _apply_tint(child, tints, slot)
            root.append(child)
            layers.append(
                WornLayer(
                    source=asset,
                    layer_id=child.get("id") or _local(child.tag),
                    role=child.get("data-role") or child.get("data-part") or "",
                    tint_slot=slot,
                    tint_colour=tints.get(slot) if slot else None,
                    asset_digest=digests[asset],
                )
            )

    tint_payload = json.dumps(
        {
            "avatar": items["avatar"].get("tint", {}),
            "worn": {worn["item_id"]: worn.get("tint", {}) for worn in items["worn"]},
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return Composition(
        svg=ElementTree.tostring(root, encoding="unicode"),
        layers=tuple(layers),
        missing_tints=tuple(missing),
        asset_digests=digests,
        tint_digest=hashlib.sha256(tint_payload.encode("utf-8")).hexdigest(),
    )


def render(composition: Composition) -> Image.Image:
    """합성한 SVG를 고정 크기 RGBA 이미지로 렌더링한다."""
    png = svg_to_bytes(
        svg_string=composition.svg,
        resources_dir=str(thumbnail_compare.mock_dir),
        width=thumbnail_size,
        height=thumbnail_size,
        dpi=96,
    )
    with Image.open(BytesIO(png)) as image:
        return ImageOps.pad(
            image.convert("RGBA"), (thumbnail_size, thumbnail_size), color=(0, 0, 0, 0)
        )


def render_worn(items: dict | None = None) -> tuple[Image.Image, Composition]:
    composition = compose(items)
    return render(composition), composition


def apply_change(items: dict, change: dict) -> dict:
    """샘플에 적힌 변경을 착용 상태에 적용한 사본을 만든다. 원본은 바꾸지 않는다."""
    copied = json.loads(json.dumps(items, ensure_ascii=False))
    target = next(
        worn for worn in copied["worn"] if worn["item_id"] == change["item_id"]
    )
    kind = change["kind"]
    if kind == "set_tint":
        target["tint"][change["slot"]] = change["value"]
    elif kind == "drop_tint":
        target["tint"].pop(change["slot"], None)
    elif kind == "swap_asset":
        target["asset"] = change["value"]
    else:
        raise ValueError(f"모르는 변경 종류입니다. {kind}")
    return copied


def compare_worn(before_items: dict, after_items: dict) -> dict:
    """착용 상태 두 벌을 세 입력으로 나누어 비교하고 판정 근거를 만든다.

    합성 결과 하나만 보면 가려진 변경을 놓친다. 자산과 색 파라미터와 합성 결과를
    따로 비교하고, 입력이 바뀌었는데 합성이 그대로이면 보이지 않는 차이로 본다.
    """
    before_image, before = render_worn(before_items)
    after_image, after = render_worn(after_items)
    diff = inspect_inputs(before, after)
    composite_changed = before_image.tobytes() != after_image.tobytes()
    missing = bool(after.missing_tints)
    input_changed = bool(diff["asset_changed"]) or diff["tint_changed"]

    if missing:
        status = "review"
        reason = (
            "색 파라미터가 빠져 자산에 적힌 임시 색이 그대로 나갔습니다."
            f" 색을 입히지 못한 자리는 {', '.join(after.missing_tints)}입니다."
        )
    elif input_changed and not composite_changed:
        status = "review"
        reason = (
            "자산이나 색이 바뀌었는데 겹쳐 누른 결과는 그대로입니다."
            " 앞 레이어에 가려 보이지 않는 차이가 있어 확인이 필요합니다."
        )
    elif input_changed:
        status = "changed"
        reason = " ".join(diff["lines"])
    elif composite_changed:
        status = "review"
        reason = "입력은 그대로인데 합성 결과가 달라졌습니다. 다른 원인이 있습니다."
    else:
        status = "same"
        reason = "자산과 색 파라미터와 합성 결과가 모두 그대로입니다."

    return {
        "status": status,
        "reason": reason,
        "asset_changed": diff["asset_changed"],
        "tint_changed": diff["tint_changed"],
        "composite_changed": composite_changed,
        "missing_tint": missing,
        "missing_tints": list(after.missing_tints),
        "lines": diff["lines"],
    }


def inspect_inputs(before: Composition, after: Composition) -> dict:
    """합성의 두 입력을 따로 비교한다. 자산과 색을 구분해 무엇이 바뀌었는지 가린다.

    합성 결과만 비교하면 색만 바뀐 변경과 자산만 바뀐 변경을 구별할 수 없다.
    입력을 나눠 보면 어느 쪽이 바뀌었는지 말할 수 있다.
    """
    asset_changed = sorted(
        asset
        for asset in set(before.asset_digests) | set(after.asset_digests)
        if before.asset_digests.get(asset) != after.asset_digests.get(asset)
    )
    tint_changed = before.tint_digest != after.tint_digest
    lines = []
    if asset_changed:
        lines.append("자산이 바뀐 파일은 " + ", ".join(asset_changed) + "입니다.")
    if tint_changed:
        lines.append("색 파라미터가 바뀌었습니다.")
    if not lines:
        lines.append("자산과 색 파라미터가 모두 그대로입니다.")
    return {
        "asset_changed": asset_changed,
        "tint_changed": tint_changed,
        "lines": lines,
    }
