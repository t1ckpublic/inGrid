/* Compliance Scanner — Report detail page controller.
 * Renders scan info, statistics, product list, OCR and findings.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var reports = window.CP.reportService;

  function el(id) { return ui.byId(id); }

  var taskId = new URLSearchParams(window.location.search).get('id');

  function findingCard(f) {
    var sev = (f.severity || 'info').toLowerCase();
    return '<div class="finding ' + sev + '">' +
      '<div class="finding-head">' +
      '  <div class="stack"><span class="finding-title">' + ui.esc(f.title) + '</span>' +
      '    <span class="tag">' + ui.esc(f.category) + '</span></div>' +
      '  <div class="flex items-center gap-2">' + ui.sevBadge(f.severity) + '<span class="tag">' + ui.esc(f.status) + '</span></div>' +
      '</div>' +
      '<p class="finding-body" style="margin:0">' + ui.esc(f.description) + '</p>' +
      '<div class="evidence">' + ui.esc(f.evidence) + '</div>' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">Regulation</span><span class="kv-val">' + ui.esc(f.regulation) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Source</span><span class="kv-val mono">' + ui.esc(f.source) + '</span></div>' +
      '  <div class="kv-item full"><span class="kv-key">Recommendation</span><span class="kv-val">' + ui.esc(f.recommendation) + '</span></div>' +
      '</div>' +
      '</div>';
  }

  function renderFindings(findings) {
    if (!findings || !findings.length) {
      return '<div class="empty"><i class="ic ic-lg" data-lucide="shield-check"></i><span>No compliance findings</span></div>';
    }
    var html = '<div class="stack">';
    for (var i = 0; i < findings.length; i++) html += findingCard(findings[i]);
    return html + '</div>';
  }

  function renderOcr(ocr) {
    if (!ocr || !ocr.length) return '';
    var html = '<div class="ocr-grid">';
    for (var i = 0; i < ocr.length; i++) {
      var o = ocr[i];
      var regions = '';
      for (var j = 0; j < (o.regions || []).length; j++) {
        var r = o.regions[j];
        regions += '<span class="region-chip">' + ui.esc(r.text) + ' <b class="num">' + Math.round((r.confidence || 0) * 100) + '%</b></span>';
      }
      html += '<div class="ocr-card">' +
        '<div class="thumb"><i class="ic" data-lucide="scan-line"></i></div>' +
        '<div class="ocr-meta"><span>' + ui.esc(o.imageId) + '</span><span>' + ui.esc(o.language) + ' \u00b7 ' + Math.round((o.confidence || 0) * 100) + '%</span></div>' +
        '<div class="ocr-text">' + ui.esc(o.text) + '</div>' +
        '<div class="summary-strip">' + regions + '</div>' +
        '</div>';
    }
    return html + '</div>';
  }

  function renderImages(data) {
    var n = (data && data.images) || 0;
    if (!n) return '';
    var html = '<div class="thumb-row">';
    for (var i = 0; i < Math.min(n, 4); i++) {
      html += '<div class="thumb"><i class="ic" data-lucide="image"></i></div>';
    }
    return html + '</div>';
  }

  function renderProductInfo(p) {
    var d = p.data || {};
    var specs = '';
    for (var i = 0; i < (d.specs || []).length; i++) {
      specs += '<div class="kv-item"><span class="kv-key">' + ui.esc(d.specs[i].key) + '</span><span class="kv-val">' + ui.esc(d.specs[i].value) + '</span></div>';
    }
    return '' +
      '<div class="card">' +
      '  <div class="card-head"><div class="stack"><span class="meta">Product Information</span>' +
      '    <span class="section-title">' + ui.esc(d.name || p.name) + '</span>' +
      '    <span class="subtitle">' + ui.esc(d.brand || '') + ' \u00b7 ' + ui.esc(d.sku || '') + '</span></div>' +
      '    <div class="flex items-center gap-2">' + ui.statusBadge(p.status) + ui.riskBadge(p.riskLevel) + '</div>' +
      '  </div>' +
      '  <hr class="hr">' +
      '  <div class="kv">' +
      '    <div class="kv-item"><span class="kv-key">Price</span><span class="kv-val mono num">' + ui.esc(d.price || '\u2014') + '</span></div>' +
      '    <div class="kv-item"><span class="kv-key">Platform</span><span class="kv-val">' + ui.esc(p.platform || '\u2014') + '</span></div>' +
      '    <div class="kv-item full"><span class="kv-key">URL</span><span class="kv-val mono">' + ui.esc(p.url) + '</span></div>' +
      '    <div class="kv-item full"><span class="kv-key">Description</span><span class="kv-val">' + ui.esc(d.description || '') + '</span></div>' +
      '  </div>' +
      '  <div class="summary-strip mt-2">' +
      (d.bullets || []).map(function (b) { return '<span class="tag">' + ui.esc(b) + '</span>'; }).join('') +
      '  </div>' +
      '  ' + (specs ? '<hr class="hr"><div class="kv">' + specs + '</div>' : '') +
      '  <hr class="hr">' + renderImages(d) +
      '</div>';
  }

  function sectionTitle(icon, label) {
    return '<h2 class="section-h mb-2"><i class="ic" data-lucide="' + icon + '"></i>' + label + '</h2>';
  }

  /* ---------- exact report ---------- */
  function renderExact(detail) {
    var t = detail.task;
    var p = detail.products[0];
    var html = '';
    html += '<div class="card">' +
      '<div class="card-head"><div class="stack"><span class="meta">Scan Information</span>' +
      '  <span class="section-title mono" style="word-break:break-all">' + ui.esc(t.target || '\u2014') + '</span></div>' +
      '  ' + ui.statusBadge(t.status) + '</div>' +
      '<hr class="hr">' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">Scan Type</span><span class="kv-val">Exact</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Status</span><span class="kv-val">' + ui.esc(t.status) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Start Time</span><span class="kv-val">' + ui.fmtTime(t.startedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">End Time</span><span class="kv-val">' + ui.fmtTime(t.finishedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Duration</span><span class="kv-val">' + (t.startedAt && t.finishedAt ? ui.fmtDuration(t.finishedAt - t.startedAt) : '\u2014') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Findings</span><span class="kv-val num">' + (t.findingsCount || 0) + '</span></div>' +
      '</div></div>';

    if (p) {
      html += '<hr class="hr">' + renderProductInfo(p);
      if (p.ocr && p.ocr.length) html += '<hr class="hr">' + sectionTitle('scan-line', 'OCR Results') + renderOcr(p.ocr);
    }
    html += '<hr class="hr">' + sectionTitle('shield-alert', 'Findings') + renderFindings(detail.findings);
    return html;
  }

  /* ---------- search report ---------- */
  function renderSearch(detail) {
    var t = detail.task;
    var d = t.discovery || {};
    var ss = detail.scanStats || {};
    var fs = detail.findingsStats || {};
    var sev = ['Critical', 'High', 'Medium', 'Low', 'Info'];

    var html = '';
    html += '<div class="card">' +
      '<div class="card-head"><div class="stack"><span class="meta">Scan Information</span>' +
      '  <span class="section-title">' + ui.esc(t.platform || '') + ' \u00b7 \u201c' + ui.esc(t.keyword || '') + '\u201d</span></div>' +
      '  ' + ui.statusBadge(t.status) + '</div>' +
      '<hr class="hr">' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">Scan Type</span><span class="kv-val">Search</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Platform</span><span class="kv-val">' + ui.esc(t.platform || '\u2014') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Keyword</span><span class="kv-val">' + ui.esc(t.keyword || '\u2014') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Status</span><span class="kv-val">' + ui.esc(t.status) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">Start Time</span><span class="kv-val">' + ui.fmtTime(t.startedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">End Time</span><span class="kv-val">' + ui.fmtTime(t.finishedAt) + '</span></div>' +
      '</div></div>';

    html += '<hr class="hr"><div class="grid-3">' +
      '<div class="stat-card"><span class="meta">Search pages</span><span class="metric-value num">' + (d.searchPages || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">Discovered</span><span class="metric-value num">' + (d.productsDiscovered || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">Duplicates / Invalid</span><span class="metric-value num">' + (d.duplicates || 0) + ' / ' + (d.invalidResults || 0) + '</span></div>' +
      '</div>';

    html += '<hr class="hr"><div class="grid-3">' +
      '<div class="stat-card"><span class="meta">Completed</span><span class="metric-value num">' + (ss.completed || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">Scanning</span><span class="metric-value num">' + (ss.scanning || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">Pending / Failed</span><span class="metric-value num">' + (ss.pending || 0) + ' / ' + (ss.failed || 0) + '</span></div>' +
      '</div>';

    html += '<hr class="hr">' + sectionTitle('shield-alert', 'Findings by Severity');
    var chips = '';
    for (var s = 0; s < sev.length; s++) {
      chips += '<span class="badge ' + (sev[s] === 'Critical' ? 'badge-crit' : sev[s] === 'High' ? 'badge-high' : sev[s] === 'Medium' ? 'badge-med' : sev[s] === 'Low' ? 'badge-low' : 'badge-sevinfo') + '">' + sev[s] + ' <b class="num">' + (fs[sev[s]] || 0) + '</b></span>';
    }
    html += '<div class="summary-strip">' + chips + '</div>';

    // product list
    html += '<hr class="hr">' + sectionTitle('package', 'Discovered Products');
    var rows = '';
    for (var i = 0; i < detail.products.length; i++) {
      var p = detail.products[i];
      rows += '<tr class="row-link" data-prod="' + ui.esc(p.id) + '">' +
        '<td><div class="cell-main"><span class="cell-title">' + ui.esc(p.name) + '</span><span class="cell-sub mono">' + ui.esc(p.id) + '</span></div></td>' +
        '<td class="mono"><span class="truncate" style="max-width:220px;display:inline-block">' + ui.esc(p.url) + '</span></td>' +
        '<td>' + ui.statusBadge(p.status) + '</td>' +
        '<td>' + ui.riskBadge(p.riskLevel) + '</td>' +
        '<td class="num">' + (p.findingCount || 0) + '</td>' +
        '</tr>';
    }
    html += '<div class="table-wrap"><table class="table"><thead><tr><th>Product</th><th>URL</th><th>Status</th><th>Risk</th><th>Findings</th></tr></thead><tbody>' + rows + '</tbody></table></div>';

    return html;
  }

  /* ---------- product detail view ---------- */
  async function showProduct(productId) {
    var detail = await reports.getReportDetail(taskId);
    var p = null;
    for (var i = 0; i < detail.products.length; i++) {
      if (detail.products[i].id === productId) { p = detail.products[i]; break; }
    }
    if (!p) return;
    var findings = detail.findings.filter(function (f) { return f.productId === productId; });
    el('report-view').classList.add('hidden');
    var pv = el('product-view');
    pv.classList.remove('hidden');
    el('product-body').innerHTML = renderProductInfo(p) +
      (p.ocr && p.ocr.length ? '<hr class="hr">' + sectionTitle('scan-line', 'OCR Results') + renderOcr(p.ocr) : '') +
      '<hr class="hr">' + sectionTitle('shield-alert', 'Findings') + renderFindings(findings);
    ui.refreshIcons();
    window.scrollTo(0, 0);
  }

  function showReport() {
    el('product-view').classList.add('hidden');
    el('report-view').classList.remove('hidden');
    window.scrollTo(0, 0);
  }

  async function init() {
    ui.setActiveNav('reports');
    el('back-reports').addEventListener('click', function () { window.location.href = 'reports.html'; });
    el('back-report').addEventListener('click', showReport);

    if (!taskId) {
      el('report-view').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="file-text"></i><span>Select a report from the Reports page</span></div>';
      return;
    }

    var detail = await reports.getReportDetail(taskId);
    if (!detail) {
      el('report-view').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="file-x"></i><span>Report not found</span></div>';
      return;
    }

    var htmlBtn = el('html-report');
    if (htmlBtn) {
      htmlBtn.href = reports.htmlReportUrl(taskId);
      htmlBtn.classList.remove('hidden');
    }

    el('report-view').innerHTML = (detail.task.type === 'exact') ? renderExact(detail) : renderSearch(detail);
    ui.refreshIcons();

    el('report-view').addEventListener('click', function (e) {
      var row = e.target.closest('[data-prod]');
      if (row) showProduct(row.getAttribute('data-prod'));
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
