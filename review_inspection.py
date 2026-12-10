"""브라우저와 독립적으로 두 위치를 검사하고 검사 당시의 데이터를 반환한다."""

import json
from dataclasses import dataclass
from datetime import datetime

from thumbnail_compare import compare_thumbnail, mock_dir


@dataclass
class Inspection:
    checked_at: str
    change: dict
    catalog: dict
    surfaces: dict
    results: list[dict[str, str]]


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
    for slot in required_slots:
        observed = surfaces[slot]["observed_path"]
        paths = (change["previous_path"], change["approved_path"], observed)
        if directory:
            paths = tuple(directory / path for path in paths)
        result = compare_thumbnail(slot, *paths)
        # 화면과 인계 데이터의 이미지 참조는 샘플 JSON 기준 상대 경로다.
        results.append(dict(result, observed_path=observed, approved_path=change["approved_path"]))
    checked_at = datetime.now().astimezone().isoformat(timespec="microseconds")
    return Inspection(checked_at, change, catalog, surfaces, results)
