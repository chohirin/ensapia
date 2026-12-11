"""검수표 한 건에 연결되는 일정 발언과 그 근거. 이미지 판정과 독립적이다."""

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

SLOTS = {"shop-list": "목록", "shop-detail": "상세"}


@dataclass(frozen=True)
class Statement:
    source: str
    id: str
    parent: str
    author: str
    name: str
    at: str
    text: str
    url: str
    slot: str
    kind: str
    schedule: str
    corrects: str = ""

    def record(self):
        return asdict(self)


def figma_refs(text):
    """파일 키와 댓글 ID를 함께 검증한다. Slack의 <url|label>도 받는다."""
    refs = set()
    for raw in re.findall(r"https://[^\s<>|]+", text):
        url = urlsplit(raw)
        path = url.path.strip("/").split("/")
        if url.hostname not in ("figma.com", "www.figma.com") or len(path) < 2:
            continue
        comment = url.fragment or parse_qs(url.query).get("comment-id", [""])[0]
        if path[0] in ("design", "file") and comment.isdecimal():
            refs.add((path[1], comment))
    return refs


def identifies(text, report):
    def contains(value, string):
        return re.search(r"(?<![A-Za-z0-9_-])" + re.escape(value) + r"(?![A-Za-z0-9_-])", string)
    release = report["release_id"]
    remaining = text.replace(release, " ")
    return contains(release, text) and any(contains(report["item"][k], remaining) for k in ("id", "name"))


def classify(source, raw, settings, parent, *, correction_target=None):
    text = re.sub(r"<https?://[^>]+>|https?://\S+", "", raw["text"])
    slots = [slot for slot, word in SLOTS.items() if word in text]
    if not slots and parent:
        slots = sorted({s.slot for s in parent})
    statements = []
    for slot in slots:
        word = SLOTS[slot]
        # 목록과 상세 일정이 한 문장에 함께 있을 때 다른 위치의 일정을 빌려오지 않는다.
        clause = next((s for s in re.split(r"[,;\n]|하고\s+", text) if word in s), text)
        schedule = ""
        if re.search(r"다음\s*배포", clause):
            schedule = "다음 배포"
        elif re.search(r"이번\s*배포|목록부터|목록\s*우선", clause):
            schedule = "이번 배포"
        if (not schedule or re.search(r"아니|아닌|미확정|확정 전|미정", clause)
                or ("다음 배포" in clause and "이번 배포" in clause)):
            continue
        owner = settings["owners"].get(slot, {}).get("figma" if source == "figma" else "slack")
        kind = "제안"
        corrects = ""
        if raw["author"] == owner and not re.search(r"[?？]|어떨까요|제안", text):
            if "정정" in text:
                targets = [s for s in (correction_target or parent or ())
                           if s.slot == slot and s.source == source and s.author == owner
                           and s.kind in ("인계", "확정", "정정") and s.at < raw["at"]]
                if targets:
                    kind, corrects = "정정", max(targets, key=lambda s: s.at).id
            elif "확정" in clause:
                kind = "확정"
            elif re.search(r"전달|인계", clause):
                kind = "인계"
        statements.append(Statement(source=source, slot=slot, kind=kind, schedule=schedule,
                                    corrects=corrects, **raw))
    return statements


def link_sources(report, settings, comments, channels):
    owners = {slot: dict(values) for slot, values in settings["owners"].items()}
    names = dict(settings.get("slack_names", {}))
    # 운영자가 확인한 원문 permalink의 작성자 ID를 위치 담당자에 연결할 수 있다.
    for slot, anchor in settings.get("owner_messages", {}).items():
        msg = next((m for m in channels.get(anchor["channel"], []) if m["ts"] == anchor["ts"]), None)
        if msg and msg.get("user") and not msg.get("bot_id"):
            owners.setdefault(slot, {}).setdefault("slack", msg["user"])
            names[msg["user"]] = anchor["name"]
    settings = {**settings, "owners": owners, "slack_names": names}
    result, figma_ids = [], set()
    roots = set(settings.get("figma_roots", []))
    node_ids = set(settings.get("figma_nodes", []))
    if not roots:
        node_ids.add(report["approved"]["node_id"])
    for c in sorted(comments, key=lambda c: (bool(c.get("parent_id")), c["created_at"], c["id"])):
        parent = c.get("parent_id") or ""
        node = (c.get("client_meta") or {}).get("node_id")
        if parent:
            if parent not in figma_ids:
                continue
        elif c["id"] not in roots and node not in node_ids and not identifies(c["message"], report):
            continue
        figma_ids.add(c["id"])
        raw = dict(id=c["id"], parent=parent, author=c["user"]["id"], name=c["user"]["handle"],
                   at=datetime.fromisoformat(c["created_at"].replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(),
                   text=c["message"], url=f"https://www.figma.com/file/{report['file_key']}#{parent or c['id']}")
        result.extend(classify("figma", raw, settings, [s for s in result if s.id == parent]))
    for channel, messages in channels.items():
        linked = {}
        for m in sorted(messages, key=lambda m: m["ts"]):
            if not m.get("user") or m.get("subtype") not in (None, "thread_broadcast") or m.get("bot_id"):
                continue
            ts, text = m["ts"], m.get("text", "")
            parent_id = m.get("thread_ts", "")
            # 별도 채널 발언으로 남긴 정정은 운영자가 확인한 원문 쌍만 명시적으로 연결한다.
            target_id = settings.get("correction_parents", {}).get(channel, {}).get(ts)
            inherited = linked.get(parent_id) or linked.get(target_id)
            refs = figma_refs(text)
            if refs:
                if not all(k == report["file_key"] and i in figma_ids for k, i in refs):
                    continue
            elif parent_id not in linked and target_id not in linked and not identifies(text, report):
                continue
            timestamp = datetime.fromtimestamp(int(ts.split(".")[0]), timezone.utc)
            timestamp = timestamp.replace(microsecond=int((ts.partition(".")[2]+"000000")[:6]))
            raw = dict(id=ts, parent=parent_id, author=m["user"],
                       name=settings.get("slack_names", {}).get(m["user"], m["user"]),
                       at=timestamp.isoformat(), text=text, url=m["permalink"])
            entries = classify(channel, raw, settings, inherited, correction_target=linked.get(target_id))
            linked[ts] = entries
            result.extend(entries)
    return sorted(result, key=lambda s: (s.at, s.source, s.id, s.slot))


def conclusion(records):
    active = {}
    roots = {}
    corrected_from = {}
    for s in sorted(records, key=lambda entry: (entry.at, entry.source, entry.id)):
        if s.kind == "제안":
            continue
        key = (s.source, s.id)
        # 원래 인계나 그 정정을 다시 정정해도 같은 발언 묶음에서 최신 일정을 취한다.
        root = roots.get((s.source, s.corrects), key)
        previous = active.get(root)
        if previous and previous.schedule != s.schedule:
            corrected_from[root] = previous.schedule
        roots[key] = root
        active[root] = s
    schedules = {s.schedule for s in active.values()}
    if len(schedules) > 1:
        return "일정 상충, 담당자 확인 필요"
    if active:
        schedule = next(iter(schedules))
        confirmed = any(s.kind in ("확정", "정정") for s in active.values())
        summary = schedule + (" 확정" if confirmed else " 인계")
        corrections = [root for root in active if root in corrected_from]
        if corrections:
            latest = max(corrections, key=lambda root: (active[root].at, root))
            summary += f" ({corrected_from[latest]}에서 정정)"
        return summary
    return "일정 제안, 담당자 확인 필요" if records else ""


def schedules_for(report, statements, unavailable):
    schedules = {}
    for row in report["rows"]:
        slot = row["slot"]
        if unavailable:
            schedules[slot] = "합의 확인 불가"
        else:
            schedules[slot] = conclusion([s for s in statements if s.slot == slot]) or "일정 미확정"
    return schedules


def stored_schedules(report, evidence):
    if evidence is None:
        return schedules_for(report, [], ["미수집"])
    return schedules_for(report, [Statement(**s) for s in evidence["records"]], evidence["unavailable"])
