/* =====================================================================
 * charts.js —— 零依赖 SVG 图表库
 * 作用：为原型提供可离线运行的可视化（折线 / 柱状 / 环形 / 进度环 / 关系图谱）
 * 说明：纯字符串拼接返回 SVG 标记，调用方插入 DOM 即可
 * ===================================================================== */
const Charts = (() => {

  /* 通用：数值缩放 */
  const scale = (v, min, max, outMin, outMax) =>
    outMin + ((v - min) / (max - min)) * (outMax - outMin);

  /* ---------- 1. 折线图（单/多系列，带坐标轴与平滑趋势） ---------- */
  function lineChart(opts) {
    const { width = 600, height = 220, labels = [], series = [], yMin, yMax, showArea = true } = opts;
    const pad = { l: 36, r: 14, t: 16, b: 26 };
    const w = width - pad.l - pad.r, h = height - pad.t - pad.b;
    const allVals = series.flatMap(s => s.data);
    const min = yMin ?? Math.min(...allVals) * 0.95;
    const max = yMax ?? Math.max(...allVals) * 1.05;
    const n = labels.length || 1;
    const xStep = w / (n - 1 || 1);

    // X 轴标签（稀疏显示）
    const labelEvery = Math.max(1, Math.ceil(n / 7));
    let xLabels = '';
    labels.forEach((lb, i) => {
      if (i % labelEvery === 0 || i === n - 1) {
        const x = pad.l + i * xStep;
        xLabels += `<text x="${x}" y="${height - 8}" text-anchor="middle" font-size="10" fill="#8a93a6">${lb}</text>`;
      }
    });
    // Y 轴刻度
    const ticks = 4;
    let yTicks = '';
    for (let i = 0; i <= ticks; i++) {
      const v = min + ((max - min) * i) / ticks;
      const y = pad.t + h - (h * i) / ticks;
      yTicks += `<text x="${pad.l - 6}" y="${y + 3}" text-anchor="end" font-size="10" fill="#8a93a6">${formatNum(v)}</text>`;
      yTicks += `<line x1="${pad.l}" y1="${y}" x2="${width - pad.r}" y2="${y}" stroke="#eef1f7" stroke-dasharray="3 3"/>`;
    }
    // 数据线
    let paths = '', dots = '';
    series.forEach(s => {
      const pts = s.data.map((v, i) => [pad.l + i * xStep, pad.t + h - scale(v, min, max, 0, h)]);
      const d = pts.map((p, i) => (i === 0 ? `M${p[0]},${p[1]}` : `L${p[0]},${p[1]}`)).join(' ');
      if (showArea) {
        const area = d + ` L${pts[pts.length - 1][0]},${pad.t + h} L${pts[0][0]},${pad.t + h} Z`;
        paths += `<path d="${area}" fill="${s.color}" opacity="0.10"/>`;
      }
      paths += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.2" stroke-linejoin="round"/>`;
      if (s.showDots) {
        pts.forEach(p => { dots += `<circle cx="${p[0]}" cy="${p[1]}" r="2.6" fill="#fff" stroke="${s.color}" stroke-width="1.6"/>`; });
      }
    });
    return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}" preserveAspectRatio="none">${yTicks}${xLabels}${paths}${dots}</svg>`;
  }

  /* ---------- 2. 柱状图（单系列） ---------- */
  function barChart(opts) {
    const { width = 600, height = 200, labels = [], data = [], color = '#1677ff' } = opts;
    const pad = { l: 36, r: 14, t: 16, b: 26 };
    const w = width - pad.l - pad.r, h = height - pad.t - pad.b;
    const max = Math.max(...data) * 1.15;
    const n = data.length;
    const bw = (w / n) * 0.55;
    let bars = '', yTicks = '';
    for (let i = 0; i <= 4; i++) {
      const v = (max * i) / 4;
      const y = pad.t + h - (h * i) / 4;
      yTicks += `<text x="${pad.l - 6}" y="${y + 3}" text-anchor="end" font-size="10" fill="#8a93a6">${formatNum(v)}</text>`;
      yTicks += `<line x1="${pad.l}" y1="${y}" x2="${width - pad.r}" y2="${y}" stroke="#eef1f7" stroke-dasharray="3 3"/>`;
    }
    data.forEach((v, i) => {
      const bh = (v / max) * h;
      const x = pad.l + (i + 0.5) * (w / n) - bw / 2;
      const y = pad.t + h - bh;
      bars += `<rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="3" fill="${color}" opacity="0.9"/>`;
      bars += `<text x="${x + bw / 2}" y="${y - 5}" text-anchor="middle" font-size="10" fill="#4b5563">${formatNum(v)}</text>`;
      bars += `<text x="${x + bw / 2}" y="${height - 8}" text-anchor="middle" font-size="10" fill="#8a93a6">${labels[i]}</text>`;
    });
    return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}">${yTicks}${bars}</svg>`;
  }

  /* ---------- 3. 迷你折线（Sparkline，无坐标轴） ---------- */
  function sparkline(data, color = '#1677ff', width = 140, height = 36, fill = true) {
    const min = Math.min(...data), max = Math.max(...data);
    const range = max - min || 1;
    const step = width / (data.length - 1 || 1);
    const pts = data.map((v, i) => [i * step, height - 3 - ((v - min) / range) * (height - 8)]);
    const d = pts.map((p, i) => (i === 0 ? `M${p[0]},${p[1]}` : `L${p[0]},${p[1]}`)).join(' ');
    let area = '';
    if (fill) area = `<path d="${d} L${pts[pts.length - 1][0]},${height} L${pts[0][0]},${height} Z" fill="${color}" opacity="0.18"/>`;
    const last = pts[pts.length - 1];
    return `<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">${area}<path d="${d}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/><circle cx="${last[0]}" cy="${last[1]}" r="2.6" fill="${color}"/></svg>`;
  }

  /* ---------- 4. 进度环（环形 + 中心文字） ---------- */
  function ring(percent, opts = {}) {
    const { size = 120, stroke = 11, color = '#1677ff', track = '#eef1f7', label = '', sub = '' } = opts;
    const r = (size - stroke) / 2, c = 2 * Math.PI * r;
    const dash = (percent / 100) * c;
    const cx = size / 2, cy = size / 2;
    return `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}">
      <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${track}" stroke-width="${stroke}"/>
      <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-width="${stroke}"
        stroke-dasharray="${dash} ${c - dash}" stroke-linecap="round" transform="rotate(-90 ${cx} ${cy})"/>
      <text x="${cx}" y="${cy - 2}" text-anchor="middle" font-size="${size * 0.22}" font-weight="700" fill="#1f2937">${label || percent + '%'}</text>
      ${sub ? `<text x="${cx}" y="${cy + size * 0.16}" text-anchor="middle" font-size="${size * 0.1}" fill="#8a93a6">${sub}</text>` : ''}
    </svg>`;
  }

  /* ---------- 5. 环形图（多分类占比） ---------- */
  function donut(data, opts = {}) {
    const { size = 160, stroke = 24, centerLabel = '', centerSub = '' } = opts;
    const total = data.reduce((s, d) => s + d.value, 0) || 1;
    const r = (size - stroke) / 2, c = 2 * Math.PI * r;
    const cx = size / 2, cy = size / 2;
    let acc = 0;
    let segs = '';
    data.forEach(d => {
      const frac = d.value / total;
      const dash = frac * c;
      segs += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${d.color}" stroke-width="${stroke}"
        stroke-dasharray="${dash} ${c - dash}" stroke-dashoffset="${-acc}" transform="rotate(-90 ${cx} ${cy})"/>`;
      acc += dash;
    });
    return `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}">${segs}
      <text x="${cx}" y="${cy - 2}" text-anchor="middle" font-size="${size * 0.2}" font-weight="700" fill="#1f2937">${centerLabel}</text>
      ${centerSub ? `<text x="${cx}" y="${cy + size * 0.14}" text-anchor="middle" font-size="${size * 0.09}" fill="#8a93a6">${centerSub}</text>` : ''}
    </svg>`;
  }

  /* ---------- 6. 关系图谱（节点 + 连线 + 标签） ---------- */
  function graphView(data, opts = {}) {
    const { width = 760, height = 360 } = opts;
    const { nodes, edges } = data;
    // 把节点百分比坐标映射到画布
    const N = nodes.map(nd => ({ ...nd, x: (nd.x / 100) * width, y: (nd.y / 100) * height }));
    const map = Object.fromEntries(N.map(n => [n.id, n]));
    let lines = '';
    edges.forEach(e => {
      const a = map[e.from], b = map[e.to];
      if (!a || !b) return;
      lines += `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="#b7c2d9" stroke-width="1.6" stroke-dasharray="5 4"/>`;
      // 连线标签（中点）—— 空标签不渲染，避免出现多余矩形
      if (e.label) {
        const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        lines += `<rect x="${mx - 22}" y="${my - 9}" width="44" height="16" rx="8" fill="#fff" stroke="#e5e9f2"/>`;
        lines += `<text x="${mx}" y="${my + 3}" text-anchor="middle" font-size="9.5" fill="#4b5563">${e.label}</text>`;
      }
    });
    let nodeEls = '';
    N.forEach(n => {
      nodeEls += `<g>
        <circle cx="${n.x}" cy="${n.y}" r="${n.r}" fill="${n.color}" opacity="0.14"/>
        <circle cx="${n.x}" cy="${n.y}" r="${n.r * 0.62}" fill="${n.color}"/>
        <circle cx="${n.x}" cy="${n.y}" r="${n.r * 0.62}" fill="none" stroke="#fff" stroke-width="2"/>
      </g>`;
      // 多行标签
      const lines2 = String(n.label).split('\n');
      const lh = 12;
      const startY = n.y + n.r * 0.62 + 16;
      lines2.forEach((t, i) => {
        nodeEls += `<text x="${n.x}" y="${startY + i * lh}" text-anchor="middle" font-size="11" font-weight="600" fill="#1f2937">${t}</text>`;
      });
    });
    return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}" class="graph-svg">${lines}${nodeEls}</svg>`;
  }

  /* 数字格式化（万 / 简写） */
  function formatNum(v) {
    if (v >= 10000) return (v / 10000).toFixed(1) + '万';
    if (Number.isInteger(v)) return v.toString();
    return v.toFixed(1);
  }

  /* ---------- 7. 分组柱状图（多系列，用于分块策略 Hit@3 对比） ----------
   * 输入：{ width, height, labels:[类目], groups:[{name,color,data:[..]}], yMax, yUnit }
   * 输出：分组柱状 SVG，含 Y 轴刻度、柱顶数值、X 轴类目 */
  function groupBarChart(opts) {
    const { width = 460, height = 220, labels = [], groups = [], yMax = 100, yUnit = '%' } = opts;
    const pad = { l: 34, r: 12, t: 16, b: 28 };
    const w = width - pad.l - pad.r, h = height - pad.t - pad.b;
    const nGroups = labels.length, nSeries = groups.length;
    const groupW = w / nGroups;
    const barW = Math.min(26, (groupW * 0.62) / nSeries);
    let grid = '', bars = '';
    // Y 轴刻度与网格
    for (let i = 0; i <= 5; i++) {
      const v = (yMax * i) / 5;
      const y = pad.t + h - (h * i) / 5;
      grid += `<text x="${pad.l - 6}" y="${y + 3}" text-anchor="end" font-size="10" fill="#8a93a6">${v}</text>`;
      grid += `<line x1="${pad.l}" y1="${y}" x2="${width - pad.r}" y2="${y}" stroke="#eef1f7"/>`;
    }
    // 每组柱子
    labels.forEach((lb, gi) => {
      const gx = pad.l + gi * groupW;
      const totalBarsW = nSeries * barW + (nSeries - 1) * 4;
      const startX = gx + (groupW - totalBarsW) / 2;
      groups.forEach((g, si) => {
        const v = g.data[gi];
        const bh = (v / yMax) * h;
        const x = startX + si * (barW + 4);
        const y = pad.t + h - bh;
        bars += `<rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="3" fill="${g.color}"/>`;
        bars += `<text x="${x + barW / 2}" y="${y - 5}" text-anchor="middle" font-size="9.5" fill="#4b5563">${v}</text>`;
      });
      bars += `<text x="${gx + groupW / 2}" y="${height - 8}" text-anchor="middle" font-size="10.5" fill="#4b5563">${lb}</text>`;
    });
    return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}">${grid}${bars}</svg>`;
  }

  return { lineChart, barChart, sparkline, ring, donut, graphView, groupBarChart, formatNum };
})();
