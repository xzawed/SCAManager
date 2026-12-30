<div align="center">

<!-- 배너 재생성 없음(손으로 쓴 SVG) / hand-written SVG banners -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/banner-dark.svg">
  <img alt="SCAManager" src="docs/readme/banner-light.svg" width="100%">
</picture>

**Static analysis + Claude AI review on every GitHub push and PR — scored, notified, gated.**

[![CI](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/ci.yml)
[![CodeQL](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml/badge.svg)](https://github.com/xzawed/SCAManager/actions/workflows/codeql.yml)
[![pylint](https://img.shields.io/badge/pylint-9.99%2F10-brightgreen?style=flat-square&logo=python&logoColor=white)](src/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-yellow?style=flat-square)](LICENSE)

[🇰🇷 한국어](README.ko.md) · [At a glance](#at-a-glance) · [Tour](#a-tour-of-the-app) · [How it works](#how-it-works) · [Scoring](#how-the-score-works) · [The gate](#the-gate) · [Install](#running-the-server) · [Operate](#operating-it) · [Update](#updating)

</div>

SCAManager watches a GitHub repository. Every time someone pushes a commit or opens a pull
request, it runs static analyzers over the changed files, asks Claude to review the diff, turns
both into a single score out of 100, and tells you about it. If you want it to, it can also act on
that score by itself — approve the pull request, ask for changes, or squash-merge it.

**You run it yourself.** There is no service to sign up for and no account to create. It lives on
your laptop, your server, or your own Railway project, and it talks to GitHub and Anthropic using
your own credentials. The Claude usage is billed to your Anthropic account, not to anyone else.

## At a glance

<div align="center">

<!-- 재생성 / regenerate: py -3 scripts/capture_readme_hero.py -->
<img src="docs/readme/dashboard.png" alt="The SCAManager dashboard: average score, analysis count, security issues, active repositories and a seven-day score trend" width="100%">

<sub>The dashboard of a local instance with seeded demo data for three demo repositories — this is not what
first boot looks like. The AI cost card reads zero because the seed never called the API.</sub>

</div>

| | What you get |
|---|---|
| 🔍 **Analysis** | Static analyzers chosen by file type, plus a Claude review of the diff against a per-language checklist |
| 💯 **One score** | Five parts that add up to 100 and a letter grade — the same rules for every push and pull request |
| 💬 **Feedback where you work** | A review comment on the pull request, and the channels you choose: Telegram, Discord, Slack, email, webhook, n8n, GitHub |
| 🚦 **An optional gate** | Approve, request changes or squash-merge by score — off until you switch it on, per repository |
| 📊 **A dashboard** | Trends, insights, a security view and every analysis in detail, in English, Korean or Japanese |
| 💻 **A CLI** | The same analysis on your working tree before you push — no GitHub involved |

### How it helps

| In a review today… | …with SCAManager |
|---|---|
| Two reviewers judge the same change differently | Every push and pull request is judged on the same five parts, with the same weights |
| Linter output is buried in a CI log nobody opens | Findings sit next to the score, per file, on one page — and in the pull request comment |
| An AI review means pasting a diff into a chat window | Claude reviews the diff on its own, against a checklist for that language |
| A weak pull request gets merged on a busy afternoon | The optional gate can request changes below a threshold, and holds back when static analysis was incomplete or the AI review failed |
| Nobody can say whether quality is getting better | The dashboard shows trends, recurring issues and AI-written insights per repository |
| The code is not allowed to leave your control | It is self-hosted; the only third party that sees a diff by default is Anthropic, for the review ([what leaves your machine](#data-and-security)) |

**It might be for you if** you review pull requests on GitHub, you want a consistent second
opinion on every one of them, and you would rather not hand your code to someone else's hosted
service to get it.

### What it does to your repository

This is the part worth reading before you install anything. Some of it starts the moment you add
a repository; the rest stays off until you switch it on.

| | What happens | Default |
|---|---|---|
| **Analyze and score** | Every push and pull request is analyzed and scored. The result is stored and shown in the web UI. | **On** |
| **AI review** | Claude reviews the diff. Each review is a Claude API call billed to your Anthropic account — skipped when there is no key, the feature is off, or the diff is empty. The dashboard and repository insights are Claude calls too, billed the same way. | **On** |
| **PR review comment** | The review is posted as a comment on the pull request. | **On** |
| **Telegram** | A summary of every analysis, whenever a bot token and a chat ID (global or per repository) are set. When a pull request re-analyzes a commit whose push was already announced, no second summary is sent. The variables must exist for the server to start; an empty `TELEGRAM_BOT_TOKEN` switches Telegram off. | **On** |
| **Other notifications** | Discord, Slack, email, webhook, n8n, GitHub commit comment, GitHub issue. | Off |
| **Approve / request changes** | Acts on GitHub for you, based on the score. | **Off** |
| **Squash-merge** | Merges the pull request once the score is high enough. | **Off** |

Analysis and scoring always run, and Telegram follows the server variables above. The other rows are
configured per repository, on that repository's **⚙️ Settings** page.

Two things happen once, when you add a repository, regardless of those settings: a **webhook is
installed** on it, and — for **private** repositories only — a small `.scamanager/` directory
(a config file and an opt-in pre-push hook script) is **committed** to it. Public repositories do
not get that commit. The config file holds a token that can submit review results for that
repository, so leave the directory out of any copy you publish.

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## A tour of the app

Every screen below is a real capture of the running app, taken by
[`scripts/capture_readme_hero.py`](scripts/capture_readme_hero.py) against seeded demo data
(`owner/demo`, `owner/demo-api`, `owner/demo-web`). The capture runs with every outbound request
cut off, so the AI insights and security alerts on these screens are seeded demo content too.

### Dashboard

<table>
<tr>
<td width="50%"><img src="docs/readme/dashboard-insight.png" alt="Dashboard insight tab: what went well, what to watch, key numbers and next steps"></td>
<td width="50%"><img src="docs/readme/dashboard-security.png" alt="Dashboard security tab: open and closed GitHub code-scanning and secret-scanning alerts"></td>
</tr>
<tr>
<td><b>Insight</b> — Claude reads the period's analyses and writes what went well, what to watch and what
to do next, next to numbers taken straight from the database.</td>
<td><b>Security</b> — GitHub code-scanning and secret-scanning alerts across your repositories, open and
closed.</td>
</tr>
</table>

### Repositories and analyses

<table>
<tr>
<td width="50%"><img src="docs/readme/overview.png" alt="Overview page: one card per repository with its average score and run count"></td>
<td width="50%"><img src="docs/readme/repo.png" alt="Repository page: score trend chart, average, highest and lowest score"></td>
</tr>
<tr>
<td><b>Overview</b> — one card per repository, with its average score and how many runs it has had.</td>
<td><b>Repository</b> — the score over time, this month's AI cost and the analysis history.</td>
</tr>
<tr>
<td><img src="docs/readme/analysis.png" alt="Analysis page: the score breakdown, Claude's summary and suggestions"></td>
<td><img src="docs/readme/analysis-findings.png" alt="Analysis page: category feedback, per-file notes and static analysis findings"></td>
</tr>
<tr>
<td><b>Analysis</b> — the five-part breakdown, Claude's summary and its suggestions.</td>
<td>Further down the same page — feedback per category, notes per file, and every static finding with its
tool and line.</td>
</tr>
</table>

### Insights and settings

<table>
<tr>
<td width="50%"><img src="docs/readme/insights.png" alt="Repository insights: average score, top recurring issue, an AI diagnosis and a recurring-issue ranking"></td>
<td width="50%"><img src="docs/readme/settings.png" alt="Repository settings: presets, AI review, PR comment and auto-merge switches"></td>
</tr>
<tr>
<td><b>Insights</b> — recurring issues, problem files and an AI diagnosis over 7, 30 or 90 days.</td>
<td><b>Settings</b> — one page per repository: presets, notification channels and the gate.</td>
</tr>
</table>

### On a phone, in your language, in your colours

<table>
<tr>
<td width="25%"><img src="docs/readme/dashboard-mobile.png" alt="Dashboard on a phone-sized screen"></td>
<td width="25%"><img src="docs/readme/analysis-mobile.png" alt="Analysis page on a phone-sized screen with the score feedback buttons"></td>
<td width="50%"><img src="docs/readme/dashboard.ko.png" alt="Dashboard in Korean"><br><img src="docs/readme/dashboard.ja.png" alt="Dashboard in Japanese"></td> <!-- locale-on-purpose -->
</tr>
<tr>
<td colspan="2">The layout adapts to a phone, and the app can be installed to the home screen.</td>
<td>English, Korean and Japanese — chosen per user.</td>
</tr>
</table>

<table>
<tr>
<td width="33%"><img src="docs/readme/theme-light.png" alt="Light theme"></td>
<td width="33%"><img src="docs/readme/theme-pastel.png" alt="Pastel theme"></td>
<td width="33%"><img src="docs/readme/theme-catppuccin.png" alt="Catppuccin theme, listed as Developer in the theme menu"></td>
</tr>
<tr>
<td>Light</td>
<td>Pastel</td>
<td>Catppuccin (shown as <i>Developer</i> in the theme menu) — the screens above use Dark</td>
</tr>
</table>

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## Where results arrive

The web UI is one place a result shows up. The others are where you already work. The cards below
are **reproductions, not screenshots of those apps**: [`scripts/readme_previews.py`](scripts/readme_previews.py)
feeds the demo analysis to SCAManager's own message code (`src/notifier/`, `src/cli/formatter.py`)
and draws what it produces on a neutral card.

<table>
<tr>
<td width="50%"><img src="docs/readme/preview-github.png" alt="Reproduced pull request review comment with the score table, AI summary, feedback and findings"></td>
<td width="50%"><img src="docs/readme/preview-cli.png" alt="Reproduced terminal output of python -m src.cli review"></td>
</tr>
<tr>
<td><b>Pull request comment</b> — the full review, posted on the pull request.</td>
<td><b>CLI</b> — the same review in your terminal, before you push.</td>
</tr>
<tr>
<td><img src="docs/readme/preview-telegram.png" alt="Reproduced Telegram summary"></td>
<td><img src="docs/readme/preview-email.png" alt="Reproduced HTML email report"></td>
</tr>
<tr>
<td><b>Telegram</b> — a summary of every analysis.</td>
<td><b>Email</b> — an HTML report.</td>
</tr>
<tr>
<td><img src="docs/readme/preview-discord.png" alt="Reproduced Discord embed"></td>
<td><img src="docs/readme/preview-slack.png" alt="Reproduced Slack attachment"></td>
</tr>
<tr>
<td><b>Discord</b> — an embed through a webhook.</td>
<td><b>Slack</b> — an attachment through a webhook.</td>
</tr>
</table>

| Channel | What arrives | How to turn it on |
|---|---|---|
| **PR review comment** | The full review on the pull request | On by default — a switch on the settings page |
| **Telegram** | Score, breakdown, top issues, the AI summary and suggestions. Also `semi-auto` approval requests and the replies to their buttons; auto-merge progress (waiting for CI, merged on a retry, retry stopped, failed); weekly reports; alerts for score trends, stuck analyses, the database refusing writes and Claude model changes or failures; a notice that a repository's owner has to sign in again (sent when a push or pull request could not be analyzed, normally at most once a day); a daily summary of Claude model news; and replies to `/connect`, `/stats` and `/settings` | On when the bot token and a chat ID are set — an empty token switches it off |
| **Discord** · **Slack** | Score, breakdown, top issues and the AI summary — no suggestions — as an embed or attachment | A webhook URL on the settings page |
| **Email** | An HTML report | `SMTP_HOST` on the server plus recipients on the settings page |
| **Webhook** · **n8n** | JSON — the webhook gets the score, grade, breakdown, AI summary, suggestions and issue count; n8n gets the score, grade and breakdown, plus every issue event on the repository (the issue and sender as GitHub sends them, body length-capped — and the owner's GitHub token only if `N8N_RELAY_REPO_TOKEN` and `N8N_WEBHOOK_SECRET` are both set); its requests can be HMAC-signed | A URL on the settings page |
| **GitHub commit comment** | The review on the commit, for pushes | A switch on the settings page |
| **GitHub issue** | An issue for a low score or a bandit HIGH finding | A switch on the settings page |

Discord, Slack, webhook and n8n URLs must be public `https://` addresses: the settings page refuses `http://` and private or loopback IP addresses, and every send checks again that the host name does not resolve to one.

Every channel carries the same warning when a score is unreliable (static analysis incomplete, a
language no analyzer or only the generic scanner saw, AI review missing or failed). A file nothing analyzed
because you turned its analyzer off gets no such warning. Channels are independent of one another, so a webhook that starts
failing does not stop the rest from being delivered.

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## How it works

SCAManager is one FastAPI application. It receives GitHub's webhook, does the work in the
background, and keeps everything in your PostgreSQL database.

```mermaid
flowchart LR
    subgraph gh["GitHub"]
        repo["Your repository"]
    end
    subgraph app["SCAManager (one FastAPI app)"]
        hook["Webhook receiver<br/>checks the signature"]
        pipe["Analysis pipeline"]
        static["Static analyzers"]
        review["Claude review"]
        scorer["Scorer"]
        gate["PR gate"]
        notify["Notifiers"]
        ui["Web dashboard<br/>and settings"]
        sched["Scheduler<br/>(production only)"]
    end
    db[("Your PostgreSQL")]
    anthropic["Anthropic API"]
    channels["Telegram · Discord · Slack<br/>email · webhook · n8n"]

    repo -- "push / pull request" --> hook
    hook --> pipe
    pipe --> static
    pipe --> review
    review -- "the diff" --> anthropic
    static --> scorer
    review --> scorer
    scorer --> db
    scorer --> gate
    scorer --> notify
    gate -- "approve · request changes · merge" --> repo
    notify -- "PR comment" --> repo
    notify --> channels
    db --> ui
    sched --> db
```

### One commit, start to finish

```mermaid
sequenceDiagram
    autonumber
    participant GH as GitHub
    participant W as Webhook receiver
    participant P as Pipeline
    participant S as Static analyzers
    participant C as Claude
    participant DB as PostgreSQL
    participant G as PR gate
    participant N as Notifiers
    GH->>W: push or pull_request event (signed)
    W-->>GH: 202 Accepted — the work continues in the background
    W->>P: start the analysis
    P->>GH: fetch the changed files
    par at the same time
        P->>S: analyze each file
    and
        P->>C: review the diff
    end
    P->>P: add up the score and the grade
    P->>DB: save the analysis
    opt pull requests only
        P->>G: approve · request changes · merge, or hold back
        G->>GH: act on the pull request
    end
    P->>N: send to every channel that is on
    N->>GH: review comment
```

### What the pipeline checks along the way

```mermaid
flowchart TD
    start(["Webhook accepted"]) --> files{"Any files<br/>to analyze?"}
    files -- "no" --> done(["Nothing to score — ends quietly"])
    files -- "yes" --> both["Static analysis and Claude review<br/>run side by side"]
    both --> deadline{"Static analysis<br/>finished in time?"}
    deadline -- "no" --> incomplete["Keep the finished files,<br/>mark the run incomplete"]
    deadline -- "yes" --> ai
    incomplete --> ai{"AI review?"}
    ai -- "succeeded" --> score["Score from both halves"]
    ai -- "no key · switched off · empty diff" --> neutral["Fixed neutral AI parts,<br/>marked unverified"]
    ai -- "API error · unreadable reply" --> noscore["Analysis kept,<br/>no score stored"]
    neutral --> score
    score --> save["Save, then gate and notify"]
    noscore --> save
```

### Background jobs

These run inside the app, and only in production mode — `ENVIRONMENT=production`, or an `https://`
`APP_BASE_URL`. `SCHEDULER_DISABLED` switches them all off.

| Job | What it does |
|---|---|
| `retry-pending-merges` | Retries merges that GitHub refused because CI was still running |
| `sweep-orphans` | Finds analyses that were lost mid-run (a restart, a crash) and records them |
| `trend` | Checks score trends and sends alerts |
| `retention-sweep` | Deletes data past its retention period |
| `weekly-reports` | Sends the weekly report |
| `scan-security` | Pulls GitHub code-scanning and secret-scanning alerts for the security view |
| `db-heartbeat` | Checks that the database can still be written to, recovers a read-only session and alerts |
| `sync-claude-models` | Refreshes the list of Claude models the settings page offers |
| `claude-model-digest` | Sends the operator a daily summary of Claude model news, only when there is something to report |

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## How the score works

A commit starts at 100 points and is judged on five things:

| Part | Points | Where it comes from |
|---|---|---|
| Code quality | 25 | Static analyzers — each error costs 3, each warning 1 |
| Security | 20 | Static analyzers — each security finding rated as an error costs 7, as a warning 2 |
| Commit message | 15 | Claude |
| Direction | 25 | Claude — does the change do what it claims, and is this a sensible way to do it |
| Tests | 15 | Claude |

```mermaid
%%{init: {"themeVariables": {"pie1": "#1d4ed8", "pie2": "#0f766e", "pie3": "#b45309", "pie4": "#be123c", "pie5": "#6d28d9", "pieSectionTextColor": "#ffffff", "pieStrokeColor": "#ffffff", "pieOpacity": "1"}}}%%
pie showData
    title Where the 100 points come from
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

### When there is no AI review

Claude is responsible for 55 of those 100 points. When there is no usable AI review — no API key,
the feature switched off, or an empty diff — those three parts are not zeroed. They are replaced
by fixed neutral values worth 44 of the 55, which is why a flawless static run then tops out at
**89**: a B, never an A. The run is also flagged as unverified, so a score that never saw an AI
review can be told apart from one that did.

```mermaid
flowchart LR
    q{"Usable AI review?"}
    q -- "yes" --> real["Claude scores commit message,<br/>direction and tests"]
    q -- "no key · off · empty diff" --> fixed["Fixed neutral values<br/>instead of zero"]
    fixed --> cap["Top score is a B,<br/>flagged unverified"]
    q -- "the call failed" --> none["Analysis kept,<br/>no score stored"]
```

If the AI call genuinely failed — an API error, or a response that could not be parsed — the
analysis is kept but no score is stored.

### When static analysis is incomplete

The static half works the same way. A fixed set of analyzers makes up a contract, and the Docker
image installs all of them. If one of them is missing and it applies to a file in the current change, that
analysis is marked **incomplete**, and the gate will not auto-approve or auto-merge it. The same
holds when a required analyzer is installed but cannot run on a file and nothing else analyzed it —
a Solidity contract none of the image's compilers fits — unless you turned off an analyzer that
covers that file. A run that could not analyze what it was given should not be able to score well.

| Why it is incomplete | What to do |
|---|---|
| A required analyzer is not installed | Run the Docker image, which installs the whole contract |
| An analyzer timed out or failed | The server log names the analyzer, or, when the whole run passed its time limit, the file it was on. Fix any syntax error and split a large file or change; if it still fails, review and merge it yourself |
| A SQL file is over 20000 bytes, which sqlfluff skips | Split the file, or review and merge it yourself |
| A Solidity contract asks for a compiler the image does not carry | Pin a pragma one of the image's compilers satisfies |
| A Solidity contract imports another file | It stays incomplete; review and merge it yourself |
| GitHub did not return a changed file (rate limit, server error) | Push again once GitHub recovers |
| A source file in a language SCAManager supports is over 512 KB | Split the file, or review and merge it yourself |
| A source file in a language SCAManager supports is not in UTF-8 | Save it as UTF-8 |
| The change is too large to read in full (SCAManager stops after 200 files or 10 MB) | Split the change, or review and merge it yourself |
| A Terraform file, or a Python file other than a test, has broken syntax | Fix the syntax |
| A submodule changed | Review and merge the change yourself |

When SCAManager could not get a file's text, the kind of file decides:

| The file | Incomplete? |
|---|---|
| A required or installed analyzer reads files like it | Yes |
| Its language is known but no such analyzer reads it (in the Docker image: Rust, PHP, PowerShell, CSS, Dart, Protobuf, HTML and `.hcl` files, among others) | Only if GitHub gives no diff for it either. Otherwise it is reported as not checked |
| Its language cannot be told (an image, CSV, JSON, `LICENSE`) | Only if GitHub did not answer, SCAManager had already stopped reading, or a file without an extension came back empty. One large image, CSV or JSON file is not enough |

When the AI review runs, a diff too large for it still holds the gate back, whatever the file.

<details>
<summary><b>Language coverage</b></summary>

<br>

Claude reviews **49 languages**, each against its own checklist. **22** of those also have a dedicated static
analyzer behind them, and the Docker image runs one for **12** of them, plus Solidity when one of its compilers fits the contract.
There are **24 registered analyzers**; **16** of them are the contract described above, and the rest
run when their binary happens to be on `PATH`.

The Docker image installs the whole contract. A local install provides only part of it, so on such
a machine a change in a language whose required analyzer is missing is marked incomplete — use the
image when you want the gate to act on everything. A missing *optional* analyzer is skipped
quietly. [docs/STATE.md](docs/STATE.md) carries the current counts.

Analyzed by the Docker image:
`c · cpp · dockerfile · go · javascript · python · ruby · shell · sql · terraform · typescript · yaml`

Go is analyzed one file at a time. The dedicated analyzer cannot read a file that imports another package or an external module, or that uses a name defined in another file of its package or syntax or standard library newer than Go 1.27; only the Semgrep rules cover it, and the result says so. Syntax errors in the file still cost points, and unused names are not reported because another file may use them.

TypeScript is also analyzed one file at a time, without your `tsconfig.json` or your packages. Syntax errors and mistakes that are errors in any project, such as a duplicate declaration, cost points; type errors are not reported. In `.d.ts` files little beyond syntax errors is found.

Analyzed by the Docker image only for files one of its compilers can build:
`solidity`

The image installs solc **0.4.26 · 0.5.17 · 0.6.12 · 0.7.6 · 0.8.20 · 0.8.39 · 0.9.0** (0.9.0 only for a contract no older version satisfies). A contract whose pragma none of them satisfies gets no analyzer at all — SCAManager's Semgrep step does not cover Solidity — so its static analysis is marked **incomplete** and the gate holds back. Pin a version one of them satisfies. A contract that imports another file is also **incomplete**: each changed file is analyzed on its own, so the compiler cannot find the import.

Only with an analyzer or runtime you install yourself:
`css · dart · html · kotlin · php · powershell · protobuf · rust · swift`

In the Docker image, seen only by Semgrep's generic rules, so the score is marked unreliable:
`csharp · java · kotlin · scala · swift`

The image carries `ktlint` but no Java runtime, so Kotlin gets its dedicated analyzer only where you add one.

</details>

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## The gate

The gate is the part that acts on GitHub for you. It is off when you add a repository and stays
off until you decide otherwise on the settings page. It only acts on pull requests.

| Approve mode | What happens |
|---|---|
| `disabled` (default) | Nothing — the score is only reported |
| `auto` | Approves at 75 or above, requests changes below 50, leaves the rest alone. Pull requests from forks are never approved automatically |
| `semi-auto` | Sends a Telegram message with **Approve** / **Reject** buttons and waits for you |

Squash-merge is a separate switch (merge at 75 or above when enabled). All three thresholds are
yours to change. A merge that GitHub rejects because CI is still running is queued and retried,
not dropped.

```mermaid
flowchart TD
    pr(["Analysis of a pull request"]) --> hold{"AI review failed,<br/>or the PR moved on?"}
    hold -- "yes" --> stop(["Hold back — report only"])
    hold -- "no" --> mode{"Approve mode"}
    mode -- "disabled" --> report(["Report only"])
    mode -- "auto" --> th{"Score vs thresholds"}
    th -- "at or above approve" --> approve["Approve<br/>(not from a fork or<br/>a partial result)"]
    th -- "below reject" --> changes["Request changes"]
    th -- "in between" --> leave["Leave it"]
    mode -- "semi-auto" --> tg["Telegram buttons —<br/>you decide"]
    pr --> merge{"Squash-merge on and<br/>score at or above merge?"}
    merge -- "yes, and no merge hold" --> squash["Squash-merge<br/>(retried while CI runs)"]
    merge -- "no" --> nomerge(["No merge"])
```

Some results hold the gate back, whatever the score. The first row, and a diff too large to review whole, are
partial results: they are never approved or merged automatically, but a score below the reject threshold still
requests changes and a `semi-auto` request still goes out — both say that only part of the change was seen.

| The gate holds back when… | Why |
|---|---|
| static analysis is **incomplete** | The score did not see everything — [causes and fixes](#when-static-analysis-is-incomplete) |
| the AI review **failed** or the diff was **too large** to review whole | Part of the score is not a real review |
| the pull request **moved** or its **target branch changed** after the analysis | The score belongs to an older head or target. A changed target cancels any waiting merge and starts a new analysis |
| the pull request comes from a **fork**, or GitHub could not say where it comes from (automatic approval and automatic merge) | Only someone with write access can put a branch in the repository itself, so SCAManager approves and merges on its own only those. It can still request changes, and a `semi-auto` request still goes to a person |
| the change touches **sensitive paths** (merge only) | In any repository, not only SCAManager's own. A name matches at any depth unless it starts with a slash, which means the repository root; letter case does not matter; *ext* stands for one extension made of letters only, and a star for any run of characters without a slash, possibly none. Held: `auth*.ext`, `oauth*.ext`, `oidc*.ext`, `saml*.ext`, `session*.ext`, `login*.ext`, `logout*.ext`, `token*.ext`, `jwt*.ext`, `secret*.ext`, `credential*.ext`, `password*.ext`, `passwd*.ext`, `permission*.ext`, `rbac*.ext`, `acl*.ext`; `crypto.ext`; anything under `auth/`, `alembic/`, `migration/`, `migrations/` or `/.github/workflows/`; `main.py`, `logging_config.py`, `alembic.ini`, `Dockerfile` with no suffix, `.dockerignore`, `requirements*.txt`, `pyproject.toml`, `package.json`, `package-lock.json`, `railway.toml`, `nixpacks.toml`; and paths shaped like SCAManager's own security files — `models/user.py`, `api/users.py`, `api/repos.py`, `api/hook.py`, `api/internal_cron.py`, `ui/routes/settings.py`, `ui/routes/add_repo.py`, `webhook/validator.py`, `webhook/providers/*.py`, `gate/telegram_gate.py`, `notifier/n8n.py`, `notifier/_http.py`, `shared/log_safety.py`, `shared/ssrf.py`, `shared/secure_compare.py`. Not held: `crypto.service.ts`, `auth.py3`, `credentials` with no extension, `pkg/.github/workflows/ci.yml`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle`, `Gemfile`, `composer.json`, `yarn.lock`, `poetry.lock`, `Dockerfile.prod`, `my_secrets.py` |
| the optional **second-opinion verifier** objects (merge only) | When `OPENAI_API_KEY` is set, a second model checks the change and the review before a merge — and the merge also stops when that check fails or the diff is too large to send |

<details>
<summary><b>Before you use <code>semi-auto</code></b></summary>

<br>

The buttons need a per-repository Telegram chat ID on the settings page, a
`TELEGRAM_WEBHOOK_SECRET`, and a Telegram webhook pointed at `/api/webhook/telegram` with that
secret — register the webhook with Telegram's `setWebhook` yourself.

</details>

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## Running the server

### Which way to run it

```mermaid
flowchart TD
    want{"What do you want?"}
    want -- "A score for my working tree,<br/>no server" --> cli["CLI only<br/>(local install, no database needed)"]
    want -- "The whole service" --> where{"Where will it run?"}
    where -- "My own machine" --> local["Local install<br/>+ PostgreSQL"]
    where -- "A server with Docker" --> docker["Docker image<br/>(every required analyzer included)"]
    where -- "A managed platform" --> railway["Railway<br/>(builds the same Dockerfile)"]
    local --> reach{"Can GitHub reach it<br/>over https?"}
    reach -- "no" --> tunnel["Put an https address in front<br/>and set APP_BASE_URL — or use<br/>Docker / Railway on a server"]
    reach -- "yes" --> ready(["Add a repository"])
    docker --> ready
    railway --> ready
```

GitHub delivers webhooks to the address the app gives it when you add a repository: `APP_BASE_URL`
if you set it, otherwise the address you opened the app at. A server only reachable as
`localhost` signs you in and shows the dashboard, but **GitHub cannot deliver pushes to it**.

### What you need first

| | |
|---|---|
| **Python 3.12** | The version CI and the Docker image run. Newer usually works; 3.12 is what is tested. |
| **Node.js 24** | Only to build the CSS bundle, once. |
| **PostgreSQL** | A reachable database. SQLite is what the test suite uses; run the app on PostgreSQL. |
| **A GitHub OAuth app** | To sign in to the web UI. Not needed if you only want the CLI. |
| **A Telegram bot** | The bot token and a chat ID are required to start the server. |
| **An Anthropic API key** | Optional — but without it the server runs no AI review, and no score can exceed 89 (a pre-push hook check that sends its own review is the exception). |
| **Docker** | Only for the Docker path. |

### Local install

```bash
git clone https://github.com/xzawed/SCAManager.git && cd SCAManager
python3.12 -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
npm ci && npm run build                # the CSS bundle is not committed — build it once
cp .env.example .env                   # then fill SESSION_SECRET and DATABASE_URL — see below
uvicorn src.main:app --port 8000       # migrations run at boot
```

Open <http://localhost:8000>. The boot log should end with `DB migration completed` and
`Application startup complete.`; `curl http://localhost:8000/health` answers `{"status":"ok"}`.

On Windows, use `py -3.12` in place of `python3.12`. The [Makefile](Makefile) has the same steps as
targets — `make install`, `make css-build`, `make run` — and `make install` also sets up the
contributor tooling (semgrep and the pre-commit hooks). Where `make` is not available, each target is
a few plain commands: run them in order.

### Docker

The image is built from the repository's own `Dockerfile` and carries every analyzer of the
contract. Keep PostgreSQL outside the container and pass your `.env`:

```bash
docker build -t scamanager .
docker run -d --name scamanager --env-file .env -p 8000:8000 scamanager
```

`DATABASE_URL` must be reachable **from inside the container** — `localhost` there is the container
itself. On Docker Desktop, `host.docker.internal` reaches a database on your machine.

### Railway

Connect the repository and add a PostgreSQL database. Railway builds the root `Dockerfile`. Set the
variables from the next section — including `APP_BASE_URL` with your Railway `https://` address —
and two service settings that live in the Railway dashboard, not in the repository:

| Railway setting | Value |
|---|---|
| Pre-deploy command | `alembic upgrade head` |
| Healthcheck path | `/health` |
| Start command | empty — the image's own command runs |

Also set the service variable `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` long enough for an analysis in
progress to finish, so a redeploy does not cut one off. Keep it at **one replica**: the background
jobs assume a single instance. The
[runbook](docs/runbooks/railway.md) and the [deploy steps](docs/workflow/deploy.md) have the specifics.

### Filling in `.env`

`.env.example` ships with working example values for most settings, but **`SESSION_SECRET` is
deliberately empty and the app will not start until you fill it** — in every environment, not just
production. Fill that and point `DATABASE_URL` at a real database, and it boots — the other
required values (Telegram) have placeholders that let it start — but with them every analysis is still
sent to Telegram, which rejects the placeholder token. Leave `TELEGRAM_BOT_TOKEN` empty to send nothing.

| Variable | Why |
|---|---|
| **`SESSION_SECRET`** | Generate one with `openssl rand -hex 32`. Until it is set, startup fails with `SESSION_SECRET must be at least 32 characters long` — there is no development fallback. |
| **`DATABASE_URL`** | Your PostgreSQL. |
| **`TELEGRAM_BOT_TOKEN` · `TELEGRAM_CHAT_ID`** | Both variables must exist to start. The placeholders let a local run boot but still send each analysis to Telegram; an empty `TELEGRAM_BOT_TOKEN` switches it off. |
| **`ANTHROPIC_API_KEY`** | Without it the server runs no AI review, and no score can exceed 89 (a pre-push hook check that sends its own review is the exception). |
| **`GITHUB_CLIENT_ID` · `GITHUB_CLIENT_SECRET`** | From a GitHub OAuth app, for signing in to the web UI. |
| **`APP_BASE_URL`** | The public `https://` address. It decides the OAuth callback and the webhook address, and an `https://` value switches on production mode. |
| **`SMTP_HOST`** and friends | Only for the email channel. |

Everything else is in [docs/reference/env-vars.md](docs/reference/env-vars.md).

### Create the GitHub OAuth app

In GitHub, open **Settings → Developer settings → OAuth Apps → New OAuth App** and fill in:

| Field | Value |
|---|---|
| Application name | Anything — for example `SCAManager` |
| Homepage URL | Your `APP_BASE_URL` (or `http://localhost:8000` for a local try) |
| Authorization callback URL | The same address followed by `/auth/callback` |

Copy the client ID and a new client secret into `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`.
Signing in asks for the `repo` and `user:email` scopes: the app needs them to list your
repositories, install the webhook and act on pull requests.

### Add your first repository

<table>
<tr>
<td width="55%"><img src="docs/readme/add-repo.png" alt="Add Repository page with a GitHub repository picker"></td>
<td>

Sign in with GitHub and choose **+ Add Repository**. Pick a repository from the list and confirm.
You need GitHub admin rights on it.

That installs a webhook on the repository (and, for private repositories, commits the `.scamanager/`
files noted above), and the next push is analyzed.

From there, the repository's **⚙️ Settings** page decides which notification channels are used and
whether the gate may act on GitHub for you.

</td>
</tr>
</table>

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## Using it

### Reading an analysis

Open a repository and pick an analysis. From top to bottom the page shows the grade and score, the
commit message, 👍/👎 buttons for telling the app whether the score was right, the score trend, the
five-part breakdown, Claude's summary and suggestions, feedback per category, notes per file, and
every static finding. A finding can be turned into a GitHub issue in one click.

A score marked **incomplete** did not see every file, and the gate never approves or merges on it by itself. A score
marked **unverified** never saw an AI review — no key, the feature off, or an empty diff — and
the gate **still acts on it** against your thresholds, so a clean static run can reach 89 and be
approved or merged without any AI review. Leave `auto` and squash-merge off until the AI review
runs, unless a static-only score is enough for you.

### Insights

The dashboard's **Insight** tab covers the period picked at the top of the page; each repository's
insights page covers 7, 30 or 90 days. Between them they show recurring issues, problem files, the
most common AI suggestions, and a short diagnosis that Claude writes from those numbers.

### Settings and presets

Each repository has its own settings page, in a simple view (the essentials) and an advanced view
(everything). Three presets fill it in one click — you still press **Save**:

| Preset | Approval | Auto-merge | Approve ≥ · request changes < · merge ≥ | PR comment | Commit comment | GitHub issue | Railway build alerts |
|---|---|---|---|---|---|---|---|
| **Minimal** | Off | Off | 75 · 50 · 75 | On | Off | Off | Off |
| **Standard** | Automatic | Off | 75 · 50 · 75 | On | On | Off | On |
| **Strict** | Automatic | On | 85 · 60 · 85 | On | On | On | On |

A preset sets only these switches and thresholds. It leaves the Discord, Slack, email, webhook and n8n settings and the server-wide Telegram bot as they are — so **Minimal** is not silent while those are on, and **Standard** already approves and requests changes on its own.

### The CLI

The same analysis runs over your working tree from the command line. It reads local files and never
calls GitHub:

```bash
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

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## Operating it

### Health and the boot log

`GET /health` answers `{"status":"ok"}` and nothing else — point your load balancer or platform
healthcheck at it.

A healthy boot logs, in this order:

| Log line | Meaning |
|---|---|
| `DB migration completed` | The schema is at the latest version |
| `scheduler started` | Production mode — the background jobs are running |
| `scheduler disabled` | Not production mode (or `SCHEDULER_DISABLED`) — no background jobs |
| `Application startup complete.` | Ready for requests |

### Migrations run at boot

Every start upgrades the database to the latest schema before the app takes requests, so an update
needs no separate migration step. If the upgrade fails or takes too long, the default is to log the
error and start anyway; set `STRICT_MIGRATION=true` to refuse to start instead. On Railway the
pre-deploy command runs the same upgrade first, so a failing migration stops the deploy.

### Back up the database

Everything SCAManager knows lives in PostgreSQL: settings, analyses, scores and the history behind
the dashboard. Back it up the way you back up any PostgreSQL database (for example with
`pg_dump`), and always before an update.

### Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Startup fails with `SESSION_SECRET must be at least 32 characters long` | `SESSION_SECRET` is empty or short | Generate one with `openssl rand -hex 32` |
| Startup fails listing `database_url` or `telegram_bot_token` as `Field required` | A required variable is missing | Set `DATABASE_URL`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` |
| Startup fails with `GITHUB_WEBHOOK_SECRET is still the example placeholder` | `.env` still carries the example value an older template shipped | Leave it empty, or generate one with `openssl rand -hex 32` |
| A push produces no analysis | GitHub cannot reach the server, the webhook secret does not match, or the GitHub sign-in of the person who added the repository is missing or no longer valid | Check the webhook's **Recent Deliveries** in the repository's GitHub settings; GitHub must be able to reach the address in `APP_BASE_URL`. If deliveries succeed, that person signs in to SCAManager again and the next push is analyzed; with Telegram on, the repository's chat says when this is needed. A repository that has no owner has to be added again |
| An earlier commit of a pull request has no analysis | A newer commit was pushed before its files were read. GitHub only serves the files of the latest commit, so the earlier one is skipped | Usually nothing — the latest commit gets its own analysis. If a bot pushed that commit, it may not be analyzed either; push another commit yourself |
| Sign-in fails or returns to an `http://` address | `APP_BASE_URL` is missing or not `https://` | Set `APP_BASE_URL` to the public `https://` address and update the OAuth app's callback |
| Every score stops at a B and says unverified | No AI review — no key, or the feature is off | Set `ANTHROPIC_API_KEY`; check the AI review switch on the settings page |
| An analysis is marked incomplete and the pull request is neither approved nor merged | An analyzer did not finish, or a file could not be read or analyzed. The server log names the analyzer or counts the files it could not read | Find the cause under [When static analysis is incomplete](#when-static-analysis-is-incomplete) |
| No weekly report, no merge retries | Not production mode, or `SCHEDULER_DISABLED` | Set `ENVIRONMENT=production` or an `https://` `APP_BASE_URL` |
| The log says `DB migration timed out` or `DB migration failed` | The database is unreachable or slow at boot | Check `DATABASE_URL` and the database; use `STRICT_MIGRATION=true` to stop instead of serving |

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## Updating

There are no tagged releases: `main` is the release line, and every update is "move to the latest
`main`". Migrations run at boot, so the steps are the same as a fresh start. If the server refuses to start
after an update, the message names the setting to fix — see [Troubleshooting](#troubleshooting).

```mermaid
flowchart LR
    backup["Back up<br/>the database"] --> pull["Get the latest main"]
    pull --> path{"How it runs"}
    path -- "local" --> l["pip install -r requirements.txt<br/>npm ci, then npm run build<br/>restart"]
    path -- "Docker" --> d["docker build<br/>replace the container"]
    path -- "Railway" --> r["push to the connected branch<br/>Railway builds and deploys"]
    l --> boot["Boot upgrades the schema"]
    d --> boot
    r --> pre["Pre-deploy upgrades the schema"] --> boot
    boot --> check["Check /health<br/>and the boot log"]
```

| Running it… | Update with |
|---|---|
| **Locally** | `git pull`, then `pip install -r requirements.txt` and `npm ci && npm run build`, then restart the server |
| **With Docker** | `git pull`, `docker build -t scamanager .`, then remove the old container and start a new one with the same `docker run` |
| **On Railway** | Push or merge to the branch Railway deploys; it builds, runs the pre-deploy migration, waits for `/health`, then swaps |

Restarting on the same database after an update upgrades the schema once; restarting again finds it
already at the latest version and starts straight away.

<p align="right"><a href="#at-a-glance">↑ Back to top</a></p>

## Data and security

Running it yourself is not the same as nothing leaving your network. Your diffs and scores reach:

```mermaid
flowchart LR
    app["SCAManager"]
    app -- "review comment · .scamanager/ commit (private repos) ·<br/>approve or merge if enabled ·<br/>Railway build-failure or<br/>merge-failure issue if on" --> gh["GitHub"]
    app -- "scores · findings · review text" --> db[("Your PostgreSQL")]
    app -- "the diff · analysis summaries for insights" --> an["Anthropic"]
    app -- "what the channel table lists" --> ch["Channels you turn on"]
    app -.->|"only with the optional verifier"| oa["OpenAI"]
```

| Destination | What it receives |
|---|---|
| **GitHub** | The review comment, the `.scamanager/` commit on private repositories, and any approval, request-changes review or merge you enable — plus a pull-request comment for three kinds of hold: the pull request comes from a fork, it touches sensitive paths, or the verifier objects. The other holds leave no comment of their own. When a fork's score reaches the approval threshold, SCAManager withdraws the change request it made earlier. With Railway deploy alerts on, an issue for each failed build — carrying the end of its build log when a Railway API token is saved. With «Auto-create Issue on auto-merge failure» on, an issue when an auto-merge fails after its retries (on by default) — score, threshold, reason and recommended action |
| **Your own database** | Scores, findings derived from the diff, and the AI review text |
| **Anthropic** | The diff and commit message, for the review; summaries of recent analyses, for the dashboard and repository insights; when the model list is refreshed, a short fixed test call to each newly listed Claude model |
| **Any notification channel you turn on** | What that channel's row in [Where results arrive](#where-results-arrive) lists |
| **OpenAI** | Only if you enable the optional second-opinion verifier — then it receives the diff, the score, the AI review summary and a capped list of static-analysis findings. With `VERIFIER_BASE_URL` set, that goes to the OpenAI-compatible service at that address instead |

[SECURITY.md](SECURITY.md#data-egress) has the full list, and how to switch each one off.

Found a vulnerability? Please open a
[private advisory](https://github.com/xzawed/SCAManager/security/advisories/new) rather than a
public issue.

## Documentation

[Architecture](docs/architecture.md) · [Environment variables](docs/reference/env-vars.md) ·
[Runbooks](docs/runbooks/) · [Contributing](CONTRIBUTING.md) · [Current numbers](docs/STATE.md)

The screenshots on this page are regenerated with `py -3 scripts/capture_readme_hero.py`.

## License

[Apache License 2.0](LICENSE). Copyright 2026 xzawed.

Vendored GitLab SAST Semgrep rules in `src/analyzer/configs/semgrep/rules/` keep their own licenses (MIT, Apache-2.0, LGPL-3.0) and the `LICENSE` / `COPYING.LESSER` files shipped with them.
