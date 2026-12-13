# Tracky | 게임 상점 아이템 변경 검수

**Tracky**는 외부 직접 접속형 웹서비스가 아닌 Slack/Figma 연동 에이전트입니다. 아이템을 수정한 뒤 상점과 공지에 변경 사항이 제대로 반영됐는지 확인합니다. 이전 이미지가 남아 있거나 가격·등급이 팀에서 확정한 내용과 다르면 Slack을 통해 운영팀에 알려 줍니다.

같은 아이템의 가격이 게임에서는 80해피, 공지에서는 100해피라면 어느 쪽을 고쳐야 할까요? 팀이 Slack에서 80해피로 확정했다면 Tracky는 검수표에 **공지를 고쳐야 하는 이유**를 표시합니다. 담당자는 같은 행에서 공지 원문, 게임 설정, 가격을 확정한 대화를 열어 볼 수 있습니다.

[샘플 실행](#샘플-데이터로-실행하기) · [시연 보기](#시연-영상으로-따라가는-상품-검수) · [팀 연동](#팀에서-tracky-사용하기) · [필수 환경변수](#필수-환경변수와-설정-예시) · [`.env.example`](.env.example)

<details>
<summary>변경 알림만으로는 무엇을 확인하기 어려울까요?</summary>

현직자 인터뷰에서 한 개발자는 Figma 파일이나 서버 API의 변경 알림을 받아도 “정확히 무엇이 바뀌었는지는 직접 비교해서 확인해야 해요”라고 말했습니다. 아이템 이미지가 목록에서만 바뀌거나 시안을 공유한 뒤 팀이 대화에서 가격을 다시 정하면, 검수자는 여러 화면과 대화 기록을 오가며 최종 결정을 찾아야 합니다.

Tracky는 뽑기 목록과 상세 화면의 이미지를 Figma 승인본과 각각 비교합니다. 가격과 등급은 공지와 게임 설정을 대조하고, Slack 대화나 Figma 댓글에서 팀이 값을 새로 확정했다면 그 결정을 기준으로 삼습니다.

</details>

## 샘플 데이터로 실행하기

**Python 3.11과 브라우저**로 내 컴퓨터에서 이미지 검수를 체험할 수 있습니다. Slack·Figma 계정, API 키, `.env` 파일, Unity 설치는 필요하지 않습니다. 샘플을 실행해도 Slack에 메시지가 전송되지 않습니다.

저장소를 내려받고 `requirements.txt`가 있는 최상위 폴더에서 터미널을 엽니다. macOS와 Linux에서는 다음 명령을 순서대로 실행합니다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python mock/fixture.py reset
.venv/bin/python review_server.py
```

Windows PowerShell에서는 첫 줄을 `py -3.11 -m venv .venv`로 실행하고, 이후 명령의 `.venv/bin/python`을 `.\.venv\Scripts\python.exe`로 바꿉니다.

1. **첫 검사를 확인합니다.** 터미널을 켜 둔 채 브라우저에서 [http://127.0.0.1:8080/review](http://127.0.0.1:8080/review)를 엽니다. 상점 목록·상세·공지·배너 중 상세만 승인본과 일치해 **1 / 4**가 표시됩니다.
2. **목록 이미지를 교체합니다.** 같은 폴더에서 두 번째 터미널을 열고 `.venv/bin/python mock/fixture.py replace`를 실행합니다. 브라우저에서 **재검사**를 누르면 목록의 별이 초승달로 바뀌고 **2 / 4**가 표시됩니다.
3. **샘플을 되돌리고 종료합니다.** 두 번째 터미널에서 `.venv/bin/python mock/fixture.py reset`을 실행하고 **재검사**를 누르면 다시 **1 / 4**가 됩니다. 첫 번째 터미널에서 `Ctrl+C`로 서버를 종료합니다.

공지에는 별과 초승달이 함께 남아 **부분 반영**, 배너에는 승인본과 다른 색이 있어 **확인 필요**로 표시됩니다. [샘플 파일과 위치별 판정 기준](mock/README.md)

## 시연 영상으로 따라가는 상품 검수

디자이너가 시안을 승인하면 검수가 시작됩니다. 개발자가 이미지를 교체하고 운영자가 가격과 일정을 확정할 때마다 Slack 검수표가 어떻게 바뀌는지 살펴봅니다. 시연에는 연습용 Unity 프로젝트와 공지를 사용했습니다.

### 1. Figma에서 시안을 승인하면 Slack에 이미지 검수표가 올라옵니다

디자이너가 Figma의 ‘버전 내역에 추가’에서 새 검수 승인 버전을 저장합니다. Tracky는 승인한 이미지가 게임의 뽑기 목록과 상세 화면에 각각 반영됐는지 확인해 Slack에 결과를 올립니다.

영상의 첫 검수 대상은 ‘달빛 모자’라는 아이템입니다. Figma 승인본은 v2인데 서버가 받은 Unity 저장본에는 두 곳 모두 v3 이미지가 남아 있어 **미반영**으로 표시됩니다.

![Figma에서 달빛 모자 v2를 승인한 뒤 Slack에 올라온 미반영 두 건과 v3 승인 및 Unity 수정 후 두 곳 모두 반영 완료로 바뀐 검수표](tracky-demo-images/00-figma-trigger.png)

### 2. 개발자가 Unity에서 이미지를 교체하면 Tracky가 다시 검사합니다

디자이너가 주황색 모자 시안(v3)을 새로 승인합니다. 개발자가 Unity에서 목록과 상세 이미지(`List Thumbnail`, `Detail Thumbnail`)를 모두 `moonlight-hat-v3`로 바꾸고 저장하면, Tracky가 두 곳을 다시 검사합니다. 같은 Slack 검수표에서 반영 완료 건수가 **0/2에서 2/2로** 바뀝니다.

![Unity에서 달빛 모자의 목록·상세 썸네일을 v2에서 v3로 교체하기 전후의 설정과 뽑기 화면](tracky-demo-images/00-unity-thumbnail.png)

### 3. Slack에서 가격을 확정하면 공지와 게임 중 어디를 고칠지 알려 줍니다

하늘 안경의 공지 가격은 **100해피**, Unity에 설정된 가격은 **80해피**입니다. 담당자가 Slack에서 80해피로 확정하고 공지를 고치겠다고 답합니다. 검수표의 ‘이유’ 칸에는 두 가격과 함께 **공지를 고쳐야 합니다**라는 안내가 표시됩니다.

![하늘 안경의 공지 가격 100해피와 Slack에서 확정한 80해피를 비교해 공지 수정을 요청하는 검수표](tracky-demo-images/01-glasses-price.png)

### 4. Slack에서 수정 일정을 변경하면 검수표의 예정일도 바뀝니다

담당자가 내일까지 공지를 수정하겠다고 하자 Tracky가 검수표 스레드에 **12월 14일** 반영 예정이라고 알립니다. 담당자가 Slack에서 일정을 ‘내일모레’로 정정하면 하늘 안경 행의 날짜도 **12월 15일(D-2)로** 바뀝니다.

![12월 14일 반영 예정 알림, 내일모레로 정정한 Slack 대화, 12월 15일로 갱신된 하늘 안경 행](tracky-demo-images/03-schedule.png)

### 5. Figma 댓글에서 담당자가 정해지면 검수표에 이름과 댓글 링크가 표시됩니다

Figma 댓글에서 팀은 복숭아 가방의 등급을 공지대로 **슈퍼레어**로 확정합니다. 백승훈 님이 내일까지 반영하겠다고 답하자 검수표의 담당자가 차예린 님에서 백승훈 님으로 바뀌고, ‘근거’ 칸에 **일정**과 **합의** 링크가 추가됩니다.

검수표에서 복숭아 가방은 댓글 전후 모두 **반영 완료**입니다. Unity 저장본의 등급과 가격이 이미 공지와 같은 슈퍼레어, 200해피이기 때문입니다.

![복숭아 가방의 반영 완료 상태는 그대로이고 Figma 댓글 이후 담당자가 바뀌며 일정과 합의 링크가 추가된 Slack 행](tracky-demo-images/02-bag-agreement.png)

### 6. 검수표에서 남은 작업을 찾고 공지 원문과 게임 설정을 열어 봅니다

마지막 검수표에는 상품 6개의 가격·등급 검수 결과와 달빛 모자의 목록·상세 이미지 검수 결과가 함께 표시됩니다. **총 8건 중 7건이 반영 완료**입니다. 남은 작업은 하늘 안경 공지 가격을 100해피에서 80해피로 고치는 일입니다.

![상품 6개와 달빛 모자의 목록·상세 이미지 2곳 중 하늘 안경 공지 한 건만 수정 필요로 남은 Slack 검수표](tracky-demo-images/05-slack-result.png)

하늘 안경 행에서 ‘공지’를 열면 원문에 적힌 **100해피**를, ‘에셋’을 열면 [Unity 상품 파일](unity-shop/Assets/Items/sky-glasses/sky-glasses.asset)의 `price: 80`을 확인할 수 있습니다. ‘합의’ 링크는 80해피로 확정한 Slack 대화로 연결됩니다.

![검수표의 근거 링크로 연 하늘 안경 공지의 100해피와 Unity 에셋의 가격 80](tracky-demo-images/06-price-evidence.png)

## Figma 승인부터 Slack 검수표 갱신까지

```mermaid
---
config:
  flowchart:
    padding: 25
    minNodeWidth: 130
    nodeSpacing: 50
    rankSpacing: 60
---
flowchart TD
    F["Figma 새 검수<br/>승인 버전"] --> I["목록·상세 이미지를<br/>승인본과 비교"]
    U["Unity 상품 저장본"] --> I
    I --> S["Slack 이미지<br/>검수표"]
    U --> R["가격·등급·담당자·<br/>일정 확인"]
    N["게임 공지"] --> R
    A["Slack 대화와<br/>Figma 댓글"] --> R
    S -->|"최근 이미지 판정"| T["Slack 요구사항<br/>검수표"]
    R --> T
```

Slack에는 두 개의 글이 올라옵니다. [이미지 검수표](tracky_evidence.py)는 승인한 상품의 목록과 상세를 각각 검사한 결과를 보여 줍니다. [요구사항 검수표](notice_agent.py)는 공지와 게임 설정, 팀이 합의한 내용을 대조하고 같은 채널의 최신 이미지 검수 결과도 함께 보여 줍니다. 요구사항 검수표의 ‘이미지 표’ 링크로 해당 이미지 검수표를 열 수 있습니다.

서버는 처음 기동할 때 최신 Figma 승인을 시작 기준으로 저장하고, 이후 기본 60초 간격으로 새 승인을 확인합니다. 승인 시 같은 상품·릴리스의 봇 검수표가 있으면 그 글을 갱신하고, 처음이거나 이전 글이 삭제됐으면 새 글을 게시합니다. Unity 저장본이 이미 있으면 바로 비교하고, 아직 없으면 **Unity 저장본 대기**를 표시합니다. 다음 저장본이 도착하면 같은 글에서 결과를 볼 수 있습니다. [운영 서버의 승인 감시와 첫 게시](deploy/README.md)

## 팀에서 Tracky 사용하기

**검수는 팀 공용 서버 한 곳에서 실행합니다.** 팀원은 평소처럼 Figma와 Unity에서 작업하고 Slack에서 결과를 확인합니다.

1. **검수할 상품과 채널을 정합니다.** Figma 파일, Unity 상품 ID, 릴리스 이름, 결과를 받을 Slack 채널을 준비합니다. [팀 도구 연결과 권한 설정](docs/integrations/README.md)
2. **관리자가 공용 서버를 시작합니다.** [서버 설치 안내](deploy/README.md)에 따라 Linux 서버에 프로그램을 설치하고 `tracky.json`에 상품과 채널을 지정합니다. [필수 환경변수](#필수-환경변수와-설정-예시)를 입력하고 서비스를 등록한 뒤 `sudo systemctl enable --now tracky`로 실행합니다.
3. **Unity 개발자가 첫 저장본을 보냅니다.** [개발 PC 연결](deploy/README.md#unity-개발-pc-연결)을 마치고 Unity에서 **Tracky → 지금 내보내기**를 선택합니다.
4. **디자이너가 새 버전을 승인합니다.** 서버가 기존 승인 이력을 읽은 뒤 Figma에 `검수 승인/<릴리스>/<상품 ID>/<페이지 이름>` 형식으로 새 버전을 저장합니다. [첫 검수표 확인](deploy/README.md#첫-검수표-확인)에 따라 Slack에서 목록과 상세의 결과를 확인합니다.
5. **가격과 등급 검수를 추가합니다.** 이 기능을 쓰려면 관리자가 [요구사항 검수표 게시와 자동 갱신](deploy/README.md#공지와-팀-대화를-바탕으로-가격등급-확인)을 설정합니다. 이후 기획·운영 담당자는 Slack 대화나 Figma 댓글에서 가격·등급·반영 일정을 확정하고 검수표에서 수정할 곳과 근거를 확인합니다.

## 필수 환경변수와 설정 예시

**로컬 샘플에는 필수 환경변수가 없습니다.** 팀 서버를 설정할 때는 [환경변수 예시 파일](.env.example)을 참고해 `/etc/tracky/tracky.env`에 `이름=값` 형식으로 한 줄씩 입력합니다. 예시 파일의 토큰과 비밀번호는 비어 있습니다. 필요한 변수 앞의 `#`을 지우고 값을 채웁니다. 실제 키와 비밀번호는 저장소에 올리지 않습니다.

### 이미지 검수 결과를 Slack에 게시할 때

| 필수 환경변수 | 입력할 값과 용도 |
| --- | --- |
| `FIGMA_TOKEN` | 승인 버전과 디자인 이미지를 읽을 Figma 토큰 |
| `SLACK_BOT_TOKEN` | 검수표를 게시하고 갱신할 Slack 봇 토큰 |
| `SLACK_APP_TOKEN` | Slack Socket Mode로 새 메시지를 받을 앱 수준 토큰 |
| `TRACKY_PUBLIC_URL` | `https://tracky.example.com`처럼 경로를 뺀 팀 서버의 HTTPS 주소 |
| `TRACKY_VIEW_PASSWORD` | 검수 이미지 조회용 비밀번호 |
| `TRACKY_OPERATOR_PASSWORD` | 운영자용 비밀번호 |
| `TRACKY_UPLOAD_TOKEN` | Unity 저장본을 서버로 전송할 때 사용할 토큰 |
| `TRACKY_PUBLISH` | Slack에 실제로 게시하려면 `true`로 설정합니다. 예시 파일의 `false`는 게시 없이 검증할 때 쓰며, 운영과 별도인 데이터 폴더가 필요합니다. |

조회용 비밀번호, 운영자용 비밀번호, 업로드 토큰은 **서로 다른 값으로 각각 20자 이상** 지정합니다.

**Unity 개발 PC**에는 서버 주소와 업로드 토큰만 전달합니다. 개발자는 `unity-shop/UserSettings/.env`에 아래 두 줄을 넣고 팀 주소와 전달받은 토큰을 입력합니다.

```dotenv
TRACKY_PUBLIC_URL=https://tracky.example.com
TRACKY_UPLOAD_TOKEN=
```

### 공지와 팀 대화에서 가격·등급을 확인할 때

관리자는 같은 서버 설정 파일에 OpenAI 키를 추가하고 공지 주소, Figma 파일 키, Slack 채널 ID를 팀에 맞게 지정합니다. [연동 준비 안내](docs/integrations/README.md#4-팀이-합의한-가격과-등급까지-확인하려면)에서 권한과 데이터 사용 범위를 먼저 확인하세요. 이 기능은 공지 이미지와 상품 관련 대화·댓글을 OpenAI에 보냅니다.

| 환경변수 | 언제 필요한가요? |
| --- | --- |
| `OPENAI_API_KEY` | 공지 이미지와 합의 내용을 분석할 때 필수입니다. |
| `OPENAI_MODEL` | 기본 모델을 바꾸려면 이미지 입력과 구조화 출력을 지원하는 모델을 지정합니다. |
| `TRACKY_NOTICE_SITE` | 공지 목록(`posts.json`)과 이미지를 제공하는 팀 사이트의 기본 주소입니다. |
| `TRACKY_FIGMA_FILE` | 합의 내용을 확인할 Figma 파일 키입니다. |
| `TRACKY_NOTICE_CHANNEL` | 요구사항 검수표를 게시할 Slack 채널 ID입니다. |
| `TRACKY_NOTICE_SOURCES` | 대화를 읽을 채널 ID를 쉼표로 구분해 입력합니다. 비우면 게시 채널만 읽습니다. |

<details>
<summary>웹훅, 저장 경로, 실행 환경을 바꿀 때 쓰는 선택 설정</summary>

| 환경변수 | 용도 |
| --- | --- |
| `TRACKY_SLACK_HISTORY_TOKEN` | 이미지 검수에 필요한 Slack 답글을 별도 계정으로 읽을 때 사용합니다. |
| `TRACKY_NOTICE_WEBHOOK_URL`, `TRACKY_FIGMA_TEAM` | Figma 알림을 받을 팀 HTTPS 주소와 파일 웹훅 한도에 도달했을 때 사용할 팀 ID입니다. |
| `TRACKY_ASSET_BASE` | 검수표의 Unity 에셋 링크에 사용할 기본 주소입니다. `notice_agent.py`가 설정 파일을 읽기 전에 참조하므로 실행 환경에 직접 지정합니다. |
| `TRACKY_ENV_FILE`, `TRACKY_DATA_DIR`, `TRACKY_NOTICE_STATE_DIR` | 기본 배포 설정에서 환경변수 파일, 이미지 검수 데이터, 요구사항 검수 기록의 경로는 각각 `/etc/tracky/tracky.env`, `/var/lib/tracky`, `/var/lib/tracky-notice`입니다. |
| `TRACKY_PYTHON` | Unity가 Python을 찾지 못할 때 에디터 실행 환경에 Python 실행 파일 경로를 지정합니다. |
| `TRACKY_HOST` | [Caddy 설정](deploy/Caddyfile)에서 도메인을 변수로 지정할 때 Caddy 실행 환경에 설정합니다. |
| `TRACKY_SSH_HOST` | [서버 상태 조회 명령](deploy/tracky-status)에서 사용할 SSH 접속 주소를 바꿀 때 지정합니다. |

</details>
