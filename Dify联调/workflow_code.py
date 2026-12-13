"""Code node: convert the Database plugin response to the report and ECharts inputs."""

import json


def main(database_json):
    messages = database_json if isinstance(database_json, list) else [database_json]
    if len(messages) != 1 or not isinstance(messages[0], dict):
        raise ValueError("Database 节点应返回一个 JSON 消息")
    rows = messages[0].get("result", [])
    if len(rows) != 1 or not isinstance(rows[0].get("payload_json"), str):
        raise ValueError("未取得调研批次，请检查数据库和批次编号")
    payload = json.loads(rows[0]["payload_json"])
    payload["metrics"].sort(key=lambda metric: metric.pop("position"))
    metrics = {metric["id"]: metric for metric in payload["metrics"]}
    chart = payload["charts"][0]
    labels, values = [], []
    for point in chart["series"]:
        metric = metrics[point["metric_id"]]
        if metric["value"] is None or metric["unit"] != "%" or ";" in point["label"]:
            raise ValueError("首张柱状图必须是有值的百分比指标，标签不能包含分号")
        values.append(str(metric["value"]))
        labels.append(point["label"])
    return {
        "payload_json": json.dumps(payload, ensure_ascii=False, allow_nan=False),
        "chart_title": f"{chart['title']}（%，{metrics[chart['series'][0]['metric_id']]['period']}）",
        "chart_axis": ";".join(labels),
        "chart_data": ";".join(values),
    }
