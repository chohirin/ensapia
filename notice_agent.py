"""공지 그림, Slack 합의, Figma 댓글을 모아 게임 아이템을 무엇으로 고쳐야 하는지 알린다.

    python notice_agent.py "C:\\Users\\...\\tracky-shop"            # 한 번 확인하고 Slack에 올린다
    python notice_agent.py "C:\\Users\\...\\tracky-shop" --watch    # 공지나 Unity가 바뀔 때마다 다시 확인한다
    python notice_agent.py ... --figma-webhook                   # Figma 댓글이나 '승인 완료' 버전이 생길 때만 확인한다
    python notice_agent.py ... --dry-run                         # Slack에 올리지 않고 결과만 본다

순서
    1. 공지 사이트의 목록을 읽고 공지 그림을 GPT에 보내 아이템 이름, 등급, 가격, 기간을 뽑는다.
       공지는 그림뿐이라 글로 된 정보가 없다. 같은 그림은 다시 보내지 않는다.
    2. Slack 채널 대화와 Figma 댓글 중 아이템 이름이 나온 것만 GPT에 보내 정해진 값을 뽑는다.
    3. Unity가 내보낸 아이템 정보와 견준다. 합의가 있으면 합의가 공지보다 우선한다.
    4. 고칠 것을 표 하나로 Slack에 올리고, 다시 확인하면 같은 메시지를 고친다.

AI가 잘못 읽을 수 있다. 그래서 AI가 읽은 값과 근거 링크를 표에 함께 싣고, 사람이 확인하게 한다.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from tracky.figma_client import FigmaClient, FigmaError
from tracky.safe_file import replace_file
from tracky.slack_publisher import SlackClient, SlackError, raw_cell
from tracky.tracky_env import load_env

root_dir = Path(__file__).resolve().parent
default_site = "https://chohirin.github.io/ensapia/"
default_model = "gpt-6.1-terra"
default_asset_base = os.getenv("TRACKY_ASSET_BASE",
                               "https://github.com/chohirin/ensapia/blob/main/unity-shop/Assets/Items")
korea = timezone(timedelta(hours=9))
default_figma_file = "iE1aSINYwriakg9GfdF31I"  # 조혜린 교육용 팀의 Tracky-app-designs. 웹훅을 쓸 수 있다.
fields = {"rarity": "등급", "price": "가격", "period": "기간"}
max_messages = 60

notice_schema = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "period", "items"],
    "properties": {
        "title": {"type": "string"},
        "period": {"type": "string", "description": "판매 기간. 그림에 없으면 빈 문자열"},
        "items": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "rarity", "price"],
            "properties": {
                "name": {"type": "string"},
                "rarity": {"type": "string", "description": "노멀, 레어, 슈퍼레어 중 그림에 적힌 것. 없으면 빈 문자열"},
                "price": {"type": ["integer", "null"], "description": "해피 가격 숫자. 없으면 null"},
            }}},
    },
}

statement_schema = {
    "type": "object", "additionalProperties": False, "required": ["statements"],
    "properties": {"statements": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["message_id", "item_name", "field", "value", "decided"],
        "properties": {
            "message_id": {"type": "string"},
            "item_name": {"type": "string"},
            "field": {"type": "string", "enum": list(fields) + ["schedule", "owner"]},
            "value": {"type": "string", "description": "가격은 숫자만, 등급은 노멀/레어/슈퍼레어, "
                                                       "schedule은 YYYY-MM-DD 또는 YYYY-MM-DD HH:MM, owner는 본인"},
            "decided": {"type": "boolean", "description": "확정이나 합의면 참, 제안이나 질문이면 거짓"},
        }}}},
}


class AgentError(Exception):
    pass


def compact(name):
    return re.sub(r"\s+", "", name or "")


class OpenAIReader:
    """OpenAI Responses API를 부른다. 결과는 입력 해시로 저장해 같은 입력에 다시 돈을 쓰지 않는다."""

    def __init__(self, api_key, cache_dir, model=None):
        self.api_key = api_key
        self.model = model or os.getenv("OPENAI_MODEL") or default_model
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)

    def ask(self, content, schema, name):
        key = hashlib.sha256(json.dumps([self.model, content, schema], ensure_ascii=False).encode()).hexdigest()
        saved = self.cache / (key + ".json")
        if saved.exists():
            return json.loads(saved.read_text(encoding="utf-8"))
        body = {"model": self.model, "input": [{"role": "user", "content": content}],
                "text": {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}}
        request = Request("https://api.openai.com/v1/responses", data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        request.add_unredirected_header("Authorization", "Bearer " + self.api_key)
        try:
            with urlopen(request, timeout=120) as response:
                data = json.load(response)
        except HTTPError as error:
            raise AgentError(f"GPT 호출 실패 (HTTP {error.code})") from None
        except (OSError, URLError, ValueError) as error:
            raise AgentError("GPT에 연결할 수 없습니다.") from error
        text = data.get("output_text") or "".join(
            part.get("text", "") for item in data.get("output", []) if item.get("type") == "message"
            for part in item.get("content", []) if part.get("type") == "output_text")
        try:
            result = json.loads(text)
        except ValueError as error:
            raise AgentError("GPT 응답을 읽을 수 없습니다.") from error
        temp = saved.with_suffix(".tmp")
        temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        replace_file(temp, saved)
        return result

    def read_notice(self, image):
        prompt = ("게임 공지 그림이다. 그림에 적힌 글자만 읽어라. 추측하지 마라. "
                  "판매 기간과 아이템마다 이름, 등급(노멀/레어/슈퍼레어), 해피 가격을 적어라.")
        url = "data:image/png;base64," + base64.b64encode(image).decode()
        return self.ask([{"type": "input_text", "text": prompt},
                         {"type": "input_image", "image_url": url, "detail": "high"}], notice_schema, "notice")

    def read_messages(self, messages, names):
        prompt = ("게임 개발팀의 Slack 대화와 Figma 댓글이다. 시간순으로 적었다. "
                  "아이템의 등급, 가격, 판매 기간을 바꾸거나 정하는 내용만 뽑아라. "
                  "확정이나 합의, 수정 결정이면 decided를 참으로, 제안이나 질문이면 거짓으로 둬라. 관련 없는 대화는 버려라. "
                  "답글은 원글이 말하는 아이템과 항목을 이어받는다. "
                  "답글에 아이템 이름이 없으면 원글의 아이템 이름을 item_name에 적어라. "
                  "언제 고치거나 반영하겠다는 일정은 field를 schedule로 두고 value에 날짜를 YYYY-MM-DD(시각이 있으면 "
                  "YYYY-MM-DD HH:MM)로 적어라. '내일', '금요일' 같은 말은 오늘 날짜를 기준으로 바꿔라. "
                  "약속하거나 정한 일정이면 decided를 참으로 둬라. "
                  "글쓴이가 그 아이템을 자기가 맡거나 고치겠다고 나서면('제가 할게요', '제가 맡을게요') "
                  "field를 owner로, value를 본인으로, decided를 참으로 둬라.\n"
                  f"오늘: {datetime.now(korea):%Y-%m-%d (%a)}\n"
                  f"아이템 이름: {', '.join(names)}\n\n"
                  + "\n".join(f"[{m['id']}] {m['at']} {m['author']}"
                              + (f" (답글, 원글: {m['root_text'][:120]})" if m.get("root_text") else "")
                              + f": {m['text']}" for m in messages))
        return self.ask([{"type": "input_text", "text": prompt}], statement_schema, "statements")["statements"]


def fetch(url, timeout=30):
    request = Request(url, headers={"User-Agent": "tracky-notice-agent"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except (OSError, URLError) as error:
        raise AgentError(f"공지 사이트를 읽을 수 없습니다. {url}") from error


def read_notices(site, reader, fetcher=None):
    """공지마다 그림을 GPT로 읽어 아이템 목록을 돌려준다."""
    fetcher = fetcher or fetch
    posts = json.loads(fetcher(urljoin(site, "posts.json")))
    notices = []
    for post in posts:
        image_url = urljoin(site, post["image"])
        image = fetcher(image_url)
        read = reader.read_notice(image)
        notices.append({"id": post["id"], "title": post["title"]["rendered"], "date": post["date"],
                        "image_url": image_url, "image_sha256": hashlib.sha256(image).hexdigest(),
                        "period": read["period"], "items": read["items"]})
    return notices


def read_game(project):
    manifest = json.loads((Path(project) / "Exports" / "shop" / "manifest.json").read_text(encoding="utf-8"))
    items = manifest.get("catalog", manifest["items"])
    if not items or any(not {"name", "rarity", "price"} <= item.keys() for item in items):
        raise AgentError("Unity에서 이름·등급·가격을 포함한 전체 상품 목록을 기다립니다.")
    return {compact(item["name"]): item for item in items}, manifest["exported_at"]


def at_korea(value):
    """Slack 시각(초)과 Figma 시각(UTC 문자열)을 같은 꼴로 맞춰 앞뒤를 바로 견줄 수 있게 한다."""
    if isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value, korea)
    else:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(korea)
    return moment.isoformat(timespec="seconds")


def slack_messages(client, channel, workspace, limit=200):
    """채널 글과 스레드 답글을 모은다. 답글은 원글을 parent로 기억한다."""
    data = client.call("conversations.history", {"channel": channel, "limit": limit})
    found = []

    def keep(message, parent=None):
        if message.get("bot_id") or not message.get("text"):
            return  # 우리 봇이 올린 표는 합의가 아니다.
        found.append({"id": "slack-" + message["ts"], "source": "Slack", "author": message.get("user", ""),
                      "at": at_korea(float(message["ts"])), "text": message["text"], "parent": parent,
                      "url": f"{workspace.rstrip('/')}/archives/{channel}/p{message['ts'].replace('.', '')}"})

    for message in data.get("messages", []):
        keep(message)
        if message.get("reply_count"):
            replies = client.call("conversations.replies", {"channel": channel, "ts": message["ts"], "limit": 100})
            for reply in replies.get("messages", []):
                if reply["ts"] != message["ts"]:
                    keep(reply, "slack-" + message["ts"])
    return found


def figma_comments(client, file_key):
    data = client.get(client.file_path + "/comments")
    return [{"id": "figma-" + c["id"], "source": "Figma", "author": (c.get("user") or {}).get("handle", ""),
             "at": at_korea(c["created_at"]), "text": c.get("message", ""),
             "parent": "figma-" + c["parent_id"] if c.get("parent_id") else None,
             "url": f"https://www.figma.com/design/{file_key}?comment-id={c.get('parent_id') or c['id']}"}
            for c in data.get("comments", []) if c.get("message")]


def agreements(messages, names, reader):
    """아이템 이름이 나온 대화만 AI에 보내고, 항목마다 가장 나중에 확정된 값을 남긴다.
    답글은 아이템 이름이 없어도 원글을 따라간다. '→ 90 해피로 수정' 같은 답글도 놓치지 않는다."""
    keys = [compact(n) for n in names]
    every = {m["id"]: m for m in messages}
    mentions = lambda m: any(k and k in compact(m["text"]) for k in keys)

    def root(m):
        parent = every.get(m.get("parent") or "")
        return parent or m

    related = [dict(m, root_text=root(m)["text"] if root(m) is not m else "")
               for m in messages if mentions(m) or mentions(root(m))]
    related = sorted(related, key=lambda m: m["at"])[-max_messages:]
    if not related:
        return {}
    by_id = {m["id"]: m for m in related}
    decided = {}
    for s in reader.read_messages(related, names):
        message = by_id.get(s["message_id"])
        if not message or not s["decided"] or compact(s["item_name"]) not in keys:
            continue
        key = (compact(s["item_name"]), s["field"])
        if s["field"] == "owner":
            claims = decided.setdefault((key[0], "owners"), [])
            if all(c["author"] != message["author"] for c in claims):
                claims.append(dict(at=message["at"], source=message["source"], author=message["author"]))
        if key not in decided or decided[key]["at"] <= message["at"]:
            decided[key] = dict(value=s["value"].strip(), at=message["at"], url=message["url"],
                                source=message["source"], author=message["author"])
    return decided


def same(field, left, right):
    if field == "price":
        digits = lambda v: re.sub(r"[^0-9]", "", str(v if v is not None else ""))
        return digits(left) == digits(right) and digits(left) != ""
    return compact(str(left)) == compact(str(right))


statuses = ("반영 완료", "미반영", "수정 필요", "확인 필요")
status_marks = {"반영 완료": "⭕", "미반영": "❌", "수정 필요": "🔺", "확인 필요": "❓"}


def load_owners(path=root_dir / "notice_owners.json"):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def where(notice, owners):
    """공지 제목의 [뽑기], [상점] 머리말로 게임 어디에 보이는 값인지 정한다."""
    found = re.match(r"\s*\[([^\]]+)\]", notice["title"])
    return owners["locations"].get(found.group(1) if found else "", owners["default"])


def value_text(field, value):
    if value in (None, ""):
        return "읽지 못함"
    return f"{value} 해피" if field == "price" else str(value)


def person(author, source, owners=None):
    """Slack은 사용자 ID라 멘션으로 바꾼다. Figma는 notice_owners.json의 figma 목록으로 담당자 아이디를 찾고,
    없으면 Figma 이름을 그대로 쓴다."""
    if source == "Slack" and re.fullmatch(r"[UW][A-Z0-9]+", author or ""):
        return f"<@{author}>"
    known = ((owners or {}).get("figma") or {}).get(author or "")
    if source == "Figma" and known:
        return known
    return f"@{author}" if author else ""


def slack_people(owner, owners):
    """'@paekseunghoon'처럼 적힌 담당자를 notice_owners.json의 slack 목록으로 Slack 멘션으로 바꾼다.
    목록에 없으면 글자 그대로 둔다."""
    people = owners.get("slack") or {}
    return re.sub(r"@[\w.-]+", lambda m: f"<@{people[m.group(0)]}>" if people.get(m.group(0)) else m.group(0),
                  owner)


def claimed(decided, key, owners=None):
    """그 아이템을 맡겠다고 나선 사람 모두와 고칠 날짜를 약속한 사람. 나선 순서대로 적는다. 없으면 빈 문자열."""
    said = list(decided.get((key, "owners")) or [])
    if (key, "owner") in decided and not said:
        said.append(decided[(key, "owner")])
    if (key, "schedule") in decided:
        said.append(decided[(key, "schedule")])
    names = []
    for d in sorted(said, key=lambda d: d["at"]):
        name = person(d["author"], d["source"], owners)
        if name and name not in names:
            names.append(name)
    return " ".join(names)


def owner_cell(owner):
    """'<@U123> @chohirin'처럼 섞인 담당자 칸. Slack 멘션은 이름으로 보이게 사용자 요소로 넣는다."""
    elements = []
    for part in re.split(r"(<@[UW][A-Z0-9]+>)", owner):
        found = re.fullmatch(r"<@([UW][A-Z0-9]+)>", part)
        if found:
            elements.append({"type": "user", "user_id": found.group(1)})
        elif part:
            elements.append({"type": "text", "text": part})
    elements = elements or [{"type": "text", "text": "-"}]
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}


def plan(notices, game, decided, owners, asset_base=""):
    """공지 아이템마다 한 줄을 만든다. 맞는 아이템도 넣어 무엇을 확인했는지 보이게 한다."""
    rows = []
    for notice in notices:
        place = where(notice, owners)
        for item in notice["items"]:
            name, key = item["name"], compact(item["name"])
            found = game.get(key)
            links = [("공지", notice["image_url"])]
            planned = decided.get((key, "schedule"))
            row = dict(item=name, place=place["label"], location=f"[{place['label']}] {name}", owner=place["owner"],
                       reasons=[], links=links, schedule=planned["value"] if planned else "",
                       period=notice.get("period") or "")
            if planned:
                links.append(("일정", planned["url"]))
            if not found:
                rows.append(dict(row, status="확인 필요", owner=slack_people(row["owner"], owners),
                                 reasons=["게임에 이 이름의 아이템이 없습니다. 이름이 다르게 들어갔는지 확인하세요."]))
                continue
            if asset_base:
                links.insert(0, ("에셋", f"{asset_base.rstrip('/')}/{found['item_id']}/{found['item_id']}.asset"))
            game_wrong = notice_wrong = unread = False
            for field, label in fields.items():
                said = notice["period"] if field == "period" else item.get(field)
                agreed = decided.get((key, field))
                actual = found.get(field)
                if field == "period" and actual is None and not agreed:
                    continue  # 연습용 Unity는 기간을 내보내지 않는다. 합의가 있을 때만 본다.
                if agreed and ("합의", agreed["url"]) not in links:
                    links.append(("합의", agreed["url"]))
                target = agreed["value"] if agreed else said
                if target in (None, ""):
                    unread = True
                    row["reasons"].append(f"{label}: 공지에서 읽지 못함, 게임 {value_text(field, actual)}")
                    continue
                agreed_text = f", 합의 {value_text(field, agreed['value'])}" if agreed else ""
                if actual is not None and not same(field, actual, target):
                    game_wrong = True
                    row["reasons"].append(f"{label}: 공지 {value_text(field, said)}{agreed_text}, 게임 {value_text(field, actual)}")
                elif agreed and said not in (None, "") and not same(field, said, agreed["value"]):
                    notice_wrong = True
                    row["reasons"].append(f"{label}: 공지 {value_text(field, said)}{agreed_text}. 공지를 고쳐야 합니다")
            if game_wrong:
                status = "미반영"
            elif unread:
                status = "확인 필요"
            elif notice_wrong:
                status, row["owner"] = "수정 필요", owners["notice_owner"]
            else:
                status = "반영 완료"
                checked = [f"{fields[f]} {value_text(f, found.get(f))}" for f in ("rarity", "price")]
                row["reasons"] = [", ".join(checked) + " 공지와 같음"]
            if game_wrong and notice_wrong:
                row["owner"] += " " + owners["notice_owner"]
            claim = claimed(decided, key, owners)
            if claim:
                row["owner"] = claim
            row["owner"] = slack_people(row["owner"], owners)
            rows.append(dict(row, status=status))
    return rows


image_status = {"반영 완료": "반영 완료", "미반영": "미반영", "부분 반영": "미반영", "확인 필요": "확인 필요"}


def cell_text(cell):
    """Slack 표 칸의 글자. 멘션은 <@U..> 꼴로 남긴다."""
    if cell.get("type") == "raw_text":
        return cell.get("text", "")
    parts = []
    for section in cell.get("elements", []):
        for e in section.get("elements", []):
            parts.append(f"<@{e['user_id']}>" if e.get("type") == "user" else e.get("text", ""))
    return "".join(parts)


def image_rows(client, channel, workspace, decided, owners, limit=100):
    """같은 채널에 이미지 검수 서버가 올린 가장 최근 표를 읽어 할 일 표의 줄로 바꾼다.
    두 표를 한 곳에서 보게 하려는 것이다. 판정은 이미지 서버의 것을 그대로 옮긴다."""
    answer = client.call("conversations.history", {"channel": channel, "limit": limit})
    messages = answer.get("messages") if isinstance(answer, dict) else None
    for m in messages if isinstance(messages, list) else []:
        blocks = m.get("blocks") or [{}]
        if not m.get("bot_id") or not str(blocks[0].get("block_id", "")).startswith("inspection-"):
            continue
        table = next((b for b in blocks if b.get("type") == "table"), None)
        if not table:
            continue
        header = blocks[0].get("text", {}).get("text", "")
        item = header.split(" (", 1)[0].strip()
        approval = next((e for b in blocks if b.get("type") == "rich_text" for sec in b.get("elements", [])
                         for e in sec.get("elements", []) if e.get("type") == "link"), None)
        url = f"{workspace.rstrip('/')}/archives/{channel}/p{m['ts'].replace('.', '')}"
        planned = decided.get((compact(item), "schedule"))
        rows = []
        for cells in table["rows"][1:]:
            texts = [cell_text(c) for c in cells]
            place = re.sub(r"^\[([^\]]+)\].*$", r"\1", texts[0]).strip() if texts[0].startswith("[") else texts[0]
            status = texts[2].split(" ", 1)[-1] if texts[2][:1] in "⭕❌🔺❓" else texts[2]
            seen = re.search(r"관측\s+(.*?)(?:\n일정|$)", texts[3], re.S)
            reason = (seen.group(1).strip() if seen else texts[3]).replace("\n", " ")
            if status == "부분 반영":
                reason = "부분 반영. " + reason
            links = [("이미지 표", url)] + ([("승인", approval["url"])] if approval else [])
            if planned:
                links.append(("일정", planned["url"]))
            owner = claimed(decided, compact(item), owners) or texts[1]
            rows.append(dict(item=item, place=f"{place} 이미지", location=f"[{place} 이미지] {item}",
                             owner=slack_people(owner, owners), status=image_status.get(status, "확인 필요"),
                             reasons=[reason], links=links, schedule=planned["value"] if planned else "", period=""))
        return rows
    return []


def location_cell(row):
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
        {"type": "text", "text": f"[{row['place']}] "},
        {"type": "text", "text": row["item"], "style": {"bold": True}}]}]}


def link_cell(links):
    elements = []
    for label, url in links:
        if elements:
            elements.append({"type": "text", "text": "  "})
        elements.append({"type": "link", "url": url, "text": label})
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}


def korean_time(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(korea).strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


def summary_line(rows, notices, checked_at):
    counts = {s: sum(r["status"] == s for r in rows) for s in statuses}
    title = notices[0]["title"] + (f" 외 {len(notices) - 1}건" if len(notices) > 1 else "") if notices else "공지 없음"
    return (f"공지 반영 확인 / {title}\n검사 {checked_at} / 반영 완료 {counts['반영 완료']}/{len(rows)}"
            f" / 미반영 {counts['미반영']} / 수정 필요 {counts['수정 필요']} / 확인 필요 {counts['확인 필요']}")


def dates_in(text):
    return [date(int(y), int(m), int(d)) for y, m, d in re.findall(r"(\d{4})[-./]\s*(\d{1,2})[-./]\s*(\d{1,2})", text or "")]


def d_day(target, today):
    days = (target - today).days
    return "D-day" if days == 0 else f"D-{days}" if days > 0 else f"D+{-days}"


def schedule_cell(row, today):
    """첫 줄은 언제 고치기로 했는지, 둘째 줄은 판매 기간이 며칠 남았는지 기울여 작게 적는다."""
    elements = []
    planned = dates_in(row["schedule"])
    if row["status"] == "반영 완료":
        elements.append({"type": "text", "text": "-"})
    elif planned:
        when = row["schedule"][5:].replace("-", "/")
        elements.append({"type": "text", "text": f"{when} 반영 예정 "})
        elements.append({"type": "text", "text": f"({d_day(planned[0], today)})", "style": {"bold": True}})
    else:
        elements.append({"type": "text", "text": "일정 미확정"})
    period = dates_in(row["period"])
    if period:
        start, end = period[0], period[-1]
        note = (f"판매 시작 {d_day(start, today)}" if today < start
                else f"판매 종료 {d_day(end, today)}" if today <= end else "판매 끝남")
        elements.append({"type": "text", "text": "\n" + note, "style": {"italic": True}})
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}


def message(rows, notices, exported_at, marker, checked_at, today=None):
    today = today or datetime.now(korea).date()
    summary = summary_line(rows, notices, checked_at)
    table = [[raw_cell(t) for t in ("위치", "담당자", "판정", "이유", "일정", "근거")]]
    order = {s: i for i, s in enumerate(("미반영", "수정 필요", "확인 필요", "반영 완료"))}
    for r in sorted(rows, key=lambda r: order[r["status"]])[:40]:
        table.append([location_cell(r), owner_cell(r["owner"]), raw_cell(f"{status_marks[r['status']]} {r['status']}"),
                      raw_cell("\n".join(r["reasons"])), schedule_cell(r, today), link_cell(r["links"])])
    blocks = [{"type": "section", "block_id": marker, "text": {"type": "plain_text", "text": summary}}]
    if rows:
        blocks.append({"type": "table", "rows": table,
                       "column_settings": [{"is_wrapped": False}] * 3 + [{"is_wrapped": True}] * 2 + [{"is_wrapped": False}]})
    note = (f"공지 값은 AI가 그림을 읽은 결과라 틀릴 수 있습니다. 근거의 공지 링크로 확인해 주세요. "
            f"게임 입력은 연습용 Unity 프로젝트가 {korean_time(exported_at)}에 내보낸 값입니다. 실제 게임이 아닙니다.")
    blocks.append({"type": "context", "elements": [{"type": "plain_text", "text": note}]})
    return {"text": summary, "blocks": blocks}


needs_action = ("미반영", "수정 필요", "확인 필요")


def alerts(rows, before, reminders, today):
    """멘션할 글과 지울 하루 전 알림.
    반영 완료였다가 다시 손볼 일이 생긴 줄과, 반영 예정일이 내일인 줄만 알린다. 같은 예정일은 한 번만 알린다.
    일정을 다른 날로 고치거나 일정이 없어지면 이미 보낸 하루 전 알림은 지울 목록에 넣는다."""
    posts, by_place = [], {r["location"]: r for r in rows}
    for r in rows:
        was = before.get(r["location"])
        if was == "반영 완료" and r["status"] in needs_action:
            posts.append(("", f"{r['owner']} {r['location']}: {status_marks[was]} {was} → "
                              f"{status_marks[r['status']]} {r['status']}"))
        planned = dates_in(r.get("schedule"))
        key = f"{r['location']}|{planned[0].isoformat()}" if planned else ""
        if (planned and r["status"] in needs_action and (planned[0] - today).days == 1
                and key not in reminders):
            posts.append((key, f"{r['owner']} {r['location']}: 내일({planned[0]:%m/%d}) 반영 예정입니다"))
    stale = []
    for key in reminders:
        place, _, day = key.rpartition("|")
        planned = dates_in((by_place.get(place) or {}).get("schedule"))
        if not planned or planned[0].isoformat() != day:
            stale.append(key)
    return posts, stale


class NoticeAgent:
    def __init__(self, project, site, reader, slack=None, channel=None, figma=None, file_key=None,
                 workspace="https://thetracky.slack.com", state_dir=root_dir / ".integration", owners=None,
                 asset_base=default_asset_base, sources=None, existing_only=False):
        self.project, self.site, self.reader = Path(project), site, reader
        self.owners = owners or load_owners()
        self.asset_base = asset_base
        self.slack, self.channel, self.figma, self.file_key = slack, channel, figma, file_key
        self.sources = list(sources or [channel])  # 합의와 일정을 읽을 채널. 표는 channel에만 올린다.
        self.workspace = workspace
        self.existing_only = existing_only
        self.state = Path(state_dir) / "notice-agent.json"
        self.state.parent.mkdir(parents=True, exist_ok=True)

    def load(self):
        return json.loads(self.state.read_text(encoding="utf-8")) if self.state.exists() else {}

    def save(self, value):
        temp = self.state.with_suffix(".tmp")
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_file(temp, self.state)

    def verify_receipt(self, state):
        ts, marker = state.get("ts"), state.get("marker", "")
        if not self.slack or not ts or not marker.startswith("notice-agent-"):
            raise AgentError("기존 공지 표의 게시 영수증이 필요합니다.")
        identity = self.slack.call("auth.test", {}, write=True)
        messages = self.slack.call("conversations.history", {
            "channel": self.channel, "oldest": ts, "latest": ts, "inclusive": "true", "limit": 1})["messages"]
        for msg in messages:
            blocks = msg.get("blocks") or [{}]
            if (msg["ts"] == ts and identity.get("bot_id") and msg.get("bot_id") == identity["bot_id"]
                    and msg.get("user") == identity["user_id"] and blocks[0].get("block_id") == marker):
                return
        raise AgentError("공지 채널에서 기존 표의 작성 봇과 게시 표식을 확인할 수 없습니다.")

    def collect(self):
        notices = read_notices(self.site, self.reader)
        game, exported_at = read_game(self.project)
        messages, problems = [], []
        if self.slack:
            try:
                for source in self.sources:
                    messages += slack_messages(self.slack, source, self.workspace)
            except SlackError as error:
                problems.append(f"Slack 대화를 읽지 못했습니다, {error}. 봇이 그 채널에 들어가 있는지 확인하세요")
        if self.figma:
            try:
                messages += figma_comments(self.figma, self.file_key)
            except FigmaError as error:
                problems.append(f"Figma 댓글을 읽지 못했습니다, {error}")
        names = sorted({i["name"] for n in notices for i in n["items"]})
        decided = agreements(messages, names, self.reader)
        rows = plan(notices, game, decided, self.owners, self.asset_base)
        if self.slack:
            try:
                rows += image_rows(self.slack, self.channel, self.workspace, decided, self.owners)
            except SlackError as error:
                problems.append(f"이미지 검수 표를 읽지 못했습니다, {error}")
        return notices, rows, exported_at, problems

    def check(self, publish=True, today=None):
        state = self.load()
        if self.existing_only:
            self.verify_receipt(state)
        notices, rows, exported_at, problems = self.collect()
        marker = state.get("marker") or "notice-agent-" + hashlib.sha256(str(time.time()).encode()).hexdigest()[:12]
        content = message(rows, notices, exported_at, marker, datetime.now(korea).strftime("%Y-%m-%d %H:%M"))
        if problems:
            content["blocks"].append({"type": "context", "elements": [
                {"type": "plain_text", "text": " / ".join(problems)}]})
        digest = hashlib.sha256(json.dumps([content["blocks"][1:], [n["image_sha256"] for n in notices]],
                                           ensure_ascii=False).encode()).hexdigest()
        if publish and self.slack and digest != state.get("digest"):
            if state.get("ts"):
                self.slack.call("chat.update", {**content, "channel": self.channel, "ts": state["ts"]}, write=True)
            else:
                posted = self.slack.call("chat.postMessage", {**content, "channel": self.channel,
                                                              "unfurl_links": False, "unfurl_media": False}, write=True)
                state["ts"] = posted["ts"]
            state.update(marker=marker, digest=digest)
            self.save(state)
        if publish and self.slack and state.get("ts"):
            reminders = dict(state.get("reminders") or {})
            posts, stale = alerts(rows, state.get("statuses") or {}, reminders, today or datetime.now(korea).date())
            for key in stale:
                try:
                    self.slack.call("chat.delete", {"channel": self.channel, "ts": reminders[key]}, write=True)
                except SlackError:
                    pass  # 이미 누가 지웠으면 그대로 둔다.
                del reminders[key]
            for key, text in posts:
                posted = self.slack.call("chat.postMessage", {"channel": self.channel, "thread_ts": state["ts"],
                                                              "text": text, "unfurl_links": False,
                                                              "unfurl_media": False}, write=True)
                if key:
                    reminders[key] = posted["ts"]
            state.pop("reminded", None)
            state.update(statuses={r["location"]: r["status"] for r in rows}, reminders=reminders)
            self.save(state)
        return rows, notices, problems


class FigmaTrigger:
    """Figma 웹훅이 깨우는 신호. 댓글이 달리거나 이름에 '승인 완료'가 들어간 버전이 저장될 때만 켜진다."""

    approved_word = "승인 완료"
    prefix = ""
    poll_note = "Slack과 Figma 댓글을 30초마다 확인합니다."

    def __init__(self, file_key):
        self.file_key = file_key
        self.push_ready = False
        self.fired = threading.Event()
        self.reason = ""

    def accepts(self, label):
        # '승인완료', '[승인 완료] v4' 와 이미지 검수 서버가 쓰는 '검수 승인/...' 이름을 모두 받는다.
        return compact(self.approved_word) in compact(label) or label.startswith("검수 승인/")

    def notify(self, version_id=""):
        self.reason = "승인 완료 버전"
        self.fired.set()

    def on_comment(self, event):
        self.reason = "새 댓글"
        self.fired.set()

    def on_slack(self):
        self.reason = "새 Slack 대화"
        self.fired.set()

    def wait(self, settle=3):
        while not self.fired.wait(1):
            pass  # 시간 제한 없이 기다리면 Windows에서 Ctrl+C가 먹지 않는다.
        time.sleep(settle)  # 댓글 여러 개가 한꺼번에 오면 한 번만 돈다.
        self.fired.clear()
        return self.reason


class Poller:
    """정해진 간격으로 가볍게 새 글만 본다. 처음 한 번은 기준점만 잡는다(켤 때 이미 확인했으므로)."""

    label = ""

    def __init__(self, trigger, interval=30):
        self.trigger, self.interval = trigger, interval
        self.ready = False
        self.stopped = threading.Event()

    def run(self):
        delay = 0
        while not self.stopped.wait(delay):
            delay = self.interval
            try:
                self.poll()
            except (SlackError, FigmaError, OSError, ValueError, KeyError) as error:
                print(f"{self.label} 새 글 확인 실패, {error}", flush=True)
                delay = max(delay, getattr(error, "retry_after", 0))

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()


class SlackWatcher(Poller):
    """채널 글과 스레드 답글을 본다. 사람이 쓴 새 글이나 답글이 아이템 이야기면 깨운다."""

    label = "Slack"

    def __init__(self, client, channel, trigger, names, interval=30):
        super().__init__(trigger, interval)
        self.client, self.channel = client, channel
        self.names = [compact(n) for n in names if n]
        self.seen = {}  # 글 ts -> 마지막 답글 ts
        self.image_seen = None  # 이미지 검수 표의 마지막 수정 시각

    def about_item(self, text):
        return any(n in compact(text or "") for n in self.names)

    def poll(self):
        messages = self.client.call("conversations.history", {"channel": self.channel, "limit": 50}).get("messages", [])
        first, wake = not self.ready, False
        image = next((m for m in messages if m.get("bot_id") and str(((m.get("blocks") or [{}])[0]).get(
            "block_id", "")).startswith("inspection-")), None)
        if image:
            edited = (image.get("edited") or {}).get("ts") or image["ts"]
            if not first and self.image_seen is not None and edited != self.image_seen:
                wake = True  # 이미지 검수 표가 새 결과로 고쳐졌다.
            self.image_seen = edited
        for m in messages:
            last = m.get("latest_reply") or ""
            before = self.seen.get(m["ts"])
            self.seen[m["ts"]] = last
            if first:
                continue
            if before is None and not m.get("bot_id") and self.about_item(m.get("text")):
                wake = True  # 새 글
            if last and last != (before or ""):
                # 새 답글. 원글이 아이템 이야기거나 새 답글 중 하나가 아이템 이야기면 깨운다.
                replies = self.client.call("conversations.replies", {
                    "channel": self.channel, "ts": m["ts"], "oldest": before or m["ts"], "limit": 100}).get("messages", [])
                fresh = [r for r in replies if r["ts"] != m["ts"] and not r.get("bot_id")]
                if fresh and (self.about_item(m.get("text")) or any(self.about_item(r.get("text")) for r in fresh)):
                    wake = True
        self.ready = True
        if wake:
            self.trigger.on_slack()
        return wake


class FigmaCommentWatcher(Poller):
    """Figma 댓글과 답글 목록을 본다. 웹훅이 막힌 요금제에서도 새 댓글에 반응한다."""

    label = "Figma 댓글"

    def __init__(self, client, trigger, interval=30):
        super().__init__(trigger, interval)
        self.client = client
        self.known = set()

    def poll(self):
        ids = {c["id"] for c in self.client.get(self.client.file_path + "/comments").get("comments", [])}
        fresh = ids - self.known
        first = not self.ready
        self.known |= ids
        self.ready = True
        if fresh and not first:
            self.trigger.on_comment({"comment_ids": sorted(fresh)})
            return True
        return False


class ApprovalVersionWatcher(Poller):
    label = "Figma 승인 버전"

    def __init__(self, client, trigger):
        super().__init__(trigger)
        self.client = client
        self.version = None

    def poll(self):
        path = self.client.file_path + "/versions"
        version = None
        while path:
            page = self.client.get(path)
            version = next((v["id"] for v in page["versions"] if self.trigger.accepts(v.get("label") or "")), None)
            if version:
                break
            path = (page.get("pagination") or {}).get("next_page")
        if self.ready and version and self.version != version:
            self.trigger.notify(version)
        self.ready, self.version = True, version


class UnityExportWatcher(Poller):
    label = "Unity 저장본"

    def __init__(self, project, trigger):
        super().__init__(trigger)
        self.path = project / "Exports" / "shop" / "manifest.json"
        self.last = None

    def poll(self):
        signature = self.path.stat().st_mtime_ns, datetime.now(korea).date()
        if self.ready and signature != self.last:
            self.trigger.reason = "Unity 저장본 또는 기준일 변경"
            self.trigger.fired.set()
        self.last, self.ready = signature, True


def report(agent, publish):
    try:
        rows, notices, problems = agent.check(publish=publish)
        print(summary_line(rows, notices, datetime.now(korea).strftime("%Y-%m-%d %H:%M")), flush=True)
        for row in rows:
            print(f"  {status_marks[row['status']]} {row['status']} {row['location']} ({row['owner']}) "
                  f"{' / '.join(row['reasons'])}" + (f" / 일정 {row['schedule']}" if row.get("schedule") else ""), flush=True)
        for problem in problems:
            print("  " + problem, flush=True)
        return not problems
    except (AgentError, SlackError, OSError, ValueError, KeyError) as error:
        print(f"확인 필요, {error}", flush=True)
        return False


def main():
    load_env()  # 아래 기본값이 .env 값을 쓰므로 먼저 읽는다.
    parser = argparse.ArgumentParser(description="공지, 합의, 댓글과 게임 아이템을 견줘 Slack에 알린다")
    parser.add_argument("project", type=Path, help="Unity 프로젝트 폴더")
    parser.add_argument("--site", default=os.getenv("TRACKY_NOTICE_SITE", default_site))
    parser.add_argument("--slack-channel", default=os.getenv("TRACKY_NOTICE_CHANNEL", "C0CR6B26YM9"))
    parser.add_argument("--source-channels", default=os.getenv("TRACKY_NOTICE_SOURCES", ""),
                        help="합의와 일정을 읽을 채널 ID들. 쉼표로 나눈다. 비우면 표를 올리는 채널만 읽는다")
    parser.add_argument("--figma-file", default=os.getenv("TRACKY_FIGMA_FILE", default_figma_file))
    parser.add_argument("--watch", action="store_true", help="정해진 간격으로 계속 확인한다")
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--figma-webhook", action="store_true",
                        help="Figma 댓글, '승인 완료' 버전, 아이템 이름이 나온 Slack 대화가 생길 때만 확인한다")
    parser.add_argument("--webhook-port", type=int, default=8082)
    parser.add_argument("--webhook-team", default=os.getenv("TRACKY_FIGMA_TEAM"),
                        help="팀 웹훅으로 건다. 파일 웹훅 한도가 작은 요금제에서 쓴다")
    parser.add_argument("--dry-run", action="store_true", help="Slack에 올리지 않는다")
    parser.add_argument("--existing-only", action="store_true", help="인계한 공지 표의 봇과 ts를 확인하고 갱신한다")
    args = parser.parse_args()
    if not os.getenv("OPENAI_API_KEY"):
        parser.error("OPENAI_API_KEY가 필요합니다.")
    if args.figma_webhook and not os.getenv("FIGMA_TOKEN"):
        parser.error("웹훅을 쓰려면 FIGMA_TOKEN이 필요합니다.")
    state_dir = Path(os.getenv("TRACKY_NOTICE_STATE_DIR", root_dir / ".integration"))
    reader = OpenAIReader(os.environ["OPENAI_API_KEY"], state_dir / "notice-ai")
    slack = SlackClient(os.environ["SLACK_BOT_TOKEN"]) if os.getenv("SLACK_BOT_TOKEN") else None
    figma = FigmaClient(args.figma_file, os.environ["FIGMA_TOKEN"]) if os.getenv("FIGMA_TOKEN") else None
    sources = [c.strip() for c in args.source_channels.split(",") if c.strip()] or [args.slack_channel]
    agent = NoticeAgent(args.project, args.site, reader, slack, args.slack_channel, figma, args.figma_file,
                        state_dir=state_dir, sources=sources, existing_only=args.existing_only)
    ok = report(agent, not args.dry_run)
    if (args.dry_run or args.existing_only) and not ok:
        raise SystemExit(1)
    if args.figma_webhook:
        from tracky.figma_webhook import FigmaWebhook
        trigger = FigmaTrigger(args.figma_file)
        if slack:
            names = sorted({i["name"] for n in read_notices(args.site, reader) for i in n["items"]})
            for source in sources:
                SlackWatcher(slack, source, trigger, names).start()
            print("Slack 새 글과 스레드 답글을 30초마다 확인합니다.", flush=True)
        FigmaCommentWatcher(figma, trigger).start()
        UnityExportWatcher(args.project, trigger).start()
        print("Figma 댓글과 답글도 30초마다 확인합니다. 웹훅이 되면 그보다 먼저 반응합니다.", flush=True)
        hook = FigmaWebhook(trigger, os.environ["FIGMA_TOKEN"], state_dir, port=args.webhook_port,
                            events=("FILE_COMMENT", "FILE_VERSION_UPDATE"), description="공지 반영 확인",
                            name="notice-webhook", public_url=os.getenv("TRACKY_NOTICE_WEBHOOK_URL"))
        if not hook.start(fallback_team=args.webhook_team):
            ApprovalVersionWatcher(figma, trigger).start()
            print("Figma 웹훅 없이 30초 간격 확인으로 계속합니다.", flush=True)
        try:
            while True:
                print(f"{datetime.now(korea):%H:%M:%S} {trigger.wait()} 알림을 받아 다시 확인합니다.", flush=True)
                if not report(agent, not args.dry_run) and args.existing_only:
                    raise SystemExit(1)
        except KeyboardInterrupt:
            pass
        finally:
            hook.close()
        return
    while args.watch:
        time.sleep(args.interval)
        report(agent, not args.dry_run)


if __name__ == "__main__":
    main()
