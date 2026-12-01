/** 登录与注册视图：真实调用 /api/auth/*，成功后写入会话并进入主框架。
 *  B1 安全加固：移除公开演示账号一键填充；线上首次使用需自助注册，
 *  注册角色由服务端固定为 inspector，前端不再提供角色选择。 */
import { Ui } from './core.js';

export class LoginView {
  constructor(app) {
    this.app = app;
    this.mode = 'login';
  }

  render(container) {
    container.innerHTML = `
      <div class="login-wrap">
        <div class="login-brand">
          <h1>工业设备故障智能诊断<br>与工单管理平台</h1>
          <p>面向设备工程师与现场巡检员的诊断闭环：知识检索 → 证据融合 → 安全校验 → 工单派发。</p>
          <p>真实运行的前后端应用：账号会话、诊断链路、工单与监控数据均由服务端 SQLite 持久化。</p>
          <div class="chips"><span>7 节点 Trace</span><span>LOTO 安全红线</span>
            <span>三端响应式</span><span>SQLite 持久化</span></div>
        </div>
        <div class="login-panel">
          <div class="login-card">
            <h2 id="form-title">账号登录</h2>
            <div class="sub">IndustrialAgent v1.2.9 · 确定性本地代理推理引擎</div>
            <div class="tabs">
              <button type="button" data-mode="login" class="on">登录</button>
              <button type="button" data-mode="register">注册新账号</button>
            </div>
            <form id="auth-form">
              <div class="field"><label>账号</label>
                <input class="input" name="username" autocomplete="username" required placeholder="3–32 位账号"></div>
              <div class="field"><label>密码</label>
                <input class="input" name="password" type="password" autocomplete="current-password" required placeholder="至少 6 位"></div>
              <div id="extra" class="hidden">
                <div class="field"><label>显示名称</label>
                  <input class="input" name="display_name" placeholder="例如：张工"></div>
                <div class="auth-hint">注册账号统一为「现场巡检员」角色；系统不预置公开演示账号，请自行设定并保管密码。</div>
              </div>
              <button class="btn primary full" type="submit" id="submit-btn">登录</button>
            </form>
            <div class="auth-hint top-gap">首次使用请切换到「注册新账号」，自设账号与密码后即可登录；请勿使用与其他站点相同的密码。</div>
            <div class="note">诚实声明：诊断推理为确定性本地规则代理
              （LOCAL_RULE_PROXY_NO_LLM），未接真实大模型 / SCADA / ERP / EAM；
              业务数据来自工单01–05 已落盘的真实结果文件。</div>
          </div>
        </div>
      </div>`;
    this.bind(container);
  }

  bind(container) {
    const tabs = container.querySelectorAll('.tabs button');
    tabs.forEach(btn => btn.addEventListener('click', () => {
      this.mode = btn.dataset.mode;
      tabs.forEach(b => b.classList.toggle('on', b === btn));
      container.querySelector('#extra').classList.toggle('hidden', this.mode !== 'register');
      // E3：防御性安全写入，节点被移除时跳过而不是抛错。
      Ui.setText(container.querySelector('#form-title'),
        this.mode === 'register' ? '注册新账号' : '账号登录');
      Ui.setText(container.querySelector('#submit-btn'),
        this.mode === 'register' ? '注册并登录' : '登录');
    }));
    container.querySelector('#auth-form').addEventListener('submit', async ev => {
      ev.preventDefault();
      await this.submit(ev.target);
    });
  }

  async submit(form) {
    const btn = form.querySelector('#submit-btn');
    const payload = {
      username: form.username.value.trim(),
      password: form.password.value,
      display_name: form.display_name ? form.display_name.value.trim() : '',
    };
    btn.disabled = true;
    try {
      if (this.mode === 'register') {
        await this.app.api.post('/api/auth/register', payload);
      }
      const res = await this.app.api.post('/api/auth/login', {
        username: payload.username, password: payload.password,
      });
      this.app.store.write({ token: res.token, user: res.user });
      Ui.toast('登录成功，欢迎 ' + res.user.display_name);
      await this.app.start();
    } catch (err) {
      Ui.fail(err);
    } finally {
      btn.disabled = false;
    }
  }
}
