"""本地 HTTP 集成测试，使用临时端口和独立输出目录。"""

from __future__ import annotations

import copy
import hashlib
import http.client
import io
import json
import os
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
SAMPLE = HERE / "示例请求.json"
MEDIA_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".png": "image/png",
}


def original_files() -> dict[str, str]:
    paths = list(PROJECT.glob("人形机器人竞品调研_*.md"))
    for directory in ("Python办公自动化", "Dify准备资料"):
        paths.extend(path for path in (PROJECT / directory).rglob("*") if path.is_file())
    return {
        path.relative_to(PROJECT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths
    }


@contextmanager
def running_service(token: str | None = None):
    with tempfile.TemporaryDirectory(prefix="report-api-test-") as temporary:
        temporary_path = Path(temporary)
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        if token is None:
            environment.pop("REPORT_API_TOKEN", None)
        else:
            environment["REPORT_API_TOKEN"] = token
        with (temporary_path / "server.log").open("w+", encoding="utf-8") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(HERE / "server.py"),
                    "--port",
                    "0",
                    "--output-dir",
                    str(temporary_path / "artifacts"),
                ],
                cwd=HERE,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=log,
                encoding="utf-8",
            )
            assert process.stdout is not None
            startup: queue.Queue[str] = queue.Queue()
            reader = threading.Thread(
                target=lambda: startup.put(process.stdout.readline()),
                daemon=True,
            )
            reader.start()
            try:
                try:
                    line = startup.get(timeout=20)
                    address = urlsplit(json.loads(line)["base_url"])
                except (queue.Empty, ValueError, KeyError) as error:
                    log.seek(0)
                    raise RuntimeError(f"本地服务启动失败。\n{log.read()}") from error
                if address.scheme != "http" or address.hostname != "127.0.0.1" or not address.port:
                    raise RuntimeError(f"服务未在预期的本机地址监听：{address.geturl()}")
                yield address
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=10)
                reader.join(timeout=5)
                process.stdout.close()


def json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def exchange(address, method, path, body=None, headers=None):
    client = http.client.HTTPConnection(address.hostname, address.port, timeout=90)
    try:
        client.request(method, path, body, headers or {})
        reply = client.getresponse()
        return reply.status, reply.headers, reply.read()
    finally:
        client.close()


class ReportApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = json.loads(SAMPLE.read_text(encoding="utf-8-sig"))
        cls.before = original_files()
        if not cls.before:
            raise RuntimeError("未找到可用于比较哈希的原有成果")
        cls.addClassCleanup(cls.check_originals)
        cls.address = cls.enterClassContext(running_service())

    @classmethod
    def check_originals(cls):
        if original_files() != cls.before:
            raise AssertionError("集成测试期间原有成果列表或内容发生变化")

    def post(self, payload, expected=201):
        status, headers, data = exchange(
            self.address,
            "POST",
            "/v1/reports",
            json_bytes(payload),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, expected, data.decode("utf-8", errors="replace"))
        self.assertEqual(headers.get_content_type(), "application/json")
        result = json.loads(data)
        self.assertIsInstance(result, dict)
        return result

    def test_zip_response_contains_requested_report_files(self):
        status, headers, data = exchange(
            self.address, "POST", "/v1/reports", json_bytes(self.sample),
            {"Content-Type": "application/json", "Accept": "application/zip"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(headers.get_content_type(), "application/zip")
        self.assertIn('filename="research-report.zip"', headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(sorted(Path(name).suffix for name in bundle.namelist()),
                             [".docx", ".png", ".png", ".xlsx"])
            for name in bundle.namelist():
                if name.endswith(".png"):
                    self.assert_png(bundle.read(name))
                else:
                    self.assert_office_file(bundle.read(name), Path(name).suffix)

    def assert_office_file(self, data: bytes, extension: str):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            ElementTree.fromstring(archive.read("[Content_Types].xml"))
            main_part = "xl/workbook.xml" if extension == ".xlsx" else "word/document.xml"
            ElementTree.fromstring(archive.read(main_part))
            if extension == ".docx":
                self.assertTrue(any(path.startswith("word/media/") for path in archive.namelist()))

    def assert_png(self, data: bytes):
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[12:16], b"IHDR")
        width, height = struct.unpack(">II", data[16:24])
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
        self.assertTrue(data.endswith(b"IEND\xaeB\x60\x82"))

    def download(self, artifact):
        status, headers, data = exchange(self.address, "GET", artifact["download_path"])
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), artifact["media_type"])
        self.assertEqual(int(headers["Content-Length"]), len(data))
        self.assertEqual(len(data), artifact["size_bytes"])
        self.assertIn("attachment", headers["Content-Disposition"].lower())
        return data

    def test_health(self):
        status, headers, data = exchange(self.address, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertIsInstance(json.loads(data), dict)

    def test_generate_download_and_isolate_repeated_requests(self):
        first = self.post(self.sample)
        self.assertEqual(first["status"], "completed")
        artifacts = first["artifacts"]
        extensions = [Path(item["filename"]).suffix.lower() for item in artifacts]
        self.assertCountEqual(extensions, [".xlsx", ".docx"] + [".png"] * len(self.sample["charts"]))
        self.assertIn(".png", extensions)
        self.assertEqual(len({item["file_id"] for item in artifacts}), len(artifacts))
        saved = {}
        for artifact, extension in zip(artifacts, extensions):
            path = urlsplit(artifact["download_path"])
            self.assertEqual(path.netloc, "")
            self.assertTrue(path.path.startswith("/"))
            self.assertTrue(artifact["kind"])
            self.assertEqual(artifact["media_type"], MEDIA_TYPES[extension])
            data = self.download(artifact)
            saved[artifact["download_path"]] = hashlib.sha256(data).digest()
            if extension == ".png":
                self.assert_png(data)
            else:
                self.assert_office_file(data, extension)

        second = self.post(self.sample)
        self.assertEqual(second["status"], "completed")
        self.assertNotEqual(first["job_id"], second["job_id"])
        self.assertTrue(set(saved).isdisjoint(item["download_path"] for item in second["artifacts"]))
        for artifact in artifacts:
            self.assertEqual(hashlib.sha256(self.download(artifact)).digest(), saved[artifact["download_path"]])
        self.assert_office_file(
            self.download(next(item for item in second["artifacts"] if item["filename"].endswith(".xlsx"))),
            ".xlsx",
        )
        directory = artifacts[0]["download_path"].rsplit("/", 1)[0]
        status, _, _ = exchange(self.address, "GET", f"{directory}/unknown-file")
        self.assertEqual(status, 404)

    def test_original_markdown_with_numeric_zero_and_unknown_value(self):
        from PIL import Image

        payload = copy.deepcopy(self.sample)
        payload.pop("report")
        source = next(PROJECT.glob("人形机器人竞品调研_*.md"))
        title, body = source.read_text(encoding="utf-8-sig").split("\n", 1)
        payload["report_markdown"] = f"{title}（接口测试）\n" + body.replace(
            "宇树占 **26.1%**", "宇树占 **0%**", 1
        )
        metrics = {item["id"]: item for item in payload["metrics"]}
        metrics["share_unitree"]["value"] = 0
        self.assertIsNone(metrics["share_tesla"]["value"])
        result = self.post(payload)
        artifacts = {item["file_id"]: item for item in result["artifacts"]}

        with zipfile.ZipFile(io.BytesIO(self.download(artifacts["excel"]))) as archive:
            worksheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet5.xml"))
            namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            for identifier, expected in (("share_unitree", "0"), ("share_tesla", None)):
                row = next(
                    index for index, metric in enumerate(payload["metrics"], 10)
                    if metric["id"] == identifier
                )
                cell = worksheet.find(f".//s:c[@r='E{row}']/s:v", namespace)
                self.assertEqual(cell.text if cell is not None else None, expected)

        with zipfile.ZipFile(io.BytesIO(self.download(artifacts["word"]))) as archive:
            self.assertIn("（接口测试）", archive.read("word/document.xml").decode("utf-8"))

        with Image.open(io.BytesIO(self.download(artifacts["chart-01"]))) as image:
            points = json.loads(image.info["Data"])
            self.assertEqual(points["宇树科技"]["value"], "0")
            self.assertNotIn("特斯拉 Optimus", points)

    def test_invalid_json(self):
        status, headers, data = exchange(
            self.address,
            "POST",
            "/v1/reports",
            b'{"report":',
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertIsInstance(json.loads(data), dict)

    def test_unknown_metric_source(self):
        invalid = copy.deepcopy(self.sample)
        invalid["metrics"][0]["source"] = "unknown_source_for_local_test"
        self.post(invalid, expected=422)

    def test_rejects_chart_with_different_periods(self):
        invalid = copy.deepcopy(self.sample)
        series = invalid["charts"][0]["series"]
        changed = next(metric for metric in invalid["metrics"] if metric["id"] == series[0]["metric_id"])
        changed["period"] = "测试中刻意设置的不一致期间"
        self.post(invalid, expected=422)

    def test_declared_body_larger_than_two_mib_is_rejected(self):
        client = http.client.HTTPConnection(self.address.hostname, self.address.port, timeout=10)
        try:
            client.putrequest("POST", "/v1/reports")
            client.putheader("Content-Type", "application/json")
            client.putheader("Content-Length", str(2 * 1024 * 1024 + 1))
            client.endheaders()
            reply = client.getresponse()
            self.assertEqual(reply.status, 413)
            self.assertIsInstance(json.loads(reply.read()), dict)
        finally:
            client.close()

    def test_not_found(self):
        status, _, data = exchange(self.address, "GET", "/v1/reports/does-not-exist")
        self.assertEqual(status, 404)
        self.assertIsInstance(json.loads(data), dict)

    def test_configured_token_protects_health_endpoint(self):
        token = "integration-test-only"
        with running_service(token) as address:
            status, _, _ = exchange(address, "GET", "/health")
            self.assertEqual(status, 401)
            status, _, _ = exchange(
                address, "GET", "/health", headers={"Authorization": f"Bearer {token}"}
            )
            self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
