/* inGrid — 人工复核页（Improvement.md §3）。
 * 队列 / 筛选 / 复核操作（标签、备注、结论）/ 历史追溯。
 * 原始 AI 判断只读展示，永不被修改；结论独立存储，历史完整可查。
 */
(function () {
  'use strict';

  var ui = window.CP.ui, api = window.CP.api;
  var esc = ui.esc, byId = ui.byId;
  function t(k) { return window.CP.i18n ? window.CP.i18n.t(k) : k; }

  var STATUS_LABEL = {
    pending: 'Pending review', confirmed: 'Confirmed', dismissed: 'Dismissed',
    needs_evidence: 'Needs evidence', uncertain: 'Uncertain', fixed: 'Fixed'
  };
  var STATUS_BADGE = {
    pending: 'badge-warning', confirmed: 'badge-error', dismissed: 'badge-sevinfo',
    needs_evidence: 'badge-med', uncertain: 'badge-med', fixed: 'badge-success'
  };
  /* 复核操作可选结论（不含 pending——重新打开走单独按钮） */
  var ACTION_STATUSES = ['confirmed', 'dismissed', 'needs_evidence', 'uncertain', 'fixed'];

  var state = { tab: 'pending', severity: '', platform: '', project: '', items: [], view: [], focusFinding: '',
    libOpen: false, libKind: 'induction', libPlatform: '', libSummary: {}, libEntries: [] };

  function init() {
    ui.setActiveNav('review');
    /* 从仪表盘跳转带来的参数（Improvement.md 2.3 点击下钻 / 2.8 待办直达） */
    try {
      var q = new URLSearchParams(window.location.search);
      if (q.get('scope') === 'all') state.tab = 'all';
      if (q.get('status')) state.tab = q.get('status');
      state.severity = q.get('severity') || '';
      state.focusFinding = q.get('finding') || '';
      if (q.get('category')) state.category = q.get('category');
    } catch (e) {}
    syncTabs();
    byId('f-severity').value = state.severity;
    var platforms = window.CP.store.PLATFORMS || [];
    byId('f-platform').innerHTML = '<option value="" data-i18n="All platforms">' + esc(t('All platforms')) + '</option>' +
      platforms.map(function (p) { return '<option value="' + esc(p) + '">' + esc(p) + '</option>'; }).join('');

    byId('review-tabs').addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-tab]');
      if (!btn) return;
      closeReviewLibrary();
      state.tab = btn.getAttribute('data-tab');
      syncTabs();
      load();
    });
    byId('f-severity').addEventListener('change', function () { state.severity = this.value; load(); });
    byId('f-platform').addEventListener('change', function () { state.platform = this.value; load(); });
    /* 自定义项目下拉：按钮展开菜单，选中后平台筛选禁用 */
    var project = projectMenu();
    project.btn.addEventListener('click', function (e) {
      e.stopPropagation();
      var open = project.menu.hidden;
      project.menu.hidden = !open;
      project.btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    project.menu.addEventListener('click', function (e) {
      var opt = e.target.closest('[data-value]');
      if (!opt) return;
      state.project = opt.getAttribute('data-value');
      byId('f-platform').disabled = !!state.project;
      closeProjectMenu();
      render();
    });
    document.addEventListener('click', function (e) {
      if (!project.root.contains(e.target)) closeProjectMenu();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeProjectMenu();
    });
    byId('btn-review-lib').addEventListener('click', toggleReviewLibrary);
    byId('lib-kind').addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-kind]');
      if (!btn) return;
      state.libKind = btn.getAttribute('data-kind');
      syncLibKind();
      loadLibraryEntries();
    });
    byId('lib-platforms').addEventListener('click', function (e) {
      var btn = e.target.closest('[data-platform]');
      if (!btn) return;
      state.libPlatform = btn.getAttribute('data-platform');
      renderLibraryPlatforms();
      loadLibraryEntries();
    });
    byId('lib-entries').addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-entry-del]');
      if (!btn) return;
      if (!window.confirm(t('Delete this entry?'))) return;
      api.del('/api/review-library/entry/' + encodeURIComponent(btn.getAttribute('data-entry-del')))
        .then(function () { ui.toast(t('Deleted')); loadLibrarySummary(); })
        .catch(function (err) { ui.toast(err.message); });
    });
    byId('lib-consolidate').addEventListener('click', consolidateLibrary);
    load();
  }

  function syncTabs() {
    byId('review-tabs').querySelectorAll('button').forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-tab') === state.tab);
    });
  }

  /* ---------------- 统计卡 ---------------- */
  function loadStats() {
    api.get('/api/reviews/stats').then(function (s) {
      var cards = [
        { icon: 'clipboard-check', label: t('Pending review'), value: s.pending },
        { icon: 'shield-alert', label: t('Confirmed'), value: s.confirmed },
        { icon: 'shield-off', label: t('Dismissed'), value: s.dismissed },
        { icon: 'check-circle-2', label: t('Fixed'), value: s.fixed }
      ];
      byId('review-stats').innerHTML = cards.map(function (c) {
        return '<div class="card stat-card"><div class="flex items-center justify-between">' +
          '<span class="meta">' + esc(c.label) + '</span><i class="ic" data-lucide="' + c.icon + '"></i></div>' +
          '<span class="metric-value num">' + c.value + '</span></div>';
      }).join('');
      ui.refreshIcons();
    }).catch(function () {});
  }

  /* ---------------- 队列 ---------------- */
  function queueUrl() {
    var params = [];
    if (state.tab === 'all') params.push('scope=all');
    else if (state.tab !== 'pending') params.push('status=' + state.tab);
    if (state.severity) params.push('severity=' + state.severity);
    if (state.platform) params.push('platform=' + encodeURIComponent(state.platform));
    if (state.category) params.push('category=' + encodeURIComponent(state.category));
    params.push('limit=200');
    return '/api/reviews?' + params.join('&');
  }

  function load() {
    loadStats();
    api.get(queueUrl()).then(function (data) {
      state.items = data.items || [];
      render();
    }).catch(function (e) {
      byId('review-list').innerHTML = '<div class="empty" role="alert"><span>' + esc(e.message) + '</span></div>';
    });
  }

  /* ---------------- 项目筛选（自定义下拉，菜单与选择框同宽） ---------------- */
  function projectMenu() {
    var root = byId('f-project');
    return {
      root: root,
      btn: root.querySelector('.project-select-btn'),
      label: root.querySelector('.project-select-label'),
      menu: root.querySelector('.project-select-menu')
    };
  }

  function closeProjectMenu() {
    var el = projectMenu();
    el.menu.hidden = true;
    el.btn.setAttribute('aria-expanded', 'false');
  }

  /* 按项目（扫描任务）汇总筛选项，并保持当前选中项 */
  function syncProjects(items) {
    var seen = {};
    var list = [];
    items.forEach(function (e) {
      if (!e.taskId || seen[e.taskId]) return;
      seen[e.taskId] = true;
      list.push({ id: e.taskId, label: e.taskLabel || e.taskId });
    });
    list.sort(function (a, b) { return String(a.label).localeCompare(String(b.label), 'zh-Hans-CN'); });
    if (state.project && !seen[state.project]) state.project = '';
    byId('f-platform').disabled = !!state.project;
    var el = projectMenu();
    var current = null;
    list.forEach(function (p) { if (p.id === state.project) current = p; });
    if (current) {
      el.label.removeAttribute('data-i18n');
      el.label.textContent = current.label;
      el.label.title = current.label;
    } else {
      el.label.setAttribute('data-i18n', 'All projects');
      el.label.textContent = t('All projects');
      el.label.title = '';
    }
    el.menu.innerHTML = optionHtml('', t('All projects')) + list.map(function (p) {
      return optionHtml(p.id, p.label);
    }).join('');
  }

  function optionHtml(id, label) {
    var active = id === state.project;
    return '<button type="button" role="option" aria-selected="' + (active ? 'true' : 'false') +
      '" class="project-select-option' + (active ? ' active' : '') + '" data-value="' + esc(id) +
      (id === '' ? '" data-i18n="All projects' : '') +
      '" title="' + esc(label) + '">' + esc(label) + '</button>';
  }

  function render() {
    syncProjects(state.items);
    state.view = state.project
      ? state.items.filter(function (e) { return e.taskId === state.project; })
      : state.items;
    if (!state.view.length) {
      byId('review-list').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="check-circle-2"></i><span>' +
        esc(state.project ? t('No records') : (state.tab === 'pending' ? t('Review queue is clear') : t('No records'))) + '</span></div>';
      ui.refreshIcons();
      return;
    }
    byId('review-list').innerHTML = state.view.map(function (entry, i) {
      var f = entry.finding;
      var review = entry.review;
      var fid = esc(f.id || '');
      var highlight = state.focusFinding && f.id === state.focusFinding;
      return '<div class="review-item' + (highlight ? ' highlight' : '') + '" data-fid="' + fid + '">' +
        '<div class="flex items-center gap-2" style="flex-wrap:wrap">' +
          ui.sevBadge(f.severity) +
          '<span class="cell-title">' + esc(f.title || '') + '</span>' +
          (review ? '<span class="badge ' + (STATUS_BADGE[review.status] || 'badge-sevinfo') + '">' + esc(t(STATUS_LABEL[review.status] || review.status)) + '</span>'
                  : '<span class="badge badge-warning">' + esc(t('Pending review')) + '</span>') +
          '<span class="meta" style="margin-left:auto">' + esc(entry.platform || '') + ' · ' + ui.fmtAgo(entry.taskCreatedAt) + '</span></div>' +

        /* 原始 AI 判断（只读，Improvement.md 3.3 不得覆盖） */
        '<div class="review-ai" style="margin-top:0.6rem">' +
          '<p class="finding-body" style="margin:0">' + esc(f.description || '') + '</p>' +
          (f.evidence ? '<div class="evidence">' + esc(f.evidence) + '</div>' : '') +
          (f.regulation ? '<div class="finding-meta" style="margin-top:0.3rem">' + esc(f.regulation) + '</div>' : '') +
          (f.recommendation ? '<div class="finding-meta" style="margin-top:0.3rem">' + esc(f.recommendation) + '</div>' : '') +
        '</div>' +

        /* 已有复核结论 */
        (review ?
          '<div class="stack" style="gap:0.3rem;margin-top:0.6rem">' +
            '<div class="flex items-center gap-2" style="flex-wrap:wrap">' +
              '<span class="meta">' + esc(t('Reviewer')) + ': ' + esc(review.reviewer || '—') + ' · ' + ui.fmtTime(review.updatedAt) + '</span>' +
              (review.labels || []).map(function (l) { return '<span class="tag">' + esc(l) + '</span>'; }).join('') +
            '</div>' +
            (review.conclusion ? '<p class="hint" style="margin:0">' + esc(review.conclusion) + '</p>' : '') +
            (review.note ? '<p class="hint" style="margin:0">' + esc(review.note) + '</p>' : '') +
          '</div>' : '') +

        '<div class="flex items-center gap-2" style="margin-top:0.7rem;flex-wrap:wrap">' +
          '<button type="button" class="btn btn-sm btn-primary" data-act="open" data-i="' + i + '">' +
            esc(review ? t('Edit review') : t('Review now')) + '</button>' +
          (review && review.status !== 'pending'
            ? '<button type="button" class="btn btn-sm btn-ghost" data-act="reopen" data-fid="' + fid + '">' + esc(t('Reopen')) + '</button>' : '') +
          (review && (review.history || []).length
            ? '<button type="button" class="btn btn-sm btn-ghost" data-act="history" data-i="' + i + '">' + esc(t('History')) + ' (' + review.history.length + ')</button>' : '') +
          '<a class="btn btn-sm btn-secondary" href="report-detail.html?id=' + encodeURIComponent(entry.taskId) + '">' + esc(t('View Report')) + '</a>' +
        '</div>' +
        '<div class="review-editor" hidden></div>' +
        '<div class="review-history" hidden></div>' +
      '</div>';
    }).join('');
    ui.refreshIcons();

    /* 直达定位（?finding=） */
    if (state.focusFinding) {
      var target = byId('review-list').querySelector('[data-fid="' + CSS.escape(state.focusFinding) + '"]');
      if (target) target.scrollIntoView({ block: 'center', behavior: 'smooth' });
      state.focusFinding = '';
    }
  }

  /* ---------------- 复核库（归纳库 / 优化库） ---------------- */
  function toggleReviewLibrary() {
    if (state.libOpen) { closeReviewLibrary(); return; }
    state.libOpen = true;
    byId('review-list').hidden = true;
    byId('review-lib-panel').hidden = false;
    byId('btn-review-lib').setAttribute('aria-expanded', 'true');
    loadLibrarySummary();
  }

  function closeReviewLibrary() {
    if (!state.libOpen) return;
    state.libOpen = false;
    byId('review-lib-panel').hidden = true;
    byId('review-list').hidden = false;
    byId('btn-review-lib').setAttribute('aria-expanded', 'false');
  }

  function syncLibKind() {
    byId('lib-kind').querySelectorAll('button').forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-kind') === state.libKind);
    });
    byId('lib-consolidate').hidden = state.libKind !== 'induction';
  }

  function loadLibrarySummary() {
    return api.get('/api/review-library').then(function (data) {
      state.libSummary = (data && data.platforms) || {};
      var platforms = window.CP.store.PLATFORMS || [];
      if (!state.libPlatform || platforms.indexOf(state.libPlatform) < 0) {
        var withData = platforms.filter(function (p) {
          var c = state.libSummary[p];
          return c && (c.induction || c.optimization);
        });
        state.libPlatform = withData[0] || platforms[0] || '';
      }
      syncLibKind();
      renderLibraryPlatforms();
      loadLibraryEntries();
    }).catch(function (e) { ui.toast(e.message); });
  }

  function renderLibraryPlatforms() {
    var platforms = window.CP.store.PLATFORMS || [];
    byId('lib-platforms').innerHTML = platforms.map(function (p) {
      var c = state.libSummary[p] || { induction: 0, optimization: 0 };
      var active = p === state.libPlatform;
      return '<button type="button" role="option" aria-selected="' + (active ? 'true' : 'false') +
        '" class="lib-platform' + (active ? ' active' : '') + '" data-platform="' + esc(p) + '">' +
        '<span class="truncate">' + esc(p) + '</span>' +
        '<span class="count">' + (c.induction || 0) + ' / ' + (c.optimization || 0) + '</span></button>';
    }).join('');
  }

  function loadLibraryEntries() {
    if (!state.libPlatform) return;
    api.get('/api/review-library/' + encodeURIComponent(state.libPlatform) + '?kind=' + state.libKind)
      .then(function (data) {
        state.libEntries = data.entries || [];
        renderLibraryEntries(!!data.optimizationFull);
      }).catch(function (e) {
        byId('lib-entries').innerHTML = '<div class="empty"><span>' + esc(e.message) + '</span></div>';
      });
  }

  function renderLibraryEntries(optimizationFull) {
    var notice = byId('lib-notice');
    var label = state.libKind === 'induction' ? t('Induction library') : t('Optimization library');
    var info;
    if (state.libKind === 'induction') {
      info = state.libEntries.length + ' / 10 · ' + t('Every 10 entries are consolidated automatically');
    } else if (optimizationFull || state.libEntries.length >= 50) {
      info = t('Optimization library is full (50 entries). Delete unnecessary entries first.');
    } else {
      info = state.libEntries.length + ' / 50';
    }
    notice.textContent = label + ' · ' + info;
    notice.hidden = false;
    if (!state.libEntries.length) {
      byId('lib-entries').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="library"></i><span>' +
        esc(t('No entries yet')) + '</span></div>';
      ui.refreshIcons();
      return;
    }
    byId('lib-entries').innerHTML = state.libEntries.map(function (entry) {
      var meta = entry.meta || {};
      var bits = [];
      if (state.libKind === 'induction') {
        if (meta.match) bits.push('「' + meta.match + '」');
        if (meta.category) bits.push(meta.category);
        if (meta.status) bits.push(t(STATUS_LABEL[meta.status] || meta.status));
      } else if (meta.sourceCount) {
        bits.push(t('merged from') + ' ' + meta.sourceCount + ' ' + t('entries'));
      }
      bits.push(ui.fmtTime(entry.createdAt));
      return '<div class="lib-entry" data-id="' + esc(entry.id) + '">' +
        '<div class="lib-entry-body"><div class="lib-entry-text">' + esc(entry.content) + '</div>' +
        '<div class="lib-entry-meta">' + esc(bits.join(' · ')) + '</div></div>' +
        '<button type="button" class="icon-btn" data-entry-del="' + esc(entry.id) + '" title="' + esc(t('Delete')) +
        '" aria-label="' + esc(t('Delete')) + '"><i class="ic ic-sm" data-lucide="trash-2"></i></button></div>';
    }).join('');
    ui.refreshIcons();
  }

  function consolidateLibrary() {
    if (!state.libPlatform) return;
    var btn = byId('lib-consolidate');
    btn.disabled = true;
    api.post('/api/review-library/' + encodeURIComponent(state.libPlatform) + '/consolidate', {})
      .then(function (res) {
        ui.toast(res.message || t('Consolidated'));
        return loadLibrarySummary();
      })
      .catch(function (e) { ui.toast(e.message); })
      .then(function () { btn.disabled = false; });
  }

  /* ---------------- 复核编辑 ---------------- */
  function openEditor(container, entry) {
    var review = entry.review;
    var f = entry.finding;
    var current = review ? review.status : 'confirmed';
    container.innerHTML =
      '<hr class="hr">' +
      '<div class="field"><label class="label">' + esc(t('Conclusion')) + '</label>' +
      '<div class="conclusion-opts">' + ACTION_STATUSES.map(function (s) {
        return '<label><input type="radio" name="rc-' + esc(f.id) + '" value="' + s + '"' + (current === s ? ' checked' : '') + '> ' + esc(t(STATUS_LABEL[s])) + '</label>';
      }).join('') + '</div></div>' +
      '<div class="field"><label class="label">' + esc(t('Labels')) + ' <span class="tag-input-hint">' + esc(t('comma separated')) + '</span></label>' +
      '<input class="input rv-labels" value="' + esc((review ? review.labels : []).join(', ')) + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Review conclusion')) + '</label>' +
      '<textarea class="input rv-conclusion" rows="4">' + esc(review ? review.conclusion : '') + '</textarea></div>' +
      '<div class="field"><label class="label">' + esc(t('Note')) + '</label>' +
      '<textarea class="input rv-note" rows="4">' + esc(review ? review.note : '') + '</textarea></div>' +
      '<div class="row-actions">' +
      '<button type="button" class="btn btn-ghost rv-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary rv-save">' + esc(t('Save review')) + '</button></div>';
    container.hidden = false;
    container.querySelector('.rv-cancel').addEventListener('click', function () { container.hidden = true; container.innerHTML = ''; });
    container.querySelector('.rv-save').addEventListener('click', function () {
      var status = (container.querySelector('input[type="radio"]:checked') || {}).value || 'confirmed';
      var labels = container.querySelector('.rv-labels').value.split(',').map(function (s) { return s.trim(); }).filter(Boolean).slice(0, 20);
      api.post('/api/reviews/' + encodeURIComponent(f.id), {
        status: status,
        labels: labels,
        conclusion: container.querySelector('.rv-conclusion').value.trim(),
        note: container.querySelector('.rv-note').value.trim()
      }).then(function (res) {
        ui.toast(t('Review saved'));
        var cons = res && res.library && res.library.consolidation;
        if (cons && cons.message) ui.toast(cons.message);
        load();
      }).catch(function (e) { ui.toast(e.message); });
    });
  }

  /* ---------------- 历史追溯 ---------------- */
  function toggleHistory(container, entry) {
    if (!container.hidden) { container.hidden = true; return; }
    var review = entry.review;
    if (!review) return;
    var items = (review.history || []).slice().reverse().map(function (h) {
      var from = h.from
        ? t('from') + ' “' + t(STATUS_LABEL[h.from.status] || h.from.status) + '”' +
          (h.from.conclusion ? ' · ' + h.from.conclusion : '') +
          ((h.from.labels || []).length ? ' · [' + h.from.labels.join(', ') + ']' : '') +
          (h.from.note ? ' · ' + h.from.note : '')
        : t('initial submission');
      return '<div class="review-history-item">' +
        '<div class="meta">' + esc(h.reviewer || '—') + ' · ' + ui.fmtTime(h.ts) + ' · ' + esc(h.action === 'create' ? t('created') : t('updated')) + '</div>' +
        '<div class="tiny" style="color:var(--color-text-muted)">' + esc(from) + '</div></div>';
    }).join('');
    /* 原始 AI 判断与时间一并展示，便于核对"修改前/后"（Improvement.md 3.3） */
    container.innerHTML = '<hr class="hr">' +
      '<div class="stack" style="gap:0.5rem">' + items + '</div>';
    container.hidden = false;
  }

  /* ---------------- 事件 ---------------- */
  byId('review-list').addEventListener('click', function (e) {
    var btn = e.target.closest('button[data-act]');
    if (!btn) return;
    var act = btn.getAttribute('data-act');
    if (act === 'open') {
      var entry = state.view[Number(btn.getAttribute('data-i'))];
      var container = btn.closest('.review-item').querySelector('.review-editor');
      if (!container.hidden) { container.hidden = true; return; }
      openEditor(container, entry);
    } else if (act === 'history') {
      var entry2 = state.view[Number(btn.getAttribute('data-i'))];
      toggleHistory(btn.closest('.review-item').querySelector('.review-history'), entry2);
    } else if (act === 'reopen') {
      /* 重新打开：状态回 pending，历史留痕（Improvement.md 3.2） */
      api.post('/api/reviews/' + encodeURIComponent(btn.getAttribute('data-fid')), { status: 'pending', note: t('Reopened by reviewer') })
        .then(function () { ui.toast(t('Reopened')); load(); })
        .catch(function (err) { ui.toast(err.message); });
    }
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
