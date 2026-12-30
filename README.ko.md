<div align="center">

<!-- 배너 재생성 없음(손으로 쓴 SVG) / hand-written SVG banners -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/banner-dark.svg"> <!-- locale-on-purpose -->
  <img alt="SCAManager" src="docs/readme/banner-light.svg" width="100%"> <!-- locale-on-purpose -->
</picture>

**GitHub push·PR 마다 정적 분석 + Claude AI 리뷰 — 점수화·알림·게이트.**

[![CI](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml)
[![CodeQL](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml)
[![pylint](https://img.shields.io/badge/pylint-9.99%2F10-brightgreen?style=flat-square&logo=python&logoColor=white)](src/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-yellow?style=flat-square)](LICENSE)

[🇺🇸 English](README.md) · [한눈에](#한눈에) · [둘러보기](#앱-둘러보기) · [동작 방식](#동작-방식) · [점수](#점수는-어떻게-매겨지나요) · [게이트](#게이트) · [설치](#서버-실행하기) · [운영](#운영하기) · [업데이트](#업데이트)

</div>

SCAManager 는 GitHub 저장소를 지켜봅니다. 누군가 커밋을 푸시하거나 Pull Request 를 열면, 변경된
파일에 정적 분석기를 돌리고 Claude 에게 diff 리뷰를 맡깁니다. 그 결과를 합쳐 100점 만점의 점수
하나로 만들고, 결과를 알려 드립니다. 원하신다면 그 점수에 따라 직접 행동하게 할 수도 있습니다 —
PR 승인, 변경 요청, squash 머지까지 맡길 수 있습니다.

**직접 운영하는 도구입니다.** 가입할 서비스도, 만들 계정도 없습니다. 노트북이든 서버든 본인의
Railway 프로젝트든 원하는 곳에서 돌아가며, GitHub 과 Anthropic 에는 **본인의 자격증명**으로
접속합니다. Claude 사용료도 본인 Anthropic 계정에 청구됩니다.

## 한눈에

<div align="center">

<!-- 재생성 / regenerate: py -3 scripts/capture_readme_hero.py -->
<img src="docs/readme/dashboard.ko.png" alt="SCAManager 대시보드: 평균 점수, 분석 수, 보안 이슈, 활성 저장소, 7일 점수 추세" width="100%">

<sub>데모 저장소 세 개의 이력을 시드해 둔 로컬 인스턴스의 대시보드입니다 — 처음 띄웠을 때 보이는 화면은
아닙니다. AI 비용 카드가 0 인 것은 시드가 실제 API 를 호출하지 않았기 때문입니다.</sub>

</div>

| | 얻는 것 |
|---|---|
| 🔍 **분석** | 파일 종류에 맞춰 고른 정적 분석기와, 언어별 체크리스트로 diff 를 보는 Claude 리뷰 |
| 💯 **점수 하나** | 합이 100인 다섯 항목과 등급 — 모든 푸시와 PR 에 같은 규칙 |
| 💬 **일하는 곳으로 오는 피드백** | PR 리뷰 코멘트, 그리고 고르신 채널: Telegram · Discord · Slack · 이메일 · webhook · n8n · GitHub |
| 🚦 **선택형 게이트** | 점수에 따라 승인 · 변경 요청 · squash 머지 — 저장소마다 직접 켜기 전까지 꺼짐 |
| 📊 **대시보드** | 추세, 인사이트, 보안 화면, 모든 분석의 상세 — 영어 · 한국어 · 일본어 |
| 💻 **CLI** | 푸시하기 전에 작업 트리에서 같은 분석 — GitHub 없이 |

### 이렇게 도움이 됩니다

| 지금의 리뷰에서는… | …SCAManager 와 함께라면 |
|---|---|
| 같은 변경을 두 리뷰어가 다르게 판단합니다 | 모든 푸시와 PR 을 같은 다섯 항목, 같은 배점으로 판단합니다 |
| 린터 출력이 아무도 열지 않는 CI 로그에 묻힙니다 | 지적사항이 점수 옆에, 파일별로, 한 페이지에 — 그리고 PR 코멘트에 — 놓입니다 |
| AI 리뷰를 받으려면 diff 를 채팅 창에 붙여 넣어야 합니다 | Claude 가 그 언어의 체크리스트로 diff 를 알아서 리뷰합니다 |
| 바쁜 오후에 약한 PR 이 머지됩니다 | 선택형 게이트가 기준 아래에서 변경을 요청하고, 정적 분석이 미완료이거나 AI 리뷰가 실패하면 멈춥니다 |
| 품질이 나아지고 있는지 아무도 말하지 못합니다 | 대시보드가 저장소마다 추세 · 반복 이슈 · AI 가 쓴 인사이트를 보여 줍니다 |
| 코드가 우리 통제 밖으로 나가면 안 됩니다 | 직접 운영합니다. 기본 설정에서 diff 를 보는 제3자는 리뷰를 맡는 Anthropic 뿐입니다([밖으로 나가는 것](#데이터와-보안)) |

**이런 분께 맞습니다.** GitHub 에서 PR 을 리뷰하시고, 모든 PR 에 일관된 2차 의견을 받고 싶지만,
그러자고 코드를 남의 호스팅 서비스에 넘기고 싶지는 않은 경우입니다.

### 내 저장소에 무슨 일이 일어나나요?

설치 전에 읽어 두실 만한 부분입니다. 저장소를 추가하는 순간 시작되는 동작이 있고, 직접 켜기
전까지는 꺼져 있는 동작이 있습니다.

| | 동작 | 기본값 |
|---|---|---|
| **분석·채점** | 모든 푸시와 PR 을 분석해 점수를 매깁니다. 결과는 저장되고 웹 UI 에 표시됩니다. | **켜짐** |
| **AI 리뷰** | Claude 가 diff 를 리뷰합니다. 리뷰 한 번이 Claude API 호출 한 번이고 요금은 본인 Anthropic 계정에 청구됩니다. API 키가 없거나 기능을 껐거나 diff 가 비었으면 호출하지 않습니다. 대시보드와 저장소 인사이트도 Claude 호출이라 같은 방식으로 청구됩니다. | **켜짐** |
| **PR 리뷰 코멘트** | 리뷰 내용을 PR 코멘트로 게시합니다. | **켜짐** |
| **Telegram** | 봇 토큰과 chat ID(전역 또는 저장소별)가 있으면 분석마다 요약을 보냅니다. 푸시로 이미 알린 커밋을 PR 이 다시 분석하면 요약은 또 보내지 않습니다. 변수는 있어야 서버가 뜨지만, `TELEGRAM_BOT_TOKEN` 을 빈 값으로 두면 Telegram 은 꺼집니다. | **켜짐** |
| **그 밖의 알림** | Discord · Slack · Email · webhook · n8n · GitHub 커밋 코멘트 · GitHub 이슈. | 꺼짐 |
| **승인 / 변경 요청** | 점수에 따라 GitHub 에서 대신 행동합니다. | **꺼짐** |
| **Squash 머지** | 점수가 기준을 넘으면 PR 을 머지합니다. | **꺼짐** |

분석·채점은 항상 돌아가고, Telegram 은 위의 서버 변수를 따릅니다. 나머지 항목은 저장소마다 따로,
해당 저장소의 **⚙️ 설정** 페이지에서 정합니다.

설정과 무관하게, 저장소를 추가할 때 두 가지가 한 번 일어납니다. 저장소에 **웹훅이 설치**되고,
**비공개 저장소에 한해** 작은 `.scamanager/` 디렉터리(설정 파일과, 직접 켜야 동작하는 pre-push
훅 스크립트)가 **커밋**됩니다. 공개 저장소에는 이 커밋이 들어가지 않습니다. 설정 파일에는 그 저장소의
리뷰 결과를 보낼 수 있는 토큰이 들어 있으니, 저장소를 공개하거나 사본을 나눌 때는 이 디렉터리를 빼 주세요.

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 앱 둘러보기

아래 화면은 모두 실제로 돌아가는 앱을 [`scripts/capture_readme_hero.py`](scripts/capture_readme_hero.py) 로
찍은 것입니다. 데이터는 시드한 데모 데이터(`owner/demo` · `owner/demo-api` · `owner/demo-web`)이고,
찍는 동안 바깥으로 나가는 요청은 모두 끊었습니다. 그래서 화면 속 AI 인사이트와 보안 경보도 시드한
데모 내용입니다.

### 대시보드

<table>
<tr>
<td width="50%"><img src="docs/readme/dashboard-insight.ko.png" alt="대시보드 인사이트 탭: 잘한 것, 신경 쓸 것, 숫자, 다음 할 일"></td>
<td width="50%"><img src="docs/readme/dashboard-security.ko.png" alt="대시보드 보안 탭: 열린 · 닫힌 GitHub 코드 스캐닝 · 시크릿 스캐닝 경보"></td>
</tr>
<tr>
<td><b>인사이트</b> — Claude 가 기간 안의 분석을 읽고 잘한 것 · 신경 쓸 것 · 다음 할 일을 씁니다. 옆의 숫자는
데이터베이스에서 바로 가져옵니다.</td>
<td><b>보안</b> — 저장소들의 GitHub 코드 스캐닝 · 시크릿 스캐닝 경보를 열린 것과 닫힌 것까지 모아 봅니다.</td>
</tr>
</table>

### 저장소와 분석

<table>
<tr>
<td width="50%"><img src="docs/readme/overview.ko.png" alt="개요 페이지: 저장소마다 평균 점수와 실행 횟수가 적힌 카드"></td>
<td width="50%"><img src="docs/readme/repo.ko.png" alt="저장소 페이지: 점수 추세 차트, 평균 · 최고 · 최저 점수"></td>
</tr>
<tr>
<td><b>개요</b> — 저장소마다 카드 한 장, 평균 점수와 실행 횟수.</td>
<td><b>저장소</b> — 시간에 따른 점수, 이번 달 AI 비용, 분석 이력.</td>
</tr>
<tr>
<td><img src="docs/readme/analysis.ko.png" alt="분석 페이지: 점수 상세, Claude 요약, 개선 제안"></td>
<td><img src="docs/readme/analysis-findings.ko.png" alt="분석 페이지: 카테고리별 피드백, 파일별 메모, 정적 분석 지적"></td>
</tr>
<tr>
<td><b>분석</b> — 다섯 항목 점수, Claude 의 요약과 개선 제안.</td>
<td>같은 페이지 아래쪽 — 카테고리별 피드백, 파일별 메모, 도구 · 줄 번호가 붙은 모든 정적 분석 지적.</td>
</tr>
</table>

### 인사이트와 설정

<table>
<tr>
<td width="50%"><img src="docs/readme/insights.ko.png" alt="저장소 인사이트: 평균 점수, 최다 반복 이슈, AI 종합 진단, 반복 이슈 랭킹"></td>
<td width="50%"><img src="docs/readme/settings.ko.png" alt="저장소 설정: 프리셋, AI 리뷰 · PR 코멘트 · 자동 머지 스위치"></td>
</tr>
<tr>
<td><b>인사이트</b> — 7 · 30 · 90일 동안의 반복 이슈, 문제 파일, AI 종합 진단.</td>
<td><b>설정</b> — 저장소마다 한 페이지: 프리셋, 알림 채널, 게이트.</td>
</tr>
</table>

### 휴대폰에서, 내 언어로, 내 색으로

<table>
<tr>
<td width="25%"><img src="docs/readme/dashboard-mobile.ko.png" alt="휴대폰 크기 화면의 대시보드"></td>
<td width="25%"><img src="docs/readme/analysis-mobile.ko.png" alt="휴대폰 크기 화면의 분석 페이지와 점수 피드백 버튼"></td>
<td width="50%"><img src="docs/readme/dashboard.png" alt="영어 대시보드"><br><img src="docs/readme/dashboard.ja.png" alt="일본어 대시보드"></td> <!-- locale-on-purpose -->
</tr>
<tr>
<td colspan="2">휴대폰 화면에 맞춰 배치가 바뀌고, 홈 화면에 앱으로 설치할 수 있습니다.</td>
<td>영어 · 한국어 · 일본어 — 사용자마다 고릅니다.</td>
</tr>
</table>

<table>
<tr>
<td width="33%"><img src="docs/readme/theme-light.ko.png" alt="라이트 테마"></td>
<td width="33%"><img src="docs/readme/theme-pastel.ko.png" alt="파스텔 테마"></td>
<td width="33%"><img src="docs/readme/theme-catppuccin.ko.png" alt="Catppuccin 테마(테마 메뉴의 개발자)"></td>
</tr>
<tr>
<td>라이트</td>
<td>파스텔</td>
<td>Catppuccin(테마 메뉴에는 <i>개발자</i> 로 나옵니다) — 위의 화면들은 다크 테마로 찍었습니다</td>
</tr>
</table>

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 결과가 도착하는 곳

결과는 웹 UI 에만 나타나지 않습니다. 이미 일하고 계신 곳으로도 갑니다. 아래 카드는 **각 앱의 스크린샷이
아니라 재현 화면**입니다. [`scripts/readme_previews.py`](scripts/readme_previews.py) 가 데모 분석을
SCAManager 자신의 메시지 생성 코드(`src/notifier/` · `src/cli/formatter.py`)에 넣고, 그 출력을 중립적인
카드 위에 그립니다.

<table>
<tr>
<td width="50%"><img src="docs/readme/preview-github.ko.png" alt="재현한 PR 리뷰 코멘트: 점수 표, AI 요약, 피드백, 지적사항"></td>
<td width="50%"><img src="docs/readme/preview-cli.ko.png" alt="재현한 python -m src.cli review 의 터미널 출력"></td>
</tr>
<tr>
<td><b>PR 코멘트</b> — 전체 리뷰를 PR 에 게시합니다.</td>
<td><b>CLI</b> — 푸시하기 전에 터미널에서 같은 리뷰.</td>
</tr>
<tr>
<td><img src="docs/readme/preview-telegram.ko.png" alt="재현한 Telegram 요약"></td>
<td><img src="docs/readme/preview-email.ko.png" alt="재현한 HTML 이메일 리포트"></td>
</tr>
<tr>
<td><b>Telegram</b> — 분석마다 요약.</td>
<td><b>이메일</b> — HTML 리포트.</td>
</tr>
<tr>
<td><img src="docs/readme/preview-discord.ko.png" alt="재현한 Discord embed"></td>
<td><img src="docs/readme/preview-slack.ko.png" alt="재현한 Slack attachment"></td>
</tr>
<tr>
<td><b>Discord</b> — 웹훅으로 보내는 embed.</td>
<td><b>Slack</b> — 웹훅으로 보내는 attachment.</td>
</tr>
</table>

| 채널 | 받는 내용 | 켜는 방법 |
|---|---|---|
| **PR 리뷰 코멘트** | PR 에 남기는 전체 리뷰 | 기본으로 켜짐 — 설정 페이지의 스위치 |
| **Telegram** | 점수, 항목 점수, 주요 이슈, AI 요약과 제안. 그리고 `semi-auto` 승인 요청과 버튼 응답 · 자동 머지 진행(CI 대기 · 재시도로 머지됨 · 재시도 멈춤 · 실패) · 주간 리포트 · 점수 추세 · 멈춘 분석 · DB 쓰기 불가 · Claude 모델 변경 · 실패 경보와 하루 요약 · 저장소 소유자가 다시 로그인해야 한다는 알림(푸시나 PR 을 분석하지 못했을 때, 보통 하루 한 번까지) · `/connect` · `/stats` · `/settings` 응답 | 봇 토큰과 chat ID 가 있으면 켜짐 — 토큰을 빈 값으로 두면 꺼집니다 |
| **Discord** · **Slack** | 점수 · 항목 점수 · 주요 이슈 · AI 요약을 embed · attachment 로(제안은 빠짐) | 설정 페이지의 웹훅 URL |
| **Email** | HTML 리포트 | 서버의 `SMTP_HOST` 와 설정 페이지의 수신자 |
| **Webhook** · **n8n** | JSON — 웹훅은 점수 · 등급 · 항목별 점수 · AI 요약 · 제안 · 이슈 수를, n8n 은 점수 · 등급 · 항목별 점수와 저장소의 모든 이슈 이벤트(GitHub 이 보낸 이슈 · 작성자 정보 그대로, 본문은 길이 상한 — 소유자 GitHub 토큰은 `N8N_RELAY_REPO_TOKEN` 과 `N8N_WEBHOOK_SECRET` 을 둘 다 둘 때만)를 받습니다(n8n 요청은 HMAC 서명 가능) | 설정 페이지의 URL |
| **GitHub 커밋 코멘트** | 푸시의 커밋에 남기는 리뷰 | 설정 페이지의 스위치 |
| **GitHub 이슈** | 낮은 점수나 bandit HIGH 지적에 여는 이슈 | 설정 페이지의 스위치 |

Discord · Slack · webhook · n8n URL 은 공개 `https://` 주소여야 합니다. 설정 페이지는 `http://` 와 사설 · 루프백 IP 주소를 거부하고, 보낼 때마다 호스트 이름이 그런 주소로 풀리지 않는지 다시 확인합니다.

점수를 믿기 어려울 때(정적 분석 미완료, 분석기가 없거나 범용 스캐너만 본 언어, AI 리뷰 없음 · 실패)는 모든 채널이 같은 경고를 함께
싣습니다. 분석기를 직접 꺼서 아무것도 보지 않은 파일에는 이 경고가 붙지 않습니다. 채널은 서로 독립적이라,
웹훅 하나가 실패하기 시작해도 나머지 채널은 정상적으로 전달됩니다.

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 동작 방식

SCAManager 는 FastAPI 애플리케이션 하나입니다. GitHub 웹훅을 받아 일을 백그라운드에서 처리하고,
모든 것을 본인의 PostgreSQL 에 보관합니다.

```mermaid
flowchart LR
    subgraph gh["GitHub"]
        repo["내 저장소"]
    end
    subgraph app["SCAManager (FastAPI 앱 하나)"]
        hook["웹훅 수신<br/>서명 확인"]
        pipe["분석 파이프라인"]
        static["정적 분석기"]
        review["Claude 리뷰"]
        scorer["채점"]
        gate["PR 게이트"]
        notify["알림"]
        ui["웹 대시보드<br/>와 설정"]
        sched["스케줄러<br/>(프로덕션만)"]
    end
    db[("본인의 PostgreSQL")]
    anthropic["Anthropic API"]
    channels["Telegram · Discord · Slack<br/>이메일 · webhook · n8n"]

    repo -- "push / pull request" --> hook
    hook --> pipe
    pipe --> static
    pipe --> review
    review -- "diff" --> anthropic
    static --> scorer
    review --> scorer
    scorer --> db
    scorer --> gate
    scorer --> notify
    gate -- "승인 · 변경 요청 · 머지" --> repo
    notify -- "PR 코멘트" --> repo
    notify --> channels
    db --> ui
    sched --> db
```

### 커밋 하나가 처리되는 과정

```mermaid
sequenceDiagram
    autonumber
    participant GH as GitHub
    participant W as 웹훅 수신
    participant P as 파이프라인
    participant S as 정적 분석기
    participant C as Claude
    participant DB as PostgreSQL
    participant G as PR 게이트
    participant N as 알림
    GH->>W: push 또는 pull_request 이벤트 (서명됨)
    W-->>GH: 202 Accepted — 나머지는 백그라운드에서
    W->>P: 분석 시작
    P->>GH: 변경된 파일 가져오기
    par 동시에
        P->>S: 파일마다 분석
    and
        P->>C: diff 리뷰
    end
    P->>P: 점수와 등급 합산
    P->>DB: 분석 저장
    opt PR 일 때만
        P->>G: 승인 · 변경 요청 · 머지, 또는 멈춤
        G->>GH: PR 에 행동
    end
    P->>N: 켜진 채널마다 전송
    N->>GH: 리뷰 코멘트
```

### 파이프라인이 중간에 확인하는 것

```mermaid
flowchart TD
    start(["웹훅 수락"]) --> files{"분석할 파일이<br/>있나?"}
    files -- "없음" --> done(["채점할 것 없음 — 조용히 끝"])
    files -- "있음" --> both["정적 분석과 Claude 리뷰를<br/>나란히 실행"]
    both --> deadline{"정적 분석이<br/>제시간에 끝났나?"}
    deadline -- "아니오" --> incomplete["끝난 파일은 남기고<br/>실행을 미완료로 표시"]
    deadline -- "예" --> ai
    incomplete --> ai{"AI 리뷰는?"}
    ai -- "성공" --> score["두 쪽 결과로 채점"]
    ai -- "키 없음 · 꺼짐 · 빈 diff" --> neutral["AI 항목은 고정 중립값,<br/>검증되지 않음 표시"]
    ai -- "API 오류 · 읽을 수 없는 응답" --> noscore["분석은 남기고<br/>점수는 저장하지 않음"]
    neutral --> score
    score --> save["저장한 뒤 게이트와 알림"]
    noscore --> save
```

### 백그라운드 작업

앱 안에서 돌며, 프로덕션 모드(`ENVIRONMENT=production` 이거나 `APP_BASE_URL` 이 `https://`)에서만
동작합니다. `SCHEDULER_DISABLED` 로 모두 끌 수 있습니다.

| 작업 | 하는 일 |
|---|---|
| `retry-pending-merges` | CI 가 아직 돌고 있어 GitHub 이 거절한 머지를 다시 시도합니다 |
| `sweep-orphans` | 도중에 끊긴 분석(재시작 · 충돌)을 찾아 기록합니다 |
| `trend` | 점수 추세를 확인해 경보를 보냅니다 |
| `retention-sweep` | 보존 기간이 지난 데이터를 지웁니다 |
| `weekly-reports` | 주간 리포트를 보냅니다 |
| `scan-security` | 보안 화면에 쓸 GitHub 코드 스캐닝 · 시크릿 스캐닝 경보를 가져옵니다 |
| `db-heartbeat` | 데이터베이스에 아직 쓸 수 있는지 확인하고, 읽기 전용이 된 세션을 되돌리고 알립니다 |
| `sync-claude-models` | 설정 페이지가 보여 주는 Claude 모델 목록을 갱신합니다 |
| `claude-model-digest` | 알릴 것이 있는 날에만 Claude 모델 소식을 운영자에게 하루 한 번 보냅니다 |

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 점수는 어떻게 매겨지나요?

커밋은 100점에서 출발해 다섯 항목으로 평가됩니다.

| 항목 | 배점 | 출처 |
|---|---|---|
| 코드 품질 | 25 | 정적 분석기 — error 하나당 3점, warning 하나당 1점 감점 |
| 보안 | 20 | 정적 분석기 — 분석기가 error 로 매긴 보안 지적 하나당 7점, warning 으로 매긴 것 하나당 2점 감점 |
| 커밋 메시지 | 15 | Claude |
| 구현 방향성 | 25 | Claude — 변경이 표방한 일을 실제로 하는지, 그 방식이 타당한지 |
| 테스트 코드 | 15 | Claude |

```mermaid
%%{init: {"themeVariables": {"pie1": "#1d4ed8", "pie2": "#0f766e", "pie3": "#b45309", "pie4": "#be123c", "pie5": "#6d28d9", "pieSectionTextColor": "#ffffff", "pieStrokeColor": "#ffffff", "pieOpacity": "1"}}}%%
pie showData
    title 100점은 어디서 오나요
    "코드 품질 — 정적" : 25
    "보안 — 정적" : 20
    "커밋 메시지 — Claude" : 15
    "구현 방향성 — Claude" : 25
    "테스트 — Claude" : 15
```

| 등급 | 점수 |
|---|---|
| **A** | 90 이상 |
| **B** | 75 – 89 |
| **C** | 60 – 74 |
| **D** | 45 – 59 |
| **F** | 45 미만 |

### AI 리뷰가 없을 때

100점 중 55점을 Claude 가 맡습니다. 쓸 만한 AI 리뷰가 없을 때 — API 키가 없거나, 기능을 껐거나,
diff 가 비었을 때 — 이 세 항목이 0점이 되지는 않습니다. 대신 55점 중 44점에 해당하는 고정
중립값으로 대체됩니다. 그래서 정적 분석이 만점이어도 총점은 **89점**에서 멈춥니다. A 가 아니라
B 입니다. 이런 실행에는 «검증되지 않음» 표시가 남아서, AI 리뷰를 거친 점수와 구분됩니다.

```mermaid
flowchart LR
    q{"쓸 만한 AI 리뷰?"}
    q -- "있음" --> real["Claude 가 커밋 메시지 ·<br/>구현 방향성 · 테스트를 채점"]
    q -- "키 없음 · 꺼짐 · 빈 diff" --> fixed["0점 대신<br/>고정 중립값"]
    fixed --> cap["최고 점수는 B,<br/>검증되지 않음 표시"]
    q -- "호출 실패" --> none["분석은 남기고<br/>점수는 저장하지 않음"]
```

AI 호출이 실제로 실패했다면 — API 오류이거나 응답을 파싱할 수 없는 경우 — 분석은 남기되 점수는
저장하지 않습니다.

### 정적 분석이 미완료일 때

정적 분석 쪽도 같은 원칙입니다. 정해진 분석기 묶음이 필수 설치분이고, Docker 이미지가 모두
설치합니다. 그중 하나가 없는데 마침 이번 변경의 어떤 파일이 그 분석기의 대상이라면, 해당 분석을
**미완료(incomplete)** 로 표시하고 게이트가 자동 승인과 자동 머지를 하지 않습니다. 필수 분석기가
설치돼 있어도 어떤 파일을 돌 수 없고 그 파일을 본 분석기가 하나도 없을 때(이미지의 어느 컴파일러도
맞지 않는 Solidity 계약)도 같습니다. 단, 그 파일을 보는 분석기를 직접 끈 경우는 예외입니다. 주어진
코드를 제대로 분석하지 못한 실행이 좋은 점수를 받아서는 안 되기 때문입니다.

| 미완료가 되는 원인 | 할 일 |
|---|---|
| 필수 분석기가 설치되지 않음 | 필수 분석기를 모두 설치하는 Docker 이미지로 돌리세요 |
| 분석기가 시간을 넘겼거나 실패함 | 서버 로그에 분석기 이름이 나옵니다. 전체 제한 시간을 넘겼으면 그때 보던 파일 이름이 나옵니다. 문법 오류가 있으면 고치고, 큰 파일이나 큰 변경은 나누세요. 그래도 실패하면 직접 검토하고 머지하세요 |
| SQL 파일이 20000바이트를 넘어 sqlfluff 가 건너뜀 | 파일을 나누거나, 직접 검토하고 머지하세요 |
| Solidity 계약이 이미지에 없는 컴파일러를 요구함 | 이미지의 컴파일러 중 하나가 받는 pragma 로 고정하세요 |
| Solidity 계약이 다른 파일을 import 함 | 계속 미완료이니 직접 검토하고 머지하세요 |
| GitHub 이 바뀐 파일을 돌려주지 않음(rate limit · 서버 오류) | GitHub 이 회복된 뒤 다시 push 하세요 |
| 지원하는 언어의 소스 파일이 512 KB 를 넘음 | 파일을 나누거나, 직접 검토하고 머지하세요 |
| 지원하는 언어의 소스 파일이 UTF-8 이 아님 | UTF-8 로 저장하세요 |
| 변경이 너무 커서 다 읽지 못함(200개나 10 MB 를 읽으면 멈춥니다) | 변경을 나누거나, 직접 검토하고 머지하세요 |
| Terraform 파일이나 테스트가 아닌 Python 파일의 문법이 깨짐 | 문법을 고치세요 |
| 서브모듈이 바뀜 | 변경을 직접 검토하고 머지하세요 |

파일의 글을 얻지 못했을 때 미완료가 되는지는 파일의 종류에 달렸습니다.

| 파일 | 미완료인가 |
|---|---|
| 그런 파일을 읽는 필수 분석기나 설치된 분석기가 있음 | 예 |
| 언어는 알지만 그런 분석기가 없음(Docker 이미지에서는 Rust · PHP · PowerShell · CSS · Dart · Protobuf · HTML · `.hcl` 파일 등) | GitHub 이 diff 도 주지 않았을 때만. 아니면 검사하지 않았다고 알리기만 합니다 |
| 언어를 알 수 없음(이미지 · CSV · JSON · `LICENSE`) | GitHub 이 답하지 않았거나, 이미 읽기를 멈춘 뒤거나, 확장자 없는 파일이 빈 채로 왔을 때만. 큰 이미지 · CSV · JSON 하나만으로는 미완료가 되지 않습니다 |

AI 리뷰가 돌 때는 어떤 파일이든 diff 가 너무 크면 그 까닭으로 게이트가 멈춥니다.

<details>
<summary><b>언어 지원 범위</b></summary>

<br>

Claude 는 **49개 언어**를 각각의 체크리스트로 리뷰합니다. 그중 **22개**는 전담 정적 분석기까지 붙어
있고, Docker 이미지에서는 그중 **12개** 언어의 분석기가 실제로 돌고, 컴파일러가 맞는 Solidity 계약에서는 Solidity 분석기도 돕니다.
등록된 분석기는 모두 **24종**이고, 그중 **16종**이 위에서 말한 필수 설치분입니다.
나머지는 해당 바이너리가 `PATH` 에 있을 때만 동작합니다.

Docker 이미지는 필수 분석기를 모두 설치합니다. 로컬 설치는 그 일부만 갖추므로, 그런 환경에서는
필수 분석기가 없는 언어의 변경이 미완료로 표시됩니다 — 게이트가 모든 변경에 대해 행동하길
원하시면 이미지를 쓰세요. *선택* 분석기가 없으면 조용히 건너뜁니다. 현재 수치는
[docs/STATE.md](docs/STATE.md) 에 있습니다.

Docker 이미지가 분석하는 언어:
`c · cpp · dockerfile · go · javascript · python · ruby · shell · sql · terraform · typescript · yaml`

Go 는 파일 하나씩 떼어 분석합니다. 다른 패키지를 import 하거나 같은 패키지의 다른 파일에 있는 이름을 쓰거나 Go 1.27 보다 새로운 문법 · 표준 라이브러리를 쓰는 파일은 전담 분석기가 읽지 못해 Semgrep 규칙만 보고, 결과에 그렇게 표시됩니다. 파일 안의 문법 오류는 그대로 감점하고, 쓰지 않는 이름은 다른 파일이 쓸 수 있어 알리지 않습니다.

TypeScript 도 파일 하나씩 떼어, `tsconfig.json` 과 패키지 없이 분석합니다. 문법 오류와 어느 프로젝트에서나 오류인 실수(중복 선언 등)는 감점하고, 타입 오류는 알리지 않습니다. `.d.ts` 파일에서는 문법 오류 말고는 거의 찾지 못합니다.

Docker 이미지가 컴파일러가 맞는 파일만 분석하는 언어:
`solidity`

이미지는 solc **0.4.26 · 0.5.17 · 0.6.12 · 0.7.6 · 0.8.20 · 0.8.39 · 0.9.0** 을 깝니다(0.9.0 은 더 낮은 판이 맞지 않는 계약에만 씁니다). pragma 가 이 중 어느 판도 받지 않는 계약에는 분석기가 하나도 돌지 않고(SCAManager 의 Semgrep 단계는 Solidity 를 보지 않습니다), 정적 분석이 **미완료** 로 표시되어 게이트가 멈춥니다. 이 중 한 판이 받는 pragma 로 고정하세요. 다른 파일을 import 하는 계약도 **미완료** 입니다 — 바뀐 파일 하나만 떼어 분석하므로 컴파일러가 import 를 찾지 못합니다.

분석기나 런타임을 직접 깔아야 분석하는 언어:
`css · dart · html · kotlin · php · powershell · protobuf · rust · swift`

Docker 이미지에서는 Semgrep 범용 규칙만 봐서 점수가 «신뢰 낮음» 으로 표시되는 언어:
`csharp · java · kotlin · scala · swift`

이미지에는 `ktlint` 가 있지만 Java 런타임이 없어서, Kotlin 은 런타임을 직접 깐 곳에서만 전담 분석기가 돕니다.

</details>

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 게이트

게이트는 GitHub 에서 대신 행동하는 부분입니다. 저장소를 추가한 시점에는 꺼져 있고, 설정
페이지에서 직접 바꾸기 전까지 그대로입니다. PR 에만 행동합니다.

| 승인 방식 | 동작 |
|---|---|
| `disabled` (기본값) | 아무것도 하지 않습니다 — 점수만 알립니다 |
| `auto` | 75점 이상이면 승인, 50점 미만이면 변경 요청, 그 사이는 그대로 둡니다. fork 에서 온 PR 은 자동으로 승인하지 않습니다 |
| `semi-auto` | **승인** / **거절** 버튼이 달린 Telegram 메시지를 보내고 답을 기다립니다 |

Squash 머지는 따로 켜는 스위치입니다(켜면 75점 이상에서 머지). 세 기준값은 모두 바꾸실 수
있습니다. CI 가 아직 돌고 있어 GitHub 이 거절한 머지는 버리지 않고 큐에 넣어 다시 시도합니다.

```mermaid
flowchart TD
    pr(["PR 분석 결과"]) --> hold{"AI 리뷰 실패,<br/>PR 이 그새 바뀜?"}
    hold -- "있음" --> stop(["멈춤 — 알리기만"])
    hold -- "없음" --> mode{"승인 방식"}
    mode -- "disabled" --> report(["알리기만"])
    mode -- "auto" --> th{"점수와 기준값"}
    th -- "승인 기준 이상" --> approve["승인<br/>(fork · 일부만 본<br/>결과 제외)"]
    th -- "거절 기준 미만" --> changes["변경 요청"]
    th -- "그 사이" --> leave["그대로 둠"]
    mode -- "semi-auto" --> tg["Telegram 버튼 —<br/>직접 결정"]
    pr --> merge{"Squash 머지가<br/>켜져 있고<br/>머지 기준 이상?"}
    merge -- "예, 머지를 막는 까닭 없음" --> squash["Squash 머지<br/>(CI 가 도는 동안 재시도)"]
    merge -- "아니오" --> nomerge(["머지하지 않음"])
```

점수와 상관없이 게이트를 멈추는 결과가 있습니다. 첫 줄과 «diff 가 너무 큼» 은 변경의 일부만 본 결과입니다. 자동으로
승인하거나 머지하지 않지만, 거절 기준 아래면 변경을 요청하고 `semi-auto` 요청도 보냅니다 — 둘 다 일부만 봤다고 적습니다.

| 게이트가 멈추는 경우 | 이유 |
|---|---|
| 정적 분석이 **미완료** | 점수가 전부를 보지 못했습니다 — [원인과 할 일](#정적-분석이-미완료일-때) |
| AI 리뷰가 **실패**했거나 diff 가 **너무 커서** 통째로 리뷰하지 못함 | 점수의 일부가 진짜 리뷰가 아닙니다 |
| 분석 뒤에 PR 이 **움직이거나** **대상 브랜치가 바뀜** | 점수가 예전 head 나 예전 대상의 것입니다. 대상이 바뀌면 기다리던 머지를 취소하고 새 대상 기준으로 다시 분석합니다 |
| PR 이 **fork** 에서 왔거나, 어디서 왔는지 GitHub 에서 알아내지 못함 (자동 승인 · 자동 머지) | 저장소 안에 브랜치를 만들 수 있는 것은 쓰기 권한이 있는 사람뿐이라, SCAManager 가 스스로 승인하고 머지하는 것은 그런 PR 뿐입니다. 변경 요청은 그대로 하고, `semi-auto` 요청도 그대로 사람에게 보냅니다 |
| 변경이 **민감한 경로**에 닿음 (머지만) | SCAManager 자신만이 아니라 모든 저장소에서. 이름은 어느 깊이에 있어도 걸리고 맨 앞 슬래시는 저장소 루트만 뜻하며, 대소문자는 가리지 않습니다. *ext* 는 글자로만 된 확장자 하나, 별표는 슬래시가 없는 글자가 이어진 것(없어도 됨)입니다. 보류하는 것: `auth*.ext` · `oauth*.ext` · `oidc*.ext` · `saml*.ext` · `session*.ext` · `login*.ext` · `logout*.ext` · `token*.ext` · `jwt*.ext` · `secret*.ext` · `credential*.ext` · `password*.ext` · `passwd*.ext` · `permission*.ext` · `rbac*.ext` · `acl*.ext`, `crypto.ext`, `auth/` · `alembic/` · `migration/` · `migrations/` · `/.github/workflows/` 아래 전부, `main.py` · `logging_config.py` · `alembic.ini`, 뒤에 붙는 것 없는 `Dockerfile`, `.dockerignore` · `requirements*.txt` · `pyproject.toml` · `package.json` · `package-lock.json` · `railway.toml` · `nixpacks.toml`, 그리고 SCAManager 자체 보안 파일과 같은 모양의 경로 — `models/user.py` · `api/users.py` · `api/repos.py` · `api/hook.py` · `api/internal_cron.py` · `ui/routes/settings.py` · `ui/routes/add_repo.py` · `webhook/validator.py` · `webhook/providers/*.py` · `gate/telegram_gate.py` · `notifier/n8n.py` · `notifier/_http.py` · `shared/log_safety.py` · `shared/ssrf.py` · `shared/secure_compare.py`. 보류하지 않는 것: `crypto.service.ts` · `auth.py3` · 확장자 없는 `credentials` · `pkg/.github/workflows/ci.yml` · `go.mod` · `Cargo.toml` · `pom.xml` · `build.gradle` · `Gemfile` · `composer.json` · `yarn.lock` · `poetry.lock` · `Dockerfile.prod` · `my_secrets.py` |
| 선택 기능인 **2차 검증기**가 반대 (머지만) | `OPENAI_API_KEY` 를 설정하면 머지 전에 다른 모델이 변경과 리뷰를 한 번 더 봅니다 — 그 검사가 실패하거나 diff 가 보내기에 너무 크면 그때도 머지를 멈춥니다 |

<details>
<summary><b><code>semi-auto</code> 를 쓰시기 전에</b></summary>

<br>

버튼이 동작하려면 설정 페이지의 저장소별 Telegram chat ID, `TELEGRAM_WEBHOOK_SECRET`, 그리고 그
비밀값으로 `/api/webhook/telegram` 을 가리키는 Telegram 웹훅이 필요합니다 — 웹훅은 Telegram 의
`setWebhook` 으로 직접 등록하세요.

</details>

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 서버 실행하기

### 어떤 방식으로 돌릴까

```mermaid
flowchart TD
    want{"무엇이 필요하신가요?"}
    want -- "서버 없이 작업 트리의<br/>점수만" --> cli["CLI 만<br/>(로컬 설치, DB 불필요)"]
    want -- "서비스 전체" --> where{"어디서 돌리나요?"}
    where -- "내 컴퓨터" --> local["로컬 설치<br/>+ PostgreSQL"]
    where -- "Docker 가 있는 서버" --> docker["Docker 이미지<br/>(필수 분석기 모두 포함)"]
    where -- "관리형 플랫폼" --> railway["Railway<br/>(같은 Dockerfile 로 빌드)"]
    local --> reach{"GitHub 이 https 로<br/>닿을 수 있나?"}
    reach -- "아니오" --> tunnel["앞에 https 주소를 두고<br/>APP_BASE_URL 을 설정 — 또는<br/>서버에서 Docker / Railway"]
    reach -- "예" --> ready(["저장소 추가"])
    docker --> ready
    railway --> ready
```

GitHub 은 저장소를 추가할 때 앱이 알려 준 주소로 웹훅을 보냅니다. `APP_BASE_URL` 을 설정했으면
그 주소, 아니면 앱을 연 주소입니다. `localhost` 로만 닿는 서버에서도 로그인과 대시보드는 되지만,
**GitHub 은 그 서버로 푸시를 전달하지 못합니다**.

### 먼저 준비할 것

| | |
|---|---|
| **Python 3.12** | CI 와 Docker 이미지가 쓰는 버전입니다. 상위 버전도 대개 동작하지만, 검증된 것은 3.12 입니다. |
| **Node.js 24** | CSS 번들을 한 번 빌드할 때만 필요합니다. |
| **PostgreSQL** | 접속 가능한 DB 가 필요합니다. SQLite 는 테스트 스위트가 쓰고, 앱은 PostgreSQL 로 돌리세요. |
| **GitHub OAuth 앱** | 웹 UI 로그인에 필요합니다. CLI 만 쓰신다면 없어도 됩니다. |
| **Telegram 봇** | 봇 토큰과 chat ID 변수가 있어야 서버가 뜹니다. |
| **Anthropic API 키** | 선택이지만, 없으면 서버가 AI 리뷰를 돌리지 않아 어떤 점수도 89점을 넘지 못합니다(자체 리뷰를 보내는 pre-push 훅 검사는 예외). |
| **Docker** | Docker 방식에만 필요합니다. |

### 로컬 설치

```bash
git clone https://github.com/xzawed/SCAManager.git && cd SCAManager
python3.12 -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
npm ci && npm run build                # CSS 번들은 커밋돼 있지 않습니다 — 한 번 빌드합니다
cp .env.example .env                   # 그다음 SESSION_SECRET 과 DATABASE_URL 을 채웁니다 — 아래 참고
uvicorn src.main:app --port 8000       # 기동 때 마이그레이션이 돕니다
```

<http://localhost:8000> 을 여세요. 기동 로그가 `DB migration completed` 와
`Application startup complete.` 로 끝나야 하고, `curl http://localhost:8000/health` 는
`{"status":"ok"}` 를 돌려줍니다.

Windows 에서는 `python3.12` 대신 `py -3.12` 를 쓰세요. [Makefile](Makefile) 에 같은 단계가 타깃으로
있습니다 — `make install` · `make css-build` · `make run`. `make install` 은 기여자 도구(semgrep 과
pre-commit 훅)까지 준비합니다. `make` 가 없는 환경이라면 각 타깃은 몇 줄짜리 명령이니 순서대로
실행하세요.

### Docker

이미지는 저장소의 `Dockerfile` 로 빌드하며, 필수 분석기를 모두 담고 있습니다. PostgreSQL 은 컨테이너
밖에 두고 `.env` 를 넘기세요.

```bash
docker build -t scamanager .
docker run -d --name scamanager --env-file .env -p 8000:8000 scamanager
```

`DATABASE_URL` 은 **컨테이너 안에서** 닿아야 합니다 — 그 안의 `localhost` 는 컨테이너 자신입니다.
Docker Desktop 에서는 `host.docker.internal` 이 내 컴퓨터의 DB 를 가리킵니다.

### Railway

저장소를 연결하고 PostgreSQL 데이터베이스를 추가하세요. Railway 는 루트의 `Dockerfile` 로 빌드합니다.
다음 절의 변수 — `APP_BASE_URL` 에는 Railway 의 `https://` 주소 — 와 함께, 저장소가 아니라 Railway
대시보드에 있는 서비스 설정을 맞춥니다.

| Railway 설정 | 값 |
|---|---|
| Pre-deploy 명령 | `alembic upgrade head` |
| 헬스체크 경로 | `/health` |
| 시작 명령 | 비워 둡니다 — 이미지의 명령이 돕니다 |

서비스 변수 `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` 도 진행 중인 분석 한 건이 끝날 만큼 길게 잡아,
재배포가 분석을 끊지 않게 하세요. **레플리카는 하나**로 둡니다 — 백그라운드 작업은 인스턴스가
하나라고 가정합니다. 자세한 내용은 [런북](docs/runbooks/railway.md)과 [배포 절차](docs/workflow/deploy.md)에 있습니다.

### `.env` 채우기

`.env.example` 에는 대부분의 설정에 동작하는 예시값이 들어 있지만, **`SESSION_SECRET` 은 일부러
비워 두었고 채우기 전까지는 앱이 뜨지 않습니다** — 프로덕션만이 아니라 모든 환경에서 그렇습니다.
그것을 채우고 `DATABASE_URL` 을 실제 DB 로 바꾸면 뜹니다 — 나머지 필수값(Telegram)은 자리표시 값으로도
뜨지만, 그 값으로도 분석마다 Telegram 에 보내고 Telegram 이 거절합니다. 아무것도 보내지 않으려면 `TELEGRAM_BOT_TOKEN` 을 비워 두세요.

| 변수 | 이유 |
|---|---|
| **`SESSION_SECRET`** | `openssl rand -hex 32` 로 하나 만드세요. 설정하기 전까지는 `SESSION_SECRET must be at least 32 characters long` 으로 기동이 실패합니다 — 개발용 기본값으로 넘어가는 경로는 없습니다. |
| **`DATABASE_URL`** | 본인의 PostgreSQL. |
| **`TELEGRAM_BOT_TOKEN` · `TELEGRAM_CHAT_ID`** | 두 변수가 있어야 뜹니다. 자리표시 값으로도 로컬 실행은 뜨지만 분석마다 Telegram 에 보냅니다. `TELEGRAM_BOT_TOKEN` 을 빈 값으로 두면 꺼집니다. |
| **`ANTHROPIC_API_KEY`** | 없으면 서버가 AI 리뷰를 돌리지 않아 어떤 점수도 89점을 넘지 못합니다(자체 리뷰를 보내는 pre-push 훅 검사는 예외). |
| **`GITHUB_CLIENT_ID` · `GITHUB_CLIENT_SECRET`** | GitHub OAuth 앱에서 발급받습니다. 웹 UI 로그인에 필요합니다. |
| **`APP_BASE_URL`** | 공개 `https://` 주소. OAuth 콜백과 웹훅 주소가 이것으로 정해지고, `https://` 값이면 프로덕션 모드가 켜집니다. |
| **`SMTP_HOST`** 등 | 이메일 채널을 쓸 때만. |

나머지 항목은 [docs/reference/env-vars.md](docs/reference/env-vars.md) 에 정리돼 있습니다.

### GitHub OAuth 앱 만들기

GitHub 에서 **Settings → Developer settings → OAuth Apps → New OAuth App** 을 열고 채웁니다.

| 칸 | 값 |
|---|---|
| Application name | 아무 이름 — 예: `SCAManager` |
| Homepage URL | 본인의 `APP_BASE_URL` (로컬에서 써 보신다면 `http://localhost:8000`) |
| Authorization callback URL | 같은 주소 뒤에 `/auth/callback` |

client ID 와 새로 만든 client secret 을 `GITHUB_CLIENT_ID` · `GITHUB_CLIENT_SECRET` 에 넣으세요.
로그인할 때 `repo` 와 `user:email` 권한을 요청합니다 — 저장소 목록을 읽고, 웹훅을 설치하고, PR 에
행동하는 데 필요합니다.

### 첫 저장소 등록하기

<table>
<tr>
<td width="55%"><img src="docs/readme/add-repo.ko.png" alt="GitHub 저장소를 고르는 리포지토리 추가 페이지"></td>
<td>

GitHub 으로 로그인한 뒤 **+ 리포 추가**를 선택하세요. 목록에서 저장소를 골라 확인합니다.
그 저장소의 GitHub 관리 권한(admin)이 있어야 합니다.

해당 저장소에 웹훅이 설치되고(비공개 저장소라면 위에서 말한 `.scamanager/` 파일도 커밋됩니다),
그다음 푸시부터 분석이 시작됩니다.

이후에는 저장소의 **⚙️ 설정** 페이지에서 어떤 알림 채널을 쓸지, 게이트가 GitHub 에서 대신 행동해도
되는지를 정하시면 됩니다.

</td>
</tr>
</table>

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 사용하기

### 분석 결과 읽기

저장소를 열고 분석 하나를 고르세요. 페이지에는 위에서부터 등급과 점수, 커밋 메시지, 점수가 맞았는지
앱에 알려 주는 👍/👎 버튼, 점수 추세, 다섯 항목 점수, Claude 의 요약과 개선 제안, 카테고리별 피드백,
파일별 메모, 모든 정적 분석 지적이 나옵니다. 지적 하나를 클릭 한 번으로 GitHub 이슈로 만들 수 있습니다.

**미완료** 표시는 모든 파일을 보지 못한 점수이고, 게이트는 이 점수로 승인하거나 머지하지 않습니다.
**검증되지 않음** 표시는 AI 리뷰를 거치지 않은 점수입니다(키 없음 · 기능 꺼짐 · 빈 diff). 게이트는 이 점수에도
**기준대로 행동합니다** — 정적 분석이 깨끗하면 89점까지 올라 AI 리뷰 없이 승인되거나 머지될 수 있습니다.
정적 분석만의 점수로 충분하지 않다면, AI 리뷰가 돌기 전까지 `auto` 와 스쿼시 머지를 꺼 두세요.

### 인사이트

대시보드의 **인사이트** 탭은 페이지 위에서 고른 기간을, 저장소마다의 인사이트 페이지는 7 · 30 · 90일을
다룹니다. 둘이 함께 반복 이슈, 문제 파일, 가장 흔한 AI 제안, 그리고 그 숫자로 Claude 가 쓰는 짧은
진단을 보여 줍니다.

### 설정과 프리셋

저장소마다 설정 페이지가 있고, 간단 보기(필수 항목)와 고급 보기(전체)가 있습니다. 프리셋 세 개가
클릭 한 번으로 채워 줍니다 — 반영은 **저장**을 눌러야 됩니다.

| 프리셋 | 승인 | 자동 머지 | 승인 ≥ · 변경 요청 < · 머지 ≥ | PR 코멘트 | 커밋 코멘트 | GitHub 이슈 | Railway 빌드 알림 |
|---|---|---|---|---|---|---|---|
| **최소** | 끔 | 끔 | 75 · 50 · 75 | 켬 | 끔 | 끔 | 끔 |
| **표준** | 자동 | 끔 | 75 · 50 · 75 | 켬 | 켬 | 끔 | 켬 |
| **엄격** | 자동 | 켬 | 85 · 60 · 85 | 켬 | 켬 | 켬 | 켬 |

프리셋은 이 스위치와 기준만 바꿉니다. Discord · Slack · 이메일 · webhook · n8n 설정과 서버 전역 Telegram 봇은 그대로 두므로, 그것들이 켜져 있으면 **최소** 도 조용하지 않고, **표준** 은 이미 스스로 승인 · 변경 요청을 합니다.

### CLI

같은 분석을 작업 트리에 대해 커맨드라인에서 돌릴 수 있습니다. 로컬 파일만 읽고 GitHub 은 호출하지
않습니다.

```bash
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

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 운영하기

### 헬스체크와 기동 로그

`GET /health` 는 `{"status":"ok"}` 만 돌려줍니다 — 로드 밸런서나 플랫폼 헬스체크를 여기에 거세요.

정상 기동은 이 순서로 로그를 남깁니다.

| 로그 줄 | 뜻 |
|---|---|
| `DB migration completed` | 스키마가 최신 버전입니다 |
| `scheduler started` | 프로덕션 모드 — 백그라운드 작업이 돕니다 |
| `scheduler disabled` | 프로덕션 모드가 아니거나 `SCHEDULER_DISABLED` — 백그라운드 작업 없음 |
| `Application startup complete.` | 요청을 받을 준비가 됐습니다 |

### 마이그레이션은 기동 때 돈다

기동할 때마다 요청을 받기 전에 데이터베이스를 최신 스키마로 올리므로, 업데이트에 따로 마이그레이션
단계가 필요 없습니다. 업그레이드가 실패하거나 너무 오래 걸리면 기본 동작은 오류를 로그에 남기고 그대로
뜨는 것입니다. `STRICT_MIGRATION=true` 로 두면 대신 기동을 거부합니다. Railway 에서는 pre-deploy 명령이
같은 업그레이드를 먼저 돌리므로, 마이그레이션이 실패하면 배포가 멈춥니다.

### 데이터베이스 백업

SCAManager 가 아는 모든 것 — 설정, 분석, 점수, 대시보드 뒤의 이력 — 은 PostgreSQL 에 있습니다.
여느 PostgreSQL 처럼(예: `pg_dump`) 백업하시고, 업데이트 전에는 꼭 백업하세요.

### 문제 해결

| 증상 | 흔한 원인 | 할 일 |
|---|---|---|
| `SESSION_SECRET must be at least 32 characters long` 으로 기동 실패 | `SESSION_SECRET` 이 비었거나 짧음 | `openssl rand -hex 32` 로 만드세요 |
| `database_url` 이나 `telegram_bot_token` 이 `Field required` 로 나오며 기동 실패 | 필수 변수가 없음 | `DATABASE_URL` · `TELEGRAM_BOT_TOKEN` · `TELEGRAM_CHAT_ID` 를 설정하세요 |
| `GITHUB_WEBHOOK_SECRET is still the example placeholder` 로 기동 실패 | `.env` 에 예전 템플릿의 예시값이 남아 있음 | 비우거나 `openssl rand -hex 32` 로 만드세요 |
| 푸시해도 분석이 생기지 않음 | GitHub 이 서버에 닿지 못하거나 웹훅 비밀값이 맞지 않음, 또는 저장소를 등록한 사람의 GitHub 로그인 정보가 없거나 더는 유효하지 않음 | 저장소 GitHub 설정의 웹훅 **Recent Deliveries** 를 보세요. GitHub 이 `APP_BASE_URL` 의 주소에 닿을 수 있어야 합니다. 전달이 성공했다면 등록한 사람이 SCAManager 에 다시 로그인하세요. 다음 푸시부터 분석합니다. Telegram 이 켜져 있으면 로그인이 필요할 때 저장소의 채팅으로 알립니다. 소유자가 없는 저장소는 다시 등록해야 합니다 |
| PR 의 앞 커밋에 분석이 없음 | 그 커밋의 파일을 읽기 전에 새 커밋이 푸시됨. GitHub 은 최신 커밋의 파일만 주므로 앞 커밋은 건너뜀 | 대개 할 일이 없습니다. 최신 커밋은 따로 분석됩니다. 그 커밋을 봇이 푸시했다면 그것도 분석되지 않을 수 있으니 직접 커밋을 하나 더 푸시하세요 |
| 로그인이 실패하거나 `http://` 주소로 돌아옴 | `APP_BASE_URL` 이 없거나 `https://` 가 아님 | `APP_BASE_URL` 을 공개 `https://` 주소로 두고 OAuth 앱의 콜백도 고치세요 |
| 모든 점수가 B 에서 멈추고 «검증되지 않음» | AI 리뷰 없음 — 키가 없거나 기능이 꺼짐 | `ANTHROPIC_API_KEY` 를 설정하고, 설정 페이지의 AI 리뷰 스위치를 확인하세요 |
| 분석이 미완료로 표시되고 PR 이 승인도 머지도 되지 않음 | 분석기가 끝까지 돌지 못했거나, 파일을 읽거나 분석하지 못함. 서버 로그가 분석기 이름이나 읽지 못한 파일 수를 알려 줍니다 | [정적 분석이 미완료일 때](#정적-분석이-미완료일-때)에서 원인을 찾으세요 |
| 주간 리포트도, 머지 재시도도 없음 | 프로덕션 모드가 아니거나 `SCHEDULER_DISABLED` | `ENVIRONMENT=production` 이나 `https://` `APP_BASE_URL` 을 설정하세요 |
| 로그에 `DB migration timed out` 이나 `DB migration failed` | 기동 때 DB 에 닿지 못하거나 느림 | `DATABASE_URL` 과 DB 를 확인하세요. 서비스 대신 멈추게 하려면 `STRICT_MIGRATION=true` |

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 업데이트

태그를 단 릴리스는 없습니다. `main` 이 릴리스 줄기이고, 업데이트는 «최신 `main` 으로 옮기기» 입니다.
마이그레이션이 기동 때 돌기 때문에 처음 띄울 때와 단계가 같습니다. 업데이트 뒤 기동을 거부하면 메시지가
고칠 설정을 말해 줍니다 — [문제 해결](#문제-해결)을 보세요.

```mermaid
flowchart LR
    backup["데이터베이스<br/>백업"] --> pull["최신 main 받기"]
    pull --> path{"돌리는 방식"}
    path -- "로컬" --> l["pip install -r requirements.txt<br/>npm ci, 이어서 npm run build<br/>재시작"]
    path -- "Docker" --> d["docker build<br/>컨테이너 교체"]
    path -- "Railway" --> r["연결된 브랜치에 push<br/>Railway 가 빌드 · 배포"]
    l --> boot["기동 때 스키마 업그레이드"]
    d --> boot
    r --> pre["pre-deploy 가 스키마 업그레이드"] --> boot
    boot --> check["/health 와<br/>기동 로그 확인"]
```

| 돌리는 방식 | 업데이트 방법 |
|---|---|
| **로컬** | `git pull` 뒤 `pip install -r requirements.txt` 와 `npm ci && npm run build`, 그리고 서버 재시작 |
| **Docker** | `git pull`, `docker build -t scamanager .`, 옛 컨테이너를 지우고 같은 `docker run` 으로 새로 띄우기 |
| **Railway** | Railway 가 배포하는 브랜치에 push 하거나 머지 — 빌드하고, pre-deploy 마이그레이션을 돌리고, `/health` 를 기다린 뒤 바꿉니다 |

업데이트 뒤 같은 DB 로 다시 띄우면 스키마를 한 번 올리고, 그다음 기동부터는 이미 최신이라 바로 뜹니다.

<p align="right"><a href="#한눈에">↑ 맨 위로</a></p>

## 데이터와 보안

직접 운영한다는 것이 곧 네트워크 밖으로 아무것도 나가지 않는다는 뜻은 아닙니다. diff 와 점수는
다음으로 전달됩니다.

```mermaid
flowchart LR
    app["SCAManager"]
    app -- "리뷰 코멘트 · .scamanager/ 커밋(비공개 저장소) ·<br/>켜 두면 승인 · 머지 ·<br/>켜 두면 Railway 빌드 실패 ·<br/>머지 실패 이슈" --> gh["GitHub"]
    app -- "점수 · 지적사항 · 리뷰 본문" --> db[("본인의 PostgreSQL")]
    app -- "diff · 인사이트용 분석 요약" --> an["Anthropic"]
    app -- "채널 표에 적힌 것" --> ch["켜 두신 채널"]
    app -.->|"선택 검증기를 켤 때만"| oa["OpenAI"]
```

| 받는 곳 | 받는 것 |
|---|---|
| **GitHub** | 리뷰 코멘트, 비공개 저장소의 `.scamanager/` 커밋, 켜 두신 경우 승인 · 변경 요청 리뷰 · 머지. 보류한 까닭이 셋(fork 에서 온 PR · 닿은 민감 경로 · 검증기 판정) 가운데 하나면 그것을 알리는 PR 코멘트. 다른 까닭의 보류에는 따로 코멘트를 달지 않습니다. fork PR 의 점수가 승인 기준에 닿으면 SCAManager 가 냈던 변경 요청은 걷습니다. Railway 배포 알림을 켜면 실패한 빌드마다 이슈 — Railway API 토큰을 저장해 두면 빌드 로그 끝부분까지. «Auto-merge 실패 시 Issue 자동 생성» 을 켜면 자동 머지가 재시도(기본으로 켜짐)를 다 쓰고도 실패할 때 이슈 — 점수 · 기준 · 사유 · 권장 조치 |
| **본인의 데이터베이스** | 점수, diff 에서 뽑아낸 지적사항, AI 리뷰 본문 |
| **Anthropic** | 리뷰용 diff 와 커밋 메시지, 대시보드 · 저장소 인사이트용 최근 분석 요약, 모델 목록을 새로 받을 때 새로 나온 Claude 모델마다 짧은 고정 시험 호출 |
| **켜 두신 알림 채널** | [결과가 도착하는 곳](#결과가-도착하는-곳) 표에서 그 채널 줄에 적힌 것 |
| **OpenAI** | 선택 기능인 2차 검증기를 켜신 경우에만 — 그때는 diff · 점수 · AI 리뷰 요약 · 정적 분석 이슈(개수 상한 있음)를 받습니다. `VERIFIER_BASE_URL` 을 두면 OpenAI 대신 그 주소의 OpenAI 호환 서비스로 갑니다 |

전체 목록과 각각을 끄는 방법은 [SECURITY.md](SECURITY.md#data-egress) 에 있습니다.

취약점을 발견하셨다면 공개 이슈 대신
[비공개 advisory](https://github.com/xzawed/SCAManager/security/advisories/new) 로 알려 주세요.

## 문서

[아키텍처](docs/architecture.md) · [환경변수](docs/reference/env-vars.md) ·
[런북](docs/runbooks/) · [기여 안내](CONTRIBUTING.md) · [현재 수치](docs/STATE.md)

이 페이지의 스크린샷은 `py -3 scripts/capture_readme_hero.py` 로 다시 찍습니다.

## 라이선스

[Apache License 2.0](LICENSE). Copyright 2026 xzawed.

`src/analyzer/configs/semgrep/rules/` 의 벤더 GitLab SAST Semgrep 룰은 원래 라이선스(MIT, Apache-2.0, LGPL-3.0)를 유지합니다. 룰과 함께 받은 `LICENSE` · `COPYING.LESSER` 파일도 그대로 둡니다.
