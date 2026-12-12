"""실제 공지를 주기적으로 읽고, 달라진 것을 검수 결과 인계에 실을 모양으로 남긴다.

공지를 읽는 일(notice_reader), 바뀐 자리를 짚는 일(notice_region), 제목 결함을 찾는
일(notice_rules)이 따로 있었다. 여기서 한 번에 잇는다.

아이템 판정과 섞지 않는다. 실제 공지가 어느 아이템의 승인본에 해당하는지 아직 이을
방법이 없다. 그래서 위치별 판정표에는 넣지 않고 표 아래 특이사항으로만 싣는다.
"""

import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image

import notice_reader
from tracky import notice_region
from tracky import notice_rules
from tracky.safe_file import replace_file


# 남겨 두는 변화 수. 오래된 변화까지 계속 실으면 새로 바뀐 것이 묻힌다.
kept_changes = 10


def _now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def describe_overwrite(old_digest, new_digest):
    """같은 주소에 덮어쓴 이미지의 전후 그림을 견주어 어디가 바뀌었는지 적는다."""
    before, after = (notice_reader.read_archive(digest) for digest in (old_digest, new_digest))
    if before is None or after is None:
        return ["이전 그림을 보관하지 못해 어디가 바뀌었는지는 확인하지 못했습니다."]
    try:
        with Image.open(BytesIO(before)) as left, Image.open(BytesIO(after)) as right:
            diff = notice_region.compare_images(left.convert("RGB"), right.convert("RGB"))
    except (OSError, ValueError):
        return ["그림을 열 수 없어 어디가 바뀌었는지는 확인하지 못했습니다."]
    if diff.status == "match":
        # 파일이 바뀐 것은 확실하다. 작은 글자는 칸 문턱을 넘지 못하므로 그대로라고 말하지 않는다.
        return ["파일은 바뀌었지만 바뀐 자리를 짚지 못했습니다."
                " 다시 저장한 것이거나 글자 몇 개 정도의 작은 변경입니다. 눈으로 확인해야 합니다."]
    return notice_region.describe(diff)


class NoticeWatch:
    def __init__(self, state_dir, limit=notice_reader.default_limit,
                 fetch=notice_reader.fetch_json, on_change=None):
        self.limit = limit
        self.fetch = fetch
        self.on_change = on_change
        state_dir = Path(state_dir)
        state_dir.mkdir(parents=True, exist_ok=True)
        self.record_path = state_dir / "notice-records.json"
        self.state_path = state_dir / "notice-state.json"

    def latest(self):
        """마지막 확인 결과. 아직 한 번도 확인하지 않았으면 None이다."""
        if not self.state_path.exists():
            return None
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save_state(self, state):
        # 감시 스레드가 쓰는 동안 검수 스레드가 읽는다. 반쯤 쓴 파일이 보이면 안 된다.
        temp = self.state_path.with_suffix(".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        replace_file(temp, self.state_path)

    def check(self):
        """공지를 한 번 읽고 새로 달라진 것을 돌려준다."""
        before = notice_reader.load_records(self.record_path)
        payload = notice_reader.fetch_notices(self.limit, self.fetch)
        notices = notice_reader.read_notices(self.limit, fetch=lambda url: payload)
        current = notice_reader.build_record(notices, limit=self.limit)

        found = []
        first_run = not before.get("checked_at")
        for finding in ([] if first_run else notice_reader.compare_records(before, current)):
            if finding["kind"] == notice_reader.unreadable_kind:
                continue  # 사건이 아니라 지금 상태다. 아래에서 따로 적는다.
            lines = [finding["reason"]]
            if finding["kind"] == "이미지 덮어쓰기":
                lines += describe_overwrite(finding["before_digest"], finding["after_digest"])
            found.append({"detected_at": current["checked_at"], "kind": finding["kind"],
                          "notice_id": finding["notice_id"], "title": finding["title"],
                          "lines": lines})

        previous = self.latest() or {}
        state = {
            "checked_at": current["checked_at"],
            "checked": len(notices),
            "error": None,
            "changes": (found + previous.get("changes", []))[:kept_changes],
            "unreadable": [{"title": notice.title, "url": image.url, "error": image.error}
                           for notice in notices for image in notice.images if image.error],
            "defects": [{"rule": item.rule, "title": item.title, "detail": item.detail}
                        for item in notice_rules.check_all(payload)["defects"]],
        }
        self._save_state(state)
        # 못 읽은 이미지는 마지막으로 읽은 값을 기준으로 남긴다. 빈 값으로 덮으면 못 읽는
        # 사이에 바뀐 것을 다음에 알아볼 수 없다.
        notice_reader.write_record(notice_reader.keep_last_read(before, current), self.record_path)
        return found

    def run(self, stop, interval):
        while not stop.is_set():
            try:
                found = self.check()
                print(f"공지 확인 · 새 변화 {len(found)}건", flush=True)
            except Exception as error:  # 공지를 못 읽어도 아이템 검수는 계속되어야 한다
                print(f"공지 확인 실패 · {error}", flush=True)
                state = self.latest() or {"checked": 0, "changes": [], "unreadable": [], "defects": []}
                self._save_state(dict(state, error=f"{type(error).__name__}: {error}", failed_at=_now()))
                found = []
            if found and self.on_change:
                try:
                    self.on_change()
                except Exception as error:  # 재검사 실패를 공지 조회 실패로 적지 않는다
                    print(f"공지 변화 뒤 재검사 실패 · {error}", flush=True)
            stop.wait(interval)


def summary_lines(state):
    """Slack과 검수 화면이 함께 쓰는 요약. 아이템 판정과 별개라는 것을 먼저 밝힌다."""
    if state is None:
        return []
    lines = ["공식 사이트 실제 공지 확인 (위 아이템 판정과 별개)"]
    if state.get("error"):
        lines.append(f"마지막 공지 조회에 실패했습니다. {state['error'][:200]}")
    if not state.get("checked_at"):
        return lines
    lines.append(f"확인 {state['checked_at']} · 최근 공지 {state['checked']}건")
    for change in state["changes"][:5]:
        lines.append(f"[{change['kind']}] {change['title']} · {change['detected_at']}")
        lines += [f"  {line}" for line in change["lines"]]
    if not state["changes"]:
        lines.append("감시를 시작한 뒤 달라진 공지가 없습니다.")
    for image in state["unreadable"][:3]:
        lines.append(f"[이미지 확인 불가] {image['title']} · {image['error']}")
    for item in state["defects"][:3]:
        lines.append(f"[{item['rule']}] {item['title']} · {item['detail']}")
    return lines
