"""다른 스레드나 프로그램이 읽는 중인 파일을 안전하게 바꿔 끼운다."""

import os
import time


def replace_file(temp, target, attempts=20, pause=0.05):
    """임시 파일을 제자리로 옮긴다. Windows는 누가 읽는 중이면 거부하므로 잠깐 기다렸다 다시 한다."""
    for attempt in range(attempts):
        try:
            os.replace(temp, target)
            return
        except PermissionError:
            if attempt + 1 == attempts:
                raise
            time.sleep(pause)
