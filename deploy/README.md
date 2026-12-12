# Tracky 공용 서버 설치와 첫 검수표 확인

이 문서는 Tracky를 **팀 공용 서버 한 곳에 설치할 관리자**와 **상품을 저장할 Unity 개발자**를 위한 안내입니다. 설치가 끝나면 디자이너는 Figma에 새 디자인을 승인 버전으로 등록하고, 개발자는 Unity에서 수정한 상품을 저장합니다. 다른 팀원은 Slack 검수표를 열어 어디까지 반영됐는지 확인합니다.

처음 도입한다면 Figma 파일, 검사할 상점 아이템, 결과를 받을 Slack 채널을 먼저 정합니다. 계정과 권한을 준비했다면 아래에서 서버 설치를 시작하세요. 이미 서버를 운영 중인 팀에 합류한 개발자는 **Unity 개발 PC 연결**부터 진행하면 됩니다. [연동할 파일·상품·채널 준비](../docs/integrations/README.md) · [Unity 개발 PC 연결](#unity-개발-pc-연결)

## 관리자가 팀 서버를 준비합니다

### 1. 프로그램 설치

팀 도메인으로 접속할 수 있고 검사 기록을 디스크에 보관할 Linux 서버를 준비합니다. Tracky는 서버에서 계속 실행되고, Caddy는 팀 도메인으로 들어오는 HTTPS 요청을 Tracky에 전달합니다. 운영자는 SSH로 서버에 접속합니다.

1. 서버에 Git, Python 3.11 이상과 venv, Caddy 2.10 이상을 설치합니다. 도메인을 서버에 연결하고 TCP 80·443을 엽니다. SSH 접속은 운영자 네트워크에 허용합니다. 서버에서 Figma·Slack API로 접속하고 Slack Socket Mode 연결을 맺을 수 있어야 합니다.
2. 배포할 저장소 커밋을 `/opt/tracky`에 체크아웃합니다. 아래 명령은 서버의 이 폴더에서 실행합니다.
3. 서비스를 실행할 Linux 계정·그룹 `tracky`를 만들고 코드와 가상환경에 읽기·실행 권한을 줍니다.

```sh
cd /opt/tracky
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sudo install -d -m 0700 -o tracky -g tracky /var/lib/tracky
sudo install -d -m 0750 -o root -g tracky /etc/tracky
```

### 2. 검사할 상품과 Slack 채널 지정

서버는 한 번에 **상품 한 개와 릴리스 한 개**를 이미지 검수 대상으로 삼습니다. `/var/lib/tracky/samples/`에는 그 상품의 샘플 파일을, `/var/lib/tracky/tracky.json`에는 Figma 파일·상품·채널의 연결 정보를 둡니다. 둘 다 서비스 계정 `tracky`가 읽고 쓸 수 있어야 합니다.

<details>
<summary>처음 설치할 때 쓸 설정 예시</summary>

저장소에 포함된 상점으로 시작하려면 `mock/`의 내용을 `samples/`에 복사합니다. 이 샘플의 상품은 달빛 모자(`moonlight-hat`)입니다. 아래 JSON에서 워크스페이스·채널·파일·담당자 ID를 팀 값으로 바꾸세요. 다른 상품을 연결할 때는 `samples/change.json`의 `item.id`와 `release_id`도 설정의 `item`과 `release`에 맞춥니다.

```json
{
  "team": "워크스페이스-ID",
  "tables": [{
    "file": "Figma-파일-키",
    "release": "2026-12-10-moonlight-hat",
    "item": "moonlight-hat",
    "channel": "게시채널-ID",
    "publisher_db": "shop.게시채널-ID.slack.sqlite3",
    "sources": {"합의를-읽을-채널-ID": "private"},
    "owners": {
      "shop-list": {"slack": "목록-담당자-ID"},
      "shop-detail": {"slack": "상세-담당자-ID", "figma": "상세-담당자-Figma-ID"}
    }
  }]
}
```

`publisher_db`는 봇이 어느 Slack 글을 갱신할지 기록하는 파일 이름입니다. 파일명 속 채널 ID도 `channel`과 같은 값으로 바꿉니다. `sources`에는 비공개 채널이면 `private`, 공개 채널이면 `public`을 씁니다. 특정 Figma 댓글 스레드를 일정 근거로 연결하려면 같은 상품 설정의 `figma_roots`에 원댓글 ID 목록을 추가합니다. 첫 배포 시 검사 DB와 게시 DB는 서버가 생성합니다.

</details>

### 3. 서버 주소와 접속 권한 설정

관리자는 `/etc/tracky/tracky.env`를 만들고 아래 값을 `이름=값` 형식으로 한 줄씩 입력합니다. 파일 소유자는 `root:tracky`, 권한은 `0640`으로 지정합니다. [환경변수 예제](https://github.com/yerin-lab/ensapia/blob/main/.env.example)

| 무엇을 설정하나요? | 입력할 값 |
| --- | --- |
| Figma·Slack 연결 | 연동 단계에서 준비한 `FIGMA_TOKEN`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN` |
| Unity가 전송할 서버 주소 | `TRACKY_PUBLIC_URL`에 경로 없는 팀 HTTPS 주소를 입력합니다. |
| 이미지 조회와 Unity 전송 권한 | `TRACKY_VIEW_PASSWORD`, `TRACKY_OPERATOR_PASSWORD`, `TRACKY_UPLOAD_TOKEN`에 각각 다른 20자 이상의 값을 지정합니다. Unity 개발자에게는 서버 주소와 업로드 토큰을 전달합니다. |
| Slack 실제 게시 | 새 운영 디렉터리에서는 `TRACKY_PUBLISH=true`로 설정합니다. 게시 없이 검증할 때는 복사한 별도 상태 디렉터리에서 `false`로 실행합니다. 검증에 쓴 디렉터리를 운영 모드로 열면 서버가 기동을 거부합니다. |

### 4. 서버를 켜고 Figma 연결 확인

기존 서버의 검사 이력을 이어받는 팀은 먼저 이 문서 끝의 **기존 서버 이전** 절차를 진행합니다. 처음 설치하는 팀은 `deploy/Caddyfile`의 `{$TRACKY_HOST}`를 팀 도메인으로 바꿔 Caddy의 사이트 설정에 추가한 뒤 다음 명령을 실행합니다.

```sh
sudo caddy validate --config /etc/caddy/Caddyfile
sudo install -m 0644 deploy/tracky.service /etc/systemd/system/tracky.service
sudo systemctl daemon-reload
sudo systemctl enable --now caddy
sudo systemctl reload caddy
sudo systemctl enable --now tracky
sudo journalctl -u tracky -n 60 --no-pager
```

로그에서 `publishing=True`와 `Figma 승인 감시 · 목록 조회 완료`를 확인합니다. 이 시점의 최신 승인이 비교의 출발점입니다. 관리자가 디자이너에게 **이제 다음 승인 버전을 등록해도 된다**고 알려주세요.

## Unity 개발 PC 연결

1. 작업 PC에 Python 3.10 이상을 설치하고 팀의 Unity 프로젝트를 엽니다. 예제 프로젝트는 `unity-shop`입니다.
2. `unity-shop/UserSettings/.env`를 만들고 아래 두 값을 관리자가 전달한 실제 값으로 바꿉니다.

   ```dotenv
   TRACKY_PUBLIC_URL=https://tracky.example.com
   TRACKY_UPLOAD_TOKEN=관리자가-전달한-업로드-토큰
   ```

3. Unity에서 상품 에셋을 저장하거나 **Tracky → 지금 내보내기**를 선택합니다. 에디터가 상점 목록·상세에 사용하는 이미지와 상품 정보를 서버에 보냅니다. Python을 찾을 수 없다는 메시지가 뜨면 에디터 실행 환경의 `TRACKY_PYTHON`에 Python 실행 파일 경로를 지정합니다.

예제 에디터가 자동 전송하는 **이미지**는 달빛 모자(`moonlight-hat`)의 목록·상세 이미지입니다. **가격과 등급**은 저장본에 포함된 전체 상품 목록에서 읽습니다. 다른 상품의 이미지를 시험할 때는 서버에 같은 상품을 설정하고 터미널 업로더에도 상품 ID를 지정합니다. 예를 들어 복숭아 가방을 설정했다면 저장소 루트에서 다음 명령으로 한 번 전송합니다.

```sh
TRACKY_ENV_FILE=unity-shop/UserSettings/.env python3 unity_transfer.py unity-shop --item peach-bag --once
```

## 첫 검수표 확인

| 팀에서 하는 일 | Slack에서 확인할 결과 |
| --- | --- |
| 서버가 v2를 기준으로 기억한 뒤 디자이너가 새 승인 v3를 등록합니다. 버전 이름은 `검수 승인/<릴리스>/<상품 ID>/<페이지 이름>` 형식을 사용합니다. | 서버가 기본 60초 간격으로 새 승인을 조회합니다. 지정 채널에 해당 상품·릴리스의 이미지 검수표를 올리고, 같은 봇의 표가 이미 있으면 기존 글을 갱신합니다. |
| 첫 표가 올라왔는데 Unity 저장본이 아직 도착하지 않았습니다. | 표에 **Unity 저장본 대기**가 표시됩니다. 이전 테스트 글을 삭제했어도 새 승인부터 시작할 수 있습니다. |
| 개발자가 Unity에서 상품 이미지를 수정해 저장합니다. | **같은 Slack 글**에서 상점 목록과 상세에 각각 승인 이미지가 반영됐는지 확인합니다. 같은 저장본을 재전송해도 검사가 중복되지 않습니다. |

표가 보이지 않으면 승인 조회 로그가 찍힌 **이후**에 버전을 등록했는지, 버전 이름의 릴리스·상품·페이지가 일치하는지, 봇이 게시 채널의 이력을 읽을 수 있는지 차례로 확인합니다.

## 공지와 팀 대화를 바탕으로 가격·등급 확인

팀이 공지에 쓴 가격과 게임 가격이 다를 때는 Slack이나 Figma 댓글에서 확정한 값까지 알아야 고칠 곳을 정할 수 있습니다. 이 대조를 담당하는 서버 프로그램이 `tracky-notice`입니다. 현재 그 결과는 **요구사항 검수표**라는 별도 Slack 글에 표시됩니다. 이 서비스를 켜기 전에도 위의 Figma 승인과 Unity 이미지 검수 흐름은 동작합니다.

<details>
<summary>관리자가 요구사항 검수표를 처음 게시하고 자동 갱신 켜기</summary>

1. 연동 가이드에서 준비한 공지 사이트, Figma 파일, Slack 채널, OpenAI 키와 모델을 서버의 `/etc/tracky/tracky.env`에 입력합니다. 팀 도메인에서 Figma 웹훅을 받으려면 `TRACKY_NOTICE_WEBHOOK_URL`에 경로 없는 팀 HTTPS 주소를 넣습니다. [필요한 값과 용도](../docs/integrations/README.md#4-팀이-합의한-가격과-등급까지-확인하려면)
2. Unity에서 한 번 내보내 서버에 상품명·가격·등급이 담긴 목록이 도착했는지 확인합니다.
3. 처음 도입하는 팀은 아래 명령으로 **요구사항 검수표를 Slack에 한 번 게시**합니다. 서버가 이 글의 ID를 `/var/lib/tracky-notice/notice-agent.json`에 보관합니다. 이미 운영 중인 팀은 기존 요구사항 글과 게시 기록을 인계합니다.

   ```sh
   sudo install -d -m 0700 -o tracky -g tracky /var/lib/tracky-notice
   sudo -u tracky env TRACKY_ENV_FILE=/etc/tracky/tracky.env TRACKY_NOTICE_STATE_DIR=/var/lib/tracky-notice \
     /opt/tracky/.venv/bin/python /opt/tracky/notice_agent.py /var/lib/tracky
   ```

4. 첫 글과 게시 기록이 준비되면 아래 서비스를 켭니다. 제공된 서비스는 `--existing-only`로 그 글의 작성 봇과 게시 기록을 확인합니다. 이후 상품 관련 대화·댓글이나 Unity 저장본이 바뀌면 다시 검사하고 결과가 달라진 글을 갱신합니다.

   ```sh
   sudo install -m 0644 deploy/tracky-notice.service /etc/systemd/system/tracky-notice.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now tracky-notice
   ```

</details>

## 운영 중 상태 확인

관리자는 팀 HTTPS 주소의 `/healthz`에서 서버 응답을, 아래 명령에서 마지막 검사 시각과 목록·상세 판정, Slack 게시·갱신 여부, 오류를 확인할 수 있습니다. 요구사항 검수의 실행 기록은 `sudo journalctl -u tracky-notice -n 60 --no-pager`에서 확인합니다.

```sh
sudo -u tracky /opt/tracky/.venv/bin/python /opt/tracky/tracky_status.py /var/lib/tracky
```

기존 운영자의 SSH 설정을 사용하는 작업 PC에서는 `./deploy/tracky-status`로 같은 내용을 볼 수 있습니다. 이 단축 명령은 `.integration/azure-access/`의 `host`, `tracky-admin`, `known_hosts`를 사용합니다.

<details>
<summary>기존 서버 이전</summary>

이미 게시한 이미지 검수표와 검사 이력을 새 서버에서도 이어갈 때 적용합니다.

1. 검증이 필요하면 별도 상태 디렉터리에서 복사본을 `TRACKY_PUBLISH=false`로 기동해 Unity 전송과 이미지 조회를 확인한 뒤 검증 서비스를 종료합니다.
2. 기존 서버에서 Slack에 게시하던 검수기와 일정 수집기를 중지합니다. 기존 설정 파일, 샘플 경로, 이미지 검수표의 Slack 메시지 ID로 새 디렉터리에 최종 스냅샷을 만듭니다.

   ```sh
   python3 deploy_state.py "$TRACKY_CONFIG_PATH" "$ORIGINAL_SAMPLES" "$NEW_SNAPSHOT_DIR" \
     --message "$MESSAGE_TS"
   ```

3. 관리자가 스냅샷 내용을 새 서버의 `/var/lib/tracky/`로 전송하고 소유자를 `tracky`로 설정합니다. `TRACKY_PUBLISH=true`로 새 서비스를 켠 뒤 다음 승인·저장 때 기존 Slack 글이 갱신되는지 확인합니다. 요구사항 검수도 이전할 때는 기존 게시자를 중지하고 `/var/lib/tracky-notice/`의 상태도 인계합니다. 이전 서버로 되돌릴 때도 현재 게시자를 먼저 중지하고 최신 상태를 옮깁니다.

</details>
