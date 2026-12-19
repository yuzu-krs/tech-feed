# 収集元と公開利用の条件

確認日 **2026年12月6日（日本時間）**。各情報源の公式ページ、ライセンスファイル、利用規約の原文を読み、転載・加工・再配布・出典表記に関する条件を確認しました。原文を読めなかった条件や、条文として確認できない事項は [未確認事項](#未確認事項) に挙げており、許可されているものとして扱いません。翻訳に使うGemini APIの行だけは **2026年12月7日** に追加で確認しました。

tech-feedは元ページへ誘導する広告なしの日次リンク集です。記事の本文、画像、要約は公開データや配信履歴に保存しません。Security Newsでは、CVE番号と公式リンク、概要、CISA KEVへの登録の有無、GitHub Advisoryのレコードへのリンクを「CVE ID（CVSS スコア）：概要（…）」の1行で掲載します。CVSSは採用したスコアをCVE番号の直後に数値で表示し、対応する完全なベクトル文字列は公開配信データに保存して出典から参照できるようにします。概要は情報源の説明の冒頭（通常160文字、長い文の訳は最大320文字）で、情報源が日本語で書いたものはそのまま掲載し、英語のものはGemini APIで日本語に翻訳したものを掲載して配信履歴に保存します。情報源が提供していない項目は表示しません。Release NewsではGitHub ChangelogのCopilotカテゴリのタイトルと直接リンクだけを掲載し、英語のタイトルの日本語訳を配信履歴に保存します。

## AI News

| 情報源 | 利用条件 | tech-feedの利用 |
| --- | --- | --- |
| Zenn | 明示のライセンスはありません。利用規約第6条は「利用者または第三者は、利用者コンテンツについて、権利者の許可を得ることなく、無断で転載または二次配布等を行うことはできません。」と定め、記事の著作権を投稿者に留保します。公式案内はトピック別RSS（`https://zenn.dev/topics/トピック名/feed`）を公開していますが、RSSの利用条件は記載されていません。 [公式RSS案内](https://zenn.dev/zenn/articles/zenn-feed-rss) [利用規約](https://zenn.dev/terms) [robots.txt](https://zenn.dev/robots.txt) | 公式のAIトピック別RSSを日次で購読し、記事のタイトルと直接リンクのみを掲載します。本文は取得も保存もしません。複数トピックでの重複を除きます。 |
| Qiita | 記事の著作権は各投稿者にあります。API利用案内は「Qiita APIでご用意している機能の範囲内でしたら、アプリ等を開発いただいて問題ございません。」「ただし、アプリ等に広告を設置して収益化されることに関しては Qiita利用規約 違反となります。」「スクレイピングはサーバーの負荷上昇への懸念があるため、Qiitaへのスクレイピングは許可しておりません。」としています。API v2の認証なしの上限は1時間あたり60リクエストです。 [API利用案内](https://help.qiita.com/ja/articles/qiita-api) [公式API v2](https://qiita.com/api/v2/docs#get-apiv2items) [利用規約](https://qiita.com/terms) | 公式API v2だけを使い、設定したタグ（AI全般・開発・運用、Copilot、業務活用、テスト・品質保証の40個）の公開記事を1日1回取得します。タグを一度に送るとエラーになるため、10個ずつに分けて検索し、1回の実行は10リクエスト程度です。タイトルと直接リンクを広告なしで掲載し、記事ページのHTMLは取得しません。 |
| GIGAZINE | 明示のライセンスはありません。公式のRSS案内は配信URLを示すだけで利用条件の記載がなく、フィードは `<dc:rights>Copyright 2026</dc:rights>` を含みます。robots.txtは `Crawl-delay: 100` を指示します。コミュニティ利用規約は会員サービスを対象とします。 [公式RSS案内](https://gigazine.net/news/20180620-gigazine-rss-change/) [コミュニティ規約](https://gigazine.net/regist/tos) [robots.txt](https://gigazine.net/robots.txt) | 公開RSSのAI分類から、タイトルと直接リンクのみを取得します。同一実行中の取得間隔は100秒以上です。説明文は掲載しません。 |

記事の見出しには個別に創作性があり得ます。判断にはタイトルの役割と配信方法を考慮し、AI News全体で1日最大20件、広告なし、元記事への直接リンクという範囲で運用します。 [文化庁の著作権解説](https://www.bunka.go.jp/seisaku/chosakuken/seidokaisetsu/chosakukensha_fumei/) [知財高裁の見出しに関する判決](https://www.courts.go.jp/assets/hanrei/hanrei-pdf-9350.pdf)

## New AI Models

公開された公式モデル名、ID、日付、URLを識別します。この節は今回の再確認の対象外です。

| 情報源 | 取得先と判断 |
| --- | --- |
| OpenAI | 公式ニュースと製品リリースノートが公開するRSSをモデル検知に使います。製品利用規約の自動抽出制限を踏まえ、サービスへの接続は行いません。 [ニュースRSS](https://openai.com/news/rss.xml) [リリースノートRSS](https://openai.com/products/release-notes/rss.xml) [利用規約](https://openai.com/policies/terms-of-use/) |
| Anthropic | Claude Platformが公開するリリースノートRSSから、モデル名と発表リンクを取得します。 [公式RSS](https://platform.claude.com/docs/en/release-notes/feed.xml) [Legal Center](https://www.anthropic.com/legal) |
| Google DeepMind | 公式ブログRSSをモデル検知に使います。 [公式RSS](https://deepmind.google/blog/rss.xml) [Google利用規約](https://policies.google.com/terms) [robots.txt](https://deepmind.google/robots.txt) |
| Z.ai | 公式モデル公開リリースノートRSSを使います。 [公式RSS](https://docs.z.ai/release-notes/new-released/rss.xml) [利用規約](https://chat.z.ai/legal-agreement/terms-of-use) |
| Mistral AI | 公式ニュースRSSから自社モデルの公開を検知します。 [公式RSS](https://mistral.ai/news/rss) [Legal Center](https://legal.mistral.ai/terms/) |
| Hugging Face | 公開Hub APIをOpenAI、Google、DeepSeek、xAI、Z.ai、Qwen、Mistral、Meta、Hugging Faceの公式組織で絞り、公開モデルIDとURLを取得します。DeepSeek、xAI、Qwen、Metaの監視範囲はHubに公開されたモデルです。個々のモデルのライセンスは配布元で確認してください。 [Hub API](https://huggingface.co/docs/hub/api) [利用規約](https://huggingface.co/terms-of-service) |

## AI Benchmark Daily

| 情報源 | 利用条件 | tech-feedの利用 |
| --- | --- | --- |
| Arena Leaderboard Dataset | データセットカードは `license: cc-by-4.0` と示します。CC BY 4.0は、作成者のクレジット、ライセンス表示へのリンク、加工した旨の表示を条件に再配布と商用利用を認めます。カードに取得頻度や商用利用の追加条件はありません。 [公式データセット](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) [公式データセット案内](https://arena.ai/blog/arena-leaderboard-dataset) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | 公式データセットの `agent` の `overall` と `text_to_image` の `overall` の各 `latest` を公開Dataset Viewer APIで毎日取得します。「Arena Team, Arena Leaderboard Dataset」「CC BY 4.0」「Agent総合上位15位・Text-to-Image総合上位5位を抜粋」と各ランキングのデータ公開日を表示します。 [Dataset Viewer API](https://huggingface.co/docs/dataset-viewer/filter) [公式ランキング](https://arena.ai/leaderboard/agent) |

## Security News と Release News

| 情報源 | 利用条件 | tech-feedの利用 |
| --- | --- | --- |
| CISA KEV | CC0 1.0（著作権放棄）です。LICENSEは「The KEV database is distributed under the Creative Commons 0 1.0 License. You may use this data in any legal manner」としたうえで、「Use of the information does not authorize you to use the CISA Logo or DHS Seal, nor should such use be interpreted as an endorsement by CISA or DHS.」としています。 [CISA公開JSON](https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json) [公式ミラーとライセンス](https://github.com/cisagov/kev-data) | 見出し、対象製品（提供元・製品名）、CISAの短い説明、KEV登録の有無を使います。出典表記は義務ではありませんが、公式カタログへのリンクと「CISA KEV」の名称を掲載します。ロゴやシールは使いません。 |
| CVE List V5 | CVE Program Terms of Useは「MITRE hereby grants you a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable copyright license to reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute Common Vulnerabilities and Exposures (CVE™). Any copy you make for such purposes is authorized provided that you reproduce MITRE's copyright designation and this license in any such copy.」としています。 [CVE Program Terms of Use](https://www.cve.org/Legal/TermsOfUse) [公式差分とリリース](https://github.com/CVEProject/cvelistV5) | 公式差分ログと公開レコードから、CVE番号、CNAコンテナの対象製品、CVSS、見出しと説明の冒頭を使います。2026年12月10日から、対象製品は概要が製品名を欠くときにその行の先頭に置くだけで、一覧は表示しません。見出しや説明が日本語のときはそのまま掲載し、英語のときはGemini APIで日本語に翻訳したものを掲載します（翻訳は上の利用条件が認める派生物の作成に当たると解釈しています）。各項目から公式レコードへリンクし、欄末に「CVE List V5（CVE Program Terms of Use）」へのリンクを置きます。 |
| CVSS | FIRSTの仕様書は「FIRST does, however, require that any individual or entity using CVSS give proper attribution, where applicable, that CVSS is owned by FIRST and used by permission. Further, FIRST requires as a condition of use that any individual or entity which publishes CVSS data conforms to the guidelines described in this document and provides both the score and the vector string so others can understand how the score was derived.」としています。 [仕様書 v4.0](https://www.first.org/cvss/v4-0/specification-document) [FAQ](https://www.first.org/cvss/v4-0/faq) | 各CNA・ADPやGitHubが公表した同じ評価のスコアを表示し、スコアとベクトル文字列は公開配信データに保持して出典から参照できるようにします。欄末に「CVSS（FIRST.Org, Inc. が所有・許可を得て使用）」を表示します。 |
| GitHub Advisory Database | CC BY 4.0です。GitHubの追加規約は「The attribution term may be fulfilled by linking to the GitHub Advisory Database at https://github.com/advisories or to individual GitHub Advisory Database records used」としています。 [データライセンス](https://github.com/github/advisory-database/blob/main/LICENSE.md) [GitHub追加規約（Advisory Database）](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#advisory-database) [公式API](https://docs.github.com/en/rest/security-advisories/global-advisories) | 公開・審査済みのAdvisoryから、タイトル、パッケージ名、CVSS、説明のSummary節を使います。各項目からAdvisoryレコードへリンクし、「GitHub Advisory Database（CC BY 4.0・一部抜粋）」を表示します。CVE List V5やCISA KEVと統合した項目でも、Advisoryのデータを使う場合は出典を表示します。説明を日本語に翻訳して掲載した日は、同データベースの出典に「日本語訳」を添えます。 |
| Gemini API（日本語訳） | 追加規約は、無料で使えるサービス（Unpaid Services）について「When you use Unpaid Services, including, for example, Google AI Studio and the unpaid quota on Gemini API, Google uses the content you submit to the Services and any generated responses to provide, improve, and develop Google products and services and machine learning technologies」とし、「To help with quality and improve our products, human reviewers may read, annotate, and process your API input and output.」「Do not submit sensitive, confidential, or personal information to the Unpaid Services.」としています。また「Your access to Gemini API is a "Paid Service" only when accessing the API through a Cloud Project associated with an active billing account.」としています。料金表は、設定した4モデル（Gemini 3.5 Flash-Lite、Gemini 3.8 Flash、Gemini 3.1 Flash-Lite、Gemini 4 Hydrogen）の Free Tier の Input price と Output price を「Free of charge」と示します。 [追加規約](https://ai.google.dev/gemini-api/terms) [料金表](https://ai.google.dev/gemini-api/docs/pricing) | 確認日 2026年12月7日。その日の日次号に掲載するSecurity Newsの英語の概要（最大10件）を1リクエストで送り、返った日本語訳を掲載して保存します。2026年12月9日からは、Release Newsの英語のタイトル（GitHub Changelog、最大8件）も別のリクエストで送ります。そのリクエストには、Changelogの公開タイトル2件とその日本語訳の例が前に付きます。英語のまま返ったタイトルは、最大5回まで聞き直します。翻訳リクエストには公開された概要・タイトルと翻訳例を含めます。Security Newsの例は、製品名の併記やバージョン範囲を自然な日本語で示すための架空の記述です。APIキーはGitHub Actionsのシークレットから環境変数を通じてリクエストヘッダーでだけ送り、リポジトリのファイル、Actionsのログ、RSSには出力しません。課金設定は変更していません。 |
| GitHub Changelog（Copilot） | 公開タイトルと直接リンクを掲載します。この行は今回の再確認の対象外です。 [公式Changelog](https://blog.github.com/changelog/) [利用規約](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service) | [Copilotの公式RSS](https://github.blog/changelog/label/copilot/feed/)を日次で購読します。2026年12月19日時点では全体のRSSへリダイレクトされるため、公開RSSのCopilotカテゴリを持つ記事に絞り込みます。2026年12月9日からは、英語のタイトルをGemini APIで日本語に翻訳したものを掲載します。翻訳できなかった項目は英語のタイトルのままです。日本語訳は配信履歴に保存します。 |
| GitHub Releases | 公開リポジトリが案内する公式Atomから、リポジトリ名、リリース名、タグページへのリンクを取得します。追加する監視先は公開範囲とリポジトリのライセンスを確認します。この行は今回の再確認の対象外です。 [公式Atomの例](https://github.com/astral-sh/ruff/releases.atom) [公開リポジトリの利用条件](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#8-public-repositories-and-lawful-access) | 2026年12月9日から無効にしています（`config/sources.yml` の `github_releases.enabled: false`）。監視先の一覧は `config/watchlist.yml` に残しています。 |

### CVSSの採用ルール

複数の評価がある場合は、最も新しいバージョンの中で最も高い基本値を採用します。公開データにスコアと対応するベクトル文字列がそろっている評価は、CVE番号の直後にスコア（例：9.8）をリンクなしの数値で表示し、完全なベクトル文字列は公開配信データに保存します。ベクトルの基本指標から計算した値と公表の基本値が一致する組を表示します。同じバージョンと基本値の候補が複数あるときは、ベクトル文字列のある評価を優先します。 [FIRST CVSS仕様書](https://www.first.org/cvss/v4.0/specification-document)

## 未確認事項

以下は条文として確認できていません。確認できるまで、許可されているものとして扱いません。

- **CVE Program Terms of Useの読み取り元** — 公式ページはJavaScriptで描画され、本文を直接読めませんでした。上記の引用は公式サイトのリポジトリ（`CVEProject/cve-website` の `main` ブランチ）のページソースから読んだものです。公開中のページと同一かは確認していません。
- **「MITRE's copyright designation」** — 利用条件は複製物にMITREの著作権表示とライセンスを再掲するよう求めますが、再掲すべき表示の原文は確認できていません。tech-feedは利用条件へのリンクを置く対応にとどまっています。
- **Zenn・GIGAZINEのタイトル付きリンク** — タイトルとリンクの掲載を明示的に許諾する条文はありません。現状は、公式RSS・公式APIが購読向けに公開していること、本文を掲載しないこと、1日1回の取得に抑えることを根拠にしていますが、これは許諾ではありません。
- **Arenaのサイト利用規約** — データセットのライセンス（CC BY 4.0）は確認できましたが、arena.aiのサイト利用規約はJavaScriptで描画され読めませんでした。
- **CVSSの条件の所在** — `https://www.first.org/cvss/` のトップページにはライセンス条項がなく、上記の条件は仕様書 v4.0 とFAQに記載されています。
- **再確認の対象外** — New AI Models、GitHub Changelog、GitHub Releasesの利用条件は今回読み直していません。記載は以前の確認時点の内容です。2026年12月9日に追加した「GitHub Changelogのタイトルの日本語訳を掲載すること」がGitHubの利用規約で認められるかは、確認できていません。
- **Gemini APIの無料枠の上限** — 料金ページにモデル別のリクエスト数上限の表はなく、AI Studioへのログインが必要でした。無料枠で実際に呼び出せることはGitHub Actionsのドライランで確認しましたが、時間帯によってはHTTP 503（high demand）で応答しないモデルがありました。
- **APIキーの課金状況** — 登録されたキーのプロジェクトに有効な請求アカウントが紐付いているかは、tech-feed側からは確認できません。紐付いている場合、上記の規約では有料のサービスとして扱われます。
- **生成物に関する規約** — 追加規約のうち生成された翻訳の利用に関する条項と、Prohibited Use Policyは読んでいません。
- **翻訳の正確さ** — 翻訳は機械翻訳で、製品名・バージョン・CVE番号などが原文と一致するかは照合しますが、意味の正確さは保証できません。原文へのリンクを各項目に置いています。
