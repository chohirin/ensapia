# 이어서 작업하려면

`change-detection` 브랜치에서 한 일과 다음에 할 일을 적는다. 새로 시작하는 사람이
이 문서만 읽고 같은 자리에서 이어갈 수 있게 쓴다. 조사 내용과 근거는 전부
[RESEARCH.md](../project/RESEARCH.md)에 있고 여기는 상태와 절차만 적는다.

## 환경

```
python -m pip install -r requirements.txt
python -m pytest -q
```

`resvg-py`가 없으면 `layer_compare`가 임포트에서 막혀 테스트 다섯 묶음이 수집되지
않는다. 테스트가 갑자기 다섯 개 에러로 끊기면 이것부터 본다.

현재 178개다. 이 숫자가 줄면 무언가 깨진 것이다. `tests/test_slack_publisher.py` 의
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
`tracky/change_detail.py` 의 `strong_gap` 위에 적어 두었다. 색은 한 채널이 9단계 이상 넓게 바뀌어야 잡힌다.

실제 Unity 에디터에서 모자를 바꿔 저장했고 실제 Figma 승인본 v3 와 견주어 목록은 반영 완료,
상세는 미반영이 나왔다. 2026-12-12에 실제 Slack 채널에도 같은 표가 올라갔다.

## 공지 반영 확인

공지에 적힌 대로 게임 아이템이 들어갔는지 본다. 공지가 맞는지 따지는 일이 아니다.

1. 연습용 공지 사이트 https://chohirin.github.io/ensapia/ 는 `practice_site/build.py` 로 만들고
   `gh-pages` 브랜치에 올린다. 공지 본문은 그림뿐이다. 아이템 정보를 글로 넣지 않는다.
2. `notice_agent.py` 가 `posts.json` 을 읽고 공지 그림을 GPT(Responses API)에 보내 이름, 등급,
   가격, 기간을 뽑는다. 같은 그림과 같은 질문은 `.integration/notice-ai` 에 저장한 답을 쓴다.
3. Slack 채널 대화(스레드 답글 포함)와 Figma 댓글(답글 포함) 중 아이템 이름이 나온 것만 GPT에 보낸다.
   답글은 이름이 없어도 원글의 아이템을 따른다. 우리 봇이 올린 글은 뺀다.
   GPT는 확정된 등급, 가격, 기간과 "언제 고칠지" 일정을 뽑는다. 같은 항목은 가장 나중 값을 쓴다.
   읽는 채널은 `.env` 의 `TRACKY_NOTICE_SOURCES` 에 쉼표로 적는다. 지금은 design-dev-handoff,
   design-internal, dev-internal 이다. 봇이 그 채널에 들어가 있어야 한다.
4. Unity `manifest.json` 의 name, rarity, price 와 견준다. 합의가 있으면 합의가 기준이다.
   판정은 반영 완료, 미반영(게임이 다름), 공지 수정 필요(합의와 공지가 다름), 확인 필요(게임에 없거나
   공지에서 못 읽음) 넷이다.
5. dev-internal 에 표 하나를 올리고 다시 돌리면 같은 메시지를 고친다. 결과가 그대로면 건드리지 않는다.
   열은 위치, 담당자, 판정, 이유, 일정, 근거다. 위치는 공지 제목의 [뽑기], [상점] 머리말로 정하고
   담당자는 `notice_owners.json` 에 적는다. 일정 칸 둘째 줄은 판매 기간까지 남은 날(D-n)이다.
   근거 칸은 에셋(GitHub), 공지 그림, 합의, 일정 링크다.

실행은 `run_notice_agent.ps1 -Project <Unity 폴더>` 이다. 키는 화면에 보이지 않게 입력받는다.
모델은 `-Model` 로 바꾼다. 기본은 `gpt-6.1-terra` 다.

`-Webhook` 을 붙이면 처음 한 번 확인한 뒤 아래 경우에만 다시 확인한다.
- Slack 세 채널에 아이템 이야기가 담긴 새 글이나 스레드 답글이 올라올 때 (30초 간격 확인)
- Figma 새 파일에 댓글이나 답글이 달릴 때 (30초 간격 확인, 웹훅이 되면 즉시)
- 이름에 "승인 완료"가 들어가거나 "검수 승인/" 으로 시작하는 버전이 저장될 때 (웹훅)

Figma 웹훅은 파일이 속한 팀의 요금제를 따른다. 조혜린 교육용 팀에서는 파일 웹훅이
"Webhook Limit Exceeded" 로 막혀 팀 웹훅으로 건다(`.env` 의 `TRACKY_FIGMA_TEAM`).
팀 웹훅도 막히면 30초 간격 확인만으로 돈다.

## 새 Figma 파일

https://www.figma.com/design/iE1aSINYwriakg9GfdF31I (조혜린 교육용 팀, Tracky-app-designs)
- `v2`, `v3` 페이지: 상점 목록과 상세. 이미지 검수 서버 규칙대로 페이지마다 `item:moonlight-hat` 카드가 하나다.
- 이름 붙인 버전 `검수 승인/2026-12-10-moonlight-hat/moonlight-hat/v2`, `.../v3` 를 저장해 두었다.
- `앱 화면` 페이지: 홈, 뽑기, 뽑기 상세, 보관함, 스타일(레이어 아바타), 공지. `컴포넌트` 페이지: 공용 컴포넌트.
- 승인 기준값은 공지에 맞췄다(하늘 안경 100 해피, 복숭아 가방 슈퍼레어, 달빛 모자 입은 모습 v3).

공지 확인 프로그램은 이 파일의 댓글을 읽는다. 이미지 검수 서버는 아직 예전 Tracky-designs 를 본다.
서버를 옮기려면 `tracky.json` 의 `file` 을 새 파일 키로 바꾸고, 새 파일을 읽을 수 있는 토큰을 넣고,
Figma 일정 댓글(`figma_roots`)을 새 파일에 다시 달아야 한다. 서버에서는 실행해 보지 않았다.

시연용으로 일부러 어긋나게 둔 값이 두 개다. 하늘 안경은 공지 100 해피, 게임 80 해피다.
복숭아 가방은 공지 슈퍼레어, 게임 레어다.

## 연습용 앱 화면

`Assets/App.unity` 는 세로 화면 앱이다. 상점 화면과 같은 아이템 에셋을 쓴다.
홈, 뽑기, 뽑기 상세, 보관함, 스타일, 공지 탭이 있고 편집 중에는 Inspector 의 Tab 으로 바꾼다.
플레이 중에는 버튼으로 이동한다. 공지 탭은 카드를 누르면 공지 그림이 앱 안에서 열린다.
공지 그림은 `Assets/App/Resources/Notices` 에 공지 사이트 그림을 복사해 둔 것이다.
사이트 공지를 고치면 이 그림도 다시 복사해야 한다.
스타일 탭의 아바타는 레이어를 아래에서 위로 쌓는다. 아이템마다 `category` 와 `wornSprite`
를 두고, 같은 분류는 한 벌만 입는다. 달빛 모자의 입은 모습은 시연용으로 v2 를 걸어 두었다.
그림은 `unity-shop/art/make_app_art.py` 로 다시 만들 수 있다.

팀 서버 전송(`unity_transfer.py`)은 위치 두 개만 받으므로 앱 화면 위치는 `manifest.json` 에
넣지 않았다. 공지 확인 프로그램을 서버에서 돌리려면 전송 프로그램이 아이템 이름, 등급, 가격도
보내도록 고쳐야 한다.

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
- 차예린: `tests/test_review_recheck.py` 가 위치 개수에 상관없이 돌도록 바뀌었다.
  `approval.from_payload` 의 입력 형식을 넘겨야 한다.
