/* API 封装：令牌、请求、离线缓存 */
const API = {
  token: localStorage.getItem("ia_token") || "",
  user: JSON.parse(localStorage.getItem("ia_user") || "null"),
  meta: null,

  async request(path, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (API.token) headers.Authorization = "Bearer " + API.token;
    if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
    const resp = await fetch(path, Object.assign({}, options, { headers }));
    if (resp.status === 401) { API.logout(true); throw new Error("登录已过期，请重新登录"); }
    const text = await resp.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { detail: text }; }
    if (!resp.ok) throw new Error(data.detail || ("请求失败 HTTP " + resp.status));
    return data;
  },
  get(path) { return API.request(path); },
  post(path, body) {
    return API.request(path, { method: "POST", body: JSON.stringify(body || {}) });
  },
  async upload(path, formData) {
    return API.request(path, { method: "POST", body: formData });
  },
  async login(username, password) {
    const data = await API.post("/api/v1/auth/login", { username, password });
    API.token = data.data.access_token;
    API.user = data.data.user;
    localStorage.setItem("ia_token", API.token);
    localStorage.setItem("ia_user", JSON.stringify(API.user));
    return data.data;
  },
  logout(silent) {
    API.token = ""; API.user = null;
    localStorage.removeItem("ia_token"); localStorage.removeItem("ia_user");
    if (!silent) UI.toast("已退出登录");
    document.getElementById("shell").classList.add("hidden");
    document.getElementById("login").classList.remove("hidden");
  },
  async loadMeta() {
    if (API.meta) return API.meta;
    const data = await API.get("/api/v1/meta");
    API.meta = data.data; return API.meta;
  },
  saveResult(payload) {
    try { localStorage.setItem("ia_last_result", JSON.stringify(payload)); } catch (e) { /* 容量不足忽略 */ }
  },
  lastResult() {
    try { return JSON.parse(localStorage.getItem("ia_last_result") || "null"); } catch (e) { return null; }
  }
};
