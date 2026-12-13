"""Run the local assistant with an exact, temporary Dify proxy rule."""

import os
import signal
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

from assistant import Handler

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Dify联调"))
from report_session import CONFIG, configure, proxy


RULE = b"""
acl office_assistant_host dstdomain host.docker.internal
acl office_assistant_port port 8770
acl office_assistant_post method POST
acl office_assistant_resource urlpath_regex ^/run$
http_access allow client_localnet office_assistant_host office_assistant_port office_assistant_post office_assistant_resource
"""


def main():
    token = os.environ.get("OFFICE_ASSISTANT_TOKEN")
    if not token:
        raise SystemExit("请先设置 OFFICE_ASSISTANT_TOKEN")
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    with ThreadingHTTPServer(("127.0.0.1", 8770), Handler) as service:
        service.authorization = f"Bearer {token}".encode()
        before = proxy("cat", CONFIG)
        if b"office_assistant_host" in before:
            raise SystemExit("代理中已有统一入口规则，请先结束旧会话")
        amended = before + RULE
        try:
            configure(amended)
            print("Dify 统一入口可访问 http://host.docker.internal:8770/run。Ctrl+C 结束联调。", flush=True)
            service.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            current = proxy("cat", CONFIG)
            if current == amended:
                configure(before)
                print("已恢复联调前代理配置。", flush=True)
            elif current != before:
                raise RuntimeError("代理配置同时被修改，请核对 office_assistant_* 规则")


if __name__ == "__main__":
    main()
