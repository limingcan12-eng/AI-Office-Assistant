"""Build a native Dify entry workflow for the local assistant gateway."""

import argparse
import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "企业知识库"))
from make_workflow import graph


def build():
    dsl = graph("")
    dsl["app"].update(name="AI综合自动化办公助手", description="统一调用项目一的本地模块")
    flow = dsl["workflow"]["graph"]
    start, code, http, end = [node["data"] for node in flow["nodes"]]
    start["title"] = "提出办公需求"
    start["variables"][0].update(variable="message", label="需求")
    start["variables"].append({"variable": "params_json", "label": "参数 JSON（可选）",
                               "type": "paragraph", "required": False, "max_length": 20000, "options": []})
    code.clear()
    code.update(type="code", title="准备工具参数", code_language="python3",
                code="import json\n\ndef main(message: str, params_json: str = '') -> dict:\n    raw = (params_json or '').strip()\n    params = json.loads(raw) if raw else {}\n    if not isinstance(params, dict):\n        raise ValueError('参数必须为 JSON 对象')\n    return {'body': json.dumps({'message': message, 'params': params}, ensure_ascii=False)}\n",
                variables=[{"variable": name, "value_selector": ["1", name]} for name in ("message", "params_json")],
                outputs={"body": {"type": "string", "children": None}})
    http.clear()
    http.update(type="http-request", title="执行办公助手工具", method="post", url="http://host.docker.internal:8770/run",
                authorization={"type": "no-auth", "config": None}, params="",
                headers="Content-Type: application/json\nAuthorization: Bearer {{#env.OFFICE_ASSISTANT_TOKEN#}}",
                body={"type": "raw-text", "data": [{"type": "text", "value": "{{#2.body#}}"}]},
                timeout={"max_read_timeout": 60, "max_write_timeout": 10, "max_connect_timeout": 10},
                ssl_verify=True, retry_config={"retry_enabled": False, "max_retries": 0, "retry_interval": 100})
    end["outputs"] = [{"variable": "result", "value_selector": ["3", "body"], "value_type": "string"},
                      {"variable": "http_status", "value_selector": ["3", "status_code"], "value_type": "number"}]
    for index, (source, target) in enumerate((("start", "code"), ("code", "http-request"), ("http-request", "end"))):
        flow["edges"][index]["data"].update(sourceType=source, targetType=target)
    dsl["workflow"]["environment_variables"] = [{"id": "office-assistant-token", "name": "OFFICE_ASSISTANT_TOKEN",
                                                   "selector": ["env", "OFFICE_ASSISTANT_TOKEN"],
                                                   "value": "", "value_type": "secret", "description": "本地工具服务令牌"}]
    return dsl


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(build(), stream, ensure_ascii=False, indent=2)
