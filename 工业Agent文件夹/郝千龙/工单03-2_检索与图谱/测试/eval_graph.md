# 知识图谱多跳查询评测（自动生成）

- 查询数：12，命中：12，准确率：**100.00%**
- 图谱规模：{'nodes': 15, 'edges': 13, 'labels': {'Device': 2, 'FaultCode': 2, 'RootCause': 4, 'Measure': 5, 'Spare': 1, 'SafetyRule': 1}}

| 查询 | 期望关系 | 结果 | 路径示例 |
| --- | --- | --- | --- |
| ERR04 的根因是什么 | ROOT_CAUSE | ✅ | ERR04 -[ROOT_CAUSE]-> 候选一（高概率）：逆变侧 IGBT 模块过热击穿，导致输出侧短路，加速时触发过流保护。 |
| ERR04 怎么维修 | REPAIR | ✅ | ERR04 -[ROOT_CAUSE]-> 候选一（高概率）：逆变侧 IGBT 模块过热击穿，导致输出侧短路，加速时触发过流保护。 |
| ERR04 需要什么备件 | REQUIRES | ✅ | ERR04 -[ROOT_CAUSE]-> 候选一（高概率）：逆变侧 IGBT 模块过热击穿，导致输出侧短路，加速时触发过流保护。 |
| ERR04 受哪条安全规程约束 | GOVERNED_BY | ✅ | ERR04 -[ROOT_CAUSE]-> 候选一（高概率）：逆变侧 IGBT 模块过热击穿，导致输出侧短路，加速时触发过流保护。 |
| 港口门机有哪些故障 | HAS_FAULT | ✅ | 港口门机主起升机构 -[HAS_FAULT]-> ERR04 |
| 主起升变频器的根因链路 | ROOT_CAUSE | ✅ | 港口门机主起升机构 -[HAS_FAULT]-> ERR04 |
| ERR02 的根因 | ROOT_CAUSE | ✅ | ERR02 -[ROOT_CAUSE]-> 进线电源电压偏低或整流桥损坏。 |
| ERR02 的处理措施 | REPAIR | ✅ | ERR02 -[ROOT_CAUSE]-> 进线电源电压偏低或整流桥损坏。 |
| KM1 打火涉及什么故障 | REPAIR | ✅ | ERR04 -[ROOT_CAUSE]-> 候选一（高概率）：逆变侧 IGBT 模块过热击穿，导致输出侧短路，加速时触发过流保护。 |
| IGBT 备件关联哪个故障码 | REQUIRES | ✅ | ERR04 -[ROOT_CAUSE]-> 候选一（高概率）：逆变侧 IGBT 模块过热击穿，导致输出侧短路，加速时触发过流保护。 |
| 不存在的故障码 ERR99 | None | ✅ | - |
| 不存在的设备 XYZ | None | ✅ | - |