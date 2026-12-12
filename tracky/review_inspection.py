"""브라우저와 독립적으로 노출 위치를 검사하고 검사 당시의 데이터를 반환한다.

검사 위치 수는 고정하지 않는다. surfaces.json이 주는 만큼 읽는다.
위치마다 두 가지 방법으로 판정하고 결과가 어긋나면 특이사항으로 남긴다.

    전체 픽셀 비교    이미지 전체가 승인본과 같은지 본다. 기존 공유 함수가 한다.
    영역 분석        격자로 쪼개 칸마다 판정한다. 부분 반영을 여기서만 알 수 있다.

두 방법이 어긋나는 것은 숨은 차이의 근거다. 한 방법만 쓰면 그 방법이 못 보는
차이를 영원히 못 본다.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime

from tracky import change_detail
from tracky import layer_compare
from tracky import trigger
from tracky.feature_review import inspect_feature, pending
from tracky.thumbnail_compare import compare_thumbnail, is_raster, mock_dir, render_image


@dataclass
class Inspection:
    checked_at: str
    change: dict
    catalog: dict
    surfaces: dict
    results: list[dict]
    # 감시기가 검사 결과를 JSON으로 저장했다가 되살린다. 시각 객체를 그대로 두면 저장이
    # 막히므로 사전으로 담는다. 이 두 항목이 없던 때 저장한 기록도 읽혀야 해서 기본값을 둔다.
    event: dict | None = None
    window: dict | None = None
    traces: dict = field(default_factory=dict)


# 반드시 있어야 하는 위치. 이 둘이 빠지면 검사 자체가 성립하지 않는다.
# 나머지 위치는 surfaces.json에 적힌 만큼 읽으며 코드에 적지 않는다.
core_slots = ("shop-list", "shop-detail")

# 위치마다 있어야 하는 항목.
required_fields = ("slot", "label", "observed_path")

# 전체 픽셀 비교와 영역 분석이 어긋나도 설명이 되는 조합.
# 전체 비교는 부분 반영을 모르므로 확인 필요로 보고한다. 이것은 어긋남이 아니다.
explained_gaps = {("review", "partial")}


def read_sample(name, directory=None):
    return json.loads(((directory or mock_dir) / name).read_text(encoding="utf-8"))


def _plain_window(window):
    """캐시 유예 상태를 JSON에 담을 수 있는 값으로 바꾼다."""
    plain = asdict(window)
    for field in ("grace", "elapsed"):
        if plain[field] is not None:
            plain[field] = plain[field].total_seconds()
    return plain


def _check_surfaces(locations):
    """위치 목록이 검사에 쓸 만한지 본다. 위치 수는 보지 않는다."""
    listed = locations["surfaces"]
    if not listed:
        raise ValueError("검사할 노출 위치가 없습니다.")
    for surface in listed:
        missing = [field for field in required_fields if not surface.get(field)]
        if missing:
            raise ValueError(f"노출 위치에 {', '.join(missing)} 항목이 없습니다.")
    surfaces = {surface["slot"]: surface for surface in listed}
    if len(surfaces) != len(listed):
        raise ValueError("노출 위치의 slot이 중복됩니다.")
    absent = [slot for slot in core_slots if slot not in surfaces]
    if absent:
        raise ValueError(f"필수 검사 위치 {', '.join(absent)}를 식별할 수 없습니다.")
    return surfaces


def _raster_status(previous_path, approved_path, observed_path):
    """PNG 관측본을 전체로 견준다. 그린 도구가 달라 완전히 같을 수 없으므로 허용 범위를 둔다."""
    observed = render_image(observed_path)
    if change_detail.images_match(observed, render_image(approved_path)):
        return "match", "실제 썸네일이 허용 범위 안에서 현재 승인본과 일치합니다."
    if change_detail.images_match(observed, render_image(previous_path)):
        return "mismatch", "실제 썸네일이 허용 범위 안에서 이전 승인본과만 일치합니다."
    return "review", "실제 썸네일이 이전 승인본과 현재 승인본 모두와 다릅니다."


def _inspect_surface(slot, surface, change, directory=None):
    """한 위치를 두 방법으로 판정하고 결과를 하나로 합친다."""
    observed = surface["observed_path"]
    paths = (change["previous_path"], change["approved_path"], observed)
    if directory:
        paths = tuple(directory / path for path in paths)
    previous_path, approved_path, observed_path = paths
    pixel = compare_thumbnail(slot, previous_path, approved_path, observed_path)
    # 화면과 인계 데이터의 이미지 참조는 샘플 JSON 기준 상대 경로다.
    result = dict(pixel, observed_path=observed, approved_path=change["approved_path"])
    readable = not (pixel["status"] == "review" and "비교할 수 없습니다" in pixel["reason"])
    if readable and is_raster(observed):
        pixel["status"], pixel["reason"] = _raster_status(previous_path, approved_path, observed_path)
        result.update(status=pixel["status"], reason=pixel["reason"])
    result["label"] = surface["label"]
    result["pixel_status"] = pixel["status"]
    result["pixel_reason"] = pixel["reason"]
    result["notes"] = []

    if pixel["status"] == "review" and "렌더링할 수 없어" in pixel["reason"]:
        # 파일을 읽지 못한 경우다. 영역 분석도 같은 파일을 읽으므로 시도하지 않는다.
        result["detail_status"] = None
        result["lines"] = [pixel["reason"]]
        return result
    if pixel["status"] == "review" and "파일이 없어" in pixel["reason"]:
        result["detail_status"] = None
        result["lines"] = [pixel["reason"]]
        return result

    detail = change_detail.analyse_paths(previous_path, approved_path, observed_path)
    result["detail_status"] = detail.status
    result["status"] = detail.status
    result["reason"] = detail.reason
    result["lines"] = list(change_detail.describe(detail))
    result["areas"] = [
        {
            "state": area.state,
            "where": area.where,
            "box": list(area.box),
            "cells": area.cells,
            "left": area.left,
            "right": area.right,
        }
        for area in detail.areas
    ]
    result["cell_counts"] = detail.counts
    result["notes"].extend(detail.notes)

    pair = (pixel["status"], detail.status)
    outside = pair == ("review", "match") and "기본 보기" in pixel["reason"]
    if outside:
        # 보이는 영역은 같고 넓힌 보기에서만 다르다. 영역 분석은 보이는 곳만 보므로 어긋남이 아니다.
        result["status"], result["reason"] = "review", pixel["reason"]
    elif pixel["status"] != detail.status and pair not in explained_gaps:
        result["notes"].append(
            f"전체 픽셀 비교는 {pixel['status']}, 영역 분석은 {detail.status}로 어긋났습니다."
            " 두 방법 중 하나가 놓치는 차이가 있다는 뜻이므로 사람 확인이 필요합니다."
        )
        result["status"] = "review"
        result["reason"] = "두 비교 방법의 판정이 어긋나 사람 확인이 필요합니다."

    if is_raster(observed):
        # PNG는 한 장으로 눌린 그림이라 레이어가 없다. 가려진 변경은 볼 수 없다.
        return result

    # 겹쳐 누른 결과가 승인본과 같아도 레이어를 떼어 보면 다를 수 있다.
    # 그때는 반영 완료를 유지하지 않는다. 보이지 않는 차이를 찾은 것이므로
    # 무엇이 잘못됐는지 단정하지 않고 확인 필요로만 내린다.
    hidden = layer_compare.check_hidden_change(
        approved_path, observed_path, result["status"] == "match" or outside
    )
    result["layer_check"] = hidden
    if hidden["hidden"]:
        result["status"] = "review"
        result["reason"] = hidden["reason"]
        result["notes"].extend(hidden["notes"])
    elif not hidden["checked"]:
        result["notes"].append(hidden["reason"])
    return result


def _with_verdict(result, verdict):
    """부위 재검사의 판정을 위치 결과에 덮는다. 전체 비교의 설명은 근거의 최초 비교에 남는다."""
    merged = {**result, **verdict}
    merged["lines"] = [merged["reason"]]
    merged["areas"] = []
    return merged


def _review_parts(slot, surface, change, directory, result):
    """적용 범위와 변경 부위 근거가 있으면 다시 판정한다. 범위에서 뺀 위치는 결과가 None이다."""
    targets = change.get("feature_targets", {})
    if "scope" in change:
        scope = change["scope"].get(slot, {})
        sources = [scope.get("request"), scope.get("composition")]
        verified = all(isinstance(s, str) and s.strip() for s in sources)
        if verified and scope.get("state") == "excluded":
            return None, dict(excluded=True, reason="⑥ 적용 제외 · " + " / ".join(sources))
        if not verified or scope.get("state") != "required":
            status, reason = pending(6, "변경 요청과 구성표에서 이 위치의 필수 여부를 확인해야 합니다.")
            return _with_verdict(result, dict(status=status, reason=reason)), {}
        if scope.get("variants") is not None:
            return _review_variants(slot, surface, change, directory, result, scope["variants"])
    if slot not in targets:
        return result, {}
    row, trace = inspect_feature(change, slot, surface, targets[slot], directory, result)
    return _with_verdict(result, row), trace


def _review_variants(slot, surface, change, directory, result, variants):
    """필수 색상을 모두 검사하고 가장 나쁜 판정을 그 위치의 결과로 쓴다."""
    if not (isinstance(variants, list) and variants and all(isinstance(v, str) and v for v in variants)):
        return _with_verdict(result, dict(status="review", reason="⑥ 필수 색상 상품 목록을 확인해야 합니다.")), {}
    specs = change.get("feature_targets", {}).get(slot, {}).get("variants", {})
    rows, traces = {}, {}
    for variant in dict.fromkeys(variants):
        if variant not in specs:
            rows[variant] = dict(status="review", reason=f"⑥ {variant} 상품의 승인 부위와 관측이 필요합니다.")
            continue
        rows[variant], traces[variant] = inspect_feature(
            change, slot, surface, dict(specs[variant], variant=variant), directory, result)
    worst = max(rows.values(), key=lambda row: ("match", "review", "mismatch").index(row["status"]))
    detail = " / ".join(f"{variant} {row['reason']}" for variant, row in rows.items())
    return _with_verdict(result, dict(worst, reason="⑥ 색상별 검수 · " + detail)), traces


def inspect_release(change=None, directory=None, *, event_name=None,
                    grace=trigger.default_cache_grace, waiting_for_unity=False):
    """같은 배포의 모든 노출 위치를 다시 읽고 위치별 비교 결과를 results에 담는다.

    change와 directory는 Figma 감시가 승인본과 샘플 폴더를 넘길 때 쓴다. 주지 않으면
    mock 폴더의 샘플을 읽는다.

    event_name은 이번 검사를 시작한 사건이다. 같은 배포를 여러 시점에 검사하므로
    배포를 시작시킨 사건과는 별개로 받는다. 주지 않으면 수동 재검사로 본다.
    """
    if change is None:
        change = read_sample("change.json", directory)
    locations = read_sample("surfaces.json", directory)
    catalog = read_sample("shop-catalog.json", directory)
    if not change["release_id"] == locations["release_id"] == catalog["release_id"]:
        raise ValueError("세 샘플의 배포 ID가 서로 다릅니다.")
    if "thumbnail" not in change["changed_fields"]:
        raise ValueError("이 배포의 변경 필드에 썸네일이 없습니다.")

    surfaces = _check_surfaces(locations)
    targets = [item for item in catalog["items"] if item["under_review"]]
    if len(targets) != 1 or targets[0]["id"] != change["item"]["id"]:
        raise ValueError("카탈로그의 검수 대상과 배포 아이템이 일치하지 않습니다.")
    if targets[0]["thumbnail"] != surfaces["shop-list"]["observed_path"]:
        raise ValueError("카탈로그와 목록 검사 위치가 서로 다른 썸네일을 가리킵니다.")

    checked_at = datetime.now().astimezone().isoformat(timespec="microseconds")
    event = trigger.resolve_event(event_name)
    window = trigger.cache_window(change.get("published_at"), checked_at, grace)

    results = []
    traces = {}
    for surface in locations["surfaces"]:
        slot = surface["slot"]
        if waiting_for_unity:
            results.append(dict(slot=slot, status="pending", reason="Unity 저장본 대기",
                                observed_path=surface["observed_path"], approved_path=change["approved_path"]))
            continue
        result = _inspect_surface(slot, surface, change, directory)
        result, trace = _review_parts(slot, surface, change, directory or mock_dir, result)
        if trace:
            traces[slot] = trace
        if result is not None:
            results.append(trigger.apply_window(result, event, window))

    return Inspection(checked_at, change, catalog, surfaces, results,
                      asdict(event), _plain_window(window), traces)
