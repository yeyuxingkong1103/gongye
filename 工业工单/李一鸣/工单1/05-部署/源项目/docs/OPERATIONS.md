# 本地运维与验收

## 常用命令

```powershell
cd D:\工单\工单3
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
python scripts\verify_delivery.py
python scripts\verify_http.py
python scripts\browser_verify.py
python scripts\backup_restore.py self-test
python eval_gate.py --mode full
```

`eval_gate.py` 在门禁未通过时返回退出码 2，这是阻断发布的预期行为。服务日志在 `reports\server.stdout.log` 和 `reports\server.stderr.log`，服务 PID 只由本项目脚本管理。

## 数据保护

备份脚本只读取 `data\runtime`、`data\derived`、`configs` 和 `contracts`，SQLite 使用 backup API；恢复目标必须是 `work\restore` 内不存在的新目录，并逐文件校验 SHA-256。脚本拒绝 ZIP 路径穿越和覆盖已有目录。

## 当前边界

Compose 使用 D 盘相对卷和环境变量密钥，但没有在本机拉起数据库。SCADA 适配器按源码核对的真实端点保留 Cookie 会话、超时、重试和降级逻辑，默认不开启。生产启用前必须替换本地认证、Mock 测点、示例人员和本地 JSONL/SQLite 存储，并重新跑同硬件压测、备份恢复、越权和安全一票否决测试。
