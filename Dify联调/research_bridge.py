"""Load the existing sourced report into MySQL and replay it through the report API."""

import argparse
import hashlib
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parent / "Python办公自动化API" / "示例请求.json"
BATCH_PATTERN = re.compile(r"[0-9a-f]{64}")


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def sql_text(value):
    return "CONVERT(UNHEX('" + value.encode("utf-8").hex() + "') USING utf8mb4)"


def sql_number(value):
    if value is None:
        return "NULL"
    if type(value) not in (int, float):
        raise ValueError("指标值必须为数字或 null")
    number = Decimal(str(value)).normalize()
    if not number.is_finite() or number.adjusted() >= 20 or number.as_tuple().exponent < -10:
        raise ValueError("指标值超出 MySQL DECIMAL(30,10) 支持范围")
    return format(number, "f")


def mysql(container, sql):
    auth = ('test -n "$MYSQL_ROOT_PASSWORD" || exit 3; '
            'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; '
            'exec mysql --user=root --database=ai_office --default-character-set=utf8mb4 '
            '--batch --raw --skip-column-names')
    result = subprocess.run(
        ["docker", "exec", "-i", container, "sh", "-c", auth],
        input=sql.encode("utf-8"), capture_output=True, timeout=60, check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip()
                           or f"MySQL 查询失败（退出码 {result.returncode}）")
    return result.stdout.decode("utf-8").splitlines()


def import_report(container):
    payload = json.loads(EXAMPLE.read_text(encoding="utf-8-sig"))
    batch_id = hashlib.sha256(json_text(payload).encode("utf-8")).hexdigest()
    report, metrics, charts = (payload[name] for name in ("report", "metrics", "charts"))
    encoded_batch = sql_text(batch_id)
    rows = []
    for position, metric in enumerate(metrics):
        fields = [metric[key] for key in ("company", "name", "period", "unit", "status", "scope", "source")]
        fields.append(report["sources"][metric["source"]])
        values = [encoded_batch, sql_text(metric["id"]), str(position)]
        values.extend(sql_text(value) for value in fields)
        values.append(sql_number(metric["value"]))
        rows.append("(" + ", ".join(values) + ")")
    metrics_sql = ",\n".join(rows)
    mysql(container, (HERE / "research_schema.sql").read_text(encoding="utf-8"))
    mysql(container, f"""
START TRANSACTION;
INSERT INTO ao_research_batches (batch_id, report_payload, chart_config)
VALUES ({encoded_batch}, {sql_text(json_text(report))}, {sql_text(json_text(charts))})
ON DUPLICATE KEY UPDATE batch_id = ao_research_batches.batch_id;
INSERT INTO ao_research_metrics (
    batch_id, metric_id, position, company, metric_name, period, unit,
    evidence_status, measurement_scope, source_id, source_url, metric_value
) VALUES {metrics_sql}
ON DUPLICATE KEY UPDATE batch_id = ao_research_metrics.batch_id;
COMMIT;
""")
    return batch_id, payload


def read_report(container, batch_id):
    encoded_batch = sql_text(batch_id)
    header = mysql(container, f"""
SELECT JSON_OBJECT('report', report_payload, 'charts', chart_config)
FROM ao_research_batches WHERE batch_id = {encoded_batch};
""")
    if not header:
        raise ValueError("找不到报告批次")
    payload = json.loads(header[0])
    rows = mysql(container, f"""
SELECT JSON_OBJECT('id', metric_id, 'company', company, 'name', metric_name,
                   'period', period, 'unit', unit, 'status', evidence_status,
                   'scope', measurement_scope, 'source', source_id,
                   'value', metric_value, 'source_url', source_url)
FROM ao_research_metrics WHERE batch_id = {encoded_batch} ORDER BY position;
""")
    payload["metrics"] = []
    for row in rows:
        metric = json.loads(row)
        if metric.pop("source_url") != payload["report"]["sources"][metric["source"]]:
            raise ValueError("数据库指标的证据链接与报告来源不一致")
        payload["metrics"].append(metric)
    return payload


def statistics(container, batch_id):
    encoded_batch = sql_text(batch_id)
    rows = mysql(container, f"""
SELECT JSON_OBJECT('total', COUNT(*), 'known', COUNT(metric_value),
                   'unknown', COUNT(*) - COUNT(metric_value))
FROM ao_research_metrics WHERE batch_id = {encoded_batch};
SELECT JSON_OBJECT('share_rows', COUNT(*),
                   'share_total_pct', CAST(SUM(metric_value) AS DECIMAL(6,2)),
                   'share_gap_percentage_points', CAST(MAX(metric_value) - MIN(metric_value) AS DECIMAL(6,2)))
FROM ao_research_metrics WHERE batch_id = {encoded_batch}
  AND metric_id IN ('share_unitree', 'share_ubtech') AND unit = '%';
""")
    return dict(json.loads(rows[0]), **json.loads(rows[1]))


def submit_report(base_url, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(base_url.rstrip("/") + "/v1/reports",
                      data=json_text(payload).encode("utf-8"),
                      headers=headers, method="POST")
    with urlopen(request, timeout=60) as response:
        if response.status != 201:
            raise RuntimeError(f"报告服务返回 HTTP {response.status}")
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default="ai-mysql")
    parser.add_argument("--batch-id", help="读取已有批次，省略时幂等导入原调研样例")
    parser.add_argument("--report-api", help="选择提交给本地报告服务，例如 http://127.0.0.1:8765")
    args = parser.parse_args()
    original = None
    batch_id = args.batch_id
    if batch_id is None:
        batch_id, original = import_report(args.container)
    if not BATCH_PATTERN.fullmatch(batch_id):
        parser.error("--batch-id 应为 64 位小写 SHA-256 十六进制字符串")
    payload = read_report(args.container, batch_id)
    if original is not None and payload != original:
        raise ValueError("数据库往返读出的报告与原调研样例不一致")
    result = {"batch_id": batch_id, "statistics": statistics(args.container, batch_id)}
    if args.report_api:
        result["report_job"] = submit_report(args.report_api, payload)
    print(json_text(result))


if __name__ == "__main__":
    main()
