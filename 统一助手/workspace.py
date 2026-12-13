"""Loopback-only browser workspace for the existing office tools."""

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import secrets
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote, urlsplit

import assistant
from assistant import ARCHIVED_REPORT, DEFAULT_BATCH, ROOT, SEED_DOCS
from notes import COUNTS, analyse, deduplicate
from platform_import import platform_import
from research_bridge import json_text, read_report
from report_session import HERE as DIFY_DIR

import sys
sys.path.insert(0, str(ROOT / "Python办公自动化API"))
from server import ReportServer, renderer


ASSETS = Path(__file__).with_name("web")
UI_FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
            "/echarts.min.js": ("vendor/echarts.min.js", "text/javascript")}
SAFE_ID = re.compile(r"[0-9a-f]{32}")
DIFY = {
    "workspace": "http://localhost/app/3cf318b2-5496-4992-b0bc-1cb2174635e3/workflow",
    "reports": "http://localhost/app/4e2f3ec2-f3ee-4fe5-bf18-2080424a0c50/workflow",
    "knowledge": "http://localhost/datasets/5c6ab91c-f58f-4df9-a9fd-a3a05a072c26/documents",
}


class Workspace:
    def __init__(self, directory):
        self.directory = directory
        self.documents = directory / "documents"
        self.imports = directory / "imports"
        self.reports = directory / "reports"
        for folder in (self.documents, self.imports, self.reports):
            folder.mkdir(parents=True, exist_ok=True)

    def manifests(self):
        jobs = {}
        for base in (DIFY_DIR / "generated", self.reports):
            for folder in base.iterdir() if base.is_dir() else ():
                path = folder / "manifest.json"
                if not SAFE_ID.fullmatch(folder.name) or not path.is_file():
                    continue
                with path.open(encoding="utf-8") as stream:
                    manifest = json.load(stream)
                if manifest.get("job_id") == folder.name:
                    jobs[folder.name] = (folder, manifest, path.stat().st_mtime)
        return sorted(jobs.values(), key=lambda record: record[2], reverse=True)

    def files(self):
        return [{"job_id": manifest["job_id"], "created": created, "artifacts": [
            dict(item, url=f"/api/files/{manifest['job_id']}/{item['file_id']}")
            for item in manifest["artifacts"] if (folder / item["filename"]).is_file()
        ]} for folder, manifest, created in self.manifests()]

    def catalog(self):
        return [{"name": p.name, "source": p.relative_to(ROOT).as_posix(), "kind": "project"}
                for p in SEED_DOCS] + [
            {"name": p.name.split("-", 1)[-1], "source": p.name, "kind": "local"}
            for p in sorted(self.documents.iterdir()) if p.is_file() and p.suffix.lower() in (".md", ".txt")]

    def chart(self):
        try:
            payload = read_report("ai-mysql", DEFAULT_BATCH)
            origin = "MySQL · ai_office"
        except (RuntimeError, OSError, ValueError):
            payload = ARCHIVED_REPORT
            origin = "项目已归档调研 · 数据库当前不可用"
        return next(iter(self.charts(payload, origin)), None)

    @staticmethod
    def charts(payload, origin):
        metrics = {metric["id"]: metric for metric in payload["metrics"]}
        return [{"title": config["title"], "subtitle": config.get("subtitle"), "note": config.get("note"),
                 "origin": origin, "sources": payload["report"]["sources"],
                 "points": [dict(metrics[point["metric_id"]], label=point["label"]) for point in config["series"]]}
                for config in payload["charts"]]

    def run(self, request, progress=None, on_step=None):
        if not isinstance(request, dict):
            raise ValueError("请求必须是 JSON 对象")
        params = request.get("params")
        return assistant.run_tasks(
            request.get("message", ""), {} if params is None else params, request.get("tool"),
            lambda message, params, tool, include_payload: self.run_tool(message, params, tool, include_payload, progress),
            on_step,
        )

    def run_tool(self, message, params, tool, include_payload, progress):
        if progress:
            progress(tool)
        if tool in ("database", "office"):
            params.setdefault("batch_id", DEFAULT_BATCH)
            if tool == "office" and params.pop("archived_snapshot", False):
                params["payload"] = ARCHIVED_REPORT
        elif tool == "knowledge":
            uploads = [p for p in self.documents.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".txt")]
            result = assistant.answer(params.get("question", message), [*SEED_DOCS, *uploads])
            for item in result["evidence"]:
                path = Path(item["source"])
                item["source"] = path.name.split("-", 1)[-1] if path in uploads else path.relative_to(ROOT).as_posix()
            return {"status": result["status"], "tool": tool, "result": result}
        elif tool == "social":
            selected = params.get("platform") or ("xiaohongshu" if "小红书" in message else "douyin" if "抖音" in message else "bluesky")
            if selected in ("xiaohongshu", "douyin"):
                saved = sorted(self.imports.glob(f"{selected}-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
                if saved:
                    snapshot = json.loads(saved[0].read_text(encoding="utf-8"))
                    metric = params.get("metric", "likes")
                    if metric not in COUNTS:
                        raise ValueError("互动指标无效")
                    return {"status": "completed", "tool": tool, "result": {
                        "observations": len(snapshot["observations"]), "source": snapshot["import_provenance"]["file"],
                        "analysis": analyse(snapshot["observations"], metric),
                        "provenance": snapshot["import_provenance"]}}

        result = assistant.run_tool(message, params, tool, include_payload=include_payload or tool == "database")
        if result["status"] != "completed":
            return result
        if tool == "database":
            if progress:
                progress("charts")
            result["result"]["charts"] = self.charts(result["_batch_payload"], "MySQL · ai_office")
        elif tool == "learning" and "question" in result["result"]:
            result["result"]["topic"] = params.get("topic", "rag")
        elif tool == "office":
            job = result["result"]
            for item in job["artifacts"]:
                item["url"] = f"/api/files/{job['job_id']}/{item['file_id']}"
        return result

    def document(self, filename, data):
        if Path(filename).suffix.lower() not in (".txt", ".md") or len(data) > 512 * 1024:
            raise ValueError("仅支持不超过 512 KiB 的 UTF-8 TXT 或 Markdown")
        name = hashlib.sha256(data).hexdigest()[:20] + "-" + filename
        if not data.decode("utf-8-sig").strip() or b"\0" in data:
            raise ValueError("文档必须包含可检索文本")
        path = self.documents / name
        try:
            with path.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            pass
        return {"name": filename, "source": name}

    def import_data(self, filename, data, mapping):
        if not isinstance(mapping, dict):
            raise ValueError("列映射必须为 JSON 对象")
        if Path(filename).suffix.lower() not in (".csv", ".xlsx"):
            raise ValueError("仅支持 CSV 或 XLSX")
        with TemporaryDirectory(dir=self.imports) as folder:
            source = Path(folder) / filename
            source.write_bytes(data)
            records, provenance = platform_import(source, mapping)
        records = deduplicate(records)
        if not records:
            raise ValueError("文件没有可分析的观测记录")
        platform = provenance["platform"]
        analysis = analyse(records, "likes")
        # Different mapping choices for the same export produce distinct, traceable snapshots.
        digest = hashlib.sha256(json_text([provenance, mapping]).encode("utf-8")).hexdigest()
        path = self.imports / f"{platform}-{digest}.json"
        record = {"observations": records, "import_provenance": provenance}
        with TemporaryDirectory(dir=self.imports) as folder:
            staging = Path(folder) / "snapshot.json"
            staging.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            try:
                staging.rename(path)
            except FileExistsError:
                pass
        return {"platform": platform, "observations": len(records), "analysis": analysis, "provenance": provenance}


class Handler(assistant.Handler):
    def send_content(self, status, data, mime, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if filename:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, payload):
        self.send_content(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def trusted(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        return self.headers.get("Host") in hosts and self.headers.get("Origin") in {None, *(f"http://{h}" for h in hosts)}

    def do_GET(self):
        if not self.trusted():
            return self.send_json(403, {"detail": "只接受本机工作台请求"})
        path = urlsplit(self.path).path
        ws = self.server.workspace
        try:
            if path in UI_FILES:
                name, mime = UI_FILES[path]
                return self.send_content(200, (ASSETS / name).read_bytes(), mime + "; charset=utf-8")
            if path == "/api/overview":
                return self.send_json(200, {"chart": ws.chart(), "files": ws.files(), "documents": ws.catalog(),
                                           "snapshot": len(json.loads(assistant.SOCIAL_SNAPSHOT.read_text(encoding="utf-8"))["observations"]),
                                           "dify": DIFY})
            if path == "/api/documents":
                return self.send_json(200, ws.catalog())
            if path == "/api/files":
                return self.send_json(200, ws.files())
            match = re.fullmatch(r"/api/files/([0-9a-f]{32})/([a-z0-9-]+)", path)
            if match:
                job_id, file_id = match.groups()
                for folder, manifest, _ in ws.manifests():
                    if manifest["job_id"] == job_id:
                        for item in manifest["artifacts"]:
                            if item["file_id"] == file_id and Path(item["filename"]).name == item["filename"]:
                                return self.send_content(200, (folder / item["filename"]).read_bytes(),
                                                         item["media_type"], item["filename"])
        except OSError:
            return self.send_json(503, {"detail": "成果文件目前不可读取"})
        self.send_json(404, {"detail": "资源不存在"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/chat", "/api/documents", "/api/import"):
            return self.send_json(404, {"detail": "资源不存在"})
        if not self.trusted() or self.headers.get_content_type() != "application/json":
            return self.send_json(403, {"detail": "需要同源 JSON 请求"})
        ws = self.server.workspace
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (14 if path == "/api/import" else 2) * 1024 * 1024:
                return self.send_json(413, {"detail": "请求超出大小限制"})
            request = json.loads(self.rfile.read(size))
            if path == "/api/chat":
                if self.headers.get("Accept") == "application/x-ndjson":
                    return self.stream_chat(ws, request)
                return self.send_json(200, ws.run(request))
            filename = request["filename"]
            if not isinstance(filename, str) or not re.fullmatch(r"[^/\\:\x00-\x1f]{1,110}", filename):
                raise ValueError("文件名无效")
            content = base64.b64decode(request["content"], validate=True)
            if path == "/api/documents":
                return self.send_json(201, ws.document(filename, content))
            if request.get("authorized") is not True:
                raise ValueError("需确认有权导入该数据")
            return self.send_json(201, ws.import_data(filename, content, request["mapping"]))
        except (ValueError, KeyError, TypeError, binascii.Error) as exc:
            return self.send_json(400, {"detail": str(exc)})
        except (RuntimeError, OSError):
            return self.send_json(502, {"detail": "工具暂不可用。请确认本机 Docker 或相关数据服务正在运行。"})

    def stream_chat(self, workspace, request):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def emit(event):
            self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            self.wfile.flush()

        try:
            try:
                result = workspace.run(request, lambda stage: emit({"stage": stage}),
                                       lambda step: emit({"step": step}))
            except (ValueError, KeyError, TypeError) as exc:
                emit({"error": str(exc)})
            except ConnectionError:
                return
            except (RuntimeError, OSError):
                emit({"error": "工具暂不可用。请确认本机 Docker 或相关数据服务正在运行。"})
            else:
                emit({"response": result})
        except ConnectionError:
            pass


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=8780)
    cli.add_argument("--data-dir", type=Path, default=Path(__file__).with_name("workspace_data"))
    args = cli.parse_args()
    workspace = Workspace(args.data_dir.resolve())
    token = secrets.token_urlsafe(32)
    with ReportServer(("127.0.0.1", 0), workspace.reports, renderer.choose_font(None), token) as report:
        os.environ["OFFICE_REPORT_URL"] = f"http://127.0.0.1:{report.server_port}"
        os.environ["REPORT_API_TOKEN"] = token
        Thread(target=report.serve_forever, daemon=True).start()
        try:
            with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as web:
                web.workspace = workspace
                print(f"http://127.0.0.1:{web.server_port}", flush=True)
                web.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            report.shutdown()


if __name__ == "__main__":
    main()
