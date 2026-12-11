"""Socket Mode의 메시지 바로가기와 요청자 전용 일정 근거 모달."""

import json
import logging
import re
from datetime import datetime

from tracky_agreement import KST, conclusion
from tracky_evidence import personal_comments, visible_records


def plain(text):
    return {"type": "plain_text", "text": text, "emoji": False}


def section(text):
    return {"type": "section", "text": plain(text)}


def modal(title, blocks, **fields):
    return {"type": "modal", "title": plain(title), "close": plain("닫기"), "blocks": blocks, **fields}


class EvidenceModal:
    def __init__(self, tables, slack, figma_reader=personal_comments):
        self.tables = {table.key: table for table in tables}
        self.slack = slack
        self.figma_reader = figma_reader

    def open(self, body):
        key = (body["team"]["id"], body["channel"]["id"], body["message"]["ts"])
        table = self.tables.get(key)
        if table:
            report, _, _ = table.read()
            options = [{"text": plain(row["label"]), "value": row["slot"]} for row in report["rows"]]
            blocks = [section(f"{report['item']['name']} · {report['release_id']}"),
                      {"type": "input", "block_id": "location", "label": plain("위치"), "element": {
                          "type": "static_select", "action_id": "slot", "options": options}},
                      {"type": "input", "block_id": "question", "label": plain("질문"), "element": {
                          "type": "plain_text_input", "action_id": "ask", "max_length": 200,
                          "initial_value": "왜 일정 상충인가요?"}}]
            view = modal("Tracky 근거 보기", blocks, callback_id="tracky_evidence_query",
                         private_metadata=json.dumps([*key, body["user"]["id"]]), submit=plain("조회"))
        else:
            view = modal("Tracky 근거 보기", [section("등록된 Tracky 검수표에서 열어 주세요.")])
        self.slack.call("views.open", {"trigger_id": body["trigger_id"], "view": view}, write=True)

    def answer(self, body):
        view = body["view"]
        team, channel, ts, user = json.loads(view["private_metadata"])
        if (team, user) != (body["team"]["id"], body["user"]["id"]):
            return modal("조회할 수 없습니다", [section("요청자와 검수표를 확인해 주세요.")])
        table = self.tables[team, channel, ts]
        inputs = view["state"]["values"]
        slot = inputs["location"]["slot"]["selected_option"]["value"]
        question = inputs["question"]["ask"]["value"]
        report, records, failures = table.read()
        row = next(r for r in report["rows"] if r["slot"] == slot)
        visible = visible_records(table, user, slot, records, failures, self.slack, self.figma_reader)
        status = conclusion(visible)
        full = [s for s in records if s.slot == slot]
        # 숨긴 발언이 결론에 영향을 주면 공개한 근거만으로 확정을 주장하지 않는다.
        sufficient = bool(status) and not failures and status == conclusion(full)
        if "상충" in question:
            earlier = []
            conflict = False
            for statement in visible:
                earlier.append(statement)
                conflict |= conclusion(earlier).startswith("일정 상충")
            sufficient = sufficient and conflict
            if sufficient:
                status = f"{row['label']} 적용 시점을 이번 배포와 다음 배포로 다르게 전달했습니다. 현재 · {status}"
        result = status if sufficient else "열람 가능한 근거만으로는 질문의 결론을 확인할 수 없습니다."
        blocks = [section(f"{row['label']} · {question}\n{result}\n이미지 판정 근거 · {row['reason']}")]
        by_id = {(s.source, s.id): s for s in visible}
        for s in visible[-45:]:
            when = datetime.fromisoformat(s.at).astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST")
            # 발언 속 교차 출처 URL도 원본 접근 확인을 우회할 수 없게 한다.
            quote = re.sub(r"<https?://[^>]+>|https?://\S+", "", s.text).strip()
            line = f"{s.kind} · {s.name} · {when}\n{quote[:1200]}"
            target = by_id.get((s.source, s.corrects))
            if target:
                old = datetime.fromisoformat(target.at).astimezone(KST).strftime("%H:%M:%S")
                line += f"\n{old}의 {target.schedule} 발언을 {s.schedule}로 정정했습니다."
            block = section(line)
            label = "Figma 원문" if s.source == "figma" else "Slack 원문"
            block["accessory"] = {"type": "button", "action_id": "tracky_source",
                                  "text": plain(label), "url": s.url}
            blocks.append(block)
        return modal("Tracky 판정 근거", blocks)


def start_socket(bot, tables, app_token, on_source_message=None):
    from slack_sdk import WebClient
    from slack_sdk.socket_mode import SocketModeClient
    from slack_sdk.socket_mode.response import SocketModeResponse

    ui = EvidenceModal(tables, bot)
    sources = {(table.team, channel) for table in tables for channel in table.settings["sources"]}
    socket = SocketModeClient(app_token=app_token, web_client=WebClient(token=bot.token))

    def receive(client, req):
        payload = req.payload
        submission = (req.type == "interactive" and payload.get("type") == "view_submission"
                      and payload["view"].get("callback_id") == "tracky_evidence_query")
        response = None
        if submission:
            response = {"response_action": "update", "view": modal("Tracky 판정 근거",
                        [section("원문 열람 권한을 확인하고 있습니다.")])}
        client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id, payload=response))
        if req.type == "events_api" and on_source_message:
            event = payload.get("event", {})
            if event.get("type") == "message" and (payload.get("team_id"), event.get("channel")) in sources:
                on_source_message()
            return
        if req.type != "interactive":
            return
        try:
            if payload.get("type") == "message_action" and payload.get("callback_id") == "tracky_evidence":
                ui.open(payload)
            elif submission:
                try:
                    view = ui.answer(payload)
                except (KeyError, ValueError, OSError, StopIteration):
                    view = modal("조회할 수 없습니다", [section("검수표에서 다시 시도해 주세요.")])
                bot.call("views.update", {"view_id": payload["view"]["id"], "view": view}, write=True)
        except Exception as exc:
            logging.warning("Tracky 모달 처리 실패 · %s", type(exc).__name__)

    socket.socket_mode_request_listeners.append(receive)
    socket.connect()
    return socket
