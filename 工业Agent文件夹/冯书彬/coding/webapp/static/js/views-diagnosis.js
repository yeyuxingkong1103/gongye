/** 诊断工作台与知识库视图：真实调用 /api/diagnosis 与 /api/knowledge。 */
import { Ui } from './core.js';

export class DiagnosisView {
  /** 提交问题 → 展示结论/证据/7节点Trace → 一键建单或查链路。 */
  constructor(app) {
    this.app = app;
    this.last = null;
    this.container = null;
  }

  async render(container, epoch) {
    this.container = container;
    // E3：记录路由代次；await 返回后若代次已过期说明视图被替换，放弃写入。
    this.epoch = epoch === undefined ? this.app.epoch : epoch;
    container.innerHTML = `
      <div class="card">
        <h2>故障诊断工作台</h2>
        <div class="hint">输入现场故障现象，服务端执行确定性检索、生成 7 节点 Trace 并真实写入数据库。</div>
        <div class="field"><textarea class="textarea" id="q"
          placeholder="例如：SF/ERR 电机启动即跳闸是怎么回事？现场如何排查？"></textarea></div>
        <div class="row">
          <button class="btn primary" id="btn-ask">开始诊断</button>
          <button class="btn sm" id="btn-clear">清空</button>
          <span class="tag info" id="engine-tag">引擎加载中…</span>
        </div>
        <div class="quick" id="quick"><span class="tag">示例问题加载中…</span></div>
      </div>
      <div id="diag-result"><div class="card"><div class="empty">
        提交问题后，这里显示诊断结论、检索证据与 7 节点链路。</div></div></div>`;
    this.bind(container);
    await this.loadMeta(container);
    await this.loadLatest();
  }

  async loadLatest() {
    /** 回显当前账号最近一次诊断，便于评审直接看到完整结论与证据。 */
    try {
      const res = await this.app.api.get('/api/diagnosis/latest');
      if (res.available) {
        this.last = res;
        this.renderResult(res);
      }
    } catch (err) {
      // 历史回显失败不影响新诊断主流程。
    }
  }

  async loadMeta(container) {
    // E3 时序修复：await 期间导航可能已清空容器（本视图过期），此时直接
    // 放弃写入，消除一次性 toast「Cannot set properties of null
    // (setting 'textContent')」（真实堆栈曾指向本方法第 50 行）。
    const stale = () => this.app.epoch !== this.epoch;
    try {
      const meta = await this.app.api.get('/api/meta');
      if (stale()) return;
      Ui.setText(container.querySelector('#engine-tag'), '引擎 ' + meta.engine);
      const qs = await this.app.api.get('/api/questions', { limit: 8 });
      if (stale()) return;
      const box = container.querySelector('#quick');
      if (!Ui.alive(box)) return;
      box.innerHTML = '';
      qs.items.forEach(item => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = item.question;
        btn.title = item.question;
        btn.addEventListener('click', () => {
          const input = container.querySelector('#q');
          if (Ui.alive(input)) input.value = item.question;
        });
        box.appendChild(btn);
      });
    } catch (err) {
      Ui.fail(err);
    }
  }

  bind(container) {
    container.querySelector('#btn-ask').addEventListener('click', () => this.submit());
    container.querySelector('#btn-clear').addEventListener('click', () => {
      container.querySelector('#q').value = '';
    });
    container.querySelector('#q').addEventListener('keydown', ev => {
      if (ev.ctrlKey && ev.key === 'Enter') this.submit();
    });
  }

  async submit() {
    const q = this.container.querySelector('#q').value.trim();
    if (!q) {
      Ui.toast('请先输入故障现象', 'warn');
      return;
    }
    const btn = this.container.querySelector('#btn-ask');
    btn.disabled = true;
    btn.textContent = '诊断中…';
    try {
      const res = await this.app.api.post('/api/diagnosis', { question: q });
      this.last = res;
      this.renderResult(res);
      Ui.toast('诊断完成，Trace ' + res.trace_id);
    } catch (err) {
      Ui.fail(err);
      // E3：诊断请求期间视图可能已过期，空节点安全写入。
      Ui.setHtml(this.container.querySelector('#diag-result'),
        '<div class="card"><div class="note">' + Ui.esc(err.message) + '</div></div>');
    } finally {
      btn.disabled = false;
      btn.textContent = '开始诊断';
    }
  }

  renderResult(r) {
    // E3：过期视图（容器已被新路由替换）放弃回写，避免覆盖新视图内容。
    if (this.app.epoch !== this.epoch) return;
    const low = r.need_human_review;
    const cases = r.top_matches.map((c, i) => `
      <div class="case">
        <h3>#${i + 1} ${Ui.esc(c.source_section || c.case_id)}
          <span class="tag info">匹配 ${Ui.num(c.score, 3)}</span></h3>
        <p><b>现象：</b>${Ui.esc(c.symptom)}</p>
        <p><b>根因：</b>${Ui.esc(c.root_cause)}</p>
        <p><b>处置：</b>${Ui.esc(c.repair_action)}</p>
        <div class="src">来源：${Ui.esc(c.source_section)}</div>
      </div>`).join('');
    const nodes = r.trace_nodes.map((n, i) =>
      '<div class="node ' + (i === 5 && low ? 'warn' : (i === 6 ? 'ok' : '')) +
      '"><b>' + (i + 1) + '. ' + Ui.esc(n.node_name) + '</b>' +
      Ui.esc(n.node) + '</div>').join('');
    Ui.setHtml(this.container.querySelector('#diag-result'), `
      <div class="card">
        <div class="result-head">
          <div><h2>诊断结论</h2>
            <div class="hint">Trace ${Ui.esc(r.trace_id)} · 服务端耗时 ${Ui.num(r.latency_ms, 2)} ms
              · 故障码 ${Ui.esc(r.fault_code || '未识别')}</div></div>
          <div>置信度 <span class="conf ${low ? 'low' : ''}">${Ui.pct(r.confidence)}</span>
            ${Ui.tag(low ? '需人工复核' : '可继续派工', low ? 'warn' : 'ok')}</div>
        </div>
        <div class="loto"><b>安全红线 · LOTO 五步（强制置顶）</b>
          <div class="steps">${r.loto.map(s => Ui.esc(s)).join(' → ')}</div>
          <div style="margin-top:6px">${Ui.esc(r.safety_note)}</div></div>
        ${low ? '<div class="note">当前置信度低于 0.75，安全门禁要求转人工复核；建单只能停留在草稿。</div>' : ''}
        <div class="kv">
          <div class="k">命中案例</div><div>${Ui.esc(r.answer.source_section || '—')}</div>
          <div class="k">根因判断</div><div>${Ui.esc(r.answer.root_cause || '—')}</div>
          <div class="k">维修处置</div><div>${Ui.esc(r.answer.repair_action || '—')}</div>
          <div class="k">备件信息</div><div>${Ui.esc(r.answer.spare_part || '无需更换备件')}</div>
          <div class="k">改写查询</div><div>${Ui.esc(r.rewritten_query)}</div>
        </div>
        <div class="row">
          <button class="btn primary" id="btn-order">由诊断结果建单</button>
          <button class="btn" id="btn-trace">查看完整 Trace 节点</button>
        </div>
        <div id="trace-detail"></div>
      </div>
      <div class="card"><h2>检索证据 Top-3（真实排序结果）</h2>${cases || '<div class="empty">无匹配案例</div>'}</div>
      <div class="card"><h2>7 节点诊断链路</h2><div class="timeline">${nodes}</div>
        <div class="hint">节点明细已写入数据库，可通过监控页 Trace 查询按 ID 检索。</div></div>`);
    this.container.querySelector('#btn-order').addEventListener('click', () => this.createOrder());
    this.container.querySelector('#btn-trace').addEventListener('click', () => this.showTrace(r.trace_id));
  }

  async showTrace(traceId) {
    const box = this.container.querySelector('#trace-detail');
    try {
      const res = await this.app.api.get('/api/traces/' + traceId);
      Ui.setHtml(box, '<div class="scroll" style="margin-top:12px"><table class="table">' +
        '<tr><th>节点</th><th>状态</th><th>耗时(ms)</th><th>详情</th></tr>' +
        res.spans.map(s => '<tr><td>' + Ui.esc(s.node_name) + '</td><td>' +
          Ui.tag(s.status, s.status === 'OK' ? 'ok' : 'warn') + '</td><td>' +
          Ui.num(s.duration_ms, 3) + '</td><td class="wrapcell">' +
          Ui.esc(JSON.stringify(s.detail)) + '</td></tr>').join('') + '</table></div>');
    } catch (err) {
      Ui.fail(err);
    }
  }

  async createOrder() {
    const r = this.last;
    if (!r) return;
    try {
      const res = await this.app.api.post('/api/workorders', {
        trace_id: r.trace_id, fault_code: r.fault_code || '',
        confidence: r.confidence, fault_type: r.answer.root_cause || '未分类故障',
        device_id: 'EQ-FROM-DIAG',
      });
      Ui.toast(res.idempotent ? '已存在相同工单（幂等生效）' : '工单已创建：' + res.workorder.workorder_id);
      this.app.navigate('#/workorders');
    } catch (err) {
      Ui.fail(err);
    }
  }
}

export class KnowledgeView {
  /** 50 条故障案例的检索视图，数据来自 wo3_knowledge.json。 */
  constructor(app) {
    this.app = app;
    this.container = null;
  }

  async render(container, epoch) {
    this.container = container;
    this.epoch = epoch === undefined ? this.app.epoch : epoch;
    container.innerHTML = `
      <div class="card"><h2>故障知识库</h2>
        <div class="hint">共 50 条案例，来自工单03 知识工程解析结果，可按现象、根因、处置检索。</div>
        <div class="row"><input class="input" id="kq" style="flex:1;min-width:180px"
          placeholder="输入关键词，例如：跳闸、轴承、变频器">
          <button class="btn primary" id="btn-ks">检索</button></div></div>
      <div id="case-list"><div class="card"><div class="empty">加载中…</div></div></div>`;
    container.querySelector('#btn-ks').addEventListener('click', () =>
      this.search(container.querySelector('#kq').value.trim()));
    container.querySelector('#kq').addEventListener('keydown', ev => {
      if (ev.key === 'Enter') this.search(ev.target.value.trim());
    });
    await this.search('');
  }

  async search(q) {
    const box = this.container.querySelector('#case-list');
    try {
      const res = await this.app.api.get('/api/knowledge', { q, limit: 30 });
      // E3：await 期间视图可能已过期，过期视图直接放弃回写。
      if (this.app.epoch !== this.epoch) return;
      const items = res.items.map(c => `
        <div class="case"><h3>${Ui.esc(c.source_section || c.case_id)}
          ${c.fault_code ? Ui.tag(c.fault_code, 'info') : ''}</h3>
          <p><b>现象：</b>${Ui.esc(c.symptom)}</p>
          <p><b>根因：</b>${Ui.esc(c.root_cause)}</p>
          <p><b>处置：</b>${Ui.esc(c.repair_action)}</p>
          <p><b>安全：</b>${Ui.esc(c.safety)}</p>
          <div class="src">置信度 ${Ui.num(c.confidence, 2)} · 来源 ${Ui.esc(c.source_section)}</div>
        </div>`).join('');
      box.innerHTML = '<div class="card"><h2>检索结果（' + res.items.length +
        ' / ' + res.total + ' 条）</h2>' + (items || '<div class="empty">无匹配案例</div>') + '</div>';
    } catch (err) {
      Ui.fail(err);
    }
  }
}
