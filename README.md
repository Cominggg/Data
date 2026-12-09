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

  **[→ comingg.com](https://comingg.com)**

</div>

## 소개

`coming-data`는 Coming의 데이터 파트로, 다음 역할을 담당합니다.

- KOPIS(공연예술통합전산망)에서 국내 공연 정보를 수집하고, MusicBrainz 아티스트 데이터와 매칭
- MusicBrainz에서 아티스트·멤버 정보를 수집
- setlist.fm에서 공연 완료 후 셋리스트를 수집
- Spotify에서 릴리즈(앨범/싱글)·트랙·커버와 아티스트 프로필 이미지를 수집
- 위 파이프라인을 APScheduler로 정기 실행하고, 백엔드(Spring)의 트리거 요청을 내부 API로 수신

## 기술 스택

| 분류 | 사용 기술 |
|---|---|
| 언어 | Python 3.9 |
| 스케줄러 | APScheduler |
| 내부 API 서버 | FastAPI + Uvicorn |
| DB 연동 | SQLAlchemy + psycopg2 (DML 전용, DDL은 백엔드 Flyway가 관리) |
| 테스트/린트 | pytest, pytest-cov, ruff |
| 배포 | Docker, GitHub Actions (CI/CD), GHCR |

## 수집 파이프라인

| 단계 | 수집 주기 | 진입점 |
|------|---------|--------|
| ① MusicBrainz 아티스트 | 초기 1회 | `run_initial_collect()` |
| ② 공연 상태 갱신 | 매일 00:00 | `run_concert_status_update()` |
| ③ 신규 공연 수집·매칭 | 매일 00:30 | `run_new_concert_collect()` |
| ④ 릴리즈 (앨범·트랙·커버) | 초기 + 매일 05:00 | `run_release_update()` |
| ⑤ 아티스트 이미지 | 매주 목 02:00 | `run_artist_image_update()` |
| ⑥ 로마자→한글 alias 변환 | 매주 목 03:00 | `run_ja_romanize_collect()` |
| ⑦ setlist.fm | 매일 06:00 (공연완료 대상) | `run_setlist_collect()` |
| ⑧ 포스터 R2 이전 | 신규 공연 저장 직후 + 매일 04:50 재시도 | `run_poster_migrate()` |

공연-아티스트 매칭은 ③ 단계 안에서 함께 수행됩니다. 전체 크론 목록은 [`scheduler.py`](scheduler.py)의 `_build_scheduler()`를 참고하세요.

## 외부 API 연동

| API | 엔드포인트 | Rate Limit | 비고 |
|-----|-----------|------------|------|
| KOPIS | `GET /openApi/restful/pblprfr` | 없음 | 주 1회 이상 권장 |
| MusicBrainz | `GET /ws/2/artist/` | 1 req/sec | 요청마다 1.1초 대기 |
| setlist.fm | `GET /rest/1.0/search/setlists` | - | `x-api-key`, `Accept: application/json` 헤더 필요 |
| Spotify Web API | `POST /api/token`, `GET /v1/artists/{id}`, `GET /v1/artists/{id}/albums`, `GET /v1/albums/{id}`, `GET /v1/search` | rolling 30초 윈도우 | Client Credentials Flow, 릴리즈·이미지 수집 |
| Discord Webhook | `POST {webhook_url}` | 웹훅당 분당 약 30건 | 신규 공연 알림, 미설정 시 생략 |
| Cloudflare R2 | `PutObject`·`DeleteObject` (S3 호환, boto3) | - | 공연 포스터 복사, R2 환경 변수 미설정 시 생략 |

## 레포지토리 구조

```
coming-data/
├── collectors/
│   ├── artist_image.py    # Spotify Web API 아티스트 프로필 이미지 수집
│   ├── kopis.py           # KOPIS API 수집
│   ├── kopis_url.py       # KOPIS http 이미지 주소 → https 변환
│   ├── ja_romanize.py     # sort_name 로마자 표기 → 한글 alias 규칙 변환
│   ├── musicbrainz.py     # MusicBrainz 아티스트·멤버 수집
│   ├── poster.py          # 공연 포스터 원본 → Cloudflare R2 복사
│   ├── release.py         # Spotify 릴리즈(앨범·싱글) + 트랙·커버 수집
│   ├── setlist.py         # setlist.fm 셋리스트 수집
│   └── spotify_client.py  # Spotify Client Credentials 토큰 발급·공통 요청
├── matchers/
│   └── artist_matcher.py  # alias 기반 phrase-matching 로직
├── notifier/
│   └── discord.py         # Discord Webhook 알림 (신규 공연 수집 결과)
├── db/
│   ├── connection.py      # SQLAlchemy 엔진·세션 설정
│   └── repository.py      # DB 저장 함수 (DML)
├── tests/                 # pytest 단위 테스트
├── docs/
│   └── pipeline.md        # 파이프라인 상세 로직·매칭 알고리즘
├── .claude/               # Claude Code 설정 (아래 "AI 협업 워크플로우" 참고)
│   ├── agents/            # data-implementer, write-tests 로컬 에이전트
│   ├── skills/            # data-review, test 로컬 스킬
│   ├── hooks/             # 훅 스크립트 (시크릿 차단, 편집 후 ruff·테스트)
│   └── settings.json      # 권한·훅·플러그인 등록
├── orca.yaml              # Orca 워크트리 setup (메인 체크아웃의 .env 복사)
├── scheduler.py           # APScheduler 진입점 (내부 API 서버도 함께 기동)
├── api.py                 # 내부 FastAPI 서버 — BE→Data 수집 트리거 (X-Internal-Secret 인증)
├── Dockerfile
└── pyproject.toml
```

## 시작하기

### 요구 사항

- Python 3.9 (`pyproject.toml`의 `requires-python = ">=3.9"`, CI·Docker도 3.9 사용)
- PostgreSQL — 테이블은 백엔드(Spring) Flyway가 만들므로 마이그레이션이 적용된 DB가 필요합니다
- 외부 API 키 — KOPIS, setlist.fm, Spotify, MusicBrainz User-Agent (Discord·R2는 선택)

### 설치

```bash
git clone https://github.com/Cominggg/Data.git coming-data
cd coming-data
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

### 환경 변수

`.env` 파일에 아래 이름의 값을 설정합니다 (값은 커밋하지 않습니다).

```
DB_HOST=
DB_PORT=
DB_NAME=
DB_USER=
DB_PASSWORD=
KOPIS_API_KEY=
MUSICBRAINZ_USER_AGENT=
SETLISTFM_API_KEY=
SPOTIFY_CLIENT_ID=
SPOTIFY_CLIENT_SECRET=
R2_ACCOUNT_ID=         # 포스터 R2 복사 — R2_* 와 IMAGE_PUBLIC_BASE_URL 중 하나라도 없으면 복사 생략
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET=
IMAGE_PUBLIC_BASE_URL=
INTERNAL_SECRET=       # 미설정 시 내부 API 요청이 모두 401
DISCORD_WEBHOOK_URL=   # 선택 — 미설정 시 알림 생략
API_HOST=              # 선택 — 내부 API 바인딩 호스트 (기본 0.0.0.0)
API_PORT=              # 선택 — 내부 API 포트 (기본 8000)
```

### 실행

```bash
# 초기 1회 수집 (아티스트 → KOPIS 매칭 → 릴리즈)
python scheduler.py init
# init 전용 플래그: --skip-artists / --force-artists / --skip-kopis / --skip-ja-romanize
#                  --skip-releases / --skip-artist-image / --skip-setlist / --log-file {경로}

# 상시 데몬 (APScheduler 크론 + 내부 API 서버, 기본 포트 8000)
python scheduler.py

# 단일 잡 즉시 실행
python scheduler.py run-job --job {concert-status-update|new-concert-collect|release-update|ja-romanize|artist-image|setlist|poster-migrate}

# 누락 이미지·릴리즈 재수집 (--skip-releases / --skip-artist-image 사용 가능)
python scheduler.py recover

# 단건 수집
python scheduler.py collect-release --artist-id {id}   # 아티스트 1명의 릴리즈
python scheduler.py collect-setlist                    # 공연완료 공연 셋리스트

# 포스터 R2 백필 (--dry-run: 대상·출처 도메인별 건수만 출력)
python scheduler.py migrate-posters [--limit N] [--dry-run]
```

## 테스트

```bash
pytest          # 단위 테스트 (통합 테스트 제외, 커버리지 출력)
ruff check .    # 린트
```

테스트는 [`tests/`](tests/)에 있고, `integration` 마커가 붙은 실제 DB·외부 API 테스트는 기본 실행에서 제외됩니다 (`pyproject.toml`).

## CI/CD

- **CI** ([`ci.yml`](.github/workflows/ci.yml)): main 대상 PR을 열 때와 PR 브랜치에 커밋을 push할 때 `ruff check .` + `pytest` 실행 (병합 뒤 main push에서는 CI를 다시 돌리지 않음)
- **CD** ([`cd.yml`](.github/workflows/cd.yml)): main 브랜치 push 시 Docker 이미지(`python:3.9-slim` 기반)를 빌드해 `ghcr.io/cominggg/coming-data:latest`로 푸시하고, SSH로 운영 서버에 접속해 GitHub Secrets 값으로 `data.env`를 갱신한 뒤 `docker compose pull data` · `up -d data`로 배포

## AI 협업 워크플로우

Claude Code 에이전트·스킬·훅으로 이슈부터 PR까지 진행합니다. 프로젝트 규칙은 [`CLAUDE.md`](CLAUDE.md)에 모여 있고, 아래 도구들이 그 규칙을 역할별로 나눠 강제합니다.

### 흐름

```
/issue → /plan-issue → data-implementer ∥ write-tests → /test → /data-review → /commit → /pr
```

| 단계 | 도구 | 하는 일 |
|------|------|--------|
| 이슈·브랜치 | `/issue` | GitHub 이슈 생성 + `{type}/#{번호}-...` 브랜치 체크아웃 |
| 계획 | `/plan-issue` | 이슈 체크리스트를 코드 현황과 대조하고, 남은 작업을 커밋 단위로 순서화 |
| 구현 | `data-implementer` 에이전트 | `collectors/`, `matchers/`, `db/`, `notifier/` 구현 |
| 테스트 작성 | `write-tests` 에이전트 | `tests/` 단위 테스트 작성 |
| 테스트 실행 | `/test` | 변경 파일과 매핑되는 테스트만 선별 실행, 실패 시 원인 분석 |
| 리뷰 | `/data-review` | 프로젝트 규칙 위반 검토 — 🔴 critical 0건이어야 커밋 |
| 커밋·PR | `/commit`, `/pr` | 컨벤션(`[{type}] 요약`)에 맞춘 커밋·PR 작성 |

`data-review`, `test` 스킬과 두 에이전트는 이 레포의 [`.claude/`](.claude/)에 포함돼 있습니다. [`settings.json`](.claude/settings.json)은 기능 브랜치 push만 허용하고 force push·main/develop 직접 push·원격 브랜치 삭제는 거부합니다. `/issue`, `/plan-issue`, `/commit`, `/pr`은 작성자의 전역 Claude Code 스킬이라 레포에는 없습니다.

### 에이전트 역할 분리와 병렬 실행

두 에이전트는 수정 가능한 디렉터리가 겹치지 않아 동시에 실행해도 충돌하지 않습니다.

| 에이전트 | 수정 가능 | 수정 금지 |
|---------|----------|----------|
| [`data-implementer`](.claude/agents/data-implementer.md) | `collectors/`, `matchers/`, `db/`, `notifier/`, (패키지 등록 시) `pyproject.toml` | `tests/`, 지시 없는 `scheduler.py`·`api.py` |
| [`write-tests`](.claude/agents/write-tests.md) | `tests/` | 구현 코드 전체 |

다음 중 하나라도 해당하면 병렬로 실행하고, 두 에이전트에 같은 함수 시그니처·동작 명세를 전달합니다.

- 새 public 함수(수집기·매처·DML)를 추가한다
- 구현 파일 2개 이상을 수정한다
- 새 테스트 파일이 필요하다

구현 파일 1개의 소규모 수정은 에이전트 없이 처리하거나 구현 → 테스트 순으로 순차 실행합니다.

### 코드 리뷰 (`/data-review`)

[체크리스트](.claude/skills/data-review/references/data-checklist.md)는 grep 자동 검사와 diff 기반 수동 검토로 나뉩니다.

- **DB**: DML만 허용, DDL 금지 (스키마는 백엔드 Flyway가 관리)
- **로깅**: `print` 금지, `logging.getLogger(__name__)` 사용
- **Python 3.9 문법**: `X | Y` 유니온·`match` 문 금지 — ruff `target-version`이 py311이라 린트로는 잡히지 않아 별도로 검사
- **외부 API**: MusicBrainz 1.1초 대기, setlist.fm 필수 헤더, Spotify 토큰은 공통 클라이언트로만 발급
- **환경변수·패키지**: 필수 키 미설정 시 모듈 로드 단계에서 `ValueError`, 선택 기능은 no-op, 신규 최상위 패키지의 `pyproject.toml` 등록

### 훅 ([`.claude/hooks/`](.claude/hooks/), 등록은 [`.claude/settings.json`](.claude/settings.json))

| 시점 | 대상 | 동작 |
|------|------|------|
| PreToolUse ([`block_secrets.py`](.claude/hooks/block_secrets.py)) | Read·Write·Edit·Grep·Bash | 파일명이 `.env`·`.env.*`·`.envrc`이거나 `.secret`·`credentials`를 포함하면 읽기·쓰기 모두 차단. Grep은 검색 경로와 glob, Bash는 명령의 각 토큰을 검사하고 따옴표·heredoc 안 문장은 제외 |
| PostToolUse ([`post_edit.py`](.claude/hooks/post_edit.py)) | `.py` 파일 Write·Edit | `ruff check --fix`(F401 미사용 import는 자동 삭제 안 함) + `ruff format` 후 관련 테스트 실행 — `tests/test_*.py` 수정 시 그 파일, 그 외엔 `tests/test_{모듈}*.py`. 실패하면 결과를 Claude에게 전달 |

Bash 훅은 실수 방지용입니다. 문자열 조립처럼 의도적으로 우회하는 명령까지 막지는 않습니다.

시크릿이 대화 기록에 남지 않도록 읽기도 막습니다. 따라서 Claude는 `.env` 내용을 직접 볼 수 없으므로, 환경변수 문제는 변수 이름을 알려주면 사용자가 값을 확인하는 방식으로 디버깅합니다.

### 레포 간 작업 (Orca 오케스트레이션)

여러 레포에 걸친 계약 변경은 Specification 레포의 조율 세션이 진행합니다.
조율 세션은 G0(기획)·G1(계약)·G2(결과)·G3(배포) 승인 게이트마다 사용자 확인을 받습니다.
레포별 구현·리뷰·QA·PR은 워크트리마다 분리된 워커가 맡습니다.
이 레포의 [`orca.yaml`](orca.yaml)(워크트리 setup)과 [`.claude/settings.json`](.claude/settings.json)(권한·훅)이 Data 워커의 작업 환경을 정합니다.
워커는 배정된 워크트리에서만 작업하고, 커밋까지만 하며 push·PR은 지시가 있을 때만 합니다.

### 사용 플러그인

[`.claude/settings.json`](.claude/settings.json)의 `enabledPlugins` 기준입니다.

| 플러그인 | 용도 | 상태 |
|---------|------|------|
| `ponytail` | 최소한의 코드로 작성하게 하는 "lazy senior dev" 모드 (플러그인 README 기준) | 사용 |
| `humanize-korean` | AI가 쓴 한글의 번역투·기계적 문체를 윤문 (작성자의 개인 플러그인) | 이 레포에서 끔 |
| `diagram-design` | 아키텍처·플로우차트 등 다이어그램을 HTML·SVG로 생성 (작성자의 개인 플러그인) | 이 레포에서 끔 |

## 관련 레포지토리

- [Backend](https://github.com/Cominggg/Backend) — Spring Boot API 서버
- [Frontend](https://github.com/Cominggg/Frontend) — 웹 클라이언트
- [Specification](https://github.com/Cominggg/Specification) — ERD·API 명세

## License

MIT © [You-Hyuk](https://github.com/You-Hyuk)
