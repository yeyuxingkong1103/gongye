/* 工业设备故障智能诊断 Agent —— 多端交互脚本
 * 覆盖：语音提报、拍照上传、扫码、诊断、工单追踪、备件查询、专家审核、弱网离线缓存
 */
const $ = (id) => document.getElementById(id);
const API = location.origin;                       // 与后端同源部署
const ROLE_TABS = { tech: ['diagnose', 'workorder', 'spare'], expert: ['diagnose', 'workorder', 'spare', 'review'], manager: ['diagnose', 'workorder', 'spare', 'review'] };
let photos = [];                                   // 当前提报的现场照片（base64）
let lastDiagnosis = null;                          // 最近一次诊断结果（用于一键转工单）
let lastWorkorder = null;

/* ---------- 基础工具 ---------- */
function toast(msg, ms = 2200) {
  const el = document.createElement('div');
  el.className = 'toast'; el.textContent = msg; document.body.appendChild(el);
  setTimeout(() => el.remove(), ms);
}
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function fmt(v) {
  if (v === null || v === undefined || v === '') return '-';
  if (Array.isArray(v)) return v.map(fmt).join('<br>');
  if (typeof v === 'object') return Object.entries(v).map(([k, x]) => `${esc(k)}：${fmt(x)}`).join('<br>');
  return esc(v);
}
async function api(path, opt = {}) {
  const res = await fetch(API + path, {
    headers: { 'Content-Type': 'application/json' },
    ...opt,
    body: opt.body ? JSON.stringify(opt.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

/* ---------- 页签与权限隔离（演示级：按角色隐藏入口） ---------- */
function switchTab(name) {
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
}
document.querySelectorAll('.tab').forEach(btn => btn.addEventListener('click', () => switchTab(btn.dataset.tab)));

function applyRole() {
  const role = $('role').value;
  const allowed = ROLE_TABS[role] || ROLE_TABS.tech;
  document.querySelectorAll('.tab').forEach(b => {
    b.style.display = allowed.includes(b.dataset.tab) ? '' : 'none';
  });
  if (!allowed.includes(document.querySelector('.tab.active')?.dataset.tab)) switchTab('diagnose');
}
$('role').addEventListener('change', () => { localStorage.setItem('role', $('role').value); applyRole(); });
$('site').addEventListener('change', () => localStorage.setItem('site', $('site').value));

/* ---------- 弱网 / 离线 ---------- */
function setNet() {
  const ok = navigator.onLine;
  $('net').textContent = ok ? '在线' : '离线';
  $('net').className = 'net ' + (ok ? 'ok' : 'bad');
}
window.addEventListener('online', () => { setNet(); toast('网络已恢复'); });
window.addEventListener('offline', setNet);

/* ---------- 语音输入（Web Speech API） ---------- */
$('btn-voice').addEventListener('click', () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return toast('当前浏览器不支持语音识别，请手动输入');
  const rec = new SR();
  rec.lang = 'zh-CN'; rec.interimResults = false; rec.maxAlternatives = 1;
  rec.onresult = e => {
    const text = e.results[0][0].transcript;
    $('query').value = ($('query').value + ' ' + text).trim();
    toast('语音已转文字');
  };
  rec.onerror = () => toast('语音识别失败，请重试');
  rec.start();
  toast('请开始说话…', 1500);
});

/* ---------- 拍照上传 ---------- */
$('photo').addEventListener('change', (e) => {
  [...e.target.files].forEach(file => {
    const reader = new FileReader();
    reader.onload = () => {
      photos.push({ name: file.name, data: reader.result });
      $('photos').innerHTML = photos.map(p => `<img src="${p.data}" title="${esc(p.name)}" alt="${esc(p.name)}">`).join('');
    };
    reader.readAsDataURL(file);
  });
});

/* ---------- 扫码 / 设备编号识别 ---------- */
$('btn-qr').addEventListener('click', async () => {
  if (!('BarcodeDetector' in window)) {
    const code = prompt('当前浏览器不支持自动扫码，请手动输入设备编号：');
    if (code) $('device').value = code.trim();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
    const detector = new BarcodeDetector({ formats: ['qr_code', 'code_128'] });
    const video = document.createElement('video');
    video.srcObject = stream; await video.play();
    const scan = async () => {
      const codes = await detector.detect(video);
      if (codes.length) {
        $('device').value = codes[0].rawValue;
        stream.getTracks().forEach(t => t.stop());
        toast('已识别设备码：' + codes[0].rawValue);
      } else requestAnimationFrame(scan);
    };
    toast('请对准设备二维码/条码', 2500);
    scan();
  } catch (e) { toast('无法调用摄像头：' + e.message); }
});

/* ---------- 诊断 ---------- */
$('btn-diagnose').addEventListener('click', async () => {
  const query = $('query').value.trim();
  if (!query) return toast('请先描述故障现象');
  const device = $('device').value.trim();
  const fullQuery = device ? `设备编号 ${device}：${query}` : query;
  $('btn-diagnose').disabled = true;
  $('btn-diagnose').textContent = '诊断中…';
  $('hint').textContent = '正在执行：混合检索 → SCADA 校验 → 知识图谱推理 → 安全红线校验';
  try {
    const r = await api('/diagnose', { method: 'POST', body: { query: fullQuery } });
    lastDiagnosis = r;
    localStorage.setItem('last_diagnosis', JSON.stringify({ query: fullQuery, r, photos: photos.map(p => p.name), ts: Date.now() }));
    $('offline-banner').classList.add('hidden');
    renderDiagnosis(r);
  } catch (e) {
    const cache = localStorage.getItem('last_diagnosis');
    $('offline-banner').classList.remove('hidden');
    $('offline-banner').textContent = '网络异常，已展示本地缓存的最近一次诊断结果（离线降级模式）';
    if (cache) renderDiagnosis(JSON.parse(cache).r); else toast('诊断失败：' + e.message);
  } finally {
    $('btn-diagnose').disabled = false;
    $('btn-diagnose').textContent = '开始诊断';
    $('hint').textContent = '';
  }
});

function renderDiagnosis(r) {
  const d = r.diagnosis || {};
  const conf = Number(r.confidence ?? d?.故障诊断?.置信度 ?? 0);
  const confCls = conf >= 0.9 ? 'ok' : conf >= 0.75 ? 'warn' : 'danger';
  const steps = d?.维修方案?.维修步骤 || [];
  let html = `<div class="card">
    <h2>诊断结果 <span class="badge ${confCls}">置信度 ${(conf * 100).toFixed(0)}%</span>
      ${r.needs_human ? '<span class="badge danger">转人工审核</span>' : '<span class="badge ok">自动派工</span>'}
      <span class="badge ${(d?.故障诊断?.故障等级 === '高' || d?.故障诊断?.故障等级 === 'P0') ? 'danger' : 'warn'}">等级 ${esc(d?.故障诊断?.故障等级 || '-')}</span></h2>
    <div class="kv">`;
  const labels = { 故障诊断: '故障诊断', 应急处置: '应急处置', 根因分析: '根因分析', 备件清单: '备件清单', 预防建议: '预防建议', 维修方案: '维修方案' };
  for (const k of Object.keys(labels)) {
    if (d[k] === undefined) continue;
    let val = d[k];
    if (k === '维修方案' && val && typeof val === 'object') {
      html += `<div class="k">${labels[k]}</div><div>`;
      steps.forEach((s, i) => {
        const safety = /LOTO|断电|挂牌|验电|放电|接地/.test(String(s));
        html += `<div class="step ${safety ? 'safety' : ''}">${safety ? '<div class="safety-tag">安全红线 · 必做</div>' : ''}
          <b>步骤 ${i + 1}：</b>${esc(s)}</div>`;
      });
      if (val['预计工期']) html += `<div class="hint">预计工期：${esc(val['预计工期'])}｜工具：${fmt(val['工具需求'])}</div>`;
      html += `</div>`;
      continue;
    }
    html += `<div class="k">${labels[k]}</div><div>${fmt(val)}</div>`;
  }
  html += `</div>
    <div class="row" style="margin-top:14px">
      <button id="btn-create-wo" class="primary">一键生成工单</button>
      <span class="hint">全链路节点 ${r.trace_nodes ?? (r.trace || []).length} 个｜耗时 ${r.elapsed_ms ?? '-'} ms｜会话 ${esc(r.session_id || '-')}</span>
    </div>
    <details style="margin-top:12px"><summary class="hint">查看全链路 Trace</summary><pre>${esc(JSON.stringify(r.trace || [], null, 2))}</pre></details>
  </div>`;
  $('result').innerHTML = html;
  const btn = $('btn-create-wo');
  if (btn) btn.addEventListener('click', createWorkorder);
}

async function createWorkorder() {
  if (!lastDiagnosis) return;
  try {
    const wo = await api('/workorder', {
      method: 'POST',
      body: {
        query: lastDiagnosis.query,
        diagnosis: lastDiagnosis.diagnosis,
        needs_human: !!lastDiagnosis.needs_human,
        high_risk: !!lastDiagnosis.safety_check?.high_risk,
      },
    });
    lastWorkorder = wo;
    toast('工单已生成：' + wo.workorder_id);
    $('wo-id').value = wo.workorder_id;
    switchTab('workorder');
    renderWorkorder(wo);
  } catch (e) { toast('工单生成失败：' + e.message); }
}

/* ---------- 工单追踪 ---------- */
$('btn-wo').addEventListener('click', () => loadWorkorder($('wo-id').value.trim(), 'wo-detail'));
async function loadWorkorder(id, target) {
  if (!id) return toast('请输入工单 ID');
  try {
    const wo = await api('/workorder/' + encodeURIComponent(id));
    lastWorkorder = wo;
    renderWorkorder(wo, target);
  } catch (e) { toast('查询失败：' + e.message); }
}
function renderWorkorder(wo, target = 'wo-detail') {
  const role = $('role').value;
  const ST = { created: '待派工', dispatched: '已派工', accepted: '已接单', in_progress: '维修中', completed: '已完工', verified: '已验收', archived: '已归档', human_review: '待专家审核' };
  const nextMap = {
    created: ['已派工', 'dispatched'], dispatched: ['已接单', 'accepted'], accepted: ['维修中', 'in_progress'],
    in_progress: ['已完工', 'completed'], completed: ['已验收', 'verified'], verified: ['已归档', 'archived'],
    human_review: ['已派工', 'dispatched'],
  };
  const stKey = wo.status || 'created';
  const st = ST[stKey] || stKey;
  const next = nextMap[stKey];
  const canAdvance = !!next;
  let html = `<div class="card"><h2>工单 ${esc(wo.workorder_id || '-')} <span class="badge warn">${esc(st)}</span>
      ${wo.expert_review?.required ? '<span class="badge danger">需专家复核</span>' : ''}</h2>
    <div class="kv">
      <div class="k">故障描述</div><div>${esc(wo.fault_description || wo.query || '-')}</div>
      <div class="k">故障设备</div><div>${esc(wo.device || wo.fault_code || '-')}</div>
      <div class="k">诊断置信度</div><div>${wo.diagnosis_confidence ?? '-'}</div>
      <div class="k">派工对象</div><div>${esc(wo.engineer || '待派工')}</div>
      <div class="k">备件</div><div>${fmt(wo.spare_parts && wo.spare_parts.length ? wo.spare_parts : '暂无')}</div>
      <div class="k">预计工时</div><div>${wo.estimated_hours ?? '-'} 小时</div>
      <div class="k">安全 LOTO</div><div>${wo.safety_loto_enforced ? '<span class="badge ok">已强制置顶</span>' : '<span class="badge danger">未通过</span>'}</div>
      <div class="k">创建时间</div><div>${esc(wo.created_at || '-')}</div>
    </div>
    <div class="row" style="margin-top:14px">
      ${canAdvance ? `<button id="btn-advance" class="primary">推进到：${next[0]}</button>` : ''}
      <button id="btn-refresh" class="ghost">刷新状态</button>
    </div>
    <div class="section-title">状态时间线</div>
    ${(wo.timeline || []).map(t => `<div class="step"><b>${esc(ST[t.status] || t.status)}</b> · ${esc(t.at)} · ${esc(t.by)} ${t.note ? '· ' + esc(t.note) : ''}</div>`).join('') || '<p class="hint">暂无流转记录</p>'}
    <details style="margin-top:12px"><summary class="hint">工单 JSON</summary><pre>${esc(JSON.stringify(wo, null, 2))}</pre></details>
  </div>`;
  $(target).innerHTML = html;
  const ab = $('btn-advance');
  if (ab) ab.addEventListener('click', async () => {
    try {
      const out = await api(`/workorder/${encodeURIComponent(wo.workorder_id)}/advance`, {
        method: 'POST', body: { to_status: next[1], by: role, note: '多端应用操作' },
      });
      toast('状态已更新：' + (ST[out.status] || out.status));
      renderWorkorder(out, target);
    } catch (e) { toast('推进失败：' + e.message); }
  });
  $('btn-refresh').addEventListener('click', () => loadWorkorder(wo.workorder_id, target));
}

/* ---------- 备件查询 ---------- */
$('btn-spare').addEventListener('click', async () => {
  const pn = $('part-no').value.trim();
  if (!pn) return toast('请输入备件号');
  try {
    const d = await api('/spare/' + encodeURIComponent(pn));
    $('spare-detail').innerHTML = `<div class="card"><h2>备件 ${esc(d.part_no || pn)}</h2>
      <div class="kv">
        <div class="k">名称</div><div>${esc(d.name || '-')}</div>
        <div class="k">库区</div><div>${esc(d.warehouse || '-')}</div>
        <div class="k">可用库存</div><div><span class="badge ${(d.available ?? d.stock) > 0 ? 'ok' : 'danger'}">${d.available ?? d.stock ?? 0}</span></div>
        <div class="k">安全库存</div><div>${d.safety_stock ?? '-'}</div>
        <div class="k">数据来源</div><div>${esc(d.source || '-')}</div>
        <div class="k">备注</div><div>${esc(d.note || '-')}</div>
      </div></div>`;
  } catch (e) { toast('查询失败：' + e.message); }
});

/* ---------- 专家审核 ---------- */
$('btn-review').addEventListener('click', () => loadWorkorder($('review-id').value.trim(), 'review-detail'));

/* ---------- 初始化 ---------- */
(function init() {
  $('api-base').textContent = API;
  $('role').value = localStorage.getItem('role') || 'tech';
  $('site').value = localStorage.getItem('site') || '华东基地';
  applyRole(); setNet();

  /* 深链参数：?tab=页签 &q=故障描述 &part=备件号 &wo=工单号 &auto=1 自动诊断
   * 用于多端分享直达（如二维码扫码后直接打开某条工单）与验收截图 */
  const P = new URLSearchParams(location.search);
  if (P.get('tab')) switchTab(P.get('tab'));
  if (P.get('q')) $('query').value = P.get('q');
  if (P.get('part')) { $('part-no').value = P.get('part'); $('btn-spare').click(); }
  if (P.get('wo')) { $('wo-id').value = P.get('wo'); loadWorkorder(P.get('wo'), 'wo-detail'); }
  if (P.get('auto')) setTimeout(() => $('btn-diagnose').click(), 600);

  const cache = localStorage.getItem('last_diagnosis');
  if (cache) {
    try {
      const c = JSON.parse(cache);
      $('offline-banner').classList.remove('hidden');
      $('offline-banner').textContent = `已恢复本地缓存：${new Date(c.ts).toLocaleString()} 的诊断结果，可直接查看或重新提交`;
      renderDiagnosis(c.r);
    } catch (_) { /* 缓存损坏则忽略 */ }
  }
})();
