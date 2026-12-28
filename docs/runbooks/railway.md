# Railway 배포·운영

## 빌드·배포
- push 성공 ≠ 빌드 성공 — `Dockerfile`·`requirements*` 변경은 빌드 로그 실측(`Using detected Dockerfile`).
- 빌드 정본 = 루트 `Dockerfile`. 설치 실패를 삼키지 않는다(삼킨 실패는 레이어에 캐시된다). gem transitive 도 핀(`rubocop-ast`).
- 배포 설정 정본 = 대시보드 — 값·함정은 [deploy.md](../workflow/deploy.md). Start Command 는 비워 둔다(이미지 `CMD`).
- `GET /health`=`{"status":"ok"}`, 내부 상태 미노출(`tests/unit/test_main.py`).

## DB
- 호스트 = pooler(`*.pooler.supabase.com` — `aws-N` 접두는 프로젝트마다 다르다 · 정본은 Supabase 대시보드 Connect, 사용자 확인) — egress IPv4-only, direct `db.<ref>`(IPv6-only) 불가.
- `getaddrinfo`→호스트 / `Tenant or user not found`→user 접미사 `postgres.<ref>` / `password authentication failed`→credential / `Network unreachable`→IPv6.
- 연결 확인은 사용자가 `!` 로 돌린다 — 에이전트는 {host}×{user}×{port} 전수 probe(`connect_timeout=8` · 출력은 위 오류 분류만 · 비밀번호와 접속 주소는 찍지 않는다)를 만들어 건네고 결과를 받는다. 에이전트 몫은 관측 역할 읽기(`scripts/observe_db.py`)와 배포 · 로그 · 상태 읽기다. `select 1` 전 확정 보고 금지.
- `DB_FORCE_IPV4=true`(`src/database.py::_ipv4_connect_args(url:`)는 dual-stack 선호만 교정, IPv6-only 엔 no-op. 최후엔 유료 IPv4 add-on.

## DB 백업·복구
대시보드 조작은 모두 사용자 몫이다. 되돌리면 그 시점 뒤의 행은 사라진다.

1. **백업이 있는지 먼저 본다** — Supabase 대시보드 Database → Backups. 유료(Pro) 플랜은 날마다 자동으로 뜨고 7일 남는다. 무료 플랜은 자동 백업이 없다 — [공식 절차](https://supabase.com/docs/guides/platform/backups)의 `supabase db dump` 로 사용자가 떠서 리포 밖에 둔다(토큰 · 웹훅 비밀이 든 파일이다).
2. **지금 상태를 남긴다** — 되돌리기 전에 덤프를 하나 더 뜬다. 일부 행만 잃었으면 전체를 되돌리지 말고 새 프로젝트에 복원해 그 행만 옮긴다.
3. **되돌린다** — 백업을 골라 Restore. 끝날 때까지 DB 가 닫혀 앱은 오류를 낸다.
4. **역할의 비밀번호를 다시 넣는다** — 백업에는 직접 만든 역할의 비밀번호가 없다. 웹 · worker · 관측 역할([rls-role-separation.md](rls-role-separation.md) 의 목록)에 Railway 변수와 같은 값을 `ALTER ROLE` 로 넣는다.
5. **스키마를 맞춘다** — 사용자가 다시 배포하면 pre-deploy 의 `alembic upgrade head` 가 백업 뒤의 마이그레이션을 다시 적용한다.
6. **확인한다** — `/health` 는 DB 를 보지 않는다. 로그인해 저장소 목록이 보이는지, `/admin/rls-audit` 가 정상인지 본다. 토큰을 못 풀면 `TOKEN_ENCRYPTION_KEY` 가 백업 때와 다른 것이니 사용자가 다시 로그인한다.
7. **빠진 분석을 채운다** — 닫힌 동안 온 이벤트는 GitHub 저장소의 Webhooks → Recent Deliveries 에서 다시 보낸다.

## cron·스케일·변수
주기 작업 = `src/scheduler.py`(운영만) · replica 1 — [deploy.md](../workflow/deploy.md). `APP_BASE_URL` 없으면 OAuth redirect_uri·Webhook 이 `http://`. `postgres://`→`src/config.py` 변환. [`env-vars.md`](../reference/env-vars.md).
