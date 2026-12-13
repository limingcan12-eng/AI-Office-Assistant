"""MCP stdio adapter for the same local assistant tools."""

import json
import sys

from assistant import SCHEMA, dispatch


TOOL = {"name": "office_assistant", "description": "选择并调用项目一的办公工具",
        "inputSchema": SCHEMA["paths"]["/run"]["post"]["requestBody"]["content"]["application/json"]["schema"]}
LATEST = "2025-11-25"
SUPPORTED = {LATEST, "2025-06-18", "2025-03-26", "2024-11-05"}


def respond(message):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "method" not in message:
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in message:
        return None
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    params = message.get("params") or {}
    method = message["method"]
    try:
        if method == "initialize":
            version = params.get("protocolVersion")
            result = {"protocolVersion": version if version in SUPPORTED else LATEST,
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "office-assistant", "version": "1.0.0"}}
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        elif method == "ping":
            result = {}
        elif method == "tools/call" and params.get("name") == TOOL["name"]:
            try:
                output = dispatch(**(params.get("arguments") or {}))
                result = {"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}]}
            except (ValueError, KeyError, TypeError, OSError, RuntimeError):
                result = {"isError": True, "content": [{"type": "text", "text": "工具参数无效或所需服务不可用"}]}
        else:
            return dict(reply, error={"code": -32601, "message": "Method or tool not found"})
    except (AttributeError, TypeError):
        return dict(reply, error={"code": -32602, "message": "Invalid parameters"})
    return dict(reply, result=result)


def main():
    for line in sys.stdin.buffer:
        try:
            result = respond(json.loads(line.decode("utf-8")))
        except (UnicodeError, ValueError):
            result = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if result is not None:
            sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
