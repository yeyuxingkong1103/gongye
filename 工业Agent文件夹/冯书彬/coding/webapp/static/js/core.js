/** 前端基础设施：会话存储、REST API 客户端、UI 工具。全部以 class 封装。
 *  B5：分享参数名与会话头名不再硬编码，统一由 AuthConfig 提供；
 *  默认 profile=platform 与线上 v1.2.5 逐字等价。 */
import { AuthConfig } from './auth-config.js';

export class Store {
  /** 使用 localStorage 保存 token 与用户公开信息（不保存密码）。 */
  constructor() {
    this.key = 'industrial_agent_session';
  }

  read() {
    try {
      return JSON.parse(localStorage.getItem(this.key) || '{}');
    } catch (err) {
      return {};
    }
  }

  write(data) {
    localStorage.setItem(this.key, JSON.stringify(data));
  }

  clear() {
    localStorage.removeItem(this.key);
  }

  get token() {
    return this.read().token || '';
  }

  get user() {
    return this.read().user || null;
  }
}

export class ShareContext {
  /** 分享鉴权上下文：参数名、缓存键、是否启用均由 AuthConfig 决定。
   *  参数 config: AuthConfig 实例；缺省自建（读取内联注入配置）。 */
  constructor(config) {
    this.config = config || new AuthConfig();
    this.param = this.config.shareParam;
    // 缓存键沿用历史值，保证存量浏览器会话不丢失；自有域名无分享参数时不缓存。
    this.key = 'industrial_agent_sharecode';
    this.code = '';
    if (!this.param) return;
    const current = new URLSearchParams(location.search).get(this.param);
    if (current) localStorage.setItem(this.key, current);
    // 优先采用当前 URL 的值；从旧链接跳转或刷新时回退到上次缓存值。
    this.code = current || localStorage.getItem(this.key) || '';
  }

  /** 把分享参数合并进请求路径；未启用或无取值时原样返回。
   *  参数 path: 形如 '/api/auth/login' 或 '/api/meta?a=b'。
   *  返回: 附带鉴权参数后的请求路径。 */
  attach(path) {
    if (!this.param || !this.code) return path;
    const sep = path.includes('?') ? '&' : '?';
    return path + sep + encodeURIComponent(this.param) + '=' +
      encodeURIComponent(this.code);
  }
}

export class ApiClient {
  /** 统一 fetch 封装：会话头名/封装方式/分享参数均由 AuthConfig 决定，
   *  并提供统一错误提示；401 触发会话失效事件。 */
  constructor(store, share, config) {
    this.store = store;
    this.config = config || new AuthConfig();
    this.share = share || new ShareContext(this.config);
  }

  async request(method, path, body) {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    const token = this.store.token;
    // B5：会话头名与封装方式来自运行时配置，默认仍为 X-Session-Token 裸值。
    if (token) opts.headers[this.config.sessionHeader] =
      this.config.headerValue(token);
    if (body !== undefined) opts.body = JSON.stringify(body);
    let resp;
    try {
      resp = await fetch(this.share.attach(path), opts);
    } catch (err) {
      throw new Error('无法连接服务，请确认后端已启动或网络可用');
    }
    let data;
    try {
      data = await resp.json();
    } catch (err) {
      // 网关鉴权失败会返回非 JSON 的 403 页面；提示文案随 profile 配置化。
      if (resp.status === 401 || resp.status === 403) {
        throw new Error(this.config.authFailedHint(resp.status));
      }
      throw new Error('服务返回了非 JSON 内容（HTTP ' + resp.status + '）');
    }
    if (!resp.ok || !data.ok) {
      if (resp.status === 401) {
        this.store.clear();
        window.dispatchEvent(new CustomEvent('auth:expired'));
      }
      const err = (data && data.error) || {};
      throw new Error(err.message || ('请求失败 HTTP ' + resp.status));
    }
    return data.data;
  }

  get(path, params) {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return this.request('GET', path + qs);
  }

  post(path, body) {
    return this.request('POST', path, body || {});
  }

  patch(path, body) {
    return this.request('PATCH', path, body || {});
  }
}

export class Ui {
  /** HTML 转义，防止业务数据里的特殊字符破坏结构。 */
  static esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /** 把 HTML 字符串转成单个 DOM 节点。 */
  static node(html) {
    const tpl = document.createElement('template');
    tpl.innerHTML = String(html).trim();
    return tpl.content.firstElementChild;
  }

  /** 轻提示；kind 取 ok / err / warn。 */
  static toast(message, kind) {
    let box = document.querySelector('.toast-box');
    if (!box) {
      box = document.createElement('div');
      box.className = 'toast-box';
      document.body.appendChild(box);
    }
    const item = Ui.node('<div class="toast ' + (kind || 'ok') + '">' +
      Ui.esc(message) + '</div>');
    box.appendChild(item);
    setTimeout(() => item.remove(), 3600);
  }

  /** E3 时序守卫：节点是否仍挂在当前文档中。
   *  参数 node: 任意 DOM 节点（可为 null）。返回 boolean。 */
  static alive(node) {
    return !!node && node.isConnected;
  }

  /** E3 安全写入 innerHTML：节点为空或已被导航移除时静默跳过，
   *  避免「Cannot set properties of null」一类一次性错误 toast。
   *  参数 node: 目标节点；html: 要写入的 HTML。返回是否真正写入。 */
  static setHtml(node, html) {
    if (!Ui.alive(node)) return false;
    node.innerHTML = html;
    return true;
  }

  /** E3 安全写入 textContent：语义与失效条件同 setHtml。 */
  static setText(node, text) {
    if (!Ui.alive(node)) return false;
    node.textContent = text;
    return true;
  }

  static num(value, digits) {
    const n = Number(value || 0);
    return Number.isFinite(n) ? n.toFixed(digits === undefined ? 2 : digits) : '—';
  }

  static pct(value) {
    return (Number(value || 0) * 100).toFixed(1) + '%';
  }

  static time(iso) {
    if (!iso) return '—';
    const s = String(iso).replace('T', ' ').replace('Z', '');
    return s.length > 19 ? s.slice(0, 19) : s;
  }

  static tag(text, kind) {
    return '<span class="tag ' + (kind || '') + '">' + Ui.esc(text) + '</span>';
  }

  /** 统一的错误提示入口，避免每个视图重复 try/catch 文案。 */
  static fail(err) {
    Ui.toast(err && err.message ? err.message : '操作失败', 'err');
  }
}
