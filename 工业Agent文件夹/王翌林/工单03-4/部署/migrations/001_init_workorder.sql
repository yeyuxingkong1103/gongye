-- 001_init_workorder.sql
-- 工单主数据 / 状态流水 / 审批 / 事件出箱 / Schema 版本
-- 适用于 MySQL 8.0+；SQLite 由应用自动建表（同构 DDL）

CREATE TABLE IF NOT EXISTS schema_version (
    version VARCHAR(32) PRIMARY KEY,
    description VARCHAR(255),
    applied_at VARCHAR(40)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS workorder_main (
    workorder_id VARCHAR(64) PRIMARY KEY,
    workorder_no VARCHAR(80) UNIQUE NOT NULL,
    idempotency_key VARCHAR(80) UNIQUE NOT NULL,
    source VARCHAR(64),
    site_id VARCHAR(32),
    device_id VARCHAR(64),
    fault_type VARCHAR(128),
    fault_code VARCHAR(32),
    status VARCHAR(32),
    assigned_technician_id VARCHAR(32),
    assigned_technician_name VARCHAR(64),
    estimated_hours DECIMAL(6,2),
    actual_hours DECIMAL(6,2),
    urgency_level VARCHAR(8),
    confidence_score DECIMAL(4,3),
    payload_json LONGTEXT,
    revision INT DEFAULT 1,
    created_at VARCHAR(40),
    updated_at VARCHAR(40),
    INDEX idx_wo_status (status),
    INDEX idx_wo_site (site_id),
    INDEX idx_wo_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS status_log (
    log_id BIGINT PRIMARY KEY AUTO_INCREMENT,
    workorder_id VARCHAR(64),
    from_status VARCHAR(32),
    to_status VARCHAR(32),
    action VARCHAR(64),
    operator VARCHAR(64),
    role VARCHAR(32),
    comment TEXT,
    created_at VARCHAR(40),
    payload_json LONGTEXT,
    INDEX idx_status_wo (workorder_id),
    INDEX idx_status_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS approval (
    approval_id VARCHAR(64) PRIMARY KEY,
    workorder_id VARCHAR(64),
    action VARCHAR(64),
    status VARCHAR(24),
    requested_by VARCHAR(64),
    approver VARCHAR(64),
    role VARCHAR(32),
    comment TEXT,
    created_at VARCHAR(40),
    decided_at VARCHAR(40),
    payload_json LONGTEXT,
    INDEX idx_approval_wo (workorder_id),
    INDEX idx_approval_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS event_outbox (
    event_id VARCHAR(64) PRIMARY KEY,
    event_type VARCHAR(64),
    workorder_id VARCHAR(64),
    created_at VARCHAR(40),
    payload_json LONGTEXT,
    INDEX idx_event_wo (workorder_id),
    INDEX idx_event_type (event_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO schema_version (version, description, applied_at)
VALUES ('001', 'init workorder tables', NOW())
ON DUPLICATE KEY UPDATE description = VALUES(description);
