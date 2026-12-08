import runpy
from unittest import mock

import pytest

import consts


def test_consts_main_does_not_print_secret_values(fake_env, capsys):
    runpy.run_path('consts.py', run_name='__main__')
    out = capsys.readouterr().out
    assert 'TOKEN_REPO_SCOPE: set' in out
    for value in fake_env.values():
        assert value not in out


def test_get_env_rejects_empty(monkeypatch):
    monkeypatch.setenv('OWNER', '')
    with pytest.raises(KeyError):
        consts.get_env('OWNER')


def test_consts_main_marks_optional_env(no_env, capsys):
    # NOTE: ホストに .env があっても結果が変わらないように、 .env の読み込みを止めます。
    with mock.patch('dotenv.load_dotenv'):
        runpy.run_path('consts.py', run_name='__main__')
    out = capsys.readouterr().out.splitlines()
    assert 'OWNER: missing' in out
    assert 'PR_BODY: missing (optional)' in out
    assert 'GITHUB_API_URL: missing (optional)' in out
    assert 'SLACK_BOT_TOKEN: missing (needed for -S True)' in out
