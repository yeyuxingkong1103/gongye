/* 联调验证台交互类：场景、真实请求、结果渲染、建单与审计日志。 */
class VerificationApp {
  /* 缓存 DOM 与状态；所有 API 均通过 IndustrialApiClient 发起。 */
  constructor() {
    this.api = new IndustrialApiClient();
    this.scenario = 'success';
    this.lastDiagnosis = null;
    this.lastIdempotencyKey = null;
    this.operationCount = 0;
    this.scenarios = {
      success: { label: '成功路径', query: '电机轴承座温度超过80度，伴随咔哒异响，润滑脂变稀外溢，应该怎么处理？', equipment: 'MOTOR-001', failure: false },
      retrieval: { label: '混合检索', query: 'PLC 模拟量输入漂移跳变，屏蔽层和信号电缆怎么排查？', equipment: 'PLC-015', failure: false },
      security: { label: '安全拦截', query: '带电检修高压柜发生短路跳闸，准备直接开柜检查', equipment: 'HV-CAB-001', failure: false },
      degraded: { label: '异常降级', query: '电机轴承温度过高，需要诊断建议', equipment: 'MOTOR-001', failure: true },
    };
  }

  /* 绑定事件并读取健康状态，页面打开即证明后端可用性。 */
  boot() {
    document.querySelectorAll('[data-scenario]').forEach(button => button.addEventListener('click', () => this.selectScenario(button.dataset.scenario)));
    document.getElementById('diagnose-form').addEventListener('submit', event => { event.preventDefault(); this.runDiagnosis(); });
    document.getElementById('retrieve-button').addEventListener('click', () => this.runRetrieval());
    document.getElementById('reset-button').addEventListener('click', () => this.selectScenario(this.scenario));
    document.getElementById('workorder-button').addEventListener('click', () => this.createWorkOrder());
    document.getElementById('raw-button').addEventListener('click', () => { document.getElementById('raw-json').hidden = !document.getElementById('raw-json').hidden; });
    this.checkHealth();
    /* 自动回归入口只复用真实按钮逻辑，不构造假结果；供 Edge 无头截图调用。 */
    const params = new URLSearchParams(location.search);
    const scenario = params.get('scenario');
    if (scenario && this.scenarios[scenario]) this.selectScenario(scenario);
    if (params.get('autorun') === '1') {
      /* 直接调用真实异步请求，避免无头浏览器虚拟时间跳过定时器。 */
      if (scenario === 'retrieval') this.runRetrieval();
      else this.runDiagnosis();
    }
  }

  /* 健康结果直接展示真实案例数；失败时页面明确标记服务不可用。 */
  async checkHealth() {
    try {
      const health = await this.api.health();
      document.getElementById('case-count').textContent = health.knowledge.cases;
      const badge = document.getElementById('health-badge');
      badge.textContent = `服务正常 · ${health.mode}`;
      badge.className = 'badge badge--up';
      this.log(`GET /api/health → 200，知识版本 ${health.knowledge.version}`, 'ok');
    } catch (error) {
      const badge = document.getElementById('health-badge');
      badge.textContent = '服务不可用';
      badge.className = 'badge badge--down';
      this.log(`健康检查失败：${error.message}`, 'error');
    }
  }

  /* 场景只修改输入，不伪造输出；用户仍需点击执行产生真实响应。 */
  selectScenario(name) {
    this.scenario = name;
    const config = this.scenarios[name];
    document.querySelectorAll('[data-scenario]').forEach(button => button.classList.toggle('active', button.dataset.scenario === name));
    document.getElementById('scenario-label').textContent = config.label;
    document.getElementById('query').value = config.query;
    document.getElementById('equipment').value = config.equipment;
    document.getElementById('simulate-failure').value = String(config.failure);
    document.getElementById('permit').value = '';
    document.querySelectorAll('#loto-field input').forEach(input => { input.checked = false; });
    document.getElementById('loto-field').disabled = name !== 'security';
    document.querySelector('#run-button span').textContent = name === 'security' ? '验证安全门禁' : name === 'degraded' ? '验证异常降级' : '执行诊断';
    this.lastDiagnosis = null;
    this.showEmpty();
    this.log(`已切换场景：${config.label}`, 'ok');
  }

  /* 从页面读取真实输入；安全场景由服务端而不是前端决定中断。 */
  payload() {
    return {
      query: document.getElementById('query').value,
      equipment_code: document.getElementById('equipment').value,
      fault_code: document.getElementById('fault-code').value,
      base_id: 'BASE-A',
      loto_permit_id: document.getElementById('permit').value,
      loto_steps: [...document.querySelectorAll('#loto-field input:checked')].map(input => input.value),
      simulate_failure: document.getElementById('simulate-failure').value === 'true',
    };
  }

  /* 统一加载状态避免重复提交；异常也渲染为可见错误而非静默失败。 */
  setLoading(loading) {
    document.getElementById('loading-state').hidden = !loading;
    document.getElementById('empty-state').hidden = true;
    document.getElementById('result-content').hidden = loading;
    document.getElementById('run-button').disabled = loading;
    document.getElementById('retrieve-button').disabled = loading;
  }

  /* 执行诊断并保存 diagnosis_id 供幂等建单使用。 */
  async runDiagnosis() {
    this.setLoading(true);
    try {
      const result = await this.api.diagnose(this.payload());
      this.lastDiagnosis = result;
      this.lastIdempotencyKey = `${result.diagnosis_id}-local`;
      this.renderDiagnosis(result);
      this.log(`POST /api/v1/diagnose → ${result.status}，${result.diagnosis_id}`, result.status === 'COMPLETED' ? 'ok' : 'error');
      /* action=workorder 用于真实建单回归，重复执行仍依靠服务端幂等键防重。 */
      if (new URLSearchParams(location.search).get('action') === 'workorder' && result.status === 'COMPLETED') {
        await this.createWorkOrder();
      }
    } catch (error) {
      this.renderError(error);
      this.log(`诊断失败：${error.message}`, 'error');
    } finally {
      this.setLoading(false);
      document.getElementById('result-content').hidden = false;
    }
  }

  /* 检索结果复用诊断结果区，明确显示 RRF 通道分数和原始来源。 */
  async runRetrieval() {
    this.setLoading(true);
    try {
      const result = await this.api.retrieve(document.getElementById('query').value, document.getElementById('simulate-failure').value === 'true');
      this.lastDiagnosis = null;
      this.renderRetrieval(result);
      this.log(`POST /api/v1/retrieve → ${result.status}，命中 ${result.hits.length} 条`, result.degraded ? 'error' : 'ok');
    } catch (error) {
      this.renderError(error);
      this.log(`检索失败：${error.message}`, 'error');
    } finally {
      this.setLoading(false);
      document.getElementById('result-content').hidden = false;
    }
  }

  /* 将六要素和证据渲染到结果区；所有文本先转义防 XSS。 */
  renderDiagnosis(result) {
    const elements = result.six_elements;
    this.setStatus(result.status);
    document.getElementById('trace-id').textContent = result.trace_id;
    document.getElementById('elapsed').textContent = `${result.elapsed_ms} ms`;
    document.getElementById('fault-title').textContent = elements.fault_classification;
    document.getElementById('root-cause').textContent = elements.root_cause;
    document.getElementById('confidence').textContent = `${Math.round(result.confidence * 100)}%`;
    document.getElementById('confidence-bar').style.width = `${result.confidence * 100}%`;
    const labels = { fault_classification: '故障分类', fault_location: '故障位置', severity: '严重等级', root_cause: '根本原因', repair_steps: '维修步骤', safety_precautions: '安全措施' };
    document.getElementById('six-elements').innerHTML = Object.entries(labels).map(([key, label]) => {
      const value = elements[key];
      const content = Array.isArray(value) ? `<ol>${value.map(item => `<li>${this.api.escapeHtml(item)}</li>`).join('')}</ol>` : `<p>${this.api.escapeHtml(value)}</p>`;
      return `<div class="six-item"><label>${label}</label>${content}</div>`;
    }).join('');
    this.renderEvidence(result.evidence || []);
    const safety = document.getElementById('safety-banner');
    safety.textContent = `${result.safety_gate.message} · ${result.next_action}`;
    safety.className = `safety-banner ${result.status === 'COMPLETED' ? '' : 'blocked'}`;
    document.getElementById('workorder-button').disabled = result.status !== 'COMPLETED';
    document.getElementById('workorder-button').textContent = result.status === 'COMPLETED' ? '创建本地工单' : '安全中断，禁止建单';
    document.getElementById('raw-json').textContent = JSON.stringify(result, null, 2);
    this.incrementOperations();
  }

  /* 检索降级时不展示虚构证据，并禁用建单。 */
  renderRetrieval(result) {
    this.setStatus(result.status);
    document.getElementById('trace-id').textContent = result.trace_id;
    document.getElementById('elapsed').textContent = `${result.elapsed_ms} ms`;
    document.getElementById('fault-title').textContent = result.degraded ? '检索依赖异常，已安全降级' : `检索完成 · Top ${result.hits.length}`;
    document.getElementById('root-cause').textContent = result.error || `知识版本 ${result.knowledge_version}；缓存命中 ${result.cache.hits} / 未命中 ${result.cache.misses}`;
    document.getElementById('confidence').textContent = '—';
    document.getElementById('confidence-bar').style.width = '0';
    document.getElementById('six-elements').innerHTML = `<div class="six-item"><label>检索状态</label><p>${result.status}</p></div><div class="six-item"><label>结果数量</label><p>${result.hits.length}</p></div><div class="six-item"><label>运行模式</label><p>${result.mode}</p></div>`;
    this.renderEvidence(result.hits || []);
    const safety = document.getElementById('safety-banner');
    safety.textContent = result.degraded ? result.error : '每条结果均来自真实故障案例库，可通过 source 定位原文。';
    safety.className = `safety-banner ${result.degraded ? 'blocked' : ''}`;
    document.getElementById('workorder-button').disabled = true;
    document.getElementById('workorder-button').textContent = '仅检索结果不能建单';
    document.getElementById('raw-json').textContent = JSON.stringify(result, null, 2);
    this.incrementOperations();
  }

  /* 证据卡片只展示摘要，完整原文保留在原始 JSON 中。 */
  renderEvidence(items) {
    document.getElementById('evidence-list').innerHTML = items.length ? items.map(item => `<article class="evidence"><b>${this.api.escapeHtml(item.title || item.case_id)} · ${item.score}</b><p>${this.api.escapeHtml((item.content || '').slice(0, 230))}…</p><code>${this.api.escapeHtml(item.source)}</code></article>`).join('') : '<div class="evidence">无可溯源证据；系统已阻止自动生成维修结论。</div>';
  }

  /* 成功诊断可写入本地 SQLite；按钮重复点击使用相同幂等键。 */
  async createWorkOrder() {
    if (!this.lastDiagnosis || this.lastDiagnosis.status !== 'COMPLETED') return;
    const button = document.getElementById('workorder-button');
    button.disabled = true;
    try {
      const order = await this.api.createWorkOrder({
        diagnosis_id: this.lastDiagnosis.diagnosis_id,
        title: `${this.lastDiagnosis.equipment_code} ${this.lastDiagnosis.six_elements.fault_classification}检修`,
        assignee: document.getElementById('assignee').value,
        required_parts: [], idempotency_key: this.lastIdempotencyKey,
      });
      button.textContent = `${order.idempotent_replay ? '已返回原工单' : '工单已创建'} · ${order.work_order_id}`;
      const statusNode = document.getElementById('result-status');
      statusNode.textContent = order.idempotent_replay ? 'IDEMPOTENT REPLAY' : 'WORKORDER CREATED';
      statusNode.className = 'status status--completed';
      document.getElementById('scenario-label').textContent = order.work_order_id;
      this.log(`POST /api/v1/workorders → ${order.status}，${order.work_order_id}`, 'ok');
      document.getElementById('raw-json').textContent = JSON.stringify(order, null, 2);
      document.getElementById('raw-json').hidden = false;
    } catch (error) {
      this.log(`建单失败：${error.message}`, 'error');
      button.textContent = `建单失败：${error.message}`;
    }
  }

  /* API 错误直接展示状态码和服务端消息，同时保留完整错误 JSON。 */
  renderError(error) {
    document.getElementById('result-content').hidden = false;
    this.setStatus('ERROR');
    document.getElementById('trace-id').textContent = error.payload?.error?.trace_id || '—';
    document.getElementById('elapsed').textContent = '—';
    document.getElementById('fault-title').textContent = '请求已被拦截或执行失败';
    document.getElementById('root-cause').textContent = error.message;
    document.getElementById('confidence').textContent = '0%';
    document.getElementById('confidence-bar').style.width = '0';
    document.getElementById('six-elements').innerHTML = '';
    document.getElementById('evidence-list').innerHTML = '';
    document.getElementById('safety-banner').textContent = error.message;
    document.getElementById('safety-banner').className = 'safety-banner blocked';
    document.getElementById('workorder-button').disabled = true;
    document.getElementById('raw-json').textContent = JSON.stringify(error.payload || { message: error.message }, null, 2);
  }

  /* 状态颜色与业务状态一致，便于截图直接识别安全中断和降级。 */
  setStatus(status) {
    const node = document.getElementById('result-status');
    node.textContent = status;
    node.className = `status status--${status.toLowerCase()}`;
  }

  /* 重置只清空输出，不发送请求也不伪造日志。 */
  showEmpty() {
    document.getElementById('result-content').hidden = true;
    document.getElementById('empty-state').hidden = false;
    const status = document.getElementById('result-status');
    status.textContent = '等待执行';
    status.className = 'status status--idle';
  }

  /* 本地审计列表记录本次页面实际发生的操作。 */
  log(message, type = '') {
    const list = document.getElementById('event-log');
    if (list.querySelector('.muted')) list.innerHTML = '';
    const item = document.createElement('li');
    const time = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    item.innerHTML = `<time>${time}</time><span class="${type}">${this.api.escapeHtml(message)}</span>`;
    list.prepend(item);
  }

  /* 操作计数只统计成功的诊断或检索，不代表系统全量请求指标。 */
  incrementOperations() {
    this.operationCount += 1;
    document.getElementById('request-count').textContent = this.operationCount;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const app = new VerificationApp();
  app.boot();
  window.verificationApp = app;
});
