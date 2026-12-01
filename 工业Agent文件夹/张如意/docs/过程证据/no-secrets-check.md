# 密钥/大文件/入库合规自查

- 扫描模式：`sk-*`、`DEEPSEEK_API_KEY=<字面量>`、`BEGIN * PRIVATE KEY`
- 命中：**0**
- 无
- >5MB 文件（不含 .git）：**1**
- data\artifacts\wo05_traces.jsonl
- Git 已跟踪文件数：238
- `.gitignore` 覆盖：`__pycache__`、`*.pyc`、`.pytest_cache`、`pytest_tmp`、`.env`、模型权重、日志、`data/knowledge/`、`data/snapshots/`、`*.db`、`*.sqlite3`
- 外部密钥仅通过环境变量 `DEEPSEEK_API_KEY` 注入，仓库内无明文。
