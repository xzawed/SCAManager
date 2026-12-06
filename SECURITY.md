# Security Policy

No releases — **only `main` is supported**; redeploy from it.

## Reporting

**No public issue/PR/discussion** — [report privately](https://github.com/xzawed/SCAManager/security/advisories/new).

Include impact, the tested SHA, steps or a PoC. Test only deployments you own; keep no data that isn't yours.

Ack 5 days, verdict 14 days, advisory after fix. No SLA/bounty (single maintainer); nudge the thread after 14 silent days.

## Scope

**In:** webhook-signature bypass/replay; auth bypass (REST, internal-cron, CLI hook, Telegram callback); cross-tenant reads; stored-credential recovery; merge below the score gate or on a stale score; injection/traversal/SSRF/notification-injection via analyzed content; pre-auth DoS.

**Out:** your deploy config; findings presupposing your key, session, or shell; third-party services and the analyzers; scanner output without a PoC. Deliberate, not a bug: unescaped AI summaries in notifications.

## Data egress

- **GitHub API**, **`DATABASE_URL`** — files, diffs, scores, summaries (and, if enabled, an issue per failed auto-merge); unavoidable, self-host the DB.
- **Anthropic** — diff + commit message, analysis summaries for insights and, when the model list is refreshed, a test call per new model. **OpenAI** (merge verifier, off by default) — diff, score, AI summary and a capped list of static issues; `VERIFIER_BASE_URL` points it at another OpenAI-compatible host. Unset `ANTHROPIC_API_KEY`/`OPENAI_API_KEY`.
- **Telegram**, **Discord/Slack/n8n/webhook/SMTP** — score, grade and, per channel, AI summary · suggestions (README «Where results arrive»); n8n also gets every GitHub issue event (issue and sender objects, body capped) and, only with `N8N_RELAY_REPO_TOKEN` + `N8N_WEBHOOK_SECRET`, the owner's token; set `TELEGRAM_BOT_TOKEN` empty, unset `SMTP_*`, blank Settings URLs.
- **Railway** — deploy status, **not** source; blank the Railway token. With deploy alerts on, a failed build opens a GitHub issue that can carry the end of its build log. semgrep runs the rules vendored in `src/analyzer/configs/semgrep/` with metrics and the version check off — it does not contact semgrep.dev.
- Other analyzers are local; `golangci-lint`/`clippy` fetch uncached deps.

## Hardening

`SESSION_SECRET` 32+ random bytes · `TOKEN_ENCRYPTION_KEY` + `STRICT_TOKEN_ENCRYPTION=true` · `ENVIRONMENT=production` · HTTPS `APP_BASE_URL` · `GITHUB_WEBHOOK_SECRET` · `TELEGRAM_WEBHOOK_SECRET` · `INTERNAL_CRON_API_KEY` ≠ `API_KEY` · `DB_SSLMODE=require`, DB not public · review thresholds before `auto_merge`. Never `API_AUTH_DISABLED=1` in production (keyless REST then `503`). [env-vars.md](docs/reference/env-vars.md)
