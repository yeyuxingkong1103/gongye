/** 监控看板与关于页：实时 SQL 聚合、Trace 查询、历史基线与诚实声明。 */
import { Ui } from './core.js';

export class MonitorView {
  /** 所有「实时」数字来自 request_logs 等业务表；历史基线单独标注非实时。 */
  constructor(app) {
    this.app = app;
    this.container = null;
  }

  async render(container, epoch) {
    this.container = container;
    // E3：记录路由代次；load() 在 await 返回后校验，过期视图放弃回写。
    this.epoch = epoch === undefined ? this.app.epoch : epoch;
    container.innerHTML = `
      <div class="row" style="margin-bottom:12px">
        <button class="btn primary" id="btn-mrefresh">刷新实时数据</button>
        <span class="tag">提交一次诊断后，本页数字会真实变化</span>
      </div>
      <div id="mon-body"><div class="card"><div class="empty">加载中…</div></div></div>
      <div class="card"><h2>Trace 链路查询</h2>
        <div class="hint">输入诊断结果返回的 trace_id，查询真实落库的 7 节点明细。</div>
        <div class="row"><input class="input" id="trace-q" style="flex:1;min-width:180px"
          placeholder="例如：a1b2c3d4"><button class="btn primary" id="btn-trace-q">查询</button></div>
        <div id="trace-q-result"></div></div>`;
    container.querySelector('#btn-mrefresh').addEventListener('click', () => this.load());
    container.querySelector('#btn-trace-q').addEventListener('click', () => this.queryTrace());
    await this.load();
  }

  async load() {
    const box = this.container.querySelector('#mon-body');
    try {
      const r = await this.app.api.get('/api/monitor/summary');
      // E3：await 期间视图可能已被新路由替换，过期视图直接放弃写入。
      if (this.app.epoch !== this.epoch) return;
      const l = r.live;
      const c = r.counts;
      const recent = l.recent.map(x => `<tr>
        <td>${Ui.time(x.created_at)}</td><td>${Ui.esc(x.endpoint)}</td>
        <td>${x.http_status}</td><td>${Ui.num(x.latency_ms, 2)}</td>
        <td>${x.alert ? Ui.tag(x.alert, 'warn') : Ui.tag('正常', 'ok')}</td></tr>`).join('');
      const codes = l.top_fault_codes.map(x =>
        Ui.tag(x.fault_code + ' × ' + x.n, 'info')).join(' ') || '<span class="tag">暂无</span>';
      const statuses = l.workorder_by_status.map(x =>
        Ui.tag(x.status + ' × ' + x.n, 'info')).join(' ') || '<span class="tag">暂无</span>';
      const base = r.baseline;
      let baseHtml = '<div class="empty">历史基线不可用</div>';
      if (base.available) {
        const groups = Object.keys(base.metrics || {}).map(g => {
          const items = Object.keys(base.metrics[g] || {}).map(k =>
            '<div class="kv" style="margin:0"><div class="k">' + Ui.esc(k.split('.').pop()) +
            '</div><div>' + Ui.num(base.metrics[g][k], 4) + '</div></div>').join('');
          return '<div style="flex:1;min-width:180px"><b>' + Ui.esc(g) + '</b>' + items + '</div>';
        }).join('');
        baseHtml = '<div class="row" style="align-items:flex-start">' + groups + '</div>' +
          '<div class="hint">' + Ui.esc(base.source) + ' · ' + Ui.esc(base.flag) + '</div>';
      }
      Ui.setHtml(box, `
        <div class="grid g4">
          <div class="metric"><div class="k">实时请求数</div><div class="v">${l.requests}</div>
            <div class="t">当前数据库累计</div></div>
          <div class="metric"><div class="k">成功率</div><div class="v">${Ui.pct(l.success_rate)}</div>
            <div class="t">HTTP 2xx/3xx 占比</div></div>
          <div class="metric"><div class="k">平均耗时</div><div class="v">${Ui.num(l.avg_latency_ms, 2)}</div>
            <div class="t">毫秒 · 服务端实测</div></div>
          <div class="metric"><div class="k">告警数</div><div class="v">${l.alerts}</div>
            <div class="t">${Ui.esc(l.alert_types.join('/') || '无')}</div></div>
        </div>
        <div class="card" style="margin-top:14px"><h2>数据规模（真实库表计数）</h2>
          <div class="grid g3">
            <div class="metric"><div class="k">知识案例</div><div class="v">${c.knowledge}</div></div>
            <div class="metric"><div class="k">Golden 问题</div><div class="v">${c.questions}</div></div>
            <div class="metric"><div class="k">Badcase</div><div class="v">${c.badcases}</div></div>
            <div class="metric"><div class="k">Trace / 节点</div><div class="v">${c.traces} / ${c.spans}</div></div>
            <div class="metric"><div class="k">工单</div><div class="v">${c.workorders}</div></div>
            <div class="metric"><div class="k">引擎</div><div class="v" style="font-size:13px">${Ui.esc(r.engine)}</div></div>
          </div></div>
        <div class="grid g2">
          <div class="card"><h2>最近请求日志</h2><div class="scroll"><table class="table">
            <tr><th>时间</th><th>接口</th><th>状态</th><th>耗时(ms)</th><th>告警</th></tr>
            ${recent || '<tr><td colspan="5">暂无请求，去诊断工作台提交一条</td></tr>'}
            </table></div></div>
          <div class="card"><h2>分布</h2>
            <p style="font-size:12px;color:var(--muted);margin-bottom:6px">Top 故障码</p>
            <div class="row">${codes}</div>
            <p style="font-size:12px;color:var(--muted);margin:14px 0 6px">工单状态</p>
            <div class="row">${statuses}</div>
            <div class="note">以上为实时数据；下方历史基线来自工单05 评测结果文件，两者口径不同，不可混用。</div>
          </div>
        </div>
        <div class="card"><h2>历史基线（工单05 代理评测 · 非实时）</h2>${baseHtml}</div>`);
    } catch (err) {
      Ui.fail(err);
    }
  }

  async queryTrace() {
    const id = this.container.querySelector('#trace-q').value.trim();
    const box = this.container.querySelector('#trace-q-result');
    if (!id) {
      Ui.toast('请输入 trace_id', 'warn');
      return;
    }
    try {
      const res = await this.app.api.get('/api/traces/' + encodeURIComponent(id));
      // E3：box 在 await 前取引用，期间可能已被移除，安全写入。
      Ui.setHtml(box, '<div class="scroll" style="margin-top:12px"><table class="table">' +
        '<tr><th>节点</th><th>状态</th><th>耗时(ms)</th><th>详情</th></tr>' +
        res.spans.map(s => '<tr><td>' + Ui.esc(s.node_name) + '</td><td>' +
          Ui.tag(s.status, s.status === 'OK' ? 'ok' : 'warn') + '</td><td>' +
          Ui.num(s.duration_ms, 3) + '</td><td class="wrapcell">' +
          Ui.esc(JSON.stringify(s.detail)) + '</td></tr>').join('') +
        '</table></div><div class="ok-box">Trace ' + Ui.esc(res.trace.trace_id) +
        ' · 状态 ' + Ui.esc(res.trace.status) + ' · 置信度 ' + Ui.num(res.trace.confidence, 4) +
        '</div>');
    } catch (err) {
      Ui.fail(err);
      Ui.setHtml(box, '<div class="note">' + Ui.esc(err.message) + '</div>');
    }
  }
}

export class AboutView {
  /** 架构说明与诚实边界，避免把代理实现误读为生产 AI 系统。 */
  constructor(app) {
    this.app = app;
  }

  async render(container, epoch) {
    this.epoch = epoch === undefined ? this.app.epoch : epoch;
    let meta = {};
    let health = {};
    try {
      meta = await this.app.api.get('/api/meta');
      health = await this.app.api.get('/api/health');
    } catch (err) {
      Ui.fail(err);
    }
    // E3：两次 await 期间视图可能已被替换，过期视图放弃整体重绘。
    if (this.app.epoch !== this.epoch) return;
    const apis = [
      ['GET', '/api/health', '健康检查'], ['POST', '/api/auth/register', '注册'],
      ['POST', '/api/auth/login', '登录'], ['GET', '/api/auth/me', '当前身份'],
      ['POST', '/api/diagnosis', '诊断 + 7 节点 Trace'],
      ['GET', '/api/traces/:id', '链路查询'], ['GET/POST', '/api/workorders', '工单列表 / 建单'],
      ['PATCH', '/api/workorders/:id/status', '状态流转'],
      ['GET', '/api/monitor/summary', '实时看板聚合'],
      ['GET', '/api/knowledge', '知识库检索'], ['GET', '/api/badcases', 'Badcase 台账'],
    ];
    container.innerHTML = `
      <div class="card"><h2>关于本应用</h2>
        <div class="kv">
          <div class="k">名称</div><div>${Ui.esc(meta.name || '—')}</div>
          <div class="k">版本</div><div>${Ui.esc(meta.version || '—')}</div>
          <div class="k">诊断引擎</div><div>${Ui.esc(health.engine || meta.engine || '—')}</div>
          <div class="k">存储</div><div>${Ui.esc(health.storage || 'SQLITE_FILE')}（真实持久化）</div>
          <div class="k">服务端口</div><div>${Ui.esc(health.port || '由 PORT 注入')}</div>
        </div>
        <div class="ok-box">这是真实运行的前后端应用：真实 HTTP API、真实 SQLite 持久化、
          真实账号会话、真实工单状态机与实时 SQL 聚合，且已发布为可分享的在线链接。</div>
        <div class="note"><b>诚实边界：</b>诊断推理为确定性本地规则代理，
          未接真实 LLM / GPU / vLLM / Qwen / Milvus / bge / Ragas / SCADA / ERP / EAM；
          工单05 的评测指标为历史代理基线，非本应用实时推理结果。
          业务案例与台账数据来自项目 test/data 下已落盘的真实结果文件。</div></div>
      <div class="card"><h2>REST API 清单</h2><div class="scroll"><table class="table">
        <tr><th>方法</th><th>路径</th><th>说明</th></tr>
        ${apis.map(a => '<tr><td>' + Ui.tag(a[0], 'info') + '</td><td>' +
          Ui.esc(a[1]) + '</td><td>' + Ui.esc(a[2]) + '</td></tr>').join('')}
        </table></div></div>
      <div class="card"><h2>工程规范</h2>
        <div class="hint">后端 Python 标准库 + class 封装，前端原生 ES Modules + class 封装；
          单模块 ≤300 行、关键逻辑带注释；五阶段目录归位；部署脚本 bash 幂等带日志。</div></div>`;
  }
}
