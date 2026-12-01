/* =====================================================================
 * components.js —— 通用 UI 组件与交互组件库
 * 作用：为各视图提供统一的卡片 / 步骤条 / 代码框 / 键值对 / 弹窗 / Toast
 * 设计：UI 为纯函数工具集；Toast / Modal 采用 class 封装（符合项目规范）
 * 依赖：icons.js（Icons）
 * ===================================================================== */

/* ---------- HTML 工具 ---------- */
const UI = (() => {
  const I = Icons.icon;

  /* HTML 转义，防止注入并保证代码框正确显示 */
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  /* 卡片包装：title 为标题 HTML（可含图标），body 为内容 HTML */
  function card(title, body, cls = '') {
    return `<div class="card ${cls}">${title ? `<div class="card__title">${title}</div>` : ''}${body}</div>`;
  }

  /* KPI 卡片：{label,value,unit,icon,color,trend,up,sub} */
  function kpi(k) {
    return `<div class="kpi">
      <div class="kpi__icon i-${k.color || 'blue'}">${I(k.icon || 'activity', 22)}</div>
      <div><div class="kpi__val">${k.value}${k.unit ? `<small>${k.unit}</small>` : ''}</div>
      <div class="kpi__label">${k.label}${k.sub ? ` <span style="color:var(--c-text-2)">${k.sub}</span>` : ''}</div></div>
      ${k.trend ? `<div class="kpi__trend ${k.up === false ? 'down' : 'up'}">${k.trend}</div>` : ''}
    </div>`;
  }

  /* 页头：{icon,title,sub,crumb,right} */
  function pageHead(o) {
    return `${o.crumb ? `<div class="crumb">${o.crumb}</div>` : ''}
    <div class="page-head">
      <div><div class="page-title">${o.icon ? `<span class="pt-icon">${I(o.icon, 20)}</span>` : ''}<span>${o.title}</span></div>
      ${o.sub ? `<div class="page-sub" style="margin-left:${o.icon ? '48px' : '0'}">${o.sub}</div>` : ''}</div>
      ${o.right ? `<div class="flex gap-12 items-center">${o.right}</div>` : ''}
    </div>`;
  }

  /* 横向步骤条：steps=[{label,sub,state?}]，或传 activeStep 推断状态 */
  function stepperH(steps, activeStep) {
    return `<div class="stepper">${steps.map((s, i) => {
      const state = s.state || (activeStep != null ? (i < activeStep ? 'done' : i === activeStep ? 'active' : 'todo') : 'todo');
      const sub = s.sub != null ? s.sub : (state === 'done' ? '已完成' : state === 'active' ? '进行中' : '待开始');
      return `<div class="step step--${state}"><div class="step__line"></div><div class="step__num"></div>
        <div class="step__label">${s.label}</div><div class="step__sub">${sub || '&nbsp;'}</div></div>`;
    }).join('')}</div>`;
  }

  /* 标签 */
  const tag = (text, type = 'blue') => `<span class="tag tag--${type}">${text}</span>`;

  /* 横幅提示：type = success / warn / danger / info */
  function banner(type, html, icon) {
    const ic = icon || { success: 'checkCircle', warn: 'alertTriangle', danger: 'alertCircle', info: 'info' }[type];
    return `<div class="banner banner--${type}">${I(ic, 18)}<div style="flex:1">${html}</div></div>`;
  }

  /* 键值对列表（智能识别结果）：items=[{label,value,icon,color}] */
  function kvList(items) {
    const colorMap = { blue: ['var(--c-primary-bg)', 'var(--c-primary)'], red: ['var(--c-danger-bg)', 'var(--c-danger)'], orange: ['var(--c-warning-bg)', '#d97706'], green: ['var(--c-success-bg)', 'var(--c-success)'], purple: ['#f3eeff', '#7c3aed'] };
    return items.map(it => {
      const [bg, fg] = colorMap[it.color] || colorMap.blue;
      return `<div class="kv"><div class="kv__icon" style="background:${bg};color:${fg}">${I(it.icon || 'tag', 14)}</div>
        <span class="kv__k">${it.label}：</span><span class="kv__v" style="color:${fg}">${it.value}</span></div>`;
    }).join('');
  }

  /* 结构化字段（key ....... value）：fields=[{k,v}] */
  function fieldRows(fields) {
    return fields.map(f => `<div class="flex items-center py-1" style="font-size:12.5px">
      <span style="color:var(--c-text-2);font-family:Consolas,monospace">${f.k}:</span>
      <span class="kv-dots"></span><span style="font-weight:600">${f.v}</span></div>`).join('');
  }

  /* JSON 语法高亮（单行） */
  function highlightLine(line) {
    let h = esc(line);
    h = h.replace(/"([^"]+)"(\s*:)?/g, (m, p1, p2) => p2 ? `<span class="tk-key">"${p1}"</span>${p2}` : `<span class="tk-str">"${p1}"</span>`);
    h = h.replace(/\b(true|false|null)\b/g, '<span class="tk-bool">$1</span>');
    h = h.replace(/:\s*(-?\d+\.?\d*)/g, ': <span class="tk-num">$1</span>');
    return h;
  }

  /* 代码框（带行号 + 复制按钮）：text 为多行字符串 */
  function codeBox(text, opts = {}) {
    const lines = String(text).split('\n');
    const body = lines.map((ln, i) => `<div class="code-line"><span class="ln">${i + 1}</span><span>${highlightLine(ln) || ' '}</span></div>`).join('');
    const raw = esc(text).replace(/"/g, '&quot;');
    return `<div class="code-box" style="${opts.style || ''}">
      ${opts.copy !== false ? `<button class="copy-btn" data-copy="${raw}">${I('copy', 12)} 复制</button>` : ''}
      <div style="${opts.copy !== false ? 'margin-top:22px' : ''}">${body}</div></div>`;
  }

  /* 空状态 */
  const empty = (text = '暂无数据', icon = 'folder') => `<div class="empty">${I(icon, 40)}<div>${text}</div></div>`;

  /* 时间线 */
  function timeline(items) {
    return `<div class="timeline">${items.map(p => `<div class="tl-item tl-item--${p.state || 'todo'}">
      <div class="tl-item__time">${p.time}</div><div class="tl-item__text">${p.text}</div></div>`).join('')}</div>`;
  }

  /* 分页器 */
  function pagination(total, current = 1, pages = 5) {
    let btns = `<button class="page-btn" data-action="toast" data-msg="已是第一页" data-type="info">${I('chevronLeft', 14)}</button>`;
    for (let i = 1; i <= pages; i++) btns += `<button class="page-btn ${i === current ? 'active' : ''}" data-action="toast" data-msg="切换到第 ${i} 页（演示）" data-type="info">${i}</button>`;
    btns += `<button class="page-btn" data-action="toast" data-msg="下一页（演示）" data-type="info">${I('chevronRight', 14)}</button>`;
    return `<div class="pagination">${btns}</div>`;
  }

  return { esc, card, kpi, pageHead, stepperH, tag, banner, kvList, fieldRows, codeBox, empty, timeline, pagination, highlightLine };
})();

/* ---------- Toast 轻提示（class 封装） ---------- */
class Toast {
  /* 获取/创建容器 */
  static wrap() {
    let w = document.querySelector('.toast-wrap');
    if (!w) { w = document.createElement('div'); w.className = 'toast-wrap'; document.body.appendChild(w); }
    return w;
  }
  /* 显示提示：msg 文本，type = success/info/warn/error，duration 毫秒 */
  static show(msg, type = 'info', duration = 2200) {
    const t = document.createElement('div');
    t.className = `toast toast--${type}`;
    const ic = { success: 'checkCircle', info: 'info', warn: 'alertTriangle', error: 'alertCircle' }[type] || 'info';
    t.innerHTML = `${Icons.icon(ic, 16)}<span>${msg}</span>`;
    this.wrap().appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .3s'; setTimeout(() => t.remove(), 300); }, duration);
  }
}

/* ---------- Modal 弹窗（class 封装） ---------- */
class Modal {
  /* 打开弹窗：{title, body, footer, size}，body/footer 为 HTML 字符串 */
  static open({ title, body, footer, size }) {
    this.close();
    const mask = document.createElement('div');
    mask.className = 'modal-mask'; mask.id = 'app-modal';
    mask.innerHTML = `<div class="modal ${size === 'lg' ? 'modal--lg' : ''}">
      <div class="modal__head"><span>${title}</span><button class="modal__close" data-close>${Icons.icon('x', 18)}</button></div>
      <div class="modal__body">${body}</div>
      ${footer ? `<div class="modal__foot">${footer}</div>` : ''}
    </div>`;
    mask.addEventListener('click', e => { if (e.target === mask || e.target.closest('[data-close]')) this.close(); });
    document.body.appendChild(mask);
  }
  /* 关闭弹窗 */
  static close() { const m = document.getElementById('app-modal'); if (m) m.remove(); }
}
