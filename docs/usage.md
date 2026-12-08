使い方の詳細
===

## オプション

`python main.py -h` の出力です。

```plaintext
usage: main.py [-h] [-H HEAD] [-B BASE] [-S [SLACK_NOTIFICATION]] [-D DATE]
               [--dry-run]

options:
  -h, --help            show this help message and exit
  -H, --head HEAD       head branch (default: dev)
  -B, --base BASE       base branch (default: master)
  -S, --slack-notification [SLACK_NOTIFICATION]
                        send release note to Slack: True/False, -S alone means
                        True (default: False)
  -D, --date DATE       run only on this day of month in JST, 0 = every day
                        (default: 0)
  --dry-run             log the PR to be created without calling any API
```

- `-D 0` (デフォルト) のときは日付に関係なく実行します。毎日定期実行して、月イチだけ PR を作りたいときに `-D 1` のように指定します。 0〜31 以外の値はエラーになります。その月にない日 (2 月の `-D 30` など) を指定すると、その月は実行されません。
- `-S` は `True` / `False` で指定します (大文字小文字は問いません。 `1` / `0`, `yes` / `no`, `on` / `off` も可)。値を付けずに `-S` だけ書くと `True` です。それ以外の値はエラーになり、 PR も作成しません。

## GitHub api のバージョン

GitHub api へのリクエストには `X-GitHub-Api-Version: 2026-03-10` を付けます。使うのは PR の作成と、 PR の commit 一覧の取得だけです。

## リリースノート

`-S True` のとき、 PR の commit 一覧 (GitHub api の上限 250 件まで) の 1 行目をリリースノートとして Slack へ送ります。
commit メッセージと author 名の `&`, `<`, `>` はエスケープするので、 `<!here>` などを書いてもメンションやリンクにはなりません。
Slack は 40,000 文字を超えるメッセージを切り詰めるので、超えそうなときは入りきらない commit を省き、省いた件数を書きます。
Slack から rate limit (HTTP 429) が返ったときは、 `Retry-After` の秒数だけ待って 1 回だけ送り直します。
PR の commit 一覧の取得が通信エラー、タイムアウト、 HTTP 5xx で失敗したときは、少し待って 1 回だけやり直します。 PR の作成は、重複して作らないようにやり直しません。

## 終了コード

- 0: PR を作成した (`-S True` のときは Slack 送信まで成功した)。 dry-run や日付が違ってスキップしたときも 0 です。
- 1: 環境変数の不足、 GitHub api のエラー、通信エラー、 Slack への送信失敗のいずれか。必須の環境変数 (`-S True` のときは Slack 用も) は api を呼ぶ前に確認するので、足りなければ PR は作成しません。エラーの種類と内容を 1 行ログに出します (トークンの値は出しません)。 GitHub api のエラーのときは、その前に api が返したエラーの内容 (`message` と `errors`) もログに出します。 PR を作成したあとの commit 一覧の取得や Slack への送信で失敗したときは、 PR は作成済みです。
- 2: 引数の間違い (`-S maybe`, `-D 32` など)。 api は呼ばず、 PR も作成しません。

## 環境変数 (.env)

実際に PR を作成するときに必要です。 `.env` に書くか、環境変数で渡します。 `.env` は commit しないでください。

```
OWNER = ''
REPO = ''
TOKEN_REPO_SCOPE = ''
PR_BODY = ""  # 空でも可
# -S を使うときだけ必要
SLACK_BOT_TOKEN = ''
SLACK_MESSAGE_CHANNEL = ''
# 省略可。 api の接続先を変えたいとき (GitHub Enterprise Server など)。末尾の / はあってもなくても OK
# https 以外を指定すると、トークンが暗号化されずに送られるので警告をログに出します
GITHUB_API_URL = 'https://api.github.com'
SLACK_API_URL = 'https://slack.com/api/'
```

トークンの権限は最小限にしてください。

- `TOKEN_REPO_SCOPE`: fine-grained personal access token をおすすめします。対象のリポジトリだけを選んでください。 GitHub のドキュメントでは、使う api (PR の作成と、 PR の commit 一覧の取得) に必要な権限は Repository permissions の `Pull requests` (`Read and write`) だけです (読み取り専用の `Metadata` は自動で付きます)。
- `SLACK_BOT_TOKEN`: Slack のドキュメントでは、 Bot token に必要な scope は `chat:write` です。 bot を `SLACK_MESSAGE_CHANNEL` の channel に招待しておいてください (招待していないと `not_in_channel` で失敗します)。

設定状況は `docker compose run --build --rm app python consts.py` で確認できます。値そのものは表示せず、次のどれかだけを表示します。

- `set`: 設定されている
- `missing`: 必須なのに設定されていない
- `missing (optional)`: 設定されていないが、なくても動く (`PR_BODY`, 接続先の URL)
- `missing (needed for -S True)`: Slack 通知を使うときだけ必要

## ローカルの stub で動作確認

```bash
bash e2e/run.sh
```

GitHub と Slack の代わりになる stub server (`e2e/stub_server.py`) を Docker で立てて、実際に `main.py` を実行します。
README の「パッと実行してみたい」のコマンド、成功、引数の間違い、環境変数の不足、 GitHub のエラー応答、 GitHub や Slack につながらない、 Slack の送信失敗などのケースについて、終了コードと出力を確認します。

- `compose.e2e.yml` の外に出られない Docker network (`internal: true`) で動かすので、本物の GitHub や Slack には届きません。
- トークンはダミーの値だけを使います。 `.env` は読み込みません。
- Python の警告 (DeprecationWarning など) はエラーとして扱います (ResourceWarning を除く)。 pytest はすべての警告をエラーとして扱います。
- 本物の GitHub / Slack との接続を確認するものではありません。

## CI

`.github/workflows/ci.yml` で push / pull_request 時に `bash check.sh` を実行します (20 分でタイムアウト。同じブランチへの push 、または同じ PR で新しい実行が始まったら、古い実行は取り消します)。
ローカルでも `bash check.sh` で同じものを実行できます。 `check.sh` は Docker 上で次を順に実行し、どれかが失敗したらそこで止まります。

- actionlint による workflow ファイルのチェック
- ShellCheck による `check.sh` と `e2e/run.sh` のチェック
- ruff と pytest (`docker compose run --build --rm test`)
- pip-audit による依存ライブラリの脆弱性チェック (`requirements.txt` と `requirements-dev.txt`)
- stub での動作確認 (`bash e2e/run.sh`)

## 依存ライブラリ

直接使うライブラリは `requirements.in` (実行用) と `requirements-dev.in` (lint / test 用) に書いています。
`requirements.txt` と `requirements-dev.txt` は、それらから pip-tools で作ったファイルです。間接的に使うライブラリも含めてバージョンとハッシュを固定しているので、 pip はハッシュが一致しないものをインストールしません。

`.in` を変えたら、次で `.txt` を作り直します。

```bash
docker run --rm -v "$PWD":/work -w /work python:3.14-slim sh -c "pip install -q pip-tools && pip-compile -q --generate-hashes --allow-unsafe --strip-extras requirements.in && pip-compile -q --generate-hashes --allow-unsafe --strip-extras requirements-dev.in"
```

Docker image は `app` (実行用。 `requirements.txt` だけ) と `test` (lint / test 用のライブラリも入る) に分けています。 どちらも root ではないユーザで動きます。 `app` では、そのユーザはアプリのファイルを書き換えられません。
`compose.yml` と `compose.e2e.yml` の `app` は、さらにファイルシステムを読み取り専用 (`/tmp` だけ書き込み可) にし、 Linux capabilities をすべて外し、権限の昇格 (`no-new-privileges`) を禁止して動かします。
ベースの `python:3.14-slim` も digest で固定しています。同じ image で build できる代わりに、 Python や OS のセキュリティ修正は自動では入らないので、ときどき更新してください。更新するときは `docker buildx imagetools inspect python:3.14-slim` で表示される `Digest` に `Dockerfile` の `FROM` を書き換えます。
脆弱性チェックは `docker compose run --build --rm test pip-audit -r requirements.txt` (lint / test 用は `-r requirements-dev.txt`) で行えます。
