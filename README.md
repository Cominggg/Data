<div align="center">
  <img src=".github/logo.png" alt="Coming" width="180" />

  <br />
  <br />

  **Jpop 아티스트 내한 공연 정보 통합 플랫폼**

  KOPIS·MusicBrainz·setlist.fm·Spotify 데이터를 수집·매칭해 적재하는 데이터 파이프라인 — Claude Code 서브에이전트·스킬 워크플로우로 개발 전 과정을 진행한 1인 프로젝트입니다.

  <br />

  [![Python](https://img.shields.io/badge/Python-3.9-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
  [![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](api.py)
  [![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
  [![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)](Dockerfile)
  [![CI](https://img.shields.io/github/actions/workflow/status/Cominggg/Data/ci.yml?style=flat-square&logo=githubactions&logoColor=white&label=CI)](https://github.com/Cominggg/Data/actions/workflows/ci.yml)
  [![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)

  <br />

  **[→ www.comingg.com](https://www.comingg.com)**

</div>

---

## 소개

Coming은 Jpop 아티스트의 내한 공연·음악 발매 정보를 한곳에서 보고, 아티스트 팔로우·공연 캘린더·별점·커뮤니티를 쓸 수 있는 서비스입니다. 이 레포는 그 데이터를 채우는 파이프라인입니다.

- KOPIS 공연을 수집해 아티스트와 매칭하고, MusicBrainz·Spotify·setlist.fm에서 아티스트·릴리즈·셋리스트를 모읍니다.
- APScheduler로 매일·매주 정기 실행하고, 백엔드(Spring)의 수집 요청은 내부 API(FastAPI)로 받습니다.
- DB 스키마는 백엔드 Flyway가 관리하므로 이 레포는 DML만 사용합니다.

서비스: **[웹 https://www.comingg.com](https://www.comingg.com)**

---

## 수집 파이프라인

| 잡 | 주기 | 하는 일 |
|----|------|--------|
| MusicBrainz 아티스트 | 초기 1회 | `country=JP`·`tag=j-pop` 아티스트의 이름·alias·멤버·데뷔일 수집 |
| 공연 상태 갱신 | 매일 00:00 | 공연 시작·종료일과 오늘(KST)을 비교해 `UPCOMING`/`ONGOING`/`ENDED` 갱신 |
| 신규 공연 수집·매칭 | 매일 00:30 | KOPIS 신규·수정 공연을 증분 조회하고, 공연 제목과 아티스트 alias를 매칭해 관리자 검수 대기(`concert_artist_candidate`)로 저장 |
| 릴리즈 | 초기 + 매일 05:00 | Spotify 앨범·싱글·트랙·커버 수집 (이미 저장된 앨범은 상세 조회 생략) |
| 아티스트 이미지 | 매주 목 02:00 | Spotify 아티스트 프로필 이미지 수집 |
| 로마자→한글 alias | 매주 목 03:00 | `sort_name` 로마자 표기를 규칙으로 한글 alias로 변환 |
| setlist.fm | 매일 06:00 | 공연완료 공연의 setlist.fm 매핑(`setlist_fm_id`) 저장 — 약관상 트랙은 저장하지 않음 |
| 포스터 R2 이전 | 신규 공연 저장 직후 + 매일 04:50 | 공연 포스터 원본을 Cloudflare R2로 복사하고 `poster_url` 교체 |

- **매칭**: 공연 제목(`prfnm`)을 정규화한 뒤 alias와 구문(phrase) 일치를 검사합니다. 단어 경계를 보장하고, 아티스트별로 가장 긴 alias를 채택합니다. 알고리즘 상세는 [`docs/pipeline.md`](docs/pipeline.md)에 있습니다.
- **내부 API** ([`api.py`](api.py), `X-Internal-Secret` 인증): 백엔드가 공연 단건 수집(`POST /collect/concert`)·아티스트 릴리즈 수집·셋리스트 수집·MBID 아티스트 등록을 트리거하고, MusicBrainz·KOPIS 검색(`GET /search/*`)을 호출합니다.
- 전체 크론은 [`scheduler.py`](scheduler.py)의 `_build_scheduler()`에 있습니다.

### 외부 API

| API | 엔드포인트 | Rate Limit | 비고 |
|-----|-----------|------------|------|
| KOPIS | `GET /openApi/restful/pblprfr` | 없음 | 주 1회 이상 권장 |
| MusicBrainz | `GET /ws/2/artist/` | 1 req/sec | 요청마다 1.1초 대기 |
| setlist.fm | `GET /rest/1.0/search/setlists` | - | `x-api-key`, `Accept: application/json` 헤더 필요 |
| Spotify Web API | `POST /api/token`, `GET /v1/artists/{id}`, `GET /v1/artists/{id}/albums`, `GET /v1/albums/{id}`, `GET /v1/search` | rolling 30초 윈도우 | Client Credentials Flow, 릴리즈·이미지 수집 |
| Discord Webhook | `POST {webhook_url}` | 웹훅당 분당 약 30건 | 신규 공연 알림, 미설정 시 생략 |
| Cloudflare R2 | `PutObject`·`DeleteObject` (S3 호환, boto3) | - | 공연 포스터 복사, R2 환경 변수 미설정 시 생략 |

---

## 기술 스택

| 분류 | 사용 기술 |
|---|---|
| 언어 | Python 3.9 |
| 스케줄러 | APScheduler |
| 내부 API 서버 | FastAPI + Uvicorn |
| DB 연동 | SQLAlchemy + psycopg2 (DML 전용) |
| 외부 연동 | requests, boto3 (Cloudflare R2) |
| 테스트/린트 | pytest, pytest-cov, ruff |
| 배포 | Docker, GitHub Actions (CI/CD), GHCR |

---

## 구조

```
coming-data/
├── collectors/
│   ├── kopis.py           # KOPIS 공연 수집
│   ├── kopis_url.py       # KOPIS http 이미지 주소 → https 변환
│   ├── musicbrainz.py     # MusicBrainz 아티스트·멤버 수집
│   ├── release.py         # Spotify 릴리즈(앨범·싱글)·트랙·커버 수집
│   ├── artist_image.py    # Spotify 아티스트 프로필 이미지 수집
│   ├── setlist.py         # setlist.fm 셋리스트 수집
│   ├── poster.py          # 공연 포스터 원본 → Cloudflare R2 복사
│   ├── ja_romanize.py     # 로마자 표기 → 한글 alias 규칙 변환
│   └── spotify_client.py  # Spotify 토큰 발급·공통 요청
├── matchers/
│   └── artist_matcher.py  # alias 기반 phrase-matching
├── notifier/
│   └── discord.py         # Discord Webhook 알림
├── db/
│   ├── connection.py      # SQLAlchemy 엔진·세션 설정
│   └── repository.py      # DB 저장 함수 (DML)
├── tests/                 # pytest 단위 테스트
├── docs/pipeline.md       # 파이프라인 상세 로직·매칭 알고리즘
├── scheduler.py           # APScheduler 진입점 (내부 API 서버도 함께 기동)
├── api.py                 # 내부 FastAPI 서버 — 백엔드 → Data 수집 트리거
├── orca.yaml              # Orca 워크트리 setup
├── Dockerfile
└── pyproject.toml
```

---

## 시작하기

### 요구 사항

- Python 3.9
- PostgreSQL — 테이블은 백엔드 Flyway가 만들므로 마이그레이션이 적용된 DB가 필요합니다
- 외부 API 키: KOPIS, setlist.fm, Spotify, MusicBrainz User-Agent (Discord·R2는 선택)

### 환경 변수

루트 `.env`에 아래 이름의 값을 설정합니다(값은 커밋하지 않습니다).

- 필수: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `KOPIS_API_KEY`, `MUSICBRAINZ_USER_AGENT`, `SETLISTFM_API_KEY`, `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` (DB·KOPIS·MusicBrainz·setlist.fm은 미설정 시 기동 단계에서 `ValueError`)
- 내부 API: `INTERNAL_SECRET` (미설정 시 요청이 모두 401), `API_HOST`, `API_PORT` (선택, 기본 `0.0.0.0`·`8000`)
- 포스터 R2 복사: `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `IMAGE_PUBLIC_BASE_URL` (하나라도 없으면 복사 생략)
- 알림: `DISCORD_WEBHOOK_URL` (선택)

### 실행

```bash
git clone https://github.com/Cominggg/Data.git coming-data && cd coming-data
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python scheduler.py init                           # 초기 1회 수집 (아티스트 → KOPIS 매칭 → 릴리즈)
python scheduler.py                                # 상시 데몬 (APScheduler 크론 + 내부 API 서버)
python scheduler.py collect-release --artist-id {id}  # 단건 수집 (아티스트 1명의 릴리즈)
```

<details>
<summary>그 밖의 명령과 플래그</summary>

```bash
# init 전용 플래그
python scheduler.py init --skip-artists --force-artists --skip-kopis --skip-ja-romanize \
  --skip-releases --skip-artist-image --skip-setlist --log-file {경로}

# 단일 잡 즉시 실행
python scheduler.py run-job --job {concert-status-update|new-concert-collect|release-update|ja-romanize|artist-image|setlist|poster-migrate}

python scheduler.py recover                        # 누락 이미지·릴리즈 재수집 (--skip-releases / --skip-artist-image)
python scheduler.py collect-setlist                # 공연완료 공연 셋리스트 수집
python scheduler.py migrate-posters [--limit N] [--dry-run]   # 포스터 R2 백필 (--dry-run: 대상·출처 도메인별 건수만)
```

</details>

---

## 테스트

```bash
pytest          # 단위 테스트 (통합 테스트 제외, 커버리지 출력)
ruff check .    # 린트
```

테스트는 [`tests/`](tests/)에 있고, 실제 DB·외부 API가 필요한 `integration` 마커 테스트는 기본 실행에서 제외됩니다([`pyproject.toml`](pyproject.toml)).

---

## CI/CD · 배포

- **CI** ([`ci.yml`](.github/workflows/ci.yml)): `main` 대상 PR을 열 때와 PR 브랜치에 커밋을 push할 때 `ruff check .` + `pytest`를 실행합니다. 병합 뒤 `main` push에서는 CI를 다시 돌리지 않습니다.
- **CD** ([`cd.yml`](.github/workflows/cd.yml)): `main` push 시 `python:3.9-slim` 기반 Docker 이미지를 빌드해 `ghcr.io/cominggg/coming-data:latest`로 push합니다.
- 이어서 SSH로 운영 서버에 접속해 GitHub Secrets 값으로 `data.env`를 갱신하고, `docker compose pull data` · `up -d data`로 배포합니다.

---

## AI 협업

프로젝트 규칙은 [`CLAUDE.md`](CLAUDE.md)에 모여 있고, 아래 스킬·에이전트가 단계별로 그 규칙을 적용합니다.

| 단계 | 스킬·에이전트 |
|------|--------------|
| 계획 | `/issue`, `/plan-issue` (작성자의 전역 스킬) |
| 구현 | [`data-implementer`](.claude/agents/data-implementer.md) |
| 테스트 | [`write-tests`](.claude/agents/write-tests.md), [`/test`](.claude/skills/test/SKILL.md) |
| 리뷰 | [`/data-review`](.claude/skills/data-review/SKILL.md) |
| PR | `/commit`, `/pr` (작성자의 전역 스킬) |

`data-implementer`와 `write-tests`는 수정 범위가 겹치지 않아 병렬로 실행합니다. 실행 순서, 병렬 실행 기준, 훅, 리뷰 체크리스트는 [`CLAUDE.md`](CLAUDE.md)와 [`.claude/`](.claude/)에 있습니다.

### 사용 플러그인

- [Ponytail](https://github.com/DietrichGebert/ponytail): 가장 단순한 해법을 택하게 하는 코딩 모드 — [`.claude/settings.json`](.claude/settings.json)에서 적용 중

### 레포 간 작업

여러 레포에 걸친 변경은 Specification 레포의 조율 세션이 G0(기획)·G1(계약)·G2(결과)·G3(배포) 게이트로 진행하고, 레포별 구현·리뷰·PR은 워크트리마다 분리된 워커가 맡습니다. 이 레포의 [`orca.yaml`](orca.yaml)이 Data 워커의 워크트리 환경(`.env` 복사)을 준비합니다.

---

## 관련 레포지토리

| 레포 | 설명 |
|------|------|
| [Backend](https://github.com/Cominggg/Backend) | Spring Boot API 서버 |
| [Frontend](https://github.com/Cominggg/Frontend) | 웹 클라이언트 |
| [App](https://github.com/Cominggg/App) | 모바일 앱 |
| [Specification](https://github.com/Cominggg/Specification) | ERD·API 명세 |

---

## License

이 프로젝트는 [MIT License](LICENSE)를 따릅니다.

## Contact

| 채널 | 링크 |
|------|------|
| GitHub | [You-Hyuk](https://github.com/You-Hyuk) |
| Blog | [velog.io/@youhyuk_](https://velog.io/@youhyuk_/posts) |
