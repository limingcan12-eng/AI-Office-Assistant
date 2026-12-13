"""Run a loopback report API and a temporary, scoped Dify proxy rule."""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
PROXY = "docker-ssrf_proxy-1"
CONFIG = "/etc/squid/dify_allow_private.conf"


def proxy(*args, data=None):
    return subprocess.run(["docker", "exec", "-i", PROXY, *args], input=data,
                          capture_output=True, check=True, timeout=20).stdout


def configure(contents):
    proxy("sh", "-c", 'cat > "$1"', "sh", CONFIG, data=contents)
    proxy("squid", "-k", "parse")
    proxy("squid", "-k", "reconfigure")


def main():
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    if not os.environ.get("REPORT_API_TOKEN"):
        raise SystemExit("请先设置 REPORT_API_TOKEN，并在 Dify HTTP 节点使用同一 Secret")
    before = proxy("cat", CONFIG)
    rule = (HERE / "report_proxy_acl.conf").read_bytes()
    if b"ao_report_host" in before:
        raise SystemExit("代理已有项目联调规则，请检查之前的会话后再运行")
    amended = before + b"\n" + rule + b"\n"
    server = HERE.parent / "Python办公自动化API" / "server.py"
    process = subprocess.Popen([sys.executable, "-B", str(server), "--host", "127.0.0.1",
                                "--port", "8765", "--output-dir", str(HERE / "generated")],
                               stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        with process.stdout as output:
            line = output.readline()
            if not line or json.loads(line)["base_url"] != "http://127.0.0.1:8765":
                raise RuntimeError("报告 API 启动失败")
            if proxy("cat", CONFIG) != before:
                raise RuntimeError("代理配置已变化，请重新启动联调会话")
            try:
                configure(amended)
                print("Dify 联调地址 http://host.docker.internal:8765，按 Ctrl+C 结束并恢复代理。", flush=True)
                process.wait()
            finally:
                current = proxy("cat", CONFIG)
                if current == amended:
                    configure(before)
                    print("已恢复联调前的代理配置。", flush=True)
                elif current != before:
                    raise RuntimeError("代理配置在联调中发生其他变动，请核对 ao_report_* 规则")
    except KeyboardInterrupt:
        pass
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.stderr.decode(errors="replace").strip() or str(exc)) from exc
