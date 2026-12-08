"""
Python やるときにいつもあって欲しい自分用モジュールです。
"""

# Built-in modules.
import os

# Third-party modules.
import dotenv

# .env をロードします。
# 本スクリプトは .env がなくても動きます。(そのための raise_error_if_not_found です。)
# NOTE: raise_error_if_not_found=False .env が見つからなくてもエラーを起こさない。
dotenv.load_dotenv(dotenv.find_dotenv(raise_error_if_not_found=False))


def get_env(keyname: str, required: bool = True) -> str:
    """環境変数を取得します。
    GitHub Actions では環境変数が設定されていなくても yaml 内で空文字列が入ってしまう。空欄チェックも行います。

    Arguments:
        keyname {str} -- 環境変数名。
        required {bool} -- False のときは、未設定や空欄でも空文字列を返します。

    Raises:
        KeyError: 環境変数が見つからない。

    Returns:
        str -- 環境変数の値。
    """
    if not required:
        return os.environ.get(keyname, '')
    _ = os.environ[keyname]
    if not _:
        raise KeyError(f'{keyname} is empty.')
    return _


# 環境変数名と、未設定のときに表示する補足です。値は使う直前に get_env で取得します。
# NOTE: import 時に読むと、トークン不要な --dry-run やテストでも環境変数が必須になってしまうため。
NEEDED_FOR_SLACK = 'needed for -S True'
ENV_NAMES = {
    'OWNER': '',
    'REPO': '',
    'TOKEN_REPO_SCOPE': '',
    'PR_BODY': 'optional',
    'SLACK_BOT_TOKEN': NEEDED_FOR_SLACK,
    'SLACK_MESSAGE_CHANNEL': NEEDED_FOR_SLACK,
    'GITHUB_API_URL': 'optional',
    'SLACK_API_URL': 'optional',
}


def check_required_env(slack_notification: bool) -> None:
    """必須の環境変数がそろっているか確認します。足りなければ KeyError です。
    NOTE: PR を作ってから Slack のトークン不足で失敗する、という中途半端な状態を避けるため、 api を呼ぶ前に使います。
    """
    for name, note in ENV_NAMES.items():
        if not note or (slack_notification and note == NEEDED_FOR_SLACK):
            get_env(name)


if __name__ == '__main__':
    # NOTE: 値そのものはトークンを含むので表示しません。設定されているかだけを表示します。
    for name, note in ENV_NAMES.items():
        if os.environ.get(name):
            print(f'{name}: set')
        else:
            print(f'{name}: missing' + (f' ({note})' if note else ''))
