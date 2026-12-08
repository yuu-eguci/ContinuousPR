"""
ローカルでの動作確認用に、 GitHub api と Slack api の代わりをする stub server です。
本物の api には一切つなぎません。 compose.e2e.yml の外に出られない network の中だけで動かします。

ケースは OWNER と SLACK_MESSAGE_CHANNEL の値で切り替えます。
- OWNER=ok: PR を作成できる (commits 3 件。うち 1 件は Slack のメンションやリンクになる文字列を含む)
- OWNER=many: PR を作成できる (commits 150 件。ページングの確認用)
- OWNER=long: PR を作成できる (長い commits 250 件。 Slack の文字数制限の確認用)
- OWNER=exists: 422 (同じ PR がすでにある)
- OWNER=flaky: PR を作成できるが、 commits の取得は 1 回目だけ 502 を返す
- OWNER=badbase: 422 (base ブランチがない。 errors に message がない形)
- OWNER=html502: 502 で json でない html を返す
- OWNER=html200: 200 なのに json でない html を返す (proxy のログイン画面など)
- SLACK_MESSAGE_CHANNEL=fail: Slack が ok: false を返す
- SLACK_MESSAGE_CHANNEL=ratelimited-once: 1 回目だけ Slack が 429 (Retry-After: 1) を返す
- SLACK_MESSAGE_CHANNEL=ratelimited-always: Slack が毎回 429 (Retry-After: 1) を返す

受け取ったリクエストは 1 行ずつ stdout に出します。トークンの値は出さず、期待したダミー値かどうかだけを出します。
"""

# Built-in modules.
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# compose.e2e.yml で app に渡すダミーのトークンです。これ以外は 401 にします。
FAKE_GITHUB_TOKEN = 'fake-github-token-e2e'
FAKE_SLACK_TOKEN = 'fake-slack-token-e2e'

# NOTE: GitHub Enterprise Server の api は /api/v3 の下にあるので、その形も受け付けます。
PULLS_PATH = re.compile(r'^(/api/v3)?/repos/(?P<owner>[^/]+)/(?P<repo>[^/]+)/pulls$')
COMMITS_PATH = re.compile(r'^(/api/v3)?/repos/(?P<owner>[^/]+)/(?P<repo>[^/]+)/pulls/(?P<number>\d+)/commits$')


def make_commits(count: int) -> list:
    return [
        {'commit': {'message': f'Commit {i}\n\nbody of commit {i}',
                    'author': {'name': 'e2e', 'date': '2026-10-01T00:00:00Z'}}}
        for i in range(1, count + 1)
    ]


# NOTE: ok には、 Slack のメンションやリンクになる文字列を含む commit を混ぜています。エスケープの確認用です。
# flaky で、すでに 502 を返した repo です。
FLAKY_REPOS = set()

# ratelimited-once で、すでに 429 を返した channel です。
RATE_LIMITED_CHANNELS = set()

COMMITS = {
    'flaky': make_commits(2),
    'ok': [*make_commits(2), {'commit': {'message': 'Fix <!here> & <http://evil.invalid|docs>',
                                         'author': {'name': '<@U123>', 'date': '2026-10-01T00:00:00Z'}}}],
    'many': make_commits(150),
    'long': [{'commit': {'message': f'Long commit {i} ' + 'x' * 200,
                         'author': {'name': 'e2e', 'date': '2026-10-01T00:00:00Z'}}} for i in range(250)],
}


class Handler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        # 標準のアクセスログは stderr に出るので止めて、 record で stdout に出します。
        pass

    def record(self, status: int, note: str = '') -> None:
        print(f'stub: {self.command} {self.path} -> {status} {note}'.rstrip(), flush=True)

    def send_json(self, status: int, data, note: str = '') -> None:
        body = json.dumps(data).encode()
        # NOTE: クライアントが応答を受け取る前にログを出します。 run.sh がログを確認するときに取りこぼさないためです。
        self.record(status, note)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(length) or b'{}')

    def api_version_note(self) -> str:
        return f'api_version={self.headers.get("X-GitHub-Api-Version")}'

    def has_token(self, token: str) -> bool:
        return self.headers.get('Authorization') == f'Bearer {token}'

    def do_GET(self):
        url = urlparse(self.path)
        match = COMMITS_PATH.match(url.path)
        if not match:
            return self.send_json(404, {'message': 'Not Found'})
        if not self.has_token(FAKE_GITHUB_TOKEN):
            return self.send_json(401, {'message': 'Bad credentials'}, 'auth=unexpected')
        if match['owner'] == 'flaky' and match['repo'] not in FLAKY_REPOS:
            FLAKY_REPOS.add(match['repo'])
            return self.send_json(502, {'message': 'Server Error'}, f'auth=ok {self.api_version_note()} flaky')
        query = parse_qs(url.query)
        per_page = int(query.get('per_page', ['30'])[0])
        page = int(query.get('page', ['1'])[0])
        commits = COMMITS.get(match['owner'], [])
        return self.send_json(200, commits[(page - 1) * per_page:page * per_page], f'auth=ok {self.api_version_note()}')

    def do_POST(self):
        if self.path == '/api/chat.postMessage':
            return self.post_slack_message()
        match = PULLS_PATH.match(self.path)
        if not match:
            return self.send_json(404, {'message': 'Not Found'})
        if not self.has_token(FAKE_GITHUB_TOKEN):
            return self.send_json(401, {'message': 'Bad credentials'}, 'auth=unexpected')
        payload = self.read_json()
        owner = match['owner']
        note = (f'auth=ok {self.api_version_note()} title={payload.get("title")!r}'
                f' head={payload.get("head")!r} base={payload.get("base")!r} body={payload.get("body")!r}')
        if owner == 'exists':
            return self.send_json(422, {
                'message': 'Validation Failed',
                'errors': [{'resource': 'PullRequest', 'code': 'custom',
                            'message': f'A pull request already exists for {owner}:{payload.get("head")}.'}],
            }, note)
        if owner == 'badbase':
            return self.send_json(422, {
                'message': 'Validation Failed',
                'errors': [{'resource': 'PullRequest', 'field': 'base', 'code': 'invalid'}],
            }, note)
        if owner == 'html200':
            body = b'<html><body>proxy login page</body></html>'
            self.record(200, note)
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if owner == 'html502':
            body = b'<html><body>502 Bad Gateway</body></html>'
            self.record(502, note)
            self.send_response(502)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        return self.send_json(201, {'number': 7, 'html_url': f'http://stub.invalid/{owner}/pull/7'}, note)

    def post_slack_message(self):
        if not self.has_token(FAKE_SLACK_TOKEN):
            return self.send_json(200, {'ok': False, 'error': 'invalid_auth'}, 'auth=unexpected')
        payload = self.read_json()
        channel = payload.get('channel')
        if channel == 'ratelimited-always' or (channel == 'ratelimited-once' and channel not in RATE_LIMITED_CHANNELS):
            RATE_LIMITED_CHANNELS.add(channel)
            body = json.dumps({'ok': False, 'error': 'ratelimited'}).encode()
            self.record(429, f'auth=ok channel={channel} error=ratelimited')
            self.send_response(429)
            self.send_header('Retry-After', '1')
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if channel == 'fail':
            return self.send_json(200, {'ok': False, 'error': 'channel_not_found'},
                                  f'auth=ok channel={channel} error=channel_not_found')
        text = payload.get('text', '')
        lines = [line for line in text.splitlines() if line.startswith('- ')]
        # Slack でメンションやリンクとして扱われる <!...>, <@...>, <http...> の数です。
        specials = len(re.findall(r'<[!@#]|<https?:', text))
        return self.send_json(200, {'ok': True},
                              f'auth=ok channel={channel} release_note_lines={len(lines)} slack_specials={specials}'
                              f' text_length_ok={len(text) <= 40000}'
                              f' footer={text.endswith("[本メッセージは自動送信メッセージです]")}'
                              f' commit_bodies_sent={"body of commit" in text}')


if __name__ == '__main__':
    print('stub: listening on 8080', flush=True)
    ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()  # noqa: S104
