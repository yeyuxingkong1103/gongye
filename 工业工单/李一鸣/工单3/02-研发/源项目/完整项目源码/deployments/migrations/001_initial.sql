CREATE TABLE IF NOT EXISTS assets (
  asset_id VARCHAR(64) PRIMARY KEY,
  path TEXT NOT NULL,
  source_hash CHAR(64) NOT NULL,
  size_bytes BIGINT NOT NULL,
  format VARCHAR(20), category VARCHAR(128), metadata JSON
);
CREATE TABLE IF NOT EXISTS workorders (
  workorder_id VARCHAR(64) PRIMARY KEY,
  device_id VARCHAR(128), site_id VARCHAR(32),
  status VARCHAR(40) NOT NULL, technician_id VARCHAR(64),
  estimated_hours DECIMAL(8,2), actual_hours DECIMAL(8,2),
  diagnosis_trace_id CHAR(32), full_json JSON,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS workorder_events (
  event_id BIGINT AUTO_INCREMENT PRIMARY KEY,
  workorder_id VARCHAR(64) NOT NULL,
  previous_state VARCHAR(40), next_state VARCHAR(40),
  actor VARCHAR(128) NOT NULL, event_json JSON,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY(workorder_id) REFERENCES workorders(workorder_id)
);
