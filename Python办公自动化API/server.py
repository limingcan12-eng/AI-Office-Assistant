"""本地竞品调研报告生成服务。"""

from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import logging
import os
import re
import shutil
import sys
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from threading import BoundedSemaphore
from urllib.parse import quote, urlsplit
from uuid import uuid4
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent / "Python办公自动化"
# Import the existing renderer without writing bytecode into its directory.
sys.dont_write_bytecode = True
sys.path.insert(0, str(ORIGINAL))
import generate_report as renderer

LIMIT = 2 * 1024 * 1024
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")
DOWNLOAD = re.compile(r"/v1/reports/([a-f0-9]{32})/files/(excel|word|chart-\d{2})")
TITLES = (
    "产品基本信息", "核心功能对比表", "技术能力对比", "商业模式与定价",
    "用户评价与痛点", "产品竞争优势与不足", "市场机会分析", "产品优化建议", "参考资料与来源",
)
TABLE_WIDTHS = {1: 3, 2: 4, 4: 3, 5: 3, 6: 3, 7: 3}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


def invalid(message):
    return ApiError(422, "invalid_data", message)


def object_value(value, label):
    if not isinstance(value, dict):
        raise invalid(f"{label} 应为对象")
    return value


def text(value, label, limit=3000, *, optional=False):
    if not isinstance(value, str) or (not optional and not value.strip()) or len(value) > limit:
        raise invalid(f"{label} 应为{'可空' if optional else '非空'}文本，最多 {limit} 字符")
    if any(not (ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF and ord(c) not in (0xFFFE, 0xFFFF))
           and c not in "\t\r\n" for c in value):
        raise invalid(f"{label} 含文档不支持的字符")
    return value.strip()


def one_line(value, label, limit=3000, *, optional=False):
    return " ".join(text(value, label, limit, optional=optional).split())


def array(value, label, low, high):
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise invalid(f"{label} 应为包含 {low} 至 {high} 项的数组")
    return value


def check_url(url, label):
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username
                 and not parsed.password and not any(char.isspace() for char in url))
    except ValueError:
        valid = False
    if not valid:
        raise invalid(f"{label} 应为有效的 HTTP 或 HTTPS 来源链接")


def structured_markdown(report):
    report = object_value(report, "report")
    title = one_line(report.get("title"), "report.title", 120)
    as_of = one_line(report.get("as_of_date"), "report.as_of_date", 10)
    try:
        if date.fromisoformat(as_of).isoformat() != as_of:
            raise ValueError
    except ValueError as exc:
        raise invalid("report.as_of_date 应为 YYYY-MM-DD") from exc
    summary = one_line(report.get("summary"), "report.summary")
    sources = object_value(report.get("sources"), "report.sources")
    if not 1 <= len(sources) <= 100:
        raise invalid("report.sources 应包含 1 至 100 个来源")
    for key, url in sources.items():
        if not KEY.fullmatch(key):
            raise invalid(f"无效的来源编号 {key!r}")
        check_url(text(url, f"report.sources.{key}", 1800), key)

    sections = array(report.get("sections"), "report.sections", 9, 9)
    lines = [f"# {title}", "", f"**资料截至 {as_of}。**", "", summary, ""]
    for number, (title, section) in enumerate(zip(TITLES, sections), 1):
        section = object_value(section, f"第 {number} 节")
        if type(section.get("number")) is not int or section["number"] != number:
            raise invalid("report.sections 应按 number 从 1 到 9 排列")
        lines += [f"## {number}. {title}", ""]
        for block in array(section.get("blocks"), f"第 {number} 节 blocks", 1, 30):
            block = object_value(block, "报告块")
            kind = block.get("type")
            if kind == "table":
                headers = array(block.get("headers"), "表头", 2, 8)
                row_count = len(headers)
                rows = array(block.get("rows"), "表格行", 1, 60)
                values = [headers, ["---"] * row_count]
                values.extend(array(row, "表格行", row_count, row_count) for row in rows)
                for row in values:
                    cells = [one_line(cell, "表格单元格", 1200, optional=True).replace("|", r"\|") for cell in row]
                    lines.append("| " + " | ".join(cells) + " |")
            elif kind in ("paragraph", "bullet"):
                content = one_line(block.get("text"), "报告块文本")
                if kind == "paragraph" and (content.startswith(("#", "|", "- "))
                                             or renderer.SOURCE_DEF.fullmatch(content)):
                    raise invalid("paragraph 开头应为正文文本，结构请使用对应的报告块")
                lines.append(("- " if kind == "bullet" else "") + content)
            else:
                raise invalid("报告块 type 只支持 paragraph、bullet、table")
            lines.append("")
    lines.extend(f"[{key}]: {url.strip()}" for key, url in sources.items())
    return "\n".join(lines) + "\n"


def load_report(payload, directory):
    structured = "report" in payload
    if structured == ("report_markdown" in payload):
        raise invalid("请只提交 report 或 report_markdown 其中一个")
    markdown = structured_markdown(payload["report"]) if structured else text(
        payload["report_markdown"], "report_markdown", 150_000
    )
    source_path = directory / "request.md"
    source_path.write_text(markdown, encoding="utf-8")
    try:
        report = renderer.read_report(source_path)
        if len(report.sources) > 100:
            raise invalid("来源最多 100 项")
        for key, url in report.sources.items():
            check_url(url, key)
        for number, section in report.sections.items():
            tables = [value for kind, value in renderer.blocks(section.lines) if kind == "table"]
            width = TABLE_WIDTHS.get(number)
            if width is not None and (not tables or any(len(table.headers) != width for table in tables)):
                raise invalid(f"第 {number} 节至少需要一张 {width} 列对比表")
            if any(len(table.headers) > 8 or len(table.rows) > 60
                   or any(len(cell) > 1200 for row in [table.headers, *table.rows] for cell in row)
                   for table in tables):
                raise invalid(f"第 {number} 节的表格超出行列或单元格长度限制")
    except ValueError as exc:
        raise invalid(str(exc)) from exc
    return report


def parse_metrics(payload, report):
    result = {}
    for item in array(payload.get("metrics"), "metrics", 2, 100):
        item = object_value(item, "metrics 项")
        identifier = one_line(item.get("id"), "指标 id", 40)
        fields = {name: one_line(item.get(name), f"指标 {identifier}.{name}", limit)
                  for name, limit in (("company", 60), ("name", 100), ("period", 60),
                                      ("unit", 14), ("status", 40), ("scope", 150), ("source", 40))}
        if not KEY.fullmatch(identifier) or identifier in result:
            raise invalid(f"指标编号无效或重复：{identifier}")
        if fields["source"] not in report.sources:
            raise invalid(f"指标 {identifier} 引用了不存在的来源")
        if "value" not in item:
            raise invalid(f"指标 {identifier} 缺少 value")
        value = item["value"]
        if value is not None:
            if type(value) not in (int, Decimal):
                raise invalid(f"指标 {identifier} 的 value 应为 JSON 数字或 null")
            value = Decimal(value)
            if (not value.is_finite() or abs(value) > 10**12 or value.as_tuple().exponent < -8
                    or (fields["unit"] == "%" and not 0 <= value <= 100)):
                raise invalid(f"指标 {identifier} 数值超出可输出范围")
        if (value is None) != (fields["status"] == "待验证"):
            raise invalid(f"指标 {identifier} 的 null 与待验证状态必须一致")
        result[identifier] = renderer.Metric(id=identifier, value=value, **fields)
    return result


def parse_charts(payload, report, metrics, font_path):
    def plot_text(value, label, size, limit, optional=False):
        content = one_line(value, label, 120, optional=optional)
        bold_path = font_path.with_name("msyhbd.ttc")
        face = bold_path if size in (33, 50) and font_path.name == "msyh.ttc" and bold_path.is_file() else font_path
        if renderer.ImageFont.truetype(str(face), size).getlength(content) > limit:
            raise invalid(f"{label} 过长，超出图表版面")
        return content

    charts = []
    for number, spec in enumerate(array(payload.get("charts"), "charts", 1, 8), 1):
        spec = object_value(spec, "charts 项")
        title = plot_text(spec.get("title"), "图表 title", 50, 1350)
        subtitle = plot_text(spec.get("subtitle", ""), "图表 subtitle", 29, 1350, True)
        note = plot_text(spec.get("note", ""), "图表 note", 26, 1350, True)
        items = []
        for entry in array(spec.get("series"), "图表 series", 2, 8):
            entry = object_value(entry, "series 项")
            metric_id = one_line(entry.get("metric_id"), "series.metric_id", 40)
            label = plot_text(entry.get("label"), "series.label", 33, 270)
            if metric_id not in metrics:
                raise invalid(f"图表引用了不存在的指标 {metric_id}")
            items.append((label, metrics[metric_id]))
        basis = items[0][1]
        if len({metric.id for _, metric in items}) != len(items) or len({label for label, _ in items}) != len(items):
            raise invalid(f"图表 {number} 的指标和显示标签必须各自唯一")
        keys = {(m.period, m.unit, m.status, m.scope, m.source) for _, m in items}
        if len(keys) != 1 or any(m.value is None or m.value < 0 for _, m in items):
            raise invalid(f"图表 {number} 要求至少两项非负实数，且期间、单位、状态、口径及来源一致")
        missing = array(spec.get("missing_metric_ids", []), "missing_metric_ids", 0, 8)
        for identifier in missing:
            item = metrics.get(one_line(identifier, "缺失指标编号", 40))
            if (item is None or item.value is not None or
                    (item.period, item.unit, item.source) != (basis.period, basis.unit, basis.source)):
                raise invalid("缺失指标必须是同来源、同期间及同单位的待验证项")
        if missing and not note:
            raise invalid("有缺失指标的图表须在 note 说明为何未入图")
        origin = plot_text(report.source_labels.get(basis.source, basis.source), "图表来源标题", 26, 1350)
        subtitle = subtitle or f"{basis.period}，{basis.unit}"
        charts.append(renderer.Chart(f"图{number:02d}.png", title, subtitle, items, origin, note))
    return charts


def decode_json(body):
    def distinct(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("重复的 JSON 键")
        return result

    def reject_constant(value):
        raise ValueError("JSON 不接受 " + value)

    try:
        return json.loads(body.decode("utf-8"), parse_float=Decimal, parse_constant=reject_constant,
                          object_pairs_hook=distinct)
    except (ValueError, ArithmeticError, RecursionError) as exc:
        raise ApiError(400, "invalid_json", "请求体应为有效的 UTF-8 JSON，且键名唯一") from exc


class ReportServer(ThreadingHTTPServer):
    def __init__(self, address, output, font, token):
        self.output = output
        self.font = font
        self.token = token.encode() if token else None
        self.render_slots = BoundedSemaphore(2)
        super().__init__(address, Handler)

    def generate(self, payload):
        payload = object_value(payload, "请求体")
        with TemporaryDirectory(prefix=".building-", dir=self.output) as temp:
            stage = Path(temp)
            report = load_report(payload, stage)
            metrics = parse_metrics(payload, report)
            charts = parse_charts(payload, report, metrics, self.font)
            job_id = uuid4().hex
            built = stage / "files"
            built.mkdir()
            files = [(chart.file, f"chart-{i:02d}", "chart", "image/png")
                     for i, chart in enumerate(charts, 1)]
            for chart in charts:
                renderer.render_chart(chart, built / chart.file, report, self.font)
            renderer.write_excel(report, list(metrics.values()), built / renderer.BOOK_NAME, self.font)
            renderer.write_word(report, charts, built, built / renderer.DOC_NAME)
            files[:0] = [(renderer.BOOK_NAME, "excel", "excel", XLSX),
                         (renderer.DOC_NAME, "word", "word", DOCX)]
            artifacts = [
                {"file_id": file_id, "kind": kind, "filename": name, "media_type": media_type,
                 "size_bytes": (built / name).stat().st_size,
                 "download_path": f"/v1/reports/{job_id}/files/{file_id}"}
                for name, file_id, kind, media_type in files
            ]
            result = {"status": "completed", "job_id": job_id, "artifacts": artifacts}
            (built / "manifest.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            built.rename(self.output / job_id)
        return result


class Handler(BaseHTTPRequestHandler):
    server_version = "ReportAPI"

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def json_response(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorize(self):
        token = self.server.token
        incoming = self.headers.get("Authorization", "").encode()
        if token is not None and not hmac.compare_digest(incoming, b"Bearer " + token):
            raise ApiError(401, "unauthorized", "需要有效的 Bearer Token")

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        try:
            self.authorize()
            path = self.path.partition("?")[0]
            if method == "GET" and path == "/health":
                return self.json_response(200, {"status": "ok"})
            if method == "POST" and path == "/v1/reports":
                return self.create_report()
            match = DOWNLOAD.fullmatch(path) if method == "GET" else None
            if match:
                return self.download(*match.groups())
            raise ApiError(404, "not_found", "接口或文件不存在")
        except ApiError as exc:
            self.json_response(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
        except (BrokenPipeError, ConnectionResetError):
            return
        except TimeoutError:
            self.json_response(408, {"error": {"code": "timeout", "message": "读取请求超时"}})
        except Exception:
            logging.exception("Report API operation failed")
            self.json_response(500, {"error": {"code": "internal_error", "message": "本地服务处理失败，请查看服务日志"}})

    def create_report(self):
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "unsupported_media_type", "请使用 application/json")
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,12}", lengths[0]):
            raise ApiError(400, "invalid_length", "请求需要单个有效的 Content-Length")
        length = int(lengths[0])
        if length > LIMIT:
            raise ApiError(413, "payload_too_large", "请求体最多 2 MiB")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ApiError(400, "truncated_body", "请求体不完整")
        payload = decode_json(raw)
        if not self.server.render_slots.acquire(blocking=False):
            raise ApiError(503, "busy", "本地已有两个生成任务，请稍后重试")
        try:
            result = self.server.generate(payload)
            if self.headers.get("Accept", "").strip().lower() == "application/zip":
                self.send_bundle(result)
                return
        finally:
            self.server.render_slots.release()
        self.json_response(201, result)

    def send_bundle(self, result):
        folder = self.server.output / result["job_id"]
        with TemporaryFile() as bundle:
            with ZipFile(bundle, "w") as archive:
                for artifact in result["artifacts"]:
                    filename = artifact["filename"]
                    archive.write(folder / filename, filename)
            length = bundle.tell()
            bundle.seek(0)
            self.send_response(201)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Disposition", 'attachment; filename="research-report.zip"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            shutil.copyfileobj(bundle, self.wfile)

    def download(self, job_id, file_id):
        folder = self.server.output / job_id
        try:
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            artifact = next(item for item in manifest["artifacts"] if item["file_id"] == file_id)
            path = (folder / artifact["filename"]).resolve()
            if path.parent != folder.resolve():
                raise FileNotFoundError
            file = path.open("rb")
        except (FileNotFoundError, StopIteration) as exc:
            raise ApiError(404, "not_found", "接口或文件不存在") from exc
        with file:
            self.send_response(200)
            self.send_header("Content-Type", artifact["media_type"])
            self.send_header("Content-Length", str(os.fstat(file.fileno()).st_size))
            safe = quote(artifact["filename"], safe="")
            self.send_header("Content-Disposition", f"attachment; filename=\"{file_id}{path.suffix}\"; filename*=UTF-8''{safe}")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            shutil.copyfileobj(file, self.wfile)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--host", default="127.0.0.1")
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--output-dir", type=Path, default=HERE / "generated")
    cli.add_argument("--font", type=Path, help="服务运行机的中文字体")
    args = cli.parse_args()
    token = os.environ.get("REPORT_API_TOKEN")
    try:
        ip = ipaddress.IPv4Address(args.host)
        private = any(ip in ipaddress.IPv4Network(network)
                      for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
        if not ip.is_loopback and not (private and token):
            cli.error("只支持回环地址，或配置了 REPORT_API_TOKEN 的指定 RFC1918 地址")
        if token and not re.fullmatch(r"[\x21-\x7e]{1,512}", token):
            cli.error("REPORT_API_TOKEN 必须为 1 至 512 个可打印 ASCII 字符，且不得含空格")
        output = args.output_dir.resolve()
        # Guard the original deliverables even when a custom output path is selected.
        if output.is_relative_to(ORIGINAL.resolve()):
            cli.error("输出目录不能位于原办公自动化目录中")
        output.mkdir(parents=True, exist_ok=True)
        font = renderer.choose_font(args.font)
        with ReportServer((args.host, args.port), output, font, token) as server:
            print(json.dumps({"base_url": f"http://{args.host}:{server.server_port}"}), flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, OverflowError) as exc:
        cli.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
