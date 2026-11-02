/* inGrid — Reports list page controller.
 * Lists all scan tasks with search + status/type filters, and delete actions.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var reports = window.CP.reportService;

  var state = { all: [], q: '', status: 'all', type: 'all' };

  function el(id) { return ui.byId(id); }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  function typeLabel(type) { return type === 'images' ? t('Product Images') : type === 'unified' ? t('Unified Scan') : type === 'exact' ? t('Exact') : t('Search'); }
  function typeBadge(type) {
    if (type === 'images') return '<span class="tag"><i class="ic ic-sm" data-lucide="images"></i> ' + t('Product Images') + '</span>';
    if (type === 'unified') return '<span class="tag"><i class="ic ic-sm" data-lucide="layers"></i> ' + t('Unified Scan') + '</span>';
    return type === 'exact'
      ? '<span class="tag"><i class="ic ic-sm" data-lucide="link-2"></i> ' + t('Exact') + '</span>'
      : '<span class="tag"><i class="ic ic-sm" data-lucide="search"></i> ' + t('Search') + '</span>';
  }

  function filtered() {
    return state.all.filter(function (r) {
      if (state.status !== 'all' && r.status !== state.status) return false;
      if (state.type !== 'all' && r.type !== state.type) return false;
      if (state.q) {
        var hay = (r.productName || '') + ' ' + (r.target || '') + ' ' + (r.keyword || '') + ' ' + (r.platform || '') + ' ' + (r.id || '');
        if (hay.toLowerCase().indexOf(state.q.toLowerCase()) === -1) return false;
      }
      return true;
    });
  }

  function targetCell(r) {
    if (r.type === 'images') return '<div class="cell-main"><span class="cell-title">' + ui.esc(r.productName || r.target || t('Uploaded product images')) + '</span><span class="cell-sub">' + ui.esc(r.id) + '</span></div>';
    if (r.type === 'unified') return '<div class="cell-main"><span class="cell-title">' + ui.esc(r.productName || r.target || t('Unified Scan')) + '</span><span class="cell-sub mono truncate" style="max-width:280px;display:inline-block">' + ui.esc(r.target || '') + '</span></div>';
    if (r.type === 'exact') {
      /* 优先商品名；抽取失败（无名称）时退回显示链接；长 URL 单行截断防止撑破表格 */
      var label = r.productName || r.target || '—';
      var titleHtml = r.productName
        ? '<span class="cell-title">' + ui.esc(label) + '</span>'
        : '<span class="cell-title mono truncate" style="max-width:280px;display:inline-block" title="' + ui.esc(label) + '">' + ui.esc(label) + '</span>';
      var sub = r.productName ? r.target : r.id;
      return '<div class="cell-main">' + titleHtml +
        '<span class="cell-sub mono truncate" style="max-width:280px;display:inline-block">' + ui.esc(sub || '') + '</span></div>';
    }
    return '<div class="cell-main"><span class="cell-title">' + ui.esc(r.keyword || '—') + '</span><span class="cell-sub">' + ui.esc(r.id) + '</span></div>';
  }

  function render() {
    var rows = filtered();
    var body = '';
    if (!rows.length) {
      body = '<tr><td colspan="9"><div class="empty"><i class="ic ic-lg" data-lucide="file-text"></i><span>' + t('No reports match your filters') + '</span></div></td></tr>';
    } else {
      for (var i = 0; i < rows.length; i++) {
        var r = rows[i];
        body += '<tr class="row-link" data-id="' + ui.esc(r.id) + '">' +
          '<td>' + typeBadge(r.type) + '</td>' +
          '<td>' + targetCell(r) + '</td>' +
          '<td>' + (r.platform ? ui.esc(r.platform) : '<span class="tiny">\u2014</span>') + '</td>' +
          '<td>' + ui.statusBadge(r.status) + ((r.type === 'images' || r.type === 'unified') && (!r.coverage || r.coverage.complete !== true) ? '<br><span class="badge badge-warning mt-2">' + t('Review incomplete') + '</span>' : '') + '</td>' +
          '<td class="mono num">' + ui.fmtTime(r.createdAt) + '</td>' +
          '<td class="num">' + (r.productCount || 0) + '</td>' +
          '<td class="num">' + (r.completedCount || 0) + '</td>' +
          '<td class="num">' + (r.findingCount || 0) + '</td>' +
          '<td class="text-right"><button class="icon-btn danger" data-del="' + ui.esc(r.id) + '" aria-label="' + t('Delete report') + '"><i class="ic" data-lucide="trash-2"></i></button></td>' +
          '</tr>';
      }
    }
    var html = '<div class="table-wrap"><table class="table"><thead><tr>' +
      '<th>' + t('Type') + '</th><th>' + t('Target / Keyword') + '</th><th>' + t('Platform') + '</th><th>' + t('Status') + '</th><th>' + t('Created') + '</th><th>' + t('Products') + '</th><th>' + t('Done') + '</th><th>' + t('Findings') + '</th><th></th>' +
      '</tr></thead><tbody>' + body + '</tbody></table></div>';
    el('table').innerHTML = html;
    el('count').textContent = rows.length + ' ' + t('reports');
    ui.refreshIcons();
  }

  async function load() {
    try {
      state.all = (await reports.getReports()) || [];
      render();
    } catch (err) {
      el('table').innerHTML = '<div class="empty" role="alert"><span>' + t('Failed to load reports') + ': ' + ui.esc(err.message) + '</span><button class="btn btn-secondary" id="reload-reports">' + t('Retry') + '</button></div>';
      el('reload-reports').addEventListener('click', load);
    }
  }

  async function del(id) {
    try {
      await reports.deleteReport(id);
      ui.toast(t('Report deleted'));
      await load();
    } catch (err) { ui.toast(t('Delete failed') + ': ' + err.message); }
  }

  function init() {
    ui.setActiveNav('reports');

    /* 顶栏搜索跳转过来时带上 ?q=，直接作为初始筛选 */
    var initial = '';
    try { initial = new URLSearchParams(window.location.search).get('q') || ''; } catch (e) {}
    if (initial) { state.q = initial; el('q').value = initial; }

    load();

    el('q').addEventListener('input', function () { state.q = this.value; render(); });
    el('f-status').addEventListener('change', function () { state.status = this.value; render(); });
    el('f-type').addEventListener('change', function () { state.type = this.value; render(); });

    el('table').addEventListener('click', function (e) {
      var delBtn = e.target.closest('[data-del]');
      if (delBtn) { e.stopPropagation(); del(delBtn.getAttribute('data-del')); return; }
      var row = e.target.closest('[data-id]');
      if (row) window.location.href = 'report-detail.html?id=' + encodeURIComponent(row.getAttribute('data-id'));
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
