"""모든 원안과 투표를 연결하되 표결이 없었던 기술 검토를 AI 합의로 집계하지 않는다."""

from collections import Counter, defaultdict

from tracky.debate_report import cell
from tracky.debate_risks import topics
from tracky.debate_trust import public_sources


def render_trust(packet, history, roles, verification=None):
    first, second, final = history
    proposals = {f"{role}_{topic}": first[role][topic] for role in roles for topic in topics}
    outcomes = {}
    by_case = defaultdict(list)
    for key, proposal in proposals.items():
        choices = {final[v]["votes"][key]["action"] for v in roles}
        outcomes[key] = choices.pop() if len(choices) == 1 else "팀 판단 필요"
        by_case[proposal["case"]].append(key)
    counts = Counter(outcomes.values())
    lines = ["# 운영팀은 Tracky의 검수표를 어디까지 신뢰할 수 있는가?", "",
             f"근거 수집 {packet['collected']} · 제품 기준 커밋 `{packet['revision']}`", "",
             "## 팀 요약", "",
             "배포 담당자가 내부 자료를 읽고 공유할 수 있는 조건, 잘못된 합의를 근거로 내린 요청을 회수하는 비용을 "
             "세 AI 역할이 평가했다. 회사 운영자 인터뷰와 실제 접근 권한 조사는 수행하지 않았다.", "",
             f"독립 평가 3건(주제별 원안 {len(proposals)}개), 상호 반박 6건, 최종 투표 27표. "
             + " · ".join(f"{action} {counts[action]}개" for action in ("5회차 반영", "한계 명시", "반대", "팀 판단 필요")) + ".", ""]
    for voter in roles:
        lines.append(f"- **{roles[voter]}의 도입 조건**  {final[voter]['gate']}")
    if verification:
        revision, changed, owner_result = verification
        lines.extend(["", "### 머지 후 최신 코드 재검증", "",
                      f"토론의 근거를 고정한 뒤 제품 커밋이 `{revision}`로 바뀌었다. "
                      f"기존 합성 결과 {len(packet['observations'])}항목을 다시 실행했고, 결과가 달라진 항목은 "
                      + (", ".join(changed) if changed else "0개") + "다. 아래 원안·표결과 상황별 코드 상태는 토론 시작 시점 기준이다."])
        if owner_result:
            lines.extend(["", "**T2·L9 담당자와 알림**  최신 공지표는 기본 담당자에 더해 담당을 자청하거나 일정을 약속한 것으로 추출된 발언의 작성자를 "
                          "표에 표시한다. 완료 상태 역전과 예정일 전날에는 알림도 만든다. "
                          + owner_result + " 담당자 원문 검증과 수신권한 검사를 표와 스레드 알림 양쪽에 적용하는 것이 후속 제안이다. "
                          "이 결과는 표결 후 개발자가 수행한 로컬 검증이다."])
    lines.extend(["", "## 기존 결론에서 달라지는 조건", "", packet["previous"],
                  "", "이제 칸별 근거를 보여 줄 때에는 수신자가 그 근거와 요약을 볼 권리부터 확인해야 한다. "
                  "수집 실패와 합의 부재를 구분하고, 숫자·일정의 근거를 사람이 재확인하는 시간을 비용에 포함한다. "
                  "[기존 평가와 투표](2026-12-12-operator-review.md)", "", packet["limits"],
                  "", "## 상황별 현재 상태와 처리 방향", "",
                  "현재 상태는 이 커밋의 해당 경로에 한정한다. ‘대비책 없음’은 적힌 특정 통제를 찾지 못했다는 뜻이다. "
                  "위험도는 팀 경계를 넘는 공개나 잘못된 배포 판단의 영향을 기준으로 평가했다. "
                  "원안에 직접 연결된 표결만 처리 방향에 표시했다. 나머지 행은 개발팀의 검토 후보로 남긴다.", "",
                  "| 문제 유형 | 발생 가능한 상황 | 운영자에게 미치는 영향 | 현재 구현 상태 | 대비책 | 위험도 | 최종 처리 방향 |",
                  "|---|---|---|---|---|---|---|"])
    for case, r in packet["catalog"].items():
        topic = {"S": "수집 보안", "T": "팀 권한", "L": "의미 오판"}[case[0]]
        decision = " / ".join(f"{roles[k.split('_')[0]]} 원안 → {outcomes[k]}" for k in by_case[case])
        severity = {"S": "원자료·자격·저장본의 통제가 여러 업무에 영향을 준다",
                    "T": "요약을 전달한 뒤에는 원문 접근 차단만으로 회수하기 어렵다",
                    "L": "형식상 유효한 오독이 수정·배포 결정에 전파될 수 있다"}[case[0]]
        if case in ("S6", "S7"):
            severity = "검사 근거가 불완전해도 실행 가능한 수정 요청이 남을 수 있다"
        elif case == "L7":
            severity = "원글 재수집으로 복구할 수 있으나 누락 여부 확인에 시간이 든다"
        elif case == "L11":
            severity = "없는 출처 ID를 판정 전에 제외하는 기존 검사가 합성 자료에서 동작했다"
        if not decision:
            if case in {"S3", "S4", "S5", "T3", "T5", "T7"}:
                decision = "상용화 전 확인·통제 (기술 검토, 미표결)"
            elif case == "L11":
                decision = "회귀 검사 유지 (기술 검토, 미표결)"
            else:
                decision = "5회차 합성 검증 후보 (기술 검토, 미표결)"
        lines.append("| " + " | ".join(map(cell, [case + " " + topic, r["situation"], r["impact"],
                     r["status"] + " · " + r["finding"], r["control"], r["level"] + " · " + severity, decision])) + " |")
    lines.extend(["", "## 제품 함수의 로컬 재현 결과", "",
                  "원문과 권한 집합은 이 실험에서 만든 값이다. 공지 그림은 메모리에 생성했고 판독 응답을 지정했다. "
                  "채널 실패는 수집 함수에 오류를 주입했다. 공용 검수표는 전송 직전의 로컬 출력이다. "
                  "[재현 코드](../../tracky/debate_probes.py)", ""])
    for case, result in packet["observations"].items():
        lines.append(f"- **{case}** {result}")
    lines.extend(["", "## 제품팀에 인계할 변경 지점과 인수 테스트", "",
                  "아래는 수정 제안이다. 공통 판정, 수집·게시, 서버 인증과 운영 설정은 이번 작업에서 변경하지 않았다.", "",
                  "| 사례 | 영향받는 코드·운영 경로 | 통과시킬 테스트 |", "|---|---|---|"])
    for case, risk in packet["catalog"].items():
        lines.append(f"| {case} | {cell(risk['target'])} | {cell(risk['test'])} |")
    lines.extend(["", "## 운영 비용과 수치로 상쇄할 수 없는 조건", "", packet["costs"], "",
                  "접근 권한을 입증할 수 없거나 외부 모델 처리·저장 승인이 없으면 해당 자료의 전송과 공유를 보류한다. "
                  "기밀 유출과 잘못된 배포의 손실은 절감 분이나 호출료에 합산하지 않았다. "
                  "운영 파일럿에서는 작업 시간, 응답 대기 시간, 모델 호출료, 놓침·불필요한 수정 건수를 각각 기록한다.",
                  "", "## 1라운드 · 독립 평가"])
    for role, label in roles.items():
        lines.extend(["", f"### {label}", ""])
        for topic, name in topics.items():
            p = first[role][topic]
            lines.append(f"- **{name} · {p['case']}** {p['issue']} {p['impact']} "
                         f"**원안** {p['proposal']} **검증** {p['test']}")
    lines.extend(["", "## 2라운드 · 상호 반박"])
    for role in roles:
        for peer, response in second[role].items():
            lines.extend(["", f"### {roles[role]} → {roles[peer]}", ""])
            for k, label in {**topics, "tradeoff": "선택의 비용", "revision": "보완안"}.items():
                lines.append(f"- **{label}** {response[k]}")
    lines.extend(["", "## 3라운드 · 원안별 최종 판단", "",
                  "| 제안자·사례 | 원안 | 운영자 | 처음 보는 사람 | 대체재 | 처리 |", "|---|---|---|---|---|---|"])
    for key, p in proposals.items():
        votes = [final[v]["votes"][key] for v in roles]
        lines.append("| " + " | ".join(map(cell, [roles[key.split("_")[0]] + " · " + p["case"], p["proposal"],
                     *(v["action"] + " · " + v["reason"] for v in votes), outcomes[key]])) + " |")
    lines.extend(["", "### 반박을 거친 의견 변화", ""])
    for role in roles:
        lines.append(f"- **{roles[role]}** {final[role]['change']}")
    for chosen, title in [("5회차 반영", "해커톤에서 우선 구현할 합의안"), ("한계 명시", "현재 범위를 넘어서는 합의안"),
                          ("반대", "전원 반대한 원안"), ("팀 판단 필요", "끝까지 의견이 갈린 원안")]:
        lines.extend(["", "### " + title, ""])
        entries = [f"- {roles[k.split('_')[0]]} · {p['case']} · {p['proposal']}"
                   for k, p in proposals.items() if outcomes[k] == chosen]
        lines.extend(entries or ["해당 원안 0개."])
    lines.extend(["", "## 우선순위와 상용화 전 검증", ""])
    for role in roles:
        p = proposals[final[role]["priority"]]
        lines.append(f"- **{roles[role]}의 첫 과제** {p['case']} · {p['proposal']}")
    lines.extend(["", "해커톤에서는 합성 자료로 필수 출처 누락·값 불일치·공개 보류를 표에서 구분하고, "
                  "권한별 기대 출력과 수정 이력을 테스트할 수 있다. 실제 상용화 전에는 보안·운영 담당자가 "
                  "수집·모델 사용 목적, 회사 계정 기반 열람·철회, 백업을 포함한 보존·삭제, 사고 시 정정과 통지 절차를 "
                  "실제 테넌트에서 확인해야 한다. 같은 모델을 반복 호출해 얻은 다수결은 독립 정답으로 집계하지 않는다.",
                  "", "### 5회차 구현 순서 제안", "",
                  "아래 순서는 로컬 재현 결과를 기준으로 묶은 개발 제안이다. 원안별 세 역할의 표결은 위 표에 남겼다.", "",
                  "1. **공개 보류(T2·T6)**. 합성 내부·공용 채널에 같은 행을 보내는 미리보기를 만든다. "
                  "한 명이라도 권한이 불명확하면 출시 전 값, 원문 링크, 존재를 드러내는 제목이 모두 빠져야 한다.",
                  "2. **판정 보류(S7·L10)**. 필수 출처의 조회 실패를 해당 행에 연결한다. "
                  "성공했지만 합의가 없는 경우, 조회 실패, 재수집 성공을 서로 다른 테스트로 고정한다.",
                  "3. **값과 근거 대조(L1·L2·L9)**. 공지 가격·단위·상품을 독립 기준과 대조한다. "
                  "유효한 발언 ID에도 원문에 없는 777을 붙일 수 있는 사례에서 수정 요청을 보류한다.",
                  "4. **유효한 합의 확인(L3~L8)**. 승인자·적용 대상·정정 또는 취소 대상을 확인한다. "
                  "독립 출처의 상충은 보류하고, 명시적 정정만 이전 결정을 대체하는지 합성 자료로 검증한다.",
                  "5. **정정과 재검사(L9·S7)**. 오배정 중지, 원래 대상 복원, 표 정정, 재검사를 한 건에 연결한다. "
                  "원판정과 정정 사유를 보존하고 대기 시간과 실제 운영자 작업 시간을 따로 기록한다.",
                  "", "### 이번에 토론 모듈에 적용한 보호", "",
                  "자료 생성기는 합성 결과의 제한된 상태·숫자와 검토한 코드 요약만 모델 입력에 넣는다. "
                  "이전 보고서는 승인된 요약으로 참조한다. 자유 입력 시나리오 이름은 전송 전에 번호로 대체한다. "
                  "CLI 자식 프로세스가 상속하는 환경변수를 제한하고 원문 오류 대신 분류만 기록한다. "
                  "응답 형식·민감정보 패턴을 검증한 뒤 체크포인트·다음 라운드·보고서로 보낸다. "
                  "체크포인트의 HMAC은 변조 검사용이다. 동일 사용자 접근, 저장 암호화, 외부 서비스 자체의 보존 기간은 별도 통제다.",
                  "", "### 기존 도구와의 비교", "",
                  "Slack·Figma의 권한 범위는 원 자료에 접근할 주체를 제한한다. Tracky가 다른 목적지에 요약을 복사하면 "
                  "그 요약을 볼 수 있는 사람은 목적지 채널 구성원에 따라 달라진다. 게시 직전에 실제 수신 집합을 검증해야 한다. "
                  "외부 추론을 허용하지 않는 회사는 승인된 구조화 값과 로컬 이미지 비교·기존 체크리스트를 비교 기준으로 삼을 수 있다. "
                  "현재 공지 자동 판독을 그대로 유지하며 외부 전송을 끄는 제품 기능은 이번에 구현하지 않았다.",
                  "", "### 통제 설계 참고 문서", ""])
    lines.extend(f"- [{name}]({url})" for name, url in public_sources.items())
    return "\n".join(lines) + "\n"
