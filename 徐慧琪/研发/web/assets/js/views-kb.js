/* =====================================================================
 * views-kb.js —— 知识库子模块视图渲染层（工单 03-1 / 03-2）
 * 覆盖：知识库构建仪表盘 / 文档解析 / 多模态识别 / 知识抽取 / 语义分块 / 知识图谱
 * 说明：与 views.js 共享 UI / Charts / MockData；交互由 app.js 统一绑定
 * ===================================================================== */
const KbViews = (() => {
  const I = Icons.icon, C = Charts, U = UI, D = MockData;
  const colorBg = { blue: ['var(--c-primary-bg)', 'var(--c-primary)'], green: ['var(--c-success-bg)', 'var(--c-success)'], orange: ['var(--c-warning-bg)', '#d97706'], red: ['var(--c-danger-bg)', 'var(--c-danger)'], purple: ['#f3eeff', '#7c3aed'] };
  const mDot = (color, icon, size = 13) => { const [bg, fg] = colorBg[color] || colorBg.blue; return `<div class="metric__dot" style="background:${bg};color:${fg}">${I(icon, size)}</div>`; };
  /* 递归渲染树形列表 */
  function tree(nodes) {
    return nodes.map(n => `<div class="tree__node ${n.active ? 'active' : ''}" data-action="toast" data-msg="查看 ${n.label}（演示）" data-type="info">${I(n.icon || (n.children ? 'folder' : 'fileText'), 13)}<span>${n.label}</span></div>
      ${n.children ? `<div class="tree__children">${tree(n.children)}</div>` : ''}`).join('');
  }

  /* =================================================================
   * KB-1：知识库构建仪表盘（03-1 综合页）
   * ================================================================= */
  function renderKbDashboard() {
    const k = D.kbBuild;
    const parseItems = k.parseItems.map(p => `<div class="mb-10">
      <div class="flex justify-between fs-12"><span>${p.label}</span><span class="text-3">${p.done.toLocaleString()} / ${p.total.toLocaleString()}</span></div>
      <div class="progress mt-4 ${p.color ? 'progress--' + p.color : ''}"><span style="width:${(p.done / p.total * 100).toFixed(0)}%"></span></div></div>`).join('');
    const sources = k.sources.map(s => `<div class="text-center">
      <div style="width:40px;height:40px;border-radius:10px;background:${s.color}1a;color:${s.color};display:grid;place-items:center;margin:0 auto 6px">${I(s.icon, 20)}</div>
      <div class="fs-15" style="font-weight:700">${s.count}<span class="fs-11 text-3"> ${s.unit}</span></div><div class="fs-11 text-3">${s.type}</div></div>`).join('');
    const tableRows = k.tableRows.map(r => `<tr><td>${r.model}</td><td>${r.param}</td><td><b>${r.std}</b></td><td>${r.method}</td></tr>`).join('');
    const tags = k.knowledgeTags.map(t => `<div class="flex gap-8 py-1 fs-13"><span class="tag tag--blue" style="min-width:64px;justify-content:center">${t.k}</span><span>${t.v}</span></div>`).join('');
    const logs = k.graphBuild.logs.map(l => `<div class="flex gap-8 py-1 fs-12"><span class="text-3">${l.t}</span><span style="color:var(--c-success)">${I('check', 12)}</span><span class="text-2">${l.msg}</span></div>`).join('');
    const graphNodes = {
      nodes: [
        { id: 'inv', label: '汇川变频器', x: 50, y: 52, r: 32, color: '#1677ff' },
        { id: 'e', label: 'ERR04\n故障代码', x: 20, y: 20, r: 24, color: '#8b5cf6' },
        { id: 'i', label: 'IGBT模块\n(部件)', x: 80, y: 20, r: 24, color: '#10b981' },
        { id: 'o', label: '过流保护\n(原因)', x: 20, y: 82, r: 24, color: '#f59e0b' },
        { id: 'r', label: '更换模块\n(方案)', x: 80, y: 82, r: 24, color: '#ef4444' },
      ],
      edges: [{ from: 'e', to: 'inv', label: '对应' }, { from: 'i', to: 'inv', label: '部件' }, { from: 'o', to: 'inv', label: '原因' }, { from: 'r', to: 'inv', label: '方案' }],
    };
    return `<div class="view">
      ${U.pageHead({ icon: 'book', title: '工业知识库构建与管理', sub: '构建面向工业设备的多模态知识库，支持精准检索与智能推理', crumb: '知识库构建 <b>›</b> 构建仪表盘', right: `<button class="btn btn--ghost" data-action="toast" data-msg="返回知识库列表（演示）">${I('chevronLeft', 14)} 返回列表</button>` })}
      <div class="card mb-16">${U.stepperH(k.steps, k.activeStep)}</div>
      <div class="grid g-3 mb-16">
        ${U.card(`${I('activity', 15)} 任务执行状态`, `<div class="flex items-center gap-16">
          ${C.ring(k.parseProgress, { size: 116, label: k.parseProgress + '%', sub: '解析进度', color: '#1677ff' })}
          <div style="flex:1">${parseItems}<div class="fs-12 text-3 mt-8">预计剩余时间：${k.etaMin} 分钟</div></div></div>`)}
        ${U.card(`${I('database', 15)} 数据源概览`, `<div class="grid g-5">${sources}</div>
          <div class="divider"></div><div class="flex justify-between fs-13"><span class="text-2">总计：<b>${k.totalFiles.toLocaleString()}</b> 个文件</span><span class="text-3">${k.totalSize}</span></div>`)}
        ${U.card(`${I('target', 15)} 解析质量预览`, `<div class="flex items-center gap-16">
          <div><div class="fs-15" style="font-size:30px;font-weight:700;color:var(--c-success)">${k.accuracy}%</div><div class="fs-12 text-3">内容解析准确率</div><div class="fs-11 text-3">（目标 ${k.accuracyTarget}）</div></div>
          <div style="flex:1">${C.sparkline([95, 96, 96.5, 97, 97.8, 98.2, 98.5, 98.7], '#16a34a', 150, 40)}</div></div>`)}
      </div>
      <!-- 解析结果详情 -->
      <div class="card mb-16" data-tabs="kbparse">
        <div class="card__title">解析结果详情</div>
        <div class="tabs">
          <div class="tab-item" data-tab="struct">文档结构</div><div class="tab-item" data-tab="drawing">图纸解析</div>
          <div class="tab-item active" data-tab="table">表格抽取</div><div class="tab-item" data-tab="tag">知识标签</div><div class="tab-item" data-tab="case">故障案例</div>
        </div>
        <div class="tab-pane" data-pane="table">
          <div class="grid" style="grid-template-columns:170px 1.3fr 1fr 1fr;gap:16px">
            <div><div style="width:100%;height:130px;border-radius:8px;background:linear-gradient(135deg,#f1f5f9,#e2e8f0);display:grid;place-items:center;position:relative">${I('circuitBoard', 40)}<span style="position:absolute;bottom:6px;right:8px;width:24px;height:24px;border-radius:50%;background:var(--c-primary);color:#fff;display:grid;place-items:center">${I('search', 12)}</span></div><div class="text-center fs-11 text-3 mt-8">电气原理图（已识别）</div></div>
            <div><div class="fs-12 text-3 mb-8">抽取表格</div><table class="table"><thead><tr><th>设备型号</th><th>参数名称</th><th>标准值</th><th>检测方法</th></tr></thead><tbody>${tableRows}</tbody></table></div>
            <div><div class="fs-12 text-3 mb-8">抽取的知识标签</div>${tags}</div>
            <div><div class="fs-12 text-3 mb-8">知识来源追溯</div>
              <div class="kv" style="flex-direction:column;align-items:flex-start;gap:4px"><span class="fs-11 text-3">来源文件</span><span class="fs-13" style="font-weight:600">${k.sourceTrace.file}</span></div>
              <div class="kv" style="flex-direction:column;align-items:flex-start;gap:4px"><span class="fs-11 text-3">章节</span><span class="fs-13">${k.sourceTrace.section}</span></div>
              <div class="kv" style="flex-direction:column;align-items:flex-start;gap:4px"><span class="fs-11 text-3">页码</span><span class="fs-13">${k.sourceTrace.page}</span></div>
              <button class="btn btn--ghost btn--block mt-8" data-action="modal" data-modal="sourceDoc">${I('externalLink', 13)} 查看原文</button></div>
          </div>
        </div>
        <div class="tab-pane" data-pane="struct" style="display:none">${U.empty('文档结构树：章节层级 / 段落索引（演示）', 'folder')}</div>
        <div class="tab-pane" data-pane="drawing" style="display:none">${U.empty('图纸解析：元器件识别结果请见「多模态识别」页', 'image')}</div>
        <div class="tab-pane" data-pane="tag" style="display:none"><div class="grid g-3">${tags}</div></div>
        <div class="tab-pane" data-pane="case" style="display:none">${U.empty('已抽取故障案例 500 条，含根因 / 维修步骤 / 安全要求', 'fileCheck')}</div>
      </div>
      <!-- 图谱构建结果 + 构建统计 -->
      <div class="grid g-2">
        <div class="card" data-tabs="kbgraph">
          <div class="card__title">知识图谱构建结果</div>
          <div class="tabs"><div class="tab-item active" data-tab="rel">关系图谱</div><div class="tab-item" data-tab="ent">实体统计</div><div class="tab-item" data-tab="assoc">关联分析</div></div>
          <div class="tab-pane" data-pane="rel">
            <div class="flex" style="align-items:center">
              <div style="flex:1">${C.graphView(graphNodes, { width: 420, height: 260 })}</div>
              <div class="legend" style="flex-direction:column;gap:8px;align-items:flex-start">
                ${[['设备', '#1677ff'], ['故障', '#8b5cf6'], ['部件', '#10b981'], ['原因', '#f59e0b'], ['方案', '#ef4444']].map(([l, c]) => `<span class="legend__item"><span class="legend__swatch" style="background:${c}"></span>${l}</span>`).join('')}
              </div>
            </div>
          </div>
          <div class="tab-pane" data-pane="ent" style="display:none">${U.empty('实体统计：设备 / 部件 / 故障码 / 原因 / 方案', 'share2')}</div>
          <div class="tab-pane" data-pane="assoc" style="display:none">${U.empty('关联分析请见「知识图谱」页', 'share2')}</div>
        </div>
        ${U.card(`${I('barChart', 15)} 构建结果统计 <span class="card__more" data-action="nav" data-key="kb-graph">更多 ›</span>`, `
          <div class="grid g-4">
            <div class="text-center">${mDot('blue', 'fileText', 18)}<div class="metric__val" style="font-size:22px;margin-top:6px">${k.graphBuild.docs.toLocaleString()}<span class="fs-12 text-3"> 篇</span></div><div class="metric__label">知识文档</div></div>
            <div class="text-center">${mDot('orange', 'alertTriangle', 18)}<div class="metric__val" style="font-size:22px;margin-top:6px">${k.graphBuild.cases}<span class="fs-12 text-3"> 条</span></div><div class="metric__label">故障案例</div></div>
            <div class="text-center">${mDot('purple', 'share2', 18)}<div class="metric__val" style="font-size:22px;margin-top:6px">${k.graphBuild.entities}<span class="fs-12 text-3"> 个</span></div><div class="metric__label">图谱实体</div></div>
            <div class="text-center">${mDot('green', 'target', 18)}<div class="metric__val" style="font-size:22px;margin-top:6px;color:var(--c-success)">${k.graphBuild.top3}</div><div class="metric__label">检索效果 Top-3</div></div>
          </div>
          <div class="divider"></div><div class="fs-12 text-2 mb-8">构建日志</div>${logs}`)}
      </div>
    </div>`;
  }

  /* =================================================================
   * KB-2：文档解析仪表盘（03-1 文档解析）
   * ================================================================= */
  function renderDocParsing() {
    const d = D.docParsing;
    const stats = d.stats.map(s => `<div class="kpi"><div class="kpi__icon i-${s.color}">${I(s.icon, 22)}</div>
      <div><div class="kpi__val">${s.value}${s.unit ? `<small>${s.unit}</small>` : ''}</div>
      <div class="kpi__label">${s.label}${s.sub ? ` <span style="color:var(--c-text-2)">${s.sub}</span>` : ''}</div></div>
      ${s.trend ? `<div class="kpi__trend up">${s.trend}</div>` : ''}</div>`).join('');
    const catLegend = d.categories.map(c => `<div class="flex justify-between items-center py-1 fs-12"><span><span class="legend__swatch" style="background:${c.color};margin-right:6px"></span>${c.label}</span><b>${c.value}%</b></div>`).join('');
    const logs = d.logs.map(l => `<div class="tl-item tl-item--${l.state}"><div class="tl-item__text" style="font-weight:600">${l.title}</div><div class="tl-item__time">${l.time}</div>${l.detail ? `<div class="tl-item__time">${l.detail}</div>` : ''}</div>`).join('');
    const taskRows = d.tasks.map(t => `<tr>
      <td class="text-3" style="font-size:11px">${t.id}</td><td><b>${t.name}</b></td><td>${t.format}</td><td class="text-3">${t.size}</td><td>${t.category}</td>
      <td>${U.tag(t.status, t.statusType === 'success' ? 'green' : 'red')}</td><td class="text-3">${t.cost}</td>
      <td>${t.statusType === 'error' ? `<span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="toast" data-msg="已重新提交解析（演示）" data-type="success">重试</span>　` : ''}<span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="parseDetail">详情</span>　<span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="sourceDoc">追溯</span></td></tr>`).join('');
    return `<div class="view">
      ${U.pageHead({ icon: 'fileSearch', title: '工业维护文档智能解析与资产盘点', sub: '基于 GitHub 仓库，完成八大类工业维护文档的解析、结构化与资产管理', crumb: '知识库构建 <b>›</b> 文档解析', right: `<button class="btn btn--ghost" data-action="nav" data-key="kb">${I('chevronLeft', 14)} 返回列表</button>` })}
      <div class="grid g-4 mb-16">${stats}</div>
      <!-- 解析任务进度 -->
      <div class="card mb-16"><div class="flex items-center gap-20" style="flex-wrap:wrap">
        ${C.ring(d.progress.percent, { size: 110, label: d.progress.percent + '%', sub: '解析完成', color: '#1677ff' })}
        <div style="flex:1;min-width:280px">
          <div class="fs-15 mb-8" style="font-weight:600">解析任务进行中…</div>
          <div class="progress mb-8" style="height:10px"><span style="width:${d.progress.percent}%"></span></div>
          <div class="fs-12 text-3">已耗时：${d.progress.elapsed}　预计剩余：${d.progress.remain}　并发数：${d.progress.concurrency}</div>
        </div>
        <button class="btn btn--primary" id="btn-parse-toggle" data-running="1">${I('pause', 14)} 暂停任务</button>
      </div></div>
      <div class="grid g-3 mb-16">
        ${U.card(`${I('pieChart', 15)} 文档分类统计`, `<div class="flex items-center gap-16">
          ${C.donut(d.categories, { size: 150, centerLabel: d.totalFiles.toLocaleString(), centerSub: '总文件' })}
          <div style="flex:1">${catLegend}</div></div>`)}
        <div class="card" data-tabs="docpreview">
          <div class="card__title">解析结果预览</div>
          <div class="tabs"><div class="tab-item active" data-tab="doc">结构化文档</div><div class="tab-item" data-tab="tbl">表格数据</div><div class="tab-item" data-tab="img">图片切片</div><div class="tab-item" data-tab="dwg">图纸解析</div></div>
          <div class="tab-pane" data-pane="doc">
            <div class="flex gap-12">
              <div style="width:80px;height:104px;border-radius:6px;background:linear-gradient(135deg,#dbeafe,#bfdbfe);display:grid;place-items:center;flex-shrink:0">${I('fileText', 32)}</div>
              <div style="flex:1" class="fs-12">
                ${[['文件名称', d.preview.name], ['所属分类', d.preview.category], ['页码范围', d.preview.pages], ['章节标题', d.preview.section], ['表格数量', d.preview.tables], ['图片数量', d.preview.images]].map(([k2, v]) => `<div class="flex py-1"><span class="text-3" style="width:64px">${k2}</span><span style="font-weight:600">${v}</span></div>`).join('')}
              </div></div>
            <div class="text-right mt-8"><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="parseDetail">查看详情 ›</span></div>
          </div>
          <div class="tab-pane" data-pane="tbl" style="display:none">${U.empty('表格数据：已抽取 12 张表格', 'fileText')}</div>
          <div class="tab-pane" data-pane="img" style="display:none">${U.empty('图片切片：已切分 48 张图片', 'image')}</div>
          <div class="tab-pane" data-pane="dwg" style="display:none">${U.empty('图纸解析请见「多模态识别」页', 'circuitBoard')}</div>
        </div>
        ${U.card(`${I('history', 15)} 解析任务日志`, `<div class="timeline">${logs}</div><div class="text-right mt-8"><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="processLog">查看全部日志 ›</span></div>`)}
      </div>
      <!-- 解析任务详情表 -->
      ${U.card(`${I('listChecks', 15)} 解析任务详情`, `
        <div class="flex gap-12 mb-16" style="flex-wrap:wrap">
          <input class="input" placeholder="请输入文件名或资产ID" style="width:280px"/>
          <button class="btn btn--ghost" data-action="toast" data-msg="已按条件检索（演示）" data-type="info">${I('search', 13)} 检索</button>
          <button class="btn btn--primary" style="margin-left:auto" data-action="toast" data-msg="解析报告导出成功（演示）" data-type="success">${I('download', 13)} 导出报告</button></div>
        <table class="table"><thead><tr><th>资产ID</th><th>文件名称</th><th>文件格式</th><th>文件大小</th><th>分类</th><th>解析状态</th><th>耗时</th><th>操作</th></tr></thead><tbody>${taskRows}</tbody></table>
        <div class="flex justify-between items-center mt-16"><span class="fs-12 text-3">共 ${d.totalRecords.toLocaleString()} 条记录，当前显示 1-5 条</span>${U.pagination(d.totalRecords, 1, 5)}</div>`)}
    </div>`;
  }

  /* =================================================================
   * KB-3：多模态识别（03-1 图纸/表格识别）
   * ================================================================= */
  function renderMultimodal() {
    const m = D.multimodal;
    const stats = m.stats.map(s => `<div class="kpi"><div class="kpi__icon i-${s.color}">${I(s.icon, 22)}</div>
      <div><div class="kpi__val">${s.value}<small>${s.unit}</small></div><div class="kpi__label">${s.label}</div></div>
      ${s.trend ? `<div class="kpi__trend up">${s.trend}</div>` : ''}</div>`).join('');
    // 电气原理图 SVG（电机控制回路示意）
    const blueprint = `<svg viewBox="0 0 460 300" xmlns="http://www.w3.org/2000/svg">
      <rect width="460" height="300" fill="#fff"/>
      ${['L1', 'L2', 'L3', 'N'].map((t, i) => `<text x="${60 + i * 30}" y="24" font-size="11" fill="#334155">${t}</text><line x1="${64 + i * 30}" y1="30" x2="${64 + i * 30}" y2="70" stroke="#334155" stroke-width="1.4"/>`).join('')}
      <line x1="64" y1="70" x2="64" y2="100" stroke="#334155" stroke-width="1.4"/>
      <text x="48" y="118" font-size="12" fill="#0f172a" font-weight="600">QF</text>
      <line x1="58" y1="104" x2="72" y2="122" stroke="#0f172a" stroke-width="1.6"/><line x1="72" y1="104" x2="58" y2="122" stroke="#0f172a" stroke-width="1.6"/>
      <line x1="64" y1="124" x2="64" y2="150" stroke="#334155" stroke-width="1.4"/>
      <text x="48" y="168" font-size="12" fill="#0f172a" font-weight="600">KM</text>
      <rect x="52" y="150" width="24" height="16" fill="none" stroke="#0f172a" stroke-width="1.4"/>
      <line x1="64" y1="166" x2="64" y2="196" stroke="#334155" stroke-width="1.4"/>
      <text x="48" y="212" font-size="12" fill="#0f172a" font-weight="600">FR</text>
      <rect x="50" y="196" width="28" height="18" fill="none" stroke="#0f172a" stroke-width="1.4"/><path d="M50 205 q7 -8 14 0 t14 0" fill="none" stroke="#0f172a" stroke-width="1.2"/>
      <line x1="64" y1="214" x2="64" y2="240" stroke="#334155" stroke-width="1.4"/>
      <circle cx="64" cy="256" r="18" fill="none" stroke="#0f172a" stroke-width="1.6"/><text x="56" y="261" font-size="12" fill="#0f172a">M</text><text x="58" y="272" font-size="10" fill="#0f172a">3~</text>
      <rect x="180" y="90" width="90" height="60" fill="none" stroke="#64748b" stroke-width="1.2" stroke-dasharray="4 3"/>
      <rect x="200" y="105" width="50" height="30" fill="#f1f5f9" stroke="#0f172a" stroke-width="1.4"/><text x="208" y="124" font-size="12" fill="#0f172a" font-weight="600">PLC</text>
      <line x1="250" y1="120" x2="300" y2="120" stroke="#334155" stroke-width="1.4"/>
      <text x="306" y="112" font-size="11" fill="#0f172a">SB1</text><circle cx="312" cy="120" r="5" fill="none" stroke="#0f172a" stroke-width="1.2"/>
      <line x1="312" y1="125" x2="312" y2="160" stroke="#334155" stroke-width="1.4"/>
      <text x="306" y="176" font-size="11" fill="#0f172a">SB2</text><circle cx="312" cy="168" r="5" fill="none" stroke="#0f172a" stroke-width="1.2"/>
      <line x1="312" y1="173" x2="312" y2="210" stroke="#334155" stroke-width="1.4"/>
      <rect x="300" y="210" width="24" height="14" fill="none" stroke="#0f172a" stroke-width="1.4"/><text x="330" y="221" font-size="11" fill="#0f172a">KM</text>
      <line x1="200" y1="135" x2="120" y2="180" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/>
      <text x="150" y="70" font-size="11" fill="#64748b">主回路</text><text x="300" y="70" font-size="11" fill="#64748b">控制回路</text>
    </svg>`;
    const compRows = m.components.map(c => `<tr><td><b>${c.code}</b></td><td>${c.name}</td><td>${c.func}</td><td class="text-3">${c.relation}</td></tr>`).join('');
    const connRows = m.connections.map(c => `<tr><td><b>${c.from}</b></td><td>${I('arrowRight', 12)} <b>${c.to}</b></td><td>${U.tag(c.type, c.type === '主回路' ? 'blue' : 'purple')}</td><td class="text-3">${c.desc}</td></tr>`).join('');
    const tblRows = m.tableResult.map(t => `<tr><td>${t.no}</td><td>${t.param}</td><td><b>${t.value}</b></td><td>${t.unit}</td><td class="text-3">${t.note}</td></tr>`).join('');
    const tableCard = U.card(`${I('fileText', 15)} 表格识别结果 <button class="btn btn--ghost btn--sm" style="margin-left:auto" data-action="toast" data-msg="已导出 Excel（演示）" data-type="success">${I('download', 12)} 导出Excel</button>`,
      `<table class="table"><thead><tr><th>序号</th><th>参数名称</th><th>额定值</th><th>单位</th><th>备注</th></tr></thead><tbody>${tblRows}</tbody></table>`);
    return `<div class="view">
      ${U.pageHead({ icon: 'scanLine', title: '电气原理图与复杂表格多模态识别', sub: '基于多模态大模型，精准识别电气图纸、控制回路和复杂表格，提取结构化知识', crumb: '知识库构建 <b>›</b> 多模态解析', right: `<button class="btn btn--ghost" data-action="nav" data-key="kb">${I('chevronLeft', 14)} 返回列表</button>` })}
      <div class="grid g-4 mb-16">${stats}</div>
      <div data-tabs="mm">
        <div class="tabs"><div class="tab-item active" data-tab="drawing">图纸识别</div><div class="tab-item" data-tab="table">表格识别</div><div class="tab-item" data-tab="compare">结果对比</div><div class="tab-item" data-tab="log">解析日志</div></div>
        <!-- 图纸识别 -->
        <div class="tab-pane" data-pane="drawing">
          <div class="grid" style="grid-template-columns:1fr 1.1fr;gap:16px;align-items:start">
            <div>
              <div class="card mb-16"><div class="card__title">${I('image', 15)} 原图预览</div>
                <div class="blueprint"><div class="blueprint__tools">
                  <span class="tool" data-zoom="out">${I('zoomOut', 14)}</span><span class="zoom-pct" data-zoom-pct>100%</span><span class="tool" data-zoom="in">${I('zoomIn', 14)}</span><span class="tool" data-action="toast" data-msg="全屏预览（演示）">${I('maximize', 14)}</span>
                </div><div class="graph-zoom" style="transition:transform .2s;transform-origin:top left">${blueprint}</div></div>
              </div>
              ${tableCard}
            </div>
            <div class="card" data-tabs="mmres">
              <div class="card__title">${I('circuitBoard', 15)} 识别结果</div>
              <div class="tabs"><div class="tab-item active" data-tab="comp">元器件信息</div><div class="tab-item" data-tab="conn">连接关系</div><div class="tab-item" data-tab="loop">控制回路</div><div class="tab-item" data-tab="summary">图纸摘要</div></div>
              <div class="tab-pane" data-pane="comp"><table class="table"><thead><tr><th>元器件编号</th><th>元器件名称</th><th>功能说明</th><th>关联关系</th></tr></thead><tbody>${compRows}</tbody></table></div>
              <div class="tab-pane" data-pane="conn" style="display:none"><table class="table"><thead><tr><th>起点</th><th>终点</th><th>回路类型</th><th>说明</th></tr></thead><tbody>${connRows}</tbody></table></div>
              <div class="tab-pane" data-pane="loop" style="display:none">${U.empty('控制回路：PLC → KM 线圈 → 主触点 → FR → M', 'network')}</div>
              <div class="tab-pane" data-pane="summary" style="display:none"><div class="fs-13 text-2">本图为电机控制回路图，通过 PLC 控制接触器 KM 的线圈通断，实现电机 M 的启停；主回路经 QF 断路器、KM 主触点、FR 热继电器对电机进行短路与过载保护。</div></div>
              <div class="divider"></div>
              <div class="card__title" style="font-size:13px">${I('fileText', 14)} 结构化JSON结果</div>
              ${U.codeBox(m.jsonText)}
              <div class="divider"></div>
              <div class="card__title" style="font-size:13px">${I('shieldCheck', 14)} 识别质量与人工复核</div>
              <div class="flex items-center gap-10 mb-8"><span style="color:var(--c-success)">${I('checkCircle', 20)}</span><div><b>识别质量：${m.quality.level}</b><div class="fs-11 text-3">${m.quality.desc}</div></div></div>
              <div class="flex items-center gap-8 mb-12"><div class="progress progress--green" style="flex:1"><span style="width:${m.quality.score}%"></span></div><b style="color:var(--c-success)">${m.quality.score}%</b></div>
              <div class="banner banner--warn mb-12">${I('alertTriangle', 16)}<div style="flex:1">需人工复核：${m.quality.reviewCount} 个（${m.quality.reviewDesc}）</div><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="review">查看详情 ›</span></div>
              <div class="flex gap-12"><button class="btn btn--ghost" style="flex:1" data-action="toast" data-msg="解析结果已下载（演示）" data-type="success">${I('download', 14)} 下载解析结果</button>
                <button class="btn btn--primary" style="flex:1" data-action="toast" data-msg="已确认并提交至知识库" data-type="success">${I('check', 14)} 确认并提交</button></div>
            </div>
          </div>
        </div>
        <!-- 表格识别 -->
        <div class="tab-pane" data-pane="table" style="display:none">${tableCard}</div>
        <!-- 结果对比 -->
        <div class="tab-pane" data-pane="compare" style="display:none">
          <div class="grid g-2">
            ${U.card('原始图纸', `<div class="blueprint">${blueprint}</div>`)}
            ${U.card('识别结构化结果', `<table class="table"><thead><tr><th>编号</th><th>名称</th><th>功能</th><th>关联</th></tr></thead><tbody>${compRows}</tbody></table>`)}
          </div>
        </div>
        <!-- 解析日志 -->
        <div class="tab-pane" data-pane="log" style="display:none">${U.card('解析日志', U.timeline([
          { time: '10:24:36', text: '图纸 DIAG-20251124-001 识别完成，提取 5 个元器件、5 条连接关系', state: 'done' },
          { time: '10:24:20', text: '多模态模型识别中（MinerU + VLM）', state: 'done' },
          { time: '10:24:15', text: '开始解析：电气原理图.dwg', state: 'done' },
        ]))}</div>
      </div>
    </div>`;
  }

  /* =================================================================
   * KB-4：知识抽取驾驶舱（03-1 知识抽取）
   * ================================================================= */
  function renderExtraction() {
    const e = D.extraction;
    const effect = e.effect.map(x => `<div class="metric" style="align-items:center;text-align:center">
      ${mDot(x.color, x.icon, 20)}<div class="fs-12 text-3 mt-8">${x.label}</div>
      <div class="metric__val" style="font-size:22px">${x.value}<span class="fs-12 text-3"> ${x.unit}</span></div></div>`).join('');
    const caseList = e.cases.map(c => `<div class="tree__node ${c.active ? 'active' : ''}" style="padding:10px 12px;margin-bottom:6px" data-action="toast" data-msg="切换到：${c.title}（演示）" data-type="info">${c.title}</div>`).join('');
    const qualityChart = C.lineChart({ width: 300, height: 120, labels: ['', '', '', '', '', '', '', ''], series: [{ name: '完成度', data: e.quality.trend, color: '#1677ff', showDots: true }], showArea: false });
    return `<div class="view">
      ${U.pageHead({ icon: 'fileSearch', title: '工业知识抽取与元数据标准化', sub: '从多源工业文档中抽取标准化知识，构建可检索、可推理的工业知识库', crumb: '知识库构建 <b>›</b> 工业知识抽取', right: `<button class="btn btn--ghost" data-action="nav" data-key="kb">${I('chevronLeft', 14)} 返回列表</button>` })}
      <div class="card mb-16">${U.stepperH(e.steps, e.activeStep)}</div>
      <div class="grid mb-16" style="grid-template-columns:1.1fr 1.4fr">
        ${U.card(`${I('activity', 15)} 抽取任务概览`, `<div class="flex items-center gap-20">
          ${C.ring(e.overview.percent, { size: 120, label: e.overview.percent + '%', sub: '抽取中', color: '#1677ff' })}
          <div style="flex:1" class="fs-13">
            <div class="flex justify-between py-2"><span class="text-2">${I('fileText', 13)} 已处理文档</span><b>${e.overview.processed} / ${e.overview.total}</b></div>
            <div class="flex justify-between py-2"><span class="text-2">${I('checkCircle', 13)} 抽取知识条目</span><b>${e.overview.items.toLocaleString()} 条</b></div>
            <div class="flex justify-between py-2"><span class="text-2">${I('clock', 13)} 预计剩余时间</span><b>${e.overview.remain}</b></div>
          </div></div>`)}
        ${U.card(`${I('zap', 15)} 知识抽取效果`, `<div class="grid g-4">${effect}</div>`)}
      </div>
      <div class="grid mb-16" style="grid-template-columns:1.4fr 1fr">
        <div class="card" data-tabs="extract">
          <div class="card__title">抽取结果预览</div>
          <div class="tabs"><div class="tab-item active" data-tab="case">故障案例</div><div class="tab-item" data-tab="check">点检标准</div><div class="tab-item" data-tab="spare">备件清单</div><div class="tab-item" data-tab="plan">应急预案</div></div>
          <div class="tab-pane" data-pane="case">
            <div class="grid" style="grid-template-columns:220px 1fr;gap:16px">
              <div><div class="tree">${caseList}</div></div>
              <div>
                <div class="flex justify-between items-center mb-8"><span class="fs-12 text-3">结构化字段</span>${U.tag('置信度：' + e.confidence + '%', 'green')}</div>
                ${U.fieldRows(e.fields)}
                <div class="text-right mt-8"><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="chunkJson">查看完整结构化数据 ›</span></div>
              </div>
            </div>
          </div>
          <div class="tab-pane" data-pane="check" style="display:none">${U.empty('点检标准：绝缘≥0.5MΩ / 接地≤4Ω / 温度≤70℃…', 'listChecks')}</div>
          <div class="tab-pane" data-pane="spare" style="display:none">${U.empty('备件清单：已抽取 1,927 条备件信息', 'box')}</div>
          <div class="tab-pane" data-pane="plan" style="display:none">${U.empty('应急预案：已抽取应急处置流程', 'fileText')}</div>
        </div>
        ${U.card(`${I('target', 15)} 知识抽取质量`, `
          <div class="text-center mb-8"><span style="color:var(--c-success)">${I('checkCircle', 22)}</span><div class="fs-15" style="font-size:26px;font-weight:700">抽取完成度 ${e.quality.complete}%</div><div class="fs-11 text-3">（目标 ≥${e.quality.target}%）</div></div>
          ${qualityChart}
          <div class="grid g-3 mt-12">
            <div class="text-center"><div class="fs-15" style="font-weight:700">${e.quality.entityAcc}%</div><div class="fs-11 text-3">实体识别准确率</div></div>
            <div class="text-center"><div class="fs-15" style="font-weight:700">${e.quality.relationAcc}%</div><div class="fs-11 text-3">关系抽取准确率</div></div>
            <div class="text-center"><div class="fs-15" style="font-weight:700">${e.quality.normalizeRate}%</div><div class="fs-11 text-3">规范化率</div></div>
          </div>`)}
      </div>
      <div class="grid" style="grid-template-columns:1.4fr 1fr">
        ${U.card(`${I('gitMerge', 15)} 清洗与标准化对照`, `
          <div class="tabs"><div class="tab-item">原始数据</div><div class="tab-item active">清洗后结果</div></div>
          <div class="flex gap-12 items-center" style="flex-wrap:wrap">
            <div style="flex:1;min-width:200px">${U.codeBox(e.cleanBefore, { copy: false })}</div>
            <div style="color:var(--c-primary)">${I('arrowRight', 22)}</div>
            <div style="flex:1;min-width:200px">${U.codeBox(e.cleanAfter, { copy: false })}</div>
          </div>`)}
        ${U.card(`${I('alertTriangle', 15)} 异常处理与人工复核 <span class="tag tag--orange" style="margin-left:auto">${e.reviewPending} 项待审核</span>`, `
          <table class="table"><thead><tr><th>字段/问题</th><th>问题描述</th><th>处理状态</th><th>操作</th></tr></thead><tbody>
          ${e.reviews.map(r => `<tr><td style="font-family:Consolas,monospace;font-size:12px">${r.field}</td><td>${r.issue}</td><td>${U.tag(r.status, 'orange')}</td><td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="review">查看</span></td></tr>`).join('')}</tbody></table>
          <div class="flex gap-12 mt-16"><button class="btn btn--ghost" style="flex:1" data-action="toast" data-msg="已批量提交审核" data-type="success">批量提交审核</button>
          <button class="btn btn--primary" style="flex:1" data-action="toast" data-msg="抽取报告导出成功（演示）" data-type="success">${I('download', 13)} 导出抽取报告</button></div>`)}
      </div>
    </div>`;
  }

  /* =================================================================
   * KB-5：语义分块与向量库（03-1 语义分块）
   * ================================================================= */
  function renderChunking() {
    const c = D.chunking;
    const stats = c.stats.map(s => `<div class="kpi"><div class="kpi__icon i-${s.color}">${I(s.icon, 22)}</div>
      <div style="flex:1"><div class="kpi__val">${s.value}<small>${s.unit || ''}</small></div><div class="kpi__label">${s.label}</div>
      ${s.progress != null ? `<div class="progress progress--green mt-8"><span style="width:${s.progress}%"></span></div>` : ''}</div></div>`).join('');
    const legend = c.strategyCompare.groups.map(g => `<span class="legend__item"><span class="legend__swatch" style="background:${g.color}"></span>${g.name}</span>`).join('');
    const cd = c.chunkDetail;
    const chunkCard = `<div class="fs-12">
      <div class="flex justify-between items-center mb-8" style="flex-wrap:wrap;gap:6px"><span class="tag tag--blue">Chunk ID：${cd.id}</span><span class="tag tag--green">confidence：${cd.confidence}</span></div>
      <div class="fs-13 mb-8" style="font-weight:700">${cd.title}</div>
      <div class="mb-8"><b>故障现象：</b>${cd.symptom}</div>
      <div class="mb-8"><b>根本原因：</b>${cd.rootCause}</div>
      <div class="mb-8"><b>维修步骤：</b>${cd.repairSteps}</div>
      <div class="mb-8"><b>安全要求：</b>${cd.safety}</div>
      <div class="fs-11 text-3 mt-8">来源：${cd.source}</div></div>`;
    const buildTasks = c.buildTasks.map(t => `<div class="flex items-center gap-10 py-2">
      <span style="color:${t.state === 'done' ? 'var(--c-success)' : t.state === 'active' ? 'var(--c-primary)' : '#cbd5e1'}">${I(t.state === 'done' ? 'checkCircle' : t.state === 'active' ? 'refresh' : 'clock', 16)}</span>
      <span class="fs-13" style="flex:1">${t.label}</span>
      <span class="fs-12 text-3">${t.percent != null ? t.percent + '%' : '待开始'}</span>
      <span class="fs-12 text-3">${t.time || ''}</span></div>`).join('');
    const versionRows = c.versions.map(v => `<tr><td><b>${v.ver}</b></td><td class="text-3">${v.time}</td><td>${v.chunks}</td><td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="versionDetail">详情</span></td></tr>`).join('');
    return `<div class="view">
      ${U.pageHead({ icon: 'box', title: '工业语义锚点分块与向量知识库构建', sub: '基于工业语义锚点，构建高质量的分层向量知识库，支持精准检索与智能诊断', crumb: '知识库构建 <b>›</b> 语义分块与向量构建', right: `<button class="btn btn--ghost" data-action="nav" data-key="kb">${I('chevronLeft', 14)} 返回列表</button>` })}
      <div class="card mb-16">${U.stepperH(c.steps, c.activeStep)}</div>
      <div class="grid g-4 mb-16">${stats}</div>
      <div class="grid mb-16" style="grid-template-columns:1fr 1.2fr;align-items:start">
        ${U.card(`${I('barChart', 15)} 分块策略对比分析 ${I('info', 12)}`, `
          <div class="legend mb-12" style="justify-content:center">${legend}</div>
          ${C.groupBarChart({ width: 440, height: 230, labels: c.strategyCompare.labels, groups: c.strategyCompare.groups, yMax: 100 })}
          <div class="text-center fs-11 text-3">Hit@3（%）指标对比：语义锚点 / Parent-Child 切块显著优于固定切块</div>`)}
        <div class="card" data-tabs="chunk">
          <div class="card__title">块详情预览</div>
          <div class="tabs"><div class="tab-item active" data-tab="semantic">语义锚点分块</div><div class="tab-item" data-tab="pc">Parent-Child分块</div><div class="tab-item" data-tab="fixed">固定切块</div></div>
          <div class="tab-pane" data-pane="semantic">
            <div class="grid" style="grid-template-columns:180px 1fr;gap:16px">
              <div class="tree">${tree(c.tree)}</div>
              <div style="background:#f8fafc;border-radius:10px;padding:12px">${chunkCard}</div>
            </div>
          </div>
          <div class="tab-pane" data-pane="pc" style="display:none">${U.empty('Parent-Child 分块：父块保留上下文，子块用于精准检索', 'box')}</div>
          <div class="tab-pane" data-pane="fixed" style="display:none">${U.empty('固定切块：按固定长度切分，上下文完整性较差', 'box')}</div>
        </div>
      </div>
      <div class="grid g-3 mb-16">
        ${U.card(`${I('listChecks', 15)} 构建任务进度`, buildTasks)}
        ${U.card(`${I('database', 15)} 向量库统计`, `
          <div class="grid g-2">
            <div class="text-center"><div class="fs-12 text-3">总 Chunk 数</div><div class="fs-15" style="font-size:24px;font-weight:700">${c.vectorStats.totalChunks}</div></div>
            <div class="text-center"><div class="fs-12 text-3">向量库大小</div><div class="fs-15" style="font-size:24px;font-weight:700">${c.vectorStats.size}</div></div>
            <div class="text-center"><div class="fs-12 text-3">实体覆盖数</div><div class="fs-15" style="font-size:24px;font-weight:700">${c.vectorStats.entities}</div></div>
            <div class="text-center"><div class="fs-12 text-3">索引类型</div><div class="fs-15" style="font-size:24px;font-weight:700">${c.vectorStats.indexType}</div></div>
          </div>
          <div class="divider"></div><div class="fs-12 text-3 mb-8">支持过滤：</div>
          <div class="flex gap-8" style="flex-wrap:wrap">${c.vectorStats.filters.map(f => U.tag(f, 'blue')).join('')}</div>`)}
        ${U.card(`${I('history', 15)} 版本管理与快照 <span class="card__more" data-action="toast" data-msg="更多版本（演示）">更多 ›</span>`, `
          <table class="table"><thead><tr><th>版本号</th><th>创建时间</th><th>Chunk 数</th><th>操作</th></tr></thead><tbody>${versionRows}</tbody></table>
          <button class="btn btn--ghost btn--block mt-12" data-action="toast" data-msg="快照创建成功（演示）" data-type="success">${I('download', 13)} 创建快照</button>`)}
      </div>
      <div class="banner banner--success">${I('checkCircle', 18)}<div style="flex:1">语义分块完成！共生成 <b>48,732</b> 个高质量 Chunk，已写入 Milvus 向量库。</div>
        <button class="btn btn--primary" data-action="toast" data-msg="进入向量库管理（演示）" data-type="info">${I('send', 14)} 进入向量库管理 →</button></div>
    </div>`;
  }

  /* =================================================================
   * KB-6：知识图谱（03-1 知识图谱）
   * ================================================================= */
  function renderGraph() {
    const g = D.graph;
    const stats = [
      { label: '抽取实体数', value: g.stats.entities.value.toLocaleString(), delta: g.stats.entities.delta, icon: 'fileText', color: 'blue' },
      { label: '关系数量', value: g.stats.relations.value.toLocaleString(), delta: g.stats.relations.delta, icon: 'share2', color: 'blue' },
      { label: '实体类型', value: g.stats.types.value + ' 类', icon: 'box', color: 'blue' },
      { label: '设备覆盖率', value: g.stats.coverage.value + '%', icon: 'database', color: 'blue' },
    ].map(s => `<div class="kpi"><div class="kpi__icon i-${s.color}">${I(s.icon, 22)}</div>
      <div><div class="kpi__val">${s.value}</div><div class="kpi__label">${s.label}${s.delta ? ` <span style="color:var(--c-success)">${s.delta}</span>` : ''}</div></div></div>`).join('');
    const legend = g.legend.map(l => `<span class="legend__item"><span class="legend__swatch" style="background:${l.color};border-radius:50%"></span>${l.label}</span>`).join('');
    const qr = g.queryResults.map(r => `<div class="flex gap-10 py-2 dashed-b" style="cursor:pointer" data-action="modal" data-modal="knowledgePreview">
      <div style="width:32px;height:32px;border-radius:8px;background:${(colorBg[r.color] || colorBg.blue)[0]};color:${(colorBg[r.color] || colorBg.blue)[1]};display:grid;place-items:center;flex-shrink:0">${I(r.icon, 16)}</div>
      <div style="flex:1"><div class="fs-13" style="font-weight:600">${r.title}</div>
        <div class="mt-4">${r.tags.map(t => U.tag(t, 'gray')).join(' ')}</div>
        <div class="fs-11 text-3 mt-4" style="white-space:pre-line">${r.snippet}</div></div>${I('chevronRight', 14)}</div>`).join('');
    const tasks = g.buildTasks.map(t => `<tr><td><b>${t.id}</b></td><td class="text-3">${t.time}</td><td>${t.source}</td><td>${U.tag(t.status, 'green')}</td><td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="versionDetail">查看</span></td></tr>`).join('');
    const relLegend = g.relationDist.map(d => `<div class="flex justify-between items-center py-1 fs-12"><span><span class="legend__swatch" style="background:${d.color};margin-right:6px"></span>${d.label}</span><b>${d.value}%</b></div>`).join('');
    return `<div class="view">
      ${U.pageHead({ icon: 'share2', title: '工业故障知识图谱抽取与构建', sub: '基于故障案例、设备台账、备件信息等多源数据，构建工业设备故障知识图谱', crumb: '知识库构建 <b>›</b> 知识图谱', right: `<span class="tag tag--outline">${I('calendar', 12)} 近30天 ${I('chevronDown', 11)}</span><button class="btn btn--primary" data-action="toast" data-msg="已触发图谱重新构建（演示）" data-type="success">${I('refresh', 13)} 重新构建</button>` })}
      <div class="grid g-4 mb-16">${stats}</div>
      <div data-tabs="kg">
        <div class="tabs"><div class="tab-item active" data-tab="overview">图谱总览</div><div class="tab-item" data-tab="entity">实体管理</div><div class="tab-item" data-tab="relation">关系管理</div><div class="tab-item" data-tab="log">构建日志</div><div class="tab-item" data-tab="cypher">Cypher查询</div></div>
        <!-- 图谱总览 -->
        <div class="tab-pane" data-pane="overview">
          <div class="card mb-16"><div class="grid" style="grid-template-columns:1fr 320px;gap:16px">
            <div>
              <div class="flex justify-between items-center mb-8">
                <div class="fs-13" style="font-weight:600">${I('share2', 14)} 工业知识图谱关系图谱</div>
                <div class="flex gap-6"><span class="tag tag--blue" style="cursor:pointer">图谱视图</span><span class="tag tag--outline" style="cursor:pointer" data-action="toast" data-msg="列表视图（演示）">列表视图</span><span class="tag tag--outline" style="cursor:pointer" data-action="modal" data-modal="graphFull">全屏</span></div>
              </div>
              <div class="flex" style="align-items:center">
                <div style="flex:1;position:relative">
                  <div class="graph-zoom" style="transition:transform .2s;transform-origin:center">${C.graphView(g, { width: 640, height: 380 })}</div>
                  <div style="position:absolute;left:0;bottom:0;display:flex;flex-direction:column;gap:4px;background:#fff;border:1px solid var(--c-border-light);border-radius:8px;padding:4px">
                    <span class="tool" data-zoom="in" style="cursor:pointer;padding:4px">${I('plus', 14)}</span>
                    <span class="tool" data-zoom="out" style="cursor:pointer;padding:4px">${I('minus', 14)}</span>
                    <span class="tool" data-zoom="reset" style="cursor:pointer;padding:4px">${I('target', 14)}</span>
                  </div>
                </div>
                <div class="legend" style="flex-direction:column;gap:8px;align-items:flex-start">${legend}</div>
              </div>
            </div>
            <div>
              <div class="fs-13 mb-8" style="font-weight:600">图谱查询示例</div>
              <div class="flex gap-6 mb-12"><input class="input" value="${g.queryExample.input}" style="font-size:12px" id="kg-query"/><button class="btn btn--primary" data-action="toast" data-msg="查询完成，返回 5 条结果（演示）" data-type="success">查询</button></div>
              <div class="flex justify-between fs-12 mb-8"><span>查询结果（共 ${g.queryExample.results} 条）</span><span class="text-3" style="color:var(--c-primary);cursor:pointer" data-action="toast" data-msg="查看全部（演示）">查看全部 ›</span></div>
              ${qr}
            </div>
          </div></div>
          <div class="grid g-2">
            <div class="card" data-tabs="kgstat">
              <div class="card__title">图谱统计分析</div>
              <div class="tabs"><div class="tab-item" data-tab="ent">实体统计</div><div class="tab-item active" data-tab="rel">关系统计</div><div class="tab-item" data-tab="hot">热门故障码</div><div class="tab-item" data-tab="dev">设备分布</div></div>
              <div class="tab-pane" data-pane="rel">
                <div class="flex items-center gap-16">
                  ${C.donut(g.relationDist, { size: 150, centerLabel: g.stats.relations.value.toLocaleString(), centerSub: '关系总数' })}
                  <div style="flex:1">${relLegend}</div>
                </div>
                <div class="divider"></div>
                <div class="fs-12 text-2 mb-8">近30天增长趋势 <span class="legend" style="float:right"><span class="legend__item"><span class="legend__swatch" style="background:#1677ff"></span>实体数</span><span class="legend__item"><span class="legend__swatch" style="background:#10b981"></span>关系数</span></span></div>
                ${C.lineChart({ width: 440, height: 160, labels: g.trend30.labels, series: [{ name: '实体数', data: g.trend30.entities, color: '#1677ff' }, { name: '关系数', data: g.trend30.relations, color: '#10b981' }] })}
              </div>
              <div class="tab-pane" data-pane="ent" style="display:none">${U.empty('实体统计：按设备 / 部件 / 故障码分类统计', 'box')}</div>
              <div class="tab-pane" data-pane="hot" style="display:none">${U.empty('热门故障码：ERR04 / ERR02 / ERR06 / 过流 / 过热', 'alertTriangle')}</div>
              <div class="tab-pane" data-pane="dev" style="display:none">${U.empty('设备分布：港口机械 / 矿山机械 / 冶金设备', 'cpu')}</div>
            </div>
            ${U.card(`${I('gitBranch', 15)} 构建任务与版本 <span class="card__more" data-action="toast" data-msg="更多任务（演示）">更多 ›</span>`, `
              <table class="table"><thead><tr><th>任务ID</th><th>构建时间</th><th>数据来源</th><th>状态</th><th>操作</th></tr></thead><tbody>${tasks}</tbody></table>
              <div class="banner banner--success mt-12">${I('checkCircle', 16)}<div>知识图谱构建完成，已支持 <b>03-2 检索</b> 与 <b>03-3 诊断</b> 调用！</div></div>`)}
          </div>
        </div>
        <!-- 实体管理 -->
        <div class="tab-pane" data-pane="entity" style="display:none">${U.card('实体管理', `<table class="table"><thead><tr><th>实体名称</th><th>类型</th><th>关联关系数</th><th>来源</th><th>操作</th></tr></thead><tbody>
          ${[['汇川变频器', '设备', 26], ['ERR04', '故障码', 12], ['IGBT模块', '部件', 18], ['过流保护', '原因', 9], ['LOTO安全规程', '安全要求', 7], ['SP-INV-IGBT-03', '备件', 5]].map(([n, t, c]) => `<tr><td><b>${n}</b></td><td>${U.tag(t, 'blue')}</td><td>${c}</td><td class="text-3">故障案例库 / 设备台账</td><td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="knowledgePreview">查看</span></td></tr>`).join('')}</tbody></table>`)}</div>
        <!-- 关系管理 -->
        <div class="tab-pane" data-pane="relation" style="display:none">${U.card('关系管理', `<table class="table"><thead><tr><th>头实体</th><th>关系</th><th>尾实体</th><th>置信度</th><th>操作</th></tr></thead><tbody>
          ${[['ERR04', '对应', '汇川变频器', 0.98], ['汇川变频器', '包含', 'IGBT模块', 0.96], ['汇川变频器', '可能原因', '过流保护', 0.92], ['维修手册', '参考', '汇川变频器', 0.95], ['LOTO安全规程', '要求', '汇川变频器', 1.0]].map(([a, r, b, cf]) => `<tr><td><b>${a}</b></td><td>${U.tag(r, 'purple')}</td><td><b>${b}</b></td><td>${cf}</td><td><span class="fs-12" style="color:var(--c-primary);cursor:pointer" data-action="modal" data-modal="knowledgePreview">查看</span></td></tr>`).join('')}</tbody></table>`)}</div>
        <!-- 构建日志 -->
        <div class="tab-pane" data-pane="log" style="display:none">${U.card('构建日志', U.timeline(g.buildTasks.map(t => ({ time: t.time, text: `任务 ${t.id} 构建成功（数据来源：${t.source}）`, state: 'done' }))))}</div>
        <!-- Cypher 查询 -->
        <div class="tab-pane" data-pane="cypher" style="display:none">${U.card('Cypher 查询', `
          ${U.codeBox('MATCH (d:Device {name:"汇川变频器"})-[r]-(n)\nRETURN d, r, n\nLIMIT 25;', { copy: true })}
          <button class="btn btn--primary mt-12" data-action="toast" data-msg="查询完成，返回 25 条记录（演示）" data-type="success">${I('play', 13)} 执行查询</button>
          <div class="divider"></div>${U.empty('查询结果将以表格 / 图谱形式展示', 'share2')}`)}</div>
      </div>
    </div>`;
  }

  return { renderKbDashboard, renderDocParsing, renderMultimodal, renderExtraction, renderChunking, renderGraph };
})();
