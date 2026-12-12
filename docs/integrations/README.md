# 연습용 상점에 실제 계정 연결하기

명령은 저장소 루트에서 실행합니다. 로컬 그림 비교에 필요한 패키지는 `python -m pip install -r requirements.txt`로 설치합니다. 자동 테스트까지 실행하려면 같은 환경에 `pytest`를 설치한 뒤 `python -m pytest -q`를 실행합니다.

## 1. 입력 계정과 상품 준비

- **Figma**에서 디자인 파일을 읽을 수 있는 계정으로 개인용 액세스 토큰을 발급합니다. 승인 감시에는 `file_metadata:read`, `file_content:read`, `file_versions:read`가 필요하고, 일정·공지 검사에서 댓글을 읽을 때는 `file_comments:read`도 필요합니다. 파일을 편집할 수 있는 팀원이 페이지에 `item:moonlight-hat` 카드와 그 안에 `thumbnail` 레이어를 하나씩 둡니다. 승인 버전 이름은 `검수 승인/2026-12-10-moonlight-hat/moonlight-hat/<페이지 이름>`으로 저장합니다. 이름 끝의 페이지는 해당 버전 안에 있어야 합니다. [Figma 권한표](https://developers.figma.com/docs/rest-api/scopes/)
- **Slack**에서는 워크스페이스에 앱을 설치하고 봇을 원본 채널과 게시 채널에 초대합니다. 표 게시에는 `chat:write`, 채널 이력 조회에는 공개 채널의 `channels:history` 또는 비공개 채널의 `groups:history`를 부여합니다. 봇이 실제 원본 스레드까지 읽을 수 있는지 확인합니다.
- **Unity**에서는 [연습용 상점](../../unity-shop/)을 프로젝트에 지정된 에디터 버전으로 엽니다. 상품 에셋을 저장하거나 **Tracky → 지금 내보내기**를 누릅니다. `unity-shop/Exports/shop/manifest.json`의 상품명·등급·가격과 대상의 목록·상세 이미지 파일이 입력입니다. [에디터 버전](../../unity-shop/ProjectSettings/ProjectVersion.txt)
- **OpenAI**에서는 Responses API 요청 권한이 있는 프로젝트 키와 이미지 입력·구조화된 출력을 지원하는 이용 가능 모델을 준비합니다. 공지 그림은 이미지 입력으로, 해당 상품을 언급한 지정 채널의 글·답글과 Figma 댓글은 텍스트 입력으로 전송됩니다. [Responses API](https://platform.openai.com/docs/api-reference/responses/create)

`review_server.py`와 `tracky_evidence.py`는 프로세스 환경에서 설정을 읽습니다. 실행할 터미널에 변수를 전달하세요. 아래는 Bash에서 값이 명령 이력에 남지 않게 입력하는 예입니다. 별도 터미널을 쓸 때는 그 터미널에도 필요한 변수를 설정합니다.

```bash
read -rsp 'Figma 토큰: ' FIGMA_TOKEN && echo
read -rsp 'Slack 봇 토큰: ' SLACK_BOT_TOKEN && echo
read -rsp 'OpenAI 프로젝트 키: ' OPENAI_API_KEY && echo
read -rp 'Figma 파일 키: ' TRACKY_FIGMA_FILE
read -rp '게시할 Slack 채널 ID: ' TRACKY_NOTICE_CHANNEL
read -rp '합의를 읽을 채널 ID들 (쉼표 구분): ' TRACKY_NOTICE_SOURCES
read -rp 'OpenAI 모델명: ' OPENAI_MODEL
export FIGMA_TOKEN SLACK_BOT_TOKEN OPENAI_API_KEY OPENAI_MODEL
export TRACKY_FIGMA_FILE TRACKY_NOTICE_CHANNEL TRACKY_NOTICE_SOURCES
```

`notice_agent.py`, `unity_transfer.py`, `deployed_review.py`는 저장소 루트의 로컬 `.env`도 읽습니다. 이미 설정된 프로세스 환경값이 우선합니다. 서버 환경변수의 예와 인증·상태 이전 절차는 배포 문서에 있습니다. [환경변수 예제](../../.env.example) · [배포 안내](../../deploy/README.md)

## 2. 이미지 표 게시와 재검사

```sh
python review_server.py --figma-file "$TRACKY_FIGMA_FILE" --unity-project unity-shop \
  --slack-channel "$TRACKY_NOTICE_CHANNEL" --post-to-slack
```

`http://127.0.0.1:8080/review`에서 최근 승인과 연결 상태를 봅니다. 최초 승인은 비교 기준을 세웁니다. 새 승인 버전을 저장하거나 Unity에서 다른 저장본을 내보낸 뒤 Slack 표의 관측 근거와 판정 이유를 확인합니다. `/integration/slack`에서 게시 준비 여부(`ready`), 처리 순번(`sequence`), 원본 링크(`permalink`)를 확인할 수 있습니다. 재검사 뒤에는 같은 링크를 열어 결과를 비교합니다.

팀 서버에 업로드할 때는 Unity PC의 `unity-shop/UserSettings/.env`에 `TRACKY_PUBLIC_URL`과 `TRACKY_UPLOAD_TOKEN`을 설정합니다. 서버가 Unity 저장본을 받아 검사했는지는 운영자의 `./deploy/tracky-status`에서 확인합니다. CLI 업로더는 저장소 루트의 업로더 환경에서 `python unity_transfer.py unity-shop --once`로 실행합니다.

## 3. 기존 이미지 표에 합의 일정 연결

먼저 게시가 끝난 검수표의 Slack 메시지 시각 식별자와 로컬 게시 영수증·검사 DB를 준비합니다. 설정 파일 `.integration/tracky.json`의 경로는 그 파일 기준입니다. 아래 큰따옴표 안의 설명을 자신의 설정값으로 바꿉니다.

```json
{
  "team": "워크스페이스 ID",
  "tables": [{
    "channel": "게시 채널 ID",
    "message_ts": "기존 메시지의 ts 문자열",
    "publisher_db": "기존 게시 영수증 DB 파일명",
    "file": "Figma 파일 키",
    "release": "2026-12-10-moonlight-hat",
    "item": "moonlight-hat",
    "figma_roots": ["일정을 합의한 원댓글 ID"],
    "sources": {"원본 채널 ID": "private"},
    "owners": {
      "shop-list": {"slack": "목록 담당자 ID"},
      "shop-detail": {"slack": "상세 담당자 ID", "figma": "상세 담당자 Figma ID"}
    }
  }]
}
```

공개 원본 채널은 `public`으로 지정합니다. 다른 채널 계정으로 스레드를 읽어야 하면 동일 워크스페이스의 권한 있는 `TRACKY_SLACK_HISTORY_TOKEN`을 일정 수집기에 설정합니다. `--once`는 수집 결과를 DB에 저장하고 읽기 실패를 출력하며, `--replay`는 저장된 근거를 로컬에서 시간순으로 보여줍니다.

```sh
python tracky_evidence.py .integration/tracky.json --once
python tracky_evidence.py .integration/tracky.json --replay
```

실시간 갱신에는 Socket Mode를 켜고 앱 수준 토큰 `SLACK_APP_TOKEN`에 `connections:write`를 부여합니다. 입력 채널 종류에 맞게 `message.channels`, `message.groups` 이벤트를 구독한 뒤 `python tracky_evidence.py .integration/tracky.json --apply`를 실행합니다. 같은 표의 일정 줄과 원문 근거를 확인합니다. 조회 실패는 ‘합의 확인 불가’, 조회했지만 확인된 일정이 없으면 ‘일정 미확정’입니다. [Slack Socket Mode](https://docs.slack.dev/tools/bolt-python/concepts/socket-mode/)

이미 게시한 이미지 표를 다른 실행기에서 이어받을 때는 원래 샘플 경로와 상태 디렉터리를 함께 지정합니다. 같은 표를 쓰던 실행기를 중지하고, 재시작 명령에 `--samples "$ORIGINAL_SAMPLES" --state-dir "$ORIGINAL_STATE" --resume-message "$MESSAGE_TS"`를 추가합니다. 게시 영수증과 채널·메시지가 일치해야 이어 쓸 수 있습니다. 별도 글로 온 일정 정정은 원문과 연결을 확인한 뒤 설정의 `correction_parents`에 등록합니다.

## 4. 공지표 확인과 게시

기본 입력은 연습용 공지 사이트의 `posts.json`과 공지 그림입니다. 다른 사이트를 쓰면 `TRACKY_NOTICE_SITE`에 같은 형식의 사이트 주소를 지정합니다. 출처 채널 목록 `TRACKY_NOTICE_SOURCES`가 비어 있으면 게시 채널의 대화를 읽습니다. 공지 검사기는 `SLACK_BOT_TOKEN`으로 채널·답글을 조회하므로 실제 스레드 읽기 권한을 확인합니다.

```sh
python notice_agent.py unity-shop --dry-run
```

터미널에서 상태별 건수와 상품별 위치·판정·이유, 수집 오류를 확인합니다. OpenAI가 읽은 공지 값과 확정 합의는 Unity 상품 목록과 비교하는 입력입니다. 같은 모델·질문·입력에 저장된 응답이 있으면 재사용하므로, 실호출 촬영에서는 새 입력에 대한 API 사용 기록과 그 입력의 검사 결과를 함께 확인할 수 있습니다.

Slack 게시까지 실행하려면 `python notice_agent.py unity-shop`을 사용합니다. 내용이 달라진 뒤 다시 실행해 같은 공지표가 갱신되는지 봅니다. 이미지 검수표와 공지표는 각각의 메시지와 이력을 가집니다. 다른 팀에 적용할 때는 공지 담당자 매핑과 Slack 원문 링크에 사용하는 워크스페이스 주소도 확인하세요. [공지 담당자 매핑](../../notice_owners.json) · [공지 수집과 게시 코드](../../notice_agent.py)
