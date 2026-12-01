/* =====================================================================
 * data.js —— 原型 Mock 数据层
 * 作用：为各模块视图提供真实可信的演示数据
 * 数据来源：电气设备维保系统（故障库 / 周点检表 / 备件安全库存表 / 电气安全红线十条）
 *          + 工单 01~05 定义的接口契约（诊断六要素 JSON、SCADA 测点、ERP/EAM 工单）
 * 说明：全部为示例数据，真实生产环境须对接 SCADA-LTS / ERP / EAM
 * ===================================================================== */
const MockData = (() => {

  /* ---------- 1. 当前演示设备 ---------- */
  const device = {
    device_id: 'EQ-PORT-CRANE-03', name: '港口门机 #G03', model: 'GM-20231001',
    component: '主起升机构', site: '山东港口 · 青岛港', site_id: 'East_China',
    run_hours: 18642, install_date: '2023-10-01', status: '报警',
  };

  /* ---------- 2. 诊断会话（ERR04 主场景，工单 03-3） ---------- */
  const diagnosisSession = {
    session_id: 'DS-20261123-0087',
    query: '主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？',
    reporter: '李建国（维修技师）', report_time: '2026-11-20 16:15',
    device,
    // 诊断 Agent 工作流 8 步（工单 03-3 任务 1）
    steps: [
      { key: 'understand', label: '理解故障描述', detail: '已完成 · 识别关键信息汇川变频器、ERR04' },
      { key: 'retrieve',  label: '检索故障知识', detail: '已完成 · 找到相关案例 12 条' },
      { key: 'graph',     label: '获取故障关系', detail: '已完成 · 关联设备：变频器/主起升' },
      { key: 'scada',     label: '获取实时数据', detail: '已完成 · 关键测点正常，触发 ERR04 告警' },
      { key: 'analyze',   label: '综合分析研判', detail: '分析中…' },
      { key: 'repair',    label: '生成维修方案', detail: '' },
      { key: 'safety',    label: '安全校验', detail: '' },
      { key: 'output',    label: '输出诊断结果', detail: '' },
    ],
  };

  /* ---------- 3. 诊断结果（结构化六要素，工单 01 / 03-3） ---------- */
  const diagnosisResult = {
    fault_classification: {
      device_id: 'EQ-PORT-CRANE-03', fault_type: '汇川变频器过流保护触发', fault_code: 'ERR04',
      root_cause: '主起升变频器在启动过程中出现过流，结合实时电流波形和设备负载特征，判断为机械侧卡阻导致的过流保护，建议检查制动器及传动机构。',
    },
    confidence_score: 0.95, risk_level: '中等', urgency_level: 'P1', estimated_hours: '1.0~2.0',
    evidence_sources: [
      { type: 'KB', icon: 'book', color: 'blue', title: '知识库', desc: '12条相关案例', sub: '（相似度 92%）' },
      { type: 'KG', icon: 'share2', color: 'purple', title: '知识图谱', desc: '关联：机械卡阻', sub: '+ 过流保护' },
      { type: 'SCADA', icon: 'activity', color: 'orange', title: 'SCADA数据', desc: '电流 168A', sub: '（超限阈值 150A）' },
      { type: 'SAFETY', icon: 'shieldCheck', color: 'green', title: '安全规程', desc: '需执行 LOTO', sub: '及检修规范' },
    ],
    repair_steps: [
      { order: 1, is_safety: true,  action: '执行安全隔离：断开设备电源，挂牌上锁(LOTO)、验电、放电、接地。' },
      { order: 2, is_safety: false, action: '检查主起升传动机构：查看钢丝绳、滑轮、制动器是否卡滞。' },
      { order: 3, is_safety: false, action: '检查变频器：确认散热、接线及模块状态，必要时更换模块。' },
      { order: 4, is_safety: false, action: '复位设备并试运行，观察电流与运行状态。' },
    ],
    safety_check: { passed: true, desc: '符合安全规程要求', sub: '已进行 LOTO 要求检查，维修步骤无违规项。' },
    related_knowledge: [
      { title: '汇川变频器ERR04故障处理', ver: 'V1.2' },
      { title: '门机主起升常见故障案例', ver: '' },
      { title: '电气安全作业规程', ver: '' },
    ],
  };

  /* 诊断记录（二级页） */
  const diagnosisRecords = [
    { id: 'DS-20261123-0087', device: '港口门机 #G03', fault: '主起升变频器ERR04', confidence: 95, risk: '中等', status: '已生成工单', statusType: 'blue', time: '2026-11-23 16:12' },
    { id: 'DS-20261123-0086', device: '矿用电铲 #W01', fault: '提升机构异响', confidence: 88, risk: '低', status: '已完成', statusType: 'green', time: '2026-11-23 15:40' },
    { id: 'DS-20261123-0085', device: '冶金皮带机 #C07', fault: '电机过流', confidence: 72, risk: '中等', status: '转人工审核', statusType: 'orange', time: '2026-11-23 11:25' },
    { id: 'DS-20261122-0084', device: '港口门机 #G02', fault: '行走电机过温', confidence: 91, risk: '低', status: '已完成', statusType: 'green', time: '2026-11-22 17:08' },
    { id: 'DS-20261122-0083', device: '矿用卡车 #H12', fault: '制动气压低', confidence: 65, risk: '高', status: '转人工审核', statusType: 'orange', time: '2026-11-22 09:31' },
  ];

  /* ---------- 4. SCADA 实时测点（阈值取自周点检表） ---------- */
  const scadaPoints = [
    { key: 'DP_INVERTER_01_CURR', name: '主起升电流', value: 168, unit: 'A', limit: '≤150', status: 'over', color: 'red' },
    { key: 'DP_INVERTER_01_DC_VOLT', name: 'DC母线电压', value: 702, unit: 'V', limit: '510~580', status: 'over', color: 'orange' },
    { key: 'DP_INVERTER_01_FREQ', name: '输出频率', value: 0.0, unit: 'Hz', limit: '0~50', status: 'normal', color: 'green' },
    { key: 'DP_INVERTER_01_TEMP', name: 'IGBT温度', value: 82, unit: '℃', limit: '≤85', status: 'normal', color: 'green' },
    { key: 'DP_MOTOR_01_TEMP', name: '电机绕组温度', value: 63, unit: '℃', limit: '≤70', status: 'normal', color: 'green' },
  ];
  const alarms = [
    { level: 'critical', code: 'ERR04', text: '变频器故障', time: '2026-11-23 16:12:35', status: '未确认' },
    { level: 'major', code: 'WARN', text: 'IGBT 温度接近上限（82℃ / 85℃）', time: '2026-11-23 16:10:02', status: '未确认' },
    { level: 'minor', code: 'INFO', text: '主起升电流短时波动（128A→168A）', time: '2026-11-23 16:05:48', status: '已确认' },
  ];
  const trend24h = {
    current: [88, 92, 95, 101, 98, 110, 125, 132, 128, 135, 140, 148, 155, 162, 168],
    voltage: [540, 545, 548, 552, 550, 558, 565, 572, 580, 590, 610, 640, 680, 700, 702],
    temp:    [58, 59, 60, 62, 63, 65, 68, 70, 73, 75, 77, 79, 80, 81, 82],
  };

  /* ---------- 5. 知识库构建仪表盘（03-1 综合页） ---------- */
  const kbBuild = {
    steps: [
      { label: '数据准备', sub: '已完成' }, { label: '多模态解析', sub: '进行中' },
      { label: '知识抽取', sub: '待开始' }, { label: '知识建库', sub: '待开始' },
      { label: '质量校验', sub: '待开始' }, { label: '发布上线', sub: '待开始' },
    ],
    activeStep: 1, parseProgress: 68,
    parseItems: [
      { label: '文档解析', done: 1248, total: 1856, color: '' },
      { label: '图纸识别', done: 89, total: 120, color: 'green' },
      { label: '表格抽取', done: 234, total: 320, color: 'orange' },
      { label: '知识标注', done: 892, total: 1200, color: 'purple' },
    ],
    etaMin: 8,
    sources: [
      { type: 'PDF', count: 532, unit: '份', color: '#ef4444', icon: 'fileText' },
      { type: 'Word', count: 428, unit: '份', color: '#3b82f6', icon: 'fileText' },
      { type: '图片', count: 186, unit: '张', color: '#f59e0b', icon: 'image' },
      { type: 'CAD', count: 104, unit: '份', color: '#10b981', icon: 'image' },
      { type: '其他', count: 256, unit: '份', color: '#8b5cf6', icon: 'folder' },
    ],
    totalFiles: 1856, totalSize: '约 12.5 GB', accuracy: 98.7, accuracyTarget: '≥95%',
    tableRows: [
      { model: '汇川变频器', param: '输出电压', std: '380V ±10%', method: '万用表测量' },
      { model: 'IGBT模块', param: '结温', std: '≤85℃', method: '红外测温' },
      { model: '主接触器', param: '线圈电压', std: '220V AC', method: '目视检查' },
    ],
    knowledgeTags: [
      { k: '设备', v: '汇川变频器' }, { k: '部件', v: 'IGBT模块' },
      { k: '故障码', v: 'ERR04' }, { k: '故障现象', v: '跳红灯' },
      { k: '故障原因', v: '过流保护' }, { k: '维修方案', v: '更换模块' },
    ],
    sourceTrace: { file: '电气设备维护手册.pdf', section: '第3章 变频器故障处理', page: 'P87-P89' },
    graphBuild: {
      docs: 2156, cases: 500, entities: '12.8万', top3: '94.3%',
      logs: [
        { t: '14:32:18', msg: '开始解析：电气设备维护手册.pdf' },
        { t: '14:32:25', msg: '文档解析完成，提取 1,245 条知识片段' },
        { t: '14:32:30', msg: '知识图谱更新完成，新增 328 个实体、456 条关系' },
      ],
    },
  };

  /* ---------- 6. 文档解析仪表盘（03-1 文档解析） ---------- */
  const docParsing = {
    stats: [
      { label: '文件总数', value: '8,436', icon: 'fileText', color: 'blue', trend: '+12%' },
      { label: '总大小', value: '12.8', unit: 'GB', icon: 'database', color: 'blue', trend: '+8%' },
      { label: '解析成功', value: '7,932', icon: 'checkCircle', color: 'green', sub: '94.1%' },
      { label: '异常文件', value: '504', icon: 'alertTriangle', color: 'orange', sub: '5.9%' },
    ],
    progress: { percent: 84.1, elapsed: '00:12:36', remain: '00:00:48', concurrency: 8, running: true },
    categories: [
      { label: '电气设备管理制度', value: 28.5, color: '#1677ff' },
      { label: '故障案例', value: 24.7, color: '#f59e0b' },
      { label: '点检与保养', value: 18.3, color: '#10b981' },
      { label: '设备台账', value: 12.6, color: '#8b5cf6' },
      { label: '备件管理', value: 8.9, color: '#ef4444' },
      { label: '其他', value: 6.0, color: '#94a3b8' },
    ],
    totalFiles: 8436,
    preview: { name: '汇川变频器用户手册.pdf', category: '设备手册', pages: '1-120', section: '3.2 故障代码说明', tables: 12, images: 48 },
    logs: [
      { state: 'done', title: '任务完成', time: '2025-11-24 10:24:36', detail: '解析耗时：12.5s' },
      { state: 'active', title: '正在解析：变频器维修手册.pdf', time: '2025-11-24 10:24:20', detail: '耗时：18.7s' },
      { state: 'todo', title: '开始解析：电气安全规范.docx', time: '2025-11-24 10:24:15', detail: '' },
    ],
    tasks: [
      { id: 'ASSET-20251124-0001', name: '电气安全红线十条.md', format: 'Markdown', size: '256 KB', category: '安全规范', status: '解析成功', statusType: 'success', cost: '2.1s' },
      { id: 'ASSET-20251124-0002', name: '50个故障案例库.pdf', format: 'PDF', size: '12.5 MB', category: '故障案例', status: '解析成功', statusType: 'success', cost: '23.6s' },
      { id: 'ASSET-20251124-0003', name: '设备点检表.xlsx', format: 'Excel', size: '348 KB', category: '点检表', status: '解析成功', statusType: 'success', cost: '1.8s' },
      { id: 'ASSET-20251124-0004', name: '电气原理图.dwg', format: 'CAD', size: '2.3 MB', category: '图纸', status: '解析异常', statusType: 'error', cost: '120.0s' },
      { id: 'ASSET-20251124-0005', name: '应急预案.pdf', format: 'PDF', size: '892 KB', category: '应急预案', status: '解析成功', statusType: 'success', cost: '3.7s' },
    ],
    totalRecords: 8436,
  };

  /* ---------- 7. 多模态识别（03-1 图纸/表格识别） ---------- */
  const multimodal = {
    stats: [
      { label: '识别文件数', value: '8', unit: '个', icon: 'fileText', color: 'blue' },
      { label: '识别成功率', value: '98.5', unit: '%', icon: 'checkCircle', color: 'green', trend: '↑1.2%' },
      { label: '处理耗时', value: '2.8', unit: 'min', icon: 'clock', color: 'blue' },
      { label: '需人工复核', value: '1', unit: '个', icon: 'alertTriangle', color: 'orange' },
    ],
    components: [
      { code: 'QF', name: '断路器', func: '短路保护、过载保护', relation: 'L1-L3 → KM' },
      { code: 'KM', name: '交流接触器', func: '控制电机通断', relation: 'QF → KM' },
      { code: 'FR', name: '热继电器', func: '电机过载保护', relation: 'KM → FR' },
      { code: 'U1', name: '变频器', func: '调速控制', relation: 'PLC → U1' },
      { code: 'PLC', name: '可编程控制器', func: '逻辑控制', relation: 'U1 → PLC' },
    ],
    connections: [
      { from: 'L1-L3', to: 'QF', type: '主回路', desc: '三相电源输入' },
      { from: 'QF', to: 'KM', type: '主回路', desc: '断路器输出至接触器' },
      { from: 'KM', to: 'FR', type: '主回路', desc: '接触器输出至热继电器' },
      { from: 'FR', to: 'M', type: '主回路', desc: '热继电器保护电机' },
      { from: 'PLC', to: 'KM', type: '控制回路', desc: 'PLC 控制接触器线圈' },
    ],
    jsonText: '{\n  "diagram_id": "DIAG-20251124-001",\n  "components": [ ... ],\n  "connections": [ ... ],\n  "summary": "本图为电机控制回路图，通过PLC控制接触器KM..."\n}',
    tableResult: [
      { no: 1, param: '额定电压', value: '380', unit: 'V', note: '三相交流' },
      { no: 2, param: '额定功率', value: '55', unit: 'kW', note: '电机功率' },
      { no: 3, param: '额定电流', value: '112', unit: 'A', note: '额定电流值' },
      { no: 4, param: '绝缘等级', value: 'F级', unit: '-', note: '绝缘等级' },
    ],
    quality: { score: 98.5, level: '优秀', desc: '关键元器件识别准确，结构关系完整', reviewCount: 1, reviewDesc: '图纸中 PLC 与外部设备连接关系' },
  };

  /* ---------- 8. 知识抽取驾驶舱（03-1 知识抽取） ---------- */
  const extraction = {
    steps: [
      { label: '数据准备', sub: '已完成' }, { label: '文档解析', sub: '已完成' },
      { label: '知识抽取', sub: '进行中' }, { label: '知识建库', sub: '待开始' },
      { label: '质量校验', sub: '待开始' }, { label: '发布上线', sub: '待开始' },
    ],
    activeStep: 2,
    overview: { percent: 72, processed: 122, total: 168, items: 8736, remain: '00:12:35' },
    effect: [
      { label: '设备', value: '1,245', unit: '条', icon: 'cpu', color: 'blue' },
      { label: '故障案例', value: '3,672', unit: '条', icon: 'wrench', color: 'green' },
      { label: '安全规范', value: '892', unit: '条', icon: 'shieldCheck', color: 'purple' },
      { label: '备件信息', value: '1,927', unit: '条', icon: 'box', color: 'orange' },
    ],
    cases: [
      { id: 'c1', title: '汇川变频器ERR04故障案例', active: true },
      { id: 'c2', title: '西门子PLC通讯故障案例' },
      { id: 'c3', title: '电机过载保护案例' },
      { id: 'c4', title: '传感器误报处理案例' },
      { id: 'c5', title: '变频器过流故障案例' },
    ],
    fields: [
      { k: 'device_type', v: '变频器' },
      { k: 'device_id', v: 'INV-VC300' },
      { k: 'fault_code', v: 'ERR04' },
      { k: 'fault_symptom', v: '设备启动不了，红灯报警' },
      { k: 'root_cause', v: 'IGBT模块异常或过流保护' },
      { k: 'repair_action', v: '检查驱动模块并更换IGBT' },
      { k: 'safety_requirement', v: '断电挂牌，放电后操作' },
    ],
    confidence: 98.5,
    quality: {
      complete: 98.5, target: 95, entityAcc: 97.2, relationAcc: 95.8, normalizeRate: 98.1,
      trend: [95, 95.8, 96.2, 96.8, 97.1, 97.6, 98.0, 98.5],
    },
    cleanBefore: '{\n  "device_id": "INV-VC300",\n  "fault_code": "ERR04",\n  "fault_symptom": "启动不了",\n  ...\n}',
    cleanAfter: '{\n  "device_id": "INV-VC300",\n  "fault_code": "ERR04",\n  "fault_symptom": "设备启动不了",\n  "needs_review": false,\n  ...\n}',
    reviews: [
      { field: 'spare_part_no', issue: '备件编码缺失', status: '待审核' },
      { field: 'safety_requirement', issue: '安全要求不明确', status: '待审核' },
    ],
    reviewPending: 2,
  };

  /* ---------- 9. 语义分块与向量库（03-1 语义分块） ---------- */
  const chunking = {
    steps: [
      { label: '数据准备', sub: '已完成' }, { label: '文档解析', sub: '已完成' },
      { label: '知识抽取', sub: '已完成' }, { label: '语义分块', sub: '进行中' },
      { label: '向量入库', sub: '待开始' }, { label: '版本发布', sub: '待开始' },
    ],
    activeStep: 3,
    stats: [
      { label: '待处理文档', value: '156', unit: '个', icon: 'fileText', color: 'blue' },
      { label: '生成 Chunk 数', value: '48,732', unit: '个', icon: 'box', color: 'blue' },
      { label: '向量化进度', value: '68.5', unit: '%', icon: 'database', color: 'green', progress: 68.5 },
      { label: '预计完成时间', value: '00:12:30', icon: 'clock', color: 'blue' },
    ],
    strategyCompare: {
      labels: ['设备/故障问题', '安全规程问答', '维修步骤查询'],
      groups: [
        { name: '固定切块', color: '#1677ff', data: [78.2, 72.1, 75.6] },
        { name: '语义锚点切块', color: '#f59e0b', data: [86.7, 80.3, 82.9] },
        { name: 'Parent-Child切块', color: '#10b981', data: [89.5, 84.7, 87.1] },
      ],
    },
    tree: [
      { label: '汇川变频器', icon: 'cpu', children: [
        { label: '故障案例 (10)', icon: 'folder', children: [
          { label: 'CASE-001-ERR04', active: true }, { label: 'CASE-002-ERR06' }, { label: 'CASE-003-过流报警' },
        ] },
        { label: '维修规程 (8)', icon: 'folder' },
        { label: '安全规范 (6)', icon: 'folder' },
      ] },
    ],
    chunkDetail: {
      id: 'CHK_20251124_0001', confidence: 0.98, title: '【故障案例】汇川变频器 ERR04 故障',
      symptom: '设备运行中出现ERR04报警，变频器红灯，设备无法启动。',
      rootCause: 'IGBT模块异常或过流保护。',
      repairSteps: '1. 检查电源及散热；2. 更换IGBT模块；3. 复位并测试。',
      safety: '断电、挂牌、验电、放电、接地。',
      source: '50个工厂常见电气故障案例库.md  第3页',
    },
    buildTasks: [
      { label: '语义锚点识别', percent: 100, time: '00:00:12', state: 'done' },
      { label: '层级分块处理', percent: 100, time: '00:00:20', state: 'done' },
      { label: '向量化编码', percent: 68.5, time: '00:00:35', state: 'active' },
      { label: '数据入库', state: 'todo' },
      { label: '索引更新', state: 'todo' },
    ],
    vectorStats: { totalChunks: '48,732', size: '8.6 GB', entities: '12,846', indexType: 'HNSW', filters: ['设备', '部件', '故障码', '章节'] },
    versions: [
      { ver: 'v1.0.0', time: '2025-11-24 10:30', chunks: '48,732' },
      { ver: 'v0.9.0', time: '2025-11-23 16:20', chunks: '46,189' },
      { ver: 'v0.8.0', time: '2025-11-22 14:15', chunks: '42,760' },
    ],
  };

  /* ---------- 10. 知识图谱（03-1 / 03-2） ---------- */
  const graph = {
    stats: {
      entities: { value: 12846, delta: '+12%' }, relations: { value: 48732, delta: '+18%' },
      types: { value: 6, label: '类' }, coverage: { value: 98.7, unit: '%' },
    },
    nodes: [
      { id: 'inv', label: '汇川变频器', x: 50, y: 50, r: 40, color: '#1677ff', type: '设备' },
      { id: 'err04', label: 'ERR04', x: 50, y: 12, r: 28, color: '#8b5cf6', type: '故障码' },
      { id: 'igbt', label: 'IGBT模块', x: 15, y: 32, r: 28, color: '#10b981', type: '部件' },
      { id: 'manual', label: '维修手册', x: 22, y: 78, r: 26, color: '#0ea5e9', type: '维修措施' },
      { id: 'loto', label: 'LOTO安全规程', x: 50, y: 88, r: 28, color: '#10b981', type: '安全要求' },
      { id: 'oc', label: '过流保护', x: 82, y: 32, r: 28, color: '#f59e0b', type: '原因' },
      { id: 'spare', label: '更换备件\n(SP-INV-IGBT-03)', x: 80, y: 78, r: 28, color: '#ef4444', type: '备件' },
    ],
    edges: [
      { from: 'err04', to: 'inv', label: '对应' }, { from: 'igbt', to: 'inv', label: '包含' },
      { from: 'manual', to: 'inv', label: '参考' }, { from: 'loto', to: 'inv', label: '要求' },
      { from: 'inv', to: 'oc', label: '可能原因' }, { from: 'inv', to: 'spare', label: '备件' },
    ],
    legend: [
      { label: '设备', color: '#1677ff' }, { label: '部件', color: '#10b981' },
      { label: '故障码', color: '#8b5cf6' }, { label: '原因', color: '#f59e0b' },
      { label: '维修措施', color: '#0ea5e9' }, { label: '备件', color: '#ef4444' },
      { label: '安全要求', color: '#16a34a' },
    ],
    relationDist: [
      { label: '设备-故障', value: 35.2, color: '#1677ff' }, { label: '设备-部件', value: 28.6, color: '#10b981' },
      { label: '故障-原因', value: 20.1, color: '#f59e0b' }, { label: '设备-维修', value: 16.1, color: '#8b5cf6' },
    ],
    trend30: {
      labels: ['10/22', '10/25', '10/28', '10/31', '11/03', '11/06', '11/09', '11/12', '11/15', '11/18', '11/21', '11/24'],
      entities: [8200, 8800, 9400, 9900, 10500, 11000, 11500, 11900, 12200, 12500, 12700, 12846],
      relations: [30000, 32500, 35000, 37500, 40000, 42000, 44000, 45500, 46800, 47600, 48200, 48732],
    },
    buildTasks: [
      { id: 'KG-20251112-001', time: '11-12 14:30', source: 'GitHub', status: '成功' },
      { id: 'KG-20251105-001', time: '11-05 16:20', source: '维护文档', status: '成功' },
      { id: 'KG-20251028-001', time: '10-28 10:15', source: '设备台账', status: '成功' },
    ],
    queryExample: { input: '汇川变频器 ERR04 如何处理？', results: 5 },
    queryResults: [
      { title: '汇川变频器-ERR04-故障处理方案', tags: ['设备', '故障码'], snippet: '故障现象：变频器红灯，显示ERR04…\n处理方案：检查IGBT模块、散热系统…', icon: 'cpu', color: 'blue' },
      { title: 'IGBT模块-过流保护', tags: ['部件', '原因'], snippet: '可能原因：过流、散热不良、负载异常…', icon: 'circuitBoard', color: 'green' },
      { title: '维修安全要求-LOTO', tags: ['安全规程'], snippet: '作业前必须断电、挂牌、验电、放电…', icon: 'shieldCheck', color: 'orange' },
    ],
  };

  /* ---------- 11. 智能检索（03-2） ---------- */
  const retrieval = {
    question: '主起升汇川变频器跳红灯报04，设备启动不了，怎么处理？',
    queryCount: '27 / 200',
    recognition: [
      { label: '设备类型', value: '汇川变频器', icon: 'cpu', color: 'blue' },
      { label: '故障代码', value: 'ERR04', icon: 'alertTriangle', color: 'red' },
      { label: '部位', value: '主起升设备', icon: 'mapPin', color: 'blue' },
      { label: '关键词', value: '跳红灯、启动不了', icon: 'tag', color: 'orange' },
      { label: '关联模块', value: 'IGBT模块', icon: 'circuitBoard', color: 'purple' },
    ],
    effect: { docs: 156, recall: 95.2, recallDelta: '↑12%', cost: '1.8s', enhanced: true },
    filters: { model: 'HD1000', code: 'ERR04', type: '全部', time: '全部', enhanced: true },
    results: [
      { type: '故障案例', title: '汇川变频器 ERR04 故障处理方法', rel: '高相关', relType: 'red', src: '设备维修案例库', sim: 0.98, date: '2025-10-20', snippet: '汇川变频器ERR04通常为IGBT模块过流或过热导致，需检查模块、散热及负载情况…' },
      { type: '维修手册', title: 'HD1000变频器常见故障及处理', rel: '高相关', relType: 'red', src: '汇川技术手册', sim: 0.95, date: '2025-09-15', snippet: 'ERR04：IGBT模块故障，检查驱动电路及散热系统，通讯故障…' },
      { type: '安全规程', title: '工业变频器安全维修规程', rel: '相关', relType: 'orange', src: '安全规程', sim: 0.91, date: '2025-08-01', snippet: '维修前必须执行LOTO，确认电源断开、验电、放电。故障维修…' },
      { type: '故障案例', title: '门机主起升变频器过流故障排查', rel: '高相关', relType: 'red', src: '港口设备案例库', sim: 0.89, date: '2025-07-10', snippet: '门机主起升变频器过流故障，多因机械卡阻或IGBT异常…' },
      { type: '技术文档', title: 'IGBT模块失效模式与检测方法', rel: '相关', relType: 'orange', src: '技术资料', sim: 0.82, date: '2025-06-20', snippet: 'IGBT模块失效模式包括过流、过热、短路，检测方法…' },
    ],
    resultTabs: [
      { key: 'all', label: '全部', count: 12, active: true }, { key: 'case', label: '故障案例', count: 5 },
      { key: 'manual', label: '维修手册', count: 4 }, { key: 'safety', label: '安全规程', count: 2 }, { key: 'tech', label: '技术文档', count: 1 },
    ],
    graphLinks: ['故障代码→设备', '故障代码→模块', '故障代码→原因', '故障代码→处理方案'],
    recommendCase: { title: '门机主起升变频器\nERR04故障处理案例', sim: '94.7%', snippet: '故障现象：主起升变频器报04…\n处理方案：更换IGBT模块…' },
    summary: '本次检索结合工业知识和短代码理解，已定位到：汇川变频器 ERR04 故障，主要原因可能为 IGBT 模块过流或过热，建议检查散热、负载及模块状态，并参照安全规程进行维修。',
  };

  /* ---------- 12. 工单详情（03-4） ---------- */
  const workOrder = {
    wo_id: 'WO20261124-000123', status: '进行中',
    created: '2026-11-24 09:32:18', eta: '2026-11-24 18:00:00',
    device_name: '港口门机', device_no: 'GM-20231001',
    fault_phenomenon: '主起升变频器ERR04报警，设备无法启动',
    stages: [
      { label: '诊断分析', sub: '09:32 完成', state: 'done' }, { label: '生成工单', sub: '09:35 完成', state: 'done' },
      { label: '查询备件', sub: '09:37 完成', state: 'done' }, { label: '派工执行', sub: '进行中', state: 'active' },
      { label: '维修完成', sub: '', state: 'todo' }, { label: '结果回填', sub: '', state: 'todo' }, { label: '知识沉淀', sub: '', state: 'todo' },
    ],
    diagnosis: { confidence: 98, root: '汇川变频器驱动板故障（ERR04）', advice: '更换IGBT模块并检查散热' },
    flow: [
      { label: '诊断分析', state: 'done', icon: 'checkCircle' }, { label: 'ERP查询', state: 'done', icon: 'database' },
      { label: '派工匹配', state: 'active', icon: 'users' }, { label: '创建工单', state: 'todo', icon: 'fileText' },
      { label: '执行维修', state: 'todo', icon: 'wrench' }, { label: '结果回填', state: 'todo', icon: 'checkCircle' },
    ],
    spare: { name: 'IGBT模块', part_no: 'SP-INV-IGBT-03', local: 12, bin: '东营仓', status: '有库存', available: ['华东仓', '华南仓'] },
    staff: { name: '王强', level: '高级技师', tags: ['变频器维修', '港口设备'], load: '2/5（较空闲）' },
    eam: { eam_no: 'EAM20261124-00876', erp_no: 'ERP20261124-00432', status: '已创建' },
    repairTips: ['断电、挂牌、验电，确保安全', '检查变频器IGBT模块，更换备件', '检查散热与接线，恢复运行测试'],
    safety: { passed: true, desc: '符合LOTO安全规程及操作规范' },
    progress: [
      { time: '09:32', text: '诊断完成：根因明确，建议更换IGBT模块', state: 'done' },
      { time: '09:35', text: 'ERP查询：本地有库存，数量12件', state: 'done' },
      { time: '09:37', text: '派工匹配：推荐技师 王强，预计到达 30 分钟', state: 'done' },
      { time: '10:05', text: '维修开始：已到达现场，开始更换备件', state: 'active' },
      { time: '--:--', text: '维修完成：等待结果回填', state: 'todo' },
    ],
    related: [{ name: '诊断报告', icon: 'fileText', color: 'blue' }, { name: '维修方案', icon: 'wrench', color: 'orange' }, { name: 'EAM工单', icon: 'fileCheck', color: 'green' }, { name: 'ERP备件', icon: 'box', color: 'purple' }, { name: '知识案例', icon: 'book', color: 'blue' }],
    // 处理过程 Tab
    processLog: [
      { time: '2026-11-24 09:32:18', actor: '诊断Agent', action: '完成故障诊断，输出根因与维修建议', type: 'blue' },
      { time: '2026-11-24 09:35:02', actor: '系统', action: '自动生成维修工单 WO20261124-000123', type: 'green' },
      { time: '2026-11-24 09:37:45', actor: 'ERP接口', action: '查询备件 SP-INV-IGBT-03，本地库存 12 件', type: 'green' },
      { time: '2026-11-24 09:38:10', actor: '派工引擎', action: '匹配技师 王强（技能匹配度 96%）', type: 'blue' },
      { time: '2026-11-24 10:05:30', actor: '王强', action: '到达现场，开始执行维修作业', type: 'orange' },
    ],
    relatedDocs: [
      { name: '故障诊断报告.pdf', size: '1.2 MB', type: '诊断报告', time: '09:32' },
      { name: '维修方案-ERR04.docx', size: '356 KB', type: '维修方案', time: '09:33' },
      { name: '电气原理图.dwg', size: '2.3 MB', type: '图纸', time: '09:33' },
      { name: 'LOTO安全作业票.pdf', size: '128 KB', type: '安全规程', time: '09:40' },
      { name: '备件出库单-SP-INV-IGBT-03.pdf', size: '96 KB', type: '备件', time: '10:02' },
    ],
    knowledgeSink: [
      { title: '汇川变频器ERR04故障处理案例', type: '故障案例', status: '待审核', statusType: 'orange', desc: '由本次工单自动沉淀，含根因/维修步骤/备件清单' },
      { title: 'IGBT模块更换标准作业指导', type: '维修规程', status: '已入库', statusType: 'green', desc: '已关联至知识库 v1.0.0，支持检索召回' },
      { title: '门机主起升过流故障特征库', type: '故障特征', status: '已入库', statusType: 'green', desc: '沉淀 SCADA 电流波形特征，用于相似案例匹配' },
    ],
  };

  /* 工单列表（二级页） */
  const workOrderList = [
    { wo: 'WO20261124-000123', device: '港口门机 #G03', fault: '主起升变频器ERR04报警', status: '进行中', statusType: 'blue', assignee: '王强', priority: 'P1', created: '2026-11-24 09:32' },
    { wo: 'WO20261124-000122', device: '港口门机 #G02', fault: '行走电机过温报警', status: '待派工', statusType: 'orange', assignee: '-', priority: 'P2', created: '2026-11-24 08:15' },
    { wo: 'WO20261123-000121', device: '矿用电铲 #W01', fault: '提升钢丝绳磨损超标', status: '已完成', statusType: 'green', assignee: '李建国', priority: 'P2', created: '2026-11-23 16:40' },
    { wo: 'WO20261123-000120', device: '冶金皮带机 #C07', fault: '跑偏开关误动作', status: '待审核', statusType: 'purple', assignee: '王强', priority: 'P3', created: '2026-11-23 14:02' },
    { wo: 'WO20261123-000119', device: '港口门机 #G05', fault: '变幅制动器异常', status: '已关闭', statusType: 'gray', assignee: '李建国', priority: 'P1', created: '2026-11-23 10:20' },
  ];

  /* ---------- 13. 总览驾驶舱 & 运维监控 ---------- */
  const overview = {
    kpis: [
      { label: '今日诊断', value: 128, unit: '次', icon: 'activity', color: 'blue', trend: '+12%', up: true },
      { label: '诊断准确率', value: 94.3, unit: '%', icon: 'target', color: 'green', trend: '+1.8%', up: true },
      { label: '活跃工单', value: 36, unit: '单', icon: 'fileText', color: 'orange', trend: '+5', up: true },
      { label: '在线设备', value: 3246, unit: '/32,000', icon: 'cpu', color: 'blue', trend: '98.6%', up: true },
      { label: '平均 MTTR', value: 2.1, unit: 'h', icon: 'clock', color: 'purple', trend: '-0.4h', up: true },
      { label: '低置信转人工', value: 17, unit: '次', icon: 'user', color: 'red', trend: '-3', up: true },
    ],
    alarmSummary: { critical: 3, major: 8, minor: 21 },
    weekTrend: {
      labels: ['11/18', '11/19', '11/20', '11/21', '11/22', '11/23', '11/24'],
      diagnosis: [92, 105, 118, 96, 132, 140, 128], accuracy: [92.5, 93.1, 93.6, 93.0, 93.8, 94.0, 94.3],
    },
    bases: [
      { name: '华东基地', total: 12400, online: 12240, alarm: 2, color: '#1677ff' },
      { name: '华南基地', total: 11200, online: 11080, alarm: 1, color: '#10b981' },
      { name: '西南基地', total: 8400, online: 8146, alarm: 0, color: '#f59e0b' },
    ],
    todos: [
      { type: '待审批工单', count: 8, color: 'orange' }, { type: '待审核知识', count: 12, color: 'blue' },
      { type: '低置信转人工', count: 17, color: 'red' }, { type: '备件缺件预警', count: 3, color: 'red' },
    ],
    services: [
      { name: 'Agent 服务 (LangGraph)', status: 'ok', detail: '运行中' },
      { name: 'vLLM 推理 (Qwen-72B)', status: 'ok', detail: 'GPU 78%' },
      { name: '向量库 Milvus', status: 'ok', detail: '运行中' },
      { name: '图谱 Neo4j', status: 'ok', detail: '运行中' },
      { name: 'SCADA-LTS 网关', status: 'warn', detail: '延迟 1.2s' },
      { name: 'ERP 接口', status: 'ok', detail: '运行中' },
      { name: 'EAM 接口', status: 'ok', detail: '运行中' },
      { name: 'Redis 缓存', status: 'ok', detail: '命中率 68%' },
    ],
  };
  const opsMetrics = [
    { label: '日请求量', value: 12480, unit: '次', icon: 'activity', color: 'blue' },
    { label: '成功率', value: 99.2, unit: '%', icon: 'check', color: 'green' },
    { label: 'p95 时延', value: 3.2, unit: 's', icon: 'clock', color: 'orange' },
    { label: 'Token 成本', value: 486, unit: '元/日', icon: 'zap', color: 'purple' },
    { label: '缓存命中率', value: 68, unit: '%', icon: 'database', color: 'blue' },
    { label: '安全拦截', value: 23, unit: '次', icon: 'shield', color: 'red' },
    { label: '低置信转人工', value: 17, unit: '次', icon: 'user', color: 'orange' },
    { label: '注入攻击防御', value: 100, unit: '%', icon: 'shieldCheck', color: 'green' },
  ];
  const modelDeploy = [
    { name: 'Qwen-72B', role: '中心模型', quant: 'FP8', gpu: 'A100 ×2', health: 'ok', tps: 312 },
    { name: 'Qwen-14B', role: '边缘模型', quant: 'INT4', gpu: '边缘 GPU', health: 'ok', tps: 58 },
    { name: 'bge-large-zh', role: '向量嵌入', quant: 'FP16', gpu: 'CPU/GPU', health: 'ok', tps: 1240 },
  ];
  const badcases = [
    { id: 'BC-1124-03', scene: 'ERR02 被误召回为 ERR04', type: '推理层', severity: '中', status: '已修复', date: '11-24' },
    { id: 'BC-1124-02', scene: '低置信 0.71 未转人工', type: '状态层', severity: '高', status: '已修复', date: '11-24' },
    { id: 'BC-1123-07', scene: '维修步骤缺失 LOTO 首步', type: '安全层', severity: '高', status: '已修复', date: '11-23' },
    { id: 'BC-1123-05', scene: 'ERP 超时仍假定库存充足', type: '工具层', severity: '中', status: '已修复', date: '11-23' },
    { id: 'BC-1122-09', scene: '越权尝试创建工单未告警', type: '权限层', severity: '高', status: '已修复', date: '11-22' },
  ];

  /* ---------- 14. 部署架构分层（工单 04 部署架构图） ---------- */
  const archLayers = [
    { label: '多端', sub: '用户访问', icon: 'users', cells: [
      { t: 'PC端', s: 'Web门户', icon: 'monitor' }, { t: 'PAD端', s: '现场巡检', icon: 'monitor' },
      { t: '手机端', s: '微信小程序/APP', icon: 'messageSquare' }, { t: '语音交互', s: '语音报障', icon: 'mic' },
      { t: '拍照上传', s: '故障识别', icon: 'camera' },
    ], note: ['三大生产基地：华东/华南/西南', '内网访问，跨基地互联', '支持离线模式'] },
    { label: '业务应用', sub: '智能运维', icon: 'layers', cells: [
      { t: '智能故障诊断', s: '(03-3)', icon: 'activity' }, { t: '智能工单管理', s: '(03-4)', icon: 'fileText' },
      { t: '知识检索问答', s: '(03-2)', icon: 'search' }, { t: '设备知识管理', s: '(03-1)', icon: 'book' },
      { t: '运维数据分析', s: '(可视化)', icon: 'barChart' },
    ] },
    { label: 'AI能力层', sub: '核心引擎', icon: 'bot', cells: [
      { t: '工业诊断Agent', s: '', icon: 'bot', hi: true }, { t: '工业增强 RAG', s: '', icon: 'search' },
      { t: '知识图谱', s: 'Neo4j', icon: 'share2' }, { t: '多模态解析', s: 'MinerU + VLM', icon: 'fileSearch' },
      { t: '安全校验', s: 'LOTO', icon: 'shieldCheck' },
    ] },
    { label: '数据层', sub: '知识底座', icon: 'database', cells: [
      { t: '向量知识库', s: 'Milvus/Qdrant', icon: 'database' }, { t: '图数据库', s: 'Neo4j', icon: 'share2' },
      { t: '结构化知识库', s: 'MySQL', icon: 'database' }, { t: '非结构化存储', s: 'MongoDB', icon: 'folder' },
      { t: '缓存加速', s: 'Redis', icon: 'zap' },
    ] },
    { label: '基础设施层', sub: '私有化部署', icon: 'server', custom: 'infra' },
    { label: '外部系统', sub: '业务集成', icon: 'network', cells: [
      { t: 'SCADA', s: '实时数据', icon: 'activity' }, { t: 'ERP', s: '备件库存', icon: 'box' },
      { t: 'EAM', s: '工单管理', icon: 'wrench' }, { t: '消息通知', s: '短信/企微', icon: 'messageSquare' },
      { t: '企业身份认证', s: 'LDAP/AD', icon: 'shieldCheck' },
    ] },
    { label: '运行保障层', sub: '安全可靠', icon: 'shieldCheck', cells: [
      { t: '安全控制', s: '', icon: 'lock', items: ['权限管理', '操作审计', '数据加密'] },
      { t: '高可用保障', s: '', icon: 'checkCircle', items: ['多副本部署', '自动备份', '故障恢复'] },
      { t: '监控运维', s: '', icon: 'monitor', items: ['Prometheus监控', '告警通知', '日志管理'] },
      { t: '容灾备份', s: '', icon: 'database', items: ['数据备份', '版本回滚', '应急预案'] },
      { t: '网络适配', s: '', icon: 'globe', items: ['多网络环境', '断网容错', '离线可用'] },
    ] },
  ];
  const archInfra = {
    container: { title: '容器化部署（Docker + K8s）', services: [
      { t: '大模型服务', s: 'Qwen / Llama' }, { t: 'RAG服务', s: '检索增强' },
      { t: 'Agent服务', s: '智能决策' }, { t: '业务服务', s: '工单/派工' },
    ] },
    gpu: { title: 'GPU推理加速', name: 'NVIDIA', spec: '(48GB+)' },
    ha: { title: '高可用架构', items: ['多机部署·负载均衡', '自动故障切换'] },
  };

  /* ---------- 15. 备件清单 / 设备台账（真实数据） ---------- */
  const spareParts = [
    { no: 'SP-INV-IGBT-03', name: 'IGBT模块 FF450R12KE4', brand: '英飞凌', stock: 1, safety: 1, abc: 'A' },
    { no: 'SP-BRK-NSX100', name: '塑壳断路器 NSX100F TMD100 3P3D', brand: '施耐德', stock: 2, safety: 1, abc: 'B' },
    { no: 'SP-CTR-LC1D18', name: '交流接触器 LC1D18M7（AC220V 线圈）', brand: '施耐德', stock: 8, safety: 3, abc: 'B' },
    { no: 'SP-TH-LRD16', name: '热继电器 LRD16（10~13A）', brand: '施耐德', stock: 6, safety: 2, abc: 'C' },
    { no: 'SP-VFD-G120', name: '变频器 SINAMICS G120 5.5kW', brand: '西门子', stock: 1, safety: 1, abc: 'A' },
    { no: 'SP-PLC-CPU1214', name: 'PLC CPU S7-1200 CPU1214C', brand: '西门子', stock: 1, safety: 1, abc: 'A' },
    { no: 'SP-PWR-DR120', name: '开关电源 DR-120-24（24V/5A）', brand: '明纬', stock: 4, safety: 2, abc: 'B' },
    { no: 'SP-BRG-6208', name: '深沟球轴承 6208-2Z', brand: 'SKF', stock: 4, safety: 2, abc: 'B' },
    { no: 'SP-MOT-YE3-132', name: '三相异步电机 YE3-132M-4 7.5kW', brand: '皖南电机', stock: 1, safety: 1, abc: 'A' },
    { no: 'SP-FUSE-RT16', name: '熔断器+熔芯 RT16-32A', brand: '国标', stock: 10, safety: 4, abc: 'C' },
  ];
  const deviceList = [
    { id: 'EQ-PORT-CRANE-03', name: '港口门机 #G03', base: '华东/青岛港', status: '报警', alarm: 'ERR04' },
    { id: 'EQ-PORT-CRANE-02', name: '港口门机 #G02', base: '华东/青岛港', status: '运行', alarm: '-' },
    { id: 'EQ-MINE-SHOVEL-01', name: '矿用电铲 #W01', base: '西南/攀枝花', status: '运行', alarm: '-' },
    { id: 'EQ-METAL-CONV-07', name: '冶金皮带机 #C07', base: '华南/湛江', status: '停机', alarm: '计划检修' },
    { id: 'EQ-PORT-CRANE-05', name: '港口门机 #G05', base: '华东/青岛港', status: '运行', alarm: '-' },
    { id: 'EQ-MINE-HAUL-12', name: '矿用卡车 #H12', base: '西南/攀枝花', status: '运行', alarm: '-' },
  ];

  // 暴露数据
  return {
    device, diagnosisSession, diagnosisResult, diagnosisRecords, scadaPoints, alarms, trend24h,
    kbBuild, docParsing, multimodal, extraction, chunking, graph, retrieval,
    workOrder, workOrderList, overview, opsMetrics, modelDeploy, badcases,
    archLayers, archInfra, spareParts, deviceList,
  };
})();
