SELECT CAST(JSON_OBJECT(
    'report', b.report_payload,
    'charts', b.chart_config,
    'metrics', (
        SELECT JSON_ARRAYAGG(JSON_OBJECT(
            'position', m.position, 'id', m.metric_id, 'company', m.company,
            'name', m.metric_name, 'period', m.period, 'unit', m.unit,
            'status', m.evidence_status, 'scope', m.measurement_scope,
            'source', m.source_id, 'value', m.metric_value
        ))
        FROM ai_office.ao_research_metrics m WHERE m.batch_id = b.batch_id
    )
) AS CHAR CHARACTER SET utf8mb4) AS payload_json
FROM ai_office.ao_research_batches b
WHERE b.batch_id = '1b399c41eb0d60d67d48a6ced582428d651dcc5151be8532db883f967e55508a';
