<div align="center">

# 🛡️ SCAManager

**GitHub push·PR 마다 정적 분석 + Claude AI 리뷰 — 점수화·알림·게이트.**

[![CI](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml)
[![CodeQL](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml)
[![pylint](https://img.shields.io/badge/pylint-9.99%2F10-brightgreen?style=flat-square&logo=python&logoColor=white)](src/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-yellow?style=flat-square)](LICENSE)

[🇺🇸 English](README.md) · [동작 방식](#동작-방식) · [먼저 써 보기](#github-을-건드리지-않고-먼저-써-보기) · [점수](#점수는-어떻게-매겨지나요) · [게이트](#게이트) · [배포](#배포)

</div>

SCAManager 는 GitHub 저장소를 지켜봅니다. 누군가 커밋을 푸시하거나 Pull Request 를 열면, 변경된
파일에 정적 분석기를 돌리고 Claude 에게 diff 리뷰를 맡깁니다. 그 결과를 합쳐 100점 만점의 점수
하나로 만들고, 결과를 알려 드립니다. 원하신다면 그 점수에 따라 직접 행동하게 할 수도 있습니다 —
PR 승인, 변경 요청, squash 머지까지 맡길 수 있습니다.

**직접 운영하는 도구입니다.** 가입할 서비스도, 만들 계정도 없습니다. 노트북이든 서버든 본인의
Railway 프로젝트든 원하는 곳에서 돌아가며, GitHub 과 Anthropic 에는 **본인의 자격증명**으로
접속합니다. Claude 사용료도 본인 Anthropic 계정에 청구됩니다.

**이런 분께 맞습니다.** GitHub 에서 PR 을 리뷰하시고, 모든 PR 에 일관된 2차 의견을 받고 싶지만,
그러자고 코드를 남의 호스팅 서비스에 넘기고 싶지는 않은 경우입니다.

<div align="center">

<!-- 재생성 / regenerate: py -3 scripts/capture_readme_hero.py -->
![SCAManager 대시보드](docs/readme/dashboard.ko.png)

<sub>7일치 이력을 미리 넣어 둔 로컬 인스턴스입니다 — 처음 띄웠을 때 보이는 화면은 아닙니다.
AI 비용 카드가 0 인 것은 시드 데이터가 실제 API 를 호출하지 않았기 때문입니다.</sub>

</div>

## 동작 방식

```mermaid
flowchart LR
    push(["GitHub 푸시<br/>또는 Pull Request"]) -->|서명된 웹훅| app["SCAManager"]
    app --> static["정적 분석기<br/>변경된 파일만"]
    app --> claude["Claude<br/>diff 리뷰"]
    static --> score{{"100점 만점 점수<br/>와 등급"}}
    claude --> score
    score --> store[("본인의 PostgreSQL")]
    score --> notify["알림"]
    score --> gate["PR 게이트<br/>(켜기 전까지 꺼짐)"]
    store --> ui["웹 대시보드"]
```

| | 얻는 것 |
|---|---|
| 🔍 **분석** | 파일 종류에 맞춰 고른 정적 분석기와, 언어별 체크리스트로 diff 를 보는 Claude 리뷰 |
| 💯 **점수 하나** | 합이 100인 다섯 항목과 등급 — 모든 푸시와 PR 에 같은 규칙 |
| 💬 **일하는 곳으로 오는 피드백** | PR 리뷰 코멘트, 그리고 고르신 채널: Telegram · Discord · Slack · 이메일 · webhook · n8n · GitHub |
| 🚦 **선택형 게이트** | 점수에 따라 승인 · 변경 요청 · squash 머지 — 저장소마다 직접 켜기 전까지 꺼짐 |
| 📊 **대시보드** | 추세, 인사이트, 보안 화면, 모든 분석의 상세 — 영어 · 한국어 · 일본어 |
| 💻 **CLI** | 푸시하기 전에 작업 트리에서 같은 분석 — GitHub 없이 |

## 내 저장소에 무슨 일이 일어나나요?

설치 전에 읽어 두실 만한 부분입니다. 저장소를 추가하는 순간 시작되는 동작이 있고, 직접 켜기
전까지는 꺼져 있는 동작이 있습니다.

| | 동작 | 기본값 |
|---|---|---|
| **분석·채점** | 모든 푸시와 PR 을 분석해 점수를 매깁니다. 결과는 저장되고 웹 UI 에 표시됩니다. | **켜짐** |
| **AI 리뷰** | Claude 가 diff 를 리뷰합니다. 리뷰 한 번이 Claude API 호출 한 번이고 요금은 본인 Anthropic 계정에 청구됩니다. API 키가 없거나 기능을 껐거나 diff 가 비었으면 호출하지 않습니다. | **켜짐** |
| **PR 리뷰 코멘트** | 리뷰 내용을 PR 코멘트로 게시합니다. | **켜짐** |
| **Telegram** | 분석마다 요약을 보냅니다. 봇 토큰과 chat ID 가 있어야 서버가 뜨므로 이 채널은 늘 켜져 있습니다. | **켜짐** |
| **그 밖의 알림** | Discord · Slack · Email · webhook · n8n · GitHub 커밋 코멘트 · GitHub 이슈. | 꺼짐 |
| **승인 / 변경 요청** | 점수에 따라 GitHub 에서 대신 행동합니다. | **꺼짐** |
| **Squash 머지** | 점수가 기준을 넘으면 PR 을 머지합니다. | **꺼짐** |

분석·채점은 항상 돌아가고, Telegram 요약도 그렇습니다. 나머지 항목은 저장소마다 따로, 해당
저장소의 **⚙️ 설정** 페이지에서 정합니다.

설정과 무관하게, 저장소를 추가할 때 두 가지가 한 번 일어납니다. 저장소에 **웹훅이 설치**되고,
**비공개 저장소에 한해** 작은 `.scamanager/` 디렉터리(설정 파일과, 직접 켜야 동작하는 pre-push
훅 스크립트)가 **커밋**됩니다. 공개 저장소에는 이 커밋이 들어가지 않습니다.

## GitHub 을 건드리지 않고 먼저 써 보기

무엇을 연결하기 전에 — 저장소를 클론하고 `make install` 을 마친 뒤([설치와 실행](#설치와-실행)
참고) — 같은 분석을 작업 트리에 대해 커맨드라인에서 돌려 보실 수 있습니다. 로컬 파일만 읽고
GitHub 은 호출하지 않습니다.

```bash
cp .env.example .env                   # 그리고 SESSION_SECRET 을 채웁니다 — 아래 참고
python -m src.cli review --base main   # 특정 브랜치와 비교
python -m src.cli review --staged      # 또는 staged 변경만
python -m src.cli review --no-ai       # Claude 호출 생략 — API 키 없이 동작합니다
```

| 플래그 | 뜻 |
|---|---|
| `--base REF` | 비교 기준 (기본값 `HEAD~1`) |
| `--staged` | staged 변경만 리뷰 (`--base` 와 함께 쓰지 않습니다) |
| `--no-ai` | 정적 분석만 |
| `--json` | 기계가 읽는 출력 |

등급이 **F 면 종료 코드 2** 로 끝나므로, CI 잡이나 git 훅에 그대로 세울 수 있습니다.

CLI 도 서버와 같은 `.env` 가 필요합니다 — 설정이 임포트 시점에 검증되기 때문입니다. 하지만 돌아가는
DB 도, GitHub 앱도, GitHub 자체도 필요 없습니다. 알아 두실 것이 두 가지 있습니다. `SESSION_SECRET` 이
없으면 `--help` 조차 검증 오류로 멈추고, CLI 는 `ANTHROPIC_API_KEY` 를 `.env` 가 아니라 **셸 환경
변수**에서 읽습니다 — AI 리뷰까지 받으시려면 export 해 두세요.

Windows 에서는 `python` 대신 `py -3` 을 쓰시면 됩니다.

## 서버 실행하기

### 먼저 준비할 것

| | |
|---|---|
| **Python 3.12** | CI 가 쓰는 버전입니다. 상위 버전도 대개 동작하지만, 검증된 것은 3.12 입니다. |
| **Node.js 20** | CSS 번들을 한 번 빌드할 때만 필요합니다. |
| **PostgreSQL** | 접속 가능한 DB 가 필요합니다. SQLite 는 테스트 스위트가 쓰고, 앱은 PostgreSQL 로 돌리세요. |
| **GitHub OAuth 앱** | 웹 UI 로그인에 필요합니다. 위의 CLI 만 쓰신다면 없어도 됩니다. |
| **Anthropic API 키** | 선택이지만, 없으면 AI 리뷰가 돌지 않아 어떤 점수도 89점을 넘지 못합니다. |

### 설치와 실행

```bash
git clone https://github.com/xzawed/SCAManager.git && cd SCAManager
make install         # 앱 의존성 · npm · semgrep 자기 venv · pre-commit 훅
make css-build       # Tailwind 번들 빌드 (gitignore 대상이라 한 번 만들어 둡니다)
cp .env.example .env
make run             # uvicorn :8000, 부팅 시 DB 마이그레이션 실행
```

Windows 처럼 `make` 가 없는 환경이라면, 위 타깃은 각각 몇 줄짜리 명령입니다.
[Makefile](Makefile) 을 열어 순서대로 실행하시고, `python` 은 `py -3` 으로, `.venv-semgrep/bin` 은 `.venv-semgrep\Scripts` 로 바꿔 주세요.

### `.env` 채우기

`.env.example` 에는 대부분의 설정에 동작하는 예시값이 들어 있지만, **`SESSION_SECRET` 은 일부러
비워 두었고 채우기 전까지는 앱이 뜨지 않습니다** — 프로덕션만이 아니라 모든 환경에서 그렇습니다.
그것을 채우고 `DATABASE_URL` 을 실제 DB 로 바꾸면 뜹니다 — 나머지 필수값(Telegram)은 예시값으로도
동작합니다.

| 변수 | 이유 |
|---|---|
| **`SESSION_SECRET`** | `openssl rand -hex 32` 로 하나 만드세요. 설정하기 전까지는 `SESSION_SECRET must be at least 32 characters long` 으로 기동이 실패합니다 — 개발용 기본값으로 넘어가는 경로는 없습니다. |
| **`ANTHROPIC_API_KEY`** | 없으면 AI 리뷰가 돌지 않아 어떤 점수도 89점을 넘지 못합니다. |
| **`GITHUB_CLIENT_ID` · `GITHUB_CLIENT_SECRET`** | GitHub OAuth 앱에서 발급받습니다. 웹 UI 로그인에 필요합니다. |
| **`TELEGRAM_BOT_TOKEN` · `TELEGRAM_CHAT_ID`** | 기동에 필수입니다. 예시값으로도 로컬 실행은 뜹니다. |

나머지 항목은 [docs/reference/env-vars.md](docs/reference/env-vars.md) 에 정리돼 있습니다.

### 첫 저장소 등록하기

<http://localhost:8000> 을 열고 GitHub 으로 로그인한 뒤 **+ 리포 추가**를 선택하세요. 해당
저장소에 웹훅이 설치되고(비공개 저장소라면 위에서 말한 `.scamanager/` 파일도 커밋됩니다),
그다음 푸시부터 분석이 시작됩니다. 이후에는 저장소의 **⚙️ 설정** 페이지에서 어떤 알림 채널을
쓸지, 게이트가 GitHub 에서 대신 행동해도 되는지를 정하시면 됩니다.

## 점수는 어떻게 매겨지나요?

커밋은 100점에서 출발해 다섯 항목으로 평가됩니다.

| 항목 | 배점 | 출처 |
|---|---|---|
| 코드 품질 | 25 | 정적 분석기 — error 하나당 3점, warning 하나당 1점 감점 |
| 보안 | 20 | 정적 분석기 — HIGH 하나당 7점, LOW·MEDIUM 하나당 2점 감점 |
| 커밋 메시지 | 15 | Claude |
| 구현 방향성 | 25 | Claude — 변경이 표방한 일을 실제로 하는지, 그 방식이 타당한지 |
| 테스트 코드 | 15 | Claude |

```mermaid
pie showData title 100점은 어디서 오나요
    "코드 품질 — 정적 분석" : 25
    "보안 — 정적 분석" : 20
    "커밋 메시지 — Claude" : 15
    "구현 방향성 — Claude" : 25
    "테스트 코드 — Claude" : 15
```

| 등급 | 점수 |
|---|---|
| **A** | 90 이상 |
| **B** | 75 – 89 |
| **C** | 60 – 74 |
| **D** | 45 – 59 |
| **F** | 45 미만 |

100점 중 55점을 Claude 가 맡습니다. 쓸 만한 AI 리뷰가 없을 때 — API 키가 없거나, 기능을 껐거나,
diff 가 비었을 때 — 이 세 항목이 0점이 되지는 않습니다. 대신 55점 중 44점에 해당하는 고정
중립값으로 대체됩니다. 그래서 정적 분석이 만점이어도 총점은 **89점**에서 멈춥니다. A 가 아니라
B 입니다. 이런 실행에는 «검증되지 않음» 표시가 남아서, AI 리뷰를 거친 점수와 구분됩니다.

AI 호출이 실제로 실패했다면 — API 오류이거나 응답을 파싱할 수 없는 경우 — 분석은 남기되 점수는
저장하지 않습니다.

정적 분석 쪽도 같은 원칙입니다. 분석기 16종은 필수 설치분으로 정해져 있고, Docker 이미지가 모두
설치합니다. 그중 하나가 없는데 마침 이번 변경의 어떤 파일이 그 분석기의 대상이라면, 해당 분석을
**미완료(incomplete)** 로 표시하고 게이트가 자동 승인과 자동 머지를 하지 않습니다. 주어진 코드를
제대로 분석하지 못한 실행이 좋은 점수를 받아서는 안 되기 때문입니다.

<details>
<summary><b>언어 지원 범위</b> — AI 리뷰 49개, 정적 분석 25개</summary>

<br>

Claude 는 **49개 언어**를 각각의 체크리스트로 리뷰합니다. 그중 **25개**는 정적 분석기까지 붙어
있습니다. 등록된 분석기는 모두 **24종**이고, 그중 **16종**이 위에서 말한 필수 설치분입니다.
나머지는 해당 바이너리가 `PATH` 에 있을 때만 동작합니다.

Docker 이미지는 필수 분석기를 모두 설치합니다. 로컬 `make install` 은 그 일부만 갖추므로, 그런
환경에서는 필수 분석기가 없는 언어의 변경이 미완료로 표시됩니다 — 게이트가 모든 변경에 대해
행동하길 원하시면 이미지를 쓰세요. *선택* 분석기가 없으면 조용히 건너뜁니다. 현재 수치는
[docs/STATE.md](docs/STATE.md) 에 있습니다.

정적 분석이 지원하는 언어:

`c · cpp · csharp · css · dart · dockerfile · go · html · java · javascript · kotlin · php ·
powershell · protobuf · python · ruby · rust · scala · shell · solidity · sql · swift ·
terraform · typescript · yaml`

</details>

## 게이트

게이트는 GitHub 에서 대신 행동하는 부분입니다. 저장소를 추가한 시점에는 꺼져 있고, 설정
페이지에서 직접 바꾸기 전까지 그대로입니다. PR 에만 행동합니다.

| 승인 방식 | 동작 |
|---|---|
| `disabled` (기본값) | 아무것도 하지 않습니다 — 점수만 알립니다 |
| `auto` | 75점 이상이면 승인, 50점 미만이면 변경 요청, 그 사이는 그대로 둡니다 |
| `semi-auto` | **승인** / **거절** 버튼이 달린 Telegram 메시지를 보내고 답을 기다립니다 |

Squash 머지는 따로 켜는 스위치입니다(켜면 75점 이상에서 머지). 세 기준값은 모두 바꾸실 수
있습니다. CI 가 아직 돌고 있어 GitHub 이 거절한 머지는 버리지 않고 큐에 넣어 다시 시도합니다.

점수와 상관없이 GitHub 에서 행동하지 않는 결과가 있습니다.

| 게이트가 멈추는 경우 | 이유 |
|---|---|
| 정적 분석이 **미완료** | 필수 분석기가 없었거나 시간을 넘겼습니다 — 점수가 전부를 보지 못했습니다 |
| AI 리뷰가 **실패**했거나 diff 가 **너무 커서** 통째로 리뷰하지 못함 | 점수의 일부가 진짜 리뷰가 아닙니다 |
| 분석 뒤에 PR 이 **움직임** | 점수가 예전 head 의 것입니다 |
| 변경이 **민감한 경로**에 닿음 (머지만) | 워크플로 · 마이그레이션 · Dockerfile · 의존성 매니페스트 · 비밀값처럼 보이는 파일 |
| 선택 기능인 **2차 검증기**가 반대 (머지만) | `OPENAI_API_KEY` 를 설정하면 머지 전에 다른 모델이 변경과 리뷰를 한 번 더 봅니다 |

<details>
<summary><b><code>semi-auto</code> 를 쓰시기 전에</b></summary>

<br>

버튼이 동작하려면 설정 페이지의 저장소별 Telegram chat ID, `TELEGRAM_WEBHOOK_SECRET`, 그리고 그
비밀값으로 `/api/webhook/telegram` 을 가리키는 Telegram 웹훅이 필요합니다 — 웹훅은 Telegram 의
`setWebhook` 으로 직접 등록하세요.

</details>

알림 채널은 서로 독립적이라, 웹훅 하나가 실패하기 시작해도 나머지 채널은 정상적으로 전달됩니다.

## 대시보드

<div align="center">

<!-- 재생성 / regenerate: py -3 scripts/capture_readme_hero.py -->
![분석 하나의 일부: 항목 점수, Claude 의 요약과 개선 제안](docs/readme/analysis.ko.png)

<sub>분석 하나의 일부 — 항목 점수, Claude 의 요약과 개선 제안입니다. 미리 넣어 둔 데모 데이터이며,
정적 분석 지적 · 파일별 피드백 · 피드백 버튼은 같은 페이지 아래쪽에 있습니다.</sub>

</div>

| 화면 | 보여 주는 것 |
|---|---|
| **대시보드** | 개요 KPI 와 추세, AI 가 쓴 인사이트, GitHub code scanning · secret scanning 경보를 모은 보안 화면, 사용량, 저장소별 리포트 |
| **저장소** | 분석 이력, 점수 차트, 이번 달 AI 비용 |
| **분석** | 항목 점수, Claude 의 리뷰, 정적 분석 지적, 👍/👎 피드백, 지적 하나로 바로 만드는 GitHub 이슈 |
| **인사이트** | 7 · 30 · 90일 동안 반복된 이슈, 문제 파일, 가장 많이 나온 AI 제안 |
| **설정** | 알림 채널, 게이트, 리뷰 모델, 프리셋(`minimal` · `standard` · `strict`) |

화면은 **영어 · 한국어 · 일본어**와 네 가지 테마(dark · light · pastel · catppuccin)로 제공되고,
휴대폰 홈 화면에 앱처럼 설치할 수 있습니다.

## 알림

| 채널 | 받는 내용 | 켜는 방법 |
|---|---|---|
| **Telegram** | 점수, 항목 점수, 주요 이슈, AI 요약 | 늘 켜짐 — 봇 토큰과 chat ID 가 기동에 필수입니다 |
| **Discord** · **Slack** | 같은 요약을 embed · attachment 로 | 설정 페이지의 웹훅 URL |
| **Email** | HTML 리포트 | 서버의 `SMTP_HOST` 와 설정 페이지의 수신자 |
| **Webhook** · **n8n** | 전체 결과 JSON (n8n 요청은 HMAC 서명 가능) | 설정 페이지의 URL |
| **GitHub 커밋 코멘트** | 푸시의 커밋에 남기는 리뷰 | 설정 페이지의 스위치 |
| **GitHub 이슈** | 낮은 점수나 bandit HIGH 지적에 여는 이슈 | 설정 페이지의 스위치 |

점수를 믿기 어려울 때(정적 분석 미완료, AI 리뷰 없음 · 실패)는 모든 채널이 같은 경고를 함께
싣습니다.

## 배포

**Railway** — 저장소를 연결하고 PostgreSQL 데이터베이스를 추가한 뒤, 위의 변수들과 함께
`TELEGRAM_BOT_TOKEN` · `TELEGRAM_CHAT_ID`(필수 — 없으면 앱이 뜨지 않습니다), `ANTHROPIC_API_KEY` ·
`APP_BASE_URL` 을 설정합니다. 이 URL 은 반드시 `https://` 여야 합니다. `http://` 로 두면 OAuth
리다이렉트와 GitHub 웹훅 전달이 둘 다 실패합니다. 두 설정은 저장소가 아니라 Railway 대시보드에
있습니다 — pre-deploy 명령 `alembic upgrade head` 와 헬스체크 경로 `/health`. 자세한 절차는
[런북](docs/runbooks/railway.md)에 있습니다.

**그 밖의 환경** — 평범한 ASGI 애플리케이션입니다. 필수 분석기를 모두 갖추시려면 Docker 이미지를
쓰세요.

```bash
uvicorn src.main:app --host 0.0.0.0 --port 8000 --proxy-headers
```

머지 재시도, 주간 리포트, 추세 경보, 매일의 보안 스캔 같은 백그라운드 작업은 프로덕션
모드(`ENVIRONMENT=production` 이거나 `APP_BASE_URL` 이 `https://`)에서만 동작합니다.

## 어떤 데이터가 밖으로 나가나요?

직접 운영한다는 것이 곧 네트워크 밖으로 아무것도 나가지 않는다는 뜻은 아닙니다. diff 와 점수는
다음으로 전달됩니다.

| 받는 곳 | 받는 것 |
|---|---|
| **GitHub** | 리뷰 코멘트, 비공개 저장소의 `.scamanager/` 커밋, 켜 두신 경우 승인 · 머지 |
| **본인의 데이터베이스** | 점수, diff 에서 뽑아낸 지적사항, AI 리뷰 본문 |
| **Anthropic** | 리뷰를 받기 위한 diff 자체 |
| **켜 두신 알림 채널** | 점수 요약 |
| **OpenAI** | 선택 기능인 2차 검증기를 켜신 경우에만 |

전체 표와 각각을 끄는 방법은 [SECURITY.md](SECURITY.md#data-egress) 에 있습니다.

## 문서

[아키텍처](docs/architecture.md) · [환경변수](docs/reference/env-vars.md) ·
[런북](docs/runbooks/) · [기여 안내](CONTRIBUTING.md) · [현재 수치](docs/STATE.md)

취약점을 발견하셨다면 공개 이슈 대신
[비공개 advisory](https://github.com/xzawed/SCAManager/security/advisories/new) 로 알려 주세요.

## 라이선스

[Apache License 2.0](LICENSE). Copyright 2026 xzawed.

`src/analyzer/configs/semgrep/rules/` 의 벤더 GitLab SAST Semgrep 룰은 원래 라이선스(MIT, Apache-2.0, LGPL-3.0)를 유지합니다. 룰과 함께 받은 `LICENSE` · `COPYING.LESSER` 파일도 그대로 둡니다.
