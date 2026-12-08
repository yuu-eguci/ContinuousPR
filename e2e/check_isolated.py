"""e2e network から本物の GitHub / Slack へ接続できないことを確認します。接続できたら終了コード 1 です。"""

# Built-in modules.
import socket
import sys

for host in ('api.github.com', 'slack.com'):
    try:
        socket.create_connection((host, 443), timeout=3).close()
    except OSError as e:
        print(f'isolated: {host} ({type(e).__name__})')
    else:
        print(f'REACHABLE: {host}')
        sys.exit(1)
