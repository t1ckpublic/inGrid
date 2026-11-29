/* inGrid — 仪表盘分析组件（Improvement.md 2.2 / 2.3 / 2.4）：
 * recent-scans / risk-distribution / scan-trends
 * 全部来自真实扫描数据；无数据显示空态，绝不虚构。
 */
(function () {
  'use strict';

  var dash = window.CP.dash;
  var util = dash.util;

  function taskLabel(r, t) {
    if (r.type === 'images') return r.productName || t('Uploaded product images');
    return r.productName || r.keyword || r.target || r.id;
  }

  function riskOf(summary) {
    /* 报告摘要没有逐条 severity，用 findingCount + status 粗分：有发现=medium 起跳，
       精确等级在 report-detail / risk-distribution 组件里 */
    if (summary.status === 'failed') return 'critical';
    if ((summary.findingCount || 0) > 5) return 'high';
    if ((summary.findingCount || 0) > 0) return 'medium';
    return 'none';
  }

  /* ================= 最近扫描记录（2.2） ================= */

  dash.register({
    id: 'recent-scans', title: 'Recent Scans', sub: 'Latest finished or failed scans', icon: 'history',
    size: { w: 7, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'status', label: 'Status filter', type: 'select', default: '',
        options: [{ v: '', l: 'All statuses' }, { v: 'completed', l: 'Completed' }, { v: 'failed', l: 'Failed' }, { v: 'stopped', l: 'Stopped' }] },
      { key: 'platform', label: 'Platform filter', type: 'select', default: '',
        options: function () {
          var opts = [{ v: '', l: 'All platforms' }];
          (window.CP.store.PLATFORMS || []).forEach(function (p) { opts.push({ v: p, l: p }); });
          return opts;
        } }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;

      /* 头部筛选（组件独立配置，随布局持久化） */
      ctx.head.innerHTML =
        '<select class="input input-sm" data-f="status" style="max-width:8.5rem">' +
          '<option value="">' + ui.esc(t('All statuses')) + '</option>' +
          ['completed', 'failed', 'stopped'].map(function (s) {
            return '<option value="' + s + '"' + (ctx.config.status === s ? ' selected' : '') + '>' + ui.esc(t(s.charAt(0).toUpperCase() + s.slice(1))) + '</option>';
          }).join('') + '</select>' +
        '<select class="input input-sm" data-f="platform" style="max-width:9rem"><option value="">' + ui.esc(t('All platforms')) + '</option>' +
          (window.CP.store.PLATFORMS || []).map(function (p) {
            return '<option value="' + ui.esc(p) + '"' + (ctx.config.platform === p ? ' selected' : '') + '>' + ui.esc(p) + '</option>';
          }).join('') + '</select>';
      ctx.head.addEventListener('change', function (e) {
        var sel = e.target.closest('select[data-f]');
        if (!sel) return;
        var patch = {};
        patch[sel.getAttribute('data-f')] = sel.value;
        ctx.updateConfig(patch);
        render();
      });

      function render() {
        api.get('/api/scans').then(function (tasks) {
          var rows = (tasks || []).filter(function (r) { return r.status !== 'running' && r.status !== 'pending'; });
          if (ctx.config.status) rows = rows.filter(function (r) { return r.status === ctx.config.status; });
          if (ctx.config.platform) rows = rows.filter(function (r) { return r.platform === ctx.config.platform; });
          rows.sort(function (a, b) { return (b.finishedAt || b.createdAt || 0) - (a.finishedAt || a.createdAt || 0); });
          rows = rows.slice(0, 8);
          if (!rows.length) {
            body.innerHTML = util.emptyState('history', t('No scans match the filters'));
            ui.refreshIcons();
            return;
          }
          body.innerHTML = '<div class="table-wrap"><table class="table"><thead><tr>' +
            '<th>' + ui.esc(t('Product')) + '</th><th>' + ui.esc(t('Platform')) + '</th>' +
            '<th>' + ui.esc(t('Status')) + '</th><th>' + ui.esc(t('Risk')) + '</th>' +
            '<th>' + ui.esc(t('Findings')) + '</th><th>' + ui.esc(t('Duration')) + '</th>' +
            '<th>' + ui.esc(t('Finished')) + '</th><th></th></tr></thead><tbody>' +
            rows.map(function (r) {
              var duration = (r.startedAt && r.finishedAt) ? ui.fmtDuration(r.finishedAt - r.startedAt) : '—';
              /* 重新扫描：创建新任务，绝不覆盖原记录（Improvement.md 2.2） */
              var rescan = (r.type === 'exact' && r.target)
                ? '<button type="button" class="btn btn-sm btn-ghost" data-rescan="' + ui.esc(r.target) + '" title="' + ui.esc(t('Rescan (creates a new task)')) + '"><i class="ic ic-sm" data-lucide="rotate-cw"></i></button>'
                : '';
              return '<tr>' +
                '<td><div class="cell-main"><span class="cell-title truncate" style="max-width:12rem">' + ui.esc(taskLabel(r, t)) + '</span>' +
                '<span class="cell-sub mono">' + ui.esc(r.id) + '</span></div></td>' +
                '<td>' + ui.esc(r.platform || '—') + '</td>' +
                '<td>' + ui.statusBadge(r.status) + '</td>' +
                '<td>' + ui.riskBadge(riskOf(r)) + '</td>' +
                '<td class="num">' + (r.findingCount || 0) + '</td>' +
                '<td class="mono num">' + duration + '</td>' +
                '<td class="mono num">' + ui.fmtAgo(r.finishedAt || r.createdAt) + '</td>' +
                '<td class="text-right" style="white-space:nowrap">' + rescan +
                '<a class="btn btn-sm btn-secondary" href="report-detail.html?id=' + encodeURIComponent(r.id) + '">' + ui.esc(t('View Report')) + '</a></td></tr>';
            }).join('') + '</tbody></table></div>';
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('history', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }

      body.addEventListener('click', function (e) {
        var btn = e.target.closest('[data-rescan]');
        if (!btn) return;
        btn.disabled = true;
        api.post('/api/scans/exact', { target: btn.getAttribute('data-rescan') })
          .then(function () { ui.toast(t('Scan started')); })
          .catch(function (err) { ui.toast(err.message); btn.disabled = false; });
      });

      render();
      ctx.setAutoRefresh(20, render);
    }
  });

  /* ================= 合规风险分布（2.3，升级原"问题发现"） ================= */

  dash.register({
    id: 'risk-distribution', title: 'Risk Distribution', sub: 'Findings by severity, market and category', icon: 'chart-pie',
    size: { w: 5, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'platform', label: 'Target market', type: 'select', default: '',
        options: function () {
          var opts = [{ v: '', l: 'All platforms' }];
          (window.CP.store.PLATFORMS || []).forEach(function (p) { opts.push({ v: p, l: p }); });
          return opts;
        } }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;
      var SEVS = ['Critical', 'High', 'Medium', 'Low', 'Info'];
      var SEV_CLS = { Critical: 'badge-crit', High: 'badge-high', Medium: 'badge-med', Low: 'badge-low', Info: 'badge-sevinfo' };

      function render() {
        var url = '/api/metrics/risk-distribution' + (ctx.config.platform ? '?platform=' + encodeURIComponent(ctx.config.platform) : '');
        api.get(url).then(function (data) {
          if (!data.total) {
            body.innerHTML = util.emptyState('shield-check', t('No compliance findings'));
            ui.refreshIcons();
            return;
          }
          /* 点击严重度/类别 → 问题列表（复核页）并自动带上筛选（Improvement.md 2.3） */
          var sevHtml = '<div class="stat-grid" style="grid-template-columns:repeat(3,1fr)">' +
            SEVS.slice(0, 3).map(function (s) {
              return '<a class="stat-card link-card" href="review.html?scope=all&severity=' + s + '">' +
                '<span class="meta">' + ui.esc(t(s)) + '</span>' +
                '<span class="metric-value num">' + (data.severity[s] || 0) + '</span>' +
                '<span class="badge ' + SEV_CLS[s] + '">' + ui.esc(t(s)) + '</span></a>';
            }).join('') + '</div>';

          var cats = (data.categories || []).slice(0, 5);
          var maxCat = cats.length ? cats[0].count : 1;
          var catHtml = cats.map(function (c, i) {
            return '<a class="link-row" href="review.html?scope=all&category=' + encodeURIComponent(c.name) + '">' +
              '<div class="flex items-center justify-between" style="margin-bottom:0.2rem">' +
              '<span class="tiny">' + ui.esc(t(c.name)) + '</span><span class="mono num tiny">' + c.count + '</span></div>' +
              '<div class="cat-bar"><span style="width:' + Math.round((c.count / maxCat) * 100) + '%;background:' + util.chartColor(i) + '"></span></div></a>';
          }).join('');

          var markets = Object.keys(data.byPlatform || {}).map(function (p) {
            var s = data.byPlatform[p];
            return { name: p, risk: (s.Critical || 0) * 4 + (s.High || 0) * 2 + (s.Medium || 0), total: s.Critical + s.High + s.Medium + s.Low + s.Info };
          }).sort(function (a, b) { return b.risk - a.risk; }).slice(0, 4);
          var marketHtml = markets.length
            ? '<div class="stack" style="gap:0.35rem;margin-top:0.75rem">' + markets.map(function (m) {
                return '<span class="tiny flex items-center justify-between"><span>' + ui.esc(m.name) + '</span><span class="mono num">' + m.total + ' ' + ui.esc(t('findings')) + '</span></span>';
              }).join('') + '</div>'
            : '';

          body.innerHTML = sevHtml +
            '<a class="badge badge-warning" style="margin-top:0.75rem;display:inline-flex" href="review.html">' +
            '<i class="ic ic-sm" data-lucide="clipboard-check"></i> ' + (data.pendingReview || 0) + ' ' + ui.esc(t('pending review')) + '</a>' +
            '<div class="stack" style="gap:0.55rem;margin-top:0.75rem">' + catHtml + '</div>' +
            marketHtml;
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('shield-check', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }
      render();
      ctx.setAutoRefresh(30, render);
    }
  });

  /* ================= 扫描趋势（2.4） ================= */

  dash.register({
    id: 'scan-trends', title: 'Scan Trends', sub: 'Scans, success rate and findings over time', icon: 'trending-up',
    size: { w: 7, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'range', label: 'Time range', type: 'select', default: '7d',
        options: [{ v: '7d', l: '7d' }, { v: '30d', l: '30d' }] }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;
      var state = { range: ctx.config.range || '7d', data: null };

      ctx.head.innerHTML = '<div class="segmented">' +
        ['7d', '30d'].map(function (r) {
          return '<button type="button" data-range="' + r + '"' + (r === state.range ? ' class="active"' : '') + '>' + r + '</button>';
        }).join('') + '</div>';
      ctx.head.addEventListener('click', function (e) {
        var btn = e.target.closest('button[data-range]');
        if (!btn) return;
        ctx.head.querySelectorAll('button').forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        state.range = btn.getAttribute('data-range');
        ctx.updateConfig({ range: state.range });
        load();
      });

      function render() {
        var data = state.data;
        if (!data) {
          body.innerHTML = util.emptyState('trending-up', t('Connecting to Agent…'));
          ui.refreshIcons();
          return;
        }
        var pts = data.points;
        var totalScans = pts.reduce(function (a, p) { return a + p.scans; }, 0);
        if (!totalScans) {
          body.innerHTML = util.emptyState('trending-up', t('No scans in this range'));
          ui.refreshIcons();
          return;
        }
        var W = Math.max(320, body.clientWidth || 480), H = Math.max(150, body.clientHeight - 40 || 180);
        var PL = 30, PR = 10, PT = 10, PB = 24;
        var iw = W - PL - PR, ih = H - PT - PB;
        var maxScans = Math.max.apply(null, pts.map(function (p) { return p.scans; }).concat([1]));
        var maxFind = Math.max.apply(null, pts.map(function (p) { return p.findings; }).concat([1]));
        var bw = Math.max(3, (iw / pts.length) * 0.55);
        var bars = '', fpts = [];
        pts.forEach(function (p, i) {
          var x = PL + (i + 0.5) * (iw / pts.length);
          var h = (p.scans / maxScans) * ih;
          var color = p.failed > 0 && p.completed === 0 ? 'var(--state-error)' : 'var(--chart-1)';
          bars += '<rect x="' + (x - bw / 2).toFixed(1) + '" y="' + (PT + ih - h).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="2" fill="' + color + '" fill-opacity="0.75">' +
            '<title>' + ui.esc(p.label) + ' · ' + p.scans + ' ' + ui.esc(t('scans')) +
            (p.successRate != null ? ' · ' + Math.round(p.successRate * 100) + '% ' + ui.esc(t('success')) : ' · ' + ui.esc(t('no finished tasks'))) +
            (p.avgDurationMs != null ? ' · ' + ui.esc(t('avg')) + ' ' + util.fmtMs(p.avgDurationMs) : '') + '</title></rect>';
          fpts.push([x, PT + ih - (p.findings / maxFind) * ih]);
        });
        var step = Math.ceil(pts.length / 8), xlabels = '';
        pts.forEach(function (p, i) {
          if (i % step) return;
          xlabels += '<text x="' + (PL + (i + 0.5) * (iw / pts.length)).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.55" font-family="var(--font-mono)">' + ui.esc(p.label) + '</text>';
        });
        body.innerHTML =
          '<div class="legend tiny" style="margin-bottom:0.35rem;display:flex;gap:0.9rem">' +
          '<span><i class="lg-dot" style="background:var(--chart-1)"></i> ' + ui.esc(t('Scans')) + '</span>' +
          '<span><i class="lg-dot" style="background:var(--chart-2)"></i> ' + ui.esc(t('Findings')) + '</span>' +
          '<span class="meta">' + ui.esc(data.basis || '') + '</span></div>' +
          '<svg viewBox="0 0 ' + W + ' ' + H + '" style="width:100%;height:calc(100% - 1.4rem);display:block" role="img">' +
          bars + '<path d="' + util.smoothPath(fpts) + '" fill="none" stroke="var(--chart-2)" stroke-width="1.8"/>' +
          xlabels + '</svg>';
      }

      function load() {
        api.get('/api/metrics/scan-trends?range=' + state.range)
          .then(function (d) { state.data = d; })
          .catch(function () { state.data = null; })
          .then(render);
      }
      load();
      ctx.setAutoRefresh(60, load);
    }
  });
})();
