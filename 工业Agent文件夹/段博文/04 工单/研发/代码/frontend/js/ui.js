/* UI 工具：选择器、转义、提示、弹窗、状态标签 */
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

const UI = {
  esc(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  },
  toast(msg, isError) {
    const box = $("#toast");
    box.textContent = msg;
    box.className = "toast show" + (isError ? " err" : "");
    clearTimeout(UI._timer);
    UI._timer = setTimeout(() => { box.className = "toast"; }, 3200);
  },
  modal(title, html) {
    $("#modalTitle").textContent = title;
    $("#modalContent").innerHTML = html;
    $("#modal").classList.remove("hidden");
  },
  closeModal() { $("#modal").classList.add("hidden"); },
  statusTag(status) {
    const map = { "待派工": "warn", "已派工": "", "维修中": "warn", "待专家审核": "warn",
      "已审核": "ok", "已完成": "ok", "已关闭": "ok", "已驳回": "danger", "待补充": "warn" };
    return `<span class="tag ${map[status] || ""}">${UI.esc(status || "-")}</span>`;
  },
  priorityTag(p) {
    return `<span class="tag ${p === "P0" ? "p0" : (p === "P1" ? "p1" : "")}">${UI.esc(p || "-")}</span>`;
  },
  fmtTime(iso) {
    if (!iso) return "-";
    return String(iso).replace("T", " ").replace("+08:00", "").slice(0, 19);
  },
  fmtNum(v, digits) {
    if (v === null || v === undefined || isNaN(Number(v))) return "-";
    return Number(v).toFixed(digits === undefined ? 2 : digits);
  },
  empty(text) { return `<div class="empty-state" style="min-height:160px"><p>${UI.esc(text)}</p></div>`; }
};
