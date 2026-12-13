"""Integration checks against real MySQL and the original renderer.

Platform-format fixtures are marked simulated and live in a temporary workspace only.
"""

import base64
import http.client
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from openpyxl import load_workbook


HERE = Path(__file__).resolve().parent


class WorkspaceIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = cls.enterClassContext(tempfile.TemporaryDirectory(prefix="office-workspace-test-"))
        cls.process = subprocess.Popen([sys.executable, "-X", "utf8", "-B", str(HERE / "workspace.py"),
                                        "--port", "0", "--data-dir", temp],
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
        cls.addClassCleanup(cls.stop_server)
        cls.base = urlsplit(cls.process.stdout.readline().strip())
        if not cls.base.port:
            raise RuntimeError("工作台测试服务未启动")

    @classmethod
    def stop_server(cls):
        if cls.process.poll() is None:
            cls.process.terminate()
            cls.process.wait(timeout=10)
        cls.process.stdout.close()

    def request(self, path, payload=None, status=200, headers=None):
        connection = http.client.HTTPConnection(self.base.hostname, self.base.port, timeout=30)
        try:
            headers = {"Content-Type": "application/json", **(headers or {})}
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
            connection.request("GET" if payload is None else "POST", path, body, headers=headers)
            response = connection.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, data[:300] if response.status != status else path)
            return json.loads(data) if response.headers.get_content_type() == "application/json" else data
        finally:
            connection.close()

    def chat(self, message, tool=None, params=None):
        return self.request("/api/chat", {"message": message, "tool": tool, "params": params})

    @staticmethod
    def file(filename, content):
        return {"filename": filename, "content": base64.b64encode(content).decode("ascii")}

    def test_real_chart_and_database(self):
        self.assertIn("AI 办公助手", self.request("/").decode("utf-8"))
        chart = self.request("/api/overview")["chart"]
        self.assertEqual(chart["origin"], "MySQL · ai_office")
        self.assertEqual([p["value"] for p in chart["points"]], [26.1, 19.8])
        result = self.chat("查询数据分析图表")["result"]
        stats = result["statistics"]
        self.assertEqual((stats["total"], stats["known"], stats["unknown"]), (13, 11, 2))
        self.assertEqual(chart, result["charts"][0])
        self.assertEqual(len(result["charts"]), 2)

    def test_chat_stream_announces_real_tools_and_returns_same_result(self):
        payload = {"message": "查询 MySQL 统计和图表"}
        stream = self.request("/api/chat", payload, headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in stream.splitlines()]
        self.assertEqual(events, [{"stage": "database"}, {"stage": "charts"}, {"response": self.chat(payload["message"])}])
        question = "查询知识库中如何下载报告"
        self.assertEqual(self.chat(question)["tool"], "knowledge")
        clarification = self.chat("下一步怎么办")
        self.assertEqual(clarification["status"], "needs_clarification")
        self.assertNotIn("choices", clarification)
        self.assertEqual(self.chat("帮我查一下今天的天气")["status"], "unsupported")

    def test_compound_query_streams_charts_then_report_from_mysql(self):
        message = "请查询 MySQL 当前批次的人形机器人竞品数据，分析份额并生成图表，最后生成一份 Word 和 Excel 报告"
        data = self.request("/api/chat", {"message": message}, headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in data.splitlines()]
        self.assertEqual([event["stage"] for event in events if "stage" in event], ["database", "charts", "office"])
        result = events[-1]["response"]
        self.assertEqual(result["status"], "completed")
        self.assertEqual([event["step"] for event in events if "step" in event], result["steps"])
        self.assertEqual([step["tool"] for step in result["steps"]], ["database", "office"])
        data_result, report = [step["result"] for step in result["steps"]]
        self.assertEqual(data_result["statistics"]["total"], 13)
        self.assertEqual([chart["origin"] for chart in data_result["charts"]], ["MySQL · ai_office"] * 2)
        self.assertEqual(len(report["artifacts"]), 4)
        for item in report["artifacts"]:
            binary = self.request(item["url"])
            self.assertEqual(len(binary), item["size_bytes"])
            if item["filename"].endswith(".xlsx"):
                workbook = load_workbook(io.BytesIO(binary), read_only=True)
                try:
                    values = {value for sheet in workbook for row in sheet.values for value in row}
                    self.assertIn(0.261, values)
                    self.assertIn(0.198, values)
                finally:
                    workbook.close()

    def test_compound_keeps_independent_results_and_skips_failed_dependencies(self):
        task = self.chat("查询 MySQL 数据并生成报告，同时开始模拟面试", params={"batch_id": "0" * 64})
        self.assertEqual(task["status"], "partial")
        self.assertEqual({step["tool"]: step["status"] for step in task["steps"]},
                         {"database": "no_evidence", "office": "skipped", "learning": "completed"})
        task = self.chat("查看人形机器人竞品调研，同时发邮件给我")
        self.assertEqual(task["status"], "partial")
        self.assertEqual([step["status"] for step in task["steps"]], ["completed", "unsupported"])
        blocked = self.chat("查询订单表，然后根据查询结果生成报告")
        self.assertEqual([step["status"] for step in blocked["steps"]], ["unsupported", "unsupported"])
        blocked = self.chat("查询近三个月销量，生成图表和报告")
        self.assertTrue(all(step["status"] == "unsupported" for step in blocked["steps"]))

    def test_real_report_downloads(self):
        job = self.chat("生成报告", "office", {"archived_snapshot": True})["result"]
        saved = {record["job_id"] for record in self.request("/api/files")}
        self.assertIn(job["job_id"], saved)
        self.assertEqual(len(job["artifacts"]), 4)
        for item in job["artifacts"]:
            with self.subTest(file=item["filename"]):
                binary = self.request(item["url"])
                self.assertEqual(len(binary), item["size_bytes"])
                if item["kind"] == "chart":
                    self.assertTrue(binary.startswith(b"\x89PNG\r\n\x1a\n"))
                else:
                    with ZipFile(io.BytesIO(binary)) as doc:
                        self.assertIn("[Content_Types].xml", doc.namelist())

    def test_knowledge_upload_and_no_evidence(self):
        original = (HERE.parent / "企业知识库" / "README.md").read_bytes()
        self.request("/api/documents", self.file("项目知识库说明.md", original), status=201)
        docs = self.request("/api/documents")
        self.assertTrue(any(doc["kind"] == "local" and doc["name"] == "项目知识库说明.md" for doc in docs))
        result = self.chat("项目知识库的经济型索引", "knowledge")["result"]
        self.assertTrue(any(e["source"] == "项目知识库说明.md" for e in result["evidence"]))
        self.assertEqual(self.chat("火星岩浆光谱", "knowledge")["status"], "no_evidence")

    def test_import_and_origin_gate(self):
        record = self.file("仅测试格式.csv", "链接,作品号,作者,形式,发布时间,点赞\nhttps://www.xiaohongshu.com/explore/fixture,fixture,模拟夹具,图文,2026-12-11 12:30:00,0\n".encode())
        mapping = {"platform": "xiaohongshu", "authorization_reference": "模拟夹具",
                   "source_url": "https://example.com/fixture", "observed_at": "2026-12-12T10:00:00+08:00",
                   "columns": dict(zip(("post_url", "post_id", "author", "format", "published_at", "likes"),
                                       ("链接", "作品号", "作者", "形式", "发布时间", "点赞")))}
        self.assertEqual(self.chat("分析小红书")["status"], "needs_input")
        self.request("/api/import", dict(record, mapping=mapping), status=400)
        self.request("/api/import", dict(record, mapping=mapping, authorized=True), status=403,
                     headers={"Origin": "https://example.com"})
        imported = self.request("/api/import", dict(record, mapping=mapping, authorized=True), status=201)
        self.assertEqual(imported["observations"], 1)
        self.assertEqual(self.chat("分析小红书")["result"]["analysis"][0]["median"], 0)

    def test_existing_research_social_and_learning_routes(self):
        self.assertTrue(self.chat("查看人形机器人竞品调研")["result"]["report"]["sources"])
        self.assertEqual(self.chat("分析自媒体爆款")["result"]["observations"], 40)
        interview = self.chat("模拟面试")["result"]
        self.assertTrue(interview["question"])
        feedback = self.chat("证据不足时不编造，并做回归测试", "learning",
                             {"mode": "interview", "topic": interview["topic"], "answer": "证据不足时不编造，并做回归测试"})
        self.assertEqual(len(feedback["result"]["mentioned"]), 3)


if __name__ == "__main__":
    unittest.main()
