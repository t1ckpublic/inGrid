/* inGrid — 仪表盘核心组件（迁移自原 dashboard.js，保持既有功能与真实数据源）：
 * stat-cards / token-usage / active-tasks / task-overview / system-status
 */
(function () {
  'use strict';

  var dash = window.CP.dash;
  var util = dash.util;

  /* ================= 顶部统计卡 ================= */

  dash.register({
    id: 'stat-cards', title: 'Overview', sub: 'Key numbers at a glance', icon: 'gauge',
    /* 最小高度 2 行（≈200px）：1 行装不下「标题 + 数值」的统计卡，会被裁切 */
    size: { w: 12, h: 2 }, min: { w: 6, h: 2 }, max: { w: 12, h: 3 },
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;
      function render() {
        Promise.allSettled([
          api.get('/api/scans'),
          api.get('/api/metrics/token-usage?range=24h')
        ]).then(function (results) {
          var tasks = results[0].status === 'fulfilled' ? (results[0].value || []) : [];
          var token = results[1].status === 'fulfilled' ? results[1].value : null;
          var now = new Date();
          var isToday = function (ts) {
            if (!ts) return false;
            var d = new Date(ts);
            return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
          };
          var today = tasks.filter(function (r) { return isToday(r.startedAt || r.createdAt); }).length;
          var running = tasks.filter(function (r) { return ['running', 'pending', 'queued'].indexOf(r.status) !== -1; }).length;
          var findings24h = tasks.reduce(function (acc, r) {
            return acc + ((r.startedAt || r.createdAt) && (Date.now() - (r.startedAt || r.createdAt)) < 86400000 ? (r.findingCount || 0) : 0);
          }, 0);
          var cards = [
            { icon: 'list-checks', label: t("Today's tasks"), value: today },
            { icon: 'radar', label: t('Active tasks'), value: running },
            { icon: 'shield-alert', label: t('Findings (24h)'), value: findings24h },
            { icon: 'coins', label: t('Tokens (24h)'), value: util.fmtK(token && token.grandTotal || 0) }
          ];
          body.innerHTML = '<div class="stat-grid dw-stat-grid">' + cards.map(function (c) {
            return '<div class="stat-card"><div class="flex items-center justify-between">' +
              '<span class="meta">' + ui.esc(c.label) + '</span><i class="ic" data-lucide="' + c.icon + '"></i></div>' +
              '<span class="metric-value num">' + c.value + '</span></div>';
          }).join('') + '</div>';
          ui.refreshIcons();
        });
      }
      body.classList.add('dw-body-flush');
      render();
      ctx.setAutoRefresh(30, render);
    }
  });

  /* ================= Token 用量（真实计量，迁移原图表） ================= */

  dash.register({
    id: 'token-usage', title: 'Token Usage', sub: 'Token consumption by model', icon: 'line-chart',
    size: { w: 7, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'range', label: 'Time range', type: 'select', default: '24h',
        options: [{ v: '24h', l: '24h' }, { v: '7d', l: '7d' }, { v: '30d', l: '30d' }] }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;
      var state = { range: ctx.config.range || '24h', data: null, geom: null };

      /* 头部时间范围切换（组件独立配置，持久化到布局） */
      ctx.head.innerHTML = '<div class="segmented">' +
        ['24h', '7d', '30d'].map(function (r) {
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

      function renderTotals() {
        var data = state.data;
        var totalsEl = body.querySelector('.model-totals');
        if (!data || !data.models.length) { totalsEl.innerHTML = ''; return; }
        var html = '';
        data.models.forEach(function (m, mi) {
          html += '<div class="model-total"><span class="mt-name"><span class="mt-dot" style="background:' + util.chartColor(mi) + '"></span><span class="mt-text">' + ui.esc(m) + '</span></span>' +
            '<span class="mt-val">' + util.fmtK(data.totalsByModel[m] || 0) + '</span></div>';
        });
        html += '<div class="model-total grand"><span class="mt-name"><span class="mt-text">' + ui.esc(t('Total consumption')) + '</span></span>' +
          '<span class="mt-val">' + util.fmtK(data.grandTotal || 0) + '</span></div>';
        totalsEl.innerHTML = html;
      }

      function render() {
        var data = state.data;
        var chartEl = body.querySelector('.tk-chart-wrap');
        if (!data || !data.models.length) {
          chartEl.innerHTML = util.emptyState('line-chart', t('No token usage recorded yet — run a scan with an LLM configured'));
          renderTotals();
          ui.refreshIcons();
          return;
        }
        var models = data.models, points = data.points;
        renderTotals();
        var W = Math.max(320, Math.floor(chartEl.clientWidth) || 480);
        var H = Math.max(160, Math.floor(chartEl.clientHeight) || 200);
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
          var color = util.chartColor(mi);
          defs += '<linearGradient id="tk-g' + mi + '" x1="0" y1="0" x2="0" y2="1">' +
            '<stop offset="0%" stop-color="' + color + '" stop-opacity="0.28"/>' +
            '<stop offset="100%" stop-color="' + color + '" stop-opacity="0.02"/></linearGradient>';
          var pts = points.map(function (p, i) { return [X(i), Y(p.values[m] || 0)]; });
          var line = util.smoothPath(pts);
          lines += '<path d="' + line + '" fill="none" stroke="' + color + '" stroke-width="1.8"/>';
          areas += '<path d="' + line + 'L' + X(n - 1).toFixed(1) + ',' + (PT + ih) + 'L' + X(0).toFixed(1) + ',' + (PT + ih) + 'Z" fill="url(#tk-g' + mi + ')"/>';
        });
        var grid = '', ylabels = '';
        for (var g = 0; g <= 4; g++) {
          var gy = PT + ih - (g / 4) * ih;
          grid += '<line x1="' + PL + '" y1="' + gy + '" x2="' + (W - PR) + '" y2="' + gy + '" stroke="currentColor" stroke-opacity="0.14" stroke-dasharray="3 3"/>';
          ylabels += '<text x="' + (PL - 8) + '" y="' + (gy + 3.5) + '" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.55" font-family="var(--font-mono)">' + util.fmtK(Math.round((g / 4) * max)) + '</text>';
        }
        var step = Math.ceil(n / 8), xlabels = '';
        for (var xi = 0; xi < n; xi += step) {
          xlabels += '<text x="' + X(xi).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.55" font-family="var(--font-mono)">' + ui.esc(points[xi].time) + '</text>';
        }
        chartEl.innerHTML =
          '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Token usage chart">' +
          '<defs>' + defs + '</defs>' + grid + ylabels + xlabels + areas + lines +
          '<line class="tk-cross" y1="' + PT + '" y2="' + (PT + ih) + '" stroke="currentColor" stroke-opacity="0.35" style="display:none"/>' +
          '<g class="tk-dots"></g>' +
          '<rect class="tk-overlay" x="' + PL + '" y="' + PT + '" width="' + iw + '" height="' + ih + '" fill="transparent"/>' +
          '</svg><div class="tk-tip"></div>';

        state.geom = { W: W, H: H, PL: PL, iw: iw, X: X, Y: Y };
        var svg = chartEl.querySelector('svg');
        var overlay = chartEl.querySelector('.tk-overlay'), cross = chartEl.querySelector('.tk-cross'),
          dots = chartEl.querySelector('.tk-dots'), tip = chartEl.querySelector('.tk-tip');
        function hide() { cross.style.display = 'none'; dots.innerHTML = ''; tip.classList.remove('show'); }
        overlay.addEventListener('mouseleave', hide);
        overlay.addEventListener('mousemove', function (e) {
          var rect = svg.getBoundingClientRect();
          var scale = rect.width / state.geom.W;
          var x = (e.clientX - rect.left) / scale;
          var idx = Math.round(((x - state.geom.PL) / state.geom.iw) * (n - 1));
          idx = Math.max(0, Math.min(n - 1, idx));
          var px = state.geom.X(idx);
          cross.setAttribute('x1', px); cross.setAttribute('x2', px);
          cross.style.display = '';
          var dh = '', total = 0, rows = '';
          models.forEach(function (m, mi) {
            var v = points[idx].values[m] || 0;
            total += v;
            dh += '<circle cx="' + px.toFixed(1) + '" cy="' + state.geom.Y(v).toFixed(1) + '" r="3.2" fill="' + util.chartColor(mi) + '" stroke="var(--card)" stroke-width="1.2"/>';
          });
          dots.innerHTML = dh;
          for (var mi = models.length - 1; mi >= 0; mi--) {
            rows += '<div class="tt-row"><span class="tt-dot" style="background:' + util.chartColor(mi) + '"></span>' +
              '<span class="tt-name">' + ui.esc(models[mi]) + '</span>' +
              '<span class="tt-val">' + util.fmtK(points[idx].values[models[mi]] || 0) + '</span></div>';
          }
          tip.innerHTML = '<div class="tt-head"><span class="tt-time">' + ui.esc(points[idx].time) + '</span>' +
            '<span class="tt-total">' + ui.esc(t('Total')) + ' ' + util.fmtK(total) + '</span></div>' + rows;
          var wrapRect = chartEl.getBoundingClientRect();
          var tipX = e.clientX - wrapRect.left + 14;
          if (tipX > wrapRect.width - 180) tipX = e.clientX - wrapRect.left - 180;
          tip.style.left = tipX + 'px';
          tip.style.top = Math.max(4, e.clientY - wrapRect.top - 20) + 'px';
          tip.classList.add('show');
        });
      }

      function load() {
        api.get('/api/metrics/token-usage?range=' + state.range)
          .then(function (data) { state.data = data; })
          .catch(function () { state.data = null; })
          .then(function () {
            render();
            /* 首帧字体/布局未稳定时再量一次 */
            requestAnimationFrame(function () {
              var chartEl = body.querySelector('.tk-chart-wrap');
              var w = Math.floor(chartEl.clientWidth), h = Math.floor(chartEl.clientHeight);
              if (state.data && state.data.models.length && state.geom &&
                  (Math.abs(w - state.geom.W) > 8 || Math.abs(h - state.geom.H) > 8)) render();
            });
          });
      }

      body.innerHTML = '<div class="tk-chart-wrap"></div><div class="model-totals"></div>';
      load();

      /* 容器尺寸变化（拖拽调整 / 折叠侧栏）→ 重绘 */
      if (window.ResizeObserver) {
        var queued = false;
        var ro = new ResizeObserver(function () {
          if (queued) return;
          queued = true;
          requestAnimationFrame(function () {
            queued = false;
            var g = state.geom;
            if (!g || !state.data || !state.data.models.length) return;
            var chartEl = body.querySelector('.tk-chart-wrap');
            if (!chartEl) return;
            var w = Math.floor(chartEl.clientWidth), h = Math.floor(chartEl.clientHeight);
            if (Math.abs(w - g.W) > 8 || Math.abs(h - g.H) > 8) render();
          });
        });
        ro.observe(body);
        this._ro = ro;
      }
    },
    unmount: function () { if (this._ro) { this._ro.disconnect(); this._ro = null; } }
  });

  /* ================= 活跃任务 ================= */

  dash.register({
    id: 'active-tasks', title: 'Active Tasks', sub: 'Running pipelines', icon: 'activity',
    size: { w: 5, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'refreshSec', label: 'Refresh interval (s)', type: 'select', default: '4',
        options: [{ v: '0', l: 'Off' }, { v: '4', l: '4s' }, { v: '10', l: '10s' }, { v: '30', l: '30s' }] }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;

      function taskLabel(r) {
        if (r.type === 'images') return r.productName || t('Uploaded product images');
        return r.productName || r.keyword || r.target || r.id;
      }

      function render() {
        api.get('/api/scans').then(function (tasks) {
          var running = (tasks || []).filter(function (r) { return ['running', 'pending', 'queued'].indexOf(r.status) !== -1; });
          if (!running.length) {
            body.innerHTML = util.emptyState('activity', t('No active tasks — launch one from the New page'));
            ui.refreshIcons();
            return;
          }
          return Promise.all(running.slice(0, 6).map(function (r) {
            return api.get('/api/scans/' + encodeURIComponent(r.id) + '/status').catch(function () { return null; });
          })).then(function (detailed) {
            body.innerHTML = '<div class="stack" style="gap:0.6rem">' + running.slice(0, 6).map(function (r, i) {
              var detail = detailed[i] || {};
              var progress = detail.progress != null ? detail.progress : (r.progress || 0);
              var stages = Array.isArray(detail.stages) && detail.stages.length ? detail.stages : null;
              var names = stages ? stages.map(function (s) { return s.name; }) : [];
              var idx = Math.min(Math.max(0, names.length - 1), Math.floor((progress / 100) * Math.max(1, names.length)));
              var marks = names.map(function (_, j) {
                var st = stages ? ((stages[j] && stages[j].status) || 'pending') : (j < idx ? 'completed' : j === idx ? 'running' : 'pending');
                return st === 'completed' ? 'done' : st === 'running' ? 'now' : st === 'failed' ? 'err' : '';
              });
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
            }).join('') + '</div>';
          });
        }).catch(function () {
          body.innerHTML = util.emptyState('activity', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }

      render();
      ctx.setAutoRefresh(Number(ctx.config.refreshSec || 4), render);
    }
  });

  /* ================= 任务概览 ================= */

  dash.register({
    id: 'task-overview', title: 'Task Overview', sub: 'Status distribution and recent scans', icon: 'list-checks',
    size: { w: 6, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;

      function taskLabel(r) {
        if (r.type === 'images') return r.productName || t('Uploaded product images');
        return r.productName || r.keyword || r.target || r.id;
      }

      function render() {
        api.get('/api/scans').then(function (tasks) {
          tasks = tasks || [];
          var dist = { completed: 0, running: 0, pending: 0, failed: 0, stopped: 0 };
          tasks.forEach(function (r) {
            if (r.status === 'completed') dist.completed++;
            else if (r.status === 'running') dist.running++;
            else if (r.status === 'failed') dist.failed++;
            else if (r.status === 'stopped') dist.stopped++;
            else dist.pending++;
          });
          var items = [
            { key: 'Completed', val: dist.completed, badge: 'badge-success' },
            { key: 'Running', val: dist.running, badge: 'badge-running' },
            { key: 'Pending', val: dist.pending, badge: 'badge-pending' },
            { key: 'Failed', val: dist.failed + dist.stopped, badge: 'badge-error' }
          ];
          var html = '<div class="stat-grid" style="grid-template-columns:repeat(2,1fr)">' + items.map(function (it) {
            return '<div class="stat-card"><span class="meta">' + ui.esc(t(it.key)) + '</span>' +
              '<span class="metric-value num">' + it.val + '</span>' +
              '<span class="badge ' + it.badge + '"><span class="dot"></span>' + ui.esc(t(it.key)) + '</span></div>';
          }).join('') + '</div>';

          var recent = tasks.slice().sort(function (a, b) {
            return (b.startedAt || b.createdAt || 0) - (a.startedAt || a.createdAt || 0);
          }).slice(0, 5);
          if (recent.length) {
            html += '<div class="table-wrap" style="margin-top:0.75rem"><table class="table"><thead><tr>' +
              '<th>' + ui.esc(t('Status')) + '</th><th>' + ui.esc(t('Target / Keyword')) + '</th><th>' + ui.esc(t('Findings')) + '</th><th>' + ui.esc(t('Started')) + '</th><th></th>' +
              '</tr></thead><tbody>' + recent.map(function (r) {
                return '<tr><td>' + ui.statusBadge(r.status) + '</td>' +
                  '<td><div class="cell-main"><span class="cell-title">' + ui.esc(taskLabel(r)) + '</span>' +
                  '<span class="cell-sub">' + ui.esc(r.platform || '') + '</span></div></td>' +
                  '<td class="num">' + (r.findingCount || 0) + '</td>' +
                  '<td class="mono num">' + ui.fmtTime(r.startedAt || r.createdAt) + '</td>' +
                  '<td class="text-right"><a class="btn btn-sm btn-secondary" href="report-detail.html?id=' + encodeURIComponent(r.id) + '">' + ui.esc(t('View Report')) + '</a></td></tr>';
              }).join('') + '</tbody></table></div>';
          } else {
            html += util.emptyState('activity', t('No scans yet — launch one from the New page'));
          }
          body.innerHTML = html;
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('activity', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }
      render();
      ctx.setAutoRefresh(15, render);
    }
  });

  /* ================= 系统状态 ================= */

  dash.register({
    id: 'system-status', title: 'System Status', sub: 'Engine, model and knowledge base health', icon: 'heart-pulse',
    size: { w: 6, h: 3 }, min: { w: 4, h: 2 }, max: { w: 12, h: 6 },
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;

      function svc(name, detail, ok, latency) {
        var cls = ok === true ? 'svc-ok' : ok === false ? 'svc-down' : 'svc-warn';
        var label = ok === true ? t('Connected') : ok === false ? t('Not configured') : t('Partial');
        return '<div class="svc ' + cls + '">' +
          '<div class="flex items-center gap-2"><span class="svc-dot"></span>' +
          '<span class="cell-title">' + ui.esc(name) + '</span>' +
          '<span class="meta" style="margin-left:auto">' + ui.esc(label) + '</span></div>' +
          '<div class="tiny" style="margin-top:0.3rem;color:var(--color-text-muted)">' + ui.esc(detail) + '</div>' +
          (latency ? '<div class="mono tiny" style="margin-top:0.3rem;color:var(--color-text-muted)">' + ui.esc(latency) + '</div>' : '') +
          '</div>';
      }

      function render() {
        Promise.allSettled([api.get('/api/health'), api.get('/api/settings'), api.get('/api/scans')]).then(function (results) {
          var h = results[0].status === 'fulfilled' ? results[0].value : null;
          var s = results[1].status === 'fulfilled' ? results[1].value : null;
          var reports = results[2].status === 'fulfilled' ? (results[2].value || []) : [];
          if (!h) {
            body.innerHTML = '<div class="empty" role="status"><span class="spinner"></span><span>' + ui.esc(t('Connecting to Agent…')) + '</span></div>';
            return;
          }
          var ocrOk = !!(h.ocr && h.ocr.ok);
          // LLM 配置按用户保存在 user_settings，公共 /api/health 只能看到环境变量级配置，
          // 这里以当前登录用户的设置判定，避免把已配置的模型误报为“未配置”。
          var llm = (s && s.llm) || {};
          var llmOk = !!(llm.apiKey && llm.baseUrl && llm.model);
          var kb = h.knowledgeBase || {};
          var vision = (s && s.vision) || {};
          var visionOk = !!(vision.apiKey && vision.baseUrl && vision.model);
          body.innerHTML = '<div class="svc-grid">' +
            svc(t('Agent API'), t('Scan orchestration endpoint'), true) +
            svc(t('OCR Engine'), (h.ocr && h.ocr.engine) || (h.ocr && h.ocr.message) || 'RapidOCR', ocrOk) +
            svc(t('Language Model'), (s && s.llm && s.llm.model ? s.llm.model : '—'), llmOk) +
            svc(t('Vision Model'), vision.model || t('Not configured'), visionOk) +
            svc(t('RAG Knowledge Base'), (kb.chunks || 0) + ' ' + t('entries') + ' · ' + ((kb.sources || []).length) + ' ' + t('sources') + ' · BM25', (kb.chunks || 0) > 0) +
            svc(t('Storage'), 'SQLite · ' + reports.length + ' ' + t('reports'), true) +
            '</div>';
        });
      }
      render();
      ctx.setAutoRefresh(30, render);
    }
  });
})();
