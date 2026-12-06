# 収集元と公開利用の条件

確認日 **2026年12月6日（日本時間）**。tech-feedは元ページへ誘導する広告なしの日次リンク集です。記事の本文、画像、要約、翻訳は公開データや配信履歴に保存しません。取得経路と公開条件を情報源ごとに確認しました。

## AI News

| 情報源 | 取得先と判断 |
| --- | --- |
| Zenn | 公式のAIトピック別RSSを日次で購読し、公開記事のタイトルと直接リンクを掲載します。第6条は投稿者の著作権を留保し、無断転載と二次配布を制限します。記事本文の表示を伴わないタイトル付きリンクの利用に範囲を絞り、複数トピックでの重複を除きます。 [公式RSS案内](https://zenn.dev/zenn/articles/zenn-feed-rss) [利用規約](https://zenn.dev/terms) [robots.txt](https://zenn.dev/robots.txt) |
| Qiita | 公式APIの公開アプリ利用案内に従います。AIタグで公開記事を選び、タイトルと直接リンクを広告なしで掲載します。 [公式API v2](https://qiita.com/api/v2/docs#get-apiv2items) [API利用案内](https://help.qiita.com/ja/articles/qiita-api) [利用規約](https://qiita.com/terms) |
| GIGAZINE | 公開RSSのAI分類のタイトルと直接リンクを使います。会員コミュニティの私用条件は会員サービスを対象とします。日次のRSS取得に絞り、同一実行中の取得間隔はrobots.txtの指示に合わせて100秒以上とします。 [公式RSS案内](https://gigazine.net/news/20180620-gigazine-rss-change/) [コミュニティ規約](https://gigazine.net/regist/tos) [robots.txt](https://gigazine.net/robots.txt) |

記事の見出しには個別に創作性があり得ます。判断にはタイトルの役割と配信方法を考慮し、AI News全体で1日最大12件、広告なし、元記事への直接リンクという範囲で運用します。 [文化庁の著作権解説](https://www.bunka.go.jp/seisaku/chosakuken/seidokaisetsu/chosakukensha_fumei/) [知財高裁の見出しに関する判決](https://www.courts.go.jp/assets/hanrei/hanrei-pdf-9350.pdf)

## New AI Models

公開された公式モデル名、ID、日付、URLを識別します。

| 情報源 | 取得先と判断 |
| --- | --- |
| OpenAI | 公式ニュースと製品リリースノートが公開するRSSをモデル検知に使います。製品利用規約の自動抽出制限を踏まえ、サービスへの接続は行いません。 [ニュースRSS](https://openai.com/news/rss.xml) [リリースノートRSS](https://openai.com/products/release-notes/rss.xml) [利用規約](https://openai.com/policies/terms-of-use/) |
| Anthropic | Claude Platformが公開するリリースノートRSSから、モデル名と発表リンクを取得します。 [公式RSS](https://platform.claude.com/docs/en/release-notes/feed.xml) [Legal Center](https://www.anthropic.com/legal) |
| Google DeepMind | 公式ブログRSSをモデル検知に使います。 [公式RSS](https://deepmind.google/blog/rss.xml) [Google利用規約](https://policies.google.com/terms) [robots.txt](https://deepmind.google/robots.txt) |
| Z.ai | 公式モデル公開リリースノートRSSを使います。 [公式RSS](https://docs.z.ai/release-notes/new-released/rss.xml) [利用規約](https://chat.z.ai/legal-agreement/terms-of-service) |
| Mistral AI | 公式ニュースRSSから自社モデルの公開を検知します。 [公式RSS](https://mistral.ai/news/rss) [Legal Center](https://legal.mistral.ai/terms/) |
| Hugging Face | 公開Hub APIをOpenAI、Google、DeepSeek、xAI、Z.ai、Qwen、Mistral、Meta、Hugging Faceの公式組織で絞り、公開モデルIDとURLを取得します。DeepSeek、xAI、Qwen、Metaの監視範囲はHubに公開されたモデルです。個々のモデルのライセンスは配布元で確認してください。 [Hub API](https://huggingface.co/docs/hub/api) [利用規約](https://huggingface.co/terms-of-service) |

## AI Benchmark Daily

公式データセットの `webdev`、`latest`、`overall` を公開Dataset Viewer APIで取得します。Arena Teamの出典、CC BY 4.0、データ公開日、WebDev総合上位10件の抜粋である旨を表示します。 [Arena公式データセット案内](https://arena.ai/blog/arena-leaderboard-dataset) [Dataset Viewer API](https://huggingface.co/docs/dataset-viewer/filter) [公式データセット](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) [公式ランキング](https://arena.ai/leaderboard/code/webdev) [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Security News と Release News

| 情報源 | 取得先と判断 |
| --- | --- |
| CISA KEV | CC0カタログの見出し、CVE番号、公式リンクを使います。 [CISA公開JSON](https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json) [公式ミラーとライセンス](https://github.com/cisagov/kev-data) |
| CVE List V5 | 公式差分ログと公開レコードを重要度の判断に使い、標準識別子のCVE番号と公式レコードへのリンクを掲載します。 [公式差分とリリース](https://github.com/CVEProject/cvelistV5) [CVE利用条件](https://www.cve.org/Legal/TermsOfUse) |
| GitHub Advisory Database | 公開・審査済みのAdvisoryを取得し、タイトルと公式リンクに出典とCC BY 4.0を添えます。 [公式API](https://docs.github.com/en/rest/security-advisories/global-advisories) [データライセンス](https://github.com/github/advisory-database/blob/main/LICENSE.md) |
| GitHub Changelog | 公式RSSを購読し、公開タイトルと直接リンクを掲載します。 [公式Changelog](https://blog.github.com/changelog/) [利用規約](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service) |
| GitHub Releases | 公開リポジトリが案内する公式Atomから、リポジトリ名、リリース名、タグページへのリンクを取得します。追加する監視先は公開範囲とリポジトリのライセンスを確認します。 [公式Atomの例](https://github.com/astral-sh/ruff/releases.atom) [公開リポジトリの利用条件](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#8-public-repositories-and-lawful-access) |
