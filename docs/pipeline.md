# 수집 파이프라인 상세

> ERD: https://github.com/Cominggg/Specification/blob/main/spec/erd.md

## ① MusicBrainz 아티스트 수집 (초기 1회)

- 조건: `country=JP`, `tag=j-pop`
- 이름·alias(한/영/일)·url-rels·멤버 구성·데뷔일 저장
- 멤버 구성: `relations` 배열에서 `type: "member of band"` 파싱, `ended` 필드로 전·현 멤버 구분
- 데뷔일: `life-span.begin` 저장 (없으면 null 허용)

## ② 릴리즈 수집 (초기 + 매일 05:00 갱신)

- 소스: Spotify Web API (`collectors/release.py`) — MusicBrainz release-group·Cover Art Archive는 사용하지 않는다
- 대상: 공연 매칭(`concert_artist`)이 있고 `artist_url`에 Spotify 아티스트 URL을 보유한 아티스트
- `GET /v1/artists/{id}/albums`(`include_groups=album,single`, `market=JP`)로 앨범 ID 목록 조회 → `GET /v1/albums/{id}`로 상세·트랙 수집 (compilation 제외)
- 증분 수집: DB에 캐시된 Spotify album total과 같으면 1콜로 종료, 이미 저장된 `spotify_id`는 상세 조회 생략
- 저장: `release_group`에 `spotify_id` 기준 `ON CONFLICT DO UPDATE`
- 앨범 커버: Spotify `images[0].url`, 이미지 없으면 null 허용
- 발매일: `YYYY-MM-DD` 형식만 저장, 부분 날짜(`YYYY`·`YYYY-MM`)는 null

## ③ KOPIS 수집 (매일: 상태 갱신 00:00 / 신규 공연 탐지 00:30)

- 조건: `visit=Y`, `genrenm=대중음악(GGGA)`
- 저장 전 `has_match()`로 alias 매칭 공연만 필터링하여 저장 (비매칭 공연은 DB에 저장하지 않음)
- 저장: `prfnm`, `prfcast`, 날짜, 장소, `updatedate`, `relates`(예매처 링크, 없으면 빈 배열)
- 기존 공연과의 연결(`save_concerts`): 공연명·시작일·종료일이 모두 같고 `kopis_id`가 없으며 `EXCLUDED`·`CANCELLED`가 아닌 공연이 있으면 새로 저장하지 않고 그 공연의 `kopis_id`·`kopis_update_date`만 채운다. 그 밖에는 새로 저장한다
- 중복 의심(`get_duplicate_suspects`): 신규 공연 탐지에서 새로 저장한 공연마다, `kopis_id`가 없고 `EXCLUDED`·`CANCELLED`가 아닌 공연 중 같은 아티스트가 `concert_artist`로 연결돼 있고 기간이 하루라도 겹치는 공연을 찾아 신규 공연 Discord 알림에 ID·공연명·기간을 덧붙인다. 조회가 실패하면 "중복 의심 조회 실패 — 직접 확인 필요"를 붙이고, Discord가 알림을 거부하면 상태 코드와 공연명을 로그로 남긴다(재시도 없음). 조회·알림이 실패해도 수집은 계속한다
- 상태 갱신(`run_concert_status_update`): KOPIS 호출 없이 `start_date`·`end_date`와 오늘(KST)을 비교해 `UPCOMING`/`ONGOING` 공연을 `UPCOMING`/`ONGOING`/`ENDED`로 갱신한다. 공연 취소(`CANCELLED`)는 어드민이 수동으로 변경한다
- 신규 공연 탐지(`run_new_concert_collect`)는 마지막 수집일 이후 등록·수정된 공연만 증분 조회하며, 완료 후 ④ 매칭까지 같은 잡 안에서 수행한다

## ④ 공연-아티스트 매칭

- 매칭 대상: `concert.title`(KOPIS `prfnm`)만 사용한다 — `prfcast`는 매칭에 쓰지 않는다
- 매칭 방식(`matchers/artist_matcher.py`): 정규화 후 구문(phrase) 일치
  - 단일 단어 alias: 정규화된 title token set에서 완전 일치
  - 다중 단어 alias: 공백 padding 기반 구문 포함 검사 (단어 경계 보장)
  - artist_id별로 가장 긴 매칭 alias를 채택해 특이도를 최대화하며, 복수 아티스트가 매칭되면 모두 반환
- rapidfuzz는 사용하지 않는다 (매칭 정확도 문제로 제거됨) — 신뢰도(HIGH/LOW) 등급 구분 없이 모든 매칭을 동일하게 처리한다
- `has_match()`(저장 전 boolean 필터)와 `match_concert()`(concert_id·artist_id 페어 반환)는 동일한 phrase-matching 로직을 공유한다
- 저장 대상은 수집 경로에 따라 갈린다:
  - 자동 배치 수집(`run_new_concert_collect`, 매일): 매칭 결과를 `concert_artist_candidate`(관리자 검수 대기)에 저장
  - 단건 API 수집(`collect_and_save_concert`, BE가 `api.py`로 트리거): 매칭 결과를 `concert_artist`에 즉시 저장 (검수 없음)

### concert_artist_candidate 테이블

Data는 `concert_id`, `artist_id`만 INSERT(`ON CONFLICT (concert_id, artist_id) DO NOTHING`)한다. `status`(기본값 `PENDING`) 등 나머지 컬럼은 DB 기본값이며 검수 승인/거절은 BE가 처리한다.

## ⑤ setlist.fm 수집 (매일 06:00, 공연완료 상태 대상)

- 대상: `prfstate=공연완료` 중 setlist 매핑이 없는 공연 (조회 후 7일간 재조회 안 함)
- setlist.fm 약관(사본 보관 금지)에 따라 트랙은 저장하지 않고 공연↔`setlist_fm_id` 매핑만 저장한다
- 데이터 미존재 시 빈 상태 유지
- 같은 `setlist_fm_id` 재매칭 시 `collected_at`(매칭 시각)만 갱신한다

## ⑥ 포스터 R2 이전 (신규 저장 직후 + 매일 04:50 재시도)

> 계약: [Specification pipeline.md "포스터 R2 이전"](https://github.com/Cominggg/Specification/blob/main/spec/data/pipeline.md)

- 대상: `poster_url IS NOT NULL AND poster_url <> '' AND poster_url NOT LIKE '{IMAGE_PUBLIC_BASE_URL}/%'` (상태 무관, 숨김 포함), `id` 오름차순
- 시점: `save_concerts`가 새로 넣은 행(`_new_concert_id`)은 배치·단건 수집 직후 바로 복사, 나머지·실패분은 매일 04:50 `run_poster_migrate`, 기존 공연은 CLI `migrate-posters` 1회
- 내려받기(`collectors/poster.py`): KOPIS http 주소는 https로 바꿔 요청(KOPIS가 기본 UA를 400으로 거부해 `User-Agent` 지정), 리다이렉트 허용, `image/jpeg|png|webp|gif`(`image/jpg`는 jpeg로 취급, `application/octet-stream`은 파일 시그니처로 판별하고 안 되면 실패)·10MB 이하만, 연결부터 끝까지 합계 30초
- 저장: `concerts/posters/data/{concert_id}/{UUID}.{ext}`, 원본 바이트·`Content-Type` 그대로
- 갱신: `UPDATE ... WHERE id = :id AND poster_url = :old`, 0건이면 올린 객체 삭제. 실패는 원본 유지·로그만 남기고 다음 날 재시도
- 속도: 1건씩 순차, 건 사이 0.2초. R2 환경 변수가 없으면 경고만 남기고 건너뜀
- 공연 상세 이미지(`styurls`)는 수집하지 않는다 (`concert_image`에 쓰지 않음, 기존 행은 그대로)
