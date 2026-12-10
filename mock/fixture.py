"""달빛 모자 시연용 샘플 상태를 바꾼다.

이전본(hat-v1.svg)과 승인본(hat-v2.svg)은 절대 건드리지 않는다.
상점이 실제로 읽는 이미지(observed/)의 내용만 경로를 유지한 채 교체한다.

    python mock/fixture.py status    현재 상태 확인
    python mock/fixture.py replace   목록 썸네일을 승인본으로 교체 (담당자가 수정한 상황)
    python mock/fixture.py reset     첫 검사 상태로 초기화
"""

import hashlib
import shutil
import sys
from pathlib import Path

MOCK_DIR = Path(__file__).resolve().parent

PREVIOUS_PATH = MOCK_DIR / "hat-v1.svg"
APPROVED_PATH = MOCK_DIR / "hat-v2.svg"
SHOP_LIST_PATH = MOCK_DIR / "observed" / "shop-list.svg"
SHOP_DETAIL_PATH = MOCK_DIR / "observed" / "shop-detail.svg"


def file_digest(path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def describe(path):
    digest = file_digest(path)
    if digest is None:
        return "파일 없음"
    if digest == file_digest(APPROVED_PATH):
        return "현재 승인본 (왼쪽 달)"
    if digest == file_digest(PREVIOUS_PATH):
        return "이전 승인본 (오른쪽 별)"
    return "승인본·이전본 어느 쪽과도 다름"


def show_status():
    print(f"이전 승인본  {PREVIOUS_PATH.name}  {file_digest(PREVIOUS_PATH)}")
    print(f"현재 승인본  {APPROVED_PATH.name}  {file_digest(APPROVED_PATH)}")
    print()
    for slot, path in (("shop-list", SHOP_LIST_PATH), ("shop-detail", SHOP_DETAIL_PATH)):
        rel = path.relative_to(MOCK_DIR).as_posix()
        print(f"{slot:<12} {rel:<26} {file_digest(path)}  {describe(path)}")


def replace_shop_list():
    shutil.copyfile(APPROVED_PATH, SHOP_LIST_PATH)
    print("상점 목록 썸네일을 현재 승인본 내용으로 교체했습니다. 경로는 그대로입니다.")
    print()
    show_status()


def reset_fixtures():
    shutil.copyfile(PREVIOUS_PATH, SHOP_LIST_PATH)
    shutil.copyfile(APPROVED_PATH, SHOP_DETAIL_PATH)
    print("첫 검사 상태로 초기화했습니다.")
    print()
    show_status()


def main():
    commands = {"status": show_status, "replace": replace_shop_list, "reset": reset_fixtures}
    name = sys.argv[1] if len(sys.argv) > 1 else "status"
    if name not in commands:
        print(f"알 수 없는 명령: {name}", file=sys.stderr)
        print(f"사용 가능: {', '.join(commands)}", file=sys.stderr)
        return 1
    commands[name]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
