"""신뢰성 토론용 합성 입력. 외부 연결 없이 추출 이후의 제품 동작을 측정한다."""

import io
import json
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import notice_agent as agent
from tracky.slack_publisher import SlackError
from tracky.tracky_agreement import schedules_for


def local_observations():
    name = "연습 모자"
    key = agent.compact(name)
    item = dict(name=name, price=100, rarity="레어")
    game = {key: item}
    owners = {"default": {"label": "연습 상점", "owner": "역할A"}, "locations": {}, "notice_owner": "역할B"}
    picture = Image.new("RGB", (180, 45), "white")
    ImageDraw.Draw(picture).text((8, 10), "PRICE 100", fill="black")
    png = io.BytesIO()
    picture.save(png, format="PNG")
    post = {"id": "fixture", "title": {"rendered": "연습 공지"}, "date": "2026-01-01", "image": "price.png"}
    reader = Mock()
    reader.read_notice.return_value = dict(period="", items=[dict(item, price=1000)])
    notices = agent.read_notices("https://fixture.invalid/", reader, fetcher=lambda url:
                                 json.dumps([post]).encode() if url.endswith("posts.json") else png.getvalue())
    assert reader.read_notice.call_args.args == (png.getvalue(),)

    def status(read, actual=game, decisions=None):
        return agent.plan([dict(notices[0], items=[read])], actual, decisions or {}, owners)[0]["status"]

    def message(idx, text, source="Slack", author="담당", parent=None):
        return dict(id=str(idx), author=author, text=text, source=source, parent=parent,
                    at=f"2026-01-01T10:0{idx}:00Z", url=f"https://fixture.invalid/{idx}")

    def extract(messages, values):
        reader.read_messages.return_value = [dict(message_id=str(i), item_name=name, field="price",
                                                 value=str(v), decided=d) for i, v, d in values]
        return agent.agreements(messages, [name], reader)

    proposal = message(1, "연습 모자는 80해피로 변경하는 게 어떨까요?")
    old = message(1, "연습 모자 100해피 확정")
    new = message(2, "연습 모자는 80해피로 정정합니다.", source="Figma", author="검토자")
    cancelled = message(3, "연습 모자 가격 합의를 취소합니다.")
    wrong = extract([proposal], [(1, 80, True)])
    right = extract([proposal], [(1, 80, False)])
    stale = extract([old, new], [(1, 100, True)])
    ordered = extract([new, old], [(2, 80, True), (1, 100, True)])
    independent = message(2, "연습 모자 80해피 확정", source="Figma", author="다른 담당")
    conflicting = extract([old, independent], [(1, 100, True), (2, 80, True)])
    cancelled_price = extract([old, cancelled], [(1, 100, True), (3, 0, False)])
    outsider = extract([dict(new, author="참관자")], [(2, 80, True)])
    invented = extract([old], [(1, 777, True)])
    missing_id = extract([old], [(8, 777, True)])
    negative = message(1, "연습 모자는 이번 배포에는 적용하지 않습니다.")
    reader.read_messages.return_value = [dict(message_id="1", item_name=name, field="schedule",
                                               value="2026-01-01", decided=True)]
    misread_date = agent.agreements([negative], [name], reader)
    orphan = message(2, "80해피로 정정합니다.", parent="1")
    no_parent = extract([orphan], [(2, 80, True)])
    with_parent = extract([old, orphan], [(2, 80, True)])

    # Compare a synthetic audience policy to the text slated for display, without a Slack client.
    audience = {"원문": {"디자인"}, "검수표": {"디자인", "운영"}}
    restricted = not audience["검수표"].issubset(audience["원문"])
    public_rows = agent.plan([dict(notices[0], items=[item])], game, conflicting, owners)
    preview = agent.message(public_rows, notices, None, "fixture", "10:00")
    preview_text = json.dumps(preview, ensure_ascii=False)

    with tempfile.TemporaryDirectory() as temp:
        local = agent.NoticeAgent(Path(temp), "https://fixture.invalid/", reader, slack=Mock(),
                                  channel="연습", owners=owners, state_dir=temp, asset_base="")
        with patch.object(agent, "read_notices", return_value=[dict(notices[0], items=[item])]), \
             patch.object(agent, "read_game", return_value=(game, "10:00")), \
             patch.object(agent, "slack_messages", side_effect=SlackError("합성 조회 실패")):
            _, result, _, problems = local.collect()
    image_schedule = schedules_for({"rows": [{"slot": "shop-list"}]}, [], ["합성 조회 실패"])
    return {
        "digit": status(notices[0]["items"][0]), "grade": status(dict(item, rarity="슈퍼레어")),
        "unknown_name": status(dict(item, name="연습 모자B")),
        "other_valid_name": status(dict(item, name="연습 모자B"), {**game, "연습모자B": dict(item, name="연습 모자B")}),
        "proposal_filtered": not right, "proposal_accepted": bool(wrong),
        "negative_accepted": bool(misread_date), "latest": ordered[(key, "price")]["value"],
        "stale": stale[(key, "price")]["value"], "cancelled": cancelled_price[(key, "price")]["value"],
        "outsider": bool(outsider), "orphan": bool(no_parent), "with_parent": bool(with_parent),
        "conflict": conflicting[(key, "price")]["value"], "invented": invented[(key, "price")]["value"],
        "unknown_id_filtered": not missing_id, "read_error": bool(problems),
        "notice_on_error": result[0]["status"], "image_on_error": image_schedule["shop-list"],
        "restricted_summary": restricted and "합의 80" in preview_text,
        "restricted_link": restricted and new["url"] in preview_text,
    }


def misassigned_notice_owner():
    """Inject an incorrect ownership extraction and inspect the local table and alert text."""
    name, author = "연습 모자", "UFIXTURE01"
    message = dict(id="test", source="Slack", author=author, text="연습 모자 담당자는 누구인가요?",
                   at="2026-01-01T10:00:00Z", parent=None, url="https://fixture.invalid/source")
    reader = Mock()
    reader.read_messages.return_value = [dict(message_id="test", item_name=name, field="owner",
                                               value="본인", decided=True)]
    decisions = agent.agreements([message], [name], reader)
    item = dict(name=name, rarity="레어", price=100)
    notice = dict(title="연습 상점", image_url="https://fixture.invalid/image", items=[item], period="")
    owners = {"default": {"label": "연습 상점", "owner": "게임 담당"}, "locations": {}, "notice_owner": "공지 담당"}
    rows = agent.plan([notice], {agent.compact(name): dict(item, price=80)}, decisions, owners)
    posts, _ = agent.alerts(rows, {rows[0]["location"]: "반영 완료"}, {}, date(2026, 1, 2))
    return rows[0]["owner"] == f"<@{author}>", any(f"<@{author}>" in text for _, text in posts)
