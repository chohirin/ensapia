"""브라우저와 독립적으로 두 위치를 검사하고 검사 당시의 데이터를 반환한다."""

import json
from dataclasses import dataclass, field
from datetime import datetime

from thumbnail_compare import compare_thumbnail, mock_dir
from feature_review import inspect_feature, pending


@dataclass
class Inspection:
    checked_at: str
    change: dict
    catalog: dict
    surfaces: dict
    results: list[dict[str, str]]
    traces: dict = field(default_factory=dict)


required_slots = ("shop-list", "shop-detail")


def read_sample(name, directory=None):
    return json.loads(((directory or mock_dir) / name).read_text(encoding="utf-8"))


def inspect_release(change=None, directory=None):
    """같은 배포의 두 위치를 다시 읽고, 위치별 비교 결과를 results에 담는다."""
    if change is None:
        change = read_sample("change.json", directory)
    locations = read_sample("surfaces.json", directory)
    catalog = read_sample("shop-catalog.json", directory)
    if not change["release_id"] == locations["release_id"] == catalog["release_id"]:
        raise ValueError("세 샘플의 배포 ID가 서로 다릅니다.")
    if "thumbnail" not in change["changed_fields"]:
        raise ValueError("이 배포의 변경 필드에 썸네일이 없습니다.")

    surfaces = {surface["slot"]: surface for surface in locations["surfaces"]}
    if len(locations["surfaces"]) != len(required_slots) or surfaces.keys() != set(required_slots):
        raise ValueError("필수 검사 위치 두 곳을 식별할 수 없습니다.")
    targets = [item for item in catalog["items"] if item["under_review"]]
    if len(targets) != 1 or targets[0]["id"] != change["item"]["id"]:
        raise ValueError("카탈로그의 검수 대상과 배포 아이템이 일치하지 않습니다.")
    if targets[0]["thumbnail"] != surfaces["shop-list"]["observed_path"]:
        raise ValueError("카탈로그와 목록 검사 위치가 서로 다른 썸네일을 가리킵니다.")

    results = []
    traces = {}
    for slot in required_slots:
        observed = surfaces[slot]["observed_path"]
        paths = (change["previous_path"], change["approved_path"], observed)
        if directory:
            paths = tuple(directory / path for path in paths)
        result = compare_thumbnail(slot, *paths)
        # 화면과 인계 데이터의 이미지 참조는 샘플 JSON 기준 상대 경로다.
        result = dict(result, observed_path=observed, approved_path=change["approved_path"])
        if "scope" in change:
            scope = change["scope"].get(slot, {})
            sources = [scope.get("request"), scope.get("composition")]
            verified = all(isinstance(s, str) and s.strip() for s in sources)
            if verified and scope.get("state") == "excluded":
                traces[slot] = dict(excluded=True, reason="⑥ 적용 제외 · " + " / ".join(sources))
                continue
            variants = scope.get("variants")
            if not verified or scope.get("state") != "required":
                status, reason = pending(6, "변경 요청과 구성표에서 이 위치의 필수 여부를 확인해야 합니다.")
                results.append(dict(result, status=status, reason=reason))
                continue
            if variants is not None:
                entries = []
                target = change.get("feature_targets", {}).get(slot, {})
                if isinstance(variants, list) and all(isinstance(v, str) and v for v in variants):
                    for variant in dict.fromkeys(variants):
                        if variant not in target.get("variants", {}):
                            entries.append(dict(result, status="review", reason=f"⑥ {variant} 상품의 승인 부위와 관측이 필요합니다."))
                            continue
                        spec = dict(target["variants"][variant], variant=variant)
                        row, trace = inspect_feature(change, slot, surfaces[slot], spec,
                                                     directory or mock_dir, result)
                        entries.append(row)
                        traces.setdefault(slot, {})[variant] = trace
                if entries:
                    worst = max(entries, key=lambda r: {"match": 0, "review": 1, "mismatch": 2}[r["status"]])
                    detail = " / ".join(f"{v} {r['reason']}" for v, r in zip(dict.fromkeys(variants), entries))
                    results.append(dict(worst, reason="⑥ 색상별 검수 · " + detail))
                else:
                    results.append(dict(result, status="review", reason="⑥ 필수 색상 상품 목록을 확인해야 합니다."))
                continue
        if slot in change.get("feature_targets", {}):
            result, traces[slot] = inspect_feature(
                change, slot, surfaces[slot], change["feature_targets"][slot], directory or mock_dir, result
            )
        results.append(result)
    checked_at = datetime.now().astimezone().isoformat(timespec="microseconds")
    return Inspection(checked_at, change, catalog, surfaces, results, traces)
