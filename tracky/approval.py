"""승인본을 받아 무엇이 바뀌었고 그것이 검증 가능한지 판단한다.

디자인 도구는 레이어 단위로 내보낼 수 있다. 그래서 승인본 쪽은 레이어를 알 수 있다.
반면 관측본은 겹쳐 누른 결과 한 장뿐이다. 양쪽이 가진 정보가 다르다.

이 비대칭에서 중요한 것이 나온다. 승인본에서 어느 레이어가 바뀌었는지 알면, 그 레이어가
이 노출면에서 보이는 자리인지 미리 판단할 수 있다. 바뀐 레이어가 앞 레이어에 가려져
있으면 겹쳐 누른 결과를 아무리 정밀하게 비교해도 그 변경은 확인할 수 없다.

그때 반영 완료라고 말하면 거짓이다. 확인할 수 없다고 말해야 한다. 이 모듈이 그 구분을 만든다.

연동 구현은 차예린 담당이다. 이 모듈은 연동이 무엇을 건네야 하는지를 정하고, 받은 것으로
무엇을 판단할지를 맡는다. 연동이 아직 없어도 샘플로 같은 모양을 만들어 돌릴 수 있다.
"""

from __future__ import annotations

from dataclasses import dataclass

from tracky import layer_compare


# 연동이 반드시 채워야 하는 항목. 하나라도 빠지면 승인본으로 쓰지 않는다.
required_fields = ("item_id", "version_label", "approved_at", "approver", "asset")

# 레이어 하나가 채워야 하는 항목.
required_layer_fields = ("id", "label")


@dataclass(frozen=True)
class Approval:
    """승인본 한 벌. 합성본과 레이어 목록과 색 파라미터를 함께 가진다."""

    item_id: str
    version_label: str
    approved_at: str
    approver: str
    asset: str
    tints: dict
    layers: tuple[layer_compare.Layer, ...]


@dataclass(frozen=True)
class LayerChange:
    """바뀐 레이어 하나와 그것이 노출면에서 확인 가능한지."""

    index: int
    label: str
    kind: str
    visible: bool
    pixels: int
    reason: str


@dataclass(frozen=True)
class ChangePlan:
    """이번 변경에서 무엇을 확인할 수 있고 무엇을 확인할 수 없는지."""

    item_id: str
    from_version: str
    to_version: str
    changes: tuple[LayerChange, ...]
    verifiable: bool
    reason: str

    @property
    def blind(self) -> tuple[LayerChange, ...]:
        return tuple(change for change in self.changes if not change.visible)


def from_sample(items: dict, item_id: str, asset: str | None = None,
                version_label: str = "샘플", approved_at: str = "",
                approver: str = "샘플") -> Approval:
    """샘플의 착용 상태에서 승인본 한 벌을 만든다. 연동이 없을 때 쓴다."""
    worn = next(entry for entry in items["worn"] if entry["item_id"] == item_id)
    path = asset or worn["asset"]
    return Approval(
        item_id=item_id,
        version_label=version_label,
        approved_at=approved_at,
        approver=approver,
        asset=path,
        tints=dict(worn.get("tint") or {}),
        layers=layer_compare.read_layers(path),
    )


def from_payload(payload: dict) -> Approval:
    """연동이 건넨 자료를 승인본으로 바꾼다.

    연동이 건네야 하는 모양은 다음과 같다.

        {
          "item_id":       아이템 식별자,
          "version_label": 승인 버전의 이름,
          "approved_at":   승인 시각,
          "approver":      승인한 사람,
          "asset":         합성본이 있는 경로,
          "tints":         색 파라미터. 없으면 빈 것으로 본다,
          "layers":        [{"id": ..., "label": ...}, ...] 또는 생략
        }

    layers를 주지 않으면 asset을 레이어로 쪼개 채운다. 디자인 도구가 레이어를 따로
    내보내 주면 그것을 쓰고, 합성본만 오면 쪼개서 쓴다. 어느 쪽이든 뒤의 판단은 같다.

    빠진 항목이 있으면 조용히 넘어가지 않고 멈춘다. 승인본이 불완전한 채로 판정하면
    무엇을 기준으로 판정했는지 알 수 없게 된다.
    """
    missing = [field for field in required_fields if not payload.get(field)]
    if missing:
        raise ValueError(
            f"승인본에 {', '.join(missing)} 항목이 없습니다. 연동이 채워야 합니다."
        )
    given = payload.get("layers")
    if given:
        for entry in given:
            absent = [field for field in required_layer_fields if not entry.get(field)]
            if absent:
                raise ValueError(f"레이어에 {', '.join(absent)} 항목이 없습니다.")
    layers = layer_compare.read_layers(payload["asset"])
    if given and len(given) != len(layers):
        raise ValueError(
            f"연동이 준 레이어는 {len(given)}장인데 자산을 쪼개면 {len(layers)}장입니다."
            " 어느 쪽이 맞는지 확인해야 합니다."
        )
    if given:
        layers = tuple(
            layer_compare.Layer(
                index=layer.index,
                tag=layer.tag,
                label=entry["label"],
                digest=layer.digest,
                blank=layer.blank,
            )
            for layer, entry in zip(layers, given)
        )
    return Approval(
        item_id=payload["item_id"],
        version_label=payload["version_label"],
        approved_at=payload["approved_at"],
        approver=payload["approver"],
        asset=payload["asset"],
        tints=dict(payload.get("tints") or {}),
        layers=layers,
    )


def plan(previous: Approval, current: Approval) -> ChangePlan:
    """두 승인본을 견주어 무엇이 바뀌었고 그것이 확인 가능한지 정한다."""
    # 레이어가 하나 끼어들거나 빠지면 뒤쪽이 전부 밀려 모두 바뀐 것처럼 보인다.
    # 밀린 것인지 먼저 가려야 실제로 바뀐 레이어만 보고할 수 있다.
    diff = layer_compare.compare_layers(previous.asset, current.asset)
    changes: list[LayerChange] = []

    def seen_at(index: int, label: str, kind: str) -> LayerChange:
        seen = layer_compare.visibility(current.asset, index, current.tints)
        return LayerChange(
            index=index, label=label, kind=kind,
            visible=seen.visible, pixels=seen.pixels, reason=seen.reason,
        )

    if diff.shape == "inserted":
        index = diff.changed[0]
        changes.append(seen_at(index, current.layers[index].label, "더해짐"))
    elif diff.shape == "dropped":
        dropped = diff.removed[0]
        changes.append(LayerChange(
            index=diff.changed[0], label=dropped.label, kind="빠짐", visible=False, pixels=0,
            reason="현재 승인본에 없는 레이어입니다. 노출면에서 사라졌는지 확인해야 합니다.",
        ))
    elif diff.shape == "mixed":
        for index in diff.changed:
            changes.append(seen_at(index, current.layers[index].label, "달라짐"))
        for layer in diff.added:
            changes.append(seen_at(layer.index, layer.label, "더해짐"))
        for layer in diff.removed:
            changes.append(LayerChange(
                index=layer.index, label=layer.label, kind="빠짐", visible=False, pixels=0,
                reason="현재 승인본에 없는 레이어입니다. 노출면에서 사라졌는지 확인해야 합니다.",
            ))

    blind = [change for change in changes if not change.visible]
    if not changes:
        verifiable, reason = False, "두 승인본이 같아 확인할 변경이 없습니다."
    elif blind:
        verifiable = False
        reason = (
            f"바뀐 레이어 {len(changes)}장 중 {len(blind)}장이 이 그림에서 보이지 않습니다."
            " 겹쳐 누른 결과를 비교해도 그 변경은 확인할 수 없습니다."
        )
    else:
        verifiable = True
        reason = f"바뀐 레이어 {len(changes)}장이 모두 이 그림에서 보입니다. 비교로 확인할 수 있습니다."

    return ChangePlan(
        item_id=current.item_id,
        from_version=previous.version_label,
        to_version=current.version_label,
        changes=tuple(changes),
        verifiable=verifiable,
        reason=reason,
    )


def apply_plan(result: dict, plan: ChangePlan) -> dict:
    """노출면 판정에 확인 가능 여부를 반영한다. 원본은 바꾸지 않는다.

    확인할 수 없는 변경이 있는데 반영 완료로 보고하면, 사람이 다시 보지 않게 된다.
    그래서 반영 완료를 유지하지 않고 확인 필요로 내린다. 미반영이라고 단정하지는 않는다.
    확인하지 못했을 뿐이지 틀렸다고 안 것은 아니다.
    """
    adjusted = dict(result)
    adjusted["verifiable"] = plan.verifiable
    adjusted["change_plan"] = {
        "from": plan.from_version,
        "to": plan.to_version,
        "reason": plan.reason,
        "changes": [
            {
                "label": change.label,
                "kind": change.kind,
                "visible": change.visible,
                "pixels": change.pixels,
                "reason": change.reason,
            }
            for change in plan.changes
        ],
    }
    notes = list(adjusted.get("notes") or [])
    if not plan.verifiable and plan.changes:
        for change in plan.blind:
            notes.append(
                f"{change.label} 레이어가 {change.kind}인데 이 그림에서 보이지 않습니다."
                f" {change.reason}"
            )
        if adjusted.get("status") == "match":
            adjusted["status"] = "review"
            adjusted["reason"] = (
                "보이는 부분은 승인본과 같지만 확인할 수 없는 변경이 있어"
                " 이 위치만으로는 반영 완료라고 말할 수 없습니다."
            )
    adjusted["notes"] = notes
    return adjusted
