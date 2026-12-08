# NOTE: ざくざく実装するためひとつのファイルにすべてまとめています。のちに整理します。

# Built-in modules.
import time

# Third-party modules.
import requests

# User modules.
import consts
import utils

# ロガーを取得します。
logger = utils.get_my_logger(__name__)

# api.github.com へのリクエストのタイムアウト(秒)です。応答がないまま止まり続けるのを防ぎます。
TIMEOUT_SECONDS = 30

# GitHub api のバージョンです。指定しないと古いバージョン (2022-11-28) が使われます。
# https://docs.github.com/en/rest/about-the-rest-api/api-versions
GITHUB_API_VERSION = '2026-03-10'

# Slack がメッセージを切り詰めずに表示できる最大の文字数です。
# https://docs.slack.dev/reference/methods/chat.postMessage/
SLACK_TEXT_LIMIT = 40000

# GitHub api の接続先のデフォルトです。
DEFAULT_GITHUB_API_URL = 'https://api.github.com'

# GET をやり直す HTTP status と、やり直す前に待つ秒数です。
# NOTE: 429 (rate limit) は待ち時間が長いことが多く、数秒後にやり直しても失敗するので含めません。
RETRY_STATUSES = (500, 502, 503, 504)
RETRY_WAIT_SECONDS = 3

# PR の commits 一覧を取得するときの 1 ページあたりの件数です。 api の最大値です。
COMMITS_PER_PAGE = 100


def get_headers_for_api() -> dict:
    """api.github.com へのアクセスに使う http headers です。"""
    return {
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': GITHUB_API_VERSION,
        'Authorization': f'Bearer {consts.get_env("TOKEN_REPO_SCOPE")}',
    }


def get_repo_api_url() -> str:
    """対象リポジトリの api url です。
    NOTE: GITHUB_API_URL で接続先を変えられます (GitHub Enterprise Server やローカルの stub 用)。
    """
    api_url = (consts.get_env('GITHUB_API_URL', required=False) or DEFAULT_GITHUB_API_URL).rstrip('/')
    return f'{api_url}/repos/{consts.get_env("OWNER")}/{consts.get_env("REPO")}'


def get_pull_title(head_branch: str, base_branch: str) -> str:
    """PR のタイトルです。"""
    return f'🚀 [Scheduled] {head_branch} to {base_branch}'


def raise_for_github_error(res: requests.Response) -> None:
    """200 系でなければ、 api が返したエラーの内容をログに出してから raise HTTPError します。
    NOTE: raise_for_status だけでは api から返ってくるエラーメッセージを表示できないためです。
          エラーの例: {'message': 'Validation Failed',
                       'errors': [{'resource': 'PullRequest', 'field': 'base', 'code': 'invalid'}]}
          errors には message がある場合とない場合があります。
    """
    if res.ok:
        return
    # NOTE: 5xx などでは json でないエラーページが返ることがあります。そのときは raise_for_status だけ行います。
    try:
        dic = res.json()
    except ValueError:
        dic = None
    if isinstance(dic, dict):
        details = [dic.get('message')]
        errors = dic.get('errors')
        for error in errors if isinstance(errors, list) else []:
            if isinstance(error, dict):
                details.append(error.get('message')
                               or ' '.join(f'{key}={value}' for key, value in error.items()))
            else:
                details.append(error)
        logger.error('GitHub api error: ' + ' / '.join(str(d) for d in details if d))
    res.raise_for_status()


def create_pull(head_branch: str, base_branch: str) -> dict:
    """api.github.com を使って PR を作成します。

    Args:
        head_branch (str): Head branch
        base_branch (str): Base branch

    Returns:
        dict: Returned value from api
    """

    url = f'{get_repo_api_url()}/pulls'
    payload = {
        'title': get_pull_title(head_branch, base_branch),
        'head': head_branch,
        'base': base_branch,
        'body': consts.get_env('PR_BODY', required=False),
    }
    res = requests.post(url, headers=get_headers_for_api(), json=payload,
                        timeout=TIMEOUT_SECONDS)
    raise_for_github_error(res)
    return res.json()


def get_with_retry(url: str, **kwargs) -> requests.Response:
    """GET し、通信エラー、タイムアウト、一時的なエラー (RETRY_STATUSES) のときは少し待って 1 回だけやり直します。
    NOTE: GET は何度やっても結果が変わらないので、やり直して大丈夫です。
          PR の作成 (POST) は、失敗に見えても作成済みのことがあるのでやり直しません。
    """
    try:
        res = requests.get(url, timeout=TIMEOUT_SECONDS, **kwargs)
    except (requests.ConnectionError, requests.Timeout) as e:
        logger.warning(f'Retrying GET after {type(e).__name__}')
    else:
        if res.status_code not in RETRY_STATUSES:
            return res
        logger.warning(f'Retrying GET after HTTP {res.status_code}')
    time.sleep(RETRY_WAIT_SECONDS)
    return requests.get(url, timeout=TIMEOUT_SECONDS, **kwargs)


def list_commits_on_pull(issue_number: int) -> list:
    """api.github.com を使って PR に含まれる commits 一覧を取得します。

    Args:
        issue_number (int): Issue number

    Returns:
        list: Returned value from api
    """

    url = f'{get_repo_api_url()}/pulls/{issue_number}/commits'
    # NOTE: api は 1 ページ 30 件 (最大 100 件) しか返さないので、ページをたどってすべて取得します。
    lis = []
    page = 1
    while True:
        res = get_with_retry(url, headers=get_headers_for_api(),
                             params={'per_page': COMMITS_PER_PAGE, 'page': page})

        raise_for_github_error(res)

        # 返却 json -> list します。
        commits = res.json()
        lis.extend(commits)
        if len(commits) < COMMITS_PER_PAGE:
            return lis
        page += 1


def escape_for_slack(text: str) -> str:
    """Slack のメッセージ用に &, <, > をエスケープします。
    NOTE: commit メッセージ中の <!here> や <http://...|...> がメンションやリンクとして扱われないようにするためです。
          https://docs.slack.dev/messaging/formatting-message-text/
    """
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def create_comment_body(list_commits_on_pull_result: list, base_branch: str) -> str:
    """コメントの body を作成するビジネスロジックです。
    内容に注文が入ったら、ばんばん書き換えてよし。

    Args:
        list_commits_on_pull_result (list): list_commits_on_pull の返却値
        base_branch (str): base branch 名

    Returns:
        str: コメントの body に使われる想定の文字列
    """

    header = (
        '<!channel>\n'
        f'*## {utils.get_today_jst("%Y-%m-%d")} Release Note*\n'
        '\n'
    )
    lines = []
    for commit in list_commits_on_pull_result:

        # メッセージの1行目のみをリリースノートへ記述します。
        # NOTE: git のメッセージは複数行になります。改行が入るとリリースノートがぐっちゃになるので絞っています。
        messages = commit['commit']['message']
        message = escape_for_slack(messages.split('\n')[0])

        author_name = escape_for_slack(commit['commit']['author']['name'])
        author_date = commit['commit']['author']['date']
        lines.append(
            '\n'
            f'- {message} ({author_name} at {author_date})'
        )
    footer = (
        '\n'
        '***\n'
        f'数日中に、 {base_branch} 環境へのリリース作業を行います。\n'
        '内容は↑の Release Note を確認してください。\n'
        '\n'
        '【お知らせ】編集担当者の方は、 Release Note を確認して頂き、\n'
        'お知らせが必要な項目について本 channel に文面を投稿してください。\n'
        '\n'
        '[本メッセージは自動送信メッセージです]'
    )

    # NOTE: Slack は SLACK_TEXT_LIMIT を超えるメッセージを切り詰めます (末尾のお知らせも消えます)。
    #       超えるときは、入りきらない commit を省いて、省いた件数を書きます。
    if len(header) + sum(map(len, lines)) + len(footer) > SLACK_TEXT_LIMIT:
        budget = SLACK_TEXT_LIMIT - len(header) - len(footer) - len(omitted_line(len(lines)))
        shown = 0
        while shown < len(lines) and len(lines[shown]) <= budget:
            budget -= len(lines[shown])
            shown += 1
        lines = [*lines[:shown], omitted_line(len(lines) - shown)]
    return header + ''.join(lines) + footer


def omitted_line(count: int) -> str:
    """リリースノートで省いた commit の件数を書く行です。"""
    return f'\n- ...ほか {count} 件の commit は省略しました (PR で確認してください)'
