# tech-feed

毎朝6:00（日本時間）にテック情報をまとめる、広告なしの日次リンク集です。GitHub Pagesで公開するRSSを、個人のDiscordや会社のMicrosoft Teamsでも利用できます。

**[最新の日次号を開く](https://yuzu-krs.github.io/tech-feed/)** · **[RSSを購読する](https://yuzu-krs.github.io/tech-feed/feed.xml)**

| カテゴリ | 内容 | 最大件数 |
| --- | --- | ---: |
| 🤖 AI News | Zenn、Qiita、GIGAZINEのAI・開発支援・業務自動化・テスト・品質保証の記事（媒体別に新着順） | 26（Zenn 15・Qiita 8・GIGAZINE 3） |
| 🆕 New AI Models | 公式のモデル公開、APIへの追加、モデル重みの公開 | 8 |
| 📊 AI Benchmark Daily | Agent総合上位15位・Text-to-Image総合上位5位 | 20 |
| 🔐 Security News | CISA KEV、CVE List V5、GitHub Advisory（概要、CVSSスコア、CISA KEV登録） | 10 |
| 🚀 Release News | GitHub Copilot（公式ChangelogのCopilotカテゴリ・英語のタイトルは日本語訳つき） | 8 |

通常の記事はタイトルと元記事へのリンクを掲載します。AI Newsは媒体ごとに小見出しを付け、タイトルは原文のままです。タグやRSSの分類で集めた候補はタイトルで関連性を判定し、具体的な業務活用、開発支援、テスト・品質保証、AIの新機能や研究成果を優先します。一般的な入門や個人の学習記録は優先度を下げます。各媒体で関連性の高い記事をZenn 15件、Qiita 8件、GIGAZINE 3件まで掲載します。候補が少ない媒体は取得できた件数を掲載します。ZennはAI関連の技術解説・実装記事も幅広く対象にします。ZennはGemini、MCP、RAG、テスト自動化など33の公式トピックRSSから収集し、重複を除きます。ローカルLLM、Claude、Codexに関連するタイトルの記事はAI Newsの掲載対象から除外します。表示順はZenn、Qiita、GIGAZINEで、媒体内は新着順です。AI Benchmark DailyはAgent総合上位15位とText-to-Image総合上位5位を毎日取得し、それぞれを「1. モデル名」の形で順位番号つきに掲載し、Agentには公式IPS評価値、タスク単価の中央値（USD）を添え、データ公開日と出典を添えます。取得エラーや欠番がある日は欄を省略します。Security Newsは1件を「CVE ID（CVSS スコア）：概要」の1項目で示します。概要は情報源自身の説明で、対象製品名が書かれていない場合だけ先頭に製品名を置きます。情報源が日本語で書いた概要はそのまま掲載し、英語の概要はGemini APIで日本語に翻訳して掲載します。翻訳できなかった項目は製品名と詳細リンクへの案内を表示します。掲載分でCVSSが欠けている場合はCVE公式レコードを個別に照会し、検証できなければ「CVSS 未取得」と表示します。採用したCVSSのスコアをCVE番号の直後に数値で表示し、対応するベクトル文字列は公開配信データに保存します。同じ行の括弧内にCISA KEVへの登録やGitHub Advisoryのレコードへのリンクを添えます。CVSSの選定は、最も新しいバージョンの中で最高の基本値を採用します。情報源が提供していない項目は表示しません。Release NewsはGitHub ChangelogのCopilotカテゴリのタイトルだけを掲載し、英語のタイトルはGemini APIで日本語に翻訳して表示します。翻訳できなかった項目は英語のタイトルのままです。 [情報源の利用条件](SOURCES.md) [CVSSの採用ルール](SOURCES.md#cvssの採用ルール)

RSSと公開ページには最新の日次号だけを掲載し、毎日の配信で前の内容を上書きします。RSSの購読URLは変わらず、各日次号のGUIDは配信日ごとに異なるので、購読者は同じ日次号を2度受け取りません。ブラウザで [公開ページ](https://yuzu-krs.github.io/tech-feed/) を開くと、購読用URL（コピーボタンつき）と最新の日次号が表示されます。過去号の一覧や日付の移動はありません。外部ライブラリやCDNは使わず、JavaScriptはコピーボタンだけです。ページはRSSと同じ日次号から生成する静的なHTMLです。

## 構成

PythonがYAML設定を読み、情報源ごとの取得位置、モデルID、日次号、配信結果をGit上の [data/state.json](data/state.json) に保存します。Actionsが生成した [docs/feed.xml](docs/feed.xml) と [docs/index.html](docs/index.html) をGitHub Pagesで公開し、同じ日次号をDiscordにも送ります。

RSS・公開ページ・Discordに表示する内容・項目・掲載順序は、[src/formatters/common.py](src/formatters/common.py) の `sections` で1つに定義しています。各出力側のコードは、その内容をHTMLやMarkdownに変換するだけです（DiscordのEmbed文字数調整とメッセージ分割はDiscord側の処理です）。表示を変えるときは `sections` を変えれば、3つの配信先に同じように反映されます。

- 日次号は日本時間で1日1件です。RSSと公開ページにはその日の日次号だけを掲載し、同日再実行では確定した内容で未完了の配信を再開します。
- 当日の日次号ができなかったときは、公開済みの前回の内容をそのまま残します。収集や生成で失敗したときも、公開済みのファイルは書き換わりません。
- 配信済みの日次号と記事、配信結果は30日分を [data/state.json](data/state.json) に保持し、重複配信の防止に使います。公開されるのは最新の日次号だけです。
- モデルと既存KEVの初回取得は比較の起点です。AI News、通常の脆弱性情報、リリースの初回は直近24時間が対象です。上限で選外になった候補は当日限りです。
- 取得位置は情報源ごとに保存します。CVEの個別取得失敗は再取得用に残します。有限のRSS・Atomに残っていない記事は復元できません。
- Security Newsの日本語訳とRelease Newsのタイトルの日本語訳は、その日の日次号を採用した時点のものを日次号とともに保存し、同じ日の再実行では翻訳し直しません。

## GitHub Actions と Pages

1. **Settings → Pages** の **Source** に **GitHub Actions** を設定します。GitHub Freeでは公開リポジトリを使います。
2. **Actions → tech-feed daily → Run workflow** で既定ブランチから初回実行します。
3. **pages** ジョブが成功したら [公開ページ](https://yuzu-krs.github.io/tech-feed/) と [公開RSS](https://yuzu-krs.github.io/tech-feed/feed.xml) を確認します。別リポジトリで使う場合は設定内の公開URLを更新します。

ワークフローは既定ブランチへ生成ファイルを保存します。ブランチ保護を導入する場合はその書き込みを許可してください。GitHubの混雑時は指定時刻より遅れて起動することがあります。 [GitHubのスケジュール仕様](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

表示を変更したあとは、手動実行で **render_latest** を選ぶと、最新の保存済み日次号を新しい形式で公開できます。記事の再取得や公開日時の更新は行いません。今日の日次号を配信し直すには **republish** を選びます。保存済みの今日の日次号を新しい公開日時で公開し直すので、RSSリーダーは新しい項目として受け取ります。

## 日本語訳（Security News・Release News）

Security Newsに掲載する脆弱性のうち、英語で書かれた概要（最大10件）をGemini APIで日本語に翻訳します。Release Newsに掲載するGitHub Copilot Changelogの英語のタイトル（最大8件）も同じAPIで翻訳します。

1. [Google AI Studio](https://aistudio.google.com/) でAPIキーを作ります。請求アカウントを紐付けたプロジェクトのキーは、Googleの規約では有料のサービスとして扱われます。
2. **Settings → Secrets and variables → Actions** に **GEMINI_API_KEY** として登録します。APIキーの値はリポジトリのファイル、Actionsのログ、RSSに出力しません。ワークフローは環境変数から読み、リクエストヘッダーでだけGeminiに送ります。
3. モデルは [config/settings.yml](config/settings.yml) の `translation.models` に、無料枠で使えるモデルを先頭から順に指定します。先頭のモデルが応答しなければ次のモデルで翻訳します。

- **翻訳するもの** — その日の日次号に掲載するSecurity Newsの英語の概要と、Release Newsの英語のタイトルだけで、カテゴリごとにまとめて1リクエストです。Release Newsは、英語のまま返ったタイトルがあるときはそのタイトルだけを最大5回まで聞き直します（聞き直すたびに生成の自由度を上げます）。情報源が日本語で書いた概要は翻訳しません。Geminiに送るのは公開されている脆弱性の説明とGitHub Changelogの見出しだけで、個人情報や社内情報は含みません。
- **失敗した場合** — APIキーの未登録、APIエラー、読めない形式の応答、原文の製品名・バージョン・CVE番号などを保持していない応答では、Security Newsは詳細リンクへの案内を表示し、ほかのカテゴリは通常どおり配信します。タイトルが翻訳されなかったRelease Newsの項目は英語のタイトルのままです。長い英文の訳は原文の長さまで最大320文字を許容します。
- **RSS・公開ページ・Discord** — 同じ翻訳を表示し、CVE番号から公式レコードへの、タイトルからChangelog記事へのリンクは変わりません。

Release NewsはGitHub ChangelogのCopilotカテゴリだけで、公開リポジトリのGitHub Releasesは監視しません。監視を再開するには [config/sources.yml](config/sources.yml) の `github_releases.enabled` を `true` にします（監視先は [config/watchlist.yml](config/watchlist.yml) の `github_repositories` です）。GitHub Releasesのタイトルは翻訳しません。

無料枠では、送信した内容と生成された応答をGoogleが製品の改善に使う規約です。 [Gemini API追加規約](https://ai.google.dev/gemini-api/terms) [料金表](https://ai.google.dev/gemini-api/docs/pricing)

## Discord

1. チャンネルの **連携サービス → ウェブフック** でIncoming Webhookを作成します。
2. **Settings → Secrets and variables → Actions** に **DISCORD_WEBHOOK_URL** を登録します。
3. 登録後に確定する日次号からDiscordにも配信します。登録前に確定した日次号は遡って投稿しません。URLの前後に空白や改行が含まれていても、それを除いて使います。

投稿はRSSとGitHub Pagesの公開後に、通常ニュース（AI News・New AI Models・AI Benchmark Daily・Release News）とSecurity Newsをそれぞれ1枚のEmbedにまとめ、別々の投稿として順番に送ります。1枚のカードは全体6,000文字、説明欄4,096文字、各フィールド1,024文字以内（UTF-16）です。元記事・CVEへの直接リンクとCVSSの数値を維持し、上限に合わせて見出しや概要を必要な分だけ短縮します。Agentランキングの数値は必要に応じて列見出しを一度だけ表示する形式にし、各ランキングは別フィールドにまとめます。例外的に長い日はリンクを残すため続きのカードに分けます。タイトルからWeb版に移動できます。メンションは抑制します。WebhookのURLはコードやログ、配信履歴に出力しません。Security NewsはRSSと同じ「CVE ID（CVSS スコア）：概要（CISA KEV 登録済み、GitHub Advisory）」の1行を投稿します。レート制限（HTTP 429）はDiscordが示す待ち時間の範囲で再送します。Discordが投稿を拒否した項目は送信待ちのまま残り、次の実行で再送します。`discord_requires_confirmation` が出た場合はチャンネルを確認します。手動実行でログの `day` と `part` を **YYYY-MM-DD:N** 形式で入力し、投稿を確認できた場合は **sent**、投稿がないことを確認した場合は **retry** を指定します。

## Microsoft Teams

1. 会社のPower Automateで自動化したクラウドフローを作り、RSSの **フィード項目が公開されたとき / When a feed item is published** を選びます。公開RSSのURLを指定し、取得判定に **PublishDate** を選びます。
2. Teamsの **チャットまたはチャネルでメッセージを投稿する / Post a message in a chat or channel** を追加し、投稿先を設定します。
3. 投稿にRSSの **Feed title** と **Feed summary** を渡します。Feed summaryには元記事へのリンク、カテゴリや媒体の区切り線、記事ごとの段落を含むHTMLが入ります。
4. 新しい日次号で実行履歴とTeams上のリンクを確認します。RSSには最新の日次号だけが入り、GUIDは配信日ごとに変わるので、新しい日次号が公開されるたびにフローが動きます。RSSトリガーの最短ポーリング間隔は30分です。接続情報は会社テナント内で管理します。 [RSSコネクタ](https://learn.microsoft.com/en-us/connectors/rss/) [Teamsでの投稿手順](https://learn.microsoft.com/en-us/power-automate/teams/send-a-message-in-teams)

## ローカル実行

Python 3.10以降が必要です。ActionsではPython 3.13を使います。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -X utf8 -m src.main --dry-run
```

ドライランは実データを取得してMarkdownとRSSを生成し、状態や配信先への書き込みを行いません。ローカルで生成ファイルを更新するには `python -m src.main prepare` を実行します。Actionsでは手動実行の **dry_run** を使えます。

Gemini APIへの接続もドライランで確認できます。当日の日次号がまだ確定していなければその号の概要とタイトルを、確定済みならその回に取得した脆弱性のうち掲載順位が高い10件とChangelogの新しい8件を翻訳し、原文と並べてログに表示します。保存はしません。Actionsの **dry_run** では、公開されているCVEの説明文（認証の要否・攻撃条件・対象バージョン・否定表現を含む11文）とGitHub Changelogの公開タイトル4件を使った翻訳の確認テストも実行します。ローカルで翻訳を試すには、環境変数 `GEMINI_API_KEY` を設定して `python -m pytest -q -s -m live` を実行します。通常のテスト実行ではAPIを呼びません。

| 設定 | 操作 |
| --- | --- |
| 情報源とAIトピック | [config/sources.yml](config/sources.yml) を編集します。Zennトピックを追加する場合は固有IDと公式RSSを指定します。Qiitaの対象タグは同じファイルの `tags` で指定します。一時停止には `enabled: false` を指定します。 |
| 監視製品とリポジトリ | [config/watchlist.yml](config/watchlist.yml) に製品・パッケージ名や、公開リポジトリの `owner/repo` を追加します。GitHub Releasesは [config/sources.yml](config/sources.yml) の `github_releases.enabled` が `false` の間は掲載しません。 |
| 掲載上限、公開URL、HTTP設定 | [config/settings.yml](config/settings.yml) を編集します。ランキングは各5位までを掲載します。 |
| 翻訳モデルとタイムアウト | [config/settings.yml](config/settings.yml) の `translation` を編集します。無料枠で使えるモデルを試す順に指定します。 |
| 配信時刻 | [.github/workflows/daily.yml](.github/workflows/daily.yml) のcronとタイムゾーンを編集します。 |

## トラブルシューティング

- **一部の欄が空** — Actionsの `source_failed` と `source_incomplete` を確認します。他の情報源は処理を続けます。
- **前日の日次号が表示されたままである** — 当日の日次号がまだできていないときは、前回の公開内容がそのまま残ります。Actionsのログに `no_daily_issue`（掲載する項目がなかった）と `publication_kept` が出ています。日次号はできているのに古い場合は **Pagesが更新されない** を確認します。
- **Security Newsの概要やRelease Newsのタイトルが翻訳されない** — Actionsのログを確認します。`translation_skipped`（`no_key` はシークレット未登録）は何も送っていません。`translation_unanswered` はモデルが応答しなかったことで、`HTTP 503` は無料枠の混雑、`HTTP 400` はキーやモデル名の誤り、`HTTP 429` は無料枠の上限です。`translation_rejected` は応答が原文の製品名・バージョン・CVE番号などを保持していなかったことです。Release Newsでは、英語のまま返ったタイトルの `translation_rejected`（`not_japanese`）のあとに、聞き直した結果が続きます。`translation_ok` と `translation_failed` の `category`（`security` か `releases`）は、どちらの翻訳かを示します。翻訳できない場合も他のカテゴリへの影響はありません。手動実行の **dry_run** で翻訳結果を確認できます。
- **Pagesが更新されない** — **pages** ジョブは公開用ファイルのアップロード後に15秒待機し、公開URLが返る前にエラーになった場合は30秒、60秒と間隔を空けて最大2回再試行します。公開が成功した場合にRSSの配信状態を記録します。最終的に失敗した場合は、Pagesの公開元、ジョブのログ、既定ブランチへの生成ファイルの保存を確認します。手動実行で確定済みのRSSの公開を再試行できます。
- **ページが更新されない・真っ白** — `feed.xml` と `index.html` の両方がPagesで公開されているか確認します。ページ自身は外部スクリプトを読み込みません。ブラウザの開発者ツールにContent Security Policyのエラーが出る場合、ページの外から読み込まれるものがブロックされています。
- **Teamsへの投稿が遅い** — RSSコネクタのポーリング間隔、Feed URL、PublishDate、フロー履歴を確認します。
- **Discordに届かない** — `finish` ジョブのログを確認します。`discord_sent` は投稿できたEmbedメッセージ、`discord_skipped`（`no_webhook`）はシークレットが見つからなかったこと、`discord_rejected` はDiscordが投稿を拒否したこと（WebhookのURLや投稿先の確認）、`discord_requires_confirmation` は成否が分からなかったことです。シークレットを直したあとは手動実行で送信待ちの項目を再送できます。
- **Discordの投稿が確認待ちになった** — 応答待ちのタイムアウトは30秒です。通信が途切れて投稿の成否が分からない場合は、重複を防ぐため該当の投稿だけを保留し、後続の投稿に進みます。確認待ちが残る間は `finish` が失敗します。チャンネルで該当の投稿を確認し、手動実行で `discord_part` に日付と番号（例 `2026-12-28:1`）、`discord_resolution` に投稿済みなら **sent**、未投稿なら **retry** を指定します。

## ライセンス

ソースコードは [MIT](LICENSE) です。記事タイトル、モデル名、外部データには各提供元の条件が適用されます。 [外部情報源の利用条件](SOURCES.md)
