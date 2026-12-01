/* 真实 API 客户端：统一处理请求、错误、加载状态和演示身份头。 */
class IndustrialApiClient {
  /* 使用同源地址，部署到 Nginx 后无需修改前端地址。 */
  constructor(baseUrl = '') {
    this.baseUrl = baseUrl;
    this.defaultHeaders = {
      'Content-Type': 'application/json',
      'X-User-Id': 'zhang-engineer',
      'X-Role': 'supervisor',
      'X-Base-Ids': 'BASE-A',
    };
  }

  /* 统一 fetch 包装；非 2xx 响应提取服务端 error.message，不静默成功。 */
  async request(path, options = {}) {
    const response = await fetch(this.baseUrl + path, {
      ...options,
      headers: { ...this.defaultHeaders, ...(options.headers || {}) },
    });
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error?.message || `HTTP ${response.status}`);
      error.status = response.status;
      error.payload = data;
      throw error;
    }
    return data;
  }

  /* 健康检查：返回真实案例数、运行模式和外部系统 NOT_RUN 状态。 */
  health() { return this.request('/api/health'); }

  /* 混合检索：查询真实故障案例，body 由页面用户输入构造。 */
  retrieve(query, simulateFailure = false) {
    return this.request('/api/v1/retrieve', {
      method: 'POST', body: JSON.stringify({ query, top_k: 3, simulate_failure: simulateFailure }),
    });
  }

  /* 结构化诊断：LOTO 作业票和五步只在用户显式填写后提交。 */
  diagnose(payload) {
    return this.request('/api/v1/diagnose', { method: 'POST', body: JSON.stringify(payload) });
  }

  /* 幂等建单：每次验证场景生成可追踪键，重试时复用同一个键。 */
  createWorkOrder(payload) {
    return this.request('/api/v1/workorders', { method: 'POST', body: JSON.stringify(payload) });
  }

  /* 读取当前进程的真实指标，用于验证请求和降级是否被记录。 */
  metrics() { return this.request('/api/v1/metrics'); }

  /* 将服务端文本转义后再插入 HTML，避免证据原文形成 XSS。 */
  escapeHtml(value) {
    return String(value ?? '').replace(/[&<>'"]/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
    })[char]);
  }
}
