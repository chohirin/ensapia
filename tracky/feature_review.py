"""변경 부위의 승인 좌표와 관측 좌표는 자료를 확보한 사람이 지정한다."""

from hashlib import sha256
from pathlib import Path

from PIL import Image
from tracky.thumbnail_compare import compare_thumbnail, render_view


TYPES = ("① 검사 대상 혼동", "② 변경 부위 가림", "③ 비교 위치 불일치",
         "④ 관측 시점·상태 불일치", "⑤ 표시 조건에서 식별 곤란", "⑥ 변경 적용 범위",
         "⑦ 기준본 확인 필요", "⑧ 변경 속성 확인")


def pending(number, reason):
    return "review", f"{TYPES[number - 1]} · {reason}"


def reference_error(change, slot, target):
    if "reference_requirement" not in target:
        return False
    requirement = target["reference_requirement"]
    for role in ("previous", "approved"):
        ref = target.get("references", {}).get(role, {})
        expected = dict(item=target.get("item_id", change["item"]["id"]), slot=slot, format=requirement.get("format"),
                        version=requirement.get(role), path=change.get(role + "_path"), role=role)
        if not all(value and ref.get(key) == value for key, value in expected.items()):
            return True
    return False


def observation_path(directory, value):
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError("상대 경로 필요")
    path = (directory / value).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ValueError("자료 폴더 밖의 경로")
    return path


def region(path, box):
    if not isinstance(box, list) or len(box) != 4 or not all(type(n) is int for n in box):
        raise ValueError("비교 영역 필요")
    left, top, right, bottom = box
    if not (0 <= left < right <= 256 and 0 <= top < bottom <= 256):
        raise ValueError("비교 영역 범위 오류")
    return render_view(path).crop(box)


def evaluate(change, slot, target, obs, directory):
    for key, expected, reason in (
        ("slot", slot, "해당 위치에서 얻은 관측본이 필요합니다."),
        ("item", target.get("item_id", change["item"]["id"]), "변경 대상 아이템을 적용한 관측본이 필요합니다."),
        ("part", target["part"], "변경 부위를 식별한 관측본이 필요합니다."),
    ):
        if obs.get(key) != expected:
            return pending(1, reason)
    if "variant" in target and obs.get("variant") != target["variant"]:
        return pending(1, "변경 범위에 지정한 색상 상품의 관측이 필요합니다.")
    if reference_error(change, slot, target):
        return pending(7, "아이템·위치·표현 형식과 버전에 대응하는 이전·현재 승인 자료가 필요합니다.")
    if ("required_state" in target and obs.get("state") != target["required_state"]
            or obs.get("state") in ("loading", "editing", "inactive")):
        return pending(4, "로딩·저장을 마치고 변경 부위가 나타난 상태의 관측이 필요합니다.")
    if obs.get("visible") is not True:
        if obs.get("visibility") == "low_contrast":
            return pending(5, "해당 위치에서 변경 부위의 대비를 확보한 관측이 필요합니다.")
        return pending(2, f"{obs.get('obstruction') or '부위 노출 미확인'} 때문에 변경 부위가 보이는 관측본이 필요합니다.")
    for key, value in target.get("conditions", {}).items():
        if obs.get("conditions", {}).get(key) != value or value is None:
            return pending(4, f"{key} 조건을 {value}로 확인한 관측본이 필요합니다.")
    phase = obs.get("phase")
    if phase not in target["regions"]:
        return pending(4, "수정 대상 동작에서 얻은 관측본이 필요합니다.")
    try:
        box = target["regions"][phase]
        mode = target.get("attribute", "shape")
        old_box = target.get("previous_regions", {}).get(phase, box)
        previous = region(directory / change["previous_path"], old_box)
        approved = region(directory / change["approved_path"], box)
        path = observation_path(directory, obs.get("path"))
        observed = region(path, obs["box"])
        if mode == "position":
            # 세 이미지의 배율은 동일하며 얼굴 또는 화면 원점만 다를 수 있다.
            def offset(box, origin):
                if len(origin) != 2 or not all(type(v) is int for v in origin):
                    raise ValueError("기준점 필요")
                return (box[0] - origin[0], box[1] - origin[1])
            try:
                new_pos = offset(box, target["anchors"]["approved"])
                old_pos = offset(old_box, target["anchors"]["previous"])
                actual = offset(obs["box"], obs["anchor"])
            except (KeyError, TypeError, ValueError):
                return pending(3, "같은 배율에서 얼굴 또는 화면 기준점을 지정해야 합니다.")
            if new_pos != old_pos and observed == approved and actual == new_pos:
                return "match", "③ 변경 부위의 상대 위치가 현재 승인본과 일치합니다."
            if new_pos != old_pos and observed == previous and actual == old_pos:
                return "mismatch", "③ 변경 부위가 이전 승인본의 상대 위치에 남았습니다."
            return pending(3, "특징과 기준점의 상대 위치를 구별할 관측이 필요합니다.")
        if mode not in ("shape", "sequence"):
            return pending(8, "요청한 속성을 확인할 수 있는 자료가 필요합니다.")
        if "display_size" in target:
            size = target["display_size"]
            if not isinstance(size, list) or len(size) != 2 or not all(type(v) is int and 0 < v <= 256 for v in size):
                return pending(5, "실제 표시되는 부위의 픽셀 크기가 필요합니다.")
            if obs.get("source") != "surface_asset":
                previous, approved, observed = (im.resize(tuple(size), Image.Resampling.BOX)
                                                for im in (previous, approved, observed))
        if mode == "sequence":
            others = [region(directory / change["approved_path"], area)
                      for name, area in target["regions"].items() if name != phase]
            if observed == approved and observed == previous and observed not in others:
                return "match", "승인 동작의 해당 자세가 관측되었습니다."
            return pending(8, "대상 자세를 식별할 연속 프레임이 필요합니다.")
        if approved == previous:
            return pending(5, "표시 조건에서 승인본을 구별할 수 없어 해당 위치의 원본 또는 대비가 확보된 관측이 필요합니다.")
        if observed == approved:
            whole = compare_thumbnail(slot, directory / change["previous_path"],
                                      directory / change["approved_path"], path)
            if whole["status"] == "review" and "기본 보기" in whole["reason"]:
                return "review", whole["reason"]
            return "match", "해당 위치의 변경 부위가 현재 승인본과 일치합니다."
        if observed == previous:
            return "mismatch", "해당 위치의 변경 부위에 이전 승인본의 특징이 남았습니다."
    except (KeyError, TypeError, ValueError, OSError):
        return "review", "같은 크기로 식별한 승인 부위와 관측 이미지를 읽어야 합니다."
    return "review", "같은 조건에서 이전 승인본과 현재 승인본을 구별할 관측이 더 필요합니다."


def sequence_verdict(target, attempts):
    required = set(target["regions"])
    old, new = (target.get(key, []) for key in ("previous_order", "approved_order"))
    if not (old != new and set(old) == set(new) == required and len(old) == len(new) == len(required)):
        return pending(8, "이전·현재 승인 동작의 서로 구별되는 순서가 필요합니다.")
    takes = {}
    for attempt in attempts:
        if attempt["status"] != "match" or not attempt["sha256"]:
            continue
        frame = attempt["observation"]
        if isinstance(frame.get("take"), str) and frame["take"] and type(frame.get("index")) is int:
            takes.setdefault(frame["take"], []).append((frame["index"], frame["phase"], attempt["sha256"]))
    matched = False
    for take in takes.values():
        if len({row[0] for row in take}) != len(take) or len({row[2] for row in take}) != len(take):
            continue
        order = [row[1] for row in sorted(take)]
        if order == old:
            return "mismatch", "⑧ 같은 촬영에서 확인한 자세 순서가 이전 승인본과 일치합니다."
        matched |= order == new
    if matched:
        return "match", "⑧ 같은 촬영에서 확인한 자세 순서가 현재 승인본과 일치합니다."
    return pending(8, "한 번의 체험에서 촬영 순번이 보존된 모든 대상 자세가 필요합니다.")


def inspect_feature(change, slot, surface, target, directory, initial):
    if target.get("paths"):
        change = dict(change)
        try:
            for key in ("previous_path", "approved_path"):
                change[key] = target["paths"][key]
                observation_path(directory, change[key])
            initial = compare_thumbnail(slot, directory / change["previous_path"],
                                        directory / change["approved_path"], directory / surface["observed_path"])
            initial.update(observed_path=surface["observed_path"], approved_path=change["approved_path"])
        except (KeyError, TypeError, ValueError):
            status, reason = pending(7, "해당 상품·위치의 승인본 경로 두 개가 필요합니다.")
            final = dict(initial, status=status, reason=reason)
            return final, dict(initial=initial, target=target, attempts=[], final=final)
    attempts = []
    covered = set()
    outdated = None
    decisive = None
    for obs in surface.get("observations", []):
        status, reason = evaluate(change, slot, target, obs, directory)
        entry = dict(observation=obs, status=status, reason=reason)
        try:
            entry["sha256"] = sha256(observation_path(directory, obs.get("path")).read_bytes()).hexdigest()
        except (OSError, ValueError):
            entry["sha256"] = None
        attempts.append(entry)
        if status == "mismatch":
            outdated = entry
        if status == "match":
            covered.add(obs["phase"])
            decisive = entry
    missing = set(target["regions"]) - covered
    if target.get("attribute") == "sequence" and (not missing or not attempts or covered):
        status, reason = sequence_verdict(target, attempts)
        final = dict(status=status, reason=reason, observation=decisive["observation"] if decisive else {})
    elif outdated:
        final = outdated
    elif decisive and not missing:
        final = decisive
    else:
        unresolved = [a for a in attempts if a["status"] == "review"
                      and a["observation"].get("phase") not in covered]
        final = unresolved[-1] if unresolved else dict(status="review",
            reason=f"④ {target['part']}의 {', '.join(sorted(missing))} 구간을 확인할 관측이 필요합니다.",
            observation={})
    result = dict(initial, status=final["status"], reason=final["reason"],
                  observed_path=final["observation"].get("path", surface["observed_path"]))
    # 해소된 원인도 결과 이유에 남겨 기존 SQLite 및 Figma 이력에서 함께 읽는다.
    causes = [label for label in TYPES if label[0] not in result["reason"]
              and any(label[0] in a["reason"] for a in attempts)]
    if causes:
        result["reason"] += " (" + ", ".join(causes) + ")"
    return result, dict(initial=initial, target=target, attempts=attempts, final=result)
