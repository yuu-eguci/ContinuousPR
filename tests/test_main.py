from unittest import mock

import pytest

import main


def test_dry_run_needs_no_credentials_and_no_network(no_env):
    with mock.patch('functions.requests') as requests_mock:
        assert main.main(['--dry-run', '--head', 'dev', '--base', 'master']) == 0
    requests_mock.post.assert_not_called()


def test_skips_when_not_the_specified_date(fake_env):
    with (
        mock.patch('utils.get_today_jst', return_value='15'),
        mock.patch('functions.create_pull') as create_pull,
    ):
        assert main.main(['--date', '1']) == 0
    create_pull.assert_not_called()


def test_slack_flow_posts_release_note(fake_env):
    commits = [{'commit': {'message': 'first line\nsecond',
                           'author': {'name': 'a', 'date': '2021-01-01'}}}]
    with (
        mock.patch('functions.create_pull', return_value={'number': 7, 'html_url': 'u'}),
        mock.patch('functions.list_commits_on_pull', return_value=commits),
        mock.patch('utils.send_slack_message') as send,
    ):
        assert main.main(['-S', 'true']) == 0
    body = send.call_args.args[0]
    assert '- first line (a at 2021-01-01)' in body
    assert 'second' not in body


def test_single_digit_date_matches_zero_padded_today(fake_env):
    with (
        mock.patch('utils.get_today_jst', return_value='01'),
        mock.patch('functions.create_pull', return_value={'number': 1, 'html_url': 'u'}) as create_pull,
    ):
        assert main.main(['--date', '1']) == 0
    create_pull.assert_called_once_with('dev', 'master')


def test_slack_failure_returns_nonzero(fake_env):
    from slack_sdk.errors import SlackApiError

    error = SlackApiError('failed', {'ok': False, 'error': 'invalid_auth'})
    with (
        mock.patch('functions.create_pull', return_value={'number': 7, 'html_url': 'u'}),
        mock.patch('functions.list_commits_on_pull', return_value=[]),
        mock.patch('utils.WebClient') as client,
    ):
        client.return_value.chat_postMessage.side_effect = error
        assert main.main(['-S', 'true']) == 1


@pytest.mark.parametrize('value', ['False', 'false', '0', 'no', 'off'])
def test_slack_notification_false_does_not_post(fake_env, value):
    with (
        mock.patch('functions.create_pull', return_value={'number': 7, 'html_url': 'u'}),
        mock.patch('utils.send_slack_message') as send,
    ):
        assert main.main(['-S', value]) == 0
    send.assert_not_called()


@pytest.mark.parametrize('value', ['True', 'true', '1', 'yes', 'on'])
def test_slack_notification_true_posts(fake_env, value):
    with (
        mock.patch('functions.create_pull', return_value={'number': 7, 'html_url': 'u'}),
        mock.patch('functions.list_commits_on_pull', return_value=[]),
        mock.patch('utils.send_slack_message', return_value=True) as send,
    ):
        assert main.main(['-S', value]) == 0
    send.assert_called_once()


@pytest.mark.parametrize('value', ['', 'Flase', 'maybe'])
def test_invalid_slack_notification_is_rejected_before_creating_pr(fake_env, value):
    with mock.patch('functions.create_pull') as create_pull, pytest.raises(SystemExit) as exc:
        main.main(['-S', value])
    assert exc.value.code == 2
    create_pull.assert_not_called()


@pytest.mark.parametrize('value', ['-1', '32', '', '+1'])
def test_out_of_range_date_is_rejected(fake_env, value):
    with mock.patch('functions.create_pull') as create_pull, pytest.raises(SystemExit) as exc:
        main.main(['--date', value])
    assert exc.value.code == 2
    create_pull.assert_not_called()


@pytest.mark.parametrize(('value', 'expected'), [('0', 0), ('01', 1), ('31', 31)])
def test_parse_date_accepts_0_to_31(value, expected):
    assert main.parse_date(value) == expected


@pytest.mark.parametrize('value', ['32', 'abc'])
def test_invalid_date_error_is_short(fake_env, capsys, value):
    with pytest.raises(SystemExit):
        main.main(['--date', value])
    err = capsys.readouterr().err
    assert f"date must be an integer from 0 to 31: '{value}'" in err
    assert 'choose from' not in err


def test_missing_env_exits_1_without_traceback(no_env, caplog):
    assert main.main([]) == 1


def test_github_network_error_exits_1(fake_env):
    import requests

    with mock.patch('functions.requests.post', side_effect=requests.ConnectionError('down')):
        assert main.main([]) == 1


def test_slack_network_error_exits_1(fake_env):
    from urllib.error import URLError

    with (
        mock.patch('functions.create_pull', return_value={'number': 7, 'html_url': 'u'}),
        mock.patch('functions.list_commits_on_pull', return_value=[]),
        mock.patch('utils.WebClient') as client,
    ):
        client.return_value.chat_postMessage.side_effect = URLError('down')
        assert main.main(['-S', 'True']) == 1


def test_date_missing_in_month_is_skipped(fake_env):
    # 2 月の末日 (28 日) に -D 30 を指定しても、その月は実行しません。
    with (
        mock.patch('utils.get_today_jst', return_value='28'),
        mock.patch('functions.create_pull') as create_pull,
    ):
        assert main.main(['--date', '30']) == 0
    create_pull.assert_not_called()


def test_help_shows_defaults(capsys):
    with pytest.raises(SystemExit):
        main.main(['-h'])
    out = ' '.join(capsys.readouterr().out.split())
    assert 'head branch (default: dev)' in out
    assert 'base branch (default: master)' in out
    assert 'True/False, -S alone means True (default: False)' in out
    assert '0 = every day (default: 0)' in out


def test_missing_slack_config_is_detected_before_creating_pr(fake_env, monkeypatch):
    monkeypatch.delenv('SLACK_BOT_TOKEN')
    with mock.patch('functions.requests.post') as post:
        assert main.main(['-S', 'True']) == 1
    post.assert_not_called()


@pytest.mark.parametrize(('env', 'slack', 'expected'), [
    ({}, True, []),
    ({'GITHUB_API_URL': 'https://ghe.example.invalid/api/v3'}, True, []),
    ({'GITHUB_API_URL': 'http://stub:8080'}, False, ['GITHUB_API_URL']),
    ({'SLACK_API_URL': 'http://stub:8080/api/'}, False, []),
    ({'GITHUB_API_URL': 'http://stub:8080', 'SLACK_API_URL': 'http://stub:8080/api/'}, True,
     ['GITHUB_API_URL', 'SLACK_API_URL']),
])
def test_warns_for_non_https_api_urls(fake_env, monkeypatch, env, slack, expected):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with mock.patch.object(main.logger, 'warning') as warning:
        main.warn_insecure_api_urls(slack)
    warned = [c.args[0].split(' ')[0] for c in warning.call_args_list]
    assert warned == expected
    for c in warning.call_args_list:
        assert 'http://' not in c.args[0]


def test_skipped_run_does_not_say_pr_will_be_made(fake_env):
    with (
        mock.patch('utils.get_today_jst', return_value='15'),
        mock.patch.object(main.logger, 'info') as info,
    ):
        assert main.main(['--date', '1']) == 0
    messages = [c.args[0] for c in info.call_args_list]
    assert any('This is not the date' in m for m in messages)
    assert not any('will be made' in m for m in messages)


def test_bare_slack_flag_means_true(fake_env):
    with (
        mock.patch('functions.create_pull', return_value={'number': 7, 'html_url': 'u'}),
        mock.patch('functions.list_commits_on_pull', return_value=[]),
        mock.patch('utils.send_slack_message', return_value=True) as send,
    ):
        assert main.main(['-S']) == 0
    send.assert_called_once()


def test_bare_slack_flag_before_another_option(no_env):
    with mock.patch.object(main.logger, 'info') as info:
        assert main.main(['-S', '--dry-run']) == 0
    messages = [c.args[0] for c in info.call_args_list]
    assert any('Slack notification is on' in m for m in messages)
    assert any('[dry-run]' in m for m in messages)
