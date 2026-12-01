# JMeter 压测说明（工单04 任务5）

本机未安装 Java/JMeter，因此 **实际 QPS 数据由 `scripts/load_test.py`（同口径）实测**
（见 `../压测报告.md`）。本目录提供可直接运行的 JMeter 计划，供具备 Java 环境的机器复跑。

## 1. 安装 JMeter（任选其一）

- 官方二进制：https://jmeter.apache.org/download_jmeter.cgi （需 JDK 17+）
- 内网离线：把 apache-jmeter-5.6.3.zip 与 JDK 包导入后解压

## 2. 运行

```bash
jmeter -n -t agent_qps.jmx -Jhost=127.0.0.1 -Jport=8010 -Jthreads=50 -Jramp=5 ^
       -l result.jtl -e -o report
```

参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| host / port | 127.0.0.1 / 8010 | 被测服务 |
| threads | 50 | 并发线程数 |
| ramp | 5 | 爬坡秒数 |

## 3. 指标读取

- 汇总报告：`report/index.html` 中的 Throughput（QPS）、Average、90%/95%/99% 时延、Error%
- 对照基准（本机 Python 实测）：health 60.05 → 147.38 QPS（1→50 并发），检索缓存 10.99 QPS，
  诊断端到端约 56.4s

## 4. 注意

- `/diagnose` 单次约 40-60s（CPU+Mock），JMeter 中请单独建低并发线程组，避免压测超时误判；
- 生产 GPU + vLLM 环境应重新实测，并保证同硬件、同测试集、同负载。
