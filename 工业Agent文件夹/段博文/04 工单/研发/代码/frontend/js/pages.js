/* 页面渲染：设备、备件、工单、监控、管理、Trace */
const Pages = {
  async devices() {
    const data = await API.get("/api/v1/devices");
    const grid = $("#deviceGrid");
    grid.innerHTML = data.data.map(d => `
      <div class="device-card">
        <h4>${UI.esc(d.name)}</h4>
        <span class="tag">${UI.esc(d.base)}</span>
        <dl>
          <dt>设备号</dt><dd>${UI.esc(d.device_no)}</dd>
          <dt>型号</dt><dd>${UI.esc(d.model || "-")}</dd>
          <dt>部件</dt><dd>${UI.esc(d.line || "-")}</dd>
          <dt>故障码</dt><dd>${UI.esc((d.fault_codes || "").split(",").join(" / "))}</dd>
          <dt>测点</dt><dd>${(d.points || []).length} 个</dd>
        </dl>
        <button class="btn ghost tiny" style="margin-top:10px" onclick="App.pickDevice('${UI.esc(d.device_no)}')">用该设备诊断</button>
      </div>`).join("") || UI.empty("暂无设备");
  },

  async spares(key) {
    const q = key ? ("?keyword=" + encodeURIComponent(key)) : "";
    const data = await API.get("/api/v1/spares" + q);
    const body = $("#spareTable tbody");
    body.innerHTML = data.data.map(p => {
      const low = Number(p.stock) < Number(p.safety_stock);
      return `<tr>
        <td>${UI.esc(p.part_no)}</td><td>${UI.esc(p.name)}</td><td>${UI.esc(p.model || "-")}</td>
        <td><b>${p.stock}</b> ${UI.esc(p.unit || "")}</td><td>${p.safety_stock}</td>
        <td>${p.lead_days} 天</td>
        <td>${low ? '<span class="tag danger">低于安全线</span>' : '<span class="tag ok">充足</span>'}</td>
      </tr>`;
    }).join("") || `<tr><td colspan="7">${UI.empty("未匹配到备件")}</td></tr>`;
  },

  async orders(status) {
    const q = status ? ("?status=" + encodeURIComponent(status)) : "";
    const data = await API.get("/api/v1/workorders" + q);
    const list = $("#orderList");
    list.innerHTML = data.data.map(o => `
      <div class="order-item" onclick="Pages.orderDetail('${UI.esc(o.work_order_no)}')">
        <div><div class="order-no">${UI.esc(o.work_order_no)}</div>
          <small class="muted">${UI.esc(o.device_no)} · ${UI.esc(o.fault_code || "-")} ${UI.esc(o.fault_class || "")}</small></div>
        <div>${UI.statusTag(o.status)} ${UI.priorityTag(o.priority)}</div>
        <div><small class="muted">指派</small><br>${UI.esc(o.assignee || "待派工")}</div>
        <div><small class="muted">基地</small><br>${UI.esc(o.base)}</div>
        <div><small class="muted">${UI.fmtTime(o.updated_at)}</small></div>
      </div>`).join("") || UI.empty("当前没有工单");
  },

  async orderDetail(no) {
    const data = await API.get("/api/v1/workorders/" + encodeURIComponent(no));
    const o = data.data.work_order;
    const events = data.data.events || [];
    const feedback = (o.payload && o.payload.feedback) || null;
    const review = (o.payload && o.payload.review) || null;
    const canReview = ["admin", "engineer", "expert"].includes(API.user.role);
    const canWrite = ["admin", "engineer", "expert", "technician"].includes(API.user.role);
    $("#orderDetail").classList.remove("hidden");
    $("#orderDetail").innerHTML = `
      <div class="card-head"><h3>${UI.esc(o.work_order_no)}</h3><button class="btn ghost tiny" onclick="Pages.closeOrder()">收起</button></div>
      <div class="field-grid">
        <div class="field-item"><small>设备</small><b>${UI.esc(o.device_no)}</b></div>
        <div class="field-item"><small>状态</small><b>${UI.statusTag(o.status)}</b></div>
        <div class="field-item"><small>故障</small><b>${UI.esc(o.fault_code)} ${UI.esc(o.fault_class)}</b></div>
        <div class="field-item"><small>指派 / 基地</small><b>${UI.esc(o.assignee || "-")} · ${UI.esc(o.base)}</b></div>
      </div>
      <div class="safety-banner warn" style="margin-top:12px">安全交底：${UI.esc(o.safety_notice)}</div>
      <div class="section-title">状态流转</div>
      <ul class="timeline">${events.map(e => `<li><span class="dot"></span><div><b>${UI.esc(e.event_type)}</b> · ${UI.esc(o.status)}
        <div class="muted">${UI.fmtTime(e.created_at)} · ${UI.esc(e.source)}</div></div></li>`).join("") || "<li>暂无事件</li>"}</ul>
      ${review ? `<div class="review-box"><b>专家审核：</b>${UI.esc(review.decision)} · ${UI.esc(review.comment || "-")}<div class="muted">${UI.esc(review.reviewer)} ${UI.fmtTime(review.at)}</div></div>` : ""}
      ${feedback ? `<div class="review-box"><b>维修回填：</b>${UI.esc(feedback.result)}
        <div class="muted">工时 ${UI.esc(feedback.actual_hours || "-")}h · ${UI.fmtTime(feedback.at)}</div></div>` : ""}
      ${canReview ? `<div class="review-box"><div class="section-title" style="margin-top:0">专家远程审核</div>
        <div class="filters"><input id="reviewComment" placeholder="审核意见" style="flex:1" />
        <button class="btn primary tiny" onclick="Pages.review('${UI.esc(o.work_order_no)}','approve')">通过</button>
        <button class="btn ghost tiny" onclick="Pages.review('${UI.esc(o.work_order_no)}','need_more_info')">补充信息</button>
        <button class="btn danger tiny" onclick="Pages.review('${UI.esc(o.work_order_no)}','reject')">驳回</button></div></div>` : ""}
      ${canWrite ? `<div class="review-box"><div class="section-title" style="margin-top:0">维修结果回填</div>
        <textarea id="feedbackText" rows="2" placeholder="处理结果、更换备件、试车情况"></textarea>
        <div class="filters" style="margin-top:8px"><input id="feedbackHours" type="number" step="0.5" placeholder="实际工时(h)" style="width:130px" />
        <button class="btn primary tiny" onclick="Pages.feedback('${UI.esc(o.work_order_no)}')">提交并关闭工单</button></div></div>` : ""}`;
    $("#orderDetail").scrollIntoView({ behavior: "smooth", block: "nearest" });
  },

  closeOrder() { $("#orderDetail").classList.add("hidden"); },

  async review(no, decision) {
    try {
      await API.post(`/api/v1/workorders/${encodeURIComponent(no)}/review`,
        { work_order_no: no, decision, comment: ($("#reviewComment") || {}).value || "" });
      UI.toast("审核已提交"); Pages.orderDetail(no); Pages.orders($("#orderStatus").value);
    } catch (e) { UI.toast(e.message, true); }
  },

  async feedback(no) {
    try {
      await API.post("/api/v1/feedback", {
        work_order_no: no, result: ($("#feedbackText") || {}).value || "已处理",
        actual_hours: Number(($("#feedbackHours") || {}).value) || null,
        replaced_parts: [], note: "多端回填"
      });
      UI.toast("维修结果已回填，工单关闭"); Pages.orderDetail(no); Pages.orders($("#orderStatus").value);
    } catch (e) { UI.toast(e.message, true); }
  },

  async monitor() {
    const data = (await API.get("/api/v1/monitor/overview")).data;
    const diag = data.diagnoses || {};
    const totalOrders = (data.workorders || []).reduce((s, x) => s + x.c, 0);
    const cache = data.cache || {};
    const cost = data.cost || {};
    $("#kpiGrid").innerHTML = `
      <div class="kpi"><small>诊断总数</small><b>${diag.total || 0}</b><div class="delta">全链路 Trace 已采集</div></div>
      <div class="kpi"><small>平均置信度</small><b>${UI.fmtNum(diag.avg_conf, 2)}</b><div class="delta">低于 0.60 自动转人工</div></div>
      <div class="kpi"><small>工单总数</small><b>${totalOrders}</b><div class="delta">EAM-MOCK 模拟环境</div></div>
      <div class="kpi"><small>缓存命中率</small><b>${(Number(cache.hit_rate || 0) * 100).toFixed(0)}%</b><div class="delta">节省 ${cache.hits || 0} 次模型调用</div></div>
      <div class="kpi"><small>累计模型成本</small><b>¥${UI.fmtNum(cost.total_cost, 4)}</b><div class="delta">中心/边缘分账计量</div></div>`;
    const routes = data.routes || [];
    const rmax = Math.max(1, ...routes.map(r => r.c));
    $("#routeBars").innerHTML = routes.map(r => `
      <div class="bar-row"><div class="lbl"><span>${UI.esc(r.route)}</span><b>${r.c}</b></div>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round(r.c / rmax * 100)}%"></div></div></div>`).join("")
      || UI.empty("暂无诊断数据");
    const byRoute = (cost.by_route || []);
    $("#costPanel").innerHTML = `<table><thead><tr><th>路由</th><th>模型</th><th>调用</th><th>Token</th><th>成本</th></tr></thead><tbody>
      ${byRoute.map(r => `<tr><td>${UI.esc(r.route)}</td><td>${UI.esc(r.model)}</td><td>${r.calls}</td>
      <td>${r.tin + r.tout}</td><td>¥${UI.fmtNum(r.cost, 4)}</td></tr>`).join("") || '<tr><td colspan="5">暂无成本记录</td></tr>'}
      </tbody></table>`;
    $("#recentTraces").innerHTML = (data.recent_traces || []).map(t => `
      <div class="trace-item" onclick="Pages.showTrace('${t.trace_id}')">
        <div><b>${UI.esc(t.trace_id.slice(0, 12))}…</b><div class="muted">${UI.esc((t.attrs || {}).device_no || "未指定设备")}</div></div>
        <div>${UI.esc((t.attrs || {}).route || "-")} · ${UI.esc((t.attrs || {}).fault_code || "-")}</div>
        <div>${UI.fmtNum(t.duration_ms, 0)} ms</div>
        <div>${t.status === "OK" ? '<span class="tag ok">OK</span>' : `<span class="tag danger">${UI.esc(t.status)}</span>`}</div>
      </div>`).join("") || UI.empty("暂无 Trace");
    $("#redlines").innerHTML = (data.redlines || []).map(r => `<li>${UI.esc(r)}</li>`).join("");
  },

  async admin() {
    const data = (await API.get("/api/v1/admin/overview")).data;
    const c = data.counts || {};
    $("#adminCounts").innerHTML = `<div class="field-grid">
      ${Object.keys(c).map(k => `<div class="field-item"><small>${UI.esc(k)}</small><b>${c[k]}</b></div>`).join("")}
      </div><div class="section-title">按基地设备数</div>
      ${(data.bases || []).map(b => `<div class="bar-row"><div class="lbl"><span>${UI.esc(b.base)}</span><b>${b.devices}</b></div>
      <div class="bar-track"><div class="bar-fill" style="width:${b.devices * 18}%"></div></div></div>`).join("")}`;
    Pages.backups(); Pages.audit(); Pages.tokens();
  },

  async backups() {
    try {
      const data = await API.get("/api/v1/admin/backups");
      $("#backupList").innerHTML = data.data.map(b => `
        <div class="backup-item"><div><b>${UI.esc(b.file)}</b><div class="muted">${UI.fmtTime(b.mtime)} · ${(b.size_bytes / 1024).toFixed(0)} KB</div></div>
        <button class="btn ghost tiny" onclick="Pages.restore('${UI.esc(b.file)}')">恢复</button></div>`).join("") || UI.empty("暂无备份");
    } catch (e) { $("#backupList").innerHTML = UI.empty("无权限或暂无备份"); }
  },

  async backup() {
    try {
      const data = await API.post("/api/v1/admin/backup?note=" + encodeURIComponent($("#backupNote").value || "手工备份"));
      UI.toast("备份完成：" + data.data.file.split("\\").pop()); Pages.backups();
    } catch (e) { UI.toast(e.message, true); }
  },

  async restore(name) {
    if (!confirm("确认从备份 " + name + " 恢复？当前数据将被覆盖。")) return;
    try {
      await API.post("/api/v1/admin/restore?filename=" + encodeURIComponent(name));
      UI.toast("恢复完成，请刷新页面"); setTimeout(() => location.reload(), 1200);
    } catch (e) { UI.toast(e.message, true); }
  },

  async audit() {
    try {
      const data = await API.get("/api/v1/admin/audit?limit=40");
      $("#auditTable tbody").innerHTML = data.data.map(a => `<tr>
        <td>${UI.fmtTime(a.ts)}</td><td>${UI.esc(a.username)}</td><td>${UI.esc(a.role)}</td>
        <td>${UI.esc(a.base)}</td><td>${UI.esc(a.action)}</td><td>${UI.esc(a.method)}</td>
        <td>${UI.esc(a.path)}</td><td>${a.status_code}</td></tr>`).join("") || `<tr><td colspan="8">暂无审计记录</td></tr>`;
    } catch (e) { $("#auditTable tbody").innerHTML = `<tr><td colspan="8">无权限查看审计</td></tr>`; }
  },

  async tokens() {
    try {
      const data = await API.get("/api/v1/admin/tokens");
      $("#tokenList").innerHTML = data.data.map(t => `<div class="backup-item"><span>${UI.esc(t.username)} · ${UI.esc(t.reason)}</span>
        <span class="muted">${UI.fmtTime(t.revoked_at)}</span></div>`).join("") || UI.empty("暂无吊销记录");
    } catch (e) { $("#tokenList").innerHTML = UI.empty("无权限"); }
  },

  async showTrace(traceId) {
    try {
      const data = (await API.get("/api/v1/traces/" + traceId)).data;
      const spans = data.spans || [];
      const max = Math.max(1, ...spans.map(s => s.duration_ms || 0));
      const rows = spans.map(s => `<div class="wf-row ${s.status === "ERROR" ? "err" : ""}">
        <div class="wf-name">${UI.esc(s.name)}<div class="muted">${UI.esc(s.node)}</div></div>
        <div><div class="wf-bar" style="width:${Math.max(3, Math.round((s.duration_ms || 0) / max * 100))}%"></div></div>
        <div class="wf-time">${UI.fmtNum(s.duration_ms, 1)} ms</div></div>`).join("");
      UI.modal("Trace " + traceId.slice(0, 12) + "…", `<p class="muted">${UI.esc(data.trace.attrs.device_no || "")} · ${UI.esc(data.trace.attrs.route || "")} · ${UI.esc(data.resource["service.version"])}</p><div class="waterfall">${rows}</div>`);
    } catch (e) { UI.toast(e.message, true); }
  }
};
