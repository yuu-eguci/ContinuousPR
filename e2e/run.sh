#!/usr/bin/env bash
# stub server に向けて main.py を実際に実行し、終了コードと出力を確認します。
# 使い方: bash e2e/run.sh
set -u
cd "$(dirname "$0")/.." || exit 1

COMPOSE=(docker compose -f compose.e2e.yml -p continuouspr-e2e)
failures=0

cleanup() { "${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1; }
trap cleanup EXIT

stub_lines() { "${COMPOSE[@]}" logs --no-log-prefix stub 2>/dev/null | grep '^stub: '; }

# docker のログ収集は非同期なので、 stub ログの行数が増えなくなるまで少し待ちます。
wait_stub_settled() {
    local previous=-1 current stable=0
    for _ in $(seq 25); do
        current=$(stub_lines | wc -l)
        if [ "$current" -eq "$previous" ]; then
            stable=$((stable + 1))
            [ "$stable" -ge 2 ] && return
        else
            stable=0
        fi
        previous=$current
        sleep 0.2
    done
}

# run_case 名前 期待する終了コード 出力に含まれるべき文字列 (改行区切りで複数可) stub ログに含まれるべき文字列 (改行区切りで複数可) stub ログに含まれてはいけないもの (正規表現) -- 実行するコマンド
# NOTE: stub ログはそのケースの実行中に増えた行だけを見ます。前のケースのログで PASS しないようにするためです。
run_case() {
    local name=$1 expected_exit=$2 expected_output=$3 expected_stub=$4 unexpected_stub=$5
    shift 6
    local before output exit_code new_stub
    before=$(stub_lines | wc -l)
    output=$("$@" 2>&1)
    exit_code=$?
    wait_stub_settled
    new_stub=$(stub_lines | tail -n +$((before + 1)))
    local problems=""
    [ "$exit_code" = "$expected_exit" ] || problems="$problems exit=$exit_code(expected $expected_exit)"
    # NOTE: 出力やログに含まれるべき文字列は、改行で区切って複数指定できます。すべて含まれている必要があります。
    while IFS= read -r pattern; do
        printf '%s' "$output" | grep -qF -- "$pattern" || problems="$problems output-missing[$pattern]"
    done <<< "$expected_output"
    printf '%s' "$output" | grep -q 'Traceback' && problems="$problems traceback"
    printf '%s' "$output" | grep -q 'fake-.*-token-e2e' && problems="$problems token-in-output"
    if [ -n "$expected_stub" ]; then
        while IFS= read -r pattern; do
            printf '%s' "$new_stub" | grep -qF -- "$pattern" || problems="$problems stub-missing[$pattern]"
        done <<< "$expected_stub"
    else
        [ -z "$new_stub" ] || problems="$problems unexpected-stub-request"
    fi
    if [ -n "$unexpected_stub" ]; then
        printf '%s' "$new_stub" | grep -qE -- "$unexpected_stub" && problems="$problems stub-unexpected[$unexpected_stub]"
    fi
    if [ -z "$problems" ]; then
        echo "PASS $name (exit=$exit_code)"
    else
        echo "FAIL $name:$problems"
        printf '%s\n' "$output" | sed 's/^/    | /'
        printf '%s\n' "$new_stub" | sed 's/^/    stub| /'
        failures=$((failures + 1))
    fi
}

if ! "${COMPOSE[@]}" build -q || ! "${COMPOSE[@]}" up -d stub >/dev/null 2>&1; then
    echo 'FAIL could not start stub'
    exit 1
fi
for _ in $(seq 30); do
    stub_lines | grep -q 'listening' && break
    sleep 1
done
stub_lines | grep -q 'listening' || { echo 'FAIL stub did not start'; exit 1; }
# NOTE: -T で TTY を割り当てません。端末から実行しても出力 (改行コードや色) が変わらないようにするためです。
RUN=("${COMPOSE[@]}" run --rm --no-deps -T)

# NOTE: README の「パッと実行してみたい」の最初の bash のコードブロックを、そのまま実行します。
#       COMPOSE_FILE で compose.e2e.yml の app を使うので、ほかのケースと同じく外に出られず、 .env も読みません。
readme_quickstart=$(awk '/^## パッと実行してみたい/{f=1} f&&/^```bash$/{c=1;next} c&&/^```$/{exit} c' README.md)
run_case readme-quickstart 0 '[dry-run] Would create PR: 🚀 [Scheduled] dev to master' '' '' \
    -- env COMPOSE_FILE=compose.e2e.yml COMPOSE_PROJECT_NAME=continuouspr-e2e bash -c "$readme_quickstart"
run_case network-isolated 0 'isolated: slack.com' '' '' \
    -- "${RUN[@]}" app python e2e/check_isolated.py
run_case app-image-has-no-dev-tools 0 'dev tools: none' '' '' \
    -- "${RUN[@]}" app-offline python -c "import importlib.util as u; found = [m for m in ('pytest', 'ruff', 'pip_audit') if u.find_spec(m)]; print('dev tools:', ', '.join(found) or 'none'); raise SystemExit(bool(found))"
run_case app-code-read-only 0 'app code is read-only' '' '' \
    -- "${RUN[@]}" app-offline python -c "import os; writable = [p for p in ('/app', '/app/main.py', '/app/functions.py') if os.access(p, os.W_OK)]; print('writable:', writable) if writable else print('app code is read-only for', os.getuid()); raise SystemExit(bool(writable) or os.getuid() == 0)"
run_case app-container-hardened 0 'hardened: read-only fs, tmp writable, no caps, no new privileges' '' '' \
    -- "${RUN[@]}" app python -c "import os, tempfile; status = dict(l.split(':', 1) for l in open('/proc/self/status').read().splitlines()); problems = [n for n, bad in (('root fs writable', os.access('/', os.W_OK) or os.access('/home/appuser', os.W_OK)), ('tmp not writable', not os.access(tempfile.gettempdir(), os.W_OK)), ('capabilities', int(status['CapEff'], 16) != 0 or int(status['CapBnd'], 16) != 0), ('new privileges allowed', status['NoNewPrivs'].strip() != '1')) if bad]; print('problems:', problems) if problems else print('hardened: read-only fs, tmp writable, no caps, no new privileges'); raise SystemExit(bool(problems))"
run_case app-deps-locked 0 'all installed packages are locked' '' '' \
    -- "${RUN[@]}" app-offline python -c "import re, subprocess; locked = {re.match('[A-Za-z0-9._-]+', l)[0].lower().replace('_', '-') for l in open('requirements.txt') if re.match('[A-Za-z]', l)}; installed = [l.split('==')[0].lower().replace('_', '-') for l in subprocess.run(['pip', 'freeze'], capture_output=True, text=True).stdout.split()]; missing = [p for p in installed if p not in locked]; print('not locked:', ', '.join(missing) if missing else 'none - all installed packages are locked'); raise SystemExit(bool(missing))"
run_case config-status-hides-values 0 'SLACK_BOT_TOKEN: set' '' '' \
    -- "${RUN[@]}" app python consts.py
run_case help-matches-docs 0 'help matches docs/usage.md' '' '' \
    -- bash -c "diff <(sed -n '/^\`\`\`plaintext\$/,/^\`\`\`\$/p' docs/usage.md | sed '1d;\$d') <(${RUN[*]} -e COLUMNS=80 -e NO_COLOR=1 app-offline python main.py -h 2>/dev/null) && echo 'help matches docs/usage.md'"
run_case dry-run-offline 0 '[dry-run] Would create PR: 🚀 [Scheduled] dev to master' '' '' \
    -- "${RUN[@]}" app-offline python main.py --dry-run
run_case invalid-slack-flag 2 "invalid boolean value: 'maybe'" '' '' \
    -- "${RUN[@]}" app python main.py -S maybe
run_case invalid-date 2 "date must be an integer from 0 to 31: '32'" '' '' \
    -- "${RUN[@]}" app python main.py -D 32
run_case missing-config 1 "Failed: KeyError: 'OWNER is empty.'" '' '' \
    -- "${RUN[@]}" -e OWNER= app python main.py
run_case bare-slack-flag 0 'Successfully sent message to Slack' 'POST /api/chat.postMessage -> 200' '' \
    -- "${RUN[@]}" -e REPO=bare-flag app python main.py -S
run_case slack-config-missing 1 "Failed: KeyError: 'SLACK_BOT_TOKEN is empty.'" '' '' \
    -- "${RUN[@]}" -e SLACK_BOT_TOKEN= app python main.py -S True
run_case create-pr 0 'Successfully created PR: http://stub.invalid/ok/pull/7' \
    "POST /repos/ok/create-pr/pulls -> 201 auth=ok api_version=2026-03-10 title='🚀 [Scheduled] dev to master'" '/commits|chat\.postMessage' \
    -- "${RUN[@]}" -e REPO=create-pr app python main.py
run_case custom-branches-empty-body 0 'Successfully created PR' \
    "title='🚀 [Scheduled] develop to main' head='develop' base='main' body=''" '/commits|chat\.postMessage' \
    -- "${RUN[@]}" -e REPO=custom -e PR_BODY= app python main.py -H develop -B main
run_case create-pr-and-slack 0 $'Successfully sent message to Slack\nSLACK_API_URL is not https' $'channel=C-e2e release_note_lines=3 slack_specials=1\ncommit_bodies_sent=False' '' \
    -- "${RUN[@]}" -e REPO=slack app python main.py -S True
run_case slack-url-without-slash 0 'Successfully sent message to Slack' 'POST /api/chat.postMessage -> 200 auth=ok' '' \
    -- "${RUN[@]}" -e SLACK_API_URL=http://stub:8080/api app python main.py -S True
run_case github-enterprise-path 0 'Successfully listed commits, count: 3' \
    $'POST /api/v3/repos/ok/ghes/pulls -> 201\nGET /api/v3/repos/ok/ghes/pulls/7/commits' '' \
    -- "${RUN[@]}" -e GITHUB_API_URL=http://stub:8080/api/v3/ -e REPO=ghes app python main.py -S True
run_case pagination 0 'Successfully listed commits, count: 150' \
    $'page=2 -> 200 auth=ok api_version=2026-03-10\nrelease_note_lines=150' 'page=3' \
    -- "${RUN[@]}" -e OWNER=many app python main.py -S True
run_case slack-text-limit 0 'Successfully listed commits, count: 250' \
    $'text_length_ok=True footer=True' '' \
    -- "${RUN[@]}" -e OWNER=long app python main.py -S True
run_case github-commits-flaky 0 $'Successfully listed commits, count: 2\nSuccessfully sent message to Slack' \
    $'commits?per_page=100&page=1 -> 502\ncommits?per_page=100&page=1 -> 200' '' \
    -- "${RUN[@]}" -e OWNER=flaky app python main.py -S True
run_case pr-already-exists 1 'GitHub api error: Validation Failed / A pull request already exists for exists:dev.' \
    'POST /repos/exists/e2e/pulls -> 422' '/commits|chat\.postMessage' \
    -- "${RUN[@]}" -e OWNER=exists app python main.py
run_case base-branch-invalid 1 'GitHub api error: Validation Failed / resource=PullRequest field=base code=invalid' \
    'POST /repos/badbase/e2e/pulls -> 422' '/commits|chat\.postMessage' \
    -- "${RUN[@]}" -e OWNER=badbase app python main.py
run_case github-html-502 1 'Failed: HTTPError: 502 Server Error' 'POST /repos/html502/e2e/pulls -> 502' '' \
    -- "${RUN[@]}" -e OWNER=html502 app python main.py
run_case github-html-200 1 'Failed: JSONDecodeError' 'POST /repos/html200/e2e/pulls -> 200' '/commits|chat\.postMessage' \
    -- "${RUN[@]}" -e OWNER=html200 app python main.py -S True
run_case wrong-token 1 $'GitHub api error: Bad credentials\nFailed: HTTPError: 401 Client Error' 'auth=unexpected' '' \
    -- "${RUN[@]}" -e TOKEN_REPO_SCOPE=other-token app python main.py
run_case github-unreachable 1 'Failed: ConnectionError' '' '' \
    -- "${RUN[@]}" -e GITHUB_API_URL=http://unreachable.invalid app python main.py
run_case slack-unreachable 1 'Failed: URLError' 'POST /repos/ok/slack-unreachable/pulls -> 201' 'chat\.postMessage' \
    -- "${RUN[@]}" -e REPO=slack-unreachable -e SLACK_API_URL=http://unreachable.invalid/api/ app python main.py -S True
run_case slack-rate-limited-once 0 'Successfully sent message to Slack' \
    $'channel=ratelimited-once error=ratelimited\nPOST /api/chat.postMessage -> 200 auth=ok channel=ratelimited-once' '' \
    -- "${RUN[@]}" -e SLACK_MESSAGE_CHANNEL=ratelimited-once app python main.py -S True
run_case slack-rate-limited-always 1 'Got an error: ratelimited' \
    'channel=ratelimited-always error=ratelimited' 'chat\.postMessage -> 200' \
    -- "${RUN[@]}" -e SLACK_MESSAGE_CHANNEL=ratelimited-always app python main.py -S True
run_case slack-failure 1 'Got an error: channel_not_found' 'channel=fail error=channel_not_found' '' \
    -- "${RUN[@]}" -e SLACK_MESSAGE_CHANNEL=fail app python main.py -S True

if [ "$failures" -eq 0 ]; then
    echo 'All e2e cases passed.'
else
    echo "$failures e2e case(s) failed."
    exit 1
fi
