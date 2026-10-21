/* inGrid — Dashboard page controller.
 * 五大模块全部接 Agent 后端真实数据：
 *   活跃任务    /api/scans + /api/scans/{id}/status（运行中任务的真实阶段）
 *   Token 用量  /api/metrics/token-usage（llm.chat 的 usage 埋点落库）
 *   任务概览    /api/scans
 *   问题发现    /api/reports + /api/reports/{id}（聚合真实 findings）
 *   系统状态    /api/health + /api/settings
 * 后端未启动时各模块显示空状态/连接提示，绝不渲染假数据。
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var api = window.CP.api;
  var scan = window.CP.scanService;
  var reportsSvc = window.CP.reportService;

  function el(id) { return ui.byId(id); }
  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }
  function fmtK(n) {
    if (n >= 1000000) return (n / 1000000).toFixed(2) + 'M';
    if (n >= 1000) return (n / 1000).toFixed(1) + 'K';
    return String(n);
  }

  /* ================= Token 用量（真实计量） ================= */

  function chartColor(i) {
    var v = getComputedStyle(document.documentElement).getPropertyValue('--chart-' + ((i % 5) + 1));
    return (v || '').trim() || ['#533afd', '#ea343a', '#2578ce', '#b02ed2', '#108482'][i % 5];
  }

  /* Catmull-Rom → cubic bezier 平滑折线 */
  function smoothPath(pts) {
    if (pts.length < 2) return '';
    var d = 'M' + pts[0][0].toFixed(1) + ',' + pts[0][1].toFixed(1);
    for (var i = 0; i < pts.length - 1; i++) {
      var p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
      var c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      var c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += 'C' + c1x.toFixed(1) + ',' + c1y.toFixed(1) + ' ' + c2x.toFixed(1) + ',' + c2y.toFixed(1) + ' ' + p2[0].toFixed(1) + ',' + p2[1].toFixed(1);
    }
    return d;
  }

  var tokenState = { range: '24h', data: null, geom: null, svg: null };

  function renderTokenCard() {
    var data = tokenState.data;
    if (!data || !data.models.length) {
      el('token-chart').innerHTML =
        '<div class="empty" style="min-height:14rem"><i class="ic ic-lg" data-lucide="line-chart"></i>' +
        '<span>' + t('No token usage recorded yet — run a scan with an LLM configured') + '</span></div>';
      el('token-totals').innerHTML = '';
      ui.refreshIcons();
      return;
    }

    var models = data.models, points = data.points;
    /* 先渲染下方汇总卡，再量图表可用高度 —— 顺序反了会按"汇总区还没占位"的高度作图，
       汇总卡一落位，图表就比容器高，压在模型名和总计消耗上 */
    renderTokenTotals();
    var chartEl = el('token-chart');
    var W = Math.max(420, Math.floor(chartEl.clientWidth) || 640);
    var H = Math.max(180, Math.floor(chartEl.clientHeight) || 220);
    var PL = 46, PR = 12, PT = 12, PB = 26;
    var iw = W - PL - PR, ih = H - PT - PB;
    var n = points.length;
    var max = 1;
    points.forEach(function (p) {
      models.forEach(function (m) { if ((p.values[m] || 0) > max) max = p.values[m]; });
    });
    max = Math.ceil(max * 1.15);

    function X(i) { return PL + (n === 1 ? iw / 2 : (i / (n - 1)) * iw); }
    function Y(v) { return PT + ih - (v / max) * ih; }

    var defs = '', lines = '', areas = '';
    models.forEach(function (m, mi) {
      var color = chartColor(mi);
      defs += '<linearGradient id="tk-g' + mi + '" x1="0" y1="0" x2="0" y2="1">' +
        '<stop offset="0%" stop-color="' + color + '" stop-opacity="0.28"/>' +
        '<stop offset="100%" stop-color="' + color + '" stop-opacity="0.02"/></linearGradient>';
      var pts = points.map(function (p, i) { return [X(i), Y(p.values[m] || 0)]; });
      var line = smoothPath(pts);
      lines += '<path d="' + line + '" fill="none" stroke="' + color + '" stroke-width="1.8"/>';
      areas += '<path d="' + line + 'L' + X(n - 1).toFixed(1) + ',' + (PT + ih) + 'L' + X(0).toFixed(1) + ',' + (PT + ih) + 'Z" fill="url(#tk-g' + mi + ')"/>';
    });

    var grid = '', ylabels = '';
    for (var g = 0; g <= 4; g++) {
      var gy = PT + ih - (g / 4) * ih;
      grid += '<line x1="' + PL + '" y1="' + gy + '" x2="' + (W - PR) + '" y2="' + gy + '" stroke="currentColor" stroke-opacity="0.14" stroke-dasharray="3 3"/>';
      ylabels += '<text x="' + (PL - 8) + '" y="' + (gy + 3.5) + '" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.55" font-family="var(--font-mono)">' + fmtK(Math.round((g / 4) * max)) + '</text>';
    }
    var step = Math.ceil(n / 8), xlabels = '';
    for (var xi = 0; xi < n; xi += step) {
      xlabels += '<text x="' + X(xi).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.55" font-family="var(--font-mono)">' + ui.esc(points[xi].time) + '</text>';
    }

    el('token-chart').innerHTML =
      '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Token usage chart">' +
      '<defs>' + defs + '</defs>' + grid + ylabels + xlabels + areas + lines +
      '<line id="tk-cross" y1="' + PT + '" y2="' + (PT + ih) + '" stroke="currentColor" stroke-opacity="0.35" style="display:none"/>' +
      '<g id="tk-dots"></g>' +
      '<rect id="tk-overlay" x="' + PL + '" y="' + PT + '" width="' + iw + '" height="' + ih + '" fill="transparent"/>' +
      '</svg>' +
      '<div class="tk-tip" id="tk-tip"></div>';

    tokenState.geom = { W: W, H: H, PL: PL, iw: iw, X: X, Y: Y };
    tokenState.svg = el('token-chart').querySelector('svg');

    var overlay = el('tk-overlay'), cross = el('tk-cross'), dots = el('tk-dots'), tip = el('tk-tip');
    function hide() { cross.style.display = 'none'; dots.innerHTML = ''; tip.classList.remove('show'); }
    overlay.addEventListener('mouseleave', hide);
    overlay.addEventListener('mousemove', function (e) {
      var rect = tokenState.svg.getBoundingClientRect();
      var scale = rect.width / tokenState.geom.W;
      var x = (e.clientX - rect.left) / scale;
      var idx = Math.round(((x - tokenState.geom.PL) / tokenState.geom.iw) * (n - 1));
      idx = Math.max(0, Math.min(n - 1, idx));
      var px = tokenState.geom.X(idx);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px);
      cross.style.display = '';
      var dh = '', total = 0, rows = '';
      models.forEach(function (m, mi) {
        var v = points[idx].values[m] || 0;
        total += v;
        dh += '<circle cx="' + px.toFixed(1) + '" cy="' + tokenState.geom.Y(v).toFixed(1) + '" r="3.2" fill="' + chartColor(mi) + '" stroke="var(--card)" stroke-width="1.2"/>';
      });
      dots.innerHTML = dh;
      for (var mi = models.length - 1; mi >= 0; mi--) {
        rows += '<div class="tt-row"><span class="tt-dot" style="background:' + chartColor(mi) + '"></span>' +
          '<span class="tt-name">' + ui.esc(models[mi]) + '</span>' +
          '<span class="tt-val">' + fmtK(points[idx].values[models[mi]] || 0) + '</span></div>';
      }
      tip.innerHTML = '<div class="tt-head"><span class="tt-time">' + ui.esc(points[idx].time) + '</span>' +
        '<span class="tt-total">' + t('Total') + ' ' + fmtK(total) + '</span></div>' + rows;
      var wrapRect = el('token-chart').getBoundingClientRect();
      var tipX = e.clientX - wrapRect.left + 14;
      if (tipX > wrapRect.width - 180) tipX = e.clientX - wrapRect.left - 180;
      tip.style.left = tipX + 'px';
      tip.style.top = Math.max(4, e.clientY - wrapRect.top - 20) + 'px';
      tip.classList.add('show');
    });
  }

  function renderTokenTotals() {
    var data = tokenState.data;
    if (!data || !data.models.length) { el('token-totals').innerHTML = ''; return; }
    var html = '';
    data.models.forEach(function (m, mi) {
      html += '<div class="model-total"><span class="mt-name"><span class="mt-dot" style="background:' + chartColor(mi) + '"></span><span class="mt-text">' + ui.esc(m) + '</span></span>' +
        '<span class="mt-val">' + fmtK(data.totalsByModel[m] || 0) + '</span></div>';
    });
    html += '<div class="model-total grand"><span class="mt-name"><span class="mt-text">' + t('Total consumption') + '</span></span>' +
      '<span class="mt-val">' + fmtK(data.grandTotal || 0) + '</span></div>';
    el('token-totals').innerHTML = html;
  }

  async function loadTokenUsage() {
    try {
      tokenState.data = await api.get('/api/metrics/token-usage?range=' + tokenState.range);
    } catch (e) {
      tokenState.data = null;
    }
    renderTokenCard();
    /* 首帧字体/布局未稳定时再量一次，宽高差超过 8px 就重绘 */
    requestAnimationFrame(function () {
      var w = Math.floor(el('token-chart').clientWidth);
      var h = Math.floor(el('token-chart').clientHeight);
      if (tokenState.data && tokenState.data.models.length && tokenState.geom &&
          (Math.abs(w - tokenState.geom.W) > 8 || Math.abs(h - tokenState.geom.H) > 8)) {
        renderTokenCard();
      }
    });
  }

  function initTokenCard() {
    loadTokenUsage();
    el('token-range').addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-range]');
      if (!btn || btn.classList.contains('active')) return;
      el('token-range').querySelectorAll('button').forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      tokenState.range = btn.getAttribute('data-range');
      loadTokenUsage();
    });
    /* 窗口/侧栏尺寸变化时按新宽度重绘，保持固定高度 */
    var resizeTimer = null;
    window.addEventListener('resize', function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        if (tokenState.data && tokenState.data.models.length) renderTokenCard();
      }, 200);
    });
    /* 折叠侧栏只切 .app 的 class，不触发 window.resize，图表容器却真的变宽了 ——
       用 ResizeObserver 兜住。尺寸没变就不重绘，不会自激 */
    if (window.ResizeObserver) {
      var queued = false;
      new ResizeObserver(function () {
        if (queued) return;
        queued = true;
        requestAnimationFrame(function () {
          queued = false;
          var g = tokenState.geom;
          if (!g || !tokenState.data || !tokenState.data.models.length) return;
          var w = Math.floor(el('token-chart').clientWidth);
          var h = Math.floor(el('token-chart').clientHeight);
          if (Math.abs(w - g.W) > 8 || Math.abs(h - g.H) > 8) renderTokenCard();
        });
      }).observe(el('token-chart'));
    }
  }

  /* ================= 数据加载 ================= */

  var state = { tasks: [], reports: [], health: null, settings: null, timer: null };

  function isToday(ts) {
    if (!ts) return false;
    var d = new Date(ts), n = new Date();
    return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
  }
  function within24h(ts) { return ts && (Date.now() - ts) < 24 * 3600 * 1000; }

  function taskLabel(r) {
    if (r.type === 'images') return r.productName || '上传商品图片';
    return r.productName || r.keyword || r.target || r.id;
  }

  /* ---------- 顶部统计卡 ---------- */
  function renderStatCards() {
    var tasks = state.tasks;
    var today = tasks.filter(function (r) { return isToday(r.startedAt || r.createdAt); }).length;
    var running = tasks.filter(function (r) { return ['running', 'pending', 'queued'].indexOf(r.status) !== -1; }).length;
    var findings24h = tasks.reduce(function (acc, r) {
      return acc + (within24h(r.startedAt || r.createdAt) ? (r.findingCount || 0) : 0);
    }, 0);
    var token24h = tokenState.data && tokenState.range === '24h'
      ? tokenState.data.grandTotal
      : (state.token24h || 0);

    var cards = [
      { icon: 'list-checks', label: t("Today's tasks"), value: today },
      { icon: 'radar', label: t('Active tasks'), value: running },
      { icon: 'shield-alert', label: t('Findings (24h)'), value: findings24h },
      { icon: 'coins', label: t('Tokens (24h)'), value: fmtK(token24h) }
    ];
    el('stat-cards').innerHTML = cards.map(function (c) {
      return '<div class="stat-card"><div class="flex items-center justify-between">' +
        '<span class="meta">' + ui.esc(c.label) + '</span><i class="ic" data-lucide="' + c.icon + '"></i></div>' +
        '<span class="metric-value num">' + c.value + '</span></div>';
    }).join('');
    ui.refreshIcons();
  }

  /* ---------- 活跃任务 ---------- */
  async function renderActiveTasks() {
    var running = state.tasks.filter(function (r) { return ['running', 'pending', 'queued'].indexOf(r.status) !== -1; });
    el('active-count').textContent = running.length ? running.length + ' ' + t('running') : '';
    if (!running.length) {
      el('active-tasks').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="activity"></i><span>' + t('No active tasks — launch one from the New page') + '</span></div>';
      ui.refreshIcons();
      return;
    }
    /* /api/scans 摘要不含 stages；运行中的任务逐个取状态详情拿到真实阶段 */
    var detailed = await Promise.all(running.slice(0, 6).map(function (r) {
      return scan.getStatus(r.id).catch(function () { return null; });
    }));

    el('active-tasks').innerHTML = running.slice(0, 6).map(function (r, i) {
      var detail = detailed[i] || {};
      var progress = detail.progress != null ? detail.progress : (r.progress || 0);
      var stages = Array.isArray(detail.stages) && detail.stages.length ? detail.stages : null;
      var names = stages ? stages.map(function (s) { return s.name; }) : scan.EXACT_STAGES.map(function (s) { return s.name; });
      var idx = Math.min(names.length - 1, Math.floor((progress / 100) * names.length));
      /* 阶段状态：后端取值为 pending / running / completed / failed（见 Agent/app/engine.py:75），
         有真实 stages 用它，否则按进度折算。注意不是 'done'，写错会让圆点全部停在灰色待处理态 */
      var marks = names.map(function (_, j) {
        var st = stages ? ((stages[j] && stages[j].status) || 'pending') : (j < idx ? 'completed' : j === idx ? 'running' : 'pending');
        return st === 'completed' ? 'done' : st === 'running' ? 'now' : st === 'failed' ? 'err' : '';
      });
      /* ○─○─○ 阶段圆点：只用颜色表达进度，不配文字；连接线可压缩到 0 宽度，绝不会撑出横向滚动条 */
      var rail = names.map(function (name, j) {
        var dot = '<span class="sd ' + marks[j] + '" title="' + ui.esc(t(name)) + '"></span>';
        return j === 0 ? dot : '<i class="sd-line ' + (marks[j - 1] === 'done' ? 'done' : '') + '"></i>' + dot;
      }).join('');
      return '<div class="task-item">' +
        '<div class="flex items-center justify-between gap-2">' +
        '<span class="cell-title truncate">' + ui.esc(taskLabel(r)) + '</span>' +
        '<span class="tag">' + ui.esc(r.platform || r.type || '') + '</span></div>' +
        '<div class="meta mono" style="margin-top:0.15rem">' + ui.esc(r.id) + ' · ' + ui.fmtAgo(r.startedAt || r.createdAt) + '</div>' +
        '<div class="stage-row"><span class="stage-dots">' + rail + '</span>' +
        '<span class="mono num tiny">' + progress + '%</span></div></div>';
    }).join('');
  }

  /* ---------- 任务概览 ---------- */
  function renderOverview() {
    var dist = { completed: 0, running: 0, pending: 0, failed: 0, stopped: 0 };
    state.tasks.forEach(function (r) {
      if (r.status === 'completed') dist.completed++;
      else if (r.status === 'running') dist.running++;
      else if (r.status === 'failed') dist.failed++;
      else if (r.status === 'stopped') dist.stopped++;
      else dist.pending++;
    });
    el('overview-count').textContent = state.tasks.length + ' ' + t('tasks');
    var items = [
      { key: 'Completed', val: dist.completed, badge: 'badge-success' },
      { key: 'Running', val: dist.running, badge: 'badge-running' },
      { key: 'Pending', val: dist.pending, badge: 'badge-pending' },
      { key: 'Failed', val: dist.failed + dist.stopped, badge: 'badge-error' }
    ];
    el('status-dist').innerHTML = items.map(function (it) {
      return '<div class="stat-card"><span class="meta">' + t(it.key) + '</span>' +
        '<span class="metric-value num">' + it.val + '</span>' +
        '<span class="badge ' + it.badge + '"><span class="dot"></span>' + t(it.key) + '</span></div>';
    }).join('');

    var recent = state.tasks.slice().sort(function (a, b) {
      return (b.startedAt || b.createdAt || 0) - (a.startedAt || a.createdAt || 0);
    }).slice(0, 5);
    if (!recent.length) {
      el('recent-tasks').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="activity"></i><span>' + t('No scans yet — launch one from the New page') + '</span></div>';
      ui.refreshIcons();
      return;
    }
    var rows = recent.map(function (r) {
      return '<tr>' +
        '<td>' + ui.statusBadge(r.status) + '</td>' +
        '<td><div class="cell-main"><span class="cell-title">' + ui.esc(taskLabel(r)) + '</span>' +
        '<span class="cell-sub">' + ui.esc(r.platform || '') + '</span></div></td>' +
        '<td class="num">' + (r.findingCount || 0) + '</td>' +
        '<td class="mono num">' + ui.fmtTime(r.startedAt || r.createdAt) + '</td>' +
        '<td class="text-right"><a class="btn btn-sm btn-secondary" href="report-detail.html?id=' + encodeURIComponent(r.id) + '">' + t('View Report') + '</a></td>' +
        '</tr>';
    }).join('');
    el('recent-tasks').innerHTML = '<div class="table-wrap"><table class="table"><thead><tr>' +
      '<th>' + t('Status') + '</th><th>' + t('Target / Keyword') + '</th><th>' + t('Findings') + '</th><th>' + t('Started') + '</th><th></th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>';
    ui.refreshIcons();
  }

  /* ---------- 问题发现 ---------- */
  var RULE_BUCKETS = [
    { key: 'Absolute claims', match: /绝对|极限|最[好低快强]|100%|第一|顶级|absolute|best|#\s*1/i },
    { key: 'False advertising', match: /虚假|夸大|宣传|销量|功效|false|misleading|claim/i },
    { key: 'Image violation', match: /图|image|logo|商标|brand/i },
    { key: 'Missing label', match: /标签|label|中文|成分|ingredient/i },
    { key: 'Other', match: null }
  ];

  function bucketOf(f) {
    var hay = (f.title || '') + ' ' + (f.description || '') + ' ' + (f.evidence || '') + ' ' + (f.category || '');
    for (var i = 0; i < RULE_BUCKETS.length - 1; i++) {
      if (RULE_BUCKETS[i].match.test(hay)) return RULE_BUCKETS[i].key;
    }
    return 'Other';
  }

  async function renderIssues() {
    var withFindings = state.reports
      .filter(function (r) { return (r.findingCount || 0) > 0; })
      .sort(function (a, b) { return (b.createdAt || 0) - (a.createdAt || 0); })
      .slice(0, 6);

    if (!withFindings.length) {
      el('issues-count').textContent = '';
      el('severity-cards').innerHTML = '';
      el('issue-cats').innerHTML = '';
      el('recent-issues').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="shield-check"></i><span>' + t('No compliance findings') + '</span></div>';
      ui.refreshIcons();
      return;
    }

    var details = await Promise.all(withFindings.map(function (r) {
      return reportsSvc.getReportDetail(r.id).catch(function () { return null; });
    }));

    var sev = { Critical: 0, High: 0, Medium: 0, Low: 0, Info: 0 };
    var cats = {};
    var recent = [];
    details.forEach(function (d, i) {
      if (!d) return;
      (d.findings || []).forEach(function (f) {
        var s = f.severity && sev[f.severity] != null ? f.severity : 'Info';
        sev[s]++;
        var b = bucketOf(f);
        cats[b] = (cats[b] || 0) + 1;
        recent.push({ f: f, target: withFindings[i].productName || withFindings[i].keyword || withFindings[i].target || '', ts: withFindings[i].createdAt || 0 });
      });
    });
    recent.sort(function (a, b) { return b.ts - a.ts; });
    recent = recent.slice(0, 5);

    var total = sev.Critical + sev.High + sev.Medium + sev.Low + sev.Info;
    el('issues-count').textContent = total + ' ' + t('findings');

    var sevCards = [
      { key: 'Critical', cls: 'badge-crit' }, { key: 'High', cls: 'badge-high' }, { key: 'Medium', cls: 'badge-med' }
    ];
    el('severity-cards').innerHTML = sevCards.map(function (c) {
      return '<div class="stat-card"><span class="meta">' + t(c.key) + '</span>' +
        '<span class="metric-value num">' + sev[c.key] + '</span>' +
        '<span class="badge ' + c.cls + '">' + t(c.key) + '</span></div>';
    }).join('');

    var catArr = Object.keys(cats).map(function (k) { return { name: k, value: cats[k] }; })
      .sort(function (a, b) { return b.value - a.value; }).slice(0, 5);
    var maxCat = catArr.length ? catArr[0].value : 1;
    el('issue-cats').innerHTML = catArr.map(function (c, i) {
      return '<div><div class="flex items-center justify-between" style="margin-bottom:0.2rem">' +
        '<span class="tiny">' + t(c.name) + '</span><span class="mono num tiny">' + c.value + '</span></div>' +
        '<div class="cat-bar"><span style="width:' + Math.round((c.value / maxCat) * 100) + '%;background:' + chartColor(i) + '"></span></div></div>';
    }).join('');

    el('recent-issues').innerHTML = recent.map(function (r) {
      return '<div class="finding ' + (r.f.severity || 'info').toLowerCase() + '">' +
        '<div class="finding-head"><div class="stack">' +
        '<span class="finding-title">' + ui.esc(r.f.title || '') + '</span>' +
        '<span class="finding-meta">' + ui.esc(r.target) + ' · ' + ui.fmtAgo(r.ts) + '</span></div>' +
        '<div class="flex items-center gap-2">' + ui.sevBadge(r.f.severity) + '</div></div>' +
        (r.f.regulation ? '<div class="finding-meta" style="margin-top:0.3rem">' + ui.esc(r.f.regulation) + '</div>' : '') +
        '</div>';
    }).join('');
    ui.refreshIcons();
  }

  /* ---------- 系统状态 ---------- */
  function svc(name, detail, ok, latency) {
    var cls = ok === true ? 'svc-ok' : ok === false ? 'svc-down' : 'svc-warn';
    var label = ok === true ? t('Connected') : ok === false ? t('Not configured') : t('Partial');
    return '<div class="svc ' + cls + '">' +
      '<div class="flex items-center gap-2"><span class="svc-dot"></span>' +
      '<span class="cell-title">' + ui.esc(name) + '</span>' +
      '<span class="meta" style="margin-left:auto">' + label + '</span></div>' +
      '<div class="tiny" style="margin-top:0.3rem;color:var(--color-text-muted)">' + ui.esc(detail) + '</div>' +
      (latency ? '<div class="mono tiny" style="margin-top:0.3rem;color:var(--color-text-muted)">' + ui.esc(latency) + '</div>' : '') +
      '</div>';
  }

  function renderSystem() {
    var h = state.health, s = state.settings;
    if (!h) {
      el('system-status').innerHTML = '<div class="empty" role="status"><span class="spinner"></span><span>' + t('Connecting to Agent…') + '</span></div>';
      return;
    }
    /* /api/health 形状（审计自 main.py / ocr.py / rag.py）：
       ocr = {ok, engine, message}; llm = {configured}; knowledgeBase = {chunks, sources[]} */
    var ocrOk = !!(h.ocr && h.ocr.ok);
    var llmOk = !!(h.llm && h.llm.configured);
    var kb = h.knowledgeBase || {};
    var kbChunks = kb.chunks || 0;
    var kbSources = (kb.sources || []).length;
    var vision = (s && s.vision) || {};
    var visionOk = !!(vision.apiKey && vision.baseUrl && vision.model);

    el('system-meta').textContent = h.time ? t('Agent time') + ' ' + ui.fmtTime(h.time * 1000) : '';
    el('system-status').innerHTML =
      svc('Agent API', t('Scan orchestration endpoint'), true) +
      svc(t('OCR Engine'), (h.ocr && h.ocr.engine) || (h.ocr && h.ocr.message) || 'RapidOCR', ocrOk) +
      svc(t('Language Model'), (s && s.llm && s.llm.model ? s.llm.model : '—'), llmOk) +
      svc(t('Vision Model'), vision.model || t('Not configured'), visionOk) +
      svc(t('RAG Knowledge Base'), kbChunks + ' ' + t('entries') + ' · ' + kbSources + ' ' + t('sources') + ' · BM25', kbChunks > 0) +
      svc(t('Storage'), 'SQLite · ' + state.reports.length + ' ' + t('reports'), true);
  }

  /* ---------- 汇总加载 ---------- */
  async function load() {
    var results = await Promise.allSettled([
      scan.getTasks(),
      reportsSvc.getReports(),
      api.get('/api/health'),
      api.get('/api/settings'),
      api.get('/api/metrics/token-usage?range=24h')
    ]);
    if (results[0].status === 'fulfilled') state.tasks = results[0].value || [];
    if (results[1].status === 'fulfilled') state.reports = results[1].value || [];
    if (results[2].status === 'fulfilled') state.health = results[2].value;
    if (results[3].status === 'fulfilled') state.settings = results[3].value;
    if (results[4].status === 'fulfilled') state.token24h = (results[4].value || {}).grandTotal || 0;

    renderStatCards();
    await renderActiveTasks();
    renderOverview();
    renderIssues();
    renderSystem();

    var anyRunning = state.tasks.some(function (r) { return ['running', 'pending', 'queued'].indexOf(r.status) !== -1; });
    if (anyRunning && !state.timer) {
      state.timer = setInterval(load, 4000);
    } else if (!anyRunning && state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
  }

  function init() {
    ui.setActiveNav('dashboard');
    initTokenCard();
    el('stat-cards').innerHTML = '<div class="empty" role="status"><span class="spinner"></span><span>' + t('Loading…') + '</span></div>';
    load();
    window.addEventListener('pagehide', function () { clearInterval(state.timer); state.timer = null; });
    window.addEventListener('pageshow', function (e) { if (e.persisted) load(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
