/* =====================================================================
 * app.js —— 应用入口 / 信息架构 / 路由 / 统一交互
 * 作用：顶部一级导航 + 动态二级侧边栏 + 视图路由 + 全局交互委托
 * 设计：PrototypeApp 类封装；交互通过 data-* 属性声明式绑定
 * ===================================================================== */
class PrototypeApp {
  constructor() {
    /* 真实 API 客户端与演示数据分离；检索和诊断按钮调用真实后端。 */
    this.api = new IndustrialApiClient();
    const V = Views, K = KbViews;
    /* 路由表：key → { render, module（所属一级模块） } */
    this.routes = {
      'overview':          { render: V.renderOverview, module: 'overview' },
      'diagnosis':         { render: V.renderDiagnosis, module: 'diagnosis' },
      'diagnosis-records': { render: V.renderDiagnosisRecords, module: 'diagnosis' },
      'retrieval':         { render: V.renderRetrieval, module: 'retrieval' },
      'kb':                { render: K.renderKbDashboard, module: 'kb' },
      'kb-doc':            { render: K.renderDocParsing, module: 'kb' },
      'kb-multimodal':     { render: K.renderMultimodal, module: 'kb' },
      'kb-extract':        { render: K.renderExtraction, module: 'kb' },
      'kb-chunk':          { render: K.renderChunking, module: 'kb' },
      'kb-graph':          { render: K.renderGraph, module: 'kb' },
      'workorder':         { render: V.renderWorkOrder, module: 'workorder' },
      'workorder-list':    { render: V.renderWorkOrderList, module: 'workorder' },
      'monitoring':        { render: V.renderMonitoring, module: 'monitoring' },
      'ops':               { render: V.renderOps, module: 'ops' },
      'settings':          { render: V.renderSettings, module: 'settings' },
    };
    /* 顶部一级导航 */
    this.modules = [
      { key: 'overview', label: '首页', home: 'overview' },
      { key: 'diagnosis', label: '智能诊断', home: 'diagnosis' },
      { key: 'retrieval', label: '智能检索', home: 'retrieval' },
      { key: 'workorder', label: '工单管理', home: 'workorder' },
      { key: 'kb', label: '知识库', home: 'kb' },
      { key: 'monitoring', label: '设备监控', home: 'monitoring' },
      { key: 'ops', label: '部署运维', home: 'ops' },
      { key: 'settings', label: '系统设置', home: 'settings' },
    ];
    /* 各一级模块的二级侧边栏菜单（placeholder 为占位项） */
    this.sideMenus = {
      overview: [{ key: 'overview', label: '运行总览', icon: 'home' }],
      diagnosis: [
        { key: 'diagnosis', label: '新建诊断', icon: 'filePlus' },
        { key: 'diagnosis-records', label: '诊断记录', icon: 'history' },
        { label: '报表分析', icon: 'barChart', placeholder: true },
      ],
      retrieval: [
        { key: 'retrieval', label: '知识检索', icon: 'search' },
        { key: 'kb-graph', label: '知识图谱', icon: 'share2' },
        { label: '案例管理', icon: 'folder', placeholder: true },
        { label: '安全规程', icon: 'shieldCheck', placeholder: true },
      ],
      workorder: [
        { key: 'workorder', label: '工单概览', icon: 'fileText' },
        { key: 'workorder-list', label: '工单列表', icon: 'list' },
        { label: '派工管理', icon: 'users', placeholder: true },
        { label: '备件管理', icon: 'box', placeholder: true },
        { label: '专家审核', icon: 'user', placeholder: true },
        { label: '知识沉淀', icon: 'database', placeholder: true },
      ],
      kb: [
        { key: 'kb', label: '知识库构建', icon: 'book' },
        { key: 'kb-doc', label: '文档解析', icon: 'fileSearch' },
        { key: 'kb-multimodal', label: '多模态识别', icon: 'scanLine' },
        { key: 'kb-extract', label: '知识抽取', icon: 'fileText' },
        { key: 'kb-chunk', label: '语义分块', icon: 'box' },
        { key: 'kb-graph', label: '知识图谱', icon: 'share2' },
        { label: '向量管理', icon: 'database', placeholder: true },
        { label: '知识溯源', icon: 'gitBranch', placeholder: true },
      ],
      monitoring: [
        { key: 'monitoring', label: '实时监控', icon: 'monitor' },
        { label: '设备台账', icon: 'cpu', placeholder: true },
        { label: '告警管理', icon: 'bell', placeholder: true },
      ],
      ops: [{ key: 'ops', label: '部署运维', icon: 'server' }],
      settings: [{ key: 'settings', label: '系统设置', icon: 'settings' }],
    };
    /* 顶部平台标题（随模块变化，贴合参考图） */
    this.platformTitles = {
      kb: '智慧港口 · 工业知识工程平台', retrieval: '智慧港口 · 工业设备智能运维平台',
      diagnosis: '智慧港口 · 设备智能诊断平台', workorder: '智慧重工 · 工业设备智能运维平台',
      overview: '工业设备故障智能诊断平台', monitoring: '智慧港口 · 设备智能诊断平台',
      ops: '工业设备故障智能诊断平台', settings: '工业设备故障智能诊断平台',
    };
    this.current = 'overview';
    this.viewEl = document.getElementById('app-view');
  }

  /* 启动 */
  boot() {
    this.renderTopNav();
    this.bindGlobal();
    /* 支持 ?view=kb-graph 等真实路由参数，便于测试逐页复现和截图。 */
    const initialView = new URLSearchParams(location.search).get('view');
    this.navigate(this.routes[initialView] ? initialView : 'overview');
    /* 页面加载读取真实健康状态，不在 API 失败时显示“生产正常”。 */
    this.api.health().then(health => {
      const badge = document.getElementById('api-health');
      badge.textContent = `API ${health.status} · ${health.knowledge.cases} 案例 · ${health.mode}`;
      badge.className = 'tag tag--green';
    }).catch(error => {
      const badge = document.getElementById('api-health');
      badge.textContent = `API 不可用：${error.message}`;
      badge.className = 'tag tag--red';
    });
  }

  /* 渲染顶部一级导航 */
  renderTopNav() {
    document.getElementById('header-tabs').innerHTML =
      this.modules.map(m => `<div class="htab" data-module="${m.key}">${m.label}</div>`).join('');
  }

  /* 路由切换 */
  navigate(key) {
    const route = this.routes[key];
    if (!route) return;
    this.current = key;
    const mod = route.module;
    // 渲染视图
    this.viewEl.innerHTML = route.render();
    // 顶部一级导航高亮 + 平台标题
    document.querySelectorAll('.htab').forEach(el => el.classList.toggle('active', el.dataset.module === mod));
    document.querySelector('.header__title').textContent = this.platformTitles[mod] || '工业设备故障智能诊断平台';
    // 渲染该模块二级侧边栏并高亮当前路由
    const menu = this.sideMenus[mod] || [];
    document.getElementById('sidebar-nav').innerHTML =
      `<div class="sidebar__group">${this.modules.find(m => m.key === mod).label} · 功能导航</div>` +
      menu.map(it => it.placeholder
        ? `<div class="nav-item" data-action="toast" data-msg="「${it.label}」为演示占位，敬请期待" data-type="info">${Icons.icon(it.icon, 17)}<span>${it.label}</span></div>`
        : `<div class="nav-item ${it.key === key ? 'active' : ''}" data-action="nav" data-key="${it.key}">${Icons.icon(it.icon, 17)}<span>${it.label}</span></div>`
      ).join('');
    window.scrollTo({ top: 0 });
    // 模块专用交互
    this.bindSpecific(key);
  }

  /* =================================================================
   * 全局交互委托（声明式 data-* 属性）
   * ================================================================= */
  bindGlobal() {
    document.addEventListener('click', e => {
      // 1. 顶部一级导航：切换到对应模块首页
      const moduleTab = e.target.closest('[data-module]');
      if (moduleTab) {
        const module = this.modules.find(m => m.key === moduleTab.dataset.module);
        if (module) this.navigate(module.home);
        return;
      }
      // 2. 动作类：路由 / Toast / Modal
      const act = e.target.closest('[data-action]');
      if (act) {
        const a = act.dataset.action;
        if (a === 'nav') { this.navigate(act.dataset.key); return; }
        if (a === 'toast') { Toast.show(act.dataset.msg || '操作成功', act.dataset.type || 'info'); return; }
        if (a === 'modal') { this.openModal(act.dataset.modal, act.dataset.idx); return; }
      }
      // 2. 复制
      const cp = e.target.closest('[data-copy]');
      if (cp) { this.copyText(cp.dataset.copy); return; }
      // 3. 折叠面板
      const col = e.target.closest('[data-collapse]');
      if (col) { col.closest('.collapse').classList.toggle('closed'); return; }
      // 4. 开关
      const sw = e.target.closest('[data-switch]');
      if (sw) { sw.classList.toggle('on'); return; }
      // 5. 缩放（图纸 / 图谱）
      const zm = e.target.closest('[data-zoom]');
      if (zm) { this.handleZoom(zm); return; }
      // 6. Tab 切换（支持嵌套，作用于最近的 data-tabs 容器）
      const tab = e.target.closest('[data-tab]');
      if (tab) { this.handleTab(tab); return; }
    });
    // 工单列表搜索过滤
    document.addEventListener('input', e => {
      if (e.target.id === 'wo-search') {
        const q = e.target.value.trim().toLowerCase();
        document.querySelectorAll('#wo-table tbody tr').forEach(tr => {
          tr.style.display = tr.textContent.toLowerCase().includes(q) ? '' : 'none';
        });
      }
    });
    // Esc 关闭弹窗
    document.addEventListener('keydown', e => { if (e.key === 'Escape') Modal.close(); });
  }

  /* Tab 切换：仅作用于同一 data-tabs 容器直接管理的 tab/pane（兼容嵌套） */
  handleTab(tab) {
    const group = tab.closest('[data-tabs]');
    if (!group) return;
    const key = tab.dataset.tab;
    const own = sel => [...group.querySelectorAll(sel)].filter(el => el.closest('[data-tabs]') === group);
    own('[data-tab]').forEach(t => t.classList.toggle('active', t.dataset.tab === key));
    own('[data-pane]').forEach(p => { p.style.display = p.dataset.pane === key ? '' : 'none'; });
  }

  /* 缩放：目标为最近的 .graph-zoom 容器 */
  handleZoom(tool) {
    let scope = tool.parentElement;
    while (scope && !scope.querySelector('.graph-zoom')) scope = scope.parentElement;
    const target = scope ? scope.querySelector('.graph-zoom') : null;
    if (!target) return;
    let z = target._zoom || 1;
    const act = tool.dataset.zoom;
    if (act === 'in') z = Math.min(2, z + 0.15);
    else if (act === 'out') z = Math.max(0.4, z - 0.15);
    else z = 1;
    target._zoom = z;
    target.style.transform = `scale(${z})`;
    const pct = scope.querySelector('[data-zoom-pct]');
    if (pct) pct.textContent = Math.round(z * 100) + '%';
  }

  /* 复制到剪贴板 */
  copyText(text) {
    const done = () => Toast.show('已复制到剪贴板', 'success');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => { this.fallbackCopy(text); done(); });
    } else { this.fallbackCopy(text); done(); }
  }
  fallbackCopy(text) {
    const ta = document.createElement('textarea');
    ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); } catch (e) { /* 忽略 */ }
    ta.remove();
  }

  /* =================================================================
   * 弹窗内容构建（集中管理，key → {title, body, footer, size}）
   * ================================================================= */
  openModal(key, idx) {
    const builders = this.modalBuilders();
    const b = builders[key] || builders.generic;
    Modal.open(b(idx));
  }
  modalBuilders() {
    const D = MockData, r = D.diagnosisResult;
    const diagJson = JSON.stringify({
      fault_classification: r.fault_classification, confidence_score: r.confidence_score,
      risk_level: r.risk_level, urgency_level: r.urgency_level,
      repair_steps: r.repair_steps.map(s => ({ order: s.order, action: s.action })),
      safety_check: r.safety_check,
    }, null, 2);
    return {
      generic: () => ({ title: '详情', body: UI.empty('演示数据，仅供原型展示', 'info') }),
      diagnosisReport: () => ({
        title: '诊断报告 · 结构化六要素 JSON', size: 'lg',
        body: UI.codeBox(diagJson),
        footer: `<button class="btn btn--ghost" data-close>关闭</button><button class="btn btn--primary" data-action="toast" data-msg="诊断报告已导出（演示）" data-type="success">${Icons.icon('download', 14)} 导出报告</button>`,
      }),
      sourceDoc: () => ({
        title: '知识来源追溯 · 查看原文', size: 'lg',
        body: `<div class="kv" style="flex-direction:column;align-items:flex-start;gap:4px"><span class="fs-11 text-3">来源文件</span><b>电气设备维护手册.pdf</b></div>
          <div class="kv" style="flex-direction:column;align-items:flex-start;gap:4px"><span class="fs-11 text-3">章节 / 页码</span><span>第3章 变频器故障处理 · P87-P89</span></div>
          <div class="divider"></div>
          <div class="fs-13" style="line-height:1.9"><b>3.2 故障代码说明 —— ERR04（加速过电流）</b><br>
          变频器在加速过程中，输出电流超过变频器额定电流的 150% 并持续超过 1 分钟，触发 ERR04 过流保护。<br>
          <b>可能原因：</b>① 加速时间设置过短；② 机械侧卡阻（制动器未释放、传动机构卡滞）；③ IGBT 模块异常；④ 输出电缆对地短路。<br>
          <b>处理建议：</b>检查机械传动与制动器，确认散热与接线，必要时更换 IGBT 模块。作业前必须执行 LOTO（断电、挂牌、验电、放电、接地）。</div>`,
      }),
      knowledgePreview: () => ({
        title: '知识详情 · 汇川变频器 ERR04 故障处理',
        body: `<div class="fs-13" style="line-height:1.9">
          <div class="mb-8">${UI.tag('故障案例', 'blue')} ${UI.tag('置信度 98%', 'green')} ${UI.tag('V1.2', 'gray')}</div>
          <b>故障现象：</b>主起升汇川变频器跳红灯报 04，设备无法启动。<br>
          <b>根本原因：</b>IGBT 模块异常或过流保护，机械侧卡阻放大启动电流。<br>
          <b>维修步骤：</b>1. 执行 LOTO 安全隔离；2. 检查传动机构与制动器；3. 检查变频器散热 / 接线 / 模块；4. 复位试运行。<br>
          <b>安全要求：</b>断电、挂牌、验电、放电、接地，等待电容放电 15 分钟。<br>
          <b>来源：</b>50个故障案例库.md · 知识库 v1.0.0</div>`,
      }),
      retrievalPreview: (i) => {
        const it = MockData.retrieval.results[i || 0];
        return {
          title: '检索结果预览', body: `<div class="fs-13" style="line-height:1.9">
            <div class="fs-15 mb-8" style="font-weight:700;color:var(--c-primary)">${it.title}</div>
            <div class="mb-8">${UI.tag(it.type, 'gray')} ${UI.tag(it.rel, it.relType)} ${UI.tag('相似度 ' + it.sim, 'green')}</div>
            <div class="mb-8">${it.snippet}</div>
            <div class="text-3 fs-12">来源：${it.src}　更新：${it.date}</div>
            <div class="divider"></div><div>此处展示知识片段完整内容、关联图谱路径与来源追溯（演示）。</div></div>`,
        };
      },
      manualReview: () => ({
        title: '人工审核 / 专家审核',
        body: `<div class="banner banner--info mb-12">${Icons.icon('info', 16)}<div>低置信度（&lt;75%）或高风险诊断将强制转人工审核，符合工单 03-3 安全兜底要求。</div></div>
          <div class="field"><label>审核意见</label><textarea class="textarea" placeholder="请输入审核意见…"></textarea></div>
          <div class="field"><label>审核结论</label><select class="select"><option>通过（确认诊断结果）</option><option>驳回（重新诊断）</option><option>转专家会诊</option></select></div>`,
        footer: `<button class="btn btn--ghost" data-close>取消</button><button class="btn btn--primary" data-action="toast" data-msg="审核意见已提交" data-type="success" data-close>提交审核</button>`,
      }),
      review: () => ({
        title: '人工复核',
        body: `<div class="banner banner--warn mb-12">${Icons.icon('alertTriangle', 16)}<div>以下字段需人工复核确认后方可入库。</div></div>
          <table class="table"><thead><tr><th>字段</th><th>问题</th><th>建议处理</th></tr></thead><tbody>
          <tr><td>spare_part_no</td><td>备件编码缺失</td><td>补充备件编码或标记为通用件</td></tr>
          <tr><td>safety_requirement</td><td>安全要求不明确</td><td>关联 LOTO 安全规程补全</td></tr>
          <tr><td>PLC 连接关系</td><td>图纸中 PLC 与外部设备连接关系</td><td>人工核对图纸后确认</td></tr></tbody></table>`,
        footer: `<button class="btn btn--ghost" data-close>取消</button><button class="btn btn--primary" data-action="toast" data-msg="复核完成，已提交" data-type="success" data-close>确认复核</button>`,
      }),
      assign: () => ({
        title: '确认派工',
        body: `<div class="flex gap-12 items-center mb-12"><div class="avatar-lg">王</div><div><div class="fs-15" style="font-weight:700">王强（高级技师）</div><div class="fs-12 text-3">技能：变频器维修、港口设备 · 当前负荷 2/5（较空闲）</div></div></div>
          <div class="kv"><span class="kv__k">工单号</span><span class="kv__v">WO20261124-000123</span></div>
          <div class="kv"><span class="kv__k">预计到达</span><span class="kv__v">30 分钟</span></div>
          <div class="kv"><span class="kv__k">携带备件</span><span class="kv__v">IGBT模块（SP-INV-IGBT-03）× 1</span></div>`,
        footer: `<button class="btn btn--ghost" data-close>取消</button><button class="btn btn--primary" data-action="toast" data-msg="派工成功，已通知王强" data-type="success" data-close>确认派工</button>`,
      }),
      spareDetail: () => ({
        title: '备件库存详情',
        body: `<table class="table"><thead><tr><th>仓库</th><th>库存数量</th><th>库位</th><th>状态</th></tr></thead><tbody>
          <tr><td>东营仓</td><td><b>12 件</b></td><td>A-02-08</td><td>${UI.tag('有库存', 'green')}</td></tr>
          <tr><td>华东仓</td><td>6 件</td><td>B-11-03</td><td>${UI.tag('可调配', 'blue')}</td></tr>
          <tr><td>华南仓</td><td>4 件</td><td>C-05-12</td><td>${UI.tag('可调配', 'blue')}</td></tr></tbody></table>
          <div class="divider"></div><div class="fs-13">备件：IGBT模块 FF450R12KE4（英飞凌）· ABC 分类 A 类 · 安全库存 1 件</div>`,
      }),
      eamDetail: () => ({
        title: 'EAM / ERP 工单详情',
        body: `<div class="kv"><span class="kv__k">EAM 工单号</span><span class="kv__v">EAM20261124-00876</span></div>
          <div class="kv"><span class="kv__k">ERP 工单号</span><span class="kv__v">ERP20261124-00432</span></div>
          <div class="kv"><span class="kv__k">同步状态</span><span class="kv__v" style="color:var(--c-success)">已创建 / 已同步</span></div>
          <div class="divider"></div><div class="fs-13 text-2">工单已通过 EAM/ERP 接口（写工具经权限校验后调用）创建，备件出库单已关联。</div>`,
      }),
      complete: () => ({
        title: '标记维修完成',
        body: `<div class="field"><label>维修结果</label><select class="select"><option>修复成功，设备恢复正常</option><option>临时处理，需跟踪观察</option><option>未修复，转专家会诊</option></select></div>
          <div class="field"><label>维修记录</label><textarea class="textarea" placeholder="更换 IGBT 模块，检查散热与接线，复位试运行正常…"></textarea></div>
          <div class="field"><label>实际耗时（小时）</label><input class="input" value="1.5"/></div>
          <div class="banner banner--info">${Icons.icon('info', 16)}<div>提交后将自动执行结果回填 EAM/ERP，并触发知识沉淀。</div></div>`,
        footer: `<button class="btn btn--ghost" data-close>取消</button><button class="btn btn--primary" data-action="toast" data-msg="维修完成，已回填并沉淀知识" data-type="success" data-close>提交</button>`,
      }),
      processLog: () => ({
        title: '处理过程 / 日志', size: 'lg',
        body: UI.timeline(MockData.workOrder.processLog.map(p => ({ time: p.time, text: `<b>${p.actor}</b>：${p.action}`, state: 'done' }))),
      }),
      parseDetail: () => ({
        title: '解析详情 · 汇川变频器用户手册.pdf',
        body: `<div class="fs-13">
          ${[['所属分类', '设备手册'], ['页码范围', '1-120'], ['章节标题', '3.2 故障代码说明'], ['表格数量', '12'], ['图片数量', '48'], ['解析耗时', '12.5s'], ['解析状态', '解析成功']].map(([k, v]) => `<div class="kv"><span class="kv__k">${k}</span><span class="kv__v">${v}</span></div>`).join('')}
          <div class="divider"></div><div class="fs-12 text-3">结构化结果：已生成 128 个知识片段，写入向量库与知识图谱。</div></div>`,
      }),
      chunkJson: () => ({
        title: '完整结构化数据', size: 'lg',
        body: UI.codeBox(JSON.stringify({
          device_type: '变频器', device_id: 'INV-VC300', fault_code: 'ERR04',
          fault_symptom: '设备启动不了，红灯报警', root_cause: 'IGBT模块异常或过流保护',
          repair_action: '检查驱动模块并更换IGBT', safety_requirement: '断电挂牌，放电后操作',
          confidence: 0.985, needs_review: false,
          evidence: { source: '50个故障案例库.md', page: 3, chunk_id: 'CHK_20251124_0001' },
        }, null, 2)),
      }),
      versionDetail: () => ({
        title: '版本 / 任务详情',
        body: `<div class="kv"><span class="kv__k">版本号</span><span class="kv__v">v1.0.0</span></div>
          <div class="kv"><span class="kv__k">Chunk 数</span><span class="kv__v">48,732</span></div>
          <div class="kv"><span class="kv__k">向量库大小</span><span class="kv__v">8.6 GB</span></div>
          <div class="kv"><span class="kv__k">索引类型</span><span class="kv__v">HNSW</span></div>
          <div class="kv"><span class="kv__k">Hit@3</span><span class="kv__v" style="color:var(--c-success)">94.3%</span></div>`,
      }),
      graphFull: () => ({
        title: '工业知识图谱关系图谱（全屏）', size: 'lg',
        body: Charts.graphView(MockData.graph, { width: 760, height: 420 }),
      }),
    };
  }

  /* =================================================================
   * 模块专用交互绑定
   * ================================================================= */
  bindSpecific(key) {
    if (key === 'diagnosis') {
      const btn = document.getElementById('btn-diagnose');
      if (btn) btn.addEventListener('click', () => this.runDiagnosis());
    }
    if (key === 'retrieval') this.bindRetrieval();
    if (key === 'kb-doc') this.bindDocParsing();
  }

  /* 智能诊断：调用真实 API，并据服务端六要素更新当前结果区域。 */
  async runDiagnosis() {
    const steps = document.querySelectorAll('#diag-steps .dstep');
    const resultNode = document.getElementById('diag-result');
    const button = document.getElementById('btn-diagnose');
    if (!steps.length || button.disabled) return;
    button.disabled = true;
    button.innerHTML = `${Icons.icon('refresh', 15)} 正在调用诊断 API…`;
    steps.forEach((el, i) => {
      el.className = 'dstep dstep--todo';
      el.querySelector('.dstep__icon').innerHTML = i + 1;
      el.querySelector('.dstep__detail').textContent = '等待服务端执行';
    });
    if (resultNode) resultNode.style.opacity = '0.55';
    try {
      const result = await this.api.diagnose({
        query: MockData.diagnosisSession.query,
        equipment_code: MockData.device.device_id,
        fault_code: 'ERR04', base_id: 'BASE-A', loto_steps: [], loto_permit_id: '',
      });
      window.lastDiagnosis = result;
      steps.forEach((el, i) => {
        el.className = 'dstep dstep--done';
        el.querySelector('.dstep__icon').innerHTML = Icons.icon('check', 13);
        el.querySelector('.dstep__detail').textContent = i === 1 ? `真实案例命中 ${result.evidence.length} 条` : '服务端执行完成';
      });
      const title = resultNode.querySelector('.rb-title');
      const desc = resultNode.querySelector('.rb-desc');
      const stamp = resultNode.querySelector('.stamp');
      const confidence = resultNode.querySelector('.metric__val');
      if (title) title.textContent = `故障分类：${result.six_elements.fault_classification}`;
      if (desc) desc.textContent = `真实案例根因：${result.six_elements.root_cause}`;
      if (stamp) stamp.textContent = `${result.status} · ${result.diagnosis_id}`;
      if (confidence) confidence.innerHTML = `${Math.round(result.confidence * 100)}<span class="fs-15">%</span>`;
      Toast.show(`真实诊断完成：${result.status}，证据 ${result.evidence.length} 条`, result.status === 'COMPLETED' ? 'success' : 'warn');
    } catch (error) {
      Toast.show(`诊断请求失败：${error.message}`, 'error');
    } finally {
      if (resultNode) resultNode.style.opacity = '1';
      button.disabled = false;
      button.innerHTML = `重新诊断 ${Icons.icon('play', 15)}`;
    }
  }

  /* 智能检索：结果 Tab 过滤 + 开始检索 */
  bindRetrieval() {
    const tabs = document.querySelectorAll('#retrieval-tabs .tab-item');
    tabs.forEach(t => t.addEventListener('click', () => {
      tabs.forEach(x => x.classList.remove('active'));
      t.classList.add('active');
      const key = t.dataset.rtab, label = t.dataset.label;
      document.querySelectorAll('#retrieval-list .retrieval-item').forEach(it => {
        it.style.display = (key === 'all' || it.dataset.type === label) ? '' : 'none';
      });
    }));
    const btn = document.getElementById('btn-retrieve');
    if (btn) btn.addEventListener('click', async () => {
      if (btn.disabled) return;
      btn.disabled = true;
      btn.innerHTML = `${Icons.icon('refresh', 16)} 正在检索真实案例…`;
      try {
        const query = document.getElementById('retrieval-q').value;
        const response = await this.api.retrieve(query);
        const list = document.getElementById('retrieval-list');
        list.innerHTML = response.hits.length ? response.hits.map((hit, i) => `<div class="flex gap-12 py-2 retrieval-item" data-type="故障案例" style="border-bottom:1px solid var(--c-border-light);padding:14px 0">
          <div style="width:26px;height:26px;border-radius:50%;background:var(--c-primary-bg);color:var(--c-primary);display:grid;place-items:center;font-weight:700;flex-shrink:0">${i + 1}</div>
          <div style="flex:1"><div class="fs-15" style="font-weight:600;color:var(--c-primary)">${this.api.escapeHtml(hit.title)}</div>
          <div class="fs-12 text-2 mt-8">${this.api.escapeHtml(hit.content.slice(0, 220))}…</div>
          <div class="fs-11 text-3 mt-8">真实来源：${this.api.escapeHtml(hit.source)}　匹配度：${hit.score}　BM25：${hit.channel_scores.bm25}　向量：${hit.channel_scores.vector}</div></div>
        </div>`).join('') : '<div class="banner banner--warn">未检索到可溯源案例，请补充设备型号、故障码和测量值。</div>';
        Toast.show(`真实检索完成：返回 ${response.hits.length} 条，耗时 ${response.elapsed_ms}ms`, response.degraded ? 'warn' : 'success');
      } catch (error) {
        Toast.show(`检索失败：${error.message}`, 'error');
      } finally {
        btn.disabled = false;
        btn.innerHTML = `${Icons.icon('search', 16)} 开始检索`;
      }
    });
  }

  /* 文档解析：暂停 / 继续任务 */
  bindDocParsing() {
    const btn = document.getElementById('btn-parse-toggle');
    if (!btn) return;
    btn.addEventListener('click', () => {
      const running = btn.dataset.running === '1';
      btn.dataset.running = running ? '0' : '1';
      btn.innerHTML = running ? `${Icons.icon('play', 14)} 继续任务` : `${Icons.icon('pause', 14)} 暂停任务`;
      Toast.show(running ? '解析任务已暂停' : '解析任务已继续', running ? 'warn' : 'success');
    });
  }
}

/* 暴露给全局（视图内联跳转备用） */
const App = { navigate: key => instance.navigate(key) };
let instance;
document.addEventListener('DOMContentLoaded', () => {
  instance = new PrototypeApp();
  instance.boot();
});
