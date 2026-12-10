# mock/ 달빛 모자 시연용 샘플 데이터

12월 10일 체크인 시연에서 쓰는 샘플입니다. 담당은 조혜린 (`thumbnail-fixtures`)

시연 내용을 한 줄로 쓰면 이렇습니다. 상점 목록에 이전 썸네일이 남아 있는 것(미반영)을 찾아내고, 이미지를 교체한 뒤 같은 화면에서 반영 완료로 바뀌는 것을 보여줍니다.

## 서비스 용어

샘플은 포켓트윈의 실제 용어를 따릅니다. 화면과 문서에서 같은 말을 쓰기 위한 기준입니다.

| 항목 | 표기 | 상태 |
|---|---|---|
| 화폐 | 해피 | 확인됨 |
| 아이템 등급 | 노멀 `N` / 레어 `R` / 슈퍼레어 `SR` | 확인됨 |
| 화면 이름 | 상점 목록, 상점 상세 | 확인됨 |

화폐와 등급 명칭은 `shop-catalog.json`의 `currency`와 `rarity_labels`에 있습니다. 화면에 직접 적지 마세요. 용어가 바뀌면 이 파일 한 곳만 고치면 됩니다.

아이템 이름(달빛 모자, 딸기 리본 등)은 가상이라 그대로 두어도 됩니다.

### 실제 상점 화면과의 차이

포켓트윈의 실제 상점은 뽑기 화면입니다. 상단에 카테고리 탭(스페셜 SHOP, 모아모아 SHOP 등)이 있고 중앙에 코코롱과 코코리움 미리보기가 있습니다. 믹스 코디와 확률 확인 버튼이 있고 하단에 뽑기 실행 버튼이 있습니다. 지금까지 출시된 아이템을 한눈에 보는 화면은 별도의 아이템 카탈로그 메뉴입니다.

이 샘플의 6칸 그리드는 그 구조를 단순화한 것입니다. 이번 시연의 목적은 여러 위치 중 하나만 구버전이 남은 상태를 찾아내는 것이라, 상점 UI를 그대로 재현하지 않았습니다. 실제 화면 구조를 반영하는 일은 이번 범위 밖입니다.

## 파일 구조

```
mock/
├── hat-v1.svg            이전 승인본 (오른쪽 별)    수정 금지, 비교 기준
├── hat-v2.svg            현재 승인본 (왼쪽 초승달)  수정 금지, 판정 기준
├── change.json           변경 내역 (이전본에서 승인본으로, 변경 필드, 근거 링크)
├── surfaces.json         검사 위치 정의 (shop-list, shop-detail)
├── shop-catalog.json     상점 목록 구성과 서비스 용어
├── expected.json         테스트 기대값 (판정에 쓰지 않음)
├── fixture.py            샘플 상태 전환 스크립트
├── preview.html          샘플 확인용 페이지
├── README.md             이 문서
├── observed/             상점이 실제로 읽는 이미지, 교체 대상
│   ├── shop-list.svg       첫 검사 = hat-v1 사본 (미반영)
│   └── shop-detail.svg     첫 검사 = hat-v2 사본 (반영 완료)
├── shop/                 이웃 아이템 5종
│   ├── ribbon.svg
│   ├── dress.svg
│   ├── shoes.svg
│   ├── bag.svg
│   └── glasses.svg
└── cases/                판정 검증용 케이스
    ├── renamed.svg         이름만 다른 동일 그림    match
    ├── unrelated.svg       무관한 그림              review
    └── broken.svg          손상되어 렌더링 불가      review
```

## observed/ 를 따로 둔 이유

처음 구조에서는 이전 승인본과 상점 목록 이미지가 둘 다 `hat-v1.svg`를 가리켰습니다. 그 상태로 목록 교체를 시연하면 `hat-v1.svg`를 덮어쓰게 됩니다. 비교 기준인 이전본이 사라져 재검사가 깨지고 초기화도 안 되니 시연을 두 번 돌릴 수 없습니다.

그래서 상점이 실제로 읽는 이미지를 `observed/` 아래 독립 복사본으로 분리했습니다. 교체는 `observed/shop-list.svg`의 내용만 바꾸고 `hat-v1.svg`와 `hat-v2.svg`는 그대로 남습니다. 경로가 바뀌지 않으므로 `surfaces.json`의 `observed_path`도 그대로입니다.

## 상점 목록 화면 (shop-catalog.json)

상점 목록은 아이템 카드 6개가 깔린 그리드입니다. 검수 대상은 달빛 모자 한 건이고 나머지 5개는 항상 올바른 썸네일을 보여주는 이웃 아이템입니다.

```
딸기 리본 R     민트 원피스 SR   라벤더 구두 R
달빛 모자 SR    복숭아 가방 R    하늘 안경 N
   ↑ 검수 대상
```

`shop-catalog.json`에서 `under_review: true` 인 항목이 검수 대상입니다. 달빛 모자의 `thumbnail`만 `observed/shop-list.svg`를 가리키고 나머지 5개는 `shop/` 아래 고정 파일을 가리킵니다.

6개로 깔아둔 이유가 있습니다. 아이템 한 장만 보여주면 이미지 두 개를 비교한다는 것으로만 읽힙니다. 6개 중 하나만 구버전이 남은 화면이라야 눈으로는 찾기 어렵다는 문제가 드러나고, 그게 이 에이전트가 필요한 이유입니다.

교체를 실행하면 그리드에서 달빛 모자 카드만 별에서 초승달로 바뀌고 나머지 5개는 그대로입니다.

## 경로 규약

샘플 JSON 안의 이미지 경로는 해당 JSON이 있는 폴더(`mock/`) 기준 상대 경로입니다. `AGENTS.md` 규약을 따릅니다.

| | 값 |
|---|---|
| `previous_path` | `hat-v1.svg` |
| `approved_path` | `hat-v2.svg` |
| `shop-list` 의 `observed_path` | `observed/shop-list.svg` |
| `shop-detail` 의 `observed_path` | `observed/shop-detail.svg` |

상대 경로라서 파일시스템에서 읽어도 되고 정적 호스팅에서 URL로 읽어도 동일하게 동작합니다.

## 시연 조작

```bash
python mock/fixture.py status     # 현재 상태 확인
python mock/fixture.py replace    # 목록 썸네일을 승인본 내용으로 교체
python mock/fixture.py reset      # 첫 검사 상태로 초기화
```

Mac과 Windows에서 모두 동일하게 동작합니다. 셸 명령으로는 아래와 같습니다.

```bash
cp mock/hat-v2.svg mock/observed/shop-list.svg   # replace
cp mock/hat-v1.svg mock/observed/shop-list.svg   # reset
```

`status`는 각 파일의 해시 앞 12자리와 함께 이전 승인본인지 현재 승인본인지 어느 쪽과도 다른지를 출력합니다. 교체가 실제로 됐는지 확인할 때 쓰세요.

## 샘플 확인용 페이지

샘플이 어떻게 그려지는지 보려면 저장소를 띄우고 `preview.html`을 엽니다.

```bash
python -m http.server 8080
# http://127.0.0.1:8080/mock/preview.html
```

`replace` 후 새로고침하면 그리드에서 달빛 모자 카드만 바뀝니다. 판정은 표시하지 않고 이미지와 라벨만 보여줍니다.

## 기대 결과

| 위치 | 첫 검사 | 목록 교체 후 재검사 |
|---|---|---|
| `shop-list` 상점 목록 | `mismatch` 미반영 (오른쪽 별) | `match` 반영 완료 (왼쪽 초승달) |
| `shop-detail` 상점 상세 | `match` 반영 완료 (왼쪽 초승달) | `match` 반영 완료 (왼쪽 초승달) |

두 위치 모두 등급은 `SR`이고 교체 전후로 바뀌지 않습니다.

## 판정 검증용 케이스

비교와 판정 담당자가 쓰는 항목입니다. `compare_thumbnail`의 `observed_path`에 아래 경로를 넣어 검증합니다. `previous_path`와 `approved_path`는 위 규약 값을 그대로 씁니다.

| 케이스 | `observed_path` | 기대 상태 | 표시 |
|---|---|---|---|
| 1. 경로 유지 교체 | `observed/shop-list.svg` (replace 후) | `match` | 반영 완료 |
| 2. 이름만 다른 동일 그림 | `cases/renamed.svg` | `match` | 반영 완료 |
| 3. 두 승인본과 모두 다름 | `cases/unrelated.svg` | `review` | 확인 필요 |
| 4. 읽을 수 없는 파일 | `cases/broken.svg` | `review` | 확인 필요 |
| 5. 파일 없음 | `cases/does-not-exist.svg` | `review` | 확인 필요 |
| 6. 화면 밖에 요소가 있는 변형 | `cases/offcanvas.svg` | `match` | 반영 완료 |
| 7. 사람이 구분할 수 없는 색 차이 | `cases/tiny-color.svg` | `review` | 확인 필요 |

2번이 `match`여야 하는 이유는 판정이 파일명이나 경로가 아니라 이미지 내용으로 이뤄져야 하기 때문입니다. 2번이 `mismatch`로 나오면 파일명을 보고 있다는 뜻입니다.

4번과 5번이 `mismatch`가 아니라 `review`인 이유는 읽을 수 없는 파일을 미반영이라고 단정할 근거가 없기 때문입니다. 모르는 것은 사람에게 넘깁니다.

6번은 알려진 오판입니다. 승인본 바깥에 요소를 그려두면 256 픽셀로 렌더링할 때 잘려서 승인본과 픽셀이 같아지고, 파일이 다른데도 반영 완료가 됩니다. 기대값을 `match`로 적어둔 것은 지금 동작을 묶어 두기 위해서이고 맞는 판정이라는 뜻이 아닙니다. 비교 해상도를 고쳐 결과가 바뀌면 테스트가 깨지고 그때 기대값을 의식적으로 고치게 됩니다.

7번은 달 색을 1단계만 바꾼 파일입니다. 사람이 구분할 수 없는 차이도 완료로 단정하지 않고 사람에게 넘기는지 확인합니다.

6번과 7번의 배경은 [LIMITS.md](../LIMITS.md)에 정리했습니다.

`expected.json`에 같은 내용이 기계가 읽는 형태로 들어 있습니다. 테스트 기대값으로만 쓰고 판정 로직이 이 파일을 참조하면 안 됩니다.

## 주의

- `hat-v1.svg`와 `hat-v2.svg`는 비교 기준입니다. 어떤 경우에도 덮어쓰지 마세요.
- `broken.svg`는 의도적으로 손상시킨 파일입니다. 잘린 SVG 조각이라 렌더링에 실패합니다. 고치지 마세요.
- 시연을 다시 돌리기 전에 항상 `reset`을 실행하세요.
