from unittest import mock

import pytest

import functions


def test_create_pull_sends_token_with_timeout(fake_env):
    response = mock.Mock()
    response.json.return_value = {'number': 1, 'html_url': 'https://example.invalid/pr/1'}
    with mock.patch('functions.requests.post', return_value=response) as post:
        functions.create_pull('dev', 'master')
    _, kwargs = post.call_args
    assert post.call_args.args[0].endswith('/repos/example-owner/example-repo/pulls')
    assert kwargs['headers']['Authorization'] == 'Bearer fake-token-for-tests'
    assert kwargs['headers']['X-GitHub-Api-Version'] == '2026-03-10'
    assert kwargs['json']['head'] == 'dev'
    assert kwargs['timeout'] > 0


def test_release_note_uses_jst_date():
    with mock.patch('utils.get_today_jst', return_value='2026-10-10') as today:
        body = functions.create_comment_body([], 'master')
    today.assert_called_once_with('%Y-%m-%d')
    assert '*## 2026-10-10 Release Note*' in body


def test_create_pull_reports_http_error_for_non_json_response(fake_env):
    import requests

    response = mock.Mock(ok=False)
    response.json.side_effect = ValueError('not json')
    response.raise_for_status.side_effect = requests.HTTPError('502 Bad Gateway')
    with (
        mock.patch('functions.requests.post', return_value=response),
        pytest.raises(requests.HTTPError),
    ):
        functions.create_pull('dev', 'master')


def test_create_pull_allows_empty_pr_body(fake_env, monkeypatch):
    monkeypatch.setenv('PR_BODY', '')
    response = mock.Mock()
    response.json.return_value = {'number': 1, 'html_url': 'u'}
    with mock.patch('functions.requests.post', return_value=response) as post:
        functions.create_pull('dev', 'master')
    assert post.call_args.kwargs['json']['body'] == ''


def test_create_pull_raises_for_non_json_success_response(fake_env):
    response = mock.Mock(ok=True)
    response.json.side_effect = ValueError('not json')
    with mock.patch('functions.requests.post', return_value=response), pytest.raises(ValueError):
        functions.create_pull('dev', 'master')


def test_list_commits_on_pull_follows_pages(fake_env):
    pages = [[{'sha': str(i)} for i in range(100)], [{'sha': 'last'}]]
    responses = []
    for page in pages:
        response = mock.Mock()
        response.json.return_value = page
        responses.append(response)
    with mock.patch('functions.requests.get', side_effect=responses) as get:
        commits = functions.list_commits_on_pull(7)
    assert len(commits) == 101
    assert [c.kwargs['params']['page'] for c in get.call_args_list] == [1, 2]
    assert all(c.kwargs['timeout'] > 0 for c in get.call_args_list)


def test_github_api_url_defaults_to_api_github_com(fake_env):
    assert functions.get_repo_api_url() == 'https://api.github.com/repos/example-owner/example-repo'


def test_github_api_url_can_be_changed(fake_env, monkeypatch):
    monkeypatch.setenv('GITHUB_API_URL', 'http://stub:8080/')
    assert functions.get_repo_api_url() == 'http://stub:8080/repos/example-owner/example-repo'


def test_release_note_escapes_slack_control_sequences():
    commits = [{'commit': {'message': 'Fix <!here> & <http://evil.invalid|docs>',
                           'author': {'name': '<@U123>', 'date': '2026-10-01'}}}]
    with mock.patch('utils.get_today_jst', return_value='2026-10-10'):
        body = functions.create_comment_body(commits, 'master')
    assert '- Fix &lt;!here&gt; &amp; &lt;http://evil.invalid|docs&gt; (&lt;@U123&gt; at 2026-10-01)' in body
    assert body.count('<!') == 1  # ヘッダの <!channel> だけ


@pytest.mark.parametrize(('status', 'body', 'expected'), [
    (401, {'message': 'Bad credentials'}, 'GitHub api error: Bad credentials'),
    (422, {'message': 'Validation Failed',
           'errors': [{'resource': 'PullRequest', 'field': 'base', 'code': 'invalid'}]},
     'GitHub api error: Validation Failed / resource=PullRequest field=base code=invalid'),
    (422, {'message': 'Validation Failed',
           'errors': [{'resource': 'PullRequest', 'code': 'custom', 'message': 'A pull request already exists'}]},
     'GitHub api error: Validation Failed / A pull request already exists'),
    (422, {'message': 'Validation Failed', 'errors': ['plain string error']},
     'GitHub api error: Validation Failed / plain string error'),
    (422, {'message': 'Validation Failed', 'errors': 3}, 'GitHub api error: Validation Failed'),
])
def test_create_pull_logs_github_error_details(fake_env, status, body, expected):
    import requests

    response = mock.Mock(ok=False, status_code=status)
    response.json.return_value = body
    response.raise_for_status.side_effect = requests.HTTPError(f'{status} Client Error')
    with (
        mock.patch('functions.requests.post', return_value=response),
        mock.patch.object(functions.logger, 'error') as log_error,
        pytest.raises(requests.HTTPError),
    ):
        functions.create_pull('dev', 'master')
    log_error.assert_called_once_with(expected)


def test_list_commits_logs_github_error_details(fake_env):
    import requests

    response = mock.Mock(ok=False, status_code=404)
    response.json.return_value = {'message': 'Not Found'}
    response.raise_for_status.side_effect = requests.HTTPError('404 Client Error')
    with (
        mock.patch('functions.requests.get', return_value=response),
        mock.patch.object(functions.logger, 'error') as log_error,
        pytest.raises(requests.HTTPError),
    ):
        functions.list_commits_on_pull(7)
    log_error.assert_called_once_with('GitHub api error: Not Found')


def test_release_note_fits_slack_limit_and_keeps_footer():
    commits = [{'commit': {'message': f'{i:03d} ' + 'x' * 200,
                           'author': {'name': 'a', 'date': '2026-10-01T00:00:00Z'}}} for i in range(250)]
    with mock.patch('utils.get_today_jst', return_value='2026-10-10'):
        body = functions.create_comment_body(commits, 'master')
    assert len(body) <= functions.SLACK_TEXT_LIMIT
    assert body.endswith('[本メッセージは自動送信メッセージです]')
    shown = [line for line in body.splitlines() if line.startswith('- ') and 'x' * 200 in line]
    assert 0 < len(shown) < 250
    assert f'- ...ほか {250 - len(shown)} 件の commit は省略しました' in body


def test_short_release_note_is_not_cut():
    commits = [{'commit': {'message': 'short', 'author': {'name': 'a', 'date': 'd'}}}] * 3
    with mock.patch('utils.get_today_jst', return_value='2026-10-10'):
        body = functions.create_comment_body(commits, 'master')
    assert 'ほか' not in body
    assert body.count('- short (a at d)') == 3


@pytest.mark.parametrize('first', ['502', '503', 'connection', 'timeout'])
def test_list_commits_retries_once_on_transient_error(fake_env, first):
    import requests

    ok = mock.Mock(ok=True, status_code=200)
    ok.json.return_value = [{'sha': '1'}]
    if first == 'connection':
        side_effect = [requests.ConnectionError('down'), ok]
    elif first == 'timeout':
        side_effect = [requests.ReadTimeout('slow'), ok]
    else:
        side_effect = [mock.Mock(ok=False, status_code=int(first)), ok]
    with (
        mock.patch('functions.requests.get', side_effect=side_effect) as get,
        mock.patch('functions.time.sleep') as sleep,
    ):
        assert functions.list_commits_on_pull(7) == [{'sha': '1'}]
    assert get.call_count == 2
    sleep.assert_called_once()


def test_list_commits_gives_up_after_one_retry(fake_env):
    import requests

    bad = mock.Mock(ok=False, status_code=503)
    bad.json.return_value = {'message': 'Service Unavailable'}
    bad.raise_for_status.side_effect = requests.HTTPError('503 Server Error')
    with (
        mock.patch('functions.requests.get', return_value=bad) as get,
        mock.patch('functions.time.sleep'),
        pytest.raises(requests.HTTPError),
    ):
        functions.list_commits_on_pull(7)
    assert get.call_count == 2


def test_create_pull_is_not_retried(fake_env):
    import requests

    bad = mock.Mock(ok=False, status_code=502)
    bad.json.side_effect = ValueError('not json')
    bad.raise_for_status.side_effect = requests.HTTPError('502 Server Error')
    with mock.patch('functions.requests.post', return_value=bad) as post, pytest.raises(requests.HTTPError):
        functions.create_pull('dev', 'master')
    assert post.call_count == 1
