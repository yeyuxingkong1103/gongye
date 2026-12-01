/** 应用主类：会话引导、壳层渲染、hash 路由与全局事件。 */
import { Store, ApiClient, Ui } from './core.js';
import { LoginView } from './views-auth.js';
import { DiagnosisView, KnowledgeView } from './views-diagnosis.js';
import { WorkOrderView, BadcaseView } from './views-workorder.js';
import { MonitorView, AboutView } from './views-monitor.js';

const NAV = [
  { hash: '#/diagnosis', ico: '诊', label: '诊断工作台', title: '故障诊断工作台' },
  { hash: '#/workorders', ico: '单', label: '工单管理', title: '工单管理' },
  { hash: '#/monitor', ico: '监', label: '监控看板', title: '全链路监控看板' },
  { hash: '#/badcases', ico: '案', label: 'Badcase', title: 'Badcase 治理台账' },
  { hash: '#/knowledge', ico: '库', label: '知识库', title: '故障知识库' },
  { hash: '#/about', ico: '关', label: '关于', title: '关于本应用' },
];

class App {
  constructor() {
    this.store = new Store();
    this.api = new ApiClient(this.store);
    this.root = document.getElementById('app');
    this.user = null;
    // E3 视图代次：每次路由渲染前递增；视图在 await 返回后对比代次，
    // 过期视图（已被新路由替换）直接放弃写入，杜绝刷新/快速切换时序竞态。
    this.epoch = 0;
    this.views = {
      '#/diagnosis': new DiagnosisView(this),
      '#/workorders': new WorkOrderView(this),
      '#/monitor': new MonitorView(this),
      '#/badcases': new BadcaseView(this),
      '#/knowledge': new KnowledgeView(this),
      '#/about': new AboutView(this),
    };
    window.addEventListener('hashchange', () => this.route());
    window.addEventListener('auth:expired', () =>
      this.showLogin('登录已失效，请重新登录'));
  }

  async start() {
    // 自动化截图/测试专用入口：仅本机可用 URL 注入演示 token，线上域名不生效，
    // 避免把会话 token 暴露在公网 URL、Referer 与日志中。
    const params = new URLSearchParams(location.search);
    const demoToken = params.get('demo_token');
    if (demoToken && ['localhost', '127.0.0.1'].includes(location.hostname)
        && !this.store.token) {
      this.store.write({ token: demoToken, user: {} });
    }
    if (!this.store.token) {
      this.showLogin();
      return;
    }
    try {
      const res = await this.api.get('/api/auth/me');
      this.user = res.user;
      this.renderShell();
      this.route();
    } catch (err) {
      this.store.clear();
      this.showLogin();
    }
  }

  showLogin(message) {
    this.user = null;
    this.root.innerHTML = '';
    new LoginView(this).render(this.root);
    if (message) Ui.toast(message, 'warn');
  }

  renderShell() {
    this.root.innerHTML = `
      <div class="layout">
        <aside class="sidebar">
          <div class="brand"><b>工业设备智能诊断</b><span>IndustrialAgent v1.2</span></div>
          <nav class="nav" id="nav"></nav>
          <div class="side-foot">SQLite 持久化<br>确定性本地代理推理</div>
        </aside>
        <div class="main">
          <header class="topbar">
            <div class="title" id="page-title">工业设备智能诊断</div>
            <div class="right"><span class="who" id="who"></span>
              <span class="tag info" id="engine-chip">引擎加载中…</span>
              <button class="btn sm" id="btn-logout">退出</button></div>
          </header>
          <main class="content" id="content"></main>
        </div>
      </div>`;
    const nav = this.root.querySelector('#nav');
    NAV.forEach(item => {
      const btn = document.createElement('button');
      btn.dataset.hash = item.hash;
      btn.innerHTML = '<span class="ico">' + item.ico + '</span>' +
        '<span class="lbl">' + item.label + '</span>';
      btn.addEventListener('click', () => this.navigate(item.hash));
      nav.appendChild(btn);
    });
    this.root.querySelector('#who').textContent =
      this.user.display_name + '（' + this.user.role + '）';
    this.root.querySelector('#btn-logout').addEventListener('click', () => this.logout());
    this.loadEngineChip();
  }

  async loadEngineChip() {
    try {
      const meta = await this.api.get('/api/meta');
      const chip = this.root.querySelector('#engine-chip');
      if (chip) chip.textContent = meta.engine;
    } catch (err) {
      Ui.fail(err);
    }
  }

  navigate(hash) {
    if (location.hash === hash) this.route();
    else location.hash = hash;
  }

  route() {
    if (!this.user) return;
    const hash = NAV.some(n => n.hash === location.hash) ? location.hash : '#/diagnosis';
    const item = NAV.find(n => n.hash === hash);
    // E3：路由壳层元素加空节点守卫（showLogin 清空 root 后的残余事件防御）。
    const title = this.root.querySelector('#page-title');
    if (title) title.textContent = item.title;
    this.root.querySelectorAll('#nav button').forEach(btn =>
      btn.classList.toggle('on', btn.dataset.hash === hash));
    const content = this.root.querySelector('#content');
    content.innerHTML = '';
    this.epoch += 1;
    Promise.resolve(this.views[hash].render(content, this.epoch))
      .catch(err => Ui.fail(err));
  }

  async logout() {
    try {
      await this.api.post('/api/auth/logout');
    } catch (err) {
      // 登出失败也清理本地会话，保证前端状态一致。
    }
    this.store.clear();
    location.hash = '';
    this.showLogin('已退出登录');
  }
}

new App().start();
