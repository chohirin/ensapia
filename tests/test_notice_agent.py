import json
import pytest

import notice_agent as na


class FakeReader:
    def __init__(self, notice, statements=()):
        self.notice, self.statements, self.sent = notice, list(statements), []

    def read_notice(self, image):
        return self.notice

    def read_messages(self, messages, names):
        self.sent.append([m["id"] for m in messages])
        return self.statements


class FakeSlack:
    def __init__(self, history=()):
        self.history, self.calls = list(history), []

    def call(self, method, params, *, write=False):
        self.calls.append((method, params))
        if method == "conversations.history":
            return {"messages": self.history}
        return {"ok": True, "ts": "111.222"}


notice = {"title": "[뽑기] 달빛 밤 뽑기", "period": "2026-12-12 12:00 ~ 2026-12-19 23:59", "items": [
    {"name": "달빛 모자", "rarity": "슈퍼레어", "price": 480},
    {"name": "하늘 안경", "rarity": "노멀", "price": 100},
    {"name": "별 귀걸이", "rarity": "레어", "price": 150},
]}


def fetcher(url):
    if url.endswith("posts.json"):
        return json.dumps([{"id": 102, "date": "2026-12-12T12:00:00", "title": {"rendered": "[뽑기] 달빛 밤 뽑기"},
                            "image": "images/notice-102.png"}]).encode()
    return b"png-bytes"


def project(tmp_path, items):
    folder = tmp_path / "Exports" / "shop"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"exported_at": "2026-12-12T03:00:00Z", "items": items}),
                                          encoding="utf-8")
    return tmp_path


owners = {"locations": {"뽑기": {"label": "뽑기 상세", "owner": "@gacha"}},
          "default": {"label": "상점", "owner": "@shop"}, "notice_owner": "@notice"}

game_items = [{"item_id": "moonlight-hat", "name": "달빛 모자", "rarity": "슈퍼레어", "price": 480},
              {"item_id": "sky-glasses", "name": "하늘 안경", "rarity": "노멀", "price": 80}]


def test_plan_finds_wrong_price_and_missing_item(tmp_path):
    notices = na.read_notices("https://example.test/site/", FakeReader(notice), fetcher)
    assert notices[0]["image_url"] == "https://example.test/site/images/notice-102.png"
    game, _ = na.read_game(project(tmp_path, game_items))
    rows = na.plan(notices, game, {}, owners, "https://repo.test/Items")
    by_item = {r["item"]: r for r in rows}
    assert by_item["달빛 모자"]["status"] == "반영 완료"
    glasses = by_item["하늘 안경"]
    assert glasses["status"] == "미반영" and glasses["owner"] == "@gacha"
    assert glasses["location"] == "[뽑기 상세] 하늘 안경"
    assert glasses["reasons"] == ["가격: 공지 100 해피, 게임 80 해피"]
    assert glasses["links"][0] == ("에셋", "https://repo.test/Items/sky-glasses/sky-glasses.asset")
    assert by_item["별 귀걸이"]["status"] == "확인 필요"
    summary = na.summary_line(rows, notices, "2026-12-12 11:20")
    assert "반영 완료 1/3 / 미반영 1 / 수정 필요 0 / 확인 필요 1" in summary


def test_agreement_overrides_notice_and_flags_notice():
    messages = [
        {"id": "slack-1", "source": "Slack", "author": "U1", "at": "2026-12-12T10:00:00+09:00",
         "text": "하늘 안경 가격 120으로 할까요?", "url": "u1"},
        {"id": "slack-2", "source": "Slack", "author": "U2", "at": "2026-12-12T11:00:00+09:00",
         "text": "하늘 안경 80으로 확정합니다", "url": "u2"},
        {"id": "slack-3", "source": "Slack", "author": "U3", "at": "2026-12-12T11:30:00+09:00",
         "text": "점심 뭐 먹죠", "url": "u3"},
    ]
    reader = FakeReader(notice, [
        {"message_id": "slack-1", "item_name": "하늘 안경", "field": "price", "value": "120", "decided": False},
        {"message_id": "slack-2", "item_name": "하늘 안경", "field": "price", "value": "80", "decided": True},
    ])
    decided = na.agreements(messages, ["하늘 안경"], reader)
    assert reader.sent == [["slack-1", "slack-2"]]  # 관련 없는 대화는 AI에 보내지 않는다.
    assert decided[("하늘안경", "price")]["value"] == "80"
    notices = [{"title": "[뽑기] 테스트", "image_url": "img", "period": "",
                "items": [{"name": "하늘 안경", "rarity": "노멀", "price": 100}]}]
    rows = na.plan(notices, {"하늘안경": game_items[1]}, decided, owners)
    assert rows[0]["status"] == "수정 필요" and rows[0]["owner"] == "@notice"
    assert rows[0]["reasons"] == ["가격: 공지 100 해피, 합의 80 해피. 공지를 고쳐야 합니다"]
    assert ("합의", "u2") in rows[0]["links"]


def test_agent_posts_once_then_updates_same_message(tmp_path, monkeypatch):
    monkeypatch.setattr(na, "fetch", fetcher)
    slack = FakeSlack([{"ts": "1797000000.000100", "user": "U1", "text": "아무 이야기"},
                       {"ts": "1797000001.000100", "bot_id": "B1", "text": "하늘 안경 표"}])
    agent = na.NoticeAgent(project(tmp_path / "unity", game_items), "https://example.test/site/",
                           FakeReader(notice), slack, "C1", state_dir=tmp_path / "state", owners=owners)
    agent.check()
    agent.check()  # 결과가 같으면 다시 올리지 않는다.
    writes = [c for c in slack.calls if c[0].startswith("chat.") and "thread_ts" not in c[1]]
    assert [c[0] for c in writes] == ["chat.postMessage"]
    (tmp_path / "unity" / "Exports" / "shop" / "manifest.json").write_text(json.dumps(
        {"exported_at": "later", "items": game_items[:1]}), encoding="utf-8")
    agent.check()
    writes = [c for c in slack.calls if c[0].startswith("chat.") and "thread_ts" not in c[1]]
    assert writes[-1][0] == "chat.update" and writes[-1][1]["ts"] == "111.222"
    table = next(b for b in writes[-1][1]["blocks"] if b["type"] == "table")
    assert [c["text"] for c in table["rows"][0]] == ["위치", "담당자", "판정", "이유", "일정", "근거"]
    place = table["rows"][1][0]["elements"][0]["elements"]
    assert place[0]["text"] == "[뽑기 상세] " and place[1]["style"] == {"bold": True}
    assert table["rows"][1][2]["text"] == "❓ 확인 필요"  # 게임에서 아이템이 빠졌다.
    evidence = table["rows"][1][5]["elements"][0]["elements"]
    assert evidence[0]["type"] == "link" and evidence[0]["text"] in ("에셋", "공지")


def test_thread_mentions_only_when_done_item_breaks(tmp_path, monkeypatch):
    monkeypatch.setattr(na, "fetch", fetcher)
    slack = FakeSlack()
    people = dict(owners, slack={"@gacha": "U0GACHA"})
    agent = na.NoticeAgent(project(tmp_path / "unity", game_items), "https://example.test/site/",
                           FakeReader(notice), slack, "C1", state_dir=tmp_path / "state", owners=people)
    agent.check()  # 처음 본 판정은 알리지 않는다.
    assert not [c for c in slack.calls if "thread_ts" in c[1]]
    table = next(b for b in slack.calls[-1][1]["blocks"] if b["type"] == "table")
    assert table["rows"][1][1]["elements"][0]["elements"][0] == {"type": "user", "user_id": "U0GACHA"}
    (tmp_path / "unity" / "Exports" / "shop" / "manifest.json").write_text(json.dumps(
        {"exported_at": "later", "items": [dict(game_items[0], price=999), game_items[1]]}), encoding="utf-8")
    agent.check()  # 반영 완료였던 달빛 모자가 틀어졌다.
    alerts = [c[1] for c in slack.calls if "thread_ts" in c[1]]
    assert len(alerts) == 1 and alerts[0]["thread_ts"] == "111.222"
    assert alerts[0]["text"] == "<@U0GACHA> [뽑기 상세] 달빛 모자: ⭕ 반영 완료 → ❌ 미반영"


def test_schedule_reminder_goes_once_the_day_before():
    from datetime import date
    row = dict(location="[상점] 복숭아 가방", owner="<@U0SHOP>", status="미반영", schedule="2026-12-14")
    posts, stale = na.alerts([row], {}, {}, date(2026, 12, 13))
    assert posts == [("[상점] 복숭아 가방|2026-12-14", "<@U0SHOP> [상점] 복숭아 가방: 내일(12/14) 반영 예정입니다")]
    sent = {"[상점] 복숭아 가방|2026-12-14": "333.444"}
    assert na.alerts([row], {}, sent, date(2026, 12, 13)) == ([], [])
    assert na.alerts([row], {}, {}, date(2026, 12, 12)) == ([], [])
    assert na.alerts([dict(row, status="반영 완료")], {}, {}, date(2026, 12, 13)) == ([], [])
    # 일정을 모레로 고치면 보냈던 알림을 지울 목록에 넣는다.
    assert na.alerts([dict(row, schedule="2026-12-15")], {}, sent, date(2026, 12, 13)) ==         ([], ["[상점] 복숭아 가방|2026-12-14"])


def test_reminder_is_deleted_when_schedule_moves(tmp_path, monkeypatch):
    from datetime import date
    monkeypatch.setattr(na, "fetch", fetcher)
    slack = FakeSlack()
    statements = [{"message_id": "slack-1797000000.000100", "item_name": "하늘 안경", "field": "schedule",
                   "value": "2026-12-14", "decided": True}]
    reader = FakeReader(notice, statements)
    slack.history = [{"ts": "1797000000.000100", "user": "U1", "text": "하늘 안경 내일까지 고칠게요"}]
    agent = na.NoticeAgent(project(tmp_path / "unity", game_items), "https://example.test/site/",
                           reader, slack, "C1", state_dir=tmp_path / "state", owners=owners)
    agent.check(today=date(2026, 12, 13))
    assert [c[1]["text"] for c in slack.calls if "thread_ts" in c[1]] == ["<@U1> [뽑기 상세] 하늘 안경: 내일(12/14) 반영 예정입니다"]
    statements[0]["value"] = "2026-12-15"
    agent.check(today=date(2026, 12, 13))
    assert ("chat.delete", {"channel": "C1", "ts": "111.222"}) in slack.calls
    assert agent.load()["reminders"] == {}


def test_reader_caches_by_input(tmp_path, monkeypatch):
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return json.dumps({"output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(notice)}]}]}).encode()

    def fake_urlopen(request, timeout):
        calls.append(request.get_header("Authorization"))
        return Response()

    monkeypatch.setattr(na, "urlopen", fake_urlopen)
    reader = na.OpenAIReader("sk-test", tmp_path, model="test-model")
    assert reader.read_notice(b"img")["items"][0]["name"] == "달빛 모자"
    reader.read_notice(b"img")
    assert len(calls) == 1


def test_trigger_wakes_only_on_comment_or_approved_version(tmp_path):
    from tracky.figma_webhook import FigmaWebhook
    trigger = na.FigmaTrigger("FILE1")
    hook = FigmaWebhook(trigger, "token", tmp_path, port=0, events=("FILE_COMMENT", "FILE_VERSION_UPDATE"))
    try:
        send = lambda **e: hook.receive(json.dumps({"passcode": hook.passcode, "file_key": "FILE1", **e}).encode())
        assert send(event_type="FILE_VERSION_UPDATE", label="작업 중") == 200
        assert not trigger.fired.is_set()
        assert send(event_type="FILE_COMMENT", file_key="OTHER") == 200
        assert not trigger.fired.is_set()
        send(event_type="FILE_VERSION_UPDATE", label="[승인 완료] 앱 화면 v2")
        assert trigger.fired.is_set() and trigger.reason == "승인 완료 버전"
        trigger.fired.clear()
        send(event_type="FILE_COMMENT", comment=[{"text": "하늘 안경 80으로 확정"}])
        assert trigger.fired.is_set() and trigger.reason == "새 댓글"
        assert hook.receive(json.dumps({"passcode": "wrong", "file_key": "FILE1"}).encode()) == 400
    finally:
        hook.server.server_close()


def test_team_webhook_registers_team_context(tmp_path):
    from tracky.figma_webhook import FigmaWebhook
    hook = FigmaWebhook(na.FigmaTrigger("FILE1"), "token", tmp_path, port=0, team_id="T1",
                        events=("FILE_COMMENT",), public_url="https://hook.test")
    sent = []
    hook.request = lambda method, url, body=None: sent.append(body) or {"id": "W1"}
    try:
        assert hook.start()
        assert sent[0]["context"] == "team" and sent[0]["context_id"] == "T1"
    finally:
        hook.server.shutdown()
        hook.server.server_close()


def test_slack_watcher_wakes_on_new_message_or_thread_reply():
    trigger = na.FigmaTrigger("FILE1")
    parent = {"ts": "100.0", "user": "U1", "text": "하늘 안경 가격 어떻게 할까요"}

    class Slack:
        history = [[dict(parent)],
                   [{"ts": "101.0", "bot_id": "B1", "text": "하늘 안경 표"}, {"ts": "102.0", "user": "U2", "text": "점심"},
                    dict(parent)],
                   [dict(parent, reply_count=1, latest_reply="103.0")],
                   [{"ts": "104.0", "user": "U3", "text": "하늘안경 80으로 확정"}, dict(parent, latest_reply="103.0")]]

        def call(self, method, params, write=False):
            if method == "conversations.replies":
                return {"messages": [parent, {"ts": "103.0", "user": "U2", "text": "90으로 수정합니다"}]}
            return {"messages": self.history.pop(0)}

    watcher = na.SlackWatcher(Slack(), "C1", trigger, ["하늘 안경"])
    assert watcher.poll() is False                       # 켤 때 있던 글은 다시 보지 않는다.
    assert watcher.poll() is False                       # 봇 글과 관계없는 글은 무시한다.
    assert watcher.poll() is True and trigger.reason == "새 Slack 대화"  # 이름 없는 스레드 답글도 원글을 따라 깨운다.
    trigger.fired.clear()
    assert watcher.poll() is True                        # 아이템 이름이 나온 새 글
    assert na.FigmaTrigger("F").accepts("검수 승인/2026-12-10-moonlight-hat/moonlight-hat/v3")


def test_figma_comment_watcher_wakes_on_new_comment_or_reply():
    trigger = na.FigmaTrigger("FILE1")

    class Figma:
        file_path = "/v1/files/F"
        pages = [[{"id": "1"}], [{"id": "1"}], [{"id": "1"}, {"id": "2", "parent_id": "1"}]]

        def get(self, path):
            return {"comments": self.pages.pop(0)}

    watcher = na.FigmaCommentWatcher(Figma(), trigger)
    assert watcher.poll() is False and watcher.poll() is False
    assert watcher.poll() is True and trigger.reason == "새 댓글"


def test_existing_only_requires_the_original_bot_and_marker(tmp_path):
    slack = FakeSlack()
    agent = na.NoticeAgent(tmp_path, "site", None, slack, "C1", state_dir=tmp_path, existing_only=True)
    with pytest.raises(na.AgentError):
        agent.check()
    agent.save({"ts": "111.222", "marker": "notice-agent-original"})
    with pytest.raises(na.AgentError):
        agent.check()
    assert all(method not in ("chat.update", "chat.postMessage") for method, *_ in slack.calls)


def test_version_poll_fallback_detects_named_approval():
    class Figma:
        file_path = "/v1/files/F"

        def get(self, path):
            return {"versions": self.versions}

    figma = Figma()
    trigger = na.FigmaTrigger("F")
    watcher = na.ApprovalVersionWatcher(figma, trigger)
    figma.versions = [{"id": "1", "label": "검수 승인/v2"}]
    watcher.poll()
    figma.versions.insert(0, {"id": "2", "label": "초안"})
    watcher.poll()
    assert not trigger.fired.is_set()
    figma.versions.insert(0, {"id": "3", "label": "검수 승인/v3"})
    watcher.poll()
    assert trigger.fired.is_set()


def test_reply_without_item_name_follows_parent_comment():
    class Figma:
        file_path = "/v1/files/F"

        def get(self, path):
            return {"comments": [
                {"id": "1", "message": "하늘 안경 가격은 80 해피로 확정합니다", "created_at": "2026-12-12T02:40:00Z",
                 "user": {"handle": "hirin"}},
                {"id": "2", "parent_id": "1", "message": "→ 90 해피로 수정합니다", "created_at": "2026-12-12T02:51:00Z",
                 "user": {"handle": "hirin"}}]}

    messages = na.figma_comments(Figma(), "F")
    assert messages[1]["parent"] == "figma-1" and messages[1]["at"] == "2026-12-12T11:51:00+09:00"
    reader = FakeReader(notice, [
        {"message_id": "figma-1", "item_name": "하늘 안경", "field": "price", "value": "80", "decided": True},
        {"message_id": "figma-2", "item_name": "하늘 안경", "field": "price", "value": "90", "decided": True},
    ])
    decided = na.agreements(messages, ["하늘 안경"], reader)
    assert reader.sent == [["figma-1", "figma-2"]]  # 이름 없는 답글도 AI에 보낸다.
    assert decided[("하늘안경", "price")]["value"] == "90"


def test_slack_thread_replies_are_collected():
    class Slack:
        def call(self, method, params, write=False):
            if method == "conversations.history":
                return {"messages": [{"ts": "100.0", "user": "U1", "text": "복숭아 가방 등급 어떻게 할까요", "reply_count": 1}]}
            return {"messages": [{"ts": "100.0", "user": "U1", "text": "복숭아 가방 등급 어떻게 할까요"},
                                 {"ts": "101.0", "user": "U2", "text": "레어로 확정"}]}

    found = na.slack_messages(Slack(), "C1", "https://w.slack.com")
    assert [m["id"] for m in found] == ["slack-100.0", "slack-101.0"] and found[1]["parent"] == "slack-100.0"


def test_person_who_volunteers_becomes_owner():
    notices = [{"title": "[뽑기] 테스트", "image_url": "img", "period": "",
                "items": [{"name": "하늘 안경", "rarity": "노멀", "price": 100},
                          {"name": "달빛 모자", "rarity": "슈퍼레어", "price": 480}]}]
    game = {"하늘안경": game_items[1], "달빛모자": game_items[0]}
    decided = {("하늘안경", "owner"): dict(value="본인", at="2026-12-12 10:00", url="u1", source="Slack",
                                         author="U0ABC"),
               ("하늘안경", "schedule"): dict(value="2026-12-14", at="2026-12-12 11:00", url="u2", source="Figma",
                                            author="yerin")}
    rows = {r["item"]: r for r in na.plan(notices, game, decided, owners)}
    assert rows["하늘 안경"]["owner"] == "<@U0ABC> @yerin"  # 나선 사람과 날짜를 약속한 사람 모두
    assert rows["달빛 모자"]["owner"] == "@gacha"
    del decided[("하늘안경", "schedule")]
    rows = {r["item"]: r for r in na.plan(notices, game, decided, owners)}
    assert rows["하늘 안경"]["owner"] == "<@U0ABC>"
    cell = na.owner_cell("<@U0ABC> @notice")["elements"][0]["elements"]
    assert cell == [{"type": "user", "user_id": "U0ABC"}, {"type": "text", "text": " @notice"}]


def test_schedule_cell_shows_plan_and_sale_d_day():
    from datetime import date
    decided = {("하늘안경", "price"): dict(value="80", at="a", url="u1", source="Slack", author="U"),
               ("하늘안경", "schedule"): dict(value="2026-12-13", at="b", url="u2", source="Slack", author="U")}
    notices = [{"title": "[뽑기] 테스트", "image_url": "img", "period": "2026-12-12 12:00 ~ 2026-12-19 23:59",
                "items": [{"name": "하늘 안경", "rarity": "노멀", "price": 100}]}]
    rows = na.plan(notices, {"하늘안경": dict(game_items[1], price=70)}, decided, owners)
    assert rows[0]["schedule"] == "2026-12-13" and ("일정", "u2") in rows[0]["links"]
    cell = na.schedule_cell(rows[0], date(2026, 12, 12))["elements"][0]["elements"]
    assert [e["text"] for e in cell] == ["12/13 반영 예정 ", "(D-1)", "\n판매 종료 D-7"]
    assert cell[2]["style"] == {"italic": True}
    rows[0]["schedule"] = ""
    assert na.schedule_cell(rows[0], date(2026, 12, 10))["elements"][0]["elements"][0]["text"] == "일정 미확정"
    assert na.schedule_cell(rows[0], date(2026, 12, 10))["elements"][0]["elements"][1]["text"] == "\n판매 시작 D-2"


def test_figma_name_maps_to_slack_member():
    people = dict(owners, figma={"백승훈": "@gacha"}, slack={"@gacha": "U0GACHA"})
    decided = {("하늘안경", "owners"): [dict(at="a", source="Figma", author="백승훈"),
                                      dict(at="b", source="Slack", author="U0SHOP")]}
    notices = [{"title": "[상점] 테스트", "image_url": "img", "period": "",
                "items": [{"name": "하늘 안경", "rarity": "노멀", "price": 80}]}]
    rows = na.plan(notices, {"하늘안경": game_items[1]}, decided, people)
    assert rows[0]["owner"] == "<@U0GACHA> <@U0SHOP>"


def test_image_table_rows_join_the_todo_table():
    image = {"ts": "1797.5", "bot_id": "B2", "blocks": [
        {"type": "section", "block_id": "inspection-" + "a" * 32,
         "text": {"type": "plain_text", "text": "달빛 모자 (moonlight-hat) · r1\n색 변경"}},
        {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
            {"type": "link", "url": "https://figma.example/v3", "text": "Figma 승인 썸네일"}]}]},
        {"type": "table", "rows": [
            [{"type": "raw_text", "text": t} for t in ("위치", "담당자", "판정", "관측 근거·일정")],
            [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
                {"type": "text", "text": "[상점 목록] "}, {"type": "text", "text": "달빛 모자"}]}]},
             {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
                 {"type": "user", "user_id": "U0GACHA"}]}]},
             {"type": "raw_text", "text": "❌ 미반영"},
             {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
                 {"type": "text", "text": "관측"}, {"type": "text", "text": "  진보라 v2 썸네일이 남아 있음\n"},
                 {"type": "text", "text": "일정"}, {"type": "text", "text": "  일정 미확정"}]}]}],
            [{"type": "raw_text", "text": "상점 상세"}, {"type": "raw_text", "text": "@shop"},
             {"type": "raw_text", "text": "부분 반영"},
             {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
                 {"type": "text", "text": "관측  일부만 바뀜\n일정  미정"}]}]}]]}]}
    slack = FakeSlack([{"ts": "1797.1", "user": "U1", "text": "아무 이야기"}, image])
    rows = na.image_rows(slack, "C1", "https://w.slack.com", {}, owners)
    assert [(r["location"], r["owner"], r["status"]) for r in rows] == [
        ("[상점 목록 이미지] 달빛 모자", "<@U0GACHA>", "미반영"), ("[상점 상세 이미지] 달빛 모자", "@shop", "미반영")]
    assert rows[0]["reasons"] == ["진보라 v2 썸네일이 남아 있음"]
    assert rows[1]["reasons"] == ["부분 반영. 일부만 바뀜"]
    assert ("승인", "https://figma.example/v3") in rows[0]["links"]
    claim = {("달빛모자", "owners"): [dict(at="a", source="Slack", author="U0ME")]}
    assert na.image_rows(slack, "C1", "https://w.slack.com", claim, owners)[0]["owner"] == "<@U0ME>"


def test_slack_watcher_wakes_when_image_table_is_edited():
    class Slack:
        edited = "1.0"

        def call(self, method, params, write=False):
            return {"messages": [{"ts": "1.0", "bot_id": "B", "edited": {"ts": self.edited},
                                  "blocks": [{"block_id": "inspection-x"}]}]}
    slack, woke = Slack(), []
    trigger = type("T", (), {"on_slack": lambda self: woke.append(1)})()
    watcher = na.SlackWatcher(slack, "C1", trigger, ["달빛 모자"])
    watcher.poll()
    assert not watcher.poll() and not woke
    slack.edited = "2.0"
    assert watcher.poll() and woke
