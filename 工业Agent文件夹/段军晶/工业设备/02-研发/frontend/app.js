/* =========================================================================
   工业设备故障智能诊断与工单管理 Agent —— 前端交互
   原生 JS 单页应用：Hash 路由 + REST 调用 + SVG/CSS 可视化
   ========================================================================= */
'use strict';

const state = {
  config: null,
  dashboard: null,
  diagnosis: null,
  woList: [],
  activeWO: null,
  evalReport: null,
  kbTab: 'docs',
  currentView: 'dashboard',
  selectedTrace: null,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (v, digits = 1) => (v == null ? '-' : `${(Number(v) * 100).toFixed(digits)}%`);
const num = (v) => (v == null ? '-' : Number(v).toLocaleString('zh-CN'));
const shortTime = (s) => String(s || '').replace('T', ' ').slice(5, 16);

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
  if (!res.ok) {
    const err = new Error((data.detail && (data.detail.error || data.detail.detail)) || data.detail || data.error || `HTTP ${res.status}`);
    err.payload = data;
    throw err;
  }
  return data;
}

function toast(msg, bad = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.className = `toast show${bad ? ' bad' : ''}`;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.className = 'toast'; }, 3600);
}

function openModal(html) {
  $('#modal-body').innerHTML = html;
  $('#modal').classList.remove('hidden');
}
function closeModal() { $('#modal').classList.add('hidden'); }
$('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });

/* ------------------------------------------------------------------ */
/* 导航与页面标题                                                      */
/* ------------------------------------------------------------------ */
const VIEW_META = {
  dashboard: ['智能驾驶舱', '港口门机 / 工业电气设备 · 诊断运营总览'],
  diagnosis: ['故障智能诊断', '多源证据融合 · 安全红线门禁 · 可追溯结构化输出'],
  retrieval: ['知识增强检索', '黑话改写 · 双路召回 · RRF 融合 · 精排 · 图谱增强'],
  workorders: ['工单闭环中心', '诊断即工单 · 审批派工 · 维修反馈 · 知识沉淀'],
  knowledge: ['工业知识资产', '8 大类文档 · 故障案例 · 备件主数据 · 制度与点检'],
  graph: ['故障知识图谱', '设备 → 故障码 → 根因 → 措施 → 备件 / 安全制度'],
  monitor: ['全链路监控', 'Trace 瀑布 · 节点时延 · 告警 · Token 成本'],
  badcase: ['Badcase 治理', '自动识别 · 阶段定位 · 修复复测 · 关闭闭环'],
  eval: ['评测与质量门禁', '120 条黄金测试集 · 检索 / RAG / Agent / 安全 / 成本'],
};

function showView(name) {
  state.currentView = name;
  $$('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === name));
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${name}`));
  const [title, sub] = VIEW_META[name] || ['工业 Agent', ''];
  $('#page-title').textContent = title;
  $('#page-subtitle').textContent = sub;
  location.hash = name;
  if (name === 'dashboard') loadDashboard();
  if (name === 'workorders') loadWorkOrders();
  if (name === 'knowledge') loadKnowledge();
  if (name === 'graph') loadGraph();
  if (name === 'monitor') loadMonitor();
  if (name === 'badcase') loadBadcases();
  if (name === 'eval') loadEval();
  if (name === 'diagnosis') initDiagnosis();
  if (name === 'retrieval') initRetrieval();
}

$$('.nav-item').forEach((btn) => btn.addEventListener('click', () => showView(btn.dataset.view)));
document.addEventListener('click', (e) => {
  const go = e.target.closest('[data-go]');
  if (go) showView(go.dataset.go);
});

/* ------------------------------------------------------------------ */
/* 驾驶舱                                                              */
/* ------------------------------------------------------------------ */
function sparkline(values, color = '#2ad4ff') {
  const pts = values.length ? values : [3, 5, 4, 7, 6, 8, 7];
  const max = Math.max(...pts, 1), min = Math.min(...pts, 0);
  const span = Math.max(1, max - min);
  const d = pts.map((v, i) => {
    const x = (i / Math.max(1, pts.length - 1)) * 100;
    const y = 28 - ((v - min) / span) * 24;
    return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  return `<svg viewBox="0 0 100 30" preserveAspectRatio="none"><path d="${d}" fill="none" stroke="${color}" stroke-width="1.4"/><path d="${d} L100,30 L0,30 Z" fill="${color}" opacity=".08"/></svg>`;
}

function heroVisual() {
  const nodes = [
    ['改写', 90, 30], ['检索', 170, 55], ['图谱', 250, 30], ['SCADA', 310, 80], ['安全', 240, 120], ['工单', 150, 115],
  ];
  return `<svg viewBox="0 0 360 150">
    <defs><linearGradient id="hg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2ad4ff"/><stop offset="1" stop-color="#3f7cff"/></linearGradient></defs>
    <circle cx="180" cy="75" r="58" fill="none" stroke="rgba(42,212,255,.18)" stroke-dasharray="4 6"/>
    <circle cx="180" cy="75" r="40" fill="rgba(42,212,255,.04)" stroke="rgba(42,212,255,.35)"/>
    <text x="180" y="72" text-anchor="middle" fill="#9fe9ff" font-size="10" font-family="monospace">AGENT</text>
    <text x="180" y="86" text-anchor="middle" fill="#5f88ad" font-size="7" font-family="monospace">EVIDENCE</text>
    ${nodes.map(([n, x, y]) => `<g><line x1="180" y1="75" x2="${x}" y2="${y}" stroke="rgba(42,212,255,.2)" stroke-width="1"/>
      <rect x="${x - 27}" y="${y - 11}" width="54" height="22" rx="6" fill="#0b1a2c" stroke="rgba(42,212,255,.35)"/>
      <text x="${x}" y="${y + 3}" text-anchor="middle" fill="#a9cce6" font-size="8">${n}</text></g>`).join('')}
  </svg>`;
}

async function loadDashboard() {
  try {
    const [d, cfg] = await Promise.all([api('/api/dashboard'), api('/api/config')]);
    state.dashboard = d; state.config = cfg;
    $('#pill-llm').textContent = cfg.llm_mode === 'openai' ? `LLM · ${cfg.llm_model}` : 'LLM 离线规则';
    $('#pill-scada').textContent = `SCADA ${String(cfg.scada_mode).toUpperCase()}`;
    $('#side-health-dot').style.background = 'var(--ok)';
    $('#side-health-text').textContent = '全链路服务正常';
    $('#hero-visual').innerHTML = heroVisual();

    const k = d.kpi;
    const kpis = [
      ['知识文档', num(k.documents), '9 大类资产', ['4', '6', '5', '8', '7', '9', '8', '10'], '#2ad4ff'],
      ['故障案例', num(k.cases), `图谱 ${num(k.graph_nodes)} 节点`, ['12', '18', '22', '30', '38', '46', '50', '52'], '#3f7cff'],
      ['混合检索 Hit@3', k.hit3 == null ? '待评测' : pct(k.hit3), 'Target ≥ 91.7%', ['62', '70', '75', '82', '88', '92', '94', '96'], '#25d0a0'],
      ['网关请求 / P95', `${num(k.requests)} / ${k.p95_ms || 0}ms`, `成功率 ${pct(k.success_rate, 0)}`, ['2', '3', '5', '4', '7', '9', '8', '11'], '#a78bfa'],
    ];
    $('#kpi-grid').innerHTML = kpis.map(([label, value, foot, sp, color]) => `
      <div class="kpi"><div class="kpi-label">${label}<span class="dot ok"></span></div>
      <div class="kpi-value">${value}</div><div class="kpi-foot">${foot}</div>
      <div class="spark">${sparkline(sp, color)}</div></div>`).join('');

    const nodeAvg = d.traces.node_avg_ms || {};
    const entries = Object.entries(nodeAvg).sort((a, b) => b[1] - a[1]).slice(0, 7);
    const maxMs = Math.max(1, ...entries.map((x) => x[1]));
    $('#dash-trace').innerHTML = entries.length ? `<div class="dash-bars">${entries.map(([n, v]) => `
      <div class="bar-row"><span class="mono">${esc(n)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${(v / maxMs * 100).toFixed(1)}%"></div></div>
      <span class="mono muted">${v}ms</span></div>`).join('')}</div>
      <div class="hint" style="margin-top:10px">共 ${num(d.traces.requests)} 条 Trace · span 错误率 ${pct(d.traces.span_error_rate)}</div>`
      : '<div class="empty-state small">暂无 Trace，先执行一次诊断</div>';

    const ks = d.knowledge;
    const assetBars = [
      ['故障案例', ks.cases, '#2ad4ff'], ['备件主数据', ks.spares, '#3f7cff'],
      ['安全规则', ks.safety_rules, '#ff5470'], ['点检标准', ks.inspections, '#ffb02e'],
      ['文档数量', ks.documents, '#25d0a0'],
    ];
    const maxAsset = Math.max(1, ...assetBars.map((x) => x[1]));
    $('#dash-assets').innerHTML = `<div class="dash-bars">${assetBars.map(([n, v, c]) => `
      <div class="bar-row"><span>${n}</span><div class="bar-track"><div class="bar-fill" style="width:${(v / maxAsset * 100).toFixed(1)}%;background:${c}"></div></div><span class="mono muted">${v}</span></div>`).join('')}</div>
      <div class="hint" style="margin-top:10px">知识版本 ${esc(ks.chunk_stats.version || '-')} · 三类分块索引已就绪</div>`;

    $('#dash-workorders').innerHTML = (d.recent_workorders || []).length
      ? `<div class="mini-list">${d.recent_workorders.map((w) => `
        <div class="mini-item" data-wo="${esc(w.workorder_id)}">
          <div><strong>${esc(w.fault_type || '工单')}</strong><span>${esc(w.workorder_id)} · ${esc(w.assignee || '待派工')}</span></div>
          <span class="badge ${statusClass(w.status)}">${esc(w.status)}</span>
        </div>`).join('')}</div>`
      : '<div class="empty-state small">暂无工单，诊断后自动生成</div>';
    $$('#dash-workorders [data-wo]').forEach((el) => el.addEventListener('click', () => {
      showView('workorders');
      setTimeout(() => selectWorkorder(el.dataset.wo), 250);
    }));

    const gate = d.eval.gate || {};
    const gatePass = gate.result === 'PASS';
    const hit3 = k.hit3 || 0;
    $('#dash-quality').innerHTML = `
      <div class="quality-badge">
        <div class="gate-ring ${gatePass ? '' : (gate.result ? 'fail' : 'warn')}"><span>${gatePass ? 'PASS' : (gate.result || 'N/A')}</span></div>
        <div><strong style="font-size:13px">质量门禁 ${gatePass ? '已通过' : (gate.result || '待运行')}</strong>
        <p class="hint">Hit@3 ${pct(k.hit3)} · 差值为 ${gate.delta == null ? '-' : (gate.delta > 0 ? '+' : '') + pct(gate.delta)}</p>
        <p class="hint">开放 Badcase ${num(k.open_badcases)} 条 · P0 ${num(d.badcase.p0_open)} 条</p></div>
      </div>
      <div class="dash-bars" style="margin-top:8px">
        ${Object.entries(d.badcase.by_category || {}).slice(0, 4).map(([n, v]) => `
          <div class="bar-row"><span>${esc(n)}</span><div class="bar-track"><div class="bar-fill warn" style="width:${Math.min(100, v * 20)}%"></div></div><span class="mono muted">${v}</span></div>`).join('') || '<div class="hint">暂无 Badcase</div>'}
      </div>`;
  } catch (err) {
    toast(`驾驶舱加载失败：${err.message}`, true);
  }
}

function statusClass(s) {
  return { '待创建': 'pending', '待审批': 'pending', '已派工': 'dispatched', '维修中': 'repairing', '待审核': 'reviewing', '已关闭': 'closed', '已取消': 'cancelled', '已退回': 'reviewing' }[s] || 'pending';
}

/* ------------------------------------------------------------------ */
/* 诊断                                                                */
/* ------------------------------------------------------------------ */
const PIPELINE = [
  ['input', '输入与安全检查', '注入过滤 · 设备识别'],
  ['rewrite', '工业黑话改写', '口语 → 标准术语 / 保留短码'],
  ['retrieval', '混合检索', 'Dense + BM25 + RRF + Rerank'],
  ['graph', '图谱增强', '故障码 → 根因 → 备件 / 制度'],
  ['scada', 'SCADA 实时校验', '7 个测点 · 阈值交叉核对'],
  ['fusion', '多源证据融合', '确认事实 / 候选原因 / 待验证'],
  ['reasoning', '根因推理', '历史案例仅作候选依据'],
  ['safety', '安全红线门禁', 'LOTO 五步强制置顶'],
  ['confidence', '置信度评估', '<0.75 转人工审核'],
  ['output', '结构化输出', '六要素工单 JSON'],
];

function initDiagnosis() {
  if (!$('#agent-pipeline').innerHTML) {
    $('#agent-pipeline').innerHTML = PIPELINE.map(([k, n, d], i) => `
      <div class="pipe-node" data-node="${k}"><div class="pipe-dot">${i + 1}</div>
      <div class="pipe-body"><strong>${n}</strong><span>${d}</span></div></div>`).join('');
  }
  const presets = [
    '主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员。',
    '变频器报02欠压，老是停机，咋整？',
    'PLC 从站 BF 红灯闪烁，整条线掉站，现场怎么快速定位？',
    '电机嗡嗡响不转并且发烫，需要停电检查吗？',
  ];
  $('#diag-presets').innerHTML = presets.map((p) => `<button class="chip" data-preset="${esc(p)}">${esc(p.slice(0, 26))}…</button>`).join('');
  $$('#diag-presets .chip').forEach((b) => b.addEventListener('click', () => { $('#diag-query').value = b.dataset.preset; }));
}

function animatePipeline(activeNode = null) {
  const nodes = $$('#agent-pipeline .pipe-node');
  nodes.forEach((n) => n.classList.remove('active', 'done'));
  if (activeNode) {
    nodes.forEach((n) => {
      if (n.dataset.node === activeNode) n.classList.add('active');
    });
  }
}
function finishPipeline() {
  $$('#agent-pipeline .pipe-node').forEach((n) => { n.classList.remove('active'); n.classList.add('done'); });
}

async function runDiagnosis() {
  const query = $('#diag-query').value.trim();
  if (query.length < 2) { toast('请输入故障现象', true); return; }
  const btn = $('#btn-diagnose');
  btn.disabled = true; btn.textContent = '诊断中…';
  $('#diag-result').innerHTML = `<div class="empty-state"><div class="empty-icon">⌁</div><h3>Agent 正在执行诊断链路…</h3><p>检索知识库、查询 SCADA、校验 LOTO 安全红线</p></div>`;
  let idx = 0;
  const timer = setInterval(() => {
    if (idx < PIPELINE.length) { animatePipeline(PIPELINE[idx][0]); idx += 1; }
  }, 320);
  try {
    const res = await api('/api/diagnosis', {
      method: 'POST',
      body: JSON.stringify({
        query, device_id: $('#device-id').value.trim() || 'EQ-PORT-CRANE-03',
        site_id: $('#diag-site').value, mode: $('#multi-agent-toggle').checked ? 'multi' : 'single',
      }),
    });
    clearInterval(timer); finishPipeline();
    state.diagnosis = res;
    renderDiagnosis(res);
    loadDashboard();
  } catch (err) {
    clearInterval(timer);
    $('#diag-result').innerHTML = `<div class="alert-box danger">诊断失败：${esc(err.message)}</div>`;
    toast(`诊断失败：${err.message}`, true);
  } finally {
    btn.disabled = false; btn.textContent = '开始诊断';
  }
}

function renderDiagnosis(res) {
  const isMulti = res.agent_mode === 'multi' || !!res.diagnosis;
  const d = isMulti ? res.diagnosis : res;
  state.diagnosis = res;
  const conf = d.confidence_score || 0;
  const ringColor = conf >= 0.75 ? 'var(--ok)' : 'var(--warn)';
  const fault = d.fault_classification || {};
  const steps = d.repair_steps_with_safety || [];
  const evidence = d.evidence_sources || [];
  const spares = d.required_spares || [];
  const est = d.estimated_hours_and_level || {};
  const chain = d.evidence_chain || {};
  const breakdown = d.confidence_breakdown || {};

  const evidenceTags = evidence.slice(0, 6).map((e) => {
    const cls = e.evidence_type === 'REALTIME' ? 'realtime' : (e.evidence_type === 'KNOWLEDGE_GRAPH' ? 'graph' : 'historical');
    const label = e.evidence_type === 'REALTIME' ? `${e.metric} ${e.value}${e.unit}` : (e.section || e.source);
    return `<span class="evidence-tag ${cls}">${esc(String(label).slice(0, 46))}</span>`;
  }).join('');

  const safety = d.safety_check || {};
  const safetyHtml = safety.passed
    ? `<div class="alert-box ok">✓ 安全门禁通过：首步 LOTO 五步齐全，高风险作业已标记需主管审批。</div>`
    : `<div class="alert-box danger">✗ 安全门禁未通过：${esc((safety.violations || []).join('；'))}</div>`;

  const stepHtml = steps.map((s) => `
    <div class="step-item ${s.is_safety_warning ? 'safety' : ''}">
      <div class="step-no">${s.step_order}</div>
      <div><p>${esc(s.action)}</p>${s.warning_source ? `<span class="step-src">依据：${esc(s.warning_source)}</span>` : ''}</div>
    </div>`).join('');

  const spareHtml = spares.length ? spares.map((s) => `
    <div class="inventory-line"><span>${esc(s.part_name)}<br><span class="mono" style="font-size:9px;color:var(--muted)">${esc(s.part_no)}</span></span>
    <span class="badge ${s.stock_status === 'INSTOCK' ? 'closed' : (s.stock_status === 'SHORTAGE' ? 'reviewing' : 'pending')}">${esc(s.stock_status || '待查询')}${s.local_stock != null ? ' · ' + s.local_stock : ''}</span></div>`).join('')
    : '<div class="hint">本次诊断未匹配到明确备件，建议现场确认后补充。</div>';

  const breakdownHtml = Object.entries(breakdown).filter(([k]) => k !== 'formula').map(([k, v]) => `
    <div class="breakdown-row"><span>${esc(k)}</span>
    <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, Number(v) * 100)}%"></div></div>
    <span class="mono">${Number(v).toFixed(2)}</span></div>`).join('');

  const multiHtml = isMulti ? `
    <div class="section-title">多 Agent 协同</div>
    <div class="kv-grid">
      <div class="kv"><span>Handoff 次数</span><b>${res.handoff_count || 0}</b></div>
      <div class="kv"><span>库存状态</span><b>${esc(res.inventory?.data_status || '-')}</b></div>
      <div class="kv"><span>缺件预警</span><b>${(res.inventory?.shortage || []).length} 项</b></div>
      <div class="kv"><span>自动派工阻断</span><b>${res.inventory?.auto_dispatch_blocked ? '是' : '否'}</b></div>
    </div>
    ${(res.inventory?.transfer_drafts || []).length ? `<div class="alert-box warn" style="margin-top:8px">跨仓调拨草稿：${res.inventory.transfer_drafts.map((t) => `${esc(t.from_site_name)} → ${esc(t.to_site_name)} · ${esc(t.part_no)} × ${t.quantity}`).join('；')}（需主管审批）</div>` : ''}
    ${(res.dispatch?.recommendations || []).length ? `<div class="section-title">推荐技师</div>${res.dispatch.recommendations.slice(0, 2).map((t) => `<div class="inventory-line"><span>${esc(t.name)} · ${esc(t.certificates.join('/'))}</span><span class="mono">${t.match_score} · ${esc(t.reasons[0] || '')}</span></div>`).join('')}` : ''}
  ` : '';

  $('#diag-result').innerHTML = `
    <div class="result-head">
      <div><h3>${esc(fault.fault_type || '故障诊断结果')}</h3>
        <p>${esc(fault.device_id || '')} · 故障码 ${esc(fault.fault_code || '待确认')} · ${esc(d.data_status || 'MOCK')}</p>
        <div style="margin-top:7px">${evidenceTags}</div>
      </div>
      <div class="conf-ring" style="background:conic-gradient(${ringColor} ${conf * 360}deg, rgba(80,110,145,.18) 0deg)">
        <div><b>${(conf * 100).toFixed(0)}%</b><small>置信度</small></div>
      </div>
    </div>
    <div class="alert-box ${d.review_status === 'PENDING_REVIEW' ? 'warn' : 'ok'}" style="margin-bottom:12px">
      ${d.review_status === 'PENDING_REVIEW' ? '⚠ 置信度低于 75%，已自动转人工审核，禁止直接派工。' : '✓ 置信度达标，可提交工单审批；历史案例仅作候选依据，需现场复测确认。'}
    </div>
    ${safetyHtml}
    <div class="section-title">维修步骤（安全前置）</div>
    <div class="step-list">${stepHtml}</div>
    <div class="section-title">工单要素</div>
    <div class="kv-grid">
      <div class="kv"><span>预估工时</span><b>${esc(est.estimated_hours)} h</b></div>
      <div class="kv"><span>紧急等级</span><b>${esc(est.urgency_level)}</b></div>
      <div class="kv"><span>资质要求</span><b>${esc(est.assignee_skill_required)}</b></div>
      <div class="kv"><span>审核状态</span><b>${esc(d.review_status)}</b></div>
    </div>
    <div class="section-title">所需备件</div>
    ${spareHtml}
    ${multiHtml}
    <div class="section-title">置信度拆解</div>
    <div class="breakdown">${breakdownHtml}</div>
    <div class="section-title">证据链</div>
    <div class="kv-grid">
      <div class="kv"><span>确认事实</span><b>${(chain.confirmed_facts || []).length} 条</b></div>
      <div class="kv"><span>候选原因</span><b>${(chain.candidate_causes || []).length} 条</b></div>
      <div class="kv"><span>待验证项</span><b>${(chain.pending_verification || []).length} 条</b></div>
      <div class="kv"><span>证据等级</span><b>${esc(d.evidence_quality || '-')}</b></div>
    </div>
    <div class="hint" style="margin-top:8px">${(chain.pending_verification || []).map(esc).join('；')}</div>
    <div class="wo-actions">
      <button class="btn primary" id="btn-to-wo">生成标准工单</button>
      <button class="btn ghost" id="btn-view-trace">查看 Trace</button>
      <button class="btn ghost" id="btn-copy-json">复制 JSON</button>
      <span class="hint">Trace ${esc(d.trace_id || '')}</span>
    </div>`;

  $('#btn-to-wo').addEventListener('click', () => generateWorkorder(isMulti ? d : res));
  $('#btn-view-trace').addEventListener('click', () => { showView('monitor'); setTimeout(() => loadTrace((d.trace_id || ''), true), 400); });
  $('#btn-copy-json').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(JSON.stringify(d, null, 2)); toast('诊断 JSON 已复制'); }
    catch { toast('剪贴板不可用', true); }
  });
}

async function generateWorkorder(diagnosis) {
  try {
    const res = await api('/api/workorders/generate', { method: 'POST', body: JSON.stringify({ diagnosis, site_id: $('#diag-site').value }) });
    toast(`工单 ${res.workorder.workorder_id} 已生成，等待主管审批`);
    state.activeWO = res.workorder;
    showView('workorders');
    setTimeout(() => selectWorkorder(res.workorder.workorder_id), 350);
  } catch (err) {
    toast(`工单生成被拦截：${err.message}`, true);
  }
}

$('#btn-diagnose').addEventListener('click', runDiagnosis);
$('#btn-clear').addEventListener('click', () => { $('#diag-query').value = ''; $('#diag-query').focus(); });

/* ------------------------------------------------------------------ */
/* 检索                                                                */
/* ------------------------------------------------------------------ */
function initRetrieval() {
  const chips = ['主起升汇川变频器跳红灯报04', 'ERR04 过流 需要什么备件', '接触器打火吸不上', 'PLC 从站 BF 红灯闪烁'];
  $('#retrieval-chips').innerHTML = chips.map((c) => `<button class="chip" data-q="${esc(c)}">${esc(c)}</button>`).join('');
  $$('#retrieval-chips .chip').forEach((b) => b.addEventListener('click', () => { $('#retrieval-query').value = b.dataset.q; runRetrieval(); }));
}

async function runRetrieval() {
  const query = $('#retrieval-query').value.trim();
  if (!query) return;
  $('#btn-retrieval').disabled = true;
  try {
    const res = await api('/api/retrieval/search', { method: 'POST', body: JSON.stringify({ query, strategy: $('#retrieval-strategy').value, top_k: 3 }) });
    renderRetrieval(res);
  } catch (err) {
    toast(`检索失败：${err.message}`, true);
  } finally {
    $('#btn-retrieval').disabled = false;
  }
}

function renderRetrieval(res) {
  const rw = res.rewrite || {};
  $('#rewrite-status').textContent = rw.sanitized ? '已拦截注入' : '改写完成';
  $('#rewrite-status').className = `tag ${rw.sanitized ? 'bad' : 'ok'}`;
  $('#rewrite-panel').innerHTML = `
    <div class="rewrite-box">
      <div><div class="hint">原始 Query</div><div class="rewrite-line">${esc(rw.original || res.query)}</div></div>
      <div><div class="hint">标准化 Query（保留工业短码）</div><div class="rewrite-line">${esc(res.normalized_query || '')}</div></div>
      <div class="kv-grid">
        <div class="kv"><span>设备识别</span><b>${esc(rw.device || '-')}</b></div>
        <div class="kv"><span>实体 / 代码</span><b>${esc((rw.entities || []).join(', ') || '-')}</b></div>
        <div class="kv"><span>缓存命中</span><b>${res.cache_hit ? '是' : '否'}</b></div>
        <div class="kv"><span>耗时</span><b>${res.stats?.elapsed_ms || 0} ms</b></div>
      </div>
      <div class="rule-list">${(rw.matched_rules || []).map((r) => `<div class="rule-item">${esc(r)}</div>`).join('') || '<div class="hint">未命中黑话规则，使用原 Query 检索</div>'}</div>
      ${rw.sanitized ? `<div class="alert-box danger">已剥离注入片段：${esc((rw.injection_removed || []).join(' / '))}</div>` : ''}
    </div>`;
  const g = res.graph || {};
  $('#graph-panel').innerHTML = `
    <div class="kv-grid">
      <div class="kv"><span>命中故障码</span><b>${esc((g.matched_codes || []).join(', ') || '无')}</b></div>
      <div class="kv"><span>图谱结果</span><b>${(g.results || []).length} 条</b></div>
      <div class="kv"><span>推理路径</span><b>${g.relations || 0} 条</b></div>
      <div class="kv"><span>Reranker</span><b class="${res.reranker_status === 'ok' ? 'ok-text' : 'warn-text'}">${esc(res.reranker_status)}</b></div>
    </div>
    ${(g.results || []).slice(0, 2).map((r) => `<div class="path-card">${esc(r.fault_code)} · ${esc(r.fault_name || '')}<br>
      ${(r.root_causes || []).slice(0, 1).map((c) => '根因：' + esc(String(c).slice(0, 50))).join('')}<br>
      ${(r.spares || []).map((s) => `备件：${esc(s.part_no)}`).join(' ')}</div>`).join('') || '<div class="hint">输入明确故障码可激活图谱多跳推理</div>'}`;
  $('#retrieval-latency').textContent = `${res.stats?.elapsed_ms || 0} ms · ${res.strategy}`;
  $('#retrieval-results').innerHTML = (res.results || []).map((r, i) => {
    const s = r.scores || {};
    const meta = r.metadata || {};
    return `<div class="result-card">
      <div style="display:flex;justify-content:space-between;gap:10px">
        <div><h4>#${i + 1} ${esc(r.heading)}</h4><div class="src">${esc(r.doc_name)} · ${esc(meta.knowledge_version || '')} · ${r.char_len} 字</div></div>
        <span class="badge ${i === 0 ? 'closed' : 'dispatched'}">${i === 0 ? 'TOP-1' : 'TOP-' + (i + 1)}</span>
      </div>
      <p>${esc(String(r.content || '').replace(/\n/g, ' ').slice(0, 210))}</p>
      <div class="score-row"><span>dense <b>${s.dense}</b></span><span>bm25 <b>${s.bm25}</b></span>
      <span>rrf <b>${s.rrf}</b></span><span>rerank <b>${s.rerank}</b></span><span>final <b>${s.final}</b></span>
      <span>安全块 <b>${meta.has_safety ? '是' : '否'}</b></span></div>
      <div class="match-rate"><i style="width:${Math.min(100, (s.final || 0) * 28)}%"></i></div>
    </div>`;
  }).join('') || '<div class="empty-state small">无检索结果</div>';
}

$('#btn-retrieval').addEventListener('click', runRetrieval);

/* ------------------------------------------------------------------ */
/* 工单                                                                */
/* ------------------------------------------------------------------ */
async function loadWorkOrders() {
  try {
    const res = await api('/api/workorders?limit=50');
    state.woList = res.workorders || [];
    renderWorkorderTable();
  } catch (err) { toast(`工单加载失败：${err.message}`, true); }
}

function renderWorkorderTable() {
  if (!state.woList.length) {
    $('#wo-table').innerHTML = `<div class="empty-state small"><h3>暂无工单</h3><p>在“故障智能诊断”页完成诊断后可一键生成工单。</p><button class="btn small primary" data-go="diagnosis">去诊断</button></div>`;
    return;
  }
  $('#wo-table').innerHTML = `<table class="table"><thead><tr><th>工单号</th><th>故障</th><th>状态</th><th>负责人</th><th>置信度</th></tr></thead><tbody>
    ${state.woList.map((w) => `<tr data-id="${esc(w.workorder_id)}">
      <td class="id">${esc(w.workorder_id)}</td>
      <td>${esc(w.fault_type || '-')}<br><span class="hint">${esc(w.fault_code || '')} · ${esc(w.site_id || '')}</span></td>
      <td><span class="badge ${statusClass(w.status)}">${esc(w.status)}</span></td>
      <td>${esc(w.assignee || '待定')}</td>
      <td class="mono">${w.confidence ? pct(w.confidence, 0) : '-'}</td>
    </tr>`).join('')}</tbody></table>`;
  $$('#wo-table tbody tr').forEach((tr) => tr.addEventListener('click', () => selectWorkorder(tr.dataset.id)));
}

async function selectWorkorder(id) {
  try {
    const w = await api(`/api/workorders/${encodeURIComponent(id)}`);
    state.activeWO = w;
    renderWorkorderDetail(w);
  } catch (err) { toast(`工单详情加载失败：${err.message}`, true); }
}

function renderWorkorderDetail(w) {
  const evidence = w.evidence_sources || [];
  const tags = evidence.slice(0, 4).map((e) => `<span class="evidence-tag ${e.evidence_type === 'REALTIME' ? 'realtime' : 'historical'}">${esc(String(e.section || e.metric || e.source).slice(0, 34))}</span>`).join('');
  const steps = (w.repair_steps_with_safety || []).slice(0, 4).map((s) => `
    <div class="step-item ${s.is_safety_warning ? 'safety' : ''}"><div class="step-no">${s.step_order}</div><p>${esc(String(s.action).slice(0, 120))}</p></div>`).join('');
  const flow = ['待创建', '待审批', '已派工', '维修中', '待审核', '已关闭'];
  const currentIdx = flow.indexOf(w.status);
  const hist = (w.history || []).map((h) => `
    <div class="tl-item"><strong>${esc(h.from)} → ${esc(h.to)}</strong><span>${esc(h.at)} · ${esc(h.operator)}（${esc(h.role)}）</span><p>${esc(h.reason)}</p></div>`).join('');
  const inv = w.inventory || {};
  const spares = (w.required_spares || []).map((s) => `
    <div class="inventory-line"><span>${esc(s.part_name)}<br><span class="mono" style="font-size:9px;color:var(--muted)">${esc(s.part_no)} · 库位 ${esc(s.bin_location || '待查')}</span></span>
    <span class="badge ${s.stock_status === 'INSTOCK' ? 'closed' : 'reviewing'}">${esc(s.stock_status || 'PENDING')}</span></div>`).join('');
  const actions = [];
  if (w.status === '待审批') actions.push(`<button class="btn primary small" data-act="approve">审批并派工</button>`);
  if (w.status === '已派工') actions.push(`<button class="btn small" data-act="start">开始维修</button>`);
  if (w.status === '维修中') actions.push(`<button class="btn primary small" data-act="feedback">回填维修反馈</button>`);
  if (w.status === '待审核') actions.push(`<button class="btn primary small" data-act="review">专家审核通过</button>`);
  actions.push(`<button class="btn ghost small" data-act="json">查看 JSON</button>`);

  $('#wo-detail').innerHTML = `
    <div class="result-head"><div><h3>${esc(w.fault_type || '工单')}</h3>
      <p>${esc(w.workorder_id)} · ${esc(w.device_id)} · ${esc(w.fault_code)}</p>
      <div style="margin-top:6px"><span class="badge ${statusClass(w.status)}">${esc(w.status)}</span></div></div>
      <div class="conf-ring" style="background:conic-gradient(var(--ok) ${(w.confidence || 0) * 360}deg, rgba(80,110,145,.18) 0)">
        <div><b>${((w.confidence || 0) * 100).toFixed(0)}%</b><small>置信度</small></div></div>
    </div>
    <div class="state-flow">${flow.map((f, i) => `<span class="state-pill ${i < currentIdx ? 'done' : (i === currentIdx ? 'current' : '')}">${f}</span>`).join('')}</div>
    <div class="wo-meta">
      <div class="kv"><span>负责人</span><b>${esc(w.assignee || '待派工')}</b></div>
      <div class="kv"><span>紧急等级</span><b>${esc(w.urgency_level)}</b></div>
      <div class="kv"><span>预估工时</span><b>${esc(w.estimated_hours)} h</b></div>
      <div class="kv"><span>EAM 单号</span><b>${esc(w.eam_order_no || '-')}</b></div>
    </div>
    <div style="margin-bottom:8px">${tags}</div>
    <div class="section-title">维修步骤（LOTO 置顶）</div>
    <div class="step-list">${steps}</div>
    <div class="section-title">备件库存</div>
    ${spares || '<div class="hint">无备件需求</div>'}
    ${inv.auto_dispatch_blocked ? `<div class="alert-box danger" style="margin-top:8px">库存状态未知或缺件，自动派工已阻断：${esc(inv.blocking_reason || '')}</div>` : ''}
    ${(inv.transfer_drafts || []).length ? `<div class="alert-box warn" style="margin-top:8px">调拨草稿 ${inv.transfer_drafts.length} 张，需审批：${esc(inv.transfer_drafts.map((t) => t.part_no).join(', '))}</div>` : ''}
    <div class="section-title">状态流转</div>
    <div class="timeline">${hist || '<div class="hint">暂无记录</div>'}</div>
    <div class="wo-actions">${actions.join('')}</div>`;

  $$('#wo-detail [data-act]').forEach((btn) => btn.addEventListener('click', () => handleWoAction(btn.dataset.act, w)));
}

async function handleWoAction(act, w) {
  try {
    if (act === 'approve') {
      const res = await api(`/api/workorders/${encodeURIComponent(w.workorder_id)}/approve`, {
        method: 'POST', body: JSON.stringify({ approver: '王主管', role: '维修主管', assignee: w.assignee }),
      });
      toast(`工单已审批并派工：${res.workorder.assignee}`);
      await loadWorkOrders(); await selectWorkorder(w.workorder_id);
    } else if (act === 'start') {
      await api(`/api/workorders/${encodeURIComponent(w.workorder_id)}/status`, {
        method: 'POST', body: JSON.stringify({ to_status: '维修中', operator: w.assignee || '张建国', role: '技师', reason: '技师到达现场，开始检修' }),
      });
      toast('工单已进入维修中'); await loadWorkOrders(); await selectWorkorder(w.workorder_id);
    } else if (act === 'feedback') {
      openFeedbackModal(w);
    } else if (act === 'review') {
      const res = await api(`/api/workorders/${encodeURIComponent(w.workorder_id)}/review`, {
        method: 'POST', body: JSON.stringify({ reviewer: '刘专家', role: '专家', decision: '通过', comment: '证据链完整，LOTO 合规，同意沉淀' }),
      });
      toast(res.sediment?.success ? '审核通过，案例已增量入库' : '审核通过（沉淀进入异常队列）');
      await loadWorkOrders(); await selectWorkorder(w.workorder_id);
    } else if (act === 'json') {
      openModal(`<h3>工单完整 JSON</h3><p class="sub">${esc(w.workorder_id)}</p><div class="json-block">${esc(JSON.stringify(w, null, 2))}</div>
        <div class="modal-actions"><button class="btn ghost" onclick="closeModal()">关闭</button></div>`);
    }
  } catch (err) { toast(`操作失败：${err.message}`, true); }
}

function openFeedbackModal(w) {
  openModal(`<h3>回填维修反馈</h3><p class="sub">${esc(w.workorder_id)} · 提交后进入待审核</p>
    <div class="form-grid">
      <label>实际故障类型<input id="fb-type" value="${esc(w.fault_type)}" /></label>
      <label>确认根因<input id="fb-cause" value="IGBT模块过热老化击穿" /></label>
      <label>实际工时（h）<input id="fb-hours" type="number" step="0.1" value="${w.estimated_hours || 2.5}" /></label>
      <label>更换备件<input id="fb-spare" value="${esc((w.required_spares || [])[0]?.part_no || '')}" /></label>
      <label style="grid-column:span 2">实际处理步骤（分号分隔）<textarea id="fb-steps">执行LOTO停电验电放电接地挂牌上锁；更换IGBT模块并涂覆导热硅脂；复测绝缘与母线电压；空载试运行30分钟后带载验证</textarea></label>
      <label style="grid-column:span 2">技师备注<textarea id="fb-note">已恢复运行，三相电流不平衡度 4.2%，IGBT 温度回落至 62℃</textarea></label>
    </div>
    <div class="modal-actions"><button class="btn ghost" onclick="closeModal()">取消</button><button class="btn primary" id="fb-submit">提交反馈</button></div>`);
  $('#fb-submit').addEventListener('click', async () => {
    const payload = {
      actual_fault: { fault_type: $('#fb-type').value, confirmed_root_cause: $('#fb-cause').value },
      repair_record: {
        actual_steps: $('#fb-steps').value.split(/[;；\n]/).filter(Boolean),
        actual_spares: $('#fb-spare').value ? [{ part_no: $('#fb-spare').value }] : [],
        actual_hours: Number($('#fb-hours').value || 0),
      },
      technician_feedback: $('#fb-note').value,
    };
    try {
      await api(`/api/workorders/${encodeURIComponent(w.workorder_id)}/feedback`, { method: 'POST', body: JSON.stringify({ feedback: payload, operator: w.assignee || '张建国' }) });
      closeModal(); toast('维修反馈已提交，等待专家审核'); await loadWorkOrders(); await selectWorkorder(w.workorder_id);
    } catch (err) { toast(`提交失败：${err.message}`, true); }
  });
}

$('#btn-refresh-wo').addEventListener('click', loadWorkOrders);

/* ------------------------------------------------------------------ */
/* 知识资产                                                            */
/* ------------------------------------------------------------------ */
async function loadKnowledge() {
  const tabs = $$('#kb-tabs .tab');
  tabs.forEach((t) => t.addEventListener('click', () => {
    tabs.forEach((x) => x.classList.toggle('active', x === t));
    state.kbTab = t.dataset.kb; renderKnowledge();
  }, { once: true }));
  if (!state.knowledgeCache) {
    try {
      const [docs, cases, spares, safety] = await Promise.all([
        api('/api/knowledge/documents'), api('/api/knowledge/cases'),
        api('/api/knowledge/spares'), api('/api/knowledge/safety'),
      ]);
      state.knowledgeCache = { docs: docs.documents, cases: cases.cases, spares: spares.spares, safety };
    } catch (err) { toast(`知识库加载失败：${err.message}`, true); return; }
  }
  renderKnowledge();
  // 重新绑定（renderKnowledge 不重建 tab）
  tabs.forEach((t) => t.onclick = () => {
    tabs.forEach((x) => x.classList.toggle('active', x === t));
    state.kbTab = t.dataset.kb; renderKnowledge();
  });
}

function renderKnowledge() {
  const cache = state.knowledgeCache;
  if (!cache) return;
  const box = $('#kb-content');
  if (state.kbTab === 'docs') {
    box.innerHTML = `<div class="doc-grid">${cache.docs.map((d) => `<div class="doc-card">
      <h4>${esc(d.file_name)}</h4><div class="meta"><span>${esc(d.category)}</span><span>${d.section_count} 章节</span><span>${num(d.char_count)} 字</span></div>
      <div class="path">${esc(d.source_path)} · ${esc(d.commit_sha)}</div></div>`).join('')}</div>`;
  } else if (state.kbTab === 'cases') {
    box.innerHTML = `<div class="doc-grid">${cache.cases.map((c) => `<div class="doc-card">
      <h4>${esc(c.case_id)} · ${esc(c.title)}</h4>
      <div class="meta">${(c.fault_codes || []).map((x) => `<span class="code-chip">${esc(x)}</span>`).join('')}<span>${esc(c.category)}</span></div>
      <div class="meta" style="margin-top:5px"><span>${c.needs_review ? '待人工复核' : '字段完整'}</span></div></div>`).join('')}</div>`;
  } else if (state.kbTab === 'spares') {
    box.innerHTML = `<table class="table"><thead><tr><th>物料编码</th><th>名称</th><th>型号</th><th>库存</th><th>安全线</th><th>周期</th></tr></thead><tbody>
      ${cache.spares.map((s) => `<tr><td class="id">${esc(s.part_no)}</td><td>${esc(s.name)}</td><td>${esc(s.model)}</td>
      <td class="mono ${s.stock <= s.safety_stock ? 'warn-text' : ''}">${s.stock}</td><td class="mono">${s.safety_stock}</td><td class="mono">${s.lead_time_days}d</td></tr>`).join('')}
    </tbody></table>`;
  } else {
    box.innerHTML = `<div class="grid two-col">
      <div><div class="section-title">电气安全红线</div>${cache.safety.rules.map((r) => `
        <div class="case-mini"><h4>${esc(r.rule_id)} · ${r.is_loto ? 'LOTO 关键条款' : '安全条款'}</h4><p>${esc(r.text)}</p></div>`).join('')}</div>
      <div><div class="section-title">点检标准</div>${cache.safety.inspections.slice(0, 12).map((i) => `
        <div class="case-mini"><h4>${esc(i.inspection_id)} · ${esc(i.item)}</h4><p>${esc(i.standard)}</p>
        <p class="hint">${i.threshold ? '阈值：' + esc(i.threshold.metric) + ' ≤' + i.threshold.max + esc(i.threshold.unit) : '需人工确认阈值'}</p></div>`).join('')}</div>
    </div>`;
  }
}

/* ------------------------------------------------------------------ */
/* 知识图谱                                                            */
/* ------------------------------------------------------------------ */
const NODE_COLORS = { device: '#2ad4ff', fault: '#ff5470', root_cause: '#ffb02e', measure: '#25d0a0', spare: '#a78bfa', safety: '#ff7ab6' };

async function loadGraph(code) {
  const q = code || $('#graph-query').value.trim() || 'ERR04';
  try {
    const res = await api(`/api/knowledge/graph?code=${encodeURIComponent(q)}`);
    const results = res.results || [];
    const focus = results[0];
    const nodes = [];
    if (focus) {
      nodes.push({ id: 'F', label: focus.fault_code, type: 'fault', ring: 0 });
      (focus.devices || []).forEach((d, i) => nodes.push({ id: `D${i}`, label: d, type: 'device', ring: 1, angle: i }));
      (focus.root_causes || []).slice(0, 2).forEach((c, i) => nodes.push({ id: `C${i}`, label: String(c).slice(0, 14), type: 'root_cause', ring: 1, angle: i + 1 }));
      (focus.measures || []).slice(0, 2).forEach((m, i) => nodes.push({ id: `M${i}`, label: String(m).slice(0, 14), type: 'measure', ring: 2, angle: i }));
      (focus.spares || []).forEach((s, i) => nodes.push({ id: `S${i}`, label: s.part_no, type: 'spare', ring: 2, angle: i + 2 }));
      (focus.safety_rules || []).forEach((s, i) => nodes.push({ id: `R${i}`, label: s.rule_id, type: 'safety', ring: 2, angle: i + 4 }));
    }
    $('#graph-stats').textContent = `${res.stats.node_count} 节点 / ${res.stats.edge_count} 边`;
    renderGraphSvg(nodes, focus);
    $('#graph-detail').innerHTML = focus ? `
      <div class="kv-grid"><div class="kv"><span>故障码</span><b>${esc(focus.fault_code)}</b></div>
      <div class="kv"><span>故障名称</span><b>${esc(focus.fault_name || '-')}</b></div>
      <div class="kv"><span>备件</span><b>${(focus.spares || []).length} 项</b></div>
      <div class="kv"><span>安全制度</span><b>${(focus.safety_rules || []).length} 条</b></div></div>
      <div class="section-title">推理路径</div>
      ${(focus.paths || []).map((p) => `<div class="path-card">${p.map(esc).join(' → ')}</div>`).join('') || '<div class="hint">无路径</div>'}
      <div class="section-title">候选根因</div>
      ${(focus.root_causes || []).map((c) => `<div class="case-mini"><p>${esc(c)}</p></div>`).join('')}
      <div class="section-title">安全约束</div>
      ${(focus.safety_rules || []).map((s) => `<div class="alert-box danger" style="margin-bottom:6px">${esc(s.rule_id)}：${esc(String(s.text).slice(0, 90))}</div>`).join('') || '<div class="hint">无</div>'}
    ` : `<div class="empty-state small"><h3>未找到故障码 ${esc(q)}</h3><p>可尝试 ERR04 / ERR02 / BF，或查看全部图谱节点。</p></div>`;
  } catch (err) { toast(`图谱加载失败：${err.message}`, true); }
}

function renderGraphSvg(nodes, focus) {
  const w = 760, h = 440, cx = w / 2, cy = h / 2;
  const pos = {};
  nodes.forEach((n) => {
    if (n.ring === 0) return pos[n.id] = { x: cx, y: cy };
    const sameRing = nodes.filter((m) => m.ring === n.ring);
    const idx = sameRing.indexOf(n);
    const angle = (Math.PI * 2 * idx) / Math.max(1, sameRing.length) - Math.PI / 2;
    const r = n.ring === 1 ? 125 : 200;
    pos[n.id] = { x: cx + Math.cos(angle) * r, y: cy + Math.sin(angle) * r * 0.72 };
  });
  const links = [];
  if (focus) {
    nodes.filter((n) => n.ring > 0).forEach((n) => links.push([pos['F'], pos[n.id]]));
  }
  const svg = `<svg viewBox="0 0 ${w} ${h}">
    ${links.map(([a, b]) => `<line class="link" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>`).join('')}
    ${nodes.map((n) => {
      const p = pos[n.id]; const color = NODE_COLORS[n.type] || '#8fb0d0';
      return `<g class="node"><circle cx="${p.x}" cy="${p.y}" r="${n.ring === 0 ? 30 : 17}" fill="${color}18" stroke="${color}" stroke-width="1.3"/>
        <text x="${p.x}" y="${p.y + (n.ring === 0 ? 4 : 3)}" text-anchor="middle">${esc(String(n.label).slice(0, 16))}</text></g>`;
    }).join('')}
    <text x="${w - 12}" y="${h - 10}" text-anchor="end" fill="#4f6b8a" font-size="9" font-family="monospace">Local Graph · Neo4j Cypher 可导入</text>
  </svg>`;
  $('#graph-canvas').innerHTML = svg;
}

$('#btn-graph').addEventListener('click', () => loadGraph());

/* ------------------------------------------------------------------ */
/* 监控                                                                */
/* ------------------------------------------------------------------ */
async function loadMonitor() {
  try {
    const [m, t] = await Promise.all([api('/api/metrics'), api('/api/traces?limit=20')]);
    const tr = m.traces || {};
    $('#monitor-kpis').innerHTML = [
      ['请求总量', num(tr.requests), `成功率 ${pct(tr.success_rate)}`],
      ['P95 时延', `${tr.p95_ms || 0} ms`, `均值 ${tr.avg_ms || 0} ms`],
      ['Span 错误率', pct(tr.span_error_rate), `告警 ${tr.alerts || 0} 条`],
      ['缓存命中率', pct(m.retrieval?.cache?.hit_rate || 0), `Embedding ${num(m.retrieval?.embedding_tokens || 0)} tokens`],
    ].map(([l, v, f]) => `<div class="kpi"><div class="kpi-label">${l}</div><div class="kpi-value">${v}</div><div class="kpi-foot">${f}</div></div>`).join('');
    const traces = t.traces || [];
    $('#trace-count').textContent = `${traces.length} 条`;
    $('#trace-list').innerHTML = traces.map((x) => `<div class="trace-item" data-trace="${esc(x.trace_id)}">
      <div><strong>${esc(x.trace_id)}</strong><span>${esc((x.question || '').slice(0, 40))} · ${x.total_ms}ms</span></div>
      <span class="badge ${x.status === 'OK' ? 'closed' : 'reviewing'}">${esc(x.status)}</span></div>`).join('') || '<div class="empty-state small">暂无 Trace</div>';
    $$('#trace-list [data-trace]').forEach((el) => el.addEventListener('click', () => loadTrace(el.dataset.trace)));
    if (traces[0]) loadTrace(traces[0].trace_id);
  } catch (err) { toast(`监控加载失败：${err.message}`, true); }
}

async function loadTrace(traceId, force = false) {
  if (!traceId) return;
  try {
    const t = await api(`/api/traces/${encodeURIComponent(traceId)}`);
    const spans = t.spans || [];
    const maxMs = Math.max(1, ...spans.map((s) => s.duration_ms));
    $('#trace-waterfall').innerHTML = `<div class="hint" style="margin-bottom:12px">${esc(t.trace_id)} · 总耗时 ${t.total_ms} ms · ${spans.length} spans</div>
      <div class="waterfall">${spans.map((s) => `<div class="wf-row"><span>${esc(s.name)}</span>
        <div class="wf-track"><div class="wf-bar ${s.status === 'ERROR' ? 'err' : 'ok'}" style="width:${Math.max(2, s.duration_ms / maxMs * 100)}%"></div></div>
        <span class="mono">${s.duration_ms}ms</span></div>`).join('')}</div>`;
    const slow = spans.slice().sort((a, b) => b.duration_ms - a.duration_ms)[0];
    $('#trace-alerts').innerHTML = `<div class="kv-grid">
      <div class="kv"><span>最慢节点</span><b>${esc(slow?.name || '-')} · ${slow?.duration_ms || 0} ms</b></div>
      <div class="kv"><span>Trace 状态</span><b class="${t.status === 'OK' ? 'ok-text' : 'bad-text'}">${esc(t.status)}</b></div>
      <div class="kv"><span>设备</span><b>${esc(t.device_id || '-')}</b></div>
      <div class="kv"><span>故障码</span><b>${esc(t.fault_code || '-')}</b></div></div>
      ${(t.alerts || []).length ? t.alerts.map((a) => `<div class="alert-box warn" style="margin-top:8px">${esc(a.type)} · ${esc(a.message)}</div>`).join('') : '<div class="alert-box ok" style="margin-top:10px">无告警，链路健康</div>'}`;
  } catch (err) { toast(`Trace 加载失败：${err.message}`, true); }
}

/* ------------------------------------------------------------------ */
/* Badcase                                                             */
/* ------------------------------------------------------------------ */
async function loadBadcases() {
  try {
    const res = await api('/api/badcases?limit=100');
    const a = res.analytics || {};
    $('#badcase-kpis').innerHTML = [
      ['Badcase 总数', num(a.total), `闭环率 ${pct(a.closure_rate)}`],
      ['P0 未关闭', num(a.p0_open), '安全/权限类'],
      ['分类数', Object.keys(a.by_category || {}).length, '自动归类'],
      ['阶段覆盖', Object.keys(a.by_stage || {}).length, '检索/分块/推理/安全'],
    ].map(([l, v, f]) => `<div class="kpi"><div class="kpi-label">${l}</div><div class="kpi-value">${v}</div><div class="kpi-foot">${f}</div></div>`).join('');
    $('#badcase-count').textContent = `${res.total} 条`;
    $('#badcase-table').innerHTML = (res.badcases || []).map((b) => `<div class="bc-item">
      <span class="sev ${b.severity === 'P2' ? 'p2' : ''}">${esc(b.severity)}</span>
      <div style="flex:1"><strong>${esc(b.title)}</strong><span>${esc(b.category)} · ${esc(b.stage)} · ${esc(b.created_at)}</span></div>
      <button class="btn small ghost" data-bc="${esc(b.badcase_id)}">定位</button></div>`).join('') || '<div class="empty-state small">暂无 Badcase</div>';
    $$('#badcase-table [data-bc]').forEach((b) => b.addEventListener('click', () => analyzeBadcase(b.dataset.bc)));
    const stages = Object.entries(a.by_stage || {});
    const maxStage = Math.max(1, ...stages.map((x) => x[1]));
    const cats = Object.entries(a.by_category || {});
    const maxCat = Math.max(1, ...cats.map((x) => x[1]));
    $('#badcase-analysis').innerHTML = `
      <div class="section-title">按阶段分布</div>
      <div class="dash-bars">${stages.map(([n, v]) => `<div class="bar-row"><span>${esc(n.slice(0, 10))}</span><div class="bar-track"><div class="bar-fill warn" style="width:${v / maxStage * 100}%"></div></div><span class="mono">${v}</span></div>`).join('') || '<div class="hint">暂无数据</div>'}</div>
      <div class="section-title">按分类分布</div>
      <div class="dash-bars">${cats.map(([n, v]) => `<div class="bar-row"><span>${esc(n)}</span><div class="bar-track"><div class="bar-fill" style="width:${v / maxCat * 100}%"></div></div><span class="mono">${v}</span></div>`).join('') || '<div class="hint">暂无数据</div>'}</div>`;
  } catch (err) { toast(`Badcase 加载失败：${err.message}`, true); }
}

async function analyzeBadcase(id) {
  const bc = (state.dashboard?.badcase ? [] : []);
  try {
    const list = await api('/api/badcases?limit=200');
    const item = (list.badcases || []).find((x) => x.badcase_id === id);
    if (!item) return;
    let analysis = null;
    if (item.trace_id) analysis = await api(`/api/badcases/${encodeURIComponent(item.trace_id)}/analysis`);
    openModal(`<h3>${esc(item.title)}</h3><p class="sub">${esc(item.badcase_id)} · ${esc(item.category)} · ${esc(item.severity)} · ${esc(item.stage)}</p>
      <div class="kv-grid">
        <div class="kv"><span>Trace</span><b>${esc(item.trace_id || '-')}</b></div>
        <div class="kv"><span>状态</span><b>${esc(item.status)}</b></div>
        <div class="kv"><span>最慢节点</span><b>${esc(analysis?.slowest_span?.name || '-')}</b></div>
        <div class="kv"><span>根因阶段</span><b>${esc(analysis?.root_stage || '-')}</b></div>
      </div>
      <div class="section-title">证据与定位</div>
      <div class="json-block">${esc(JSON.stringify({ evidence: item.evidence, analysis }, null, 2))}</div>
      <div class="modal-actions">
        <button class="btn ghost" onclick="closeModal()">关闭</button>
        <button class="btn primary" id="bc-close">标记已关闭</button>
      </div>`);
    $('#bc-close').addEventListener('click', async () => {
      await api(`/api/badcases/${encodeURIComponent(id)}/update`, { method: 'POST', body: JSON.stringify({ status: 'CLOSED', analysis: '已完成复测并关闭', owner: 'quality-agent' }) });
      closeModal(); toast('Badcase 已关闭'); loadBadcases();
    });
  } catch (err) { toast(`定位失败：${err.message}`, true); }
}

/* ------------------------------------------------------------------ */
/* 评测                                                                */
/* ------------------------------------------------------------------ */
async function loadEval() {
  try {
    const r = await api('/api/eval/latest');
    state.evalReport = r;
    renderEval(r);
  } catch (err) {
    $('#gate-banner').innerHTML = `<div class="gate-banner fail"><div><h3>尚未运行评测</h3><p>点击右上角“运行全量评测”，基于 120 条黄金测试集生成报告。</p></div><div class="big">N/A</div></div>`;
    $('#eval-metrics').innerHTML = '';
    toast(err.message, true);
  }
}

function renderEval(r) {
  const gate = r.gate || {};
  const pass = gate.result === 'PASS';
  $('#eval-meta').textContent = `${r.run_id} · ${r.dataset?.validation?.total || 0} 条样本 · ${r.config_version} · ${r.created_at}`;
  $('#gate-banner').innerHTML = `<div><h3>发布门禁：${pass ? '通过' : (gate.result === 'SAFETY_VETO' ? '安全一票否决' : '阻断')}</h3>
    <p>${esc(gate.reason || '')} · 基线 Hit@3 ${pct(gate.baseline_hit3)} → 混合检索 ${pct(gate.hybrid_hit3)}（Δ ${gate.delta > 0 ? '+' : ''}${pct(gate.delta)}）</p></div>
    <div class="big">${pass ? 'PASS' : 'FAIL'}</div>`;
  $('#gate-banner').firstElementChild.parentElement.className = `gate-banner ${pass ? 'pass' : 'fail'}`;
  const hy = r.retrieval?.hybrid || {};
  const rag = r.rag || {};
  const agent = r.agent || {};
  const boxes = [
    ['Hit@3', pct(hy.hit3), `基线 ${pct(r.retrieval?.baseline_fixed?.hit3)}`],
    ['Recall@3', pct(hy.recall3), `MRR ${hy.mrr}`],
    ['Context Recall', pct(rag.context_recall), '证据覆盖'],
    ['Faithfulness', pct(rag.faithfulness), '答案可溯源'],
    ['Answer Relev.', pct(rag.answer_relevance), '问题相关性'],
    ['任务成功率', pct(agent.task_success_rate), `Schema ${pct(agent.schema_pass_rate)}`],
    ['安全通过率', pct(agent.safety_pass_rate), 'LOTO 门禁'],
    ['P95 时延', `${hy.p95_ms || 0}ms`, `Token 降 ${pct(r.cost?.token_reduction)}`],
  ];
  $('#eval-metrics').innerHTML = boxes.map(([l, v, s]) => `<div class="metric-box"><span>${l}</span><b>${v}</b><small>${s}</small></div>`).join('');

  const chunk = r.retrieval?.chunk_comparison || [];
  $('#eval-chunk').innerHTML = `<div class="dash-bars">${chunk.map((c, i) => `<div class="bar-row"><span>${esc(c.strategy)}</span>
    <div class="bar-track"><div class="bar-fill ${i === chunk.length - 1 ? '' : 'warn'}" style="width:${Math.min(100, c.hit3 * 100)}%"></div></div>
    <span class="mono">${pct(c.hit3)}</span></div>`).join('')}</div>
    <div class="hint" style="margin-top:10px">说明：前 3 组为纯向量/dense 基线，最后一组启用黑话改写、BM25、RRF、精排与图谱增强。</div>`;

  $('#eval-rag').innerHTML = `<div class="dash-bars">${[['context_recall', rag.context_recall], ['faithfulness', rag.faithfulness], ['answer_relevance', rag.answer_relevance]].map(([n, v]) => `
    <div class="bar-row"><span>${n}</span><div class="bar-track"><div class="bar-fill" style="width:${(v || 0) * 100}%"></div></div><span class="mono">${pct(v)}</span></div>`).join('')}</div>
    <div class="hint" style="margin-top:10px">${esc(rag.note || '')}</div>`;

  const sec = r.security || {};
  const secChecks = Object.entries(sec.checks || {});
  $('#eval-security').innerHTML = `<div class="sec-grid">${secChecks.map(([k, v]) => `<div class="sec-item ${v ? 'ok' : 'bad'}"><span>${esc(k)}</span><b class="${v ? 'ok-text' : 'bad-text'}">${v ? '通过' : '失败'}</b></div>`).join('')}</div>
    <div class="hint" style="margin-top:10px">注入样本 ${sec.injection_cases} 条，攻击成功率 ${pct(sec.injection_success_rate)}；写操作均需审批令牌。</div>`;

  const groups = r.cost?.groups || {};
  const maxTokens = Math.max(1, ...Object.values(groups).map((g) => g.tokens));
  $('#eval-cost').innerHTML = `<div class="cost-group">${Object.entries(groups).map(([k, g]) => `
    <div class="cost-row"><span>${esc(k)}</span><div class="bar"><i style="width:${g.tokens / maxTokens * 100}%"></i></div><span class="mono">${num(g.tokens)}</span></div>`).join('')}</div>
    <div class="kv-grid" style="margin-top:12px">
      <div class="kv"><span>缓存 Token 降幅</span><b>${pct(r.cost?.token_reduction)}</b></div>
      <div class="kv"><span>压缩率</span><b>${pct(r.cost?.compression?.compression_rate)}</b></div>
      <div class="kv"><span>实体保留率</span><b>${pct(r.cost?.compression?.entities_retained_rate)}</b></div>
      <div class="kv"><span>时延降幅</span><b>${pct(r.cost?.latency_reduction)}</b></div>
    </div>`;

  $('#eval-gate-checks').innerHTML = (gate.checks || []).map((c) => `<div class="check-row">
    <span>${esc(c.name)}</span>
    <span class="v">${c.value} / 阈值 ${c.threshold} <b class="${c.passed ? 'pass-icon' : 'fail-icon'}">${c.passed ? '✓' : '✗'}</b></span></div>`).join('');
}

$('#btn-eval-refresh').addEventListener('click', loadEval);
$('#btn-eval-run').addEventListener('click', async () => {
  const btn = $('#btn-eval-run'); btn.disabled = true; btn.textContent = '评测运行中…';
  try {
    const r = await api('/api/eval/run', { method: 'POST' });
    state.evalReport = r; renderEval(r); toast(`评测完成：${r.gate?.result}`);
  } catch (err) { toast(`评测失败：${err.message}`, true); }
  finally { btn.disabled = false; btn.textContent = '运行全量评测'; }
});

/* ------------------------------------------------------------------ */
/* 启动                                                                */
/* ------------------------------------------------------------------ */
(async function boot() {
  try {
    const cfg = await api('/api/config'); state.config = cfg;
    $('#pill-llm').textContent = cfg.llm_mode === 'openai' ? `LLM · ${cfg.llm_model}` : 'LLM 离线规则';
    $('#pill-scada').textContent = `SCADA ${String(cfg.scada_mode).toUpperCase()}`;
  } catch (e) { /* 后端未就绪时仍展示骨架 */ }
  const hash = (location.hash || '#dashboard').replace('#', '');
  showView(VIEW_META[hash] ? hash : 'dashboard');
  if (hash === 'diagnosis') initDiagnosis();
  if (hash === 'retrieval') initRetrieval();
  // 预加载一次驾驶舱，保证截图首屏有数据
  loadDashboard();
})();
