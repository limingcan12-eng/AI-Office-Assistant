"""Synthetic file-format tests. No fixture is presented as platform evidence."""

import csv
import tempfile
import unittest
from pathlib import Path

from platform_import import platform_import


HEADER = ("链接", "作品号", "作者", "形式", "发布时间", "点赞")
CONFIG = {
    "authorization_reference": "仅限测试的模拟夹具",
    "source_url": "https://example.com/fixture",
    "observed_at": "2026-12-12T10:00:00+08:00",
    "columns": dict(zip(("post_url", "post_id", "author", "format", "published_at", "likes"), HEADER)),
}


class PlatformImportTests(unittest.TestCase):
    def test_xiaohongshu_csv_zero_unknown_and_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "fixture.csv"
            with source.open("w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                writer.writerow(HEADER)
                writer.writerow(("https://www.xiaohongshu.com/explore/fixture", "fixture", "fixture", "图文",
                                 "2026-12-11 12:30:00", "0"))
            notes, provenance = platform_import(source, dict(CONFIG, platform="xiaohongshu"))
            self.assertEqual(notes[0]["likes"], 0)
            self.assertIsNone(notes[0]["saves"])
            self.assertEqual(notes[0]["published_at"], "2026-12-11T04:30:00+00:00")
            self.assertEqual(len(provenance["sha256"]), 64)
            with self.assertRaisesRegex(ValueError, "原帖链接"):
                platform_import(source, dict(CONFIG, platform="douyin"))

    def test_douyin_xlsx_preserves_text_identifier(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "fixture.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(HEADER)
            post_id = "1234567890123456789"
            sheet.append(("https://www.douyin.com/video/fixture", post_id, "fixture", "视频",
                          "2026-12-11 12:30:00", None))
            workbook.save(source)
            notes, _ = platform_import(source, dict(CONFIG, platform="douyin"))
            self.assertEqual(notes[0]["post_id"], post_id)
            self.assertIsNone(notes[0]["likes"])


if __name__ == "__main__":
    unittest.main()
