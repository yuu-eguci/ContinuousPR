from unittest import mock

import pytest


@pytest.mark.parametrize(('env_value', 'expected'), [
    (None, 'https://slack.com/api/'),
    ('http://stub:8080/api/', 'http://stub:8080/api/'),
])
def test_slack_api_url(fake_env, monkeypatch, env_value, expected):
    import utils

    if env_value:
        monkeypatch.setenv('SLACK_API_URL', env_value)
    with mock.patch('utils.WebClient') as client:
        assert utils.send_slack_message('hi') is True
    assert client.call_args.kwargs['base_url'] == expected


def test_slack_client_retries_once_on_rate_limit(fake_env):
    from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler

    import utils

    with mock.patch('utils.WebClient') as client:
        client.return_value.retry_handlers = []
        assert utils.send_slack_message('hi') is True
    handlers = client.return_value.retry_handlers
    assert len(handlers) == 1
    assert isinstance(handlers[0], RateLimitErrorRetryHandler)
    assert handlers[0].max_retry_count == 1
