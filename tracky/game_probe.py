"""게임 안의 아바타가 실제로 무엇을 입고 있는지 묻는다.

왜 필요한가.

지금까지 관측한 것은 겹쳐 누른 그림 한 장이었다. 승인본은 레이어를 알지만 관측본은
한 장이라 가려진 변경은 확인할 수 없다고 말하는 데서 멈췄다. 겉감에 완전히 덮이는
속단을 바꾸면 합성 결과가 똑같이 나오므로 그림만 봐서는 영원히 알 수 없다.

게임 안을 들여다보면 그 벽이 사라진다. 아바타에 붙은 오브젝트를 하나씩 읽으면
관측본도 레이어 목록이 된다. 그러면 가려진 레이어도 이름과 자산으로 대조할 수 있다.
그림이 아니라 이름을 비교하므로 렌더러 차이도 압축도 상관이 없다.

어떻게 읽는가.

유니티 게임에 AltTester SDK를 넣으면 돌고 있는 앱에 밖에서 물어볼 수 있다. 파이썬에서
드라이버를 붙여 오브젝트를 찾고 컴포넌트 속성을 읽는다. 쓰는 명령은 셋뿐이다.

    find_object(By.NAME, "Avatar")          아바타 오브젝트를 찾는다
    get_all_elements()                      켜져 있는 오브젝트를 전부 받는다
    get_component_property(...)             붙은 자산 이름을 읽는다

전제가 하나 있다. SDK가 들어간 검수용 빌드가 필요하다. 상용 빌드에는 붙지 않는다.
기본값이 디버그 빌드에서만 도는 것이고 상용에서는 소켓 서버가 아예 뜨지 않는다.
그래서 이 모듈은 읽는 쪽을 둘로 나눈다. 빌드가 생기면 AltTesterProbe 를 쓰고,
없는 동안에는 받아 둔 장면 기록을 되읽는 RecordedProbe 로 같은 판정을 돌린다.
판정하는 코드는 어느 쪽인지 모른다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path


# 아바타 아래에서 찾을 오브젝트 이름. 아이템은 뼈 이름을 맞춰 붙으므로 뼈 아래에 달린다.
avatar_root = "Avatar"

# 자산 이름을 읽을 컴포넌트와 속성. 2D 스켈레탈이므로 스프라이트를 쓴다.
sprite_component = "SpriteRenderer"
sprite_property = "sprite.name"

# 장면 기록을 두는 자리.
record_dir = Path(__file__).resolve().parents[1] / "mock" / "scenes"


@dataclass(frozen=True)
class SceneLayer:
    """게임 안에서 읽은 레이어 한 장."""

    name: str
    sprite: str | None
    bone: str | None
    order: int
    enabled: bool
    tint: str | None = None


@dataclass(frozen=True)
class SceneReading:
    """한 번 읽은 결과."""

    source: str
    screen: str
    layers: tuple[SceneLayer, ...]
    taken_at: str | None = None
    note: str | None = None

    def worn(self) -> tuple[SceneLayer, ...]:
        """켜져 있는 레이어만 순서대로 돌려준다."""
        return tuple(sorted((layer for layer in self.layers if layer.enabled),
                            key=lambda layer: layer.order))


class RecordedProbe:
    """받아 둔 장면 기록을 되읽는다. 검수용 빌드가 없는 동안 쓴다.

    기록은 실제로 읽은 것이든 손으로 만든 것이든 모양이 같다. 판정하는 쪽은 어디서 온
    기록인지 모르고, 대신 출처를 함께 들고 다녀 보고에 적는다.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def read(self, screen: str) -> SceneReading:
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        if screen not in payload.get("screens", {}):
            raise KeyError(f"기록에 {screen} 화면이 없습니다. 있는 것은"
                           f" {sorted(payload.get('screens', {}))} 입니다.")
        block = payload["screens"][screen]
        return SceneReading(
            source=f"기록 {self.path.name}",
            screen=screen,
            layers=tuple(SceneLayer(**layer) for layer in block["layers"]),
            taken_at=payload.get("taken_at"),
            note=payload.get("note"),
        )


class AltTesterProbe:
    """돌고 있는 유니티 앱에 직접 묻는다. SDK가 들어간 검수용 빌드가 필요하다.

    드라이버는 밖에서 받는다. 이 모듈이 직접 만들지 않는 이유는 두 가지다. 검수용
    빌드가 없으면 import 조차 실패해서는 안 되고, 접속 설정은 돌리는 사람이 정해야
    한다. 기본은 127.0.0.1 의 13000 포트다.

    쓰는 쪽은 이렇게 된다.

        from alttester import AltDriver
        probe = AltTesterProbe(AltDriver())
        reading = probe.read("뽑기")
    """

    def __init__(self, driver, root: str = avatar_root):
        self.driver = driver
        self.root = root

    def read(self, screen: str) -> SceneReading:
        from alttester import By  # 검수용 빌드가 있을 때만 필요하다

        avatar = self.driver.find_object(By.NAME, self.root)
        children = self.driver.find_objects(By.PATH, f"//{self.root}//*")
        layers = []
        for order, child in enumerate(children):
            layers.append(SceneLayer(
                name=child.name,
                sprite=self._property(child, sprite_component, sprite_property),
                bone=self._property(child, "Transform", "parent.name"),
                order=self._order(child, order),
                enabled=bool(getattr(child, "enabled", True)),
                tint=self._property(child, sprite_component, "color"),
            ))
        return SceneReading(
            source=f"게임 {self.driver.__class__.__name__} {avatar.name}",
            screen=screen,
            layers=tuple(layers),
        )

    def _property(self, obj, component: str, name: str):
        """속성을 읽되 없는 것은 없다고 둔다.

        레이어마다 붙은 컴포넌트가 다르다. 하나 없다고 읽기를 통째로 멈추면 나머지
        레이어까지 못 본다.
        """
        try:
            return obj.get_component_property(component, name, "UnityEngine.CoreModule")
        except Exception:
            return None

    def _order(self, obj, fallback: int) -> int:
        value = self._property(obj, sprite_component, "sortingOrder")
        return int(value) if isinstance(value, (int, float)) else fallback


def save_reading(reading: SceneReading, path: str | Path, note: str | None = None) -> dict:
    """읽은 장면을 기록으로 남긴다. 다음 검사의 비교 기준이 된다."""
    target = Path(path)
    payload = {}
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
    payload.setdefault("note", note or reading.note or "")
    payload["taken_at"] = reading.taken_at
    payload.setdefault("screens", {})
    payload["screens"][reading.screen] = {
        "source": reading.source,
        "layers": [asdict(layer) for layer in reading.layers],
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return payload


def asset_prefix(assets) -> str:
    """승인본 자산 이름들의 공통 앞머리를 뽑는다.

    한 아이템의 레이어는 자산 이름이 같은 말로 시작한다. mint_dress_skirt_body_v2 와
    mint_dress_bodice_v2 의 공통 앞머리는 mint_dress_ 다. 이것으로 이 아이템의
    레이어인지 아바타나 다른 아이템의 레이어인지 가른다.

    가르지 않으면 원피스 하나를 검사하는데 아바타 몸통과 구두와 리본까지 전부 승인본에
    없는 레이어라고 보고한다. 열두 줄 중 열한 줄이 헛소리가 된다.
    """
    names = [str(asset) for asset in assets if asset]
    if not names:
        return ""
    head = names[0]
    for name in names[1:]:
        limit = min(len(head), len(name))
        cut = 0
        while cut < limit and head[cut] == name[cut]:
            cut += 1
        head = head[:cut]
    return head.rsplit("_", 1)[0] + "_" if "_" in head else head


def compare_worn(approved_layers, reading: SceneReading, prefix: str | None = None) -> dict:
    """승인본 레이어와 게임에서 읽은 레이어를 이름으로 대조한다.

    그림을 비교하지 않는다. 승인본과 게임 화면은 렌더러도 압축도 다르므로 바이트가
    같을 수 없다. 대신 어떤 자산이 어느 자리에 붙어 있는지를 본다. 가려진 레이어도
    똑같이 보이므로 그림으로는 못 잡던 변경이 여기서는 잡힌다.

    approved_layers 는 (자리 이름, 자산 이름) 짝의 목록이다. 승인본에서 뽑아 온다.

    아바타에는 검사 대상이 아닌 레이어가 훨씬 많다. 몸통과 머리와 다른 아이템이 함께
    붙어 있다. 그것까지 승인본과 견주면 전부 어긋난 것으로 나온다. 그래서 자산 이름의
    앞머리로 이 아이템의 레이어만 골라 보고 나머지는 무관으로 둔다.
    """
    worn = reading.worn()
    observed = {layer.name: layer for layer in worn}
    approved = {str(name): str(asset) for name, asset in approved_layers}
    head = prefix if prefix is not None else asset_prefix(approved.values())

    def mine(layer: SceneLayer) -> bool:
        return bool(head) and bool(layer.sprite) and layer.sprite.startswith(head)

    missing = [name for name in approved if name not in observed]
    extra = [layer.name for layer in worn if layer.name not in approved and mine(layer)]
    unrelated = [layer.name for layer in worn if layer.name not in approved and not mine(layer)]
    wrong = [
        (name, approved[name], observed[name].sprite)
        for name in approved
        if name in observed and observed[name].sprite != approved[name]
    ]

    lines = []
    for name in missing:
        lines.append(f"{name} 자리가 게임에 없습니다. 승인본은 {approved[name]} 을 기대합니다.")
    for name, want, got in wrong:
        lines.append(f"{name} 자리에 {got} 이 붙어 있습니다. 승인본은 {want} 입니다.")
    for name in extra:
        lines.append(
            f"{name} 자리가 게임에만 있습니다. 이 아이템의 레이어인데 승인본에 없습니다."
            " 이전 버전이 지워지지 않고 남은 것일 수 있습니다."
        )

    if missing or wrong:
        status = "mismatch"
        reason = "승인본과 게임에 붙은 자산이 다릅니다."
    elif extra:
        status = "review"
        reason = "승인본에 없는 레이어가 이 아이템에 붙어 있습니다. 사람이 봐야 합니다."
    else:
        status = "match"
        reason = (f"레이어 {len(approved)}장이 모두 승인본과 같은 자산입니다."
                  " 가려진 레이어도 이름으로 확인했습니다.")
        lines.append(reason)

    if unrelated:
        lines.append(
            f"아바타의 다른 레이어 {len(unrelated)}장은 이 승인 건과 무관해 보지 않았습니다."
        )

    return {
        "status": status,
        "reason": reason,
        "source": reading.source,
        "screen": reading.screen,
        "prefix": head,
        "checked": len(approved),
        "missing": missing,
        "wrong": wrong,
        "extra": extra,
        "unrelated": unrelated,
        "lines": lines,
    }


def compare_readings(before: SceneReading, after: SceneReading) -> dict:
    """같은 화면을 두 번 읽어 견준다. 구버전 잔존을 보는 쪽이다."""
    old = {layer.name: layer for layer in before.worn()}
    new = {layer.name: layer for layer in after.worn()}
    changes = []
    for name, layer in new.items():
        was = old.get(name)
        if was is None:
            changes.append({"layer": name, "kind": "더해짐", "left": None, "right": layer.sprite})
        elif was.sprite != layer.sprite:
            changes.append({"layer": name, "kind": "달라짐", "left": was.sprite, "right": layer.sprite})
    for name, layer in old.items():
        if name not in new:
            changes.append({"layer": name, "kind": "빠짐", "left": layer.sprite, "right": None})
    lines = [
        f"{change['layer']} 자리가 {change['kind']}습니다."
        + (f" {change['left']} 에서 {change['right']} 로." if change["kind"] == "달라짐" else "")
        for change in changes
    ]
    return {
        "status": "changed" if changes else "same",
        "changes": changes,
        "lines": lines or ["두 번 읽은 결과가 같습니다."],
    }
