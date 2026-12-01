/* =====================================================================
 * views.js —— 核心模块视图渲染层
 * 作用：将 MockData + Charts + UI 组件组装为核心页面 HTML 字符串
 * 覆盖：总览 / 智能诊断(+记录) / 智能检索 / 工单管理(+列表) / 设备监控 / 部署运维 / 系统设置
 * 说明：知识库子模块在 views-kb.js；交互通过 data-* 属性由 app.js 统一绑定
 * ===================================================================== */
const Views = (() => {
  const I = Icons.icon, C = Charts, U = UI, D = MockData;
  const colorBg = { blue: ['var(--c-primary-bg)', 'var(--c-primary)'], green: ['var(--c-success-bg)', 'var(--c-success)'], orange: ['var(--c-warning-bg)', '#d97706'], red: ['var(--c-danger-bg)', 'var(--c-danger)'], purple: ['#f3eeff', '#7c3aed'] };
  const mDot = (color, icon, size = 13) => { const [bg, fg] = colorBg[color] || colorBg.blue; return `<div class="metric__dot" style="background:${bg};color:${fg}">${I(icon, size)}</div>`; };

  /* =================================================================
   * 视图 1：总览驾驶舱（首页）
   * ================================================================= */
  function renderOverview() {
    const o = D.overview;
    const weekChart = C.lineChart({
      width: 720, height: 230, labels: o.weekTrend.labels,
      series: [
        { name: '诊断量', data: o.weekTrend.diagnosis, color: '#1677ff', showDots: true },
        { name: '准确率', data: o.weekTrend.accuracy.map(v => v * 1.4), color: '#10b981' },
      ],
    });
    const baseBars = o.bases.map(b => {
      const rate = ((b.online / b.total) * 100).toFixed(1);
      return `<div class="mb-12"><div class="flex justify-between fs-13"><span><b>${b.name}</b> <span class="text-3">${b.online.toLocaleString()}/${b.total.toLocaleString()}</span></span><span class="text-3">在线率 ${rate}%</span></div>
        <div class="progress mt-8"><span style="width:${rate}%;background:linear-gradient(90deg,${b.color},${b.color}cc)"></span></div></div>`;
    }).join('');
    const alarmPanel = `
      <div class="grid g-3 mb-16">
        <div class="metric"><div class="metric__top">${mDot('red', 'alertTriangle')}<span class="text-2 fs-12">紧急</span></div><div class="metric__val" style="color:#ef4444">${o.alarmSummary.critical}</div></div>
        <div class="metric"><div class="metric__top">${mDot('orange', 'alertTriangle')}<span class="text-2 fs-12">重要</span></div><div class="metric__val" style="color:#f59e0b">${o.alarmSummary.major}</div></div>
        <div class="metric"><div class="metric__top">${mDot('blue', 'alertCircle')}<span class="text-2 fs-12">一般</span></div><div class="metric__val" style="color:#0ea5e9">${o.alarmSummary.minor}</div></div>
      </div>
      ${D.alarms.map(a => `<div class="alarm-row alarm-row--${a.level}">
        <span class="tag tag--${a.level === 'critical' ? 'red' : a.level === 'major' ? 'orange' : 'blue'}">${a.code}</span>
        <div style="flex:1"><div class="fs-13"><b>${a.text}</b></div><div class="fs-11 text-3">${a.time} · ${a.status}</div></div>${I('chevronRight', 16)}</div>`).join('')}`;
    const todos = o.todos.map(t => `<div class="flex justify-between items-center mb-12"><span class="flex items-center gap-10">${U.tag(t.count, t.color)}<span class="fs-13">${t.type}</span></span><span class="fs-12 text-3" style="cursor:pointer" data-action="toast" data-msg="打开${t.type}（演示）">去处理 ›</span></div>`).join('');
    const svc = o.services.map(s => `<div class="flex justify-between items-center py-2 dashed-b"><span class="fs-13"><span class="status-dot ${s.status === 'ok' ? 'dot-green' : 'dot-orange'}"></span>${s.name}</span><span class="fs-11" style="color:${s.status === 'ok' ? '#8a93a6' : '#f59e0b'}">${s.detail}</span></div>`).join('');
    return `<div class="view">
      ${U.pageHead({ title: '运行总览驾驶舱', sub: '华东 / 华南 / 西南 三大基地 · 3.2 万台设备 · 实时诊断与工单闭环', right: `<button class="btn btn--ghost" data-action="toast" data-msg="数据已刷新" data-type="success">${I('refresh', 14)} 刷新</button><button class="btn btn--primary" data-action="toast" data-msg="日报导出成功（演示）" data-type="success">${I('download', 14)} 导出日报</button>` })}
      <div class="grid overview-kpis">${o.kpis.map(U.kpi).join('')}</div>
      <div class="grid mt-16" style="grid-template-columns:2fr 1fr">
        ${U.card(`近 7 天诊断趋势 <span class="legend" style="margin-left:auto"><span class="legend__item"><span class="legend__swatch" style="background:#1677ff"></span>诊断量</span><span class="legend__item"><span class="legend__swatch" style="background:#10b981"></span>准确率</span></span>`, `<div class="chart-box">${weekChart}</div>`)}
        ${U.card('实时告警', alarmPanel)}
      </div>
      <div class="grid g-3 mt-16">
        ${U.card('各基地设备在线情况', baseBars)}
        ${U.card('待办事项', `<div>${todos}</div><button class="btn btn--ghost btn--block mt-8" data-action="nav" data-key="workorder-list">查看全部待办</button>`)}
        ${U.card('系统服务健康度', svc)}
      </div>
    </div>`;
  }

  /* =================================================================
   * 视图 2：智能诊断（03-3，三栏布局 + 竖向诊断过程）
   * ================================================================= */
  function renderDiagnosis() {
    const s = D.diagnosisSession, r = D.diagnosisResult;
    // 左栏：竖向诊断过程
    const dsteps = s.steps.map((st, i) => {
      const state = i < 4 ? 'done' : i === 4 ? 'active' : 'todo';
      const iconHtml = state === 'done' ? I('check', 13) : state === 'active' ? `<span class="spin">${I('refresh', 13)}</span>` : (i + 1);
      return `<div class="dstep dstep--${state}" data-step="${i}">
        <div class="dstep__icon">${iconHtml}</div>
        <div><div class="dstep__title">${i + 1}. ${st.label}</div><div class="dstep__detail">${st.detail || (state === 'todo' ? '待执行' : '')}</div></div>
      </div>`;
    }).join('');
    // 中栏：三指标
    const tri = `<div class="grid g-3 mb-16">
      <div class="metric" style="align-items:center;text-align:center;background:#f8fafc"><div class="metric__top">${mDot('blue', 'barChart', 16)}<span class="fs-12 text-2">诊断置信度</span></div><div class="metric__val" style="font-size:26px;color:var(--c-primary)">${(r.confidence_score * 100).toFixed(0)}<span class="fs-15">%</span></div></div>
      <div class="metric" style="align-items:center;text-align:center;background:#f8fafc"><div class="metric__top">${mDot('orange', 'shield', 16)}<span class="fs-12 text-2">风险等级</span></div><div class="metric__val" style="font-size:26px;color:#d97706">${r.risk_level}</div></div>
      <div class="metric" style="align-items:center;text-align:center;background:#f8fafc"><div class="metric__top">${mDot('blue', 'clock', 16)}<span class="fs-12 text-2">预计修复时长</span></div><div class="metric__val" style="font-size:22px;color:var(--c-primary)">${r.estimated_hours}<span class="fs-13 text-3"> 小时</span></div></div>
    </div>`;
    // 多源证据
    const evidence = r.evidence_sources.map(e => `<div class="metric" style="background:#f8fafc">
      <div class="metric__top">${mDot(e.color, e.icon, 14)}<span class="fs-12 text-2">${e.title}</span></div>
      <div class="fs-13" style="font-weight:600;margin-top:2px">${e.desc}</div><div class="fs-11 text-3">${e.sub}</div></div>`).join('');
    // 维修步骤
    const repairSteps = r.repair_steps.map(st => `<div class="flex gap-12 mb-12">
      <div style="width:26px;height:26px;border-radius:50%;background:${st.is_safety ? '#fef2f2' : 'var(--c-primary-bg)'};color:${st.is_safety ? '#ef4444' : 'var(--c-primary)'};display:grid;place-items:center;font-weight:700;font-size:13px;flex-shrink:0">${st.order}</div>
      <div class="fs-13" style="padding-top:2px;line-height:1.6">${st.action}</div></div>`).join('');
    // 右栏测点（前 4 个，贴合参考图）
    const rt = D.scadaPoints.slice(0, 4).map(p => `<div class="flex justify-between items-center py-2 dashed-b">
      <span class="fs-13 text-2">${p.name}</span>
      <span class="fs-15" style="color:${p.color === 'red' ? '#ef4444' : p.color === 'orange' ? '#f59e0b' : '#1f2937'};font-weight:700">${p.value}<small class="fs-11 text-3"> ${p.unit}</small></span></div>`).join('');
    const errAlarm = `<div class="alarm-row alarm-row--critical" style="margin:10px 0 0">
      <span style="color:#ef4444">${I('alertTriangle', 18)}</span>
      <div style="flex:1"><div class="fs-13" style="color:#b91c1c"><b>ERR04 变频器故障</b></div><div class="fs-11 text-3">2026-11-23 16:12:35</div></div></div>`;
    const allAlarms = D.alarms.map(a => `<div class="alarm-row alarm-row--${a.level}">
      <span class="tag tag--${a.level === 'critical' ? 'red' : a.level === 'major' ? 'orange' : 'blue'}">${a.code}</span>
      <div style="flex:1"><div class="fs-13"><b>${a.text}</b></div><div class="fs-11 text-3">${a.time}</div></div></div>`).join('');
    const related = r.related_knowledge.map(k => `<div class="flex items-center gap-10 py-2 dashed-b" style="cursor:pointer" data-action="modal" data-modal="knowledgePreview">
      <div style="width:30px;height:30px;border-radius:8px;background:var(--c-primary-bg);color:var(--c-primary);display:grid;place-items:center">${I('fileSearch', 15)}</div>
      <div style="flex:1"><div class="fs-13">${k.title} ${k.ver ? `<span class="text-3 fs-11">(${k.ver})</span>` : ''}</div></div>${I('chevronRight', 14)}</div>`).join('');

    return `<div class="view">
      <!-- 故障描述卡（通栏，含设备信息与开始诊断按钮） -->
      <div class="card mb-16">
        <div class="flex items-center gap-16" style="flex-wrap:wrap">
          <div class="flex gap-12" style="flex:1;min-width:260px">
            <div class="avatar-lg">李</div>
            <div><div class="fs-13 text-2 mb-8">${I('fileText', 13)} 故障描述</div>
              <div class="fs-15" style="font-weight:600;line-height:1.7">主起升汇川变频器跳红灯报04，<br>设备启动不了，帮我看看什么原因，<br>应该怎么修？</div>
              <div class="fs-11 text-3 mt-8">${s.report_time} · ${s.reporter}</div></div>
          </div>
          <div class="flex gap-16 items-center" style="flex-wrap:wrap">
            <div class="text-center"><div style="color:var(--c-primary)">${I('cpu', 22)}</div><div class="fs-12 text-3 mt-8">设备信息</div><div class="fs-13" style="font-weight:600">门机 #G03</div><div class="fs-11 text-3">主起升机构</div></div>
            <div class="text-center"><div style="color:var(--c-primary)">${I('mapPin', 22)}</div><div class="fs-12 text-3 mt-8">生产基地</div><div class="fs-13" style="font-weight:600">山东港口·青岛港</div></div>
            <div class="text-center"><div style="color:var(--c-primary)">${I('clock', 22)}</div><div class="fs-12 text-3 mt-8">故障时间</div><div class="fs-13" style="font-weight:600">2026-11-23 16:12</div></div>
            <button class="btn btn--primary btn--lg" id="btn-diagnose" style="margin-left:8px">开始诊断 ${I('play', 15)}</button>
          </div>
        </div>
      </div>
      <!-- 三栏：诊断过程 / 诊断结果 / 实时数据与告警 -->
      <div class="grid" style="grid-template-columns:236px 1fr 296px;align-items:start">
        <!-- 左：诊断过程 -->
        ${U.card('诊断过程', `<div class="diag-steps" id="diag-steps">${dsteps}</div>`)}
        <!-- 中：诊断结果 -->
        <div class="card" id="diag-result">
          <div class="flex justify-between items-center mb-12">
            <div class="card__title" style="margin:0">${I('checkCircle', 17)} 诊断结果</div>
            <span class="stamp">${I('check', 15)} 诊断完成</span>
          </div>
          <div class="result-banner">
            <div class="rb-icon">${I('alertTriangle', 20)}</div>
            <div><div class="rb-title">故障根因：${r.fault_classification.fault_type}（${r.fault_classification.fault_code}）</div>
            <div class="rb-desc">综合分析：${r.fault_classification.root_cause}</div></div>
          </div>
          ${tri}
          <div class="collapse mb-16" data-collapse-group>
            <div class="collapse__head" data-collapse><div class="card__title" style="margin:0">${I('layers', 15)} 多源证据分析</div><span class="chev">${I('chevronDown', 16)}</span></div>
            <div class="collapse__body mt-12"><div class="grid g-4">${evidence}</div></div>
          </div>
          <div class="collapse mb-12" data-collapse-group>
            <div class="collapse__head" data-collapse><div class="card__title" style="margin:0">${I('wrench', 15)} 维修步骤（推荐方案）</div><span class="chev">${I('chevronDown', 16)}</span></div>
            <div class="collapse__body mt-12">${repairSteps}</div>
          </div>
          <div class="banner banner--warn" style="margin-top:4px">
            ${I('alertTriangle', 18)}<div style="flex:1"><b>安全校验结果：${r.safety_check.desc}</b><div class="fs-12 mt-4">${r.safety_check.sub}</div></div>
            <span style="color:#16a34a">${I('checkCircle', 22)}</span>
          </div>
          <div class="flex gap-12 mt-16" style="flex-wrap:wrap">
            <button class="btn btn--ghost" data-action="modal" data-modal="diagnosisReport">${I('download', 14)} 诊断结果导出</button>
            <button class="btn btn--primary" data-action="nav" data-key="workorder">${I('fileText', 14)} 生成工单</button>
            <button class="btn btn--ghost" data-action="toast" data-msg="诊断记录已保存" data-type="success">${I('save', 14)} 保存记录</button>
            <button class="btn btn--ghost" data-action="modal" data-modal="manualReview">${I('user', 14)} 人工审核</button>
          </div>
        </div>
        <!-- 右：实时数据与告警 + 相关知识推荐 -->
        <div>
          <div class="card mb-16" data-tabs="rt">
            <div class="flex justify-between items-center mb-12"><div class="card__title" style="margin:0">实时数据与告警</div><span class="tag tag--red" style="font-size:10px">● 实时</span></div>
            <div class="tabs"><div class="tab-item active" data-tab="points">关键测点</div><div class="tab-item" data-tab="alarms">告警信息</div></div>
            <div class="tab-pane" data-pane="points">${rt}${errAlarm}
              <div class="text-center mt-12"><span class="tag tag--orange" style="font-size:10px">数据来源：Scada-LTS · MOCK 标注</span></div></div>
            <div class="tab-pane" data-pane="alarms" style="display:none">${allAlarms}
              <div class="text-center mt-12"><span class="tag tag--orange" style="font-size:10px">数据来源：Scada-LTS · MOCK 标注</span></div></div>
          </div>
          ${U.card('相关知识推荐', related)}
        </div>
      </div>
    </div>`;
  }

  /* 诊断记录（二级页） */
  function renderDiagnosisRecords() {
    const rows = D.diagnosisRecords.map(r => `<tr>
      <td><b>${r.id}</b></td><td>${r.device}</td><td>${r.fault}</td>
      <td><span style="color:${r.confidence >= 85 ? '#16a34a' : r.confidence >= 75 ? '#d97706' : '#ef4444'};font-weight:700">${r.confidence}%</span></td>
      <td>${U.tag(r.risk, r.risk === '高' ? 'red' : r.risk === '中等' ? 'orange' : 'green')}</td>
      <td>${U.tag(r.status, r.statusType)}</td><td class="text-3">${r.time}</td>
      <td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="nav" data-key="diagnosis">查看</span></td></tr>`).join('');
    return `<div class="view">
      ${U.pageHead({ icon: 'history', title: '诊断记录', sub: '历史诊断会话追溯 · 低置信度（<75%）自动转人工审核', right: `<button class="btn btn--primary" data-action="nav" data-key="diagnosis">${I('filePlus', 14)} 新建诊断</button>` })}
      ${U.card('', `<table class="table"><thead><tr><th>会话 ID</th><th>设备</th><th>故障描述</th><th>置信度</th><th>风险等级</th><th>状态</th><th>时间</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>`)}
    </div>`;
  }

  /* =================================================================
   * 视图 3：智能检索（03-2）
   * ================================================================= */
  function renderRetrieval() {
    const r = D.retrieval;
    const results = r.results.map((it, i) => `<div class="flex gap-12 py-2 retrieval-item" data-type="${it.type}" style="border-bottom:1px solid var(--c-border-light);padding:14px 0">
      <div style="width:26px;height:26px;border-radius:50%;background:var(--c-primary-bg);color:var(--c-primary);display:grid;place-items:center;font-weight:700;flex-shrink:0">${i + 1}</div>
      <div style="flex:1">
        <div class="flex items-center gap-8" style="flex-wrap:wrap"><span class="fs-15" style="font-weight:600;color:var(--c-primary)">${it.title}</span>
          ${U.tag(it.type, 'gray')}${U.tag(it.rel, it.relType)}</div>
        <div class="fs-12 text-2 mt-8">${it.snippet}</div>
        <div class="fs-11 text-3 mt-8">来源：${it.src}　相似度：${it.sim}　更新：${it.date}</div>
      </div>
      <button class="btn btn--ghost btn--sm" data-action="modal" data-modal="retrievalPreview" data-idx="${i}">${I('eye', 13)} 预览</button>
    </div>`).join('');
    const tabs = r.resultTabs.map(t => `<div class="tab-item ${t.active ? 'active' : ''}" data-rtab="${t.key}" data-label="${t.label}">${t.label} <span class="cnt">(${t.count})</span></div>`).join('');
    const links = r.graphLinks.map(l => `<div class="flex items-center gap-8 py-1 fs-13"><span style="color:var(--c-success)">${I('check', 12)}</span>${l}</div>`).join('');
    return `<div class="view">
      <!-- 顶部子 Tab -->
      <div class="tabs">
        <div class="tab-item active">增强检索</div>
        <div class="tab-item" data-action="nav" data-key="kb-graph">知识图谱</div>
        <div class="tab-item" data-action="toast" data-msg="相似案例（演示）" data-type="info">相似案例</div>
        <div class="tab-item" data-action="toast" data-msg="知识沉淀（演示）" data-type="info">知识沉淀</div>
      </div>
      <div class="grid" style="grid-template-columns:336px 1fr;align-items:start">
        <!-- 左列 -->
        <div>
          ${U.card(`${I('messageSquare', 15)} 故障问题`, `
            <textarea class="textarea" id="retrieval-q" style="min-height:88px">${r.question}</textarea>
            <div class="text-right fs-11 text-3 mt-4">${r.queryCount} ${I('trash', 11)}</div>
            <div class="divider"></div>
            <div class="card__title" style="margin-bottom:10px">${I('checkCircle', 15)} 智能识别结果</div>
            ${U.kvList(r.recognition)}
            <button class="btn btn--primary btn--block btn--lg mt-12" id="btn-retrieve">${I('search', 16)} 开始检索</button>
            <div class="divider"></div>
            <div class="collapse" data-collapse-group>
              <div class="collapse__head" data-collapse><span class="fs-13" style="font-weight:600">${I('sliders', 14)} 高级检索</div><span class="chev">${I('chevronDown', 16)}</span></div>
              <div class="collapse__body mt-12">
                <div class="field"><label>设备型号</label><select class="select"><option>HD1000</option><option>HD800</option><option>全部</option></select></div>
                <div class="field"><label>故障代码</label><select class="select"><option>ERR04</option><option>ERR02</option><option>ERR06</option><option>全部</option></select></div>
                <div class="field"><label>知识类型</label><select class="select"><option>全部</option><option>故障案例</option><option>维修手册</option><option>安全规程</option></select></div>
                <div class="field"><label>时间范围</label><select class="select"><option>全部</option><option>近一年</option><option>近半年</option></select></div>
                <div class="flex justify-between items-center"><span class="fs-13 text-2">工业增强模式 ${I('info', 12)}</span><span class="switch on" data-switch></span></div>
              </div>
            </div>
          `)}
        </div>
        <!-- 右列 -->
        <div>
          ${U.card(`${I('zap', 15)} 检索增强效果`, `<div class="grid g-4">
            <div class="metric"><div class="metric__top">${mDot('blue', 'fileText')}<span class="text-2 fs-12">检索文档</span></div><div class="metric__val">${r.effect.docs}<span class="fs-12 text-3"> 篇</span></div></div>
            <div class="metric"><div class="metric__top">${mDot('green', 'target')}<span class="text-2 fs-12">召回准确率</span></div><div class="metric__val" style="color:var(--c-success)">${r.effect.recall}%<span class="fs-11"> ${r.effect.recallDelta}</span></div></div>
            <div class="metric"><div class="metric__top">${mDot('blue', 'clock')}<span class="text-2 fs-12">耗时</span></div><div class="metric__val">${r.effect.cost}</div></div>
            <div class="metric"><div class="metric__top">${mDot('green', 'checkCircle')}<span class="text-2 fs-12">工业增强检索</span></div><div class="metric__val" style="color:var(--c-success);font-size:15px">已启用</div></div>
          </div>`)}
          <div class="card mt-16">
            <div class="flex justify-between items-center mb-8"><div class="card__title" style="margin:0">${I('search', 15)} 精准检索结果</div>
              <span class="fs-12 text-3">按相关度 ${I('chevronDown', 12)}</span></div>
            <div class="tabs" id="retrieval-tabs">${tabs}</div>
            <div id="retrieval-list">${results}</div>
          </div>
          <div class="grid g-2 mt-16">
            ${U.card(`${I('share2', 15)} 知识图谱关联分析`, `
              <div class="flex gap-12 items-center" style="flex-wrap:wrap">
                ${C.graphView({ nodes: [
                  { id: 'e', label: 'ERR04\n(故障代码)', x: 50, y: 50, r: 30, color: '#8b5cf6' },
                  { id: 'h', label: '汇川', x: 16, y: 24, r: 22, color: '#1677ff' },
                  { id: 'i', label: 'IGBT', x: 84, y: 24, r: 22, color: '#10b981' },
                  { id: 'm', label: '主起升\n(机构)', x: 16, y: 78, r: 22, color: '#0ea5e9' },
                  { id: 'o', label: '过流\n(原因)', x: 84, y: 78, r: 22, color: '#f59e0b' },
                ], edges: [{ from: 'h', to: 'e', label: '' }, { from: 'i', to: 'e', label: '' }, { from: 'm', to: 'e', label: '' }, { from: 'o', to: 'e', label: '' }] }, { width: 260, height: 200 })}
                <div><div class="fs-12 text-3 mb-8">关联关系</div>${links}<div class="fs-12 mt-8" style="color:var(--c-primary);cursor:pointer" data-action="nav" data-key="kb-graph">查看完整图谱 ›</div></div>
              </div>`)}
            ${U.card(`${I('star', 15)} 推荐相似案例 <span class="card__more" data-action="toast" data-msg="更多相似案例（演示）">更多 ›</span>`, `
              <div class="flex gap-12">
                <div style="width:96px;height:88px;border-radius:8px;background:linear-gradient(135deg,#1e3a5f,#2b5876);display:grid;place-items:center;flex-shrink:0">${I('ship', 34)}</div>
                <div style="flex:1"><div class="fs-13" style="font-weight:600;white-space:pre-line">${r.recommendCase.title}</div>
                  <div class="fs-12 mt-4">相似度：<b style="color:#d97706">${r.recommendCase.sim}</b></div>
                  <div class="fs-11 text-3 mt-4" style="white-space:pre-line">${r.recommendCase.snippet}</div></div>
              </div>`)}
          </div>
          <div class="card mt-16" style="background:linear-gradient(90deg,#ecfdf5,#f0fdf4);border:1px solid #bbf7d0">
            <div class="card__title" style="margin-bottom:8px">${I('checkCircle', 15)} 增强检索总结</div>
            <div class="fs-13 text-2">${r.summary}</div>
            <div class="text-right mt-12"><button class="btn btn--primary" data-action="nav" data-key="diagnosis">${I('send', 14)} 生成诊断建议</button></div>
          </div>
        </div>
      </div>
    </div>`;
  }

  /* =================================================================
   * 视图 4：工单管理（03-4，含概览/处理过程/关联资料/知识沉淀）
   * ================================================================= */
  function renderWorkOrder() {
    const w = D.workOrder;
    // 自动化处理流程节点
    const flow = w.flow.map((f, i) => `<div class="flex flex-col items-center" style="flex:1;position:relative">
      ${i < w.flow.length - 1 ? `<div style="position:absolute;top:20px;left:56%;width:88%;height:2px;background:${f.state === 'done' ? 'var(--c-success)' : '#eef1f7'};z-index:0"></div>` : ''}
      <div style="width:40px;height:40px;border-radius:50%;background:${f.state === 'done' ? 'var(--c-success)' : f.state === 'active' ? 'var(--c-primary)' : '#fff'};color:${f.state === 'todo' ? '#cbd5e1' : '#fff'};border:${f.state === 'todo' ? '2px solid #e5e9f2' : 'none'};display:grid;place-items:center;z-index:1;${f.state === 'active' ? 'box-shadow:var(--sh-blue)' : ''}">${I(f.icon, 17)}</div>
      <div class="fs-12 mt-8" style="color:${f.state === 'todo' ? '#9ca3af' : '#1f2937'};font-weight:${f.state === 'active' ? '600' : '400'}">${f.label}</div>
      <div class="fs-11 text-3">${f.state === 'done' ? '(已完成)' : f.state === 'active' ? '(进行中)' : ''}</div></div>`).join('');
    const related = w.related.map(r => `<div class="flex justify-between items-center py-2 dashed-b"><span class="fs-13 flex items-center gap-8">${mDot(r.color, r.icon, 13)}${r.name}</span><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="diagnosisReport">查看</span></div>`).join('');

    // 概览 pane
    const overviewPane = `
      <div class="grid mb-16" style="grid-template-columns:336px 1fr;align-items:start">
        <div>
          ${U.card(`${I('checkCircle', 15)} 故障诊断结果`, `
            <div class="flex gap-8 items-center mb-10" style="flex-wrap:wrap"><span class="tag tag--green">诊断已完成 · 置信度 ${w.diagnosis.confidence}%</span></div>
            <div style="background:#ecfdf5;border:1px solid #bbf7d0;border-radius:10px;padding:12px" class="mb-12">
              <div class="fs-13"><b>故障根因：</b>${w.diagnosis.root}</div>
              <div class="fs-12 text-2 mt-4"><b>建议处理：</b>${w.diagnosis.advice}</div></div>
            <div class="text-right"><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="diagnosisReport">查看详情 ›</span></div>
            <div class="divider"></div>
            <div class="fs-13 mb-8" style="font-weight:600">${I('listChecks', 14)} 维修建议要点</div>
            ${w.repairTips.map(t => `<div class="flex gap-8 py-1 fs-13"><span style="color:var(--c-success)">${I('checkCircle', 14)}</span>${t}</div>`).join('')}
            <div class="divider"></div>
            <div class="fs-13 mb-8" style="font-weight:600">${I('shieldCheck', 14)} 安全校验</div>
            <div class="flex gap-8 items-center fs-13"><span style="color:var(--c-success)">${I('checkCircle', 15)}</span><span><b>已通过</b>　${w.safety.desc}</span></div>
          `)}
        </div>
        <div>
          ${U.card(`${I('workflow', 15)} 工单自动化处理流程`, `<div class="flex" style="padding:8px 0">${flow}</div>`)}
          <div class="grid g-3 mt-16">
            ${U.card(`${I('box', 15)} 备件库存查询 ${U.tag(w.spare.status, 'green')}`, `
              <div class="flex gap-12 items-center"><div style="width:48px;height:48px;border-radius:8px;background:#1f2937;color:#fff;display:grid;place-items:center">${I('circuitBoard', 24)}</div>
                <div style="flex:1"><div class="fs-15" style="font-weight:600">${w.spare.name}</div><div class="fs-11 text-3">${w.spare.part_no}</div></div></div>
              <div class="divider"></div>
              <div class="fs-12 mb-8"><span class="text-3">库存情况：</span><b style="color:var(--c-success)">${w.spare.bin} ${w.spare.local} 件</b></div>
              <div class="fs-12"><span class="text-3">可用仓库：</span>${w.spare.available.join('、')}</div>
              <button class="btn btn--ghost btn--block mt-12" data-action="modal" data-modal="spareDetail">${I('eye', 13)} 查看详情</button>`)}
            ${U.card(`${I('users', 15)} 人员匹配结果 ${U.tag('已匹配', 'green')}`, `
              <div class="flex gap-12 items-center"><div class="avatar-sm" style="width:48px;height:48px;font-size:18px">王</div>
                <div style="flex:1"><div class="fs-15" style="font-weight:600">${w.staff.name}（${w.staff.level}）</div>
                <div class="fs-11 text-3 mt-4">技能标签：${w.staff.tags.join('、')}</div>
                <div class="fs-11 mt-4">当前负荷：<b>${w.staff.load}</b></div></div></div>
              <button class="btn btn--primary btn--block mt-12" data-action="modal" data-modal="assign">${I('check', 13)} 确认派工</button>`)}
            ${U.card(`${I('fileText', 15)} 工单创建结果 ${U.tag(w.eam.status, 'green')}`, `
              <div class="fs-12 text-3">EAM 工单号</div><div class="fs-14" style="font-weight:600">${w.eam.eam_no}</div>
              <div class="fs-12 text-3 mt-8">ERP 工单号</div><div class="fs-14" style="font-weight:600">${w.eam.erp_no}</div>
              <div class="flex gap-8 mt-12" style="flex-wrap:wrap"><button class="btn btn--ghost" style="flex:1 1 110px" data-action="modal" data-modal="eamDetail">${I('eye', 13)} 查看工单</button>
              <button class="btn btn--ghost" style="flex:1 1 110px" data-action="toast" data-msg="已同步至 ERP 系统" data-type="success">${I('refresh', 13)} 同步ERP</button></div>`)}
          </div>
        </div>
      </div>
      <div class="grid g-3">
        ${U.card(`${I('listChecks', 15)} 工单执行进度`, U.timeline(w.progress))}
        ${U.card(`${I('gitMerge', 15)} 任务关联`, related)}
        ${U.card(`${I('zap', 15)} 快捷操作`, `<div class="flex flex-col gap-8">
          <button class="btn btn--primary btn--block" data-action="modal" data-modal="complete">${I('check', 14)} 标记维修完成</button>
          <button class="btn btn--ghost btn--block" data-action="modal" data-modal="manualReview">${I('user', 14)} 申请专家审核</button>
          <button class="btn btn--ghost btn--block" data-action="modal" data-modal="processLog">${I('clipboard', 14)} 查看维修记录</button>
          <button class="btn btn--ghost btn--block" data-action="toast" data-msg="已沉淀至知识库，待审核" data-type="success">${I('database', 14)} 沉淀知识库</button></div>`)}
      </div>`;

    // 处理过程 pane
    const processPane = U.card(`${I('history', 15)} 处理过程记录`, `
      <table class="table"><thead><tr><th>时间</th><th>操作方</th><th>操作内容</th><th>类型</th></tr></thead><tbody>
      ${w.processLog.map(p => `<tr><td class="text-3">${p.time}</td><td><b>${p.actor}</b></td><td>${p.action}</td><td>${U.tag(p.type === 'green' ? '系统' : p.type === 'orange' ? '人工' : '自动', p.type)}</td></tr>`).join('')}
      </tbody></table>`);
    // 关联资料 pane
    const docsPane = U.card(`${I('folder', 15)} 关联资料`, `
      <table class="table"><thead><tr><th>文件名称</th><th>类型</th><th>大小</th><th>上传时间</th><th>操作</th></tr></thead><tbody>
      ${w.relatedDocs.map(d => `<tr><td class="flex items-center gap-8">${mDot('blue', 'fileText', 13)}${d.name}</td><td>${U.tag(d.type, 'gray')}</td><td class="text-3">${d.size}</td><td class="text-3">${d.time}</td>
        <td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="sourceDoc">预览</span>　<span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="toast" data-msg="开始下载（演示）">下载</span></td></tr>`).join('')}
      </tbody></table>`);
    // 知识沉淀 pane
    const sinkPane = U.card(`${I('database', 15)} 知识沉淀`, `
      <div class="banner banner--info mb-16">${I('info', 16)}<div>工单闭环后，维修案例将自动沉淀至知识库（工单 03-4 任务 4），经专家审核后入库并支持检索召回。</div></div>
      ${w.knowledgeSink.map(k => `<div class="card mb-12" style="box-shadow:none">
        <div class="flex justify-between items-center"><div class="fs-15" style="font-weight:600">${k.title}</div>${U.tag(k.status, k.statusType)}</div>
        <div class="fs-12 text-3 mt-4">${U.tag(k.type, 'gray')}</div><div class="fs-13 text-2 mt-8">${k.desc}</div></div>`).join('')}`);

    return `<div class="view">
      <div class="crumb">工单管理 <b>›</b> 工单详情</div>
      <!-- 工单头卡 -->
      <div class="card mb-16">
        <div class="flex justify-between items-start" style="flex-wrap:wrap;gap:12px">
          <div class="flex gap-12 items-center">
            <div style="width:44px;height:44px;border-radius:10px;background:var(--c-primary-bg);color:var(--c-primary);display:grid;place-items:center">${I('fileText', 22)}</div>
            <div><div class="flex gap-10 items-center"><span class="fs-15" style="font-weight:700;font-size:17px">维修工单 ${w.wo_id}</span>${U.tag(w.status, 'blue')}</div>
            <div class="fs-12 text-2 mt-4">故障设备：${w.device_name}　设备编号：${w.device_no}　故障现象：${w.fault_phenomenon}</div></div>
          </div>
          <div class="text-right fs-11 text-3"><div>创建时间：${w.created}</div><div>预计完成：${w.eta}</div></div>
        </div>
        <div class="divider"></div>
        ${U.stepperH(w.stages)}
      </div>
      <!-- Tab 切换 -->
      <div data-tabs="wo">
        <div class="tabs">
          <div class="tab-item active" data-tab="overview">工单概览</div>
          <div class="tab-item" data-tab="process">处理过程</div>
          <div class="tab-item" data-tab="docs">关联资料</div>
          <div class="tab-item" data-tab="sink">知识沉淀</div>
        </div>
        <div class="tab-pane" data-pane="overview">${overviewPane}</div>
        <div class="tab-pane" data-pane="process" style="display:none">${processPane}</div>
        <div class="tab-pane" data-pane="docs" style="display:none">${docsPane}</div>
        <div class="tab-pane" data-pane="sink" style="display:none">${sinkPane}</div>
      </div>
    </div>`;
  }

  /* 工单列表（二级页） */
  function renderWorkOrderList() {
    const rows = D.workOrderList.map(w => `<tr>
      <td><b>${w.wo}</b></td><td>${w.device}</td><td>${w.fault}</td>
      <td>${U.tag(w.priority, w.priority === 'P1' ? 'red' : w.priority === 'P2' ? 'orange' : 'gray')}</td>
      <td>${U.tag(w.status, w.statusType)}</td><td>${w.assignee}</td><td class="text-3">${w.created}</td>
      <td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="nav" data-key="workorder">详情</span></td></tr>`).join('');
    return `<div class="view">
      ${U.pageHead({ icon: 'fileText', title: '工单列表', sub: '维修工单全生命周期管理 · 状态机闭环', right: `<button class="btn btn--primary" data-action="nav" data-key="diagnosis">${I('filePlus', 14)} 新建工单</button>` })}
      ${U.card('', `<div class="flex gap-12 mb-16" style="flex-wrap:wrap">
        <input class="input" placeholder="搜索工单号 / 设备 / 故障…" style="width:280px" id="wo-search"/>
        <select class="select" style="width:140px"><option>全部状态</option><option>进行中</option><option>待派工</option><option>已完成</option></select>
        <select class="select" style="width:140px"><option>全部优先级</option><option>P1</option><option>P2</option><option>P3</option></select>
        <button class="btn btn--ghost" data-action="toast" data-msg="已按条件筛选（演示）" data-type="info">${I('filter', 13)} 筛选</button></div>
        <table class="table" id="wo-table"><thead><tr><th>工单号</th><th>设备</th><th>故障现象</th><th>优先级</th><th>状态</th><th>负责人</th><th>创建时间</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>
        <div class="flex justify-between items-center mt-16"><span class="fs-12 text-3">共 36 条记录，当前显示 1-5 条</span>${U.pagination(36, 1, 5)}</div>`)}
    </div>`;
  }

  /* =================================================================
   * 视图 5：设备监控（SCADA 实时）
   * ================================================================= */
  function renderMonitoring() {
    const pointCards = D.scadaPoints.map(p => {
      const spark = C.sparkline(D.trend24h.current.map(v => v + (Math.random() * 20 - 10)), p.color === 'red' ? '#ef4444' : p.color === 'orange' ? '#f59e0b' : '#1677ff', 110, 30);
      return `<div class="device-card"><div class="flex justify-between"><span class="fs-12 text-2">${p.name}</span>${U.tag(p.status === 'normal' ? '正常' : '超限', p.status === 'normal' ? 'green' : p.color === 'red' ? 'red' : 'orange')}</div>
        <div style="font-size:26px;font-weight:700;color:${p.color === 'red' ? '#ef4444' : p.color === 'orange' ? '#f59e0b' : '#1f2937'}">${p.value}<small class="fs-13 text-3"> ${p.unit}</small></div>
        <div class="flex justify-between items-center"><span class="fs-11 text-3">阈值 ${p.limit}</span>${spark}</div>
        <div class="fs-11 text-3" style="font-size:10px">XID: ${p.key}</div></div>`;
    }).join('');
    const alarms = D.alarms.map(a => `<div class="alarm-row alarm-row--${a.level}">
      <span class="tag tag--${a.level === 'critical' ? 'red' : a.level === 'major' ? 'orange' : 'blue'}">${a.code}</span>
      <div style="flex:1"><div class="fs-13"><b>${a.text}</b></div><div class="fs-11 text-3">${a.time} · ${a.status}</div></div>
      <button class="btn btn--ghost btn--sm" data-action="toast" data-msg="告警已确认" data-type="success">确认</button></div>`).join('');
    const devices = D.deviceList.map(d => `<div class="device-card">
      <div class="flex justify-between items-center"><span class="fs-13" style="font-weight:600">${d.name}</span>${U.tag(d.status, d.status === '报警' ? 'red' : d.status === '运行' ? 'green' : 'gray')}</div>
      <div class="fs-11 text-3">${d.id} · ${d.base}</div>
      <div class="fs-11 mt-4">${d.alarm === '-' ? '<span class="status-dot dot-green"></span>无告警' : `<span class="status-dot dot-red"></span>${d.alarm}`}</div></div>`).join('');
    const trend = C.lineChart({
      width: 760, height: 240, labels: ['06:00', '08:00', '10:00', '12:00', '14:00', '16:00', '18:00'],
      series: [
        { name: '电流', data: D.trend24h.current, color: '#ef4444', showDots: true },
        { name: '温度×2', data: D.trend24h.temp.map(t => t * 2), color: '#f59e0b' },
        { name: '电压/10', data: D.trend24h.voltage.map(v => v / 10), color: '#1677ff' },
      ],
    });
    return `<div class="view">
      ${U.pageHead({ title: '设备实时监控', sub: '对接 Scada-LTS · 实时测点 / 活跃告警 / 趋势分析（示例数据已标注 MOCK）', right: `<span class="tag tag--orange">${I('alertTriangle', 12)} 3 条活跃告警</span><button class="btn btn--ghost" data-action="toast" data-msg="测点数据已刷新" data-type="success">${I('refresh', 13)} 刷新数据</button>` })}
      <div class="grid g-5 mb-16">${pointCards}</div>
      <div class="grid mb-16" style="grid-template-columns:2fr 1fr">
        ${U.card(`关键测点趋势 <span class="legend" style="margin-left:auto"><span class="legend__item"><span class="legend__swatch" style="background:#ef4444"></span>电流</span><span class="legend__item"><span class="legend__swatch" style="background:#f59e0b"></span>温度</span><span class="legend__item"><span class="legend__swatch" style="background:#1677ff"></span>电压</span></span>`, `<div class="chart-box">${trend}</div>`)}
        ${U.card(`${I('alertTriangle', 15)} 活跃告警`, alarms)}
      </div>
      ${U.card(`${I('cpu', 15)} 设备状态总览`, `<div class="grid g-3">${devices}</div>`)}
    </div>`;
  }

  /* =================================================================
   * 视图 6：部署运维（04 分层架构 + 05 监控 / 质量评测）
   * ================================================================= */
  function renderOps() {
    // 分层架构图
    const layers = D.archLayers.map(layer => {
      let body;
      if (layer.custom === 'infra') {
        const inf = D.archInfra;
        body = `<div class="arch-cell" style="flex:2">
            <div class="t">${I('container', 15)}${inf.container.title}</div>
            <div class="flex gap-8 mt-8" style="flex-wrap:wrap">${inf.container.services.map(s => `<div style="flex:1;min-width:90px;background:#fff;border:1px solid var(--c-border-light);border-radius:8px;padding:8px"><div class="fs-12" style="font-weight:600">${s.t}</div><div class="fs-11 text-3">${s.s}</div></div>`).join('')}</div></div>
          <div class="arch-cell arch-cell--hi"><div class="t">${I('zap', 15)}${inf.gpu.title}</div><div class="s" style="font-size:15px;font-weight:700;color:var(--c-primary)">${inf.gpu.name}</div><div class="s">${inf.gpu.spec}</div></div>
          <div class="arch-cell"><div class="t">${I('server', 15)}${inf.ha.title}</div>${inf.ha.items.map(i => `<div class="s">▸ ${i}</div>`).join('')}</div>`;
      } else {
        body = layer.cells.map(c => `<div class="arch-cell ${c.hi ? 'arch-cell--hi' : ''}">
          <div class="t">${I(c.icon, 15)}${c.t}</div>${c.s ? `<div class="s">${c.s}</div>` : ''}
          ${c.items ? `<div class="mt-8" style="text-align:left">${c.items.map(i => `<div class="s" style="color:var(--c-success)">✓ ${i}</div>`).join('')}</div>` : ''}</div>`).join('');
      }
      return `<div class="arch-layer">
        <div class="arch-layer__label">${I(layer.icon, 22)}<div>${layer.label}</div><div class="sub">${layer.sub}</div></div>
        <div class="arch-layer__body">${body}${layer.note ? `<div class="arch-note">${layer.note.map(n => `<div style="color:var(--c-success)">✓ ${n}</div>`).join('')}</div>` : ''}</div>
      </div>`;
    }).join('');
    const archPane = `<div class="card mb-16">
        <div class="card__title">${I('layers', 16)} 工业设备故障智能诊断 Agent · 部署架构图
          <span class="tag tag--blue" style="margin-left:8px">私有化部署 · 高性能推理 · 多端可用 · 业务闭环</span></div>
        <div class="arch">${layers}</div>
      </div>
      ${U.banner('success', '<b>实现工业设备故障诊断 Agent 的私有化部署，支撑三大生产基地稳定运行，保障生产安全高效！</b>')}`;
    // 监控运维 pane
    const monitorPane = `
      <div class="grid g-4 mb-16">${D.opsMetrics.map(U.kpi).join('')}</div>
      <div class="grid g-2 mb-16">
        ${U.card(`${I('server', 15)} 模型私有化部署`, `<table class="table"><thead><tr><th>模型</th><th>角色</th><th>量化</th><th>算力</th><th>健康</th><th>生成速度</th></tr></thead><tbody>
          ${D.modelDeploy.map(m => `<tr><td><b>${m.name}</b></td><td>${m.role}</td><td>${U.tag(m.quant, 'purple')}</td><td>${m.gpu}</td><td><span class="status-dot dot-green"></span>健康</td><td>${m.tps} tok/s</td></tr>`).join('')}</tbody></table>`)}
        ${U.card(`${I('trendingUp', 15)} p95 时延（今日）`, C.lineChart({ width: 460, height: 200, labels: ['00', '04', '08', '12', '16', '20', '24'], series: [{ name: 'p95', data: [4.1, 3.8, 3.5, 3.9, 4.2, 3.6, 3.2], color: '#f59e0b', showDots: true }] }))}
      </div>
      ${U.card(`${I('gitBranch', 15)} 灰度发布进度`, `<div class="flex gap-16" style="flex-wrap:wrap">
        ${[['5%', 'done', '指标达标，已放量'], ['50%', 'done', '指标达标，已放量'], ['100%', 'active', '进行中']].map(([p, s, d], i) => `<div class="flex items-center gap-10" style="flex:1;min-width:180px">
          <div style="width:34px;height:34px;border-radius:50%;background:${s === 'done' ? 'var(--c-success)' : 'var(--c-primary)'};color:#fff;display:grid;place-items:center;font-size:12px;flex-shrink:0;${s === 'active' ? 'box-shadow:var(--sh-blue)' : ''}">${s === 'done' ? '✓' : i + 1}</div>
          <div class="fs-13"><b>${p} 灰度</b><div class="text-3 fs-11">${d}</div></div></div>`).join('')}</div>`)}`;
    // 质量评测 pane
    const qualityPane = `
      <div class="grid g-3 mb-16">
        ${[['94.3', '%', '检索准确率 Hit@3'], ['98.6', '%', 'JSON Schema 合规率'], ['0', '%', '注入攻击成功率'], ['3.2', '×', '并发提升（vs 基线）'], ['3.2', 's', '端到端 p95 时延'], ['100', '%', '低置信转人工覆盖率']].map(([v, u, l]) => `<div class="big-stat"><div class="num" style="color:var(--c-success)">${v}<span class="unit">${u}</span></div><div class="lbl">${l}</div></div>`).join('')}
      </div>
      ${U.card(`${I('alertTriangle', 15)} Badcase 治理与缺陷归因 <span class="card__more" data-action="toast" data-msg="全部 56 条（演示）">全部 56 条 ›</span>`, `
        <table class="table"><thead><tr><th>Badcase ID</th><th>缺陷场景</th><th>归类</th><th>严重度</th><th>状态</th><th>日期</th></tr></thead><tbody>
        ${D.badcases.map(b => `<tr><td><b>${b.id}</b></td><td>${b.scene}</td><td>${U.tag(b.type, 'gray')}</td><td>${U.tag(b.severity, b.severity === '高' ? 'red' : 'orange')}</td><td>${U.tag(b.status, 'green')}</td><td class="text-3">${b.date}</td></tr>`).join('')}</tbody></table>`)}`;

    return `<div class="view">
      ${U.pageHead({ title: '私有化部署与全链路运维', sub: '工单 04 部署上线 · 工单 05 全链路监控 / Badcase 治理 / 自动化质量评测', right: `<span class="tag tag--green">${I('check', 12)} 生产环境运行中</span><button class="btn btn--ghost" data-action="toast" data-msg="运维手册下载（演示）">${I('download', 13)} 运维手册</button>` })}
      <div data-tabs="ops">
        <div class="tabs">
          <div class="tab-item active" data-tab="arch">${I('layers', 14)} 部署架构</div>
          <div class="tab-item" data-tab="monitor">${I('monitor', 14)} 监控运维</div>
          <div class="tab-item" data-tab="quality">${I('target', 14)} 质量评测</div>
        </div>
        <div class="tab-pane" data-pane="arch">${archPane}</div>
        <div class="tab-pane" data-pane="monitor" style="display:none">${monitorPane}</div>
        <div class="tab-pane" data-pane="quality" style="display:none">${qualityPane}</div>
      </div>
    </div>`;
  }

  /* =================================================================
   * 视图 7：系统设置
   * ================================================================= */
  function renderSettings() {
    return `<div class="view">
      ${U.pageHead({ title: '系统设置', sub: '账号权限 · 模型配置 · 知识库版本 · 告警规则 · 操作审计' })}
      <div class="grid g-2">
        ${U.card(`${I('users', 15)} 角色与权限`, `<div class="fs-13">已配置 5 类角色：超级管理员 / 设备主管 / 维修技师 / 专家审核员 / 只读访客。按基地、角色、作业资质隔离数据与操作权限。</div>`)}
        ${U.card(`${I('zap', 15)} 模型配置`, `<div class="fs-13">中心模型 Qwen-72B（FP8）/ 边缘模型 Qwen-14B（INT4）；嵌入 bge-large-zh-v1.5；Prompt 版本矩阵可回滚。</div>`)}
        ${U.card(`${I('bell', 15)} 告警规则`, `<div class="fs-13">ERR 代码类告警实时推送；低置信度（<0.75）自动转人工；SCADA 测点越限即时告警。</div>`)}
        ${U.card(`${I('gitBranch', 15)} 版本信息`, `<div class="fs-13">当前版本 <b>v1.0.0</b>（Tag）· 关联 Commit <b>a3f2c91</b> · 知识库版本 <b>v0.4-03-1</b></div>`)}
      </div>
    </div>`;
  }

  return { renderOverview, renderDiagnosis, renderDiagnosisRecords, renderRetrieval, renderWorkOrder, renderWorkOrderList, renderMonitoring, renderOps, renderSettings };
})();
