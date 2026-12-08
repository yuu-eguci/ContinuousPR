"""
Python やるときにいつもあって欲しい自分用モジュールです。
これは使いまわしたいのでリポジトリのビジネスロジック入れないでね。
以下、できること。

# Dependencies
pip install -r requirements.txt

# logger の取得。
logger = utils.get_my_logger(__name__)

# Slack メッセージの送信。
utils.send_slack_message(message)
"""

# Built-in modules.
import datetime
import logging
from zoneinfo import ZoneInfo

# Third-party modules.
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler

# User modules.
import consts

# Slack api の接続先のデフォルトです。
DEFAULT_SLACK_API_URL = 'https://slack.com/api/'


def get_my_logger(logger_name: str) -> logging.Logger:
    """モジュール用のロガーを作成します。
    logger = get_my_logger(__name__)

    Args:
        logger_name (str): getLogger にわたす名前。 __name__ を想定しています。

    Returns:
        logging.Logger: モジュール用のロガー。
    """

    # ルートロガーを作成します。ロガーはモジュールごとに分けるもの。
    logger = logging.getLogger(logger_name)
    # ルートロガーのログレベルは DEBUG。
    logger.setLevel(logging.DEBUG)
    # コンソールへ出力するハンドラを作成。
    handler = logging.StreamHandler()
    # ハンドラもログレベルを持ちます。
    handler.setLevel(logging.DEBUG)
    # ログフォーマットをハンドラに設定します。
    formatter = logging.Formatter(
        # NOTE: 改行は逆に見づらいので 1 行で書きます。
        '%(asctime)s - %(levelname)s - %(filename)s - %(name)s - %(funcName)s - %(message)s')
    handler.setFormatter(formatter)
    # ハンドラをロガーへセットします。
    logger.addHandler(handler)
    # 親ロガーへの(伝播をオフにします。
    logger.propagate = False
    return logger


def send_slack_message(message: str) -> bool:
    """slack_sdk を用いたメッセージ送信を行います。
    Document: https://github.com/slackapi/python-slack-sdk

    Args:
        message (str): 送信したいメッセージ。

    Returns:
        bool: 送信できたら True。
    """

    # NOTE: SLACK_API_URL で接続先を変えられます (ローカルの stub 用)。
    slack_client = WebClient(token=consts.get_env('SLACK_BOT_TOKEN'),
                             base_url=consts.get_env('SLACK_API_URL', required=False) or DEFAULT_SLACK_API_URL)
    # NOTE: rate limit (429) のときは Retry-After だけ待って 1 回だけ送り直します。
    #       429 のときは投稿されていないので、送り直しても重複しません。
    slack_client.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=1))

    try:
        # NOTE: unfurl_links は時折鬱陶しいと思っている「リンクの展開機能」です。不要です。 False.
        slack_client.chat_postMessage(
            channel=consts.get_env('SLACK_MESSAGE_CHANNEL'),
            text=message,
            unfurl_links=False)
        # 返却値の確認は行いません。
        # NOTE: Slack api のドキュメントにあるコードなので追加していましたが排除します。
        #       リンクの含まれるメッセージを送信すると、返却値が勝手に変更されるため絶対一致しないからです。
        #       - リンクの前後に <, > がつく
        #       - & -> &amp; エスケープが起こる
        # assert response['message']['text'] == message
    except SlackApiError as e:
        # str like 'invalid_auth', 'channel_not_found'
        logger.error(f'Got an error: {e.response["error"]}')
        return False
    return True


def get_today_jst(_format: str) -> str:
    """日本時間の現在時刻を取得します。
    NOTE: format はビルトインメソッドがあるので一応 underscore をつけています。
    """

    current_jst_time = datetime.datetime.now(tz=ZoneInfo('Asia/Tokyo'))
    return current_jst_time.strftime(_format)


# utils モジュール用のロガーを作成します。
logger = get_my_logger(__name__)

if __name__ == '__main__':
    logger.debug('でばーぐ')
    logger.info('いんーふぉ')
    logger.warning('うぉーにん')
    logger.error('えろあ')
    logger.fatal('ふぇーたる(critical と同じっぽい)')
    logger.critical('くりてぃこぉ')
