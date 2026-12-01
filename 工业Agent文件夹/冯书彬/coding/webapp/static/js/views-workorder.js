/** 工单管理与 Badcase 台账视图：真实调用 /api/workorders 与 /api/badcases。 */
import { Ui } from './core.js';

const STATUS_TAG = {
  draft: 'warn', dispatched: 'info', in_progress: 'info', closed: 'ok',
};
const STATUS_TEXT = {
  draft: '草稿', dispatched: '已派工', in_progress: '处理中', closed: '已闭环',
};

export class WorkOrderView {
  /** 列表、状态机流转；所有操作写库，刷新页面后仍然存在。 */
  constructor(app) {
    this.app = app;
    this.container = null;
    this.allowed = {};
  }

  async render(container, epoch) {
    this.container = container;
    // E3：记录路由代次；load() 在 await 返回后校验，过期视图放弃回写。
    this.epoch = epoch === undefined ? this.app.epoch : epoch;
    container.innerHTML = `
      <div class="card"><h2>工单管理</h2>
        <div class="hint">由诊断结果一键建单；状态机：草稿 → 已派工 → 处理中 → 已闭环。
          重复提交同一诊断会命中幂等键，不产生重复工单。</div>
        <div class="row"><button class="btn primary" id="btn-refresh">刷新列表</button>
          <button class="btn" id="btn-go-diag">去诊断工作台建单</button></div></div>
      <div id="wo-list"><div class="card"><div class="empty">加载中…</div></div></div>`;
    container.querySelector('#btn-refresh').addEventListener('click', () => this.load());
    container.querySelector('#btn-go-diag').addEventListener('click', () =>
      this.app.navigate('#/diagnosis'));
    await this.load();
  }

  async load() {
    const box = this.container.querySelector('#wo-list');
    try {
      const res = await this.app.api.get('/api/workorders');
      // E3：await 期间视图可能已被新路由替换，过期视图直接放弃写入。
      if (this.app.epoch !== this.epoch) return;
      this.allowed = res.allowed || {};
      const rows = res.items.map(o => {
        const next = (this.allowed[o.status] || []).map(s =>
          '<button class="btn sm" data-wid="' + Ui.esc(o.workorder_id) +
          '" data-status="' + s + '">→ ' + (STATUS_TEXT[s] || s) + '</button>').join(' ');
        return `<tr>
          <td class="wrapcell">${Ui.esc(o.workorder_id)}</td>
          <td>${Ui.tag(o.status_label || STATUS_TEXT[o.status] || o.status,
            STATUS_TAG[o.status] || '')}</td>
          <td>${Ui.esc(o.fault_code || '—')}</td>
          <td class="wrapcell">${Ui.esc(o.fault_type)}</td>
          <td>${Ui.num(o.confidence, 3)}</td>
          <td>${Ui.esc(o.device_id || '—')}</td>
          <td>${Ui.time(o.created_at)}</td>
          <td>${next || '<span class="tag">终态</span>'}</td></tr>`;
      }).join('');
      Ui.setHtml(box, '<div class="card"><h2>我的工单（' + res.total + ' 张）</h2>' +
        (res.total ? '<div class="scroll"><table class="table">' +
          '<tr><th>工单号</th><th>状态</th><th>故障码</th><th>故障类型</th>' +
          '<th>置信度</th><th>设备</th><th>创建时间</th><th>流转</th></tr>' +
          rows + '</table></div>' : '<div class="empty">暂无工单，请先在诊断工作台提交问题并建单。</div>') +
        '</div>');
      box.querySelectorAll('button[data-wid]').forEach(btn =>
        btn.addEventListener('click', () =>
          this.changeStatus(btn.dataset.wid, btn.dataset.status)));
    } catch (err) {
      Ui.fail(err);
    }
  }

  async changeStatus(wid, status) {
    try {
      const res = await this.app.api.patch('/api/workorders/' + wid + '/status', { status });
      Ui.toast('已流转为「' + (res.workorder.status_label || status) + '」');
      await this.load();
    } catch (err) {
      Ui.fail(err);
    }
  }
}

export class BadcaseView {
  /** Badcase 台账（七类 × 四级）与分布，数据来自工单05 真实结果文件。 */
  constructor(app) {
    this.app = app;
    this.container = null;
  }

  async render(container, epoch) {
    this.container = container;
    this.epoch = epoch === undefined ? this.app.epoch : epoch;
    container.innerHTML = `
      <div class="card"><h2>Badcase 治理台账</h2>
        <div class="hint">35 条记录来自工单05 真实治理结果，支持按错误类型筛选。</div>
        <div class="row" id="bc-chips"></div></div>
      <div id="bc-list"><div class="card"><div class="empty">加载中…</div></div></div>`;
    await this.load('');
  }

  async load(errorType) {
    const chips = this.container.querySelector('#bc-chips');
    const box = this.container.querySelector('#bc-list');
    try {
      const res = await this.app.api.get('/api/badcases',
        errorType ? { error_type: errorType } : {});
      // E3：await 期间视图可能已过期，过期视图放弃回写。
      if (this.app.epoch !== this.epoch) return;
      Ui.setHtml(chips, '<button class="btn sm" data-et="">全部（' + res.total + '）</button>' +
        res.distribution.map(d =>
          '<button class="btn sm" data-et="' + Ui.esc(d.error_type) + '">' +
          Ui.esc(d.error_type) + '（' + d.n + '）</button>').join(''));
      chips.querySelectorAll('button[data-et]').forEach(btn =>
        btn.addEventListener('click', () => this.load(btn.dataset.et)));
      const rows = res.items.map(b => `<tr>
        <td>${Ui.esc(b.badcase_id)}</td>
        <td>${Ui.tag(b.error_type || '—', 'info')}</td>
        <td>${Ui.tag(b.severity || '—', b.severity === 'P0' ? 'p0' : 'warn')}</td>
        <td>${Ui.esc(b.stage || '—')}</td>
        <td class="wrapcell">${Ui.esc(b.question)}</td>
        <td class="wrapcell">${Ui.esc(b.remedy)}</td>
        <td>${Ui.esc(b.status)}</td></tr>`).join('');
      Ui.setHtml(box, '<div class="card"><h2>记录（' + res.items.length + ' 条）</h2>' +
        '<div class="scroll"><table class="table">' +
        '<tr><th>编号</th><th>类型</th><th>等级</th><th>阶段</th>' +
        '<th>问题</th><th>治理措施</th><th>状态</th></tr>' +
        (rows || '<tr><td colspan="7">无记录</td></tr>') + '</table></div></div>');
    } catch (err) {
      Ui.fail(err);
    }
  }
}
