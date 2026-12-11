# 이어서 작업하려면

`change-detection` 브랜치에서 한 일과 다음에 할 일을 적는다. 새로 시작하는 사람이
이 문서만 읽고 같은 자리에서 이어갈 수 있게 쓴다. 조사 내용과 근거는 전부
[RESEARCH.md](RESEARCH.md)에 있고 여기는 상태와 절차만 적는다.

## 환경

```
python -m pip install -r requirements.txt
python -m pytest -q
```

`resvg-py`가 없으면 `layer_compare`가 임포트에서 막혀 테스트 다섯 묶음이 수집되지
않는다. 테스트가 갑자기 다섯 개 에러로 끊기면 이것부터 본다.

현재 178개다. 이 숫자가 줄면 무언가 깨진 것이다. `test_slack_publisher.py` 의
`same_message` 테스트는 게시기 두 개를 동시에 돌려 가끔 실패한다. 실제로는 하나만 켠다.

## 지금 상태

| 모듈 | 하는 일 | 실제 자료로 확인했는가 |
|---|---|---|
| `notice_reader` | 공지와 배너를 공개 API로 받는다 | 실제 공지 500건으로 확인 |
| `notice_watch` | 공지 읽기, 바뀐 자리, 제목 결함을 이어 Slack 특이사항으로 넘긴다 | 실제 사이트 5건을 읽어 확인. 덮어쓰기는 실제 배너 두 장으로 재현. 공지를 실은 실제 Slack 게시는 아직 |
| `notice_region` | 두 그림에서 바뀐 자리만 집어낸다 | 실제 배너 두 장으로 확인 |
| `notice_rules` | 공지 목록의 글만 읽고 결함을 잡는다 | 실제 500건에서 18건 적발 |
| `screen_capture` | 게임 캡처를 전후로 견준다 | 실제 캡처 21장으로 확인 |
| `device_capture` | 빌드 없이 캡처를 받아 온다 | 일부만. 아래 참고 |
| `game_probe` | 게임 안 레이어를 이름으로 대조한다 | 못 함. 검수용 빌드가 있어야 한다 |
| `thumbnail_compare` | 상점 두 위치 썸네일 판정 | 기존 체크인 범위 |

`game_probe`는 쓸 수 없는 길이다. AltTester는 라이선스와 디버그 빌드 둘 다 회사
허락이 필요하고 받을 수 없다고 정리했다. 지우지 않고 둔 이유는 빌드가 생기면 바로
붙는 자리이기 때문이다. 판정하는 쪽은 기록을 되읽는 껍데기로도 같은 결과를 낸다.

## Figma와 Slack 연동에 이은 방법

`main` 의 승인 감시와 Slack 게시에 맞췄다. 실행은 PR #9의 명령에 `--watch-notices` 를 더한다.

```
python review_server.py --figma-file "$FIGMA_FILE_KEY" --samples .integration/demo   --slack-channel "$DEV_CHANNEL_ID" --post-to-slack --watch-notices
```

- `--samples` 폴더의 `surfaces.json` 에 공지와 배너가 있어야 네 위치가 표에 나온다.
- 공지와 배너의 표 판정은 샘플 이미지 기준이다. 실제 공지에서 찾은 변화는 표 아래에 따로
  싣는다. 실제 공지를 승인 아이템에 이을 방법이 아직 없어서 섞지 않았다.
- 공지가 달라지면 재검사가 돌고 같은 Slack 메시지가 갱신된다.

## 연습용 Unity 상점

`unity-shop` 이 원본이다. OneDrive 안에서 열면 임시 폴더까지 동기화되므로
`%USERPROFILE%\UnityProjects\tracky-shop` 으로 복사해 Unity 6000.7.0f1 로 연다.

1. 처음 열면 상점 화면(`Assets/Shop.unity`)과 아이템 여섯 개가 만들어진다.
2. `Assets/Items/moonlight-hat/moonlight-hat` 을 골라 List Thumbnail 이나 Detail Thumbnail 을
   바꾸고 저장하면 `Exports/shop` 으로 내보낸다.
3. `run_unity_demo.ps1` 을 켜 두면 2초마다 읽어 Figma 승인본과 견주고 Slack 표를 갱신한다.

Unity PNG는 우리가 그린 SVG와 테두리가 조금 다르다. 봐주는 범위와 잰 값은
`change_detail.py` 의 `strong_gap` 위에 적어 두었다. 색은 한 채널이 9단계 이상 넓게 바뀌어야 잡힌다.

실제 Unity 에디터에서 모자를 바꿔 저장했고 실제 Figma 승인본 v3 와 견주어 목록은 반영 완료,
상세는 미반영이 나왔다. 2026-12-12에 실제 Slack 채널에도 같은 표가 올라갔다.

## 승인 즉시 검사

`--figma-webhook` 을 켜면 Figma에 웹훅을 등록하고 승인 알림이 오는 즉시 검사한다.
`run_unity_demo.ps1` 은 `-WithWebhook` 을 붙일 때만 켠다. 기본은 20초마다 확인한다.

지금 쓰는 Figma 파일에서는 켜지지 않는다. 무료 팀이라 Figma가 등록을 거절했다
(`Upgrade to professional team to enable webhooks`).


- 토큰에 `webhooks:write` 권한이 있고 토큰 주인이 파일을 편집할 수 있어야 한다.
- 알림을 받을 임시 인터넷 주소는 `cloudflared` 가 만든다. 검수 화면은 이 주소로 보이지 않는다.
- 등록에 실패하거나 주소가 끊기면 정한 간격마다 확인한다. 연결된 동안에도 10분마다 한 번 확인한다.
- 끝낼 때 웹훅을 지운다. 창을 그냥 닫았으면 다음 실행 때 지운다.

임시 주소를 거쳐 모의 알림이 들어오는 것까지 확인했다. 실제 Figma가 보낸 알림은 받아 보지 못했다.

파일 내용 조회도 한도가 있어 2026-12-15 16:12까지 막혔다. 한 번 받은 승인본은
`.integration/approved-versions` 에 남겨 다시 쓴다. 이 폴더는 저장소에 올라가지 않는다.
`run_unity_demo.ps1` 은 `--no-page-list` 로 새 승인이 있을 때만 파일 내용을 조회한다.

## 변경 부위 재검사와 합친 방법

PR #10 의 `feature_review` 는 위치별 칸 비교 뒤에 돈다. `change.json` 에 `feature_targets` 나
`scope` 가 있을 때만 쓰인다. Unity 내보내기는 이 값을 만들지 않는다.

## 아직 재지 않은 값

재지 않은 값으로 돌리면 틀린 답이 나온다. 그래서 전부 막아 두었다. 푸는 방법을 적는다.

| 값 | 어디에 | 재는 법 |
|---|---|---|
| 화면으로 가는 좌표 | `mock/capture-plan.json` 의 `steps[].at` | 기기에서 눌러 보고 좌표를 적는다. 비어 있으면 `take` 가 거부한다 |
| 화면 기준 조각 | 같은 파일의 `anchor`, `anchor_box` | 화면 틀에서 한 조각을 잘라 파일로 둔다. 아바타에서 고르면 안 된다 |
| 선반 칸 자리 | 같은 파일의 `shelf` | 한 칸의 모서리를 재고 `measured` 를 참으로 바꾼다 |
| 화면별 덮을 띠 | `mock/capture-screens.json` | 1080 x 2340 에서 쟀다. 다른 기기면 다시 잰다 |

## 바로 할 수 있는 다음 일

1. 한 화면에서 아무것도 건드리지 않고 연달아 세 장 캡처한다. 걷는 화면과 코코리움에서
   받으면 `device_capture.moving_boxes` 를 실제 자료로 잴 수 있다. 지금은 연속 프레임이
   없어 이 함수만 실측이 비어 있다.
2. 실제 Slack 채널에 공지 특이사항까지 실어 게시해 본다. 실제 채널에는 Unity 두 위치 표만
   올려 봤다.
3. `notice_region` 은 글자 한두 개 크기의 변경을 놓친다. 실제 배너에서 20x30 픽셀 변경은
   스무 번 중 두 번만 잡혔다. 문턱을 실제 자료로 다시 정해야 한다.
4. 공지 이미지 안에 글로 박힌 내용을 읽는 문제가 남아 있다. 틀린 공지와 틀린 읽기를
   가를 방법을 먼저 정하고 손댄다.

## 하지 않기로 한 것

1. 회사 저작물은 저장소에 올리지 않는다. 공지 배너와 게임 캡처가 여기 해당한다.
   `실제 게임화면`, `실제 홈페이지 화면 + sns` 폴더와 `*.jpg` 는 추적에서 빼 두었다.
   이 폴더는 각자 자기 기기에만 둔다.
2. 자산 묶음을 풀거나 통신을 가로채지 않는다. 가려진 레이어 이름을 알 수는 있지만
   약관을 건드린다. 대신 옷장에서 덮는 옷을 벗겨 보이게 만들어 찍는다.
3. 다른 경로로 나온 이미지를 바이트로 견주지 않는다. 같은 경로의 전후만 견준다.
4. 확인하지 못한 것을 확인했다고 적지 않는다. 가려진 자리와 움직이는 자리에 변경이
   걸려 있으면 반영 완료라고 쓰지 않고 확인 못 했다고 쓴다.

## 팀에 전할 것

- 백승훈: `thumbnail_compare` 의 `render_image()` 와 `render_view()` 는 같은 함수다. 레이어 비교가 자기
  점검 과제와 겹치므로 어느 쪽에서 할지 정해야 한다.
- 차예린: `test_review_recheck.py` 가 위치 개수에 상관없이 돌도록 바뀌었다.
  `approval.from_payload` 의 입력 형식을 넘겨야 한다.
