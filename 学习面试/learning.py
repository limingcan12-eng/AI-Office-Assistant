"""Local learning reviews and structured practice questions."""

import sqlite3
from contextlib import closing
from pathlib import Path


QUESTIONS = {
    "rag": {"question": "知识库没有检索到可靠证据时，你会怎样回答并验证兜底？",
            "criteria": {"说明无证据": ("无证据", "证据不足", "没有找到"),
                         "避免编造": ("不编造", "拒答", "不推断"),
                         "给出验证办法": ("测试", "回归", "验收")},
            "reference": "企业知识库/README.md"},
    "data": {"question": "同一张份额对比图中，怎样处理缺失值并保证指标可比？",
             "criteria": {"保留缺失": ("空值", "null", "待验证"),
                          "核对口径": ("口径", "单位", "统计范围"),
                          "核对统计期间": ("期间", "季度", "时间")},
             "reference": "Dify联调/README.md"},
    "api": {"question": "怎样验证报告 HTTP 接口成功生成了可用文件？",
            "criteria": {"核对接口状态": ("201", "状态码"),
                         "实际下载": ("下载", "获取文件"),
                         "验证文件内容": ("文件签名", "完整性", "解压", "打开文件")},
            "reference": "Python办公自动化API/README.md"},
}


def interview(topic, answer=None):
    if topic not in QUESTIONS:
        raise ValueError("面试主题必须为 rag、data 或 api")
    item = QUESTIONS[topic]
    result = {"question": item["question"], "reference": item["reference"]}
    if answer is None:
        return result
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("请输入面试回答")
    replied = answer.casefold()
    matched = [name for name, aliases in item["criteria"].items() if any(word in replied for word in aliases)]
    result.update(mentioned=matched, revisit=[name for name in item["criteria"] if name not in matched],
                  assessment="关键词提示，需结合答复上下文复核")
    return result


def review(store: Path, topic, learned, gap, action):
    fields = [topic, learned, gap, action]
    if any(not isinstance(value, str) or not value.strip() or len(value) > 4000 for value in fields):
        raise ValueError("复盘需提供主题、收获、差距和下一步，每项最多 4000 字")
    with closing(sqlite3.connect(store)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY, topic TEXT NOT NULL, learned TEXT NOT NULL,
            gap TEXT NOT NULL, action TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        row = db.execute("INSERT INTO reviews(topic, learned, gap, action) VALUES (?, ?, ?, ?)", fields)
        return {"id": row.lastrowid, "topic": topic, "learned": learned, "gap": gap, "next_action": action}
