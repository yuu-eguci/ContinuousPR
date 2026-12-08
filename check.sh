#!/usr/bin/env bash
# CI と同じチェックをまとめて実行します。どれかが失敗したらそこで止まります。
# 使い方: bash check.sh
set -euo pipefail
cd "$(dirname "$0")"

ACTIONLINT=rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
SHELLCHECK=koalaman/shellcheck:v0.11.0@sha256:61862eba1fcf09a484ebcc6feea46f1782532571a34ed51fedf90dd25f925a8d

echo '== actionlint'
docker run --rm -v "$PWD":/repo -w /repo "$ACTIONLINT"
echo '== ShellCheck'
docker run --rm -v "$PWD":/mnt -w /mnt "$SHELLCHECK" check.sh e2e/run.sh
echo '== ruff / pytest'
docker compose run --build --rm test
echo '== pip-audit'
docker compose run --rm test pip-audit --no-deps --disable-pip -r requirements.txt -r requirements-dev.txt
echo '== e2e'
bash e2e/run.sh
echo 'All checks passed.'
