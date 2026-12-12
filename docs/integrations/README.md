# 팀의 Figma·Slack·Unity를 Tracky에 연결하기

게임 상점의 아이템 이미지를 바꾼다고 해볼게요. 디자이너가 Figma에 새 디자인을 승인 버전으로 등록하면 Tracky가 Slack에 검수표를 올립니다. 개발자가 Unity에서 상품을 수정해 저장하면, 팀은 **상점 목록과 상세 화면에 새 이미지가 각각 반영됐는지** 같은 Slack 글에서 확인합니다.

이 문서는 처음 도입하는 팀이 **어떤 파일과 채널을 연결하고, 각자 무엇을 준비하는지** 안내합니다. 아래 준비가 끝나면 관리자가 공용 서버를 켜고 첫 검수표를 확인합니다. [서버 설치와 첫 검수표 확인](../../deploy/README.md)

## 1. 처음 검사할 상품을 하나 정합니다

디자이너와 Unity 개발자가 **같은 상품**을 가리키는지 먼저 확인합니다. 관리자에게 전달할 값은 네 가지입니다.

| 준비할 값 | 어디에 쓰나요? |
| --- | --- |
| Figma 파일 링크와 페이지 이름 | 새 디자인이 승인됐는지 확인하고 그 버전에서 상품 이미지를 찾습니다. |
| 상품 ID와 릴리스 이름 | 상품 ID는 Unity에 등록된 상품 식별자이고, 릴리스는 이번 업데이트의 이름입니다. 이 두 값을 서버 설정과 Figma 승인 이름에 똑같이 써야 해당 상품의 디자인을 추적할 수 있습니다. |
| 검수표를 받을 Slack 채널 | 디자이너·개발자·운영자가 결과를 함께 볼 곳입니다. 관리자에게 채널 ID를 전달합니다. |
| 합의를 읽을 Slack 채널 | 가격·등급·일정을 정하는 채널입니다. 검수표를 받을 채널과 같은 곳을 써도 됩니다. |

관리자가 연결 설정에 쓸 **Figma 파일 키**는 파일 주소의 `/design/` 다음 부분입니다. Slack을 브라우저에서 열면 `app.slack.com/client/워크스페이스ID/채널ID` 형식의 주소에서 두 ID를 확인할 수 있습니다.

## 2. 디자이너가 Figma에서 검사할 이미지를 지정합니다

대상 페이지에서 상품 카드 이름을 `item:<상품 ID>`로 지정하고, 그 안에서 상점에 쓰는 이미지 레이어 하나를 `thumbnail`로 이름 붙입니다. Tracky는 이 레이어를 게임에 반영할 기준 이미지로 사용합니다.

서버가 준비되면 디자이너가 Figma 버전 기록에 **이름이 있는 새 버전**을 저장합니다. 이름 형식은 `검수 승인/<릴리스>/<상품 ID>/<페이지 이름>`입니다. 팀에서 ‘v3’이라고 부르는 새 디자인을 이 형식으로 등록하면 Tracky가 어느 상품을 검사할지 알 수 있습니다.

예를 들어 배포 가이드의 기본 상품은 달빛 모자(`moonlight-hat`)입니다. 이 상품을 `상점`이라는 Figma 페이지에 준비했다면 카드 이름은 `item:moonlight-hat`, 승인 버전 이름은 `검수 승인/2026-12-10-moonlight-hat/moonlight-hat/상점`입니다. 팀 상품을 연결할 때는 팀에서 정한 릴리스·상품 ID와 실제 페이지 이름을 넣습니다.

**등록 시점이 중요합니다.** 서버는 처음 연결했을 때의 최신 승인을 출발점으로 기억합니다. 관리자가 승인 조회를 확인한 뒤 등록한 **다음 승인**부터 Slack 검수가 시작됩니다.

## 3. 관리자가 Slack과 Figma 접근 권한을 준비합니다

Tracky 봇을 팀의 Slack 워크스페이스에 설치하고, 검수표를 올릴 채널과 합의를 읽을 채널에 초대합니다. Figma에서는 대상 디자인 파일을 열 수 있는 계정으로 읽기 토큰을 발급합니다. 토큰은 서버가 해당 계정의 권한으로 접속하는 데 쓰는 값입니다.

<details>
<summary>관리자가 설정할 토큰과 권한</summary>

| 서버 설정 | 필요한 권한과 용도 |
| --- | --- |
| `FIGMA_TOKEN` | 디자인 파일·버전 확인에 `file_metadata:read`, `file_content:read`, `file_versions:read`를 설정합니다. 댓글에서 일정이나 합의를 읽으려면 `file_comments:read`도 설정합니다. 요구사항 검수에서 Figma가 변경을 직접 통지하는 웹훅을 등록하려면 `webhooks:write`가 필요합니다. |
| `SLACK_BOT_TOKEN` | 봇이 검수표를 게시·수정하려면 `chat:write`가 필요합니다. 이력을 읽을 채널에 맞게 공개 채널은 `channels:history`, 비공개 채널은 `groups:history`를 부여합니다. 해당 토큰으로 필요한 채널의 글과 답글을 읽을 수 있는지 확인합니다. |
| `SLACK_APP_TOKEN` | 앱의 Socket Mode를 켜고 `connections:write` 권한이 있는 앱 수준 토큰을 준비합니다. 일정을 읽을 채널에 맞게 `message.channels` 또는 `message.groups` 이벤트를 구독합니다. |

이미지 검수표에 반영 일정을 연결할 때, 스레드 조회에 별도 계정이 필요하면 같은 워크스페이스의 `TRACKY_SLACK_HISTORY_TOKEN`을 지정할 수 있습니다. 가격·등급을 확인하는 서비스는 `SLACK_BOT_TOKEN`으로 답글을 읽습니다. [Figma 권한표](https://developers.figma.com/docs/rest-api/scopes/) · [Slack Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/) · [Slack 스레드 조회](https://docs.slack.dev/reference/methods/conversations.replies/)

</details>

## 4. 팀이 합의한 가격과 등급까지 확인하려면

예를 들어 상점 아이템의 가격이 공지에는 100, 게임에는 80이라고 적혀 있습니다. 담당자가 Slack에서 **80으로 확정**했다면 운영자가 공지를 고쳐야 합니다. 반대로 Figma 댓글에서 **공지의 100이 맞다**고 확정했다면 개발자가 게임 가격을 고쳐야 합니다. Tracky는 공지 이미지, 지정한 Slack 채널의 관련 대화·답글, Figma 댓글을 Unity 상품 정보와 대조해서 고칠 곳과 판단 근거를 보여줍니다. 현재 이 결과는 Slack의 **요구사항 검수표**에 표시되며, 디자인 이미지의 반영 결과는 **이미지 검수표**에서 확인합니다.

관리자는 공지 사이트 주소, 합의를 읽을 채널, 공지 담당자와 OpenAI 프로젝트 키를 준비합니다. 운영자는 상품 이름과 확정한 값을 지정한 채널이나 Figma 댓글에 남깁니다. Unity 개발자가 상품을 저장하면 게임에 등록된 이름·가격·등급도 서버로 전달됩니다.

<details>
<summary>공지 사이트와 OpenAI 설정</summary>

- `TRACKY_NOTICE_SITE`에는 공지 목록(`posts.json`)과 공지 이미지를 제공하는 사이트의 기본 주소를 지정합니다. 목록의 각 항목은 예제와 같은 형식으로 ID, 제목, 날짜, 이미지 경로를 제공합니다. [예제 공지 사이트 파일](https://github.com/yerin-lab/ensapia/tree/main/practice_site)
- `TRACKY_FIGMA_FILE`에는 댓글을 읽을 파일 키를, `TRACKY_NOTICE_CHANNEL`에는 결과를 올릴 채널 ID를 넣습니다. `TRACKY_NOTICE_SOURCES`에는 대화를 읽을 채널 ID를 쉼표로 구분해 넣습니다. 비우면 게시 채널의 대화를 읽습니다.
- `OPENAI_API_KEY`와 `OPENAI_MODEL`에는 팀 프로젝트의 키와 이미지 입력·구조화 출력을 지원하는 모델을 설정합니다. 공지 이미지는 이미지 입력으로, 상품과 관련된 Slack 대화와 Figma 댓글은 텍스트 입력으로 OpenAI에 전달됩니다.
- 다른 팀에 연결할 때는 `notice_owners.json`의 담당자와 `notice_agent.py`의 Slack 원문 링크용 워크스페이스 주소도 해당 팀에 맞춥니다. [담당자 설정](https://github.com/yerin-lab/ensapia/blob/main/notice_owners.json) · [요구사항 검수 코드](https://github.com/yerin-lab/ensapia/blob/main/notice_agent.py)

</details>

## 5. Unity 개발자가 저장본을 보낼 준비를 합니다

개발자는 상품을 수정하는 Unity 프로젝트를 엽니다. 이 저장소의 예제는 `unity-shop`입니다. 에셋을 저장하거나 **Tracky → 지금 내보내기**를 선택하면, 서버로 보낼 목록·상세 이미지와 상품 정보가 만들어집니다. 공용 서버가 준비되면 관리자가 전달한 **서버 주소와 업로드 토큰**을 개발 PC에 한 번 입력합니다. [개발 PC 연결과 첫 검수 확인](../../deploy/README.md#unity-개발-pc-연결) · [예제 Unity 에디터 버전](https://github.com/yerin-lab/ensapia/blob/main/unity-shop/ProjectSettings/ProjectVersion.txt)

<details>
<summary>개발자가 별도 테스트 환경에서 연동을 점검할 때</summary>

아래는 저장소 루트에서 연동을 직접 점검하는 명령입니다. 운영 채널과 구분되는 테스트 채널을 사용합니다. `review_server.py`와 `tracky_evidence.py`에는 실행할 터미널의 환경변수로 토큰을 전달합니다. `notice_agent.py`는 저장소 루트의 `.env`도 읽습니다.

```sh
python -m pip install -r requirements.txt
python review_server.py --figma-file "$TRACKY_FIGMA_FILE" --unity-project unity-shop \
  --slack-channel "$TRACKY_NOTICE_CHANNEL" --post-to-slack
```

로컬 검수 화면(`http://127.0.0.1:8080/review`)에서 승인을 확인합니다. 위 명령은 대상 채널에 실제로 게시합니다. 요구사항 판정만 미리 보려면 `python notice_agent.py unity-shop --dry-run`을 실행합니다. 이 명령은 결과를 터미널에 출력하며 OpenAI를 호출할 수 있습니다.

이미 게시한 **테스트용 이미지 검수표**의 일정 수집을 따로 점검할 수도 있습니다. 이때 `.integration/tracky.json`에는 기존 검사·게시 DB 경로와 메시지 ID(`message_ts`)가 필요합니다. `python tracky_evidence.py .integration/tracky.json --once`는 근거를 읽어 저장하고, `--replay`는 저장한 근거를 다시 보여줍니다. 팀 서버에서는 새 검수표가 게시되면 서버가 그 메시지를 자동으로 추적합니다.

</details>
