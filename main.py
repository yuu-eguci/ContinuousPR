# Built-in modules.
import argparse
import datetime
from zoneinfo import ZoneInfo

# Third-party modules.
import requests

# User modules.
import consts
import functions
import utils

# ロガーを取得します。
logger = utils.get_my_logger(__name__)


def parse_bool(value: str) -> bool:
    """コマンドライン引数の真偽値を解釈します。
    NOTE: type=bool だと空でない文字列はすべて True になり、 -S False でも Slack へ送ってしまうためです。
    """
    lowered = value.lower()
    if lowered in ('true', '1', 'yes', 'on'):
        return True
    if lowered in ('false', '0', 'no', 'off'):
        return False
    raise argparse.ArgumentTypeError(f'invalid boolean value: {value!r}')


def parse_date(value: str) -> int:
    """コマンドライン引数の日付 (0〜31) を解釈します。
    NOTE: choices=range(32) だとエラー時に 0〜31 がすべて並んで読みにくいためです。
    """
    if value.isdecimal() and int(value) <= 31:
        return int(value)
    raise argparse.ArgumentTypeError(f'date must be an integer from 0 to 31: {value!r}')


def main(argv: list[str] | None = None) -> int:
    current_utc = datetime.datetime.now(tz=datetime.UTC)
    logger.info(f'Started at {current_utc.isoformat()}')
    current_jst = datetime.datetime.now(tz=ZoneInfo('Asia/Tokyo'))
    logger.info(f'Started at {current_jst.isoformat()}')

    # コマンドライン引数を取得します。
    # head -> base の PR となります。
    # NOTE: TOKEN 等は環境変数で良いですが、ブランチは実行ごとに可変にしたい。
    # NOTE: release への PR は通知したいが、 early-access への PR は必要ない。
    #       slack_notification 引数はその分岐を行うために追加しました。
    parser = argparse.ArgumentParser()
    parser.add_argument('-H', '--head', type=str, help='head branch (default: %(default)s)',
                        default='dev')
    parser.add_argument('-B', '--base', type=str, help='base branch (default: %(default)s)',
                        default='master')
    parser.add_argument('-S', '--slack-notification', type=parse_bool, nargs='?', const=True,
                        help='send release note to Slack: True/False, -S alone means True (default: %(default)s)',
                        default=False)
    parser.add_argument('-D', '--date', type=parse_date,
                        help='run only on this day of month in JST, 0 = every day (default: %(default)s)',
                        # default=0 のときは日付に構わず実行します。
                        # NOTE: 毎日定期発火する場合は日付指定が良い仕事をします。
                        #       しかしテストで実行したいときは、毎回その日の日付を
                        #       コマンドライン引数に含めるのは面倒です。
                        #       その手間を省くために用意したデフォルト値です。
                        default=0)
    parser.add_argument('--dry-run', action='store_true',
                        help='log the PR to be created without calling any API')
    args = parser.parse_args(argv)

    # 実行日チェックです。
    # NOTE: 本スクリプトは毎日の定期発火を想定しています。
    #       ただし、 PR が欲しいのは月イチなので、毎日実行されると不都合です。
    #       そのため、コマンドライン引数で日付を受け取り、その日にのみ続きの処理を行います。
    if args.date == 0:
        # 上述したとおり、 0 のときは構わず実行します。
        pass
    else:
        # 「* 日にだけ実行してほしい」、と指定がある場合です。チェックしてやります。
        today = utils.get_today_jst('%d')
        # NOTE: today は "01" のようにゼロ埋めされるので int で比較します。
        if args.date != int(today):
            logger.info(
                'This is not the date to create PR.'
                f' Specified date: {args.date} Today: {today}'
            )
            return 0

    # NOTE: 実行日チェックのあとに出します。スキップするのに「作ります」と出ると紛らわしいためです。
    logger.info(f'PR [{args.head} -> {args.base}] will be made.'
                f' Slack notification is {"on" if args.slack_notification else "off"}.')

    # --dry-run のときは api を使わず、作成予定の PR をログに出すだけです。
    # NOTE: トークン不要で動作確認できるようにするためです。
    if args.dry_run:
        logger.info(f'[dry-run] Would create PR: {functions.get_pull_title(args.head, args.base)}')
        return 0

    # NOTE: 想定内のエラー (環境変数不足、 api や通信のエラー) は traceback ではなく
    #       1 行のログにして終了コード 1 にします。
    #       ログにはエラーの種類と内容だけを出します。トークンは header でのみ送るので内容には含まれません。
    try:
        return create_pull_and_notify(args)
    except (KeyError, requests.RequestException, OSError) as e:
        logger.error(f'Failed: {type(e).__name__}: {e}')
        return 1


def warn_insecure_api_urls(slack_notification: bool) -> None:
    """api の接続先が https でなければ警告します。トークンが暗号化されずに送られるためです。
    NOTE: URL に認証情報が含まれている可能性もあるので、 URL そのものは出しません。
    """
    names = ['GITHUB_API_URL'] + (['SLACK_API_URL'] if slack_notification else [])
    for name in names:
        url = consts.get_env(name, required=False)
        if url and not url.lower().startswith('https://'):
            logger.warning(f'{name} is not https. Tokens will be sent without encryption.')


def create_pull_and_notify(args: argparse.Namespace) -> int:
    """PR を作成し、必要なら Slack へリリースノートを送ります。"""
    consts.check_required_env(args.slack_notification)
    warn_insecure_api_urls(args.slack_notification)

    # api を使って PR を作ります。
    create_pull_result = functions.create_pull(args.head, args.base)
    logger.info(f'Successfully created PR: {create_pull_result["html_url"]}')

    # 「Slack 通知不要」ならばここで終了です。
    if not args.slack_notification:
        return 0

    # NOTE: ここ以降の処理は、
    #       「PR の commits 一覧をリリースノートとして Slack へ通知したい」
    #       というニーズのためにある処理です。
    #       もともとは、「PR コメントにリリースノートを投稿し、それを Slack へ通知する」と
    #       わざわざ「PR コメント」を経由していたため、ラベルをつけたりなんだりと非常に苦労しましたが
    #       「いや直接 Slack にメッセージしたらいいじゃん」ということで簡略化できました。
    # NOTE: ラベル指定での Slack notification は知見として残しておきます。
    #       下記コマンドで通知可能です。
    #       /github subscribe OWNER/REPO pulls,comments,+label:"CONTINUOUS-PR"

    # api を使って PR の commits 一覧を取得します。
    # NOTE: 「リリースノート」となる一覧を取得するための処理です。
    list_commits_on_pull_result = functions.list_commits_on_pull(
        create_pull_result['number'])
    logger.info(f'Successfully listed commits, count: {len(list_commits_on_pull_result)}')
    comment_body = functions.create_comment_body(
        list_commits_on_pull_result,
        args.base,
    )

    # comment_body として取得した内容は、リリースノートとして扱い Slack へ送ります。
    if not utils.send_slack_message(comment_body):
        return 1
    logger.info('Successfully sent message to Slack')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
