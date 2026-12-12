"""원안 세 개와 역할별 투표 아홉 건에서 보고서를 조립한다."""

import os
import re
from pathlib import Path


def cell(value):
    return " ".join(value.split()).replace("|", "\\|")


def lead(text):
    """요약 표에는 발언의 첫 문장을 싣고 아래 라운드에 원문 전체를 보존한다."""
    return re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0]


def redact_sample_accounts(text, aliases=None):
    """구형 시연의 담당 계정을 일관되게 바꾸고 문서 URL과 한국어 조사는 보존한다."""
    if aliases is None:
        aliases = {}

    def replace(match):
        return aliases.setdefault(match.group(), f"담당 역할 {len(aliases) + 1}")

    return re.sub(r"(?<![A-Za-z0-9._/])@[A-Za-z][A-Za-z0-9_-]*", replace, text)


def render(evidence, history, roles, output, verification=None):
    proposals, replies, finals = history
    outcomes = {}
    for author in roles:
        votes = {role: finals[role]["votes"][author]["action"] for role in roles}
        unique = set(votes.values())
        action = next(iter(unique)) if len(unique) == 1 else "팀 판단 필요"
        agreement = "이견" if len(unique) > 1 else ("전원 반대" if action == "반대" else "전원 동의")
        outcomes[author] = agreement, action
    lines = ["# Tracky를 실제 게임 운영팀에 도입할 만한가?", "",
             f"검수 근거 수집 {evidence['collected']} · 평가 코드 기준 커밋 `{evidence['revision']}`", "",
             "세 AI 역할이 운영팀의 배포 판단과 소요 시간을 평가했다. 실제 사용자 조사와 비용 측정은 후속 과제다.",
             "", "## 팀 요약", ""]
    if verification:
        revision, cases = verification
        results = " · ".join(f"{name} {'동일' if same else '달라짐'}" for name, same in cases.items())
        lines.extend([f"보고서 생성 시 커밋 `{revision}`에서 검수 함수를 다시 실행했다. {results}. "
                      "아래 발언과 투표는 최초 근거를 사용했다.", ""])
    for role, label in roles.items():
        lines.append(f"- **{label}**  {finals[role]['takeaway']}")
    split_count = sum(action == "팀 판단 필요" for _, action in outcomes.values())
    lines.extend(["", f"독립 평가 {len(proposals)}건 · 상호 반박 {sum(map(len, replies.values()))}건 · "
                  f"최종 투표 {sum(len(f['votes']) for f in finals.values())}건. "
                  f"원안 {len(proposals)}개 중 처리 방향 일치 {len(proposals) - split_count}개, 팀 판단 필요 {split_count}개.",
                  "", "| 지적 사항 | 제안한 에이전트 | 운영자에게 미치는 영향 | 동의 여부 | 처리 방향 | 판단 근거 |",
                  "|---|---|---|---|---|---|"])
    for key, original in proposals.items():
        agree, action = outcomes[key]
        reasons = " / ".join(f"{roles[r]}({finals[r]['votes'][key]['action']}) "
                             f"{lead(finals[r]['votes'][key]['reason'])}" for r in roles)
        lines.append("| " + " | ".join(map(cell, [lead(original["issue"]) + " " + lead(original["proposal"]),
                      roles[key], lead(original["impact"]), agree, action, reasons])) + " |")

    repo = Path(__file__).resolve().parents[1]

    def source(label, name):
        try:
            path = Path(os.path.relpath(repo / name, output.parent))
        except ValueError:  # Windows의 서로 다른 드라이브
            path = repo / name
        return f"[{label}](<{path.as_posix()}>)"

    lines.extend(["", "## 검수 함수로 재현한 시연", "",
                  "임시 복사본에서 그림과 합의 입력을 바꾸었다. 표는 Slack 전송 직전의 셀을 텍스트로 옮겼다. "
                  "신입 역할은 첫 라운드에서 이 시연과 역할 질문만 받았다.",
                  "", "달빛 모자의 위치별 결과는 위치 검사와 Slack 표 조립, 가림은 변경 부위 검사, "
                  "가격 배정은 공지 검수, 일정 정정은 합의 처리 함수를 실행해 얻었다. " +
                  " · ".join(source(label, name) for label, name in [
                      ("위치 검사", "tracky/review_inspection.py"), ("Slack 표", "tracky/slack_publisher.py"),
                      ("변경 부위", "tracky/feature_review.py"), ("공지 검수", "notice_agent.py"),
                      ("일정 합의", "tracky/tracky_agreement.py"), ("시연 입력", "tracky/debate_evidence.py")])])
    for title, demo in evidence["demo"].items():
        lines.extend(["", f"### {title}", "", "```text", demo, "```"])
    for title, note in evidence["notes"].items():
        lines.extend(["", f"### {title}", ""])
        if title.startswith("여덟"):
            lines.extend(["| 원인 | 자동 대응 | 운영자가 준비할 자료 |", "|---|---|---|"])
            lines.extend("| " + row + " |" for row in note.splitlines())
        else:
            lines.append(note)

    lines.extend(["", "## 운영 효율성 시나리오", "", evidence["costs"],
                  "", "## 1라운드 · 독립 평가"])
    for role, item in proposals.items():
        lines.extend(["", f"### {roles[role]}", ""])
        for key, label in [("issue", "가장 큰 문제"), ("evidence", "근거"), ("impact", "운영 영향"),
                           ("proposal", "검증할 원안"), ("avoid", "사용을 피할 조건")]:
            lines.append(f"- **{label}**  {item[key]}")
    lines.extend(["", "## 2라운드 · 상호 반박"])
    for author in roles:
        for peer, item in replies[author].items():
            lines.extend(["", f"### {roles[author]} → {roles[peer]}", ""])
            for key, label in [("claim", "상대 주장"), ("agree", "동의점"), ("objection", "반박과 근거"),
                               ("missed_cost", "놓친 상황·비용"), ("revision", "보완 제안")]:
                lines.append(f"- **{label}**  {item[key]}")
    lines.extend(["", "## 3라운드 · 최초 원안별 최종 판단"])
    changes = []
    for author, original in proposals.items():
        lines.extend(["", f"### {roles[author]}의 원안", "", original["proposal"], ""])
        for voter in roles:
            decision = finals[voter]["votes"][author]
            lines.append(f"- **{roles[voter]} · {decision['action']} · {decision['stance']}**  "
                         f"{decision['reason']} {decision['change']}")
            if decision["stance"] == "변경":
                changes.append(f"- {roles[voter]} → {roles[author]} 원안 · {decision['change']}")
    lines.extend(["", "## 반박을 받아 변경한 입장", "", *(changes or ["변경을 명시한 투표는 0건이다."])])
    kept = [(roles[r], finals[r]["votes"][r]["change"]) for r in roles if finals[r]["votes"][r]["stance"] == "유지"]
    if kept:
        lines.extend(["", "### 자신의 원안에 대한 처리를 유지한 이유와 수용한 반박", ""])
        lines.extend(f"- **{label}**  {explanation}" for label, explanation in kept)
    for heading, condition in [("최종 합의 사항", lambda a: a != "팀 판단 필요"),
                               ("의견이 갈린 사항", lambda a: a == "팀 판단 필요"),
                               ("5회차에 반영하자는 공통 제안", lambda a: a == "5회차 반영")]:
        lines.extend(["", "## " + heading, ""])
        found = False
        for author, (_, action) in outcomes.items():
            if condition(action):
                found = True
                votes = " / ".join(f"{roles[r]} {finals[r]['votes'][author]['action']}" for r in roles)
                lines.append(f"- {proposals[author]['proposal']} ({votes})")
        if not found:
            lines.append("해당 원안 0건.")
    lines.extend(["", "## 운영자의 도입 조건과 기존 도구의 차이", "",
                  finals["operator"]["takeaway"], "", finals["alternative"]["takeaway"],
                  "", "### 비교한 도구의 공식 자료", ""])
    for name, (fact, link) in evidence["sources"].items():
        lines.append(f"- {fact} [{name}]({link})")
    return redact_sample_accounts("\n".join(lines) + "\n")
