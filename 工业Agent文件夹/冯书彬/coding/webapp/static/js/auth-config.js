/** B5 前端鉴权配置：读取服务端内联注入的运行时配置。
 *
 * 为什么不用「先 fetch /api/auth/config」：线上托管网关要求所有 /api/*
 * 请求携带 sharecode，而 sharecode 的取值本身来自配置，会形成死锁。
 * 因此配置由服务端渲染 index.html 时内联下发；纯静态托管（占位符未替换）
 * 时回退到 platform 默认值，保证与线上 v1.2.5 逐字等价。
 */

/** platform 预设：必须与改造前 core.js 的硬编码逐字一致。 */
const PLATFORM_DEFAULT = {
  profile: 'platform',
  share_param: 'sharecode',
  session_header: 'X-Session-Token',
  token_scheme: 'raw',
  auth_hint: '分享链接鉴权未通过（HTTP {status}），'
    + '请用完整的分享链接重新打开页面'
};

export class AuthConfig {
  /** 从 <script id="auth-config"> 解析配置；缺失/非法时回退默认。
   *  返回: 无（构造后通过 getter 读取）。 */
  constructor() {
    this.data = Object.assign({}, PLATFORM_DEFAULT, this._read());
  }

  /** 读取并校验内联 JSON，只接受白名单字段，避免注入污染。 */
  _read() {
    try {
      const el = document.getElementById('auth-config');
      if (!el) return {};
      const raw = el.textContent.trim();
      if (!raw || raw.charAt(0) !== '{') return {};
      const parsed = JSON.parse(raw);
      const out = {};
      Object.keys(PLATFORM_DEFAULT).forEach(key => {
        if (typeof parsed[key] === 'string') out[key] = parsed[key];
      });
      return out;
    } catch (err) {
      return {};
    }
  }

  /** 分享鉴权 URL 参数名；空串表示不附加。 */
  get shareParam() { return this.data.share_param; }

  /** 会话令牌所在的请求头名。 */
  get sessionHeader() { return this.data.session_header; }

  /** 令牌封装方式：raw 直接放值，Bearer 加前缀。 */
  get tokenScheme() { return this.data.token_scheme; }

  /** 当前生效 profile 名，供诊断展示。 */
  get profile() { return this.data.profile; }

  /** 把裸 token 按封装方式格式化为请求头值。
   *  参数 token: 裸会话 token。返回: 请求头值字符串。 */
  headerValue(token) {
    return this.data.token_scheme === 'Bearer' ? 'Bearer ' + token : token;
  }

  /** 把 {status} 替换为真实状态码，生成可操作的错误提示。 */
  authFailedHint(status) {
    return this.data.auth_hint.replace('{status}', String(status));
  }
}
