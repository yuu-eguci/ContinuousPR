ContinuousPR
===

GitHub の PR を作って、そのコミット一覧を Slack に送るやつ。
リリース用の PR だけ通知したいときにどうぞ。

- Docker: 対応!
- Python: 3.14!
- Linter: ruff, ShellCheck, actionlint!
- Test: pytest!

## パッと実行してみたい

```bash
docker compose run --build --rm app python main.py --dry-run --head dev --base master
```

これで `dev -> master` の PR を作る予定がログに出る。
`--dry-run` なので、本当に PR を作ったり Slack に送ったりはしない。トークンも不要。

実際に作りたいときの設定は [使い方](docs/usage.md) にまとめた。
Slack 通知はオプションなので、PR を作るだけでも使えるよ。

## 開発

```bash
bash check.sh
```

lint、テスト、脆弱性チェック、CLI の動作確認までまとめてやる。
動作確認は、外に出られない Docker 環境で GitHub と Slack の代役に向けて実行する。
本物には投稿しないので安心してどうぞ。

![readme](https://user-images.githubusercontent.com/28250432/117780660-cc672c80-b27a-11eb-9e95-2e8ff8d7856c.png)
