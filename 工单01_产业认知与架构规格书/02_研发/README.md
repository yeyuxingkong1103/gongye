# 02_研发 模块说明（工单01）

## 一、模块总览

| 文件 | 主类 | 职责 | 依赖 |
|---|---|---|---|
| `roi_calculator.py` | `RoiCalculator` | 6 大 ROI 指标（As-Is→To-Be→提升幅度）核算与停机损失估算 | 标准库 |
| `data_inventory.py` | `DataInventory` | Electrical-Equipment-Maintenance-System 8 目录 17 份文档盘点与差异化处理要求 | 标准库 |
| `slang_dictionary.py` | `SlangDictionary` | 工业黑话↔规范术语↔代码/元器件映射词典 V1.0（35 组，≥30） | 标准库 |
| `contract_generator.py` | `ContractGenerator` | Scada-LTS/ERP/EAM 四接口契约生成、EAM 6 要素校验、0.75 置信度路由、ERP 缺件红线 | 标准库 |

## 二、类职责与关键方法

### RoiCalculator（roi_calculator.py）
- `improvement(metric)` → 相对提升百分比 + 绝对差值（比率类为百分点）。
- `summary_table()` → 6 大指标完整账表，含 `UNKNOWN（演示假设）` 数据性质列。
- `downtime_saving_per_incident()` → 按 MTTR 7.8h→2.6h 与 15,000–30,000 元/h 计算单次减少停机损失。
- `to_json()` → 导出结构化结果供报告引用。

### DataInventory（data_inventory.py）
- `by_directory(dir)` / `directories()` / `total_files()` → 资产查询与统计。
- `processing_pipeline(dir)` → 汇总该目录全部工程探查处理要求（向量库/图谱/接口）。
- `to_json()` → 导出盘点 JSON（含 UNKNOWN 声明）。

### SlangDictionary（slang_dictionary.py）
- `lookup(slang)` → 黑话精确查术语，未命中返回 `None`（不编造）。
- `search(keyword)` / `by_code(code)` → 模糊检索与代码反查（如 ERR04/BF红灯）。
- `export_json()` → 导出《工业黑话与规范术语映射词典 V1.0》。

### ContractGenerator（contract_generator.py）
- `build_confidence_route(score)` → `<0.75` 转人工审核，≥0.75 自动派工。
- `validate_eam_payload(payload)` → 校验 6 大要素完整性 + LOTO 安全首步强制前置。
- `evaluate_erp_stock(stock)` → `local_stock<=0 && is_shortage` 触发备件缺失预警。
- `to_json()` → 导出 4 个接口契约（方法/路径/字段/示例/错误码）。

## 三、运行方式

```bash
cd 工单01_产业认知与架构规格书/02_研发
python roi_calculator.py          # 打印 6 大 ROI 账表
python data_inventory.py          # 打印 8 目录 17 份资产盘点
python slang_dictionary.py        # 打印词典规模与 ERR04 反查
python contract_generator.py      # 打印接口清单与置信度路由
```

## 四、数据合规声明

- 工单原文（第 13 页）红线指标中，指标 4「工单平均流转周期」与指标 6「新员工独立上手周期」原文未给出基线，代码中以 `UNKNOWN（演示假设）` 标注，演示数值 8.5h/90 天**不是母胎真实数据**。
- Scada-LTS 探针数值、ERP 库存、EAM 派工结果均为演示 Mock；真实凭证、xid 全集、网关路径标注 `UNKNOWN`，禁止编造。
- 黑话映射前 4 组来自工单原文示例；其余 31 组为教学演示映射，须由现场《50个故障案例库.md》校准。
- 所有文件均 <300 行、class 封装、类型注解 + 详细中文注释，可直接运行并被 `03_测试/test_*.py` 导入。
