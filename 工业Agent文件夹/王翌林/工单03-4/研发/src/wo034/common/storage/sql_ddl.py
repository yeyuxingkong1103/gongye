# -*- coding: utf-8 -*-
"""工单主数据表 DDL（SQLite 与 MySQL 双版本，字段一一对应）。"""

SQLITE_DDL = [
    """CREATE TABLE IF NOT EXISTS workorder_main (
        workorder_id TEXT PRIMARY KEY,
        workorder_no TEXT UNIQUE NOT NULL,
        idempotency_key TEXT UNIQUE NOT NULL,
        source TEXT, site_id TEXT, device_id TEXT, fault_type TEXT, fault_code TEXT,
        status TEXT, assigned_technician_id TEXT, assigned_technician_name TEXT,
        estimated_hours REAL, actual_hours REAL, urgency_level TEXT,
        confidence_score REAL, payload_json TEXT, revision INTEGER DEFAULT 1,
        created_at TEXT, updated_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS status_log (
        log_id INTEGER PRIMARY KEY AUTOINCREMENT,
        workorder_id TEXT, from_status TEXT, to_status TEXT, action TEXT,
        operator TEXT, role TEXT, comment TEXT, created_at TEXT, payload_json TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS approval (
        approval_id TEXT PRIMARY KEY, workorder_id TEXT, action TEXT,
        status TEXT, requested_by TEXT, approver TEXT, role TEXT,
        comment TEXT, created_at TEXT, decided_at TEXT, payload_json TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS event_outbox (
        event_id TEXT PRIMARY KEY, event_type TEXT, workorder_id TEXT,
        created_at TEXT, payload_json TEXT
    )""",
]

MYSQL_DDL = [
    """CREATE TABLE IF NOT EXISTS workorder_main (
        workorder_id VARCHAR(64) PRIMARY KEY,
        workorder_no VARCHAR(80) UNIQUE NOT NULL,
        idempotency_key VARCHAR(80) UNIQUE NOT NULL,
        source VARCHAR(64), site_id VARCHAR(32), device_id VARCHAR(64),
        fault_type VARCHAR(128), fault_code VARCHAR(32), status VARCHAR(32),
        assigned_technician_id VARCHAR(32), assigned_technician_name VARCHAR(64),
        estimated_hours DECIMAL(6,2), actual_hours DECIMAL(6,2), urgency_level VARCHAR(8),
        confidence_score DECIMAL(4,3), payload_json LONGTEXT, revision INT DEFAULT 1,
        created_at VARCHAR(40), updated_at VARCHAR(40)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS status_log (
        log_id BIGINT PRIMARY KEY AUTO_INCREMENT,
        workorder_id VARCHAR(64), from_status VARCHAR(32), to_status VARCHAR(32),
        action VARCHAR(64), operator VARCHAR(64), role VARCHAR(32), comment TEXT,
        created_at VARCHAR(40), payload_json LONGTEXT,
        INDEX idx_status_wo (workorder_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS approval (
        approval_id VARCHAR(64) PRIMARY KEY, workorder_id VARCHAR(64), action VARCHAR(64),
        status VARCHAR(24), requested_by VARCHAR(64), approver VARCHAR(64), role VARCHAR(32),
        comment TEXT, created_at VARCHAR(40), decided_at VARCHAR(40), payload_json LONGTEXT,
        INDEX idx_approval_wo (workorder_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS event_outbox (
        event_id VARCHAR(64) PRIMARY KEY, event_type VARCHAR(64), workorder_id VARCHAR(64),
        created_at VARCHAR(40), payload_json LONGTEXT,
        INDEX idx_event_wo (workorder_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
]
