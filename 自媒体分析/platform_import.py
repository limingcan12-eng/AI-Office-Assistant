"""Normalize authorized CSV/XLSX snapshots with a caller-provided column map."""

import csv
import hashlib
import io
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from notes import COUNTS, METADATA, clean_note


DOMAINS = {"xiaohongshu": ("xiaohongshu.com", "xhslink.com"), "douyin": ("douyin.com", "iesdouyin.com")}
REQUIRED = set(METADATA) - {"platform", "source_kind", "observed_at", "source_url", "title"}


def read_table(path, data, sheet):
    if path.suffix.lower() == ".csv":
        return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
        try:
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except (BadZipFile, InvalidFileException, KeyError) as exc:
            raise ValueError("无法读取 XLSX 工作簿") from exc
        try:
            return list((workbook[sheet] if sheet else workbook.active).values)
        finally:
            workbook.close()
    raise ValueError("授权导入仅支持 CSV 或 XLSX")


def platform_import(path, config):
    platform = config["platform"]
    domains = DOMAINS.get(platform)
    if not domains or not str(config.get("authorization_reference", "")).strip():
        raise ValueError("请选择小红书或抖音，并填写可追溯的授权备注编号")
    columns = config["columns"]
    if not isinstance(columns, dict) or not REQUIRED <= columns.keys() or not columns.keys() <= set(METADATA) | set(COUNTS) | {"tags"}:
        raise ValueError("列映射缺少必需字段或包含未知字段")
    tz = str(config.get("timezone", "Asia/Shanghai"))
    if tz == "Asia/Shanghai":
        from datetime import timezone, timedelta
        zone = timezone(timedelta(hours=8))
    else:
        try:
            zone = ZoneInfo(tz)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("不支持所选时区，请改用带偏移的 ISO 时间") from exc

    def as_time(value):
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        return (parsed if parsed.utcoffset() is not None else parsed.replace(tzinfo=zone)).isoformat()

    blob = path.read_bytes()
    table = read_table(path, blob, config.get("sheet"))
    header_index = int(config.get("header_row", 1)) - 1
    if not 0 <= header_index < len(table):
        raise ValueError("找不到指定表头行")
    header = [str(cell or "").strip() for cell in table[header_index]]
    positions = {}
    for key, column in columns.items():
        if not column or header.count(column) != 1:
            raise ValueError(f"列名缺失或重复：{column}")
        positions[key] = header.index(column)
    observations = []
    for number, row in enumerate(table[header_index + 1:], header_index + 2):
        if not any(cell is not None and cell != "" for cell in row):
            continue
        try:
            raw = {key: row[index] for key, index in positions.items()}
            link = str(raw["post_url"] or "").strip()
            host = urlsplit(link).hostname or ""
            if not any(host == domain or host.endswith("." + domain) for domain in domains):
                raise ValueError("原帖链接应来自所选平台")
            if type(raw["post_id"]) is float or (type(raw["post_id"]) is int and len(str(raw["post_id"])) > 15 and path.suffix.lower() == ".xlsx"):
                raise ValueError("长作品 ID 必须在 XLSX 中保存为文本，以免精度丢失")
            raw.update(published_at=as_time(raw["published_at"]),
                       observed_at=as_time(raw.get("observed_at") or config["observed_at"]),
                       source_url=raw.get("source_url") or config["source_url"],
                       post_url=link, platform=platform, source_kind="authorized_export")
            raw["tags"] = str(raw.get("tags") or "").split(";")
            for key in METADATA:
                raw[key] = str(raw.get(key) if raw.get(key) is not None else "")
            for key in COUNTS:
                if isinstance(raw.get(key), str):
                    raw[key] = raw[key].strip()
            note = clean_note(raw)
            observations.append(note)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"第 {number} 行：{exc}") from exc
    return observations, {"file": path.name, "sha256": hashlib.sha256(blob).hexdigest(),
                          "platform": platform, "authorization_reference": config["authorization_reference"],
                          "source_status": "user_supplied_authorized_export"}
