# Badcase 治理池

- 样本总数：**25**
- 归因分布：{'CODE_DRIFT': 12, 'CHUNK_BROKEN': 1, 'KNOWLEDGE_GAP': 12}

| ID | 来源 | 查询 | 归因 | 修复建议 |
|---|---|---|---|---|
| BC-R-001 | retrieval_fixed | 程序中输出线圈已置位，但现场接触器不吸合，什么原因？ | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-002 | retrieval_fixed | 伺服使能即报过流 怎么排查处理 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-003 | retrieval_fixed | 上位机循环读取仪表数据，频繁报"超时"，时好时坏，什 | CHUNK_BROKEN | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-004 | retrieval_fixed | 绝对值编码器数据跳变 怎么排查处理 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-005 | retrieval_fixed | 案例库维护记录 怎么排查处理 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-006 | retrieval_fixed | 变频器检修可以直接打开柜门吗 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-007 | retrieval_fixed | 高处作业需要什么防护 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-008 | retrieval_fixed | PLC CPU 1214C 当前库存是多少 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-009 | retrieval_fixed | 案例库维护记录 怎么排查处理 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-010 | retrieval_fixed | 绝缘测试前需要做什么安全措施 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-011 | retrieval_fixed | PLC CPU 1214C 当前库存是多少 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-012 | retrieval_fixed | 电气设备周点检多久执行一次 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-R-013 | retrieval_fixed | 电气设备周点检多久执行一次 | CODE_DRIFT | 补充同义问法到锚点切块/调整固定切块边界，回归  |
| BC-D-001 | diagnosis_low_confidence | 按下启动按钮，主回路断路器立即跳闸，电机未转动或刚转 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-002 | diagnosis_low_confidence | 周检摇测绝缘电阻 <0.5MΩ（500V 兆欧表）， | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-003 | diagnosis_low_confidence | PLC CPU 面板 SF/ERR 红灯亮，设备联锁 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-004 | diagnosis_low_confidence | 设备动作迟缓、急停响应慢，偶发看门狗超时错误，什么原 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-005 | diagnosis_low_confidence | 伺服驱动器一使能就跳过流报警（如 OC / F300 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-006 | diagnosis_low_confidence | 使能瞬间电机高速飞转，撞限位后急停报警，非常危险，什 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-007 | diagnosis_low_confidence | 某 DP 从站每天掉站 1～2 次，CPU 报 OB | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-008 | diagnosis_low_confidence | 车间整段网络瘫痪，所有 HMI 黑屏、MES 采集中 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-009 | diagnosis_low_confidence | 无金属物经过，接近开关仍偶发导通，PLC 收到假信号 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-010 | diagnosis_low_confidence | 管路已泄压排空，变送器仍显示 0.4MPa 不回零， | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-011 | diagnosis_low_confidence | 案例库维护记录 怎么排查处理 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |
| BC-D-012 | diagnosis_low_confidence | 电气火灾能不能用水扑救 | KNOWLEDGE_GAP | 补充该故障的案例/点检阈值，或将库外问题加入拒答 |