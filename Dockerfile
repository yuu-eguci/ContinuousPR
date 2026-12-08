FROM python:3.14-slim@sha256:f85c5697265c178cc6887276c55fe16cf3d14ca35c3df6a5eab3b360534a55d2 AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home appuser
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# lint / test 用です。 requirements-dev.txt のライブラリも入れます。
FROM base AS test
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY --chown=appuser . .
RUN chown appuser /app
USER appuser

# 実行用です。 requirements.txt のライブラリだけを入れます。
# NOTE: アプリのファイルは root のままにして、実行するユーザからは書き換えられないようにします。
FROM base AS app
COPY . .
USER appuser
