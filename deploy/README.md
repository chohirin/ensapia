# 팀 Linux 서버에서 달빛 모자 검수표 운영

팀원은 상품·릴리스별 Slack 이미지 검수표에서 결과를 확인한다. Azure는 Unity 저장본을 받아 검사하고 영구 디스크에 이력을 보존한다. 공유된 이미지 경로는 기존 인증으로 열린다.

## Figma 승인 감시와 첫 게시

운영 서버는 처음 기동할 때 지정한 상품·릴리스의 최신 Figma 승인 버전을 시작 기준으로 저장한다. 이후 60초 간격으로 승인 이력을 조회하고, 재시작하면 저장한 버전 다음부터 이어간다. 서비스 로그의 `Figma 승인 감시 · 목록 조회 완료`에서 현재 기준을 확인한다. 새 승인의 이름은 `검수 승인/<릴리스>/<상품 ID>/<페이지 이름>` 형식이다.

새 승인이 들어오면 같은 채널에서 해당 상품·릴리스의 봇 이미지 검수표를 찾아 갱신한다. 표가 없으면 첫 검수 결과를 게시하고 메시지 ID를 게시 DB에 저장한다. Unity 저장본이 아직 없으면 위치별로 ‘Unity 저장본 대기’를 표시한다. 첫 저장본이 도착하면 같은 글에서 실제 비교 결과를 확인할 수 있다. Slack 조회 실패 시에는 게시를 보류하고 재시도한다.

처음 구성할 때 `/var/lib/tracky`에 `samples/`와 `tracky.json`을 둔다. 설정은 기존과 같이 `team`과 `tables` 안의 이미지 검수 대상 한 건(`file`, `release`, `item`, `channel`, `publisher_db` 및 일정 수집 설정)을 사용한다. `publisher_db`는 상태 디렉터리 바로 아래의 `<이름>.<채널 ID>.slack.sqlite3` 파일명이다. 첫 기동 때 검사·게시 DB를 만든다. 기존 DB가 있으면 그대로 사용한다. `message_ts`는 과거 스냅샷 이관용으로 유지할 수 있다. 현재 메시지 ID는 게시 DB의 `ts`를 따른다. 공지 검수 서비스는 별도로 실행한다.

## Mac에서 마지막 검수 확인

배포 작업 폴더에서 `./deploy/tracky-status`를 실행한다. SSH로 서버의 검사 DB와 Slack 영수증을 읽는다. 입력 대기, 마지막 실제 검사 시각(KST), 위치별 결과, Slack 처리 및 현재 오류가 표시된다. 같은 저장본을 재전송하면 검사 이력을 재사용한다. 별도로 저장한 두 결과가 모두 정상이고 이미지·승인·확정 일정에 변화가 없으면 검수 이력만 추가한다.

이 Mac의 SSH 설정은 Git에서 제외된 `.integration/azure-access/`의 `host`, `tracky-admin`, `known_hosts`에 있다. 다른 운영자가 조회할 때는 해당 운영자의 SSH 키와 검증한 호스트 공개키를 설정한다.

## 월 0원 배포 대상

팀이 관리 권한을 가진 상시 Linux 호스트가 있으면 그 호스트와 기존 DNS 이름을 사용한다. Oracle Cloud를 쓰면 무료 계정의 **홈 리전**에서 Always Free 대상 Ubuntu A1 인스턴스 1개, 1 OCPU, 메모리 4 GB, 기본 부트 볼륨 50 GB를 선택한다. SQLite와 그림을 이 볼륨에 둔다. 31일 계속 실행하면 최대 744 OCPU·시간과 2,976 GB·시간이다. 생성 직전에 테넌시의 다른 리소스를 포함해 무료 잔여량과 해당 가용 영역의 재고를 확인한다.

Oracle 안내 기준 A1 월 무료량은 1,500 OCPU·시간과 9,000 GB·시간, 홈 리전의 부트·블록 볼륨 합계는 200 GB, 월 아웃바운드는 10 TB다. 체험 크레딧을 쓰지 않는 Always Free 리소스와 무료 이미지로 구성한다. 유료 계정 업그레이드, 로드 밸런서, 추가 디스크, 유료 DNS를 선택할 필요가 없다. 무료 계정에서도 Oracle이 유휴 인스턴스를 회수할 수 있으므로 영구 가동을 보장하지 않는다. [Oracle 무료 리소스 및 회수 조건](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)

필요한 권한은 팀 구획의 Compute·VCN·부트 볼륨 생성과 사용, SSH 관리, 기존 DNS 레코드 설정이다. VCN 인터넷 게이트웨이로 연결하고 TCP 80·443을 열며 SSH는 운영자의 네트워크에 한정한다. Python 포트 8080은 루프백에 둔다. 서버에서 Figma와 Slack으로 HTTPS 및 Socket Mode 연결이 가능해야 한다.

## 서버와 상태 준비

1. Python 3.11 이상, venv, Git, Caddy 2.10 이상을 설치하고 배포할 커밋을 `/opt/tracky`에 체크아웃한다. `/opt/tracky`에서 `python3 -m venv .venv`와 `.venv/bin/pip install -r requirements.txt`를 실행한다.
2. Linux 서비스 계정 `tracky`와 같은 이름의 그룹을 만들고, 상태 디렉터리를 `sudo install -d -m 0700 -o tracky -g tracky /var/lib/tracky`로 준비한다. 서비스 계정에 코드와 venv 읽기 권한을 준다.
3. 운영자 컴퓨터의 저장소 루트에서 `cp -n .env.example .env` 후 파일 권한을 `chmod 600 .env`로 제한한다. 빈 값은 로컬 편집기에서 입력한다. 형식은 한 줄에 `NAME=value`이며 값에 셸 따옴표를 씌울 필요가 없다. 서버 비밀은 플랫폼의 비밀 환경변수나 `/etc/tracky/tracky.env`에 넣는다. 파일은 `root:tracky`, 권한은 `0640`으로 둔다. 환경변수가 파일보다 우선한다.
4. `FIGMA_TOKEN`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`과 기존 Slack·Figma 읽기 권한을 준비한다. 봇의 채널 스레드 권한을 별도 계정이 제공하는 경우에만 `TRACKY_SLACK_HISTORY_TOKEN`을 설정한다. 조회용 `TRACKY_VIEW_PASSWORD`, 운영용 `TRACKY_OPERATOR_PASSWORD`, Unity 전송용 `TRACKY_UPLOAD_TOKEN`에 20자 이상의 서로 다른 임의 값을 사용한다. `TRACKY_PUBLIC_URL`은 경로가 없는 팀 HTTPS 주소다.
5. 초기 검증에는 아래 명령으로 원래 검수기의 샘플·승인 캐시·검사 DB·Slack 게시 영수증을 새 디렉터리에 복사한다. 원본 설정과 두 DB의 채널·메시지·상품·배포가 일치해야 한다. 이 디렉터리에는 비공개 근거가 있어 운영자만 SSH로 전송한다.

```sh
python deploy_state.py "$TRACKY_CONFIG_PATH" "$ORIGINAL_SAMPLES" "$NEW_SNAPSHOT_DIR" \
  --message "$MESSAGE_TS"
```

`$MESSAGE_TS`는 인계할 Slack 표의 메시지 시각 식별자다. `$TRACKY_CONFIG_PATH`는 기존 `tracky_evidence.py`가 읽은 JSON 파일, `$ORIGINAL_SAMPLES`는 기존 검수 서버의 `--samples` 경로다. 대상 디렉터리는 새 이름을 지정한다. 운영 호스트에는 스냅샷 **내용**을 `/var/lib/tracky/`에 옮기고 `tracky` 소유로 설정한다. 테스트용 복사본은 `TRACKY_PUBLISH=false`로 기동한다. 이 모드에서 만든 검사 기록은 운영 게시에 사용하지 않는다.

## 서버 기동과 전환

`deploy/Caddyfile`의 `{$TRACKY_HOST}`를 실제 DNS 호스트명으로 설정하고 Caddy의 사이트 설정으로 설치한다. 기존 사이트가 있는 서버에서는 해당 사이트 블록만 추가한다. 인증서 발급과 리디렉션은 Caddy가 처리한다. [Caddy HTTPS 설정](https://caddyserver.com/docs/quick-starts/reverse-proxy)

```sh
sudo install -m 0644 deploy/tracky.service /etc/systemd/system/tracky.service
sudo systemctl daemon-reload
sudo systemctl enable --now tracky
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
```

운영 전환은 다음 순서로 한다.

1. 별도 디렉터리의 복사본으로 기존 이미지 주소와 Unity 전송을 점검한다. 이미지 조회에는 기존 `viewer` 또는 `operator` 인증을 사용한다.
2. 원본을 쓰는 로컬 서버와 근거 수집기의 작업 디렉터리·포트·터미널을 확인하고 해당 실행기까지 중지한다. 두 프로세스가 다시 뜨지 않는지 확인한다.
3. 원격 검증 서비스를 멈춘 뒤 원래 Mac에서 **최종 스냅샷을 새로** 뜬다. 검증용 데이터를 별도 경로에 보관하고 원격 상태 경로에 최종 스냅샷을 설치한다. `TRACKY_PUBLISH=true`를 설정하고 서비스를 시작한다. 서버가 Figma 감시를 시작하면 게시기는 Slack 워크스페이스와 권한을 확인하고, 새 승인 결과를 전달할 때 봇과 검수표를 대조한다. 한 상태 디렉터리에는 한 실행기만 쓸 수 있다.
4. Unity에서 저장한 후 Mac의 `./deploy/tracky-status`와 Slack 원본의 행·시각·메시지 ID를 확인한다. 재시작 후 동일한 파일 재전송으로 검사 이력이 늘지 않는지 본다. 역전환할 때도 현재 게시자를 먼저 중지하고 최신 상태를 인계한다.

```sh
sudo systemctl restart tracky
systemctl status tracky caddy --no-pager
sudo journalctl -u tracky -n 60 --no-pager
curl --fail "$TRACKY_PUBLIC_URL/healthz"
```

서비스 로그에서 시작한 커밋과 게시 활성 상태를 확인한다. `/healthz`는 서비스 응답 여부를 표시한다. 시스템 재부팅 시 systemd가 구동하며, 수집기 프로세스가 종료되면 서비스 전체가 재시작한다.

## Unity에서 한 번 설정하기

Unity 개발자 PC에 Python 3.10 이상을 설치하고 `unity-shop/UserSettings/.env`에 **`TRACKY_PUBLIC_URL`과 `TRACKY_UPLOAD_TOKEN` 두 값만** 넣는다. 에디터에서 Python 경로를 찾지 못하면 Unity 실행 환경의 `TRACKY_PYTHON`에 실행 파일 경로를 지정한다. 에셋을 저장하면 기존 내보내기가 목록·상세 PNG와 마지막에 manifest를 쓴다. 에디터는 전송 프로그램을 실행해 같은 manifest에 속하는 두 위치를 HTTPS로 함께 보내고 실패하면 재시도한다. 서버는 두 해시를 확인한 뒤 완성된 묶음만 검사한다. 같은 파일 재전송은 중복 검사를 만들지 않는다.

배치 모드나 터미널에서만 구동할 때는 저장소 루트의 업로더 전용 `.env`를 채우고 `python unity_transfer.py unity-shop`으로 변경을 감시하거나 `--once`로 현재 내보내기를 한 번 보낸다. 위치별 오류가 manifest에 명시되면 해당 위치는 확인 필요로 처리한다. 전송 중 한 파일만 바뀌었거나 옛 저장이 늦게 도착했으면 검증을 통과한 새 쌍을 기다린다.
