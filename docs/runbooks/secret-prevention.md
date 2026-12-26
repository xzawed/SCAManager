# 시크릿 유출 방지

## 로컬 훅(새 머신 1회)

```bash
py -3 -m pip install -r requirements-dev.txt
git config --unset-all core.hooksPath  # 설정돼 있으면 설치 거부
py -3 -m pre_commit install  # 확인: check_precommit_installed.py
```

**맨 `install` 이 두 타입(pre-commit·commit-msg)을 함께 설치한다** — `.pre-commit-config.yaml::default_install_hook_types:`. `--hook-type` 은 그 값을 덮어 한 타입만 남긴다. `pre-push` 타입은 리포 게이트를 밀어내 금지.

같은 파일의 축: 코드 diff `.pre-commit-config.yaml::id: gitleaks`·`.pre-commit-config.yaml::id: check-secrets-in-diff`·`.pre-commit-config.yaml::id: check-db-url-in-diff`(자격이 든 DB 접속 주소 · docs 포함) / 커밋 메시지 `.pre-commit-config.yaml::id: check-commit-msg-secrets`(Telegram 1종만) / `.env` staged `.pre-commit-config.yaml::id: check-env-not-staged`. 이 밖(DB 가 아닌 내부 URL+인증정보)은 못 막는다. gitleaks 예외는 `.gitleaks.toml` 에 값으로만 더하고, 그 값이 운영 값이 아님을 같은 PR 에 적는다.

## CI `ci.yml` secret-scan

PR 은 `base..head`(`.github/workflows/ci.yml::base: ${{ github.event.pull_request.base.sha }}`) · push 는 `before..after`(`.github/workflows/ci.yml::base: ${{ github.event.before }}`) **diff 범위만**(`--only-verified --exclude-detectors=lob`). 첫 push·force-push skip, 과거 커밋 미검사 — 전수는 손으로, 값은 빼고 본다: trufflehog `git file:///pwd`(동일 플래그) `--json | jq -r '[.DetectorName, .SourceMetadata.Data.Git.commit, .SourceMetadata.Data.Git.file] | @tsv'` · `gh api .../secret-scanning/alerts --jq '.[] | [.number, .secret_type, .state] | @tsv'`.

## 유출 시

1. 폐기·재발급 → Railway 환경변수 교체(Telegram `@BotFather` `/revoke` · GitHub Tokens · Anthropic Console).
   `TOKEN_ENCRYPTION_KEY` 를 바꾸면 옛 키로 저장된 GitHub · Railway 토큰을 못 푼다 — 소유자가 다시 로그인하고 Railway 토큰을 다시 넣을 때까지 GitHub 호출은 401, Railway 로그 조회는 실패다(로그 `src/crypto.py::Stored token could not be decrypted`).
2. 범위는 커밋 **메시지까지** 재되 값은 열지 않는다(폐기는 1 의 발급처에서): 메시지 `git log --all -E --grep='[0-9]{8,12}:[A-Za-z0-9_-]{30,}' --format=%H` · diff `git log --all -E -G'[0-9]{8,12}:[A-Za-z0-9_-]{30,}' --format=%H` — 둘 다 커밋 목록만 낸다. squash 원본은 로컬에 없다: `gh api .../commits/<sha> --jq .commit.message | grep -cE '…'`(개수만).
3. 제거 — main 이력은 `git filter-repo --message-callback` 후 `push --force-with-lease`(재clone 공지). 도달 불가 커밋은 GitHub Support "Data removal request"(URL·SHA).
