"""토론에 전달할 샘플 검수표와 비교 근거. 서비스 클라이언트는 실행하지 않는다."""

import shutil
import tempfile
from collections import Counter
from pathlib import Path

import notice_agent
from tracky.feature_review import inspect_feature
from tracky.review_inspection import inspect_release, mock_dir, read_sample
from tracky.review_ui import status_labels
from tracky.slack_publisher import message_content
from tracky.tracky_agreement import classify, conclusion
from unity_transfer import slots


sources = {
    "Playwright": ("웹 화면을 기준 스냅샷과 비교한다. 같은 실행 환경에서 기준 이미지를 관리해야 한다.",
                   "https://playwright.dev/docs/test-snapshots"),
    "Chromatic": ("빌드 상태 변경을 지정한 Slack 채널에 알릴 수 있다.",
                  "https://www.chromatic.com/docs/slack/"),
    "Figma Plugin API": ("exportAsync로 지정한 노드를 PNG 등으로 내보낼 수 있다.",
                         "https://developers.figma.com/docs/plugins/api/properties/nodes-exportasync/"),
    "Unity Test Framework": ("Edit Mode와 Play Mode 테스트를 작성해 실행할 수 있다.",
                             "https://docs.unity3d.com/Packages/com.unity.test-framework@1.4/manual/index.html"),
    "Slack Workflow Builder": ("트리거와 단계로 워크플로를 만들고 메시지 전달과 양식 수집을 자동화할 수 있다.",
                               "https://slack.com/help/articles/360035692513-Guide-to-Slack-Workflow-Builder"),
}


def cell_text(cell):
    if "text" in cell:
        return cell["text"]
    return "".join(cell_text(child) for child in cell.get("elements", []))


def visible_table(message):
    rows = next(block["rows"] for block in message["blocks"] if block["type"] == "table")
    return "\n".join(" | ".join(cell_text(c).replace("\n", " / ") for c in row) for row in rows)


def hat_table(run):
    change = run.change
    rows = [run.surfaces[r["slot"]] | r for r in run.results]
    approved = change["evidence"]
    report = dict(change, checked_at=run.checked_at, rows=rows, total=len(rows),
                  counts=Counter(r["status"] for r in rows),
                  approved=dict(label=approved["figma_version_label"], url=approved["figma_url"]))
    return visible_table(message_content(report, "debate-sample", legacy=True))


def overlay_example(run, folder):
    change = run.change
    box = [28, 50, 92, 120]
    target = {"part": "장식", "regions": {"기본": box}}
    observation = dict(item=change["item"]["id"], slot="shop-list", part="장식", visible=True,
                       phase="기본", box=box, path="uncovered.svg")
    surface = run.surfaces["shop-list"]
    obscured = dict(observation, visible=False, obstruction="하트 아이콘", path=surface["observed_path"])
    initial = next(row for row in run.results if row["slot"] == "shop-list")

    def recheck(*more):
        sample = dict(surface, observations=[obscured, *more])
        row, _ = inspect_feature(change, "shop-list", sample, target, folder, initial)
        return status_labels[row["status"]]

    shutil.copyfile(folder / change["approved_path"], folder / "uncovered.svg")
    hidden = recheck()
    other_slot = recheck(dict(observation, slot="shop-detail"))
    new = recheck(observation)
    shutil.copyfile(folder / change["previous_path"], folder / "uncovered.svg")
    old = recheck(observation)
    return (f"목록 전체 그림의 최초 판정은 {status_labels[initial['status']]}이다. "
            f"변경 장식이 하트에 가렸다는 관측을 적용하면 {hidden}, 상세의 새 그림을 추가해도 목록은 {other_slot}. "
            f"목록에서 가림을 없앤 자료를 받으면 새 그림은 {new}, 옛 그림은 {old}.")


def price_example(stamp):
    notice = {"title": "[뽑기] 달빛 밤 뽑기", "image_url": "https://notice.example/sample", "period": "",
              "items": [{"name": "하늘 안경", "rarity": "노멀", "price": 100}]}
    game = {"하늘안경": {"name": "하늘 안경", "rarity": "노멀", "price": 80}}
    # Exercise the live formatter without reading the team's Slack member mapping.
    owners = {"default": {"label": "뽑기", "owner": "게임 담당"}, "locations": {}, "notice_owner": "공지 담당"}
    lines = []
    for label, decisions in [
        ("별도 합의 없음", {}),
        ("Slack에서 80해피로 확정", {("하늘안경", "price"): {"value": "80", "url": "https://slack.example/80"}}),
    ]:
        rows = notice_agent.plan([notice], game, decisions, owners)
        lines.append(label + "\n" + visible_table(notice_agent.message(rows, [notice], stamp, "sample", stamp)))
    return "\n\n".join(lines)


def schedule_example(folder):
    settings = {"owners": {"shop-detail": {"slack": "sample-owner"}}}
    first = dict(id="1", parent="", author="sample-owner", name="담당자", at="10:00",
                 text="상세는 이번 배포로 확정합니다.", url="https://slack.example/1")
    second = dict(first, id="2", parent="1", at="10:30", text="정정합니다. 상세는 다음 배포입니다.")
    before = classify("slack", first, settings, [])
    after = before + classify("slack", second, settings, before)
    run = inspect_release(directory=folder)
    row = next(r for r in run.results if r["slot"] == "shop-detail")
    return (f"별도 사례 · 상세에 옛 그림을 둔 채 담당자 답글이 들어왔다. "
            f"10:00 ‘{conclusion(before)}’ → 10:30 ‘{conclusion(after)}’. "
            f"같은 상세 이미지의 판정은 {status_labels[row['status']]} ({row['reason']}).")


def collect_examples():
    with tempfile.TemporaryDirectory() as directory:
        folder = shutil.copytree(mock_dir, Path(directory) / "mock", ignore=shutil.ignore_patterns("approved-cache"))
        change = read_sample("change.json", folder)
        surfaces = {s["slot"]: s for s in read_sample("surfaces.json", folder)["surfaces"]}
        for slot, version in [("shop-list", "previous_path"), ("shop-detail", "approved_path")]:
            shutil.copyfile(folder / change[version], folder / surfaces[slot]["observed_path"])
        run = inspect_release(directory=folder)
        examples = {"달빛 모자": change["change_summary"] + "\n" + hat_table(run),
                    "가림": overlay_example(run, folder), "하늘 안경": price_example(run.checked_at)}
        shutil.copyfile(folder / change["previous_path"], folder / surfaces["shop-detail"]["observed_path"])
        examples["일정"] = schedule_example(folder)
        return examples


def research_notes():
    # 표의 대응책을 원문에서 읽어 코드와 별도의 8유형 목록이 낡는 것을 피한다.
    limits = Path(__file__).resolve().parents[1] / "docs" / "project" / "LIMITS.md"
    section = limits.read_text(encoding="utf-8").split("### ①~⑧", 1)[1]
    types = [s.strip("| ") for s in section.splitlines() if s.startswith(tuple("| " + n for n in "①②③④⑤⑥⑦⑧"))]
    if len(types) != 8:
        raise ValueError("LIMITS.md 9절에서 여덟 유형의 대비책을 확인하세요.")
    return {
        "코드 확인": (f"현재 README는 이미지 표와 공지 표를 구분한다. SCOPE·PLAN·AGENTS의 초기 상태표 이후 "
                    f"review_inspection.inspect_release는 "
                    f"필수 상점 두 곳과 surfaces.json의 추가 위치를 순회한다. feature_review는 관측 입력이 있을 때 "
                    f"부위 재검사를 수행한다. unity_transfer.pack의 이미지 입력은 {', '.join(slots)}이며 "
                    "상품명·등급·가격도 조건부로 보낸다. Slack 표는 전송 전 조립 함수까지 이 실행에서 확인했다."),
        "인계 기록": ("HANDOFF.md에는 연습용 Unity 두 위치와 Figma 승인본의 결과를 실제 Slack에 올린 기록이 있다. "
                    "실제 공지 변화와 샘플 위치 판정은 별개다. 이번 토론에서는 실서비스와 연동하지 않았다."),
        "샘플의 전제": ("네 위치는 mock SVG, 가림·좌표는 사람이 지정한 입력, 가격 사례는 추출이 끝난 "
                      "가상 합의값을 plan에 주입한 결과다. 일정은 별도 합성 답글을 classify와 conclusion으로 처리했다. "
                      "Slack 표는 로컬에서 생성한 텍스트 셀이다. 실제 링크 접근·클라이언트 렌더링은 미검증이다."),
        "여덟 오판 원인 · 자동 대응 · 사람이 준비할 근거": "\n".join(types),
        "미측정": ("독립 사람 라벨에 따른 놓침률·헛걸음률, 운영팀 작업 시간·도입 의사·기업 지불 의향은 미측정이다. "
                 "샘플이 맞았다는 사실로 완료 화면의 생략이나 가격 합의 추출의 정확도를 단정할 수 없다."),
        "사내 체크리스트 비교 가정": ("배포·위치·담당자·최신 합의 링크를 이미 기록하는 팀을 비교 대상으로 삼는다. "
                                "그 팀의 실제 운영 방식과 조합 비용은 확인하지 않았다."),
    }
