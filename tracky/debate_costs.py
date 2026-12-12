"""운영자 작업 시간의 가정값과 손익분기 계산. 시간 단위는 분이다."""

from decimal import Decimal


defaults = {
    "manual_check": 4, "manual_lookup": 2, "table_check": 1.5, "tracky_lookup": 0.5,
    "recheck_rate": 0.25, "recheck_minutes": 3, "false_alarm_rate": 0.1,
    "false_alarm_minutes": 4, "daily_maintenance": 10, "daily_changes": [1, 5, 10, 20],
}
enterprise_defaults = {
    "mask_minutes": 0, "access_setup_minutes": 0, "setup_days": 20, "access_daily": 0,
    "verify_rate": 0, "verify_minutes": 0, "verify_fee": 0,
    "rework_rate": 0, "rework_minutes": 0, "confirm_rate": 0, "confirm_minutes": 0,
    "restore_rate": 0, "restore_minutes": 0, "restricted_rate": 0, "restricted_minutes": 0,
}
extra_tasks = {"추가 검증": "verify", "잘못된 요청 재작업": "rework", "합의 재확인": "confirm",
               "정정·복구": "restore", "권한 제한 수동 확인": "restricted"}
examples = [
    {"name": "기본 가정"},
    {"name": "재확인 부담이 큰 날", "recheck_rate": 0.9, "false_alarm_rate": 0.35},
]


def calculate(settings):
    if not isinstance(settings, dict) or set(settings) - (defaults.keys() | enterprise_defaults.keys() | {"name"}):
        raise ValueError("시간 시나리오의 항목 이름을 확인하세요.")
    config = defaults | enterprise_defaults | settings
    name = config.get("name", "사용자 가정")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("시나리오 이름이 비었습니다.")
    counts = config["daily_changes"]
    if not isinstance(counts, list) or not counts or any(type(n) is not int or n < 0 for n in counts):
        raise ValueError("daily_changes에는 0 이상의 정수 목록이 필요합니다.")
    times = {}
    for key in (defaults.keys() | enterprise_defaults.keys()) - {"daily_changes"}:
        value = config[key]
        if type(value) not in (int, float):
            raise ValueError(f"{key}에 숫자가 필요합니다.")
        value = Decimal(str(value))
        if not value.is_finite() or value < 0 or (key.endswith("_rate") and value > 1):
            raise ValueError(f"{key}의 허용 범위를 벗어났습니다.")
        times[key] = value
    if times["setup_days"] <= 0:
        raise ValueError("권한 설정 비용을 배분할 일수가 양수여야 합니다.")
    manual = times["manual_check"] + times["manual_lookup"]
    recheck = times["recheck_rate"] * times["recheck_minutes"]
    false_alarm = times["false_alarm_rate"] * times["false_alarm_minutes"]
    overhead = {"마스킹": times["mask_minutes"]}
    for label, key in extra_tasks.items():
        overhead[label] = times[key + "_rate"] * times[key + "_minutes"]
    tracky = times["table_check"] + times["tracky_lookup"] + recheck + false_alarm + sum(overhead.values())
    saving = manual - tracky
    maintenance = times["daily_maintenance"] + times["access_daily"] + times["access_setup_minutes"] / times["setup_days"]
    minimum = int(maintenance // saving) + 1 if saving > 0 else None
    return dict(name=name, manual=manual, tracky=tracky, recheck=recheck, false_alarm=false_alarm,
                saving=saving, minimum=minimum, overhead=overhead, maintenance=maintenance,
                fee=times["verify_rate"] * times["verify_fee"], net={n: n * saving - maintenance for n in counts})


def describe(scenarios):
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("시간 시나리오는 비어 있지 않은 JSON 배열이어야 합니다.")
    lines = ["모든 시간과 발생 비율은 가정이다. 운영자의 작업 시간(분)을 계산한다. "
             "재검사는 화면을 다시 여는 작업, 오탐 추가 업무는 그 밖의 잘못된 배정·연락을 수습하는 작업이다. "
             "두 비율의 분모는 전체 변경 건이다. 같은 시간을 두 번 더하지 않는다."]
    for settings in scenarios:
        result = calculate(settings)
        c = defaults | settings
        threshold = f"하루 {result['minimum']}건" if result["minimum"] is not None else "없음"
        net = ", ".join(f"{n}건 {v:+f}분" for n, v in result["net"].items())
        recheck_percent = format((Decimal(str(c["recheck_rate"])) * 100).normalize(), "f")
        false_alarm_percent = format((Decimal(str(c["false_alarm_rate"])) * 100).normalize(), "f")
        enterprise_cost = sum(result["overhead"].values())
        increment = f"+ 기업 대응 {enterprise_cost} " if enterprise_cost else ""
        lines.append(f"{result['name']} · 수동 화면 {c['manual_check']} + 합의·담당자 탐색 {c['manual_lookup']} "
                     f"= {result['manual']}분/건. Tracky 표 {c['table_check']} + 탐색 {c['tracky_lookup']} "
                     f"+ 재검사 {recheck_percent}% × {c['recheck_minutes']}분 "
                     f"+ 오탐 후속 {false_alarm_percent}% × {c['false_alarm_minutes']}분 "
                     f"{increment}= {result['tracky']}분/건. 건당 차이 {result['saving']:+f}분. "
                     f"하루 유지관리·설정 배분 {result['maintenance']}분을 뺀 순절감은 {net}. "
                     f"순절감이 양수인 최소 건수는 {threshold}.")
        if enterprise_defaults.keys() & settings.keys():
            cfg = enterprise_defaults | settings
            pieces = [f"마스킹 {cfg['mask_minutes']}분/건"]
            for label, key in extra_tasks.items():
                pieces.append(f"{label} {cfg[key + '_rate']} × {cfg[key + '_minutes']}분")
            lines.append("추가 가정 · " + ", ".join(pieces) +
                         f". 권한 초기 설정 {cfg['access_setup_minutes']}분 ÷ {cfg['setup_days']}일, "
                         f"권한 유지 {cfg['access_daily']}분/일. 검증 호출료 {cfg['verify_fee']}원/회, "
                         f"기대 호출료 {result['fee']}원/건. 검증 시간은 사람의 작업 시간이다. "
                         "재작업은 수정 대상 복원, 정정은 표와 이력 복구다. 각 시간은 기존 재검사·연락과 겹치지 않는 증가분이다.")
    return "\n\n".join(lines)
