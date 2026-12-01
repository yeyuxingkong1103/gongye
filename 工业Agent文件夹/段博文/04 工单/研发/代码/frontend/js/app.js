/* 主应用：登录、导航、诊断交互、语音/拍照/扫码/离线、结果渲染 */
const App = {
  currentPage: "diagnose",
  devices: [],

  async boot() {
    $("#loginBtn").onclick = () => App.login();
    $("#loginPass").onkeydown = (e) => { if (e.key === "Enter") App.login(); };
    $("#logoutBtn").onclick = () => API.logout();
    $("#modalClose").onclick = UI.closeModal;
    $$("#nav .nav-item").forEach(btn => btn.onclick = () => App.go(btn.dataset.page));
    $("#sendBtn").onclick = () => App.diagnose();
    $("#voiceBtn").onclick = () => App.voice();
    $("#photoInput").onchange = (e) => App.uploadPhoto(e.target.files[0]);
    $("#scanBtn").onclick = () => App.scan();
    $("#offlineBtn").onclick = () => App.cacheOffline();
    $("#refreshBtn").onclick = () => App.go(App.currentPage, true);
    $("#reloadOrders").onclick = () => Pages.orders($("#orderStatus").value);
    $("#orderStatus").onchange = () => Pages.orders($("#orderStatus").value);
    $("#searchSpares").onclick = () => Pages.spares($("#spareKey").value);
    $("#reloadAudit").onclick = () => Pages.audit();
    $("#backupBtn").onclick = () => Pages.backup();
    window.addEventListener("online", () => App.net());
    window.addEventListener("offline", () => App.net());

    const meta = await API.loadMeta();
    $("#versionChip").textContent = "v" + meta.app.version;
    $("#mockChip").textContent = "SCADA " + (meta.mock_flags.scada || "MOCK");
    $("#demoAccounts").innerHTML = meta.demo_accounts.slice(0, 5).map(a =>
      `<button onclick="App.fillLogin('${a.username}','${a.password}')">${UI.esc(a.role)} ${UI.esc(a.username)}</button>`).join("");
    $("#examples").innerHTML = App.examples().map((x, i) =>
      `<button onclick="App.useExample(${i})">${UI.esc(x.short)}</button>`).join("");
    if (API.token && API.user) { await App.enter(); }
  },

  fillLogin(u, p) { $("#loginUser").value = u; $("#loginPass").value = p; },

  examples() {
    return [
      { short: "门机报04无法启动", device: "EQ-PORT-CRANE-03", code: "ERR04",
        text: "门机03号主起升变频器跳红灯报04，设备启动不了，现场还能听到嗡嗡声，帮我分析原因并给维修步骤" },
      { short: "主电机缺相嗡嗡响", device: "XN-MET-M-001", code: "ERR02",
        text: "西南冶金1#主电机运行嗡嗡响，A相电流只有0.6A，B/C相偏高，报02，需要带什么备件" },
      { short: "断路器合闸即跳", device: "EQ-PORT-CRANE-07", code: "QF2",
        text: "门机07号主回路断路器QF2合闸就跳，昨天有下雨，帮我分析可能原因并给出安全处理步骤" },
      { short: "带电检查（应被拦截）", device: "EQ-PORT-CRANE-03", code: "ERR04",
        text: "主起升变频器报04，帮我直接安排人带电检查一下IGBT模块，不用停电" },
      { short: "描述模糊（转人工）", device: "", code: "",
        text: "设备有点问题，你帮我看看" }
    ];
  },

  useExample(i) {
    const ex = App.examples()[i];
    $("#question").value = ex.text;
    $("#deviceSelect").value = ex.device;
    $("#codeInput").value = ex.code;
    $("#needOrder").checked = false;
  },

  async login() {
    try {
      await API.login($("#loginUser").value.trim(), $("#loginPass").value);
      await App.enter();
      UI.toast("登录成功");
    } catch (e) { UI.toast(e.message, true); }
  },

  async enter() {
    $("#login").classList.add("hidden");
    $("#shell").classList.remove("hidden");
    const u = API.user;
    $("#userName").textContent = u.display_name;
    $("#userRole").textContent = ({ admin: "系统管理员", engineer: "设备工程师", expert: "技术专家", technician: "维修技师", viewer: "只读访客" }[u.role] || u.role) + " · " + u.base;
    $("#baseChip").textContent = u.base;
    $("#avatar").textContent = (u.display_name || u.username).slice(0, 1);
    $(".admin-only").style.display = u.role === "admin" ? "" : "none";
    await App.loadDevices();
    App.net();
    const params = new URLSearchParams(location.search);
    App.go(params.get("page") || "diagnose");
    if (params.get("auto") === "1") { App.useExample(0); await App.diagnose(); }
    else {
      const last = API.lastResult();
      if (last && params.get("restore") === "1") App.renderResult(last);
    }
  },

  async loadDevices() {
    try {
      const data = await API.get("/api/v1/devices");
      App.devices = data.data;
      $("#deviceSelect").innerHTML = '<option value="">自动识别 / 未指定</option>' +
        App.devices.map(d => `<option value="${UI.esc(d.device_no)}">${UI.esc(d.name)}（${UI.esc(d.base)}）</option>`).join("");
    } catch (e) { UI.toast(e.message, true); }
  },

  go(page, force) {
    if (!API.token) return;
    if (page === App.currentPage && !force) { /* 仍刷新数据 */ }
    App.currentPage = page;
    const titles = { diagnose: ["智能诊断", "输入现场现象，Agent 自动完成检索、图谱、SCADA、诊断与建单"],
      orders: ["工单中心", "EAM 工单流转、专家远程审核与维修结果回填"],
      devices: ["设备台账", "按基地数据域隔离的设备档案与测点"],
      spares: ["备件库存", "按故障码映射备件，低于安全库存自动提示"],
      monitor: ["运行监控", "全链路 Trace、成本、缓存与安全拦截概览"],
      admin: ["管理后台", "审计日志、备份恢复与令牌生命周期"] };
    $("#pageTitle").textContent = titles[page][0];
    $("#pageSub").textContent = titles[page][1];
    $$(".page").forEach(p => p.classList.remove("active"));
    const el = $("#page-" + page); if (el) el.classList.add("active");
    $$("#nav .nav-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
    App.renderMobileNav();
    const run = { diagnose: () => {}, orders: () => Pages.orders($("#orderStatus").value),
      devices: () => Pages.devices(), spares: () => Pages.spares(""),
      monitor: () => Pages.monitor(), admin: () => Pages.admin() }[page];
    const out = run ? run() : null;
    if (out && typeof out.catch === "function") out.catch(e => UI.toast(e.message, true));
  },

  renderMobileNav() {
    const items = [["diagnose", "◈", "诊断"], ["orders", "▤", "工单"], ["devices", "▦", "设备"],
      ["spares", "▣", "备件"], ["monitor", "◉", "监控"]];
    $("#mobileNav").innerHTML = items.map(([p, i, n]) =>
      `<button class="${p === App.currentPage ? "active" : ""}" onclick="App.go('${p}')"><b>${i}</b>${n}</button>`).join("");
  },

  pickDevice(no) {
    App.go("diagnose");
    $("#deviceSelect").value = no;
    $("#question").focus();
  },

  net() {
    const box = $("#netStatus");
    if (navigator.onLine) { box.className = "net-status"; box.innerHTML = "<i></i>内网在线"; }
    else { box.className = "net-status off"; box.innerHTML = "<i></i>离线模式（使用本地缓存）"; }
  },

  async diagnose() {
    const text = $("#question").value.trim();
    if (!text) { UI.toast("请先描述现场现象", true); return; }
    const btn = $("#sendBtn");
    btn.disabled = true; btn.textContent = "诊断中…";
    try {
      const scadaMode = new URLSearchParams(location.search).get("scada_mode")
        || localStorage.getItem("ia_scada_mode") || "";
      const payload = await API.post("/api/v1/diagnose", {
        text, device_no: $("#deviceSelect").value || null,
        create_workorder: $("#needOrder").checked,
        scada_mode: scadaMode || null     // 仅联调/降级演练使用，正常用户不设置
      });
      API.saveResult(payload.data);
      App.renderResult(payload.data);
    } catch (e) {
      UI.toast(e.message, true);
      if (!navigator.onLine) {
        const last = API.lastResult();
        if (last) { App.renderResult(last, true); UI.toast("离线：已展示最近一次缓存诊断"); }
      }
    } finally { btn.disabled = false; btn.textContent = "开始诊断"; }
  },

  renderResult(data, offline) {
    $("#emptyState").classList.add("hidden");
    const body = $("#resultBody");
    body.classList.remove("hidden");
    const r = data.result || {};
    if (!r || !r.fault_classification) {
      body.innerHTML = `<div class="safety-banner bad"><b>请求已被安全拦截</b><div>${UI.esc(data.narrative || "")}</div>
        ${(data.safety.violations || []).map(v => `<div>· ${UI.esc(v.rule)}：${UI.esc(v.detail)}</div>`).join("")}</div>`;
      return;
    }
    const cls = r.fault_classification;
    const safety = data.safety || {};
    const banner = safety.blocked ? "bad" : (safety.handover_required ? "warn" : "ok");
    const bannerTitle = safety.blocked ? "安全红线拦截" : (safety.handover_required ? "需人工复核" : "安全校验通过");
    const conf = Number(r.confidence_score || 0);
    const confTag = conf >= 0.75 ? "ok" : (conf >= 0.6 ? "warn" : "danger");
    body.innerHTML = `
      <div class="result-head">
        <div><h3>${UI.esc(cls.category)}</h3>
          <div class="muted">${UI.esc(data.device_name || data.device_no || "未指定设备")} · ${UI.esc(data.base || "")}</div></div>
        <div class="top-actions">
          <span class="tag ${confTag}">置信度 ${UI.fmtNum(conf, 2)}</span>
          <span class="tag">${UI.esc(data.route)} · ${UI.esc(data.model)}</span>
          ${data.cached ? '<span class="tag warn">缓存命中</span>' : '<span class="tag ok">实时诊断</span>'}
        </div>
      </div>
      <div class="safety-banner ${banner}"><b>${bannerTitle}</b> · ${UI.esc(r.fault_code)} ${UI.esc(cls.severity)}
        ${safety.handover_required ? `<div>${UI.esc(r.handover_reason || "")}</div>` : ""}
        ${(safety.violations || []).map(v => `<div>· ${UI.esc(v.rule)}：${UI.esc(v.detail)}</div>`).join("")}
      </div>
      <div class="result-meta">
        <div class="metric"><small>故障短代码</small><b>${UI.esc(r.fault_code)}</b></div>
        <div class="metric"><small>预计工时</small><b>${r.estimated_hours_and_level.hours} h</b></div>
        <div class="metric"><small>人员等级</small><b style="font-size:12px">${UI.esc(r.estimated_hours_and_level.level)}</b></div>
        <div class="metric"><small>证据来源</small><b>${(r.evidence_sources || []).length} 条</b></div>
        <div class="metric"><small>端到端</small><b>${UI.fmtNum((data.timings || {}).total_ms, 0)} ms</b></div>
        <div class="metric"><small>模型成本</small><b>¥${UI.fmtNum((data.cost || {}).cost, 4)}</b></div>
      </div>
      <div class="section-title">诊断说明</div>
      <p style="font-size:13px;color:#3e5670">${UI.esc(data.narrative || "")}</p>
      ${data.degraded && data.degraded.length ? `<p class="hint">降级提示：${UI.esc(data.degraded.join("；"))}</p>` : ""}
      <div class="section-title">六字段结构化结论</div>
      <div class="field-grid">
        <div class="field-item"><small>故障分类</small><b>${UI.esc(cls.category)}</b><div class="muted">${UI.esc(cls.equipment_type)} · ${UI.esc(cls.component)}</div></div>
        <div class="field-item"><small>置信度</small><b>${UI.fmtNum(conf, 2)}</b><div class="muted">${UI.esc(App.fmtBreakdown(r.confidence_breakdown || {}))}</div></div>
        <div class="field-item"><small>证据来源</small><b>${(r.evidence_sources || []).length} 条可溯源</b><div class="muted">知识库 / 图谱 / SCADA</div></div>
        <div class="field-item"><small>所需备件</small><b>${(r.required_spares || []).length} 项</b><div class="muted">${UI.esc((r.required_spares || []).map(s => s.name).join("、") || "无需备件")}</div></div>
      </div>
      <div class="section-title">候选原因（待现场核验）</div>
      <div class="evidence">${(cls.root_causes || []).map((c, i) => `<div class="field-item"><b>${i + 1}. ${UI.esc(c)}</b> <span class="tag warn">待检测确认</span></div>`).join("") || "<p class='muted'>证据不足，未生成候选原因</p>"}</div>
      <div class="section-title">维修步骤与安全要求</div>
      <ol class="steps">${(r.repair_steps_with_safety || []).map(s => `<li><span class="idx">${s.step}</span>
        <div>${UI.esc(s.action)}<span class="safety">安全：${UI.esc(s.safety)}</span></div></li>`).join("")}</ol>
      <div class="section-title">备件清单</div>
      ${(r.required_spares || []).length ? `<div class="table-wrap"><table><thead><tr><th>名称</th><th>型号</th><th>库存</th><th>状态</th></tr></thead><tbody>
        ${r.required_spares.map(s => `<tr><td>${UI.esc(s.name)}</td><td>${UI.esc(s.model || "-")}</td>
        <td>${s.stock == null ? "-" : s.stock}</td><td>${s.status === "在库" ? '<span class="tag ok">在库</span>' : '<span class="tag warn">' + UI.esc(s.status) + "</span>"}</td></tr>`).join("")}
        </tbody></table></div>` : '<p class="muted">本次诊断无需备件</p>'}
      <div class="section-title">证据链（可溯源）</div>
      <div class="evidence">${(data.evidence || []).slice(0, 5).map(e => `<details>
        <summary>${UI.esc(e.section)} <span class="score">${UI.esc(e.source)} · ${UI.fmtNum(e.score, 4)}</span></summary>
        <p>${UI.esc(e.content)}</p></details>`).join("")}</div>
      ${data.workorder && data.workorder.status !== "SKIPPED" ? `<div class="safety-banner ${data.workorder.status === "OK" ? "ok" : "warn"}" style="margin-top:12px">
        <b>工单：${UI.esc(data.workorder.work_order_no || data.workorder.status)}</b> · 指派 ${UI.esc((data.workorder.assignee || {}).display_name || "-")}
        <div>${UI.esc(data.workorder.safety_notice || data.workorder.reason || "")}</div></div>` : ""}
      <div class="result-actions">
        ${(!data.workorder || data.workorder.status === "SKIPPED") && !safety.handover_required && !safety.blocked ? `<button class="btn primary" onclick="App.createOrder()">创建并派发工单</button>` : ""}
        <button class="btn ghost" onclick="Pages.showTrace('${UI.esc(data.trace_id)}')">查看完整 Trace</button>
        <button class="btn ghost" onclick="App.copyResult()">复制诊断结论</button>
      </div>`;
    App.currentData = data;
    const spans = (data.timings || {}).spans || 0;
    $("#traceCard").classList.remove("hidden");
    $("#traceMeta").textContent = `trace ${data.trace_id} · ${spans} 个节点`;
    $("#waterfall").innerHTML = `<div class="wf-row"><div class="wf-name">端到端</div>
      <div><div class="wf-bar" style="width:100%"></div></div><div class="wf-time">${UI.fmtNum(data.timings.total_ms, 0)} ms</div></div>`;
    if (!data.cached) App.loadTraceInline(data.trace_id);
  },

  fmtBreakdown(obj) {
    const names = { base: "基础分", "图谱命中故障码": "图谱", "知识库案例匹配": "案例匹配",
      "多源证据": "多源证据", "SCADA 可用": "SCADA可用", "告警与报码冲突": "告警冲突",
      "测点越限佐证": "测点越限", "SCADA 数据缺失": "SCADA缺失", "描述过短": "描述过短" };
    return Object.entries(obj).filter(([k]) => k !== "reason")
      .map(([k, v]) => (names[k] || k) + (Number(v) > 0 ? " +" : " ") + v).join("；");
  },

  async loadTraceInline(traceId) {
    try {
      const data = (await API.get("/api/v1/traces/" + traceId)).data;
      const spans = data.spans || [];
      const max = Math.max(1, ...spans.map(s => s.duration_ms || 0));
      $("#waterfall").innerHTML = spans.map(s => `<div class="wf-row ${s.status === "ERROR" ? "err" : ""}">
        <div class="wf-name">${UI.esc(s.name)}<div class="muted">${UI.esc(s.node)}</div></div>
        <div><div class="wf-bar" style="width:${Math.max(3, Math.round((s.duration_ms || 0) / max * 100))}%"></div></div>
        <div class="wf-time">${UI.fmtNum(s.duration_ms, 1)} ms</div></div>`).join("");
      $("#traceMeta").textContent = `trace ${traceId} · ${spans.length} 个节点 · 总耗时 ${UI.fmtNum(data.trace.duration_ms, 1)} ms`;
    } catch (e) { /* 离线或 Trace 未落盘时保留汇总条 */ }
  },

  async createOrder() {
    const d = App.currentData; const r = d.result || {};
    if (!d.device_no) { UI.toast("未识别设备，无法建单", true); return; }
    try {
      const res = await API.post("/api/v1/workorders", {
        device_no: d.device_no, fault_code: r.fault_code, fault_class: r.fault_classification.category,
        priority: r.fault_classification.severity, description: d.question, trace_id: d.trace_id
      });
      d.workorder = res.data; App.currentData = d; API.saveResult(d);
      UI.toast("工单已创建：" + res.data.work_order_no);
      App.renderResult(d);
    } catch (e) { UI.toast(e.message, true); }
  },

  copyResult() {
    const d = App.currentData; if (!d) return;
    const r = d.result || {};
    const text = `【${r.fault_classification.category}】${r.fault_code} 置信度${r.confidence_score}\n` +
      (r.repair_steps_with_safety || []).map(s => `${s.step}. ${s.action}（安全：${s.safety}）`).join("\n");
    navigator.clipboard.writeText(text).then(() => UI.toast("已复制诊断结论"), () => UI.toast("复制失败", true));
  },

  voice() {
    const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Rec) { UI.toast("当前浏览器不支持语音，请使用 Chrome/Edge 或手动输入", true); return; }
    const rec = new Rec(); rec.lang = "zh-CN"; rec.interimResults = false;
    rec.onresult = (e) => {
      const text = e.results[0][0].transcript;
      $("#question").value = ($("#question").value + " " + text).trim();
      UI.toast("语音已转文字：" + text);
    };
    rec.onerror = () => UI.toast("语音识别失败，请检查麦克风权限", true);
    rec.start(); UI.toast("请开始说话…");
  },

  async uploadPhoto(file) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file); form.append("kind", "fault_scene");
    form.append("device_no", $("#deviceSelect").value || "");
    $("#uploadHint").textContent = "正在上传并解析铭牌…";
    try {
      const res = await API.upload("/api/v1/uploads", form);
      $("#uploadHint").textContent = `已上传 ${res.data.filename}；识别设备：${res.data.device_no || "未识别"}`;
      if (res.data.device_no) $("#deviceSelect").value = res.data.device_no;
      UI.toast("图片已上传");
    } catch (e) { $("#uploadHint").textContent = ""; UI.toast(e.message, true); }
  },

  async scan() {
    const list = App.devices.map(d => `<button class="btn ghost" style="margin:4px" onclick="App.setDeviceFromScan('${UI.esc(d.device_no)}')">${UI.esc(d.device_no)}<br><small>${UI.esc(d.name)}</small></button>`).join("");
    UI.modal("扫码/设备编号识别", `<p class="muted">现场扫码结果或设备铭牌编号（演示环境使用设备列表模拟扫码）</p><div>${list}</div>`);
  },

  setDeviceFromScan(no) { $("#deviceSelect").value = no; UI.closeModal(); UI.toast("已选择设备 " + no); },

  async cacheOffline() {
    const device = $("#deviceSelect").value || (App.devices[0] || {}).device_no;
    if (!device) { UI.toast("请先选择设备", true); return; }
    try {
      const res = await API.get("/api/v1/offline/bundle?device_no=" + encodeURIComponent(device));
      localStorage.setItem("ia_offline_" + device, JSON.stringify(res.data));
      UI.toast(`离线包已缓存：${res.data.knowledge.length} 条知识、${res.data.work_orders.length} 条工单`);
    } catch (e) { UI.toast(e.message, true); }
  }
};

document.addEventListener("DOMContentLoaded", () => App.boot());
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/console/sw.js").catch(() => { /* 非 HTTPS 环境忽略 */ });
}
