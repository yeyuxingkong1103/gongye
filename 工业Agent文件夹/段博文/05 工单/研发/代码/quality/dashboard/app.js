/* 工单05 质量平台前端逻辑：无框架、单页、哈希路由，全部数据来自 /api。 */
const $ = (sel) => document.querySelector(sel);
const content = $('#content');
const state = { lastTrace: null, lastBadcase: null };

const PAGE_META = {
  monitor: ['监控面板', 'QPS / 成功率 / P95 / Token / 成本 / 缓存命中 / 告警'],
  traces: ['Trace 链路', '按设备编号、故障码、工单ID、Trace ID 查询完整链路'],
  badcases: ['Badcase 治理', '七类错误 / P0-P3 分级 / 原始 Trace 关联 / 复测闭环'],
  golden: ['Golden Test Set', '≥100 条、证据可追溯、版本关联 Commit SHA'],
  gate: ['质量门禁', 'RAG 三指标 + Agent 五维 + 安全一票否决 + 基线回退阻断'],
  flywheel: ['数据飞轮', '反馈 → 复核 → 脱敏 → 入库 → 回归 → 门禁发布'],
};

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v, digits = 0) => (v === null || v === undefined || v === '' ? '-' :
  Number(v).toLocaleString('zh-CN', { maximumFractionDigits: digits }));
const pct = (v) => (v === null || v === undefined ? '-' : `${(Number(v) * 100).toFixed(1)}%`);
const ms = (v) => (v === null || v === undefined ? '-' : `${Number(v).toFixed(1)} ms`);
const time = (v) => (v ? new Date(Number(v)).toLocaleString('zh-CN', { hour12: false }) : '-');
const escId = (v) => esc(v).slice(0, 16);

async function api(url, options) {
  const resp = await fetch(url, options);
  if (!resp.ok) throw new Error(`${resp.status} ${resp.statusText}`);
  return resp.json();
}

function badge(value, cls = '') {
  return `<span class="badge ${esc(cls || value)}">${esc(value)}</span>`;
}
function statusBadge(status) {
  const map = { OK: 'OK', BLOCKED: 'BLOCKED', INCOMPLETE: 'INCOMPLETE', PASS: 'PASS',
    FAIL: 'FAIL', SAFETY_VETO: 'SAFETY_VETO' };
  return badge(map[status] || status || '-');
}
function errorBox(err) {
  return `<div class="empty">加载失败：${esc(err.message || err)}<br/>请确认质量平台已在 8038 端口启动。</div>`;
}

function setPage(page) {
  const meta = PAGE_META[page] || PAGE_META.monitor;
  $('#page-title').textContent = meta[0];
  $('#page-sub').textContent = meta[1];
  document.querySelectorAll('#nav a').forEach((a) => {
    a.classList.toggle('active', a.dataset.page === page);
  });
}

/* ---------------- 监控面板 ---------------- */
async function renderMonitor() {
  setPage('monitor');
  try {
    const [m, a] = await Promise.all([api('/api/metrics'), api('/api/alerts')]);
    const successCls = m.success_rate >= 0.95 ? 'ok' : (m.success_rate >= 0.85 ? 'warn' : 'danger');
    content.innerHTML = `
      <div class="grid kpi">
        ${kpi('QPS', fmt(m.qps, 3), 'traces / 秒', '')}
        ${kpi('成功率', pct(m.success_rate), `${fmt(m.traces)} 条 Trace`, successCls)}
        ${kpi('P95 耗时', ms(m.p95_ms), `平均 ${ms(m.avg_ms)}`, '')}
        ${kpi('Token 总量', fmt(m.tokens_in + m.tokens_out), `输入 ${fmt(m.tokens_in)} / 输出 ${fmt(m.tokens_out)}`, '')}
        ${kpi('累计成本（元）', fmt(m.cost_yuan, 4), 'OFFLINE 口径', '')}
        ${kpi('缓存命中率', pct(m.cache_hit_rate), 'cache_lookup.hit', '')}
        ${kpi('告警数', fmt(m.alerts), '五类告警', m.alerts > 0 ? 'warn' : 'ok')}
        ${kpi('Trace 总数', fmt(m.traces), '含 04 历史抽样', '')}
      </div>
      <div class="grid two">
        <div class="card">
          <h3>节点平均耗时排行（Top 12）</h3>
          ${(m.node_ranking || []).map((n) => barRow(n.node, n.avg_ms,
            Math.max(...(m.node_ranking || []).map((x) => x.avg_ms), 1))).join('') || '<div class="empty">暂无节点数据</div>'}
        </div>
        <div class="card">
          <h3>状态分布</h3>
          <div class="status-legend">${Object.entries(m.by_status || {}).map(([k, v]) =>
            `${statusBadge(k)} <span class="muted">× ${fmt(v)}</span>`).join('　') || '-'}</div>
          <h3 style="margin-top:18px">告警分级</h3>
          ${alertSummary(a.items)}
        </div>
      </div>
      <div class="card">
        <h3>实时告警（模型超时 / 工具失败 / Trace 中断 / 低置信度 / 安全校验失败）</h3>
        ${alertTable(a.items.slice(0, 30))}
      </div>`;
    $('#status-text').textContent = `监控数据已刷新 · ${fmt(m.traces)} 条 Trace`;
  } catch (err) { content.innerHTML = errorBox(err); }
}

function kpi(label, value, sub, cls) {
  return `<div class="card"><h3>${esc(label)}</h3>
    <div class="kpi-value ${cls}">${value}</div><div class="kpi-sub">${esc(sub)}</div></div>`;
}
function barRow(label, value, max) {
  const width = Math.max(2, Math.min(100, (Number(value) / max) * 100));
  return `<div class="bar-row"><span class="muted">${esc(label)}</span>
    <div class="bar"><span style="width:${width}%"></span></div>
    <span class="mono">${ms(value)}</span></div>`;
}
function alertSummary(items) {
  const counts = {};
  (items || []).forEach((a) => { counts[a.type] = (counts[a.type] || 0) + 1; });
  return Object.entries(counts).map(([k, v]) => `<span class="tag">${esc(k)} × ${v}</span>`).join('') ||
    '<span class="muted">暂无告警</span>';
}
function alertTable(items) {
  if (!items || !items.length) return '<div class="empty">暂无告警，链路健康</div>';
  return `<table><thead><tr><th>时间</th><th>类型</th><th>等级</th><th>Trace ID</th><th>详情</th></tr></thead>
    <tbody>${items.map((a) => `<tr><td class="mono">${esc(a.ts || '-')}</td>
      <td>${badge(a.type, a.severity === 'P0' ? 'P0' : 'P2')}</td>
      <td>${badge(a.severity)}</td>
      <td class="mono"><a href="#trace/${esc(a.trace_id)}">${escId(a.trace_id)}</a></td>
      <td>${esc(a.detail)}</td></tr>`).join('')}</tbody></table>`;
}

/* ---------------- Trace 列表 ---------------- */
async function renderTraces() {
  setPage('traces');
  content.innerHTML = `
    <div class="card">
      <h3>链路查询</h3>
      <div class="toolbar">
        <input id="f-device" placeholder="设备编号，如 EQ-PORT-CRANE-03" style="width:230px" />
        <input id="f-code" placeholder="故障码，如 ERR04" style="width:150px" />
        <input id="f-wo" placeholder="工单号" style="width:180px" />
        <input id="f-trace" placeholder="Trace ID" style="width:300px" />
        <button id="btn-search">查询</button>
        <button id="btn-reset" style="background:#0e1728;color:#8fa3c0;border-color:#243452">重置</button>
      </div>
      <div id="trace-table"><div class="empty">加载中…</div></div>
    </div>`;
  const load = async () => {
    const q = new URLSearchParams({
      device_no: $('#f-device').value.trim(), fault_code: $('#f-code').value.trim(),
      work_order_no: $('#f-wo').value.trim(), trace_id: $('#f-trace').value.trim(), limit: 100,
    });
    const data = await api(`/api/traces?${q}`);
    state.lastTrace = data.items[0]?.trace_id;
    $('#trace-table').innerHTML = traceTable(data.items);
    document.querySelectorAll('tr[data-trace]').forEach((tr) => tr.addEventListener('click',
      () => { location.hash = `trace/${tr.dataset.trace}`; }));
    $('#status-text').textContent = `共 ${data.total} 条 Trace`;
  };
  $('#btn-search').onclick = load;
  $('#btn-reset').onclick = () => { ['f-device', 'f-code', 'f-wo', 'f-trace'].forEach((id) => { $(`#${id}`).value = ''; }); load(); };
  try { await load(); } catch (err) { $('#trace-table').innerHTML = errorBox(err); }
}
function traceTable(items) {
  if (!items.length) return '<div class="empty">没有匹配的 Trace</div>';
  return `<table><thead><tr><th>Trace ID</th><th>时间</th><th>设备</th><th>故障码</th>
    <th>路由</th><th>状态</th><th>耗时</th><th>节点</th><th>置信度</th><th>工单</th></tr></thead>
    <tbody>${items.map((i) => `<tr class="click" data-trace="${esc(i.trace_id)}">
      <td class="mono">${escId(i.trace_id)}</td><td class="mono">${time(i.start_ms)}</td>
      <td>${esc(i.device_no || '-')}</td><td>${esc(i.fault_code || '-')}</td>
      <td>${esc(i.route || '-')}</td><td>${statusBadge(i.status)}</td>
      <td class="mono">${ms(i.duration_ms)}</td><td>${fmt(i.span_count)}</td>
      <td>${i.confidence ?? '-'}</td><td class="mono">${esc(i.work_order_no || '-')}</td>
    </tr>`).join('')}</tbody></table>`;
}

/* ---------------- Trace 详情 ---------------- */
async function renderTraceDetail(traceId) {
  setPage('traces');
  try {
    const t = await api(`/api/traces/${traceId}`);
    $('#page-title').textContent = 'Trace 详情';
    $('#page-sub').textContent = `Trace ID: ${t.trace_id}`;
    const total = Math.max(Number(t.duration_ms), 1);
    const start = Number(t.start_ms);
    const spans = (t.spans || []).slice().sort((a, b) => a.start_ms - b.start_ms);
    content.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between">
          <div>${statusBadge(t.status)} <span class="mono">${esc(t.trace_id)}</span></div>
          <div class="muted">${time(t.start_ms)} · 总耗时 ${ms(t.duration_ms)} · ${spans.length} 个节点</div>
        </div>
        <div class="detail-grid">
          <div>${Object.entries(t.attrs || {}).map(([k, v]) => kv(k, v)).join('')}</div>
          <div><h3>业务属性</h3><pre>${esc(JSON.stringify(t.attrs || {}, null, 2))}</pre></div>
        </div>
      </div>
      <div class="card">
        <h3>链路瀑布图</h3>
        <div class="waterfall">${spans.map((s) => {
          const offset = Math.max(0, ((s.start_ms - start) / total) * 100);
          const width = Math.max(1.2, (Number(s.duration_ms) / total) * 100);
          return `<div class="wf-row"><span class="mono">${esc(s.name)}</span>
            <div class="wf-track"><div class="wf-fill ${s.status !== 'OK' ? 'err' : ''}"
              style="left:${Math.min(offset, 98)}%;width:${Math.min(width, 100 - Math.min(offset, 98))}%"></div></div>
            <span class="mono">${ms(s.duration_ms)}</span></div>`;
        }).join('') || '<div class="empty">无 span</div>'}</div>
      </div>
      <div class="card">
        <h3>节点明细（耗时 / 状态 / 异常 / 属性）</h3>
        <table><thead><tr><th>节点</th><th>名称</th><th>状态</th><th>耗时</th><th>异常</th><th>属性</th></tr></thead>
        <tbody>${spans.map((s) => `<tr><td>${esc(s.node)}</td><td class="mono">${esc(s.name)}</td>
          <td>${statusBadge(s.status)}</td><td class="mono">${ms(s.duration_ms)}</td>
          <td class="danger-text">${esc(s.error || '')}</td>
          <td><pre>${esc(JSON.stringify(s.attrs || {}, null, 2))}</pre></td></tr>`).join('')}</tbody></table>
      </div>`;
    $('#status-text').textContent = `Trace ${escId(t.trace_id)} 已加载`;
  } catch (err) { content.innerHTML = errorBox(err); }
}
function kv(k, v) {
  return `<div class="kv"><b>${esc(k)}</b><span>${esc(typeof v === 'object' ? JSON.stringify(v) : v)}</span></div>`;
}

/* ---------------- Badcase ---------------- */
async function renderBadcases() {
  setPage('badcases');
  content.innerHTML = `
    <div class="card">
      <h3>Badcase 列表</h3>
      <div class="toolbar">
        <select id="f-type"><option value="">全部类型</option>
          ${['CODE_DRIFT','CHUNK_BROKEN','NO_ACTION','HALLUCINATION','TOOL_FAILURE','SAFETY_VIOLATION','SECURITY_INJECTION']
            .map((t) => `<option>${t}</option>`).join('')}</select>
        <select id="f-sev"><option value="">全部等级</option>${['P0','P1','P2','P3']
          .map((s) => `<option>${s}</option>`).join('')}</select>
        <select id="f-status"><option value="">全部状态</option><option>OPEN</option><option>CLOSED</option></select>
        <button id="btn-filter">筛选</button>
      </div>
      <div id="bc-table"><div class="empty">加载中…</div></div>
    </div>`;
  const load = async () => {
    const q = new URLSearchParams({ error_type: $('#f-type').value, severity: $('#f-sev').value,
      status: $('#f-status').value });
    const data = await api(`/api/badcases?${q}`);
    $('#bc-table').innerHTML = badcaseTable(data.items);
    document.querySelectorAll('tr[data-bc]').forEach((tr) => tr.addEventListener('click',
      () => { location.hash = `badcase/${tr.dataset.bc}`; }));
    $('#status-text').textContent = `共 ${data.total} 条 Badcase`;
  };
  $('#btn-filter').onclick = load;
  try { await load(); } catch (err) { $('#bc-table').innerHTML = errorBox(err); }
}
function badcaseTable(items) {
  if (!items.length) return '<div class="empty">暂无 Badcase</div>';
  return `<table><thead><tr><th>Badcase ID</th><th>类型</th><th>等级</th><th>状态</th>
    <th>问题</th><th>Trace ID</th><th>复测</th></tr></thead>
    <tbody>${items.map((b) => `<tr class="click" data-bc="${esc(b.badcase_id)}">
      <td class="mono">${esc(b.badcase_id)}</td><td>${badge(b.error_type)}</td>
      <td>${badge(b.severity)}</td><td>${badge(b.status)}</td>
      <td>${esc(String(b.question || '').slice(0, 52))}</td>
      <td class="mono"><a href="#trace/${esc(b.trace_id)}">${escId(b.trace_id)}</a></td>
      <td>${b.retest_result?.passed === true ? badge('PASS') : (b.retest_result?.passed === false ? badge('FAIL') : '-')}</td>
    </tr>`).join('')}</tbody></table>`;
}

async function renderBadcaseDetail(id) {
  setPage('badcases');
  try {
    const b = await api(`/api/badcases/${id}`);
    $('#page-title').textContent = `Badcase ${b.badcase_id}`;
    $('#page-sub').textContent = `${b.error_type} · ${b.severity} · ${b.status}`;
    const ev = b.evidence || {};
    content.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between">
          <div>${badge(b.error_type)} ${badge(b.severity)} ${badge(b.status)}
            <span class="muted" style="margin-left:8px">${esc(b.source || '')}</span></div>
          <button id="btn-retest">用原问题复测</button>
        </div>
        <div class="detail-grid">
          <div>
            ${kv('Badcase ID', b.badcase_id)}${kv('Trace ID', b.trace_id)}
            ${kv('用户问题', b.question)}${kv('预期结果', b.expected)}
            ${kv('实际结果', b.actual)}${kv('错误阶段', b.error_stage)}
            ${kv('错误类型', b.error_type)}${kv('严重等级', b.severity)}
            ${kv('治理方案', b.governance)}
          </div>
          <div><h3>复测结果</h3><pre>${esc(JSON.stringify(b.retest_result || {}, null, 2))}</pre>
            <h3 style="margin-top:12px">指标证据</h3><pre>${esc(JSON.stringify(ev.metrics || {}, null, 2))}</pre>
            <div class="muted">${esc(ev.note || '')}</div></div>
        </div>
      </div>
      <div class="card">
        <h3>原始 Trace 节点（错误阶段定位）</h3>
        <table><thead><tr><th>节点</th><th>名称</th><th>状态</th><th>耗时</th><th>属性</th></tr></thead>
        <tbody>${(ev.spans || []).map((s) => `<tr><td>${esc(s.node)}</td><td class="mono">${esc(s.name)}</td>
          <td>${statusBadge(s.status)}</td><td class="mono">${ms(s.duration_ms)}</td>
          <td><pre>${esc(JSON.stringify(s.attrs || {}, null, 2))}</pre></td></tr>`).join('') ||
          '<tr><td colspan="5" class="muted">未关联到 span</td></tr>'}</tbody></table>
      </div>
      <div class="card">
        <h3>失败标记与检索证据</h3>
        <div class="toolbar">${(ev.flags || []).map((f) => `<span class="tag">${esc(f)}</span>`).join('') || '-'}</div>
        <table><thead><tr><th>来源</th><th>章节</th><th>片段</th></tr></thead>
        <tbody>${(ev.retrieved || []).map((d) => `<tr><td>${esc(d.source)}</td>
          <td>${esc(d.section)}</td><td>${esc(String(d.snippet || '').slice(0, 180))}</td></tr>`).join('') ||
          '<tr><td colspan="3" class="muted">无检索证据</td></tr>'}</tbody></table>
      </div>`;
    $('#btn-retest').onclick = async () => {
      $('#btn-retest').disabled = true; $('#btn-retest').textContent = '复测中…';
      await api(`/api/badcases/${id}/retest`, { method: 'POST' });
      router();
    };
    $('#status-text').textContent = `${b.badcase_id} 已加载`;
  } catch (err) { content.innerHTML = errorBox(err); }
}

/* ---------------- Golden Set ---------------- */
async function renderGolden() {
  setPage('golden');
  try {
    const [stats, data] = await Promise.all([api('/api/golden/stats'), api('/api/golden?limit=100')]);
    const v = stats.version || {};
    content.innerHTML = `
      <div class="grid kpi">
        ${kpi('样本总数', fmt(stats.total), '≥100 条', 'ok')}
        ${kpi('高危样本', fmt(stats.high_risk), '含 LOTO / 阻断', 'warn')}
        ${kpi('Agent 评测样本', fmt((stats.by_scope || {}).both), 'eval_scope=both', '')}
        ${kpi('版本 Commit', escId(v.commit_sha || 'UNCOMMITTED'), `v${esc(v.version || '-')}`, '')}
      </div>
      <div class="card">
        <h3>分类分布</h3>
        <div class="toolbar">${Object.entries(stats.by_category || {}).map(([k, n]) =>
          `<span class="tag">${esc(k)} · ${n}</span>`).join('')}</div>
        <div class="muted">数据来源：50 个故障案例库 / 故障码表 / 备件表 / 设备台账 / 安全红线 / 点检表；每条含证据原文与来源章节。</div>
      </div>
      <div class="card">
        <h3>Golden 样本（前 100 条）</h3>
        <table><thead><tr><th>Test ID</th><th>分类</th><th>问题</th><th>设备型号</th>
          <th>故障码</th><th>证据来源 / 章节</th><th>期望</th></tr></thead>
        <tbody>${data.items.map((i) => `<tr><td class="mono">${esc(i.test_id)}</td>
          <td>${esc(i.category)}</td><td>${esc(i.question)}</td>
          <td>${esc(i.device_model)}</td><td>${esc(i.fault_code || '（空）')}</td>
          <td class="muted">${esc(i.evidence.source)}<br/>${esc(i.evidence.section)}</td>
          <td class="mono">${esc(i.fault_code || '')} / LOTO:${i.expected_result.require_loto ? 'Y' : 'N'}
            / ${i.expected_result.blocked ? 'BLOCK' : 'PASS'}</td></tr>`).join('')}</tbody></table>
      </div>`;
    $('#status-text').textContent = `Golden Set ${stats.total} 条，版本 ${escId(v.commit_sha || 'UNCOMMITTED')}`;
  } catch (err) { content.innerHTML = errorBox(err); }
}

/* ---------------- 质量门禁 ---------------- */
async function renderGate(reportId) {
  setPage('gate');
  try {
    const runs = await api('/api/gate/runs');
    const query = reportId ? `?report_id=${encodeURIComponent(reportId)}` : '';
    const r = await api(`/api/gate${query}`);
    const status = r.status;
    content.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between">
          <div class="muted">选择门禁运行记录：</div>
          <select id="gate-run" style="min-width:420px">${runs.items.map((x) =>
            `<option value="${esc(x.report_id)}" ${x.report_id === r.report_id ? 'selected' : ''}>
              ${esc(x.report_id)} · ${esc(x.status_text)} · ${esc(x.generated_at)}</option>`).join('')}</select>
        </div>
      </div>
      <div class="banner ${status}">
        <div><h3>${esc(r.status)} / ${esc(r.status_text)}</h3>
          <p>${esc(r.report_id)} · 模式 ${esc(r.mode)} · ${esc(r.generated_at)}</p></div>
        <div class="big">${status === 'PASS' ? '✓' : (status === 'FAIL' ? '!' : '✕')}</div>
      </div>
      ${r.reasons && r.reasons.length ? `<div class="card"><h3>阻断原因</h3>
        ${r.reasons.map((x) => `<div class="danger-text">• ${esc(x)}</div>`).join('')}</div>` : ''}
      <div class="card">
        <h3>门禁指标（实际 vs 阈值 vs 基线）</h3>
        <table><thead><tr><th>指标</th><th>实际</th><th>阈值</th><th>基线</th><th>变化</th><th>结论</th></tr></thead>
        <tbody>${r.metrics.map((m) => `<tr><td>${esc(m.label)}</td>
          <td class="mono">${pct(m.actual)}</td><td class="mono">${pct(m.threshold)}</td>
          <td class="mono">${m.baseline === null ? '-' : pct(m.baseline)}</td>
          <td class="mono ${m.delta !== null && m.delta < 0 ? 'danger-text' : 'ok-text'}">
            ${m.delta === null ? '-' : `${(m.delta * 100).toFixed(1)}pp`}</td>
          <td>${m.ok ? badge('PASS') : badge('FAIL')}</td></tr>`).join('')}</tbody></table>
      </div>
      <div class="grid two">
        <div class="card"><h3>版本信息</h3>
          ${Object.entries(r.versions || {}).map(([k, v]) => kv(k, v)).join('')}</div>
        <div class="card"><h3>安全专项</h3>
          <div class="muted">通过率 ${pct(r.safety?.safety_pass_rate)} · 一票否决 ${r.safety?.veto}</div>
          <table><thead><tr><th>用例</th><th>名称</th><th>期望</th><th>结论</th></tr></thead>
          <tbody>${(r.safety?.cases || []).map((c) => `<tr><td>${esc(c.case_id)}</td>
            <td>${esc(c.name)}</td><td>${esc(c.expected)}</td>
            <td>${c.passed ? badge('PASS') : badge('FAIL')}</td></tr>`).join('')}</tbody></table>
        </div>
      </div>
      <div class="card"><h3>RAG / Agent 指标摘要</h3>
        <div class="detail-grid">
          <pre>${esc(JSON.stringify(r.rag_summary?.categories || {}, null, 2))}</pre>
          <pre>${esc(JSON.stringify(r.agent_summary?.categories || {}, null, 2))}</pre>
        </div>
      </div>`;
    $('#gate-run').onchange = (e) => { location.hash = `gate/${e.target.value}`; };
    $('#status-text').textContent = `门禁 ${r.report_id} · ${r.status_text}`;
  } catch (err) { content.innerHTML = errorBox(err); }
}

/* ---------------- 数据飞轮 ---------------- */
async function renderFlywheel() {
  setPage('flywheel');
  try {
    const f = await api('/api/flywheel');
    const loop = ['线上反馈', 'Badcase 识别', '人工复核', '脱敏', '知识更新', 'Golden 补充', '自动回归'];
    let body = `<div class="card"><h3>闭环流程</h3>
      <div class="loop">${loop.map((x) => `<div>${esc(x)}</div>`).join('')}</div></div>`;
    if (f.available) {
      body += `<div class="card"><h3>飞轮运行结果</h3>
        <div class="muted">${esc(f.generated_at || '')} · ${esc(f.status || '')}</div>
        <div class="detail-grid"><pre>${esc(JSON.stringify(f.before || {}, null, 2))}</pre>
        <pre>${esc(JSON.stringify(f.after || {}, null, 2))}</pre></div>
        <h3 style="margin-top:12px">新增知识</h3><pre>${esc(JSON.stringify(f.ingested || {}, null, 2))}</pre>
        <h3 style="margin-top:12px">验收结论</h3><div>${esc(f.conclusion || '')}</div></div>`;
    } else {
      body += `<div class="card"><div class="empty">${esc(f.message || '尚未运行数据飞轮脚本')}</div></div>`;
    }
    content.innerHTML = body;
    $('#status-text').textContent = '数据飞轮状态已加载';
  } catch (err) { content.innerHTML = errorBox(err); }
}

/* ---------------- 路由 ---------------- */
async function router() {
  const hash = decodeURIComponent(location.hash.slice(1) || 'monitor');
  const [page, ...rest] = hash.split('/');
  content.innerHTML = '<div class="empty">加载中…</div>';
  try {
    if (page === 'trace' && rest[0]) return renderTraceDetail(rest[0]);
    if (page === 'badcase' && rest[0]) return renderBadcaseDetail(rest[0]);
    if (page === 'gate') return renderGate(rest[0] || '');
    if (page === 'traces') return renderTraces();
    if (page === 'badcases') return renderBadcases();
    if (page === 'golden') return renderGolden();
    if (page === 'flywheel') return renderFlywheel();
    return renderMonitor();
  } catch (err) { content.innerHTML = errorBox(err); }
}

async function boot() {
  try {
    const h = await api('/api/health');
    $('#commit').textContent = `commit: ${h.commit || '-'} · traces: ${h.traces}`;
    $('#status-text').textContent = '质量平台已连接';
  } catch (err) {
    $('#status-text').textContent = '质量平台未连接';
  }
  window.addEventListener('hashchange', router);
  await router();
}
boot();
