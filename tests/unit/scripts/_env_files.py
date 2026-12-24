"""env 계열 파일 이름의 한 벌 — git 무시 · 커밋 훅 · 이미지 빌드 컨텍스트 시험이 같은 목록을 쓴다.

One list of env-like names, shared by the git-ignore, commit-hook and image build-context tests.
"""

ENV_FILES = [
    ".env", ".env.local", ".env.production", ".env.production.local", ".env.test-stash", ".env.bak",
    ".env-old", ".env_backup", ".env~", ".envrc", "prod.env", "deploy/.env", "deploy/.env.staging", "deploy/prod.env",
    "prod.env~", "#.env#", "prod.env.bak", "deploy/prod.env-old",
]
NOT_ENV_FILES = [
    ".env.example", "deploy/.env.example", "deploy/prod.env.example", "src/config.py", "docs/reference/env-vars.md",
    "src/environment.py", "web/vite-env.d.ts", "src/app.environment.ts",
]
