"""검수 결과를 한 채널에 게시하고 이후 결과로 같은 메시지를 갱신한다."""

import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from tracky.figma_watch import connection, get_value, set_value
from tracky.notice_watch import summary_lines
from tracky.review_ui import status_labels
from tracky.tracky_agreement import stored_schedules


# Slack이 글 블록 하나에 받는 글자 수. 넘으면 메시지 전체가 거부된다.
block_limit = 3000


class SlackError(Exception):
    def __init__(self, message, *, rejected=False, retry_after=0):
        super().__init__(message)
        self.rejected = rejected
        self.retry_after = retry_after


class SlackClient:
    def __init__(self, token):
        self.token = token

    def call(self, method, params, *, write=False):
        url = "https://slack.com/api/" + method
        body = None
        if write:
            body = json.dumps(params).encode()
        elif params:
            url += "?" + urlencode(params)
        request = Request(url, data=body)
        request.add_unredirected_header("Authorization", "Bearer " + self.token)
        if write:
            request.add_header("Content-Type", "application/json; charset=utf-8")
        try:
            with urlopen(request, timeout=15) as response:
                result = json.load(response)
                scopes = response.headers.get("X-OAuth-Scopes")
        except HTTPError as error:
            retry = error.headers.get("Retry-After", "")
            raise SlackError(f"{method} · HTTP {error.code}", rejected=error.code == 429,
                             retry_after=int(retry) if retry.isdigit() else 0) from error
        except (OSError, HTTPException, ValueError) as error:
            raise SlackError(f"{method} 응답을 확인할 수 없습니다.") from error
        if not result.get("ok"):
            code = result.get("error", "unknown_error")
            # 성공 여부가 불명확하면 다시 게시하기 전에 기존 메시지를 찾는다.
            rejected = code in {"not_authed", "invalid_auth", "token_revoked", "token_expired",
                                "missing_scope", "channel_not_found", "not_in_channel", "is_archived",
                                "invalid_blocks", "invalid_arguments", "no_permission", "restricted_action",
                                "msg_too_long", "rate_limited", "ratelimited"}
            raise SlackError(f"{method} · {code}", rejected=rejected,
                             retry_after=60 if code in {"ratelimited", "rate_limited"} else 0)
        if scopes is not None and method == "auth.test":
            result["scopes"] = {value.strip() for value in scopes.split(",")}
        return result

    def preflight(self, channel, team=None):
        identity = self.call("auth.test", {}, write=True)
        if team and identity.get("team_id") != team:
            raise SlackError("검수표에 설정한 Slack 워크스페이스와 다릅니다.")
        if not identity.get("bot_id"):
            raise SlackError("Slack Bot User OAuth Token이 필요합니다.")
        if "scopes" in identity and "chat:write" not in identity["scopes"]:
            raise SlackError("봇에 chat:write 권한이 필요합니다.")
        self.call("conversations.history", {"channel": channel, "limit": 1})
        return identity["user_id"]

    def review_message(self, channel, user_id, report, ts):
        """Verify a receipt, or find the bot's original table for this product and release."""
        suffix = f" ({report['item']['id']}) · {report['release_id']}"

        def receipt(msg):
            blocks = msg.get("blocks") or []
            if msg.get("user") != user_id or not blocks or msg.get("thread_ts", msg["ts"]) != msg["ts"]:
                return None
            header = blocks[0].get("text", {}).get("text", "").partition("\n")[0]
            marker = re.fullmatch(r"(inspection-[a-f0-9]{32})(?:-.*)?", blocks[0].get("block_id", ""))
            if marker and header.endswith(suffix) and any(b["type"] == "table" for b in blocks):
                return msg["ts"], marker[1]
            return None

        if ts:
            exact = self.call("conversations.history", dict(channel=channel, oldest=ts, latest=ts,
                                                            inclusive="true", limit=1))["messages"]
            for msg in exact:
                if msg["ts"] == ts:
                    found = receipt(msg)
                    if not found:
                        raise SlackError("기존 메시지의 검수 대상과 작성 봇을 확인할 수 없습니다.")
                    return found
        params = {"channel": channel, "limit": 100}
        seen = set()
        while True:
            page = self.call("conversations.history", params)
            for msg in page["messages"]:
                found = receipt(msg)
                if found:
                    return found
            cursor = (page.get("response_metadata") or {}).get("next_cursor")
            if not cursor and not page.get("has_more") and not page.get("is_limited"):
                return None
            if not cursor or cursor in seen or page.get("is_limited"):
                raise SlackError("Slack 검수표 이력을 끝까지 확인할 수 없습니다.")
            seen.add(cursor)
            params["cursor"] = cursor

    def find_post(self, channel, user_id, marker, oldest):
        params = {"channel": channel, "oldest": oldest, "limit": 100}
        while True:
            data = self.call("conversations.history", params)
            for message in data["messages"]:
                if message.get("user") == user_id and any(
                    block.get("block_id") == marker for block in message.get("blocks", [])
                ):
                    return message["ts"]
            cursor = (data.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                return None
            params["cursor"] = cursor


owners_file = Path(__file__).resolve().parents[1] / "notice_owners.json"
korea = timezone(timedelta(hours=9))
status_marks = {"반영 완료": "⭕", "미반영": "❌", "부분 반영": "🔺", "확인 필요": "❓"}


def slack_people(path=owners_file):
    """담당자 아이디와 Slack 멤버 ID 목록. 공지 표와 같은 notice_owners.json을 쓴다."""
    try:
        return {k: v for k, v in (json.loads(path.read_text(encoding="utf-8")).get("slack") or {}).items() if v}
    except (OSError, ValueError):
        return {}


def owner_cell(owner, people):
    """'@paekseunghoon'처럼 적힌 담당자를 Slack 멘션으로 바꿔 이름으로 보이게 한다. 목록에 없으면 글자 그대로 둔다."""
    elements = []
    for part in re.split(r"(@[\w.-]+)", owner or ""):
        if people.get(part):
            elements.append({"type": "user", "user_id": people[part]})
        elif part and elements and elements[-1]["type"] == "text":
            elements[-1]["text"] += part
        elif part:
            elements.append({"type": "text", "text": part})
    elements = elements or [{"type": "text", "text": "-"}]
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}


def location_cell(label, item_name):
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
        {"type": "text", "text": f"[{label}] "}, {"type": "text", "text": item_name, "style": {"bold": True}}]}]}


def korean_time(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(korea).strftime("%Y-%m-%d %H:%M")


def rich_link(url, label):
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
        {"type": "link", "url": url, "text": label}]}]}


def raw_cell(text):
    return {"type": "raw_text", "text": text}


def observation(report, row):
    status = row["status"]
    reason = row["reason"]
    # 부위 검사나 불확실한 판정은 검사기가 남긴 구체적인 이유를 보존한다.
    if status not in ("match", "mismatch") or row["slot"] not in ("shop-list", "shop-detail"):
        return reason
    if not (reason.startswith("실제 썸네일") or reason.startswith("변경 대상 ") and row.get("pixel_status") == status):
        return reason
    snapshot = report.get("previous" if status == "mismatch" else "approved") or {}
    version = snapshot.get("page") or snapshot.get("label", "").rsplit("/", 1)[-1]
    if not version:
        return reason
    # 승인 설명에 이전·현재 색과 색상 코드가 함께 명시된 경우에만 이름을 사용한다.
    colors = re.search(r"색을\s+([가-힣]+)\s+#[0-9a-fA-F]{6}에서\s+([가-힣]+)\s+#[0-9a-fA-F]{6}(?:으)?로",
                       report["approved"].get("description") or "")
    color = colors.group(1 if status == "mismatch" else 2) + " " if colors else ""
    return color + version + (" 썸네일이 남아 있음" if status == "mismatch" else " 승인 썸네일이 보임")


def observation_cell(description, schedule, source_url):
    label = {"type": "text", "text": "관측", "style": {"bold": True}}
    # 시연용 .example 주소는 실제로 열리는 관측 자료처럼 표시하지 않는다.
    url = urlsplit(source_url or "")
    if url.scheme in ("https", "http") and url.hostname and not url.hostname.endswith(".example"):
        label = {"type": "link", "url": source_url, "text": "관측", "style": {"bold": True}}
    elements = [label, {"type": "text", "text": "  " + description + "\n"},
                {"type": "text", "text": "일정", "style": {"bold": True}},
                {"type": "text", "text": "  " + schedule}]
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}


def schedule_receipt(sequence, schedules):
    return {"layout": "observation-and-schedule", "sequence": sequence, "schedules": schedules}


def message_content(report, block_id, schedules=None, legacy=False):
    """legacy는 토론 모듈이 검토해 고정한 예전 표 모양이다. 게시용은 공지 표와 같은 모양을 쓴다."""
    counts = report["counts"]
    total = report["total"]
    item = report["item"]
    approved = report["approved"]
    summary = (f"{item['name']} ({item['id']}) · {report['release_id']}\n"
               f"{report['change_summary'][:1700]}\n")
    sep = " · " if legacy else " / "
    summary += (f"검사 {report['checked_at'] if legacy else korean_time(report['checked_at'])}{sep}"
                f"반영 완료 {counts['match']}/{total}{sep}미반영 {counts['mismatch']}"
                + (f"{sep}부분 반영 {counts['partial']}" if counts.get("partial") else "")
                + f"{sep}확인 필요 {counts['review']}")
    if report.get("waiting_for_unity"):
        summary += f"{sep}Unity 저장본 대기 {total}/{total}"
    people = slack_people()
    rows = [[raw_cell(title) for title in ("위치", "담당자", "이미지 반영" if legacy else "판정", "관측 근거·일정")]]
    notes = []
    fallback = [summary, approved["url"]]
    for row in report["rows"]:
        status = "Unity 저장본 대기" if report.get("waiting_for_unity") else status_labels[row["status"]]
        schedule = (schedules or {}).get(row["slot"], "합의 확인 불가")
        source = ((report.get("unity") or {}).get("surfaces") or {}).get(row["slot"])
        description = observation(report, row)
        if source and source.get("error"):
            description = source["error"]
        fallback.append(f"{row['label']} · {status}\n관측  {description}\n일정  {schedule}")
        mark = status_marks.get(status)
        if legacy:
            cells = [raw_cell(value) for value in (row["label"], row["owner"], status)]
        else:
            cells = [location_cell(row["label"], item["name"]), owner_cell(row["owner"], people),
                     raw_cell(f"{mark} {status}" if mark else status)]
        cells.append(observation_cell(description, schedule, None if source else row.get("evidence_url")))
        if source and source.get("asset_path"):
            notes.append(f"{row['label']} 관측 파일 · {source['asset_path']}")
        rows.append(cells)
        if row["status"] != "match":
            for line in (row.get("lines") or [])[1:2]:
                notes.append(f"{row['label']} · {line}")
    if report.get("waiting_for_unity"):
        notes.append("Unity 저장본 대기")
    elif report.get("unity"):
        notes.append(f"관측 입력은 연습용 Unity 프로젝트가 {report['unity']['exported_at']}에 내보낸 그림입니다."
                     " 실제 게임이 아닙니다.")
    else:
        notes.append("관측 입력은 게임의 로컬 mock입니다.")
    blocks = [
        {"type": "section", "block_id": block_id, "text": {"type": "plain_text", "text": summary}},
        rich_link(approved["url"], "Figma 승인 썸네일 · " + approved["label"]),
        {"type": "table", "rows": rows, "column_settings": [{"is_wrapped": False}] * 3 + [{"is_wrapped": True}]},
        {"type": "section", "text": {"type": "plain_text", "text": "\n".join(notes)[:block_limit]}},
    ]
    notices = summary_lines(report.get("notices"))
    if notices:
        blocks.append({"type": "section",
                       "text": {"type": "plain_text", "text": "\n".join(notices)[:block_limit]}})
    return {"text": "\n".join(fallback), "blocks": blocks}


def quiet_repeat(report, previous, schedules, receipt):
    """Only an identical, fully inspected Unity result with confirmed schedules can be silent."""
    unity = report.get("unity") or {}
    if not previous or not unity or not report["rows"] or not receipt or receipt.get("schedules") != schedules:
        return False
    if not all(row["status"] == "match" and not row.get("notes")
               and schedules[row["slot"]].startswith(("이번 배포 확정", "다음 배포 확정")) for row in report["rows"]):
        return False
    if report.get("notices") or not unity.get("surfaces") or report["total"] != len(report["rows"]):
        return False
    fields = ("release_id", "item", "approved", "previous", "change_summary", "rows", "counts", "notices")
    return (all(report.get(key) == previous.get(key) for key in fields)
            and unity["surfaces"] == (previous.get("unity") or {}).get("surfaces"))


class SlackPublisher:
    def __init__(self, watch, client, *, quiet_repeats=False, team=None):
        self.watch = watch
        self.team = team
        self.channel = watch.channel_id
        self.client = client
        self.quiet_repeats = quiet_repeats
        self.user_id = None
        self.database = watch.database.with_suffix(f".{self.channel}.slack.sqlite3")
        with connection(self.database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def status(self):
        with connection(self.database) as db:
            return {"channel": self.channel, "ready": bool(self.user_id),
                    "sequence": get_value(db, "sequence") or 0, "permalink": get_value(db, "permalink"),
                    "error": get_value(db, "error")}

    def deliver(self):
        # 게시 요청 전에 고유 표식을 디스크에 남긴다. 응답 유실/재시작은 같은 표식을 복구한다.
        with connection(self.database, write=True) as db:
            sequence = get_value(db, "sequence") or 0
            receipt = get_value(db, "delivery") or {}
            processed = max(sequence, receipt.get("sequence", 0), self.watch.deployment_floor or 0)
            reports = self.watch.results_after(processed)
            if not reports:
                return False
            report = reports[0]
            if report["channel_id"] != self.channel:
                raise SlackError("검수 결과의 수신 채널과 게시 설정이 다릅니다.")
            claim = get_value(db, "claim")
            ts = get_value(db, "ts")
            first_sender = claim is None
            if self.team:
                if (report["release_id"], report["item"]["id"], report["file_key"]) != (
                        self.watch.change["release_id"], self.watch.change["item"]["id"], self.watch.file_key):
                    raise SlackError("검사 기록의 상품·릴리스·Figma 파일이 설정과 다릅니다.")
                found = self.client.review_message(self.channel, self.user_id, report, ts)
                pending = not ts and claim and claim.get("report") == report["sequence"]
                if pending and found and claim["marker"] == found[1]:
                    # The POST committed at Slack before its receipt reached SQLite.
                    set_value(db, "ts", found[0])
                    set_value(db, "sequence", report["sequence"])
                    set_value(db, "agreement_schedules", claim["schedules"])
                    set_value(db, "delivery", {"sequence": report["sequence"], "action": "posted"})
                    return True
                if pending and claim.get("uncertain"):
                    raise SlackError("최초 게시 응답 미확인 · 기존 표를 찾는 중입니다.")
                if not found and not report.get("new_approval"):
                    set_value(db, "delivery", {"sequence": report["sequence"], "action": "awaiting_approval"})
                    return True
                target, marker = found or (None, None)
                if target != ts:
                    set_value(db, "permalink", None)
                    set_value(db, "ts", target)
                if found:
                    claim = {"marker": marker}
                elif not pending:
                    claim = None
                first_sender = not found
            if claim is None:
                message_id = uuid4()
                claim = {"marker": "inspection-" + message_id.hex, "oldest": str(int(time.time()) - 60)}
                if self.team:
                    claim.update(report=report["sequence"], client_msg_id=str(message_id),
                                 schedules=schedule_receipt(report["sequence"], stored_schedules(report, get_value(db, "evidence"))))
            set_value(db, "claim", claim)

        rejected = None
        with connection(self.database, write=True) as db:
            if ((get_value(db, "sequence") or 0) != sequence or (get_value(db, "delivery") or {}) != receipt
                    or get_value(db, "claim") != claim):
                return True
            ts = get_value(db, "ts")
            schedules = stored_schedules(report, get_value(db, "evidence"))
            delivery = {"sequence": report["sequence"], "at": datetime.now(timezone.utc).isoformat(),
                        "action": "updated" if ts else "posted"}
            if ts and sequence and self.quiet_repeats and not (self.team and report.get("new_approval")):
                prior = self.watch.results_after(sequence - 1)
                if prior and prior[0]["sequence"] == sequence and quiet_repeat(
                        report, prior[0], schedules, get_value(db, "agreement_schedules")):
                    set_value(db, "delivery", dict(delivery, action="skipped"))
                    return True
            if ts:
                content = message_content(report, f"{claim['marker']}-{report['sequence']}",
                                          schedules)
                self.client.call("chat.update", {**content, "channel": self.channel, "ts": ts}, write=True)
            elif first_sender:
                if self.team:
                    schedules = claim["schedules"]["schedules"]
                content = message_content(report, claim["marker"], schedules)
                if self.team:
                    content["client_msg_id"] = claim["client_msg_id"]
                try:
                    result = self.client.call("chat.postMessage",
                                              {**content, "channel": self.channel, "unfurl_links": False,
                                               "unfurl_media": False}, write=True)
                    if result.get("channel") != self.channel or not result.get("ts"):
                        raise SlackError("Slack 게시 영수증을 확인할 수 없습니다.")
                    ts = result["ts"]
                except SlackError as error:
                    if error.rejected:
                        set_value(db, "claim", None)
                    elif self.team:
                        set_value(db, "claim", dict(claim, uncertain=True))
                    rejected = error
            else:
                ts = self.client.find_post(self.channel, self.user_id, claim["marker"], claim["oldest"])
                if not ts:
                    raise SlackError("최초 게시 응답 미확인 · 기존 표를 찾는 중입니다.")
            if ts:
                set_value(db, "agreement_schedules", schedule_receipt(report["sequence"], schedules))
                set_value(db, "ts", ts)
                set_value(db, "sequence", report["sequence"])
                set_value(db, "delivery", delivery)
        if rejected:
            raise rejected
        return True

    def poll(self):
        if self.user_id is None:
            self.user_id = self.client.preflight(self.channel, self.team)
        while self.deliver():
            pass
        with connection(self.database, write=True) as db:
            ts = get_value(db, "ts")
            historical = self.team and (get_value(db, "sequence") or 0) <= (self.watch.deployment_floor or 0)
            if ts and not historical and not get_value(db, "permalink"):
                response = self.client.call("chat.getPermalink", {"channel": self.channel, "message_ts": ts})
                set_value(db, "permalink", response["permalink"])
            set_value(db, "error", None)

    def run(self, stop):
        while not stop.is_set():
            delay = 3
            try:
                self.poll()
            except (SlackError, OSError, sqlite3.Error, ValueError, KeyError) as error:
                delay = max(30, getattr(error, "retry_after", 0))
                with connection(self.database, write=True) as db:
                    set_value(db, "error", str(error))
                print(f"Slack 전달 확인 필요 · {error}", flush=True)
            stop.wait(delay)
