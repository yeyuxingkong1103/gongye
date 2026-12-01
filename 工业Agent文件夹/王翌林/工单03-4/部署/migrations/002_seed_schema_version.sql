-- 002_seed_schema_version.sql
-- 记录 03-4 交付版本；可重复执行（幂等）

INSERT INTO schema_version (version, description, applied_at)
VALUES ('002', 'wo034 workorder agent v1.0.0 (ERP/EAM closed loop)', NOW())
ON DUPLICATE KEY UPDATE description = VALUES(description);
