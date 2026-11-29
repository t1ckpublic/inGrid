/* inGrid — 仪表盘运维组件（Improvement.md 2.5 / 2.6 / 2.7 / 2.8）：
 * pipeline-status / llm-quality / kb-status / todos
 * 全部来自真实任务记录与计量数据；无监控数据时明确显示"暂无数据"。
 */
(function () {
  'use strict';

  var dash = window.CP.dash;
  var util = dash.util;

  /* ================= 扫描流水线状态（2.6） ================= */

  dash.register({
    id: 'pipeline-status', title: 'Pipeline Stages', sub: 'Per-stage health across recent tasks', icon: 'git-branch',
    size: { w: 6, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'refreshSec', label: 'Refresh interval (s)', type: 'select', default: '15',
        options: [{ v: '0', l: 'Off' }, { v: '15', l: '15s' }, { v: '30', l: '30s' }, { v: '60', l: '60s' }] }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;

      function render() {
        api.get('/api/metrics/pipeline-stages').then(function (data) {
          if (!data.stages.length) {
            body.innerHTML = util.emptyState('git-branch', t('No task execution records yet'));
            ui.refreshIcons();
            return;
          }
          var rows = data.stages.map(function (s) {
            var rate = s.successRate == null ? '<span class="tiny">—</span>'
              : '<span class="mono num">' + Math.round(s.successRate * 100) + '%</span>';
            var cls = s.failed > 0 ? 'svc-down' : (s.running > 0 ? 'svc-warn' : 'svc-ok');
            return '<div class="svc ' + cls + '">' +
              '<div class="flex items-center gap-2"><span class="svc-dot"></span>' +
              '<span class="cell-title">' + ui.esc(t(s.name)) + '</span>' +
              '<span style="margin-left:auto">' + rate + '</span></div>' +
              '<div class="tiny" style="margin-top:0.25rem;color:var(--color-text-muted)">' +
              ui.esc(t('Total')) + ' ' + s.total +
              (s.failed ? ' · <span style="color:var(--state-error)">' + ui.esc(t('Failed')) + ' ' + s.failed + '</span>' : '') +
              (s.running ? ' · ' + ui.esc(t('Running')) + ' ' + s.running : '') +
              (s.avgDurationMs != null ? ' · ' + ui.esc(t('avg')) + ' ' + util.fmtMs(s.avgDurationMs) : '') +
              '</div></div>';
          }).join('');

          var errs = (data.recentErrors || []).map(function (e) {
            return '<div class="task-item">' +
              '<div class="flex items-center justify-between gap-2">' +
              '<span class="cell-title truncate">' + ui.esc(t(e.stage)) + '</span>' +
              '<a class="btn btn-sm btn-ghost" href="report-detail.html?id=' + encodeURIComponent(e.taskId) + '">' + ui.esc(t('View')) + '</a></div>' +
              '<div class="tiny mono" style="margin-top:0.2rem;color:var(--state-error)">' + ui.esc(e.message) + '</div></div>';
          }).join('');
          body.innerHTML = '<div class="svc-grid" style="grid-template-columns:1fr">' + rows + '</div>' +
            (errs ? '<div class="meta" style="margin:0.75rem 0 0.4rem">' + ui.esc(t('Recent stage errors')) + '</div>' +
              '<div class="stack" style="gap:0.5rem">' + errs + '</div>' : '');
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('git-branch', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }
      render();
      ctx.setAutoRefresh(Number(ctx.config.refreshSec || 15), render);
    }
  });

  /* ================= AI 模型运行指标（2.7） ================= */

  dash.register({
    id: 'llm-quality', title: 'Model Quality', sub: 'Latency, success rate and call mix', icon: 'cpu',
    size: { w: 6, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    configSchema: [
      { key: 'range', label: 'Time range', type: 'select', default: '24h',
        options: [{ v: '24h', l: '24h' }, { v: '7d', l: '7d' }, { v: '30d', l: '30d' }] }
    ],
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;
      var state = { range: ctx.config.range || '24h', models: [] };

      ctx.head.innerHTML = '<div class="segmented">' +
        ['24h', '7d', '30d'].map(function (r) {
          return '<button type="button" data-range="' + r + '"' + (r === state.range ? ' class="active"' : '') + '>' + r + '</button>';
        }).join('') + '</div>' +
        '<select class="input input-sm" id="mq-model" style="max-width:10rem" hidden></select>';
      ctx.head.addEventListener('click', function (e) {
        var btn = e.target.closest('button[data-range]');
        if (!btn) return;
        ctx.head.querySelectorAll('button').forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        state.range = btn.getAttribute('data-range');
        ctx.updateConfig({ range: state.range });
        render();
      });
      ctx.head.addEventListener('change', function (e) {
        if (e.target.id === 'mq-model') { ctx.updateConfig({ model: e.target.value }); render(); }
      });

      function syncModelSelect() {
        /* 按时间范围筛模型：选项来自当前区间的真实调用记录 */
        var sel = ctx.head.querySelector('#mq-model');
        var models = state.models;
        sel.hidden = models.length < 2;
        var current = ctx.config.model || '';
        sel.innerHTML = '<option value="">' + ui.esc(t('All models')) + '</option>' +
          models.map(function (m) {
            return '<option value="' + ui.esc(m) + '"' + (current === m ? ' selected' : '') + '>' + ui.esc(m) + '</option>';
          }).join('');
        if (current && models.indexOf(current) === -1) ctx.updateConfig({ model: '' });
      }

      function pct(v) { return v == null ? '—' : Math.round(v * 100) + '%'; }

      function render() {
        api.get('/api/metrics/llm-quality?range=' + state.range).then(function (d) {
          state.models = Object.keys(d.byModel || {});
          syncModelSelect();
          /* 无监控数据 → 明确"暂无数据"，不编造指标（Improvement.md 2.7） */
          if (!d.calls) {
            body.innerHTML = util.emptyState('cpu', t('No model call data in this range'));
            ui.refreshIcons();
            return;
          }
          var errText = Object.keys(d.errorKinds || {}).map(function (k) {
            return t(k) + ' ' + d.errorKinds[k];
          }).join(' · ') || t('none');
          var modelFilter = ctx.config.model || '';
          var models = Object.keys(d.byModel || {}).filter(function (m) { return !modelFilter || m === modelFilter; });
          var modelRows = models.map(function (m) {
            var s = d.byModel[m];
            return '<div class="flex items-center justify-between tiny">' +
              '<span class="mono truncate" style="max-width:60%">' + ui.esc(m) + '</span>' +
              '<span class="mono num">' + s.calls + ' ' + ui.esc(t('calls')) + ' · ' + util.fmtK(s.tokens) + ' ' + ui.esc(t('tok')) + '</span></div>';
          }).join('');

          body.innerHTML =
            '<div class="stat-grid" style="grid-template-columns:repeat(2,1fr)">' +
              '<div class="stat-card"><span class="meta">' + ui.esc(t('Success rate')) + '</span>' +
                '<span class="metric-value num">' + pct(d.successRate) + '</span>' +
                '<span class="tiny">' + d.ok + '/' + d.calls + '</span></div>' +
              '<div class="stat-card"><span class="meta">' + ui.esc(t('Avg / P95 latency')) + '</span>' +
                '<span class="metric-value num" style="font-size:1.05rem">' + util.fmtMs(d.avgLatencyMs) + ' / ' + util.fmtMs(d.p95LatencyMs) + '</span>' +
                '<span class="tiny">' + ui.esc(t('retries')) + ' ' + d.retries + '</span></div>' +
            '</div>' +
            '<div class="tiny" style="margin-top:0.6rem">' + ui.esc(t('Errors')) + ': ' + ui.esc(errText) + '</div>' +
            '<div class="tiny" style="margin-top:0.3rem">' + ui.esc(t('Avg tokens per scan')) + ': ' +
              (d.avgTokensPerScan != null ? '<span class="mono num">' + util.fmtK(Math.round(d.avgTokensPerScan)) + '</span> (' + d.finishedScans + ' ' + ui.esc(t('scans')) + ')' : '—') + '</div>' +
            '<div class="stack" style="gap:0.25rem;margin-top:0.6rem">' + modelRows + '</div>';
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('cpu', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }
      render();
      ctx.setAutoRefresh(30, render);
    }
  });

  /* ================= 法规知识库状态（2.5） ================= */

  dash.register({
    id: 'kb-status', title: 'Knowledge Base', sub: 'Regulation index, coverage and freshness', icon: 'book-open',
    size: { w: 6, h: 3 }, min: { w: 4, h: 2 }, max: { w: 12, h: 6 },
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;

      function render() {
        api.get('/api/metrics/kb-status').then(function (d) {
          var ok = d.available;
          var docs = (d.documents || []).slice(0, 6).map(function (doc) {
            return '<div class="flex items-center justify-between tiny">' +
              '<span class="mono truncate" style="max-width:60%">' + ui.esc(doc.name) + '</span>' +
              '<span class="meta">' + ui.fmtAgo(doc.updatedAt) + '</span></div>';
          }).join('');
          /* 文档数 ≠ 时效：更新时间与可用状态分开表达（Improvement.md 2.5） */
          body.innerHTML =
            '<div class="svc ' + (ok ? 'svc-ok' : 'svc-down') + '">' +
              '<div class="flex items-center gap-2"><span class="svc-dot"></span>' +
              '<span class="cell-title">' + ui.esc(ok ? t('Retrieval available') : t('Retrieval unavailable')) + '</span>' +
              '<span class="meta" style="margin-left:auto">' + d.chunks + ' ' + ui.esc(t('entries')) + '</span></div>' +
              '<div class="tiny" style="margin-top:0.3rem;color:var(--color-text-muted)">' +
                d.documentCount + ' ' + ui.esc(t('built-in documents')) +
                (d.userDocuments ? ' · ' + d.userDocuments + ' ' + ui.esc(t('uploaded')) : '') +
                (d.failedDocuments ? ' · <span style="color:var(--state-error)">' + d.failedDocuments + ' ' + ui.esc(t('Failed')) + '</span>' : '') +
                (d.lastUpdatedAt ? ' · ' + ui.esc(t('last updated')) + ' ' + ui.fmtAgo(d.lastUpdatedAt) : '') +
              '</div></div>' +
            '<div class="stack" style="gap:0.25rem;margin-top:0.6rem">' + docs + '</div>' +
            '<div style="margin-top:0.6rem"><a class="btn btn-sm btn-secondary" href="kb.html"><i class="ic ic-sm" data-lucide="book-open"></i> ' + ui.esc(t('Manage knowledge base')) + '</a></div>';
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('book-open', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }
      render();
      ctx.setAutoRefresh(60, render);
    }
  });

  /* ================= 待处理事项（2.8） ================= */

  dash.register({
    id: 'todos', title: 'Action Items', sub: 'Reviews, failed scans and knowledge base issues', icon: 'list-todo',
    size: { w: 5, h: 4 }, min: { w: 4, h: 3 }, max: { w: 12, h: 8 },
    mount: function (body, ctx) {
      var ui = ctx.ui, t = ctx.t, api = ctx.api;
      var TYPE_META = {
        'review': { icon: 'clipboard-check', label: 'Pending review' },
        'scan-failed': { icon: 'alert-triangle', label: 'Failed scan' },
        'kb': { icon: 'book-open', label: 'Knowledge base' }
      };
      var PRI_CLS = { high: 'badge-crit', medium: 'badge-med', low: 'badge-sevinfo' };

      function render() {
        api.get('/api/metrics/todos').then(function (d) {
          if (!d.items.length) {
            body.innerHTML = util.emptyState('check-circle-2', t('All clear — nothing to handle'));
            ui.refreshIcons();
            return;
          }
          body.innerHTML = '<div class="stack" style="gap:0.5rem">' + d.items.map(function (item) {
            var meta = TYPE_META[item.type] || { icon: 'flag', label: item.type };
            return '<div class="task-item">' +
              '<div class="flex items-center gap-2">' +
                '<i class="ic ic-sm" data-lucide="' + meta.icon + '"></i>' +
                '<span class="cell-title truncate">' + ui.esc(item.title) + '</span>' +
                '<span class="badge ' + (PRI_CLS[item.priority] || 'badge-sevinfo') + '" style="margin-left:auto">' + ui.esc(t(item.priority)) + '</span></div>' +
              '<div class="meta" style="margin-top:0.2rem">' + ui.esc(t(meta.label)) +
                (item.createdAt ? ' · ' + ui.fmtAgo(item.createdAt) : '') +
                (item.status ? ' · ' + ui.esc(t(item.status)) : '') + '</div>' +
              (item.message ? '<div class="tiny mono" style="margin-top:0.2rem;color:var(--color-text-muted)">' + ui.esc(item.message) + '</div>' : '') +
              '<div style="margin-top:0.35rem"><a class="btn btn-sm btn-secondary" href="' + ui.esc(item.href) + '">' + ui.esc(t('Handle')) + '</a></div>' +
              '</div>';
          }).join('') + '</div>';
          ui.refreshIcons();
        }).catch(function () {
          body.innerHTML = util.emptyState('list-todo', t('Connecting to Agent…'));
          ui.refreshIcons();
        });
      }
      render();
      ctx.setAutoRefresh(30, render);
    }
  });
})();
