# Autonomous OSS Contributor Agent

English · [日本語](README.ja.md)　|　[Quick start](#quick-start) · [Triage rules](#triage-rules) · [Repositories](#repositories) · [Architecture](docs/architecture.md)

**Find open-source issues worth working on.** The agent reads GitHub issues across projects, checks whether someone already has a pull request open, and writes a daily shortlist with the reasons behind each decision.

![Collect labeled issues, score and check them for open PRs, then review a Markdown digest backed by SQLite.](docs/images/collection.en.svg)

**All 10 configured repositories run in `collect-only` mode.** The collector never changes upstream code, opens PRs or merges changes. You can use it without an LLM.

## Quick start

Use **Python 3.11+**. PyYAML is the only runtime dependency.

```sh
git clone https://github.com/moruku36/oss-contributor-agent.git
cd oss-contributor-agent
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` in Bash or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell. Then preview the steps offline.

```sh
python -m pip install -e .
python scripts/watch_repos.py --dry-run
```

To fetch public issues from GitHub and save one report, run the following from the repository root. An optional `GITHUB_TOKEN` raises the API rate limit.

```sh
python scripts/watch_repos.py --once
```

| Where to look | What you get |
| --- | --- |
| `reports/digest-YYYY-MM-DD.md` | A Japanese summary of new issues, scores, reasons, pending decisions, errors and saved candidates. The date is UTC. |
| `state/ledger.sqlite3` | Local issue history. The collector reuses completed decisions on later runs. |

Both paths are ignored by Git. A second run on the same UTC date replaces that day's Markdown file.

<details>
<summary><strong>List saved candidates without contacting GitHub</strong></summary>

From the checkout, read an existing ledger and print a JSON array of `repo` and `issue_number` pairs. An empty list prints as `[]`. Saved entries may have changed upstream.

```sh
python -m src.collector.saved_candidates
python -m src.collector.saved_candidates --ledger "/path/to/ledger.sqlite3"
```

After a wheel installation, use the installed interpreter from any directory.

```sh
/path/to/venv/bin/python -m collector.saved_candidates --ledger "/path/to/ledger.sqlite3"
```

SQLite opens the database read-only. To avoid touching coordination files in a live WAL directory, use a consistent checkpointed snapshot. Copying just the database file during writes can miss data.

</details>

## Triage rules

The [scorer](src/collector/triager.py) looks for reproduction steps in bugs and concrete examples or expected outcomes in requests. Labels, mentions of tests and the scope of the title also affect the score.

- **0.60 and above** — Check for an open PR covering the issue. Save it as a candidate only if the check succeeds and finds none.
- **0.40 to below 0.60** — Ask the optional LLM for a second opinion. Accepted issues still go through the PR check. Without a provider, the decision waits as `pending_llm`.
- **Below 0.40** — Skip the issue without calling a model.

![Illustrative examples. A score of 0.70 yields a candidate or a duplicate depending on open PRs. At 0.50 the decision waits without an LLM. At 0.30 the issue is skipped.](docs/images/decisions.en.svg)

If the PR lookup fails, the collector records `infra_error` for a later retry. See the [thresholds and weights](configs/agent_rules.yaml) and [decision logic](src/collector/pipeline.py).

<details>
<summary><strong>Optional LLM settings and scheduling</strong></summary>

Enabling a provider sends borderline issue details to that provider. Set credentials in your environment and keep them out of the repository.

| Variable | Purpose |
| --- | --- |
| `LLM_TRIAGE_PROVIDER` | Set to `openai` or `anthropic`. Leave unset to keep model calls off. |
| `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` | Supply the key for the selected provider. |
| `LLM_TRIAGE_MODEL` | Optionally override the provider's default model. |

Run `--once` again to revisit pending decisions. For periodic collection, use `python scripts/watch_repos.py --daemon --interval-minutes 60`.

The [operations log](docs/operations.ja.md) describes a systemd user timer at 06:30 JST. The [scheduled GitHub Actions workflow](.github/workflows/daily-triage.yml) only prints the plan with `--dry-run`.

</details>

## Repositories

[Target configuration](configs/targets.yaml) controls which repositories and labels to watch. Check each project's contribution guidelines and the live issue before starting work.

<details>
<summary><strong>Show all 10 repositories and their labels</strong></summary>

| Repository | Watched labels |
| --- | --- |
| [mattermost/mattermost](https://github.com/mattermost/mattermost) | `good first issue`, `help wanted`, `bug`, `documentation` |
| [grafana/grafana](https://github.com/grafana/grafana) | `good first issue`, `help wanted`, `bug`, `documentation` |
| [prometheus/prometheus](https://github.com/prometheus/prometheus) | `good first issue`, `help wanted`, `bug`, `documentation` |
| [brave/brave-browser](https://github.com/brave/brave-browser) | `good first issue`, `help wanted` |
| [openclaw/openclaw](https://github.com/openclaw/openclaw) | `good first issue` |
| [Niko1221/Strata](https://github.com/Niko1221/Strata) | `documentation`, `accessibility` |
| [openstreetmap/openstreetmap-website](https://github.com/openstreetmap/openstreetmap-website) | `help wanted` |
| [openstreetmap/iD](https://github.com/openstreetmap/iD) | `documentation` |
| [openstreetmap/id-tagging-schema](https://github.com/openstreetmap/id-tagging-schema) | `documentation` |
| [stablyai/orca](https://github.com/stablyai/orca) | `good first issue`, `help wanted` |

</details>

## From a candidate to a contribution

A saved candidate is a starting point for human review. The following components are under development and **disconnected from the collector**.

| Stage | Design and implementation notes |
| --- | --- |
| Reproduce and fix | [Workspace snapshots](docs/snapshot-workspace.md), [staging](docs/filesystem-staging.md) and [sandbox lifecycle](docs/docker-engine-lifecycle.md). End-to-end Docker isolation remains unverified. |
| Verify the patch | Require the full project test suite to pass, check [commit rules](docs/commit-compliance.md) and prepare a [review package](docs/review-package.md) with the diff and test evidence. |
| Decide whether to submit | The [owner reviews the evidence](docs/decisions/2026-11-07-pr-gate.ja.md) before any [draft PR](docs/draft-submission.md). The design requires AI disclosure, respects project rules and excludes automatic merging. |

The default policy limits drafts to one per day globally and two per project per week. The production submission path is disabled.

[Architecture](docs/architecture.md) · [Research notes](docs/references/index.md) · [Development plan and test budget (JA)](docs/phase2-plan.ja.md) · [Earlier status notes](https://github.com/moruku36/oss-contributor-agent/blob/4f515732b16a04545e9484e74b1339042df400fe/README.md)

## License

[MIT](LICENSE). Contributions to other projects must also follow their licenses and contribution rules.
