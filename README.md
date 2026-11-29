<div align="center">

# 🛡️ SCAManager

**Static analysis + Claude AI review on every GitHub push and PR — scored, notified, gated.**

[![CI](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml)
[![CodeQL](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml)
[![pylint](https://img.shields.io/badge/pylint-9.99%2F10-brightgreen?style=flat-square&logo=python&logoColor=white)](src/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-yellow?style=flat-square)](LICENSE)

[🇰🇷 한국어](README.ko.md) · [How it works](#how-it-works) · [Quick start](#try-it-without-touching-github) · [Scoring](#how-the-score-works) · [The gate](#the-gate) · [Deploying](#deploying)

</div>

SCAManager watches a GitHub repository. Every time someone pushes a commit or opens a pull
request, it runs static analyzers over the changed files, asks Claude to review the diff, turns
both into a single score out of 100, and tells you about it. If you want it to, it can also act on
that score by itself — approve the pull request, ask for changes, or squash-merge it.

**You run it yourself.** There is no service to sign up for and no account to create. It lives on
your laptop, your server, or your own Railway project, and it talks to GitHub and Anthropic using
your own credentials. The Claude usage is billed to your Anthropic account, not to anyone else.

**It might be for you if** you review pull requests on GitHub, you want a consistent second
opinion on every one of them, and you would rather not hand your code to someone else's hosted
service to get it.

<div align="center">

<!-- 재생성 / regenerate: py -3 scripts/capture_readme_hero.py -->
![SCAManager dashboard](docs/readme/dashboard.png)

<sub>A local instance with seven days of seeded history — this is not what first boot looks like.
The AI cost card sits at zero because the seed data never called the API.</sub>

</div>

## How it works

```mermaid
flowchart LR
    push(["GitHub push<br/>or pull request"]) -->|signed webhook| app["SCAManager"]
    app --> static["Static analyzers<br/>on the changed files"]
    app --> claude["Claude<br/>reviews the diff"]
    static --> score{{"Score out of 100<br/>and a grade"}}
    claude --> score
    score --> store[("Your PostgreSQL")]
    score --> notify["Notifications"]
    score --> gate["PR gate<br/>(off until you turn it on)"]
    store --> ui["Web dashboard"]
```

| | What you get |
|---|---|
| 🔍 **Analysis** | Static analyzers chosen by file type, plus a Claude review of the diff against a per-language checklist |
| 💯 **One score** | Five parts that add up to 100 and a letter grade — the same rules for every push and pull request |
| 💬 **Feedback where you work** | A review comment on the pull request, and the channels you choose: Telegram, Discord, Slack, email, webhook, n8n, GitHub |
| 🚦 **An optional gate** | Approve, request changes or squash-merge by score — off until you switch it on, per repository |
| 📊 **A dashboard** | Trends, insights, a security view and every analysis in detail, in English, Korean or Japanese |
| 💻 **A CLI** | The same analysis on your working tree before you push — no GitHub involved |

## What it does to your repository

This is the part worth reading before you install anything. Some of it starts the moment you add
a repository; the rest stays off until you switch it on.

| | What happens | Default |
|---|---|---|
| **Analyze and score** | Every push and pull request is analyzed and scored. The result is stored and shown in the web UI. | **On** |
| **AI review** | Claude reviews the diff. Each review is a Claude API call billed to your Anthropic account — skipped when there is no key, the feature is off, or the diff is empty. | **On** |
| **PR review comment** | The review is posted as a comment on the pull request. | **On** |
| **Telegram** | A summary of every analysis. The bot token and chat ID are required to start the server, so this channel is always on. | **On** |
| **Other notifications** | Discord, Slack, email, webhook, n8n, GitHub commit comment, GitHub issue. | Off |
| **Approve / request changes** | Acts on GitHub for you, based on the score. | **Off** |
| **Squash-merge** | Merges the pull request once the score is high enough. | **Off** |

Analysis and scoring always run, and so does the Telegram summary. The other rows are configured
per repository, on that repository's **⚙️ Settings** page.

Two things happen once, when you add a repository, regardless of those settings: a **webhook is
installed** on it, and — for **private** repositories only — a small `.scamanager/` directory
(a config file and an opt-in pre-push hook script) is **committed** to it. Public repositories do
not get that commit.

## Try it without touching GitHub

Before wiring anything up — once you have cloned the repository and run `make install` (see
[Install and run](#install-and-run)) — you can run the same analysis over your working tree from
the command line. It reads local files and never calls GitHub:

```bash
cp .env.example .env                   # then fill SESSION_SECRET — see below
python -m src.cli review --base main   # compare against a branch
python -m src.cli review --staged      # or just what you have staged
python -m src.cli review --no-ai       # skip Claude entirely — no API key needed
```

| Flag | Meaning |
|---|---|
| `--base REF` | What to compare against (default `HEAD~1`) |
| `--staged` | Review only the staged changes (not with `--base`) |
| `--no-ai` | Static analysis only |
| `--json` | Machine-readable output |

The CLI exits with **2 when the grade is F**, so it can stand in a CI job or a git hook.

The CLI needs the same `.env` as the server, because settings are validated at import — but it
does not need a running database, a GitHub app, or GitHub at all. Two things to know:
without `SESSION_SECRET` even `--help` exits with a validation error, and the CLI reads
`ANTHROPIC_API_KEY` from your **shell environment**, not from `.env` — export it to get the AI part.

On Windows, use `py -3` in place of `python`.

## Running the server

### What you need first

| | |
|---|---|
| **Python 3.12** | The version CI runs. Newer usually works; 3.12 is what is tested. |
| **Node.js 20** | Only to build the CSS bundle, once. |
| **PostgreSQL** | A reachable database. SQLite is what the test suite uses; run the app on PostgreSQL. |
| **A GitHub OAuth app** | To sign in to the web UI. Not needed if you only want the CLI above. |
| **An Anthropic API key** | Optional — but without it there is no AI review, and no score can exceed 89. |

### Install and run

```bash
git clone https://github.com/xzawed/SCAManager.git && cd SCAManager
make install         # app deps + npm + semgrep in its own venv + pre-commit hooks
make css-build       # builds the Tailwind bundle (gitignored, so build it once)
cp .env.example .env
make run             # uvicorn on :8000, database migrations run at boot
```

If `make` is not available — on Windows, for instance — each of those targets is a few plain
commands. Open the [Makefile](Makefile), run them in order, substitute `py -3` for `python`, and
read `.venv-semgrep/bin` as `.venv-semgrep\Scripts`.

### Filling in `.env`

`.env.example` ships with working example values for most settings, but **`SESSION_SECRET` is
deliberately empty and the app will not start until you fill it** — in every environment, not just
production. Fill that and point `DATABASE_URL` at a real database, and it boots — the other
required values (Telegram) already have working examples.

| Variable | Why |
|---|---|
| **`SESSION_SECRET`** | Generate one with `openssl rand -hex 32`. Until it is set, startup fails with `SESSION_SECRET must be at least 32 characters long` — there is no development fallback. |
| **`ANTHROPIC_API_KEY`** | Without it there is no AI review, and no score can exceed 89. |
| **`GITHUB_CLIENT_ID` · `GITHUB_CLIENT_SECRET`** | From a GitHub OAuth app, for signing in to the web UI. |
| **`TELEGRAM_BOT_TOKEN` · `TELEGRAM_CHAT_ID`** | Required to start. The example values let a local run boot. |

Everything else is in [docs/reference/env-vars.md](docs/reference/env-vars.md).

### Adding your first repository

Open <http://localhost:8000>, sign in with GitHub, and choose **+ Add Repository**. That installs a
webhook on the repository (and, for private repositories, commits the `.scamanager/` files noted
above), and the next push is analyzed. From there, the repository's **⚙️ Settings** page decides
which notification channels are used and whether the gate may act on GitHub for you.

## How the score works

A commit starts at 100 points and is judged on five things:

| Part | Points | Where it comes from |
|---|---|---|
| Code quality | 25 | Static analyzers — each error costs 3, each warning 1 |
| Security | 20 | Static analyzers — each HIGH finding costs 7, each LOW or MEDIUM 2 |
| Commit message | 15 | Claude |
| Direction | 25 | Claude — does the change do what it claims, and is this a sensible way to do it |
| Tests | 15 | Claude |

```mermaid
pie showData title Where the 100 points come from
    "Code quality — static" : 25
    "Security — static" : 20
    "Commit message — Claude" : 15
    "Direction — Claude" : 25
    "Tests — Claude" : 15
```

| Grade | Score |
|---|---|
| **A** | 90 and above |
| **B** | 75 – 89 |
| **C** | 60 – 74 |
| **D** | 45 – 59 |
| **F** | below 45 |

Claude is responsible for 55 of those 100 points. When there is no usable AI review — no API key,
the feature switched off, or an empty diff — those three parts are not zeroed. They are replaced
by fixed neutral values worth 44 of the 55, which is why a flawless static run then tops out at
**89**: a B, never an A. The run is also flagged as unverified, so a score that never saw an AI
review can be told apart from one that did.

If the AI call genuinely failed — an API error, or a response that could not be parsed — the
analysis is kept but no score is stored.

The static half works the same way. 16 analyzers make up a fixed contract, and the Docker image
installs all of them. If one of them is missing and it applies to a file in the current change, that
analysis is marked **incomplete**, and the gate will not auto-approve or auto-merge it. A run that
could not analyze what it was given should not be able to score well.

<details>
<summary><b>Language coverage</b> — 49 for the AI review, 25 with a static analyzer</summary>

<br>

Claude reviews **49 languages**, each against its own checklist. **25** of those also have a static
analyzer behind them. There are **24 registered analyzers**; **16** of them are the contract
described above, and the rest run when their binary happens to be on `PATH`.

The Docker image installs the whole contract. A local `make install` provides only part of it, so
on such a machine a change in a language whose required analyzer is missing is marked incomplete —
use the image when you want the gate to act on everything. A missing *optional* analyzer is
skipped quietly. [docs/STATE.md](docs/STATE.md) carries the current counts.

Languages with static analysis:

`c · cpp · csharp · css · dart · dockerfile · go · html · java · javascript · kotlin · php ·
powershell · protobuf · python · ruby · rust · scala · shell · solidity · sql · swift ·
terraform · typescript · yaml`

</details>

## The gate

The gate is the part that acts on GitHub for you. It is off when you add a repository and stays
off until you decide otherwise on the settings page. It only acts on pull requests.

| Approve mode | What happens |
|---|---|
| `disabled` (default) | Nothing — the score is only reported |
| `auto` | Approves at 75 or above, requests changes below 50, leaves the rest alone |
| `semi-auto` | Sends a Telegram message with **Approve** / **Reject** buttons and waits for you |

Squash-merge is a separate switch (merge at 75 or above when enabled). All three thresholds are
yours to change. A merge that GitHub rejects because CI is still running is queued and retried,
not dropped.

Some results never act on GitHub, whatever the score:

| The gate holds back when… | Why |
|---|---|
| static analysis is **incomplete** | A required analyzer was missing or timed out — the score did not see everything |
| the AI review **failed** or the diff was **too large** to review whole | Part of the score is not a real review |
| the pull request **moved** after the analysis | The score belongs to an older head |
| the change touches **sensitive paths** (merge only) | Workflows, migrations, Dockerfiles, dependency manifests, secrets-like files |
| the optional **second-opinion verifier** objects (merge only) | When `OPENAI_API_KEY` is set, a second model checks the change and the review before a merge |

<details>
<summary><b>Before you use <code>semi-auto</code></b></summary>

<br>

The buttons need a per-repository Telegram chat ID on the settings page, a
`TELEGRAM_WEBHOOK_SECRET`, and a Telegram webhook pointed at `/api/webhook/telegram` with that
secret — register the webhook with Telegram's `setWebhook` yourself.

</details>

Notification channels are independent of one another, so a webhook that starts failing does not
stop the rest from being delivered.

## The dashboard

<div align="center">

<!-- 재생성 / regenerate: py -3 scripts/capture_readme_hero.py -->
![Part of one analysis: the score breakdown, Claude's summary and its suggestions](docs/readme/analysis.png)

<sub>Part of one analysis — the score breakdown, Claude's summary and its suggestions. Seeded demo data;
the static findings, per-file notes and feedback buttons sit further down the same page.</sub>

</div>

| Page | What it shows |
|---|---|
| **Dashboard** | Overview KPIs and trends, AI-written insights, a security view of GitHub code-scanning and secret-scanning alerts, your usage, and a per-repository report |
| **Repository** | Analysis history, the score chart and this month's AI cost |
| **Analysis** | The breakdown, Claude's review, static findings, 👍/👎 feedback, and one-click GitHub issues from a finding |
| **Insights** | Recurring issues, problem files and the most common AI suggestions over 7, 30 or 90 days |
| **Settings** | Notification channels, the gate, the review model and presets (`minimal` · `standard` · `strict`) |

The interface comes in **English, Korean and Japanese** and four themes (dark, light, pastel,
catppuccin), and can be installed to a phone's home screen.

## Notifications

| Channel | What arrives | How to turn it on |
|---|---|---|
| **Telegram** | Score, breakdown, top issues and the AI summary | Always on — the bot token and chat ID are required to start |
| **Discord** · **Slack** | The same summary as an embed or attachment | A webhook URL on the settings page |
| **Email** | An HTML report | `SMTP_HOST` on the server plus recipients on the settings page |
| **Webhook** · **n8n** | The full result as JSON (n8n requests can be HMAC-signed) | A URL on the settings page |
| **GitHub commit comment** | The review on the commit, for pushes | A switch on the settings page |
| **GitHub issue** | An issue for a low score or a bandit HIGH finding | A switch on the settings page |

Every channel carries the same warning when a score is unreliable (static analysis incomplete,
AI review missing or failed).

## Deploying

**Railway** — connect the repository, add a PostgreSQL database, and set the variables above plus
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (required — the app does not start without them),
`ANTHROPIC_API_KEY` and an `APP_BASE_URL`. That URL has to be `https://`; over plain `http://` both
the OAuth redirect and GitHub's webhook delivery fail. Two settings live in the Railway dashboard,
not in the repository: the pre-deploy command `alembic upgrade head` and the healthcheck path
`/health`. The [runbook](docs/runbooks/railway.md) has the specifics.

**Anywhere else** — it is an ordinary ASGI application. Use the Docker image if you want every
required analyzer installed:

```bash
uvicorn src.main:app --host 0.0.0.0 --port 8000 --proxy-headers
```

Background work — merge retries, the weekly report, trend alerts and the daily security scan —
runs only in production mode (`ENVIRONMENT=production`, or an `https://` `APP_BASE_URL`).

## What leaves your machine

Running it yourself is not the same as nothing leaving your network. Your diffs and scores reach:

| Destination | What it receives |
|---|---|
| **GitHub** | The review comment, the `.scamanager/` commit on private repositories, and any approve or merge you enable |
| **Your own database** | Scores, findings derived from the diff, and the AI review text |
| **Anthropic** | The diff itself, for the review |
| **Any notification channel you turn on** | Score summaries |
| **OpenAI** | Only if you enable the optional second-opinion verifier |

[SECURITY.md](SECURITY.md#data-egress) has the full table, and how to switch each one off.

## Documentation

[Architecture](docs/architecture.md) · [Environment variables](docs/reference/env-vars.md) ·
[Runbooks](docs/runbooks/) · [Contributing](CONTRIBUTING.md) · [Current numbers](docs/STATE.md)

Found a vulnerability? Please open a
[private advisory](https://github.com/xzawed/SCAManager/security/advisories/new) rather than a
public issue.

## License

[Apache License 2.0](LICENSE). Copyright 2026 xzawed.

Vendored GitLab SAST Semgrep rules in `src/analyzer/configs/semgrep/rules/` keep their own licenses (MIT, Apache-2.0, LGPL-3.0) and the `LICENSE` / `COPYING.LESSER` files shipped with them.
