# Autonomous OSS Contributor Agent

[English](README.md) · 日本語　|　[使い方](#使い方) · [候補の選び方](#候補の選び方) · [収集対象](#収集対象) · [設計](docs/architecture.ja.md)

**OSSに貢献したいとき、どのIssueから取り組むかを決めるためのツールです。** 複数のGitHubリポジトリからIssueを集め、すでに対応中のPRがあるかを確認し、候補とその理由を日報にまとめます。

![ラベルに合うIssueを収集し、採点と既存PRの確認を経て、判定をMarkdownの日報とSQLiteに保存します。](docs/images/collection.ja.svg)

**対象の10リポジトリはすべて収集専用（`collect-only`）です。** 収集処理は対象プロジェクトのコード変更、PR作成、マージを行いません。LLMを設定せずに使えます。

## 使い方

**Python 3.11以上**を使います。実行に必要な外部パッケージはPyYAMLだけです。

```sh
git clone https://github.com/moruku36/oss-contributor-agent.git
cd oss-contributor-agent
python -m venv .venv
```

Bashでは `source .venv/bin/activate`、Windows PowerShellでは `.\.venv\Scripts\Activate.ps1` で仮想環境を有効にします。まずはオフラインで処理の流れを確認します。

```sh
python -m pip install -e .
python scripts/watch_repos.py --dry-run
```

公開Issueを取得して日報を作成するには、リポジトリ直下で次のコマンドを実行します。GitHub APIの利用上限を引き上げたい場合は、環境変数 `GITHUB_TOKEN` を設定できます。

```sh
python scripts/watch_repos.py --once
```

| 保存先 | 確認できること |
| --- | --- |
| `reports/digest-YYYY-MM-DD.md` | 新着Issue、スコア、判定理由、保留、エラー、保存済みの候補。ファイル名の日付はUTCです。 |
| `state/ledger.sqlite3` | Issueごとの履歴。次回以降は確定済みの判定を再利用します。 |

どちらもGitの管理対象外です。UTCで同じ日に再実行すると、その日の日報は上書きされます。

<details>
<summary><strong>GitHubに接続せずに保存済みの候補を見る</strong></summary>

リポジトリ直下で既存のデータベースを読み取ります。結果は `repo` と `issue_number` の組を並べたJSON配列です。候補がなければ `[]` を返します。GitHub上の最新状況は別途確認してください。

```sh
python -m src.collector.saved_candidates
python -m src.collector.saved_candidates --ledger "/path/to/ledger.sqlite3"
```

wheelからインストールした場合は、任意のディレクトリから次の形式で実行できます。

```sh
/path/to/venv/bin/python -m collector.saved_candidates --ledger "/path/to/ledger.sqlite3"
```

SQLiteはデータベースを読み取り専用で開きます。稼働中のWAL関連ファイルにも触れたくない場合は、チェックポイント処理を済ませた整合性のあるスナップショットを使ってください。書き込み中にDB本体だけをコピーすると、最新の記録が抜けることがあります。

</details>

## 候補の選び方

[採点処理](src/collector/triager.py)は、バグ報告なら再現手順、改善要望なら具体例や期待する結果が書かれているかを見ます。ラベル、テストへの言及、タイトルから読み取れる作業範囲も点数に反映します。

- **0.60以上** — 対応中のPRを検索します。検索に成功し、該当するPRがなければ候補に残します。
- **0.40以上、0.60未満** — LLMに追加判定を依頼します。採用の場合も既存PRを確認します。LLMが未設定なら `pending_llm` として保留します。
- **0.40未満** — LLMを呼び出さずに見送ります。

![判定例。0.70でも対応中のPRがあれば重複として見送ります。LLM未設定で0.50なら保留、0.30なら見送りです。](docs/images/decisions.ja.svg)

PRの検索に失敗した場合は `infra_error` を記録し、次回以降に再試行します。[配点としきい値](configs/agent_rules.yaml)と[判定処理](src/collector/pipeline.py)で詳細を確認できます。

<details>
<summary><strong>LLMの設定と定期実行</strong></summary>

LLMを有効にすると、追加判定が必要なIssueの情報が選択したプロバイダーへ送信されます。APIキーは環境変数に設定し、リポジトリには保存しないでください。

| 環境変数 | 設定内容 |
| --- | --- |
| `LLM_TRIAGE_PROVIDER` | `openai` または `anthropic`。未設定ならLLMを呼び出しません。 |
| `OPENAI_API_KEY` または `ANTHROPIC_API_KEY` | 選択したプロバイダーのAPIキー。 |
| `LLM_TRIAGE_MODEL` | 既定のモデルを変更する場合に指定します。 |

設定後に `--once` を実行すると、保留中のIssueも再判定します。定期的に収集する場合は `python scripts/watch_repos.py --daemon --interval-minutes 60` で1時間ごとに実行できます。

[運用記録](docs/operations.ja.md)では、systemdのユーザータイマーで毎朝6時30分（日本時間）に収集しています。[GitHub Actionsの定期実行](.github/workflows/daily-triage.yml)は `--dry-run` で手順の表示だけを行います。

</details>

## 収集対象

対象のリポジトリとラベルは[設定ファイル](configs/targets.yaml)で指定します。実際に作業を始める前に、各プロジェクトの貢献ガイドと最新のIssueを確認してください。

<details>
<summary><strong>10件のリポジトリと対象ラベルを表示</strong></summary>

| リポジトリ | 対象ラベル |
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

## 候補を見つけた後の開発計画

候補を保存した段階で、人が取り組むIssueを選べます。以下は開発中の機能で、**収集処理からは呼び出されません**。

| 工程 | 設計と実装状況 |
| --- | --- |
| 再現と修正 | [作業領域のスナップショット](docs/snapshot-workspace.md)、[変更の書き出し](docs/filesystem-staging.md)、[サンドボックス管理](docs/docker-engine-lifecycle.md)を実装。実際のDocker環境での一連の隔離動作は未検証です。 |
| 修正の検証 | 対象プロジェクトの全テスト合格を条件に、[コミット規約](docs/commit-compliance.md)を確認し、差分とテスト結果を[レビュー資料](docs/review-package.md)にまとめる設計です。 |
| 提出の判断 | [オーナー本人が内容を確認](docs/decisions/2026-11-07-pr-gate.ja.md)し、承認した場合だけ[ドラフトPR](docs/draft-submission.md)を提出する設計です。AIの関与を明示し、自動マージは行いません。 |

ドラフトPRの上限設定は全体で1日1件、各プロジェクトで週2件です。実際に提出する機能は有効化されていません。

[設計](docs/architecture.ja.md) · [参考論文](docs/references/index.ja.md) · [開発計画とテスト実行予算](docs/phase2-plan.ja.md) · [以前の運用・開発記録](https://github.com/moruku36/oss-contributor-agent/blob/4f515732b16a04545e9484e74b1339042df400fe/README.ja.md)

## ライセンス

[MIT](LICENSE)。他のプロジェクトに貢献する場合は、各プロジェクトのライセンスと貢献規約にも従ってください。
