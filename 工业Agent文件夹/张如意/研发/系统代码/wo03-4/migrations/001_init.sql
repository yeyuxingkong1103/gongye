-- 工单03-4 数据库迁移 001：工单主数据 / 状态日志 / 安全告警
-- 版本：001_init ｜ 关联工单 #03-4 ｜ 兼容 SQLite 与 MySQL 8.0（MOCK 环境使用 SQLite）
-- 原则：表结构变更以迁移脚本管理并随 Commit 提交，禁止手工改库不留痕。

CREATE TABLE IF NOT EXISTS workorders (
  workorder_id      VARCHAR(32)  PRIMARY KEY,
  device_id         VARCHAR(64)  NOT NULL,
  site_id           VARCHAR(32)  NOT NULL,
  fault_type        VARCHAR(128) NOT NULL,
  fault_code        VARCHAR(32),
  status            VARCHAR(32)  NOT NULL,
  urgency_level     VARCHAR(8),
  confidence_score  DECIMAL(4,3),
  assignee_id       VARCHAR(32),
  estimated_hours   DECIMAL(6,2),
  idempotency_key   VARCHAR(128) UNIQUE,
  created_at        DATETIME     NOT NULL,
  updated_at        DATETIME     NOT NULL,
  data_status       VARCHAR(16)  NOT NULL DEFAULT 'MOCK'
);

CREATE TABLE IF NOT EXISTS workorder_state_logs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  workorder_id  VARCHAR(32) NOT NULL,
  from_status   VARCHAR(32),
  to_status     VARCHAR(32) NOT NULL,
  event         VARCHAR(64) NOT NULL,
  operator      VARCHAR(64) NOT NULL,
  detail        TEXT,
  changed_at    DATETIME    NOT NULL,
  FOREIGN KEY (workorder_id) REFERENCES workorders(workorder_id)
);
CREATE INDEX IF NOT EXISTS idx_state_wo ON workorder_state_logs(workorder_id, changed_at);

CREATE TABLE IF NOT EXISTS security_alerts (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  kind      VARCHAR(32) NOT NULL,
  user_id   VARCHAR(64) NOT NULL,
  action    VARCHAR(64) NOT NULL,
  detail    TEXT,
  severity  VARCHAR(16) NOT NULL DEFAULT 'WARN',
  at        DATETIME    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alert_kind ON security_alerts(kind, at);

-- 幂等说明：workorders.idempotency_key 唯一；重试命中唯一键时不得重复建单。
-- 状态机：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭（每次流转写 state_logs）。
