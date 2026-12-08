import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[1] / 'Dockerfile'


def test_base_image_is_pinned_by_digest():
    from_lines = [line for line in DOCKERFILE.read_text().splitlines() if line.startswith('FROM python:')]
    assert from_lines
    for line in from_lines:
        assert re.match(r'FROM python:3\.14-slim@sha256:[0-9a-f]{64} AS ', line), line
