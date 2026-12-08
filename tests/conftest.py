import pytest

FAKE_ENV = {
    'OWNER': 'example-owner',
    'REPO': 'example-repo',
    'TOKEN_REPO_SCOPE': 'fake-token-for-tests',
    'PR_BODY': 'body',
    'SLACK_BOT_TOKEN': 'fake-slack-token-for-tests',
    'SLACK_MESSAGE_CHANNEL': 'C000',
}


@pytest.fixture
def fake_env(monkeypatch):
    for key, value in FAKE_ENV.items():
        monkeypatch.setenv(key, value)
    return FAKE_ENV


@pytest.fixture(autouse=True)
def default_api_urls(monkeypatch):
    for key in ('GITHUB_API_URL', 'SLACK_API_URL'):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def no_env(monkeypatch):
    for key in FAKE_ENV:
        monkeypatch.delenv(key, raising=False)
