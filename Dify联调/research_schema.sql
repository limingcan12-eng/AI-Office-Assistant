CREATE TABLE IF NOT EXISTS ao_research_batches (
    batch_id CHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    report_payload JSON NOT NULL,
    chart_config JSON NOT NULL,
    imported_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;

CREATE TABLE IF NOT EXISTS ao_research_metrics (
    batch_id CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    metric_id VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    position SMALLINT UNSIGNED NOT NULL,
    company VARCHAR(120) NOT NULL,
    metric_name VARCHAR(160) NOT NULL,
    period VARCHAR(100) NOT NULL,
    unit VARCHAR(40) NOT NULL,
    evidence_status VARCHAR(64) NOT NULL,
    measurement_scope VARCHAR(255) NOT NULL,
    source_id VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_url VARCHAR(2048) NOT NULL,
    metric_value DECIMAL(30, 10) NULL,
    PRIMARY KEY (batch_id, metric_id),
    UNIQUE KEY ao_research_metric_position (batch_id, position),
    CONSTRAINT ao_research_metric_batch FOREIGN KEY (batch_id)
        REFERENCES ao_research_batches (batch_id),
    CONSTRAINT ao_research_metric_missing CHECK (
        (metric_value IS NULL AND evidence_status = '待验证') OR
        (metric_value IS NOT NULL AND evidence_status <> '待验证')
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;
