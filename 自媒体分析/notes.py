"""Collect public notes, import authorised observations and analyse comparable cohorts."""

import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import urlopen


BLUESKY_FEED = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
COUNTS = ("likes", "comments", "shares", "saves", "views")
METADATA = ("platform", "post_id", "author", "format", "title", "published_at",
            "observed_at", "post_url", "source_url", "source_kind")
CSV_SOURCES = {"authorized_export", "public_observation", "simulated"}
TAG = re.compile(r"(?<!\w)#([^\s#，。！？；、]{1,40})")


def clean_text(value):
    return " ".join(value.split())


def timestamp(value):
    time = datetime.fromisoformat(value)
    if time.utcoffset() is None:
        raise ValueError("时间必须含时区偏移")
    return time.astimezone(timezone.utc)


def https_url(value):
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("来源和原帖应为无登录信息的 HTTPS 地址")
    return value


def clean_note(raw):
    note = {key: clean_text(raw[key] or "") for key in METADATA}
    if any(not note[key] for key in METADATA if key != "title"):
        raise ValueError("必填字段为空")
    note["platform"] = note["platform"].casefold()
    note["format"] = note["format"].casefold()
    note["title"] = note["title"][:80]
    note["tags"] = sorted({clean_text(tag).lstrip("#").casefold()
                           for tag in raw.get("tags", []) if clean_text(tag).lstrip("#")})
    note["post_url"] = https_url(note["post_url"])
    note["source_url"] = https_url(note["source_url"])
    published, observed = (timestamp(note[key]) for key in ("published_at", "observed_at"))
    if observed < published:
        raise ValueError("采集时间早于发布时间")
    note["published_at"], note["observed_at"] = published.isoformat(), observed.isoformat()
    for key in COUNTS:
        value = raw.get(key)
        if value is None or value == "":
            note[key] = None
        elif type(value) is int and value >= 0:
            note[key] = value
        elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
            note[key] = int(value)
        else:
            raise ValueError(f"{key} 应为非负整数或空值")
    return note


def load_csv(path):
    notes = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = set(METADATA) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"CSV 缺少字段 {', '.join(sorted(missing))}")
        for row in reader:
            try:
                if None in row or any(row[key] is None for key in METADATA):
                    raise ValueError("CSV 列数与表头不一致")
                if row["source_kind"] not in CSV_SOURCES:
                    raise ValueError("来源类型应为 authorized_export、public_observation 或 simulated")
                row["tags"] = (row.get("tags") or "").split(";")
                notes.append(clean_note(row))
            except ValueError as exc:
                raise ValueError(f"CSV 第 {reader.line_num} 行，{exc}") from exc
    return notes


def bluesky_notes(actor, limit):
    notes = []
    cursor = None
    for _ in range(12):
        params = {"actor": actor, "limit": min(100, limit - len(notes)),
                  "filter": "posts_no_replies", "includePins": "false"}
        if cursor:
            params["cursor"] = cursor
        source = BLUESKY_FEED + "?" + urlencode(params)
        with urlopen(source, timeout=20) as response:
            page = json.load(response)
        observed = datetime.now(timezone.utc).isoformat()
        for item in page["feed"]:
            post = item["post"]
            author = post["author"]
            if item.get("reason") or actor.casefold() not in (author["did"].casefold(), author["handle"].casefold()):
                continue
            record = post["record"]
            if record.get("reply"):
                continue
            post_id = post["uri"].rsplit("/", 1)[-1]
            embed = record.get("embed", {}).get("$type", "text").rsplit(".", 1)[-1]
            text = record.get("text") or ""
            notes.append(clean_note({
                "platform": "bluesky", "post_id": post["uri"], "author": author["did"], "format": embed,
                "title": text, "tags": [*TAG.findall(text), *(record.get("tags") or [])],
                "published_at": record["createdAt"], "observed_at": observed,
                "post_url": f"https://bsky.app/profile/{quote(author['did'], safe=':')}/post/{quote(post_id)}",
                "source_url": source, "source_kind": "official_api",
                "likes": post.get("likeCount"), "comments": post.get("replyCount"),
                "shares": post.get("repostCount"),
            }))
        next_cursor = page.get("cursor")
        if len(notes) >= limit or not next_cursor or next_cursor == cursor or not page["feed"]:
            break
        cursor = next_cursor
    return notes


def deduplicate(notes):
    latest = {}
    for note in notes:
        key = (note["platform"], note["post_id"], note["source_kind"])
        existing = latest.get(key)
        if existing is None or note["observed_at"] > existing["observed_at"]:
            latest[key] = note
        elif note["observed_at"] == existing["observed_at"] and note != existing:
            raise ValueError(f"同一采集时刻有冲突的笔记 {note['post_id']}")
    return sorted(latest.values(), key=lambda note: (note["platform"], note["published_at"], note["post_id"]))


def age_band(note):
    days = (timestamp(note["observed_at"]) - timestamp(note["published_at"])).days
    return "0–7 天" if days < 8 else ("8–30 天" if days < 31 else "31 天及以上")


def tag_patterns(high, rest):
    high_tags = Counter(tag for note in high for tag in note["tags"])
    rest_tags = Counter(tag for note in rest for tag in note["tags"])
    patterns = []
    for tag, count in high_tags.most_common():
        other_count = rest_tags[tag]
        if count >= 2 and count / len(high) > other_count / len(rest):
            patterns.append({
                "tag": tag, "high_count": count, "other_count": other_count,
                "high_sample_size": len(high), "other_sample_size": len(rest),
                "examples": [n["post_url"] for n in high if tag in n["tags"]][:3],
                "topic_idea": f"围绕「{tag}」整理一份有出处的实操清单",
                "draft_opening": f"想弄清「{tag}」怎么做？先从一个具体场景开始。",
            })
    return patterns


def content_features(high, rest):
    detectors = {
        "问句开头": lambda title: bool(re.search(r"^[^。！.!]{1,45}[？?]", title)),
        "数字切入": lambda title: bool(re.search(r"[0-9]", title[:30])),
        "行动提示": lambda title: bool(re.search(r"试试|看看|如何|下载|learn how|check out|try ", title, re.I)),
        "较长摘要": lambda title: len(title) >= 60,
    }
    features = []
    for name, detect in detectors.items():
        matched = [note for note in high if detect(note["title"])]
        others = sum(detect(note["title"]) for note in rest)
        if len(matched) >= 2 and len(matched) / len(high) > others / len(rest):
            features.append({"feature": name, "high_count": len(matched), "high_total": len(high),
                             "other_count": others, "other_total": len(rest),
                             "examples": [note["post_url"] for note in matched[:3]],
                             "topic_idea": f"围绕你的目标主题设计使用「{name}」的标题，与普通标题做同题对照"})
    return features


def analyse(notes, metric):
    cohorts = defaultdict(list)
    for note in notes:
        if note["source_kind"] == "simulated":
            continue
        key = (note["platform"], note["author"], note["format"], note["source_kind"],
               note["observed_at"][:10], age_band(note))
        cohorts[key].append(note)
    reports = []
    for key, cohort in sorted(cohorts.items()):
        measured = sorted((note for note in cohort if note[metric] is not None),
                          key=lambda note: note[metric], reverse=True)
        report = dict(zip(("platform", "author", "format", "source_kind", "observed_date_utc", "age"), key))
        report.update(sample_size=len(cohort), valid_count=len(measured),
                      missing_count=len(cohort) - len(measured), metric=metric)
        if measured:
            report["median"] = median(note[metric] for note in measured)
        if len(measured) >= 5:
            threshold = measured[math.ceil(len(measured) / 4) - 1][metric]
            if threshold > report["median"]:
                high = [note for note in measured if note[metric] >= threshold]
                rest = measured[len(high):]
                report.update(threshold=threshold, high_count=len(high),
                              high_notes=[{"count": note[metric], "post_url": note["post_url"],
                                           "source_url": note["source_url"]} for note in high],
                              patterns=tag_patterns(high, rest),
                              content_features=content_features(high, rest))
        reports.append(report)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--bluesky", metavar="ACTOR", help="公开 Bluesky 帐号 handle 或 DID")
    inputs.add_argument("--csv", type=Path, help="授权导出或真实公开观测 CSV")
    inputs.add_argument("--export", type=Path, help="小红书或抖音授权 CSV/XLSX")
    parser.add_argument("--mapping", type=Path, help="授权导出的列映射 JSON")
    parser.add_argument("--limit", type=int, default=30, choices=range(1, 101), metavar="1–100")
    parser.add_argument("--metric", default="likes", choices=COUNTS)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("输出文件已存在，请指定新路径")
    try:
        provenance = None
        if args.export:
            from platform_import import platform_import
            if not args.mapping:
                raise ValueError("--export 需要同时提供 --mapping")
            raw, provenance = platform_import(args.export, json.loads(args.mapping.read_text(encoding="utf-8-sig")))
        else:
            raw = bluesky_notes(args.bluesky, args.limit) if args.bluesky else load_csv(args.csv)
        notes = deduplicate(raw)
        if not notes:
            raise ValueError("没有可用笔记")
        reports = analyse(notes, args.metric)
        result = {"observations": notes, "analysis": reports,
                  "limitations": ["互动数为采集时点的观察值，空值保持缺失。",
                                  "高互动是可比样本内的相对结果，规律和选题是待检验假设。",
                                  "导入的数据来源标记为用户提供，脚本不自动确认其真实性。"]}
        if provenance:
            result["import_provenance"] = provenance
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"采集或分析失败：{exc}\n")
    print(f"保存 {len(notes)} 条观测和 {len(reports)} 组分析")


if __name__ == "__main__":
    main()
