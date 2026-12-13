"""One local tool entry point. Remote services are supplied by the operator."""

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError


ROOT = Path(__file__).resolve().parents[1]
for module in ("企业知识库", "学习面试", "自媒体分析", "Dify联调"):
    sys.path.insert(0, str(ROOT / module))
from knowledge import answer
from learning import interview, review
from notes import COUNTS, analyse
from research_bridge import EXAMPLE, BATCH_PATTERN, json_text, read_report, statistics, submit_report


TOOLS = {
    "research": ("竞品", "市场调研", "商业洞察"),
    "office": ("生成报告", "生成一份报告", "报告生成", "下载报告", "导出报告", "写报告", "办公自动化"),
    "knowledge": ("知识库", "rag", "内部文档", "依据"),
    "social": ("自媒体", "爆款", "小红书", "抖音", "笔记"),
    "database": ("数据库", "mysql", "echarts", "份额", "数据分析", "分析数据", "数据查询", "查询数据", "查数据", "当前批次", "统计", "图表", "画图", "绘图", "做图", "可视化"),
    "learning": ("复盘", "模拟面试", "面试"),
}
SEED_DOCS = (ROOT / "Python办公自动化API" / "README.md", ROOT / "Dify联调" / "README.md",
             ROOT / "自媒体分析" / "README.md", ROOT / "企业知识库" / "README.md")
SOCIAL_SNAPSHOT = ROOT / "自媒体分析" / "bluesky_2026-12-12_features.json"
ARCHIVED_REPORT = json.loads(EXAMPLE.read_text(encoding="utf-8-sig"))
DEFAULT_BATCH = hashlib.sha256(json_text(ARCHIVED_REPORT).encode("utf-8")).hexdigest()
TASK_SPLIT = re.compile(
    r"[。；;！？!?\n]+|[、，,]|(?:接着|然后|随后|最后|同时|并且|以及|再|并|且|和|及)(?=(?:帮我|用|把|将|基于|根据|查询|查一下|查看|检索|分析|对比|绘制|画|制作|生成|导出|输出|写|发送|发邮件|朗读|翻译|总结|模拟|复盘|打开|联网|抓取))"
)
REPORT_ACTION = re.compile(r"(?:生成|导出|输出|制作|写|下载).{0,18}(?:报告|word|excel|xlsx|docx|png)", re.I)
REPORT_REFERENCE = re.compile(r"这些|上述|以上|刚才|该结果|其结果|检索结果|分析结果|生成的图表|(?:根据|基于|用).{0,12}(?:数据|结果|内容)")
CHART_ACTION = re.compile(r"图表|画图|绘图|做图|可视化|echarts", re.I)
DATABASE_SOURCE = re.compile(r"mysql|数据库|批次|份额", re.I)
UNSUPPORTED = (
    (re.compile(r"联网|实时抓取|爬取|(?:最新|实时|新一轮).{0,10}(?:竞品|行情|天气)"), "暂不支持在工作台发起联网采集或获取实时外部数据。"),
    (re.compile(r"发邮件|(?:发送|发给|发到|上传到|发布到|推送|投递).{0,16}(?:邮箱|邮件|微信|钉钉|群|Slack)|发给我", re.I), "暂不支持发送邮件或向外部应用投递内容。"),
    (re.compile(r"(?:执行|运行|编写|生成|任意|自定义|任意执行)\s*(?:sql|select\b)|(?:从|查|查询|统计).{0,8}(?:订单表|用户表|员工表|工资表)|数据库(?:写入|更新|删除)|(?:写入|更新|删除).{0,12}(?:数据库|mysql)", re.I), "数据库工具目前仅提供已接入调研批次的只读统计，暂不支持任意 SQL、其他业务表或写入操作。"),
)


def route(message):
    text = message.casefold()
    matches = [tool for tool, keywords in TOOLS.items() if any(word in text for word in keywords)]
    if REPORT_ACTION.search(text) and "office" not in matches:
        matches.append("office")
    if "knowledge" in matches and re.search(r"如何|怎么|怎样|知识库中", text):
        return ["knowledge"]
    return matches


def plan(message):
    tasks = {}
    unsupported = []
    deferred_charts = []
    unavailable_data = False
    for clause in filter(None, (part.strip() for part in TASK_SPLIT.split(message))):
        if re.match(r"(?:请)?(?:不要|不用|无需|不需要|不必)(?!只)", clause):
            continue
        reason = next((reason for pattern, reason in UNSUPPORTED if pattern.search(clause)), None)
        data_request = re.search(r"查询|统计|分析|对比|执行|运行", clause) and re.search(r"销量|销售额|收入|数据|表|sql", clause, re.I)
        if (not reason and data_request and not re.search(r"小红书|抖音|自媒体|知识库|内部文档", clause)
                and re.search(r"今日|今天|本月|上月|本周|近[一二三四五六七八九十\d]+[天年月周]|订单|用户表|工资|员工", clause)):
            reason = "当前数据库工具仅支持项目中已接入的调研批次，尚无所请求的数据口径。"
        if reason:
            unsupported.append({"status": "unsupported", "detail": reason, "message": clause})
            unavailable_data = unavailable_data or bool(data_request)
            continue
        tools = route(clause)
        if "research" in tools and "database" in tools and re.search(r"mysql|数据库|数据表", clause, re.I) and not re.search(r"(?:开展|进行|做|查看).{0,6}竞品(?:分析|调研)", clause):
            tools.remove("research")
        chart_only = "database" in tools and CHART_ACTION.search(clause) and not DATABASE_SOURCE.search(clause)
        if chart_only:
            tools.remove("database")
            deferred_charts.append(clause)
        if not tools and not chart_only and re.match(r"(?:请|帮我|还要|并)?\s*(?:发送|翻译|朗读|总结|制作|抓取|查询|导出|预测|计算|打开)", clause):
            unsupported.append({"status": "unsupported", "message": clause, "detail": "当前办公工具暂不支持这部分请求。"})
            unavailable_data = unavailable_data or bool(data_request)
        for tool in tools:
            tasks.setdefault(tool, []).append(clause)

    if deferred_charts:
        if (tasks.keys() & {"social", "knowledge", "research", "learning"} or unavailable_data) and "database" not in tasks:
            unsupported.extend({"status": "unsupported", "message": clause, "detail": "目前仅支持为已接入的 MySQL 调研批次生成对话图表。"} for clause in deferred_charts)
        else:
            tasks.setdefault("database", []).extend(deferred_charts)
    if "office" in tasks:
        refers_to_other_result = bool(tasks.keys() & {"social", "knowledge"}) or (
            bool(unsupported or "learning" in tasks) and any(REPORT_REFERENCE.search(clause) for clause in tasks["office"])
        )
        if "database" in tasks or ("research" in tasks and not refers_to_other_result):
            tasks["office"] = tasks.pop("office")
        elif unavailable_data or refers_to_other_result:
            unsupported.append({"status": "unsupported", "message": "，".join(tasks.pop("office")),
                                "detail": "报告生成目前支持已接入的调研批次，暂不支持把这项结果直接转换为报告。"})
    return [(tool, "，".join(parts)) for tool, parts in tasks.items()], unsupported


def run_tasks(message, params, tool, execute, on_step=None):
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message 必须是非空文本")
    if not isinstance(params, dict):
        raise ValueError("params 必须是 JSON 对象")
    tasks, unsupported = ([(tool, message)], []) if tool else plan(message)
    count = len(tasks) + len(unsupported)
    if not count:
        if re.fullmatch(r"\s*(?:请|帮我)?\s*(?:你好|您好|在吗|帮帮我|看看|分析一下|做个分析|查一下|查一查|下一步怎么办)[。！？!?\s]*", message):
            return {"status": "needs_clarification", "detail": "你希望处理什么内容，或拿到什么结果？"}
        return {"status": "unsupported", "detail": "这项需求暂不在当前办公工具的支持范围内。"}
    if count == 1 and unsupported:
        return unsupported[0]

    names = {name for name, _ in tasks}
    report_source = next((name for name in ("database", "research") if name in names), None) if "office" in names else None
    results = []
    batch_payload = None
    for name, clause in tasks:
        tool_params = dict(params)
        if not tool and name in ("database", "office"):
            tool_params.setdefault("batch_id", DEFAULT_BATCH)
        if report_source and name == "office" and batch_payload is None:
            result = {"tool": name, "status": "skipped", "detail": "未取得可用于报告的上游结果，报告步骤已跳过。"}
        else:
            if report_source and name == "office":
                tool_params.pop("archived_snapshot", None)
                tool_params["payload"] = batch_payload
            try:
                result = execute(clause, tool_params, name, name == report_source)
            except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                if count == 1:
                    raise
                detail = str(exc) if isinstance(exc, ValueError) else "工具暂不可用，请检查相关本机服务。"
                result = {"tool": name, "status": "failed", "detail": detail}
        payload = result.pop("_batch_payload", None)
        if name == report_source:
            batch_payload = payload
        if count == 1:
            return result
        result["message"] = clause
        results.append(result)
        if on_step:
            on_step(result)
    for result in unsupported:
        results.append(result)
        if on_step:
            on_step(result)
    completed = sum(step["status"] == "completed" for step in results)
    status = "completed" if completed == count else "partial" if completed else "incomplete"
    return {"status": status, "steps": results}


def dispatch(message, params=None, tool=None):
    return run_tasks(message, {} if params is None else params, tool, run_tool)


def run_tool(message, params, tool, include_payload=False):
    if tool == "knowledge":
        result = answer(params.get("question", message), SEED_DOCS)
        for item in result["evidence"]:
            item["source"] = Path(item["source"]).relative_to(ROOT).as_posix()
    elif tool == "social":
        requested = params.get("platform") or ("xiaohongshu" if "小红书" in message else "douyin" if "抖音" in message else "bluesky")
        if requested not in ("bluesky", "xiaohongshu", "douyin"):
            raise ValueError("当前平台未注册")
        source = SOCIAL_SNAPSHOT if requested == "bluesky" else ROOT / "自媒体分析" / "授权数据" / (requested + ".json")
        if not source.is_file():
            return {"status": "needs_input", "tool": tool, "detail": "请导入所选平台的授权观测数据"}
        metric = params.get("metric", "likes")
        if metric not in COUNTS:
            raise ValueError("互动指标不受支持")
        snapshot = json.loads(source.read_text(encoding="utf-8"))
        if requested != "bluesky" and (snapshot.get("import_provenance", {}).get("platform") != requested
                or any(n["platform"] != requested or n["source_kind"] != "authorized_export" for n in snapshot["observations"])):
            raise ValueError("授权快照来源与所选平台不符")
        result = {"source": str(source.relative_to(ROOT)), "observations": len(snapshot["observations"]),
                  "analysis": analyse(snapshot["observations"], metric), "limitations": snapshot["limitations"]}
    elif tool == "learning":
        mode = params.get("mode") or ("interview" if "面试" in message else "review")
        if mode == "interview":
            result = interview(params.get("topic", "rag"), params.get("answer"))
        elif mode == "review":
            fields = ("topic", "learned", "gap", "action")
            if not all(params.get(key) for key in fields):
                return {"status": "needs_input", "tool": tool, "required": list(fields)}
            store = ROOT / "学习面试" / "reviews.sqlite3"
            result = review(store, *(params[key] for key in fields))
        else:
            raise ValueError("未知学习模式")
    elif tool == "research":
        if params.get("dataset") == "humanoid_snapshot" or "人形机器人" in message or "已有竞品" in message:
            result = {"as_of_date": ARCHIVED_REPORT["report"]["as_of_date"], "report": ARCHIVED_REPORT["report"]}
        else:
            return {"status": "unsupported", "tool": tool, "detail": "当前支持查看已归档的人形机器人竞品调研，暂不支持对其他对象发起新调研。"}
    elif tool in ("office", "database"):
        batch = params.get("batch_id")
        if tool == "database":
            if not isinstance(batch, str) or not BATCH_PATTERN.fullmatch(batch):
                return {"status": "needs_input", "tool": tool, "required": ["batch_id"]}
            result = {"batch_id": batch, "statistics": statistics("ai-mysql", batch)}
            if not result["statistics"]["total"]:
                return {"status": "no_evidence", "tool": tool, "detail": "没有该批次"}
        else:
            base = os.environ.get("OFFICE_REPORT_URL")
            if not base:
                return {"status": "needs_configuration", "tool": tool, "detail": "设置 OFFICE_REPORT_URL 并启动既有报告服务"}
            payload = params.get("payload")
            if payload is None and isinstance(batch, str) and BATCH_PATTERN.fullmatch(batch):
                payload = read_report("ai-mysql", batch)
            if payload is None:
                return {"status": "needs_input", "tool": tool, "required": ["payload 或 batch_id"]}
            result = submit_report(base, payload, token=os.environ.get("REPORT_API_TOKEN"))
    else:
        raise ValueError("未知工具")
    response = {"status": "completed", "tool": tool, "result": result}
    if include_payload:
        response["_batch_payload"] = ARCHIVED_REPORT if tool == "research" else read_report("ai-mysql", result["batch_id"])
    return response


SCHEMA = {"openapi": "3.0.3", "info": {"title": "统一办公助手", "version": "1.0"},
          "servers": [{"url": "http://host.docker.internal:8770"}],
          "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}},
          "paths": {"/run": {"post": {"operationId": "office_assistant",
                                     "summary": "调度办公、调研、知识库、自媒体、数据库和学习任务",
                                     "security": [{"bearer": []}],
                                     "requestBody": {"required": True, "content": {"application/json": {"schema": {
                                         "type": "object", "required": ["message"], "properties": {
                                             "message": {"type": "string"}, "tool": {"type": "string", "enum": list(TOOLS)},
                                             "params": {"type": "object", "additionalProperties": True},
                                         }}}}},
                                     "responses": {"200": {"description": "执行结果", "content": {"application/json": {"schema": {"type": "object"}}}}}}}}}


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_json(200, SCHEMA) if self.path == "/openapi.json" else self.send_json(404, {"status": "not_found"})

    def do_POST(self):
        if self.path != "/run":
            self.send_json(404, {"status": "not_found"})
            return
        supplied = self.headers.get("Authorization", "")
        if not hmac.compare_digest(supplied.encode("utf-8"), self.server.authorization):
            self.send_json(401, {"status": "unauthorized"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2 * 1024 * 1024:
                raise ValueError("请求长度无效")
            request = json.loads(self.rfile.read(length))
            self.send_json(200, dispatch(**request))
        except (ValueError, KeyError, TypeError) as exc:
            self.send_json(400, {"status": "invalid_input", "detail": str(exc)})
        except (URLError, RuntimeError, OSError):
            self.send_json(502, {"status": "tool_unavailable"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message", nargs="?")
    parser.add_argument("--params", type=Path)
    parser.add_argument("--tool", choices=TOOLS)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    if args.serve:
        token = os.environ.get("OFFICE_ASSISTANT_TOKEN")
        if not token:
            parser.error("启动 HTTP 服务前请设置 OFFICE_ASSISTANT_TOKEN")
        with ThreadingHTTPServer(("127.0.0.1", 8770), Handler) as server:
            server.authorization = f"Bearer {token}".encode()
            server.serve_forever()
    else:
        params = json.loads(args.params.read_text(encoding="utf-8-sig")) if args.params else None
        print(json.dumps(dispatch(args.message, params, args.tool), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
